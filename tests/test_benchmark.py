import json
from pathlib import Path

from spec_council import benchmark
from spec_council.check import Checker
from spec_council.cli import main
from spec_council.providers import Provider

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "benchmarks" / "check"
MOCK = ROOT / "examples" / "agents.mock.toml"


class Canned(Provider):
    def __init__(self, answer):
        super().__init__("canned", "")
        self.answer = answer

    def complete(self, system, prompt):
        return self.answer


HARD = ROOT / "benchmarks" / "check-hard"


def test_bundled_cases_are_well_formed():
    from spec_council import spec as s

    cases = benchmark.load_cases([CASES, HARD])
    assert len(cases) == 20
    assert len({c.name for c in cases}) == 20  # names unique across sets
    for case in cases:
        spec = s.load(case / "spec.md")
        assert not [f for f in s.lint(spec) if f.level == "error"], case
        assert spec.status == "locked"
        expected = json.loads((case / "expected.json").read_text())
        assert set(expected["requirements"]) == {r.id for r in spec.requirements}, case
        assert (case / "change.diff").read_text().startswith("diff --git"), case


def test_perfect_reviewer_scores_100(tmp_path):
    """A reviewer that answers exactly the expected statuses gets full marks."""
    case = tmp_path / "c1"
    case.mkdir()
    (case / "spec.md").write_text("# T\n\n## Non-goals\n- x\n\n## Requirements\n- REQ-001: A\n  - a\n- REQ-002: B\n  - b\n")
    (case / "change.diff").write_text("diff --git a/x b/x\n+++ b/x\n+code\n")
    (case / "expected.json").write_text(json.dumps({
        "requirements": {"REQ-001": ["covered"], "REQ-002": ["missing", "partial"]},
        "out_of_scope_keywords": ["sms"], "no_out_of_scope_keywords": ["database"]}))
    answer = json.dumps({"requirements": [{"id": "REQ-001", "status": "covered"}, {"id": "REQ-002", "status": "partial"}],
                         "out_of_scope": [{"summary": "Adds an SMS reset path", "files": ["sms.py"]}]})
    results, summary = benchmark.run_benchmark(tmp_path, [Checker("p", "r", Canned(answer))], log=lambda *_: None)
    assert summary["accuracy"]["rate"] == 1.0
    assert summary["gap_recall"]["rate"] == 1.0
    assert summary["false_alarms"]["hit"] == 0
    assert summary["scope_recall"]["rate"] == 1.0
    assert summary["scope_noise"] == 0


def test_id_grepping_mock_scores_badly():
    """The mock only looks for REQ IDs in the diff; the cases are built so that this fails."""
    results, summary = benchmark.run_benchmark(CASES, [Checker("m", "r", __import__(
        "spec_council.providers", fromlist=["make_provider"]).make_provider("mock", ""))], log=lambda *_: None)
    assert summary["accuracy"]["rate"] < 0.5
    case5 = next(c for c in results if c.name.startswith("05"))
    assert all(not r["ok"] for r in case5.reqs)  # false references fool an ID grep


def test_errors_are_recorded_not_raised(tmp_path):
    case = tmp_path / "c1"
    case.mkdir()
    (case / "spec.md").write_text("# T\n\n- REQ-001: A\n")
    (case / "change.diff").write_text("   \n")  # empty diff -> run_check raises
    (case / "expected.json").write_text(json.dumps({"requirements": {"REQ-001": ["covered"]}}))
    results, summary = benchmark.run_benchmark(tmp_path, [Checker("p", "r", Canned("{}"))], log=lambda *_: None)
    assert summary["errors"] == 1 and "empty" in results[0].error


def test_cli_benchmark_writes_reports(tmp_path):
    out, js = tmp_path / "b.md", tmp_path / "b.json"
    assert main(["benchmark", "--cases", str(CASES), "--config", str(MOCK), "--out", str(out), "--json", str(js)]) == 0
    md = out.read_text()
    assert "| Accuracy |" in md and "calls.log / audit" in md  # pipes in keywords don't break the table
    assert json.loads(js.read_text())["summary"]["cases"] == 10


def test_cli_benchmark_finds_bundled_cases_from_any_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["benchmark", "--config", str(MOCK)]) == 0


def test_hard_cases_explain_every_planted_gap():
    for case in benchmark.load_cases(HARD):
        expected = json.loads((case / "expected.json").read_text())
        gaps = [rid for rid, ok in expected["requirements"].items() if "covered" not in ok]
        assert gaps or case.name.startswith("h08"), case  # h08 is the all-correct control
        for rid in gaps:
            assert expected["why"].get(rid), (case.name, rid)


def test_hard_set_has_multi_file_and_removal_diffs():
    diffs = [(c / "change.diff").read_text() for c in benchmark.load_cases(HARD)]
    assert sum(d.count("diff --git") > 1 for d in diffs) >= 7
    assert any(line.startswith("-") and not line.startswith("---") for d in diffs for line in d.splitlines())


def test_cli_sets(tmp_path, capsys):
    assert main(["benchmark", "--set", "hard", "--config", str(MOCK), "--json", str(tmp_path / "h.json")]) == 0
    assert json.loads((tmp_path / "h.json").read_text())["summary"]["cases"] == 10
    out = capsys.readouterr().out
    assert "False alarms: working code that was flagged" in out  # the ID-grepping mock flags lots of working code
    assert main(["benchmark", "--set", "all", "--config", str(MOCK), "--json", str(tmp_path / "a.json")]) == 0
    assert json.loads((tmp_path / "a.json").read_text())["summary"]["cases"] == 20


def test_report_explains_false_alarms_and_misses_with_reviewer_words(tmp_path):
    case = tmp_path / "c1"
    case.mkdir()
    (case / "spec.md").write_text("# T\n\n## Non-goals\n- metrics\n\n## Requirements\n- REQ-001: A\n  - a\n- REQ-002: B\n  - b\n")
    (case / "change.diff").write_text("diff --git a/x b/x\n+++ b/x\n+code\n")
    (case / "expected.json").write_text(json.dumps({
        "requirements": {"REQ-001": ["covered"], "REQ-002": ["missing"]},
        "why": {"REQ-002": "the planted bug"},
        "no_out_of_scope_keywords": ["metrics"]}))
    answer = json.dumps({
        "requirements": [{"id": "REQ-001", "status": "partial", "note": "a concurrent replay can double-charge"},
                         {"id": "REQ-002", "status": "covered", "evidence": "x: handled"}],
        "out_of_scope": [{"summary": "Adds metrics counters", "files": ["m.py"]}]})
    results, summary = benchmark.run_benchmark(tmp_path, [Checker("p", "r", Canned(answer))], log=lambda *_: None)
    md = benchmark.to_markdown(results, summary, ["p"])
    assert "False alarms: working code that was flagged" in md and "double-charge" in md
    assert "Missed gaps" in md and "the planted bug" in md and "x: handled" in md
    assert "Scope noise: what was flagged" in md and "Adds metrics counters" in md
    data = json.loads(benchmark.to_json(results, summary, ["p"]))
    req1 = data["cases"][0]["requirements"][0]
    assert req1["votes"] == {"partial": 1} and "double-charge" in req1["notes"][0]


def test_every_reviewers_note_is_shown(tmp_path):
    case = tmp_path / "c1"
    case.mkdir()
    (case / "spec.md").write_text("# T\n\n## Non-goals\n- x\n\n## Requirements\n- REQ-001: A\n  - a\n")
    (case / "change.diff").write_text("diff --git a/x b/x\n+++ b/x\n+code\n")
    (case / "expected.json").write_text(json.dumps({"requirements": {"REQ-001": ["covered"]}}))
    long_note = "word " * 200
    a = json.dumps({"requirements": [{"id": "REQ-001", "status": "partial", "note": long_note}]})
    b = json.dumps({"requirements": [{"id": "REQ-001", "status": "partial", "note": "SECOND REVIEWER POINT"}]})
    results, summary = benchmark.run_benchmark(
        tmp_path, [Checker("one", "r", Canned(a)), Checker("two", "r", Canned(b))], log=lambda *_: None)
    md = benchmark.to_markdown(results, summary, ["one", "two"])
    assert "SECOND REVIEWER POINT" in md
