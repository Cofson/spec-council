import json
import subprocess
from pathlib import Path

import pytest

from spec_council import spec as s
from spec_council.check import Checker, combine, parse_json, referenced_ids, run_check, to_markdown
from spec_council.cli import main
from spec_council.council import load_checkers
from spec_council.providers import Provider, make_provider

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SPEC = s.load(EXAMPLES / "rate-limiter-spec.md")
DIFF = (EXAMPLES / "rate-limiter.diff").read_text()


class Canned(Provider):
    def __init__(self, answer):
        super().__init__("canned", "")
        self.answer = answer

    def complete(self, system, prompt):
        return self.answer


def answer(**statuses):
    return json.dumps({"requirements": [{"id": k.replace("_", "-"), "status": v} for k, v in statuses.items()]})


def test_parse_json_tolerates_fences_and_prose():
    text = 'Sure!\n```json\n{"requirements": [{"id": "REQ-001", "note": "uses {braces}"}]}\n```'
    assert parse_json(text)["requirements"][0]["note"] == "uses {braces}"
    assert parse_json("no json here") == {}


def test_majority_vote_and_ties_go_weaker():
    answers = [
        ("a", json.loads(answer(REQ_001="covered", REQ_002="covered", REQ_003="covered"))),
        ("b", json.loads(answer(REQ_001="covered", REQ_002="missing", REQ_003="partial"))),
        ("c", json.loads(answer(REQ_001="partial", REQ_002="missing"))),
    ]
    results, _ = combine(SPEC, answers, set())
    by_id = {r.id: r for r in results}
    assert by_id["REQ-001"].status == "covered"
    assert by_id["REQ-002"].status == "missing"
    # covered 1, partial 1, missing 1 (c did not assess it) -> weakest wins
    assert by_id["REQ-003"].status == "missing"
    assert any("not assessed" in n for n in by_id["REQ-003"].notes)


def test_invalid_status_counts_as_missing():
    results, _ = combine(SPEC, [("a", {"requirements": [{"id": "REQ-001", "status": "great"}]})], set())
    assert results[0].status == "missing"


def test_referenced_ids_only_from_added_lines_and_messages():
    diff = "+++ b/x.py\n+# REQ-001\n- # REQ-002\n context REQ-003\n"
    assert referenced_ids(diff, "REQ-004: commit") == {"REQ-001", "REQ-004"}


def test_mock_check_end_to_end():
    checkers = load_checkers(EXAMPLES / "agents.mock.toml")
    report = run_check(SPEC, DIFF, checkers)
    status = {r.id: r.status for r in report.results}
    assert status == {"REQ-001": "covered", "REQ-002": "covered", "REQ-003": "missing"}
    assert report.out_of_scope and "Billing" in report.out_of_scope[0]["summary"]
    md = to_markdown(report)
    assert "**2/3 covered**" in md and "not locked" in md


def test_single_mode_uses_one_checker():
    assert len(load_checkers(EXAMPLES / "agents.mock.toml", "single")) == 1
    with pytest.raises(ValueError):
        load_checkers(EXAMPLES / "agents.mock.toml", "everyone")


def test_empty_inputs_rejected():
    c = [Checker("x", "y", Canned("{}"))]
    with pytest.raises(ValueError, match="empty"):
        run_check(SPEC, "  ", c)
    with pytest.raises(ValueError, match="no requirements"):
        run_check(s.parse("# T\n"), DIFF, c)


def test_cli_check_fail_on(tmp_path):
    args = ["check", str(EXAMPLES / "rate-limiter-spec.md"), "--config", str(EXAMPLES / "agents.mock.toml"),
            "--diff", str(EXAMPLES / "rate-limiter.diff"), "--out", str(tmp_path / "r.md"), "--json", str(tmp_path / "r.json")]
    assert main(args) == 0
    assert main(args + ["--fail-on", "missing"]) == 3
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["summary"] == {"covered": 2, "missing": 1}


def test_cli_check_against_git_base(tmp_path, monkeypatch):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "README").write_text("x\n")
    git("add", ".")
    git("commit", "-qm", "init")
    git("checkout", "-qb", "feature")
    (tmp_path / "limit.py").write_text("LIMIT = 100\n")
    git("add", ".")
    git("commit", "-qm", "REQ-001: add limit")
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "r.json"
    assert main(["check", str(EXAMPLES / "rate-limiter-spec.md"), "--config", str(EXAMPLES / "agents.mock.toml"),
                 "--base", "main", "--json", str(out)]) == 0
    data = json.loads(out.read_text())
    req1 = next(r for r in data["requirements"] if r["id"] == "REQ-001")
    assert req1["referenced"] is True  # from the commit message


def test_claude_cli_provider_uses_fake_binary(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\necho \"args: $*\"\ncat\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SPEC_COUNCIL_CLAUDE_BIN", str(fake))
    out = make_provider("claude-cli", "sonnet").complete("SYS", "hello")
    assert "-p" in out and "--model sonnet" in out and "--system-prompt SYS" in out
    assert out.strip().endswith("hello")


def test_default_config_is_claude_cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    checkers = load_checkers(None)
    assert len(checkers) == 3 and all(c.provider.name == "claude-cli" for c in checkers)


def test_markdown_report_neutralises_model_text():
    evil = json.dumps({
        "requirements": [{"id": "REQ-001", "status": "covered",
                          "evidence": "<img src=x onerror=alert(1)> [click](http://evil) @octocat | x"}],
        "out_of_scope": [{"summary": "<!-- hide --> ![t](http://x/p.png)", "files": ["a`b.py"]}],
    })
    report = run_check(SPEC, DIFF, [Checker("x", "y", Canned(evil))])
    md = to_markdown(report)
    assert "<img" not in md and "<!-- hide" not in md
    assert "](http" not in md
    assert "@octocat" not in md  # zero-width space breaks the mention
    assert "a'b.py" in md


@pytest.mark.parametrize("ref", ["--output=/tmp/x", "-p", "main..evil", "a b", ""])
def test_git_base_refuses_option_like_refs(ref):
    from spec_council.check import git_diff

    with pytest.raises(ValueError, match="valid git ref"):
        git_diff(ref)


def test_provider_errors_do_not_leak_keys(monkeypatch):
    import io
    import urllib.error
    import urllib.request

    from spec_council.providers import ProviderError

    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key-123")
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["url"], seen["headers"] = req.full_url, dict(req.header_items())
        raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b"bad key secret-gemini-key-123"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ProviderError) as e:
        make_provider("gemini", "gemini-2.0-flash").complete("s", "p")
    assert "secret-gemini-key-123" not in str(e.value)
    assert "key=" not in seen["url"]
    assert seen["headers"].get("X-goog-api-key") == "secret-gemini-key-123"


def _repo(tmp_path):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "rl.md").write_text((EXAMPLES / "rate-limiter-spec.md").read_text())
    git("add", ".")
    git("commit", "-qm", "spec")
    return git


def _check_json(tmp_path, *extra):
    out = tmp_path / "r.json"
    code = main(["check", "specs/rl.md", "--config", str(EXAMPLES / "agents.mock.toml"), "--json", str(out), *extra])
    return code, (json.loads(out.read_text()) if out.exists() else None)


def test_auto_mode_sees_new_untracked_files(tmp_path, monkeypatch):
    _repo(tmp_path)
    (tmp_path / "limit.py").write_text("# REQ-001\nLIMIT = 100\n")  # never git-added
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01\x02" * 10)  # binary: skipped
    monkeypatch.chdir(tmp_path)
    code, data = _check_json(tmp_path)
    assert code == 0
    assert next(r for r in data["requirements"] if r["id"] == "REQ-001")["status"] == "covered"


def test_auto_mode_uses_branch_when_clean(tmp_path, monkeypatch):
    git = _repo(tmp_path)
    git("checkout", "-qb", "feature")
    (tmp_path / "limit.py").write_text("# REQ-002\n")
    git("add", ".")
    git("commit", "-qm", "work")
    monkeypatch.chdir(tmp_path)
    code, data = _check_json(tmp_path)
    assert code == 0
    assert next(r for r in data["requirements"] if r["id"] == "REQ-002")["status"] == "covered"


def test_auto_mode_on_clean_main_explains(tmp_path, monkeypatch, capsys):
    _repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, _ = _check_json(tmp_path)
    assert code == 1
    assert "Nothing to check" in capsys.readouterr().err


def test_worktree_flag_ignores_spec_edits_only_in_auto(tmp_path, monkeypatch):
    _repo(tmp_path)
    (tmp_path / "new.py").write_text("# REQ-003\n")
    monkeypatch.chdir(tmp_path)
    code, data = _check_json(tmp_path, "--worktree")
    assert code == 0
    assert next(r for r in data["requirements"] if r["id"] == "REQ-003")["status"] == "covered"


def test_diff_flag_explains_paths(tmp_path, monkeypatch, capsys):
    _repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, _ = _check_json(tmp_path, "--diff", "diff --git a/x b/x")
    assert code == 1
    assert "takes a file path" in capsys.readouterr().err


def test_out_of_scope_items_from_several_reviewers_are_merged():
    from spec_council.check import _cluster_scope

    answers = [
        ("a", {"out_of_scope": [{"summary": "Adds logging of every call to calls.log", "files": ["rate_limiter.py"]}]}),
        ("b", {"out_of_scope": [{"summary": "Every call is now logged to calls.log on disk", "files": ["rate_limiter.py"]},
                                {"summary": "Changes the README badge", "files": ["README.md"]}]}),
        ("c", {"out_of_scope": [{"summary": "Writes calls.log (file logging) for each call", "files": ["rate_limiter.py", "test_rl.py"]}]}),
    ]
    merged = _cluster_scope(answers)
    assert len(merged) == 2
    assert merged[0]["by"] == ["a", "b", "c"] and "test_rl.py" in merged[0]["files"]


def test_report_shows_reviewer_counts_and_caps_the_list():
    topics = ["billing", "caching", "metrics", "tracing", "retries", "auth", "export", "theme", "locale", "cron"]
    items = [{"summary": f"adds {t}", "files": [f"{t}.py"]} for t in topics]
    evil = json.dumps({"requirements": [], "out_of_scope": items})
    report = run_check(SPEC, DIFF, [Checker("x", "y", Canned(evil)), Checker("z", "y", Canned(evil))])
    md = to_markdown(report)
    assert "2 of 2 reviewers" in md
    assert "and 2 more" in md  # 10 per reviewer kept, merged to 10, 8 shown


def test_prompt_states_the_diff_source():
    from spec_council.check import build_prompt

    prompt, _ = build_prompt(SPEC, DIFF, "uncommitted changes (including new files)")
    assert "Diff source: uncommitted changes" in prompt


def test_worktree_skips_spec_council_reports(tmp_path, monkeypatch):
    from spec_council.check import worktree_diff

    _repo(tmp_path)
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "check.md").write_text("REQ-001 covered\n")
    (tmp_path / "code.py").write_text("x = 1\n")
    diff = worktree_diff(tmp_path)
    assert "code.py" in diff and "runs/check.md" not in diff


def test_branch_work_is_seen_even_with_stray_untracked_files(tmp_path, monkeypatch, capsys):
    """Regression: an untracked README or __pycache__ used to hide committed branch work."""
    git = _repo(tmp_path)
    git("branch", "-m", "main", "master")  # repo whose default branch is master
    git("checkout", "-qb", "feature/rl")
    (tmp_path / "rl.py").write_text("# REQ-001\n# REQ-002\n")
    git("add", ".")
    git("commit", "-qm", "implement")
    (tmp_path / "README.md").write_text("# spec test\n")  # never added
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "rl.cpython-312.pyc").write_bytes(b"\x00\xff" * 20)
    (tmp_path / "rl.py").write_text("# REQ-001\n# REQ-002\n# REQ-003\n")  # uncommitted edit on top
    monkeypatch.chdir(tmp_path)
    code, data = _check_json(tmp_path)
    assert code == 0
    status = {r["id"]: r["status"] for r in data["requirements"]}
    assert status == {"REQ-001": "covered", "REQ-002": "covered", "REQ-003": "covered"}
    assert "since master" in capsys.readouterr().err


def test_spec_committed_on_branch_is_not_part_of_the_change(tmp_path, monkeypatch):
    from spec_council.check import auto_diff

    git = _repo(tmp_path)
    git("checkout", "-qb", "feature")
    spec = tmp_path / "specs" / "rl.md"
    spec.write_text(spec.read_text() + "\n<!-- REQ-003 touched in the spec only -->\n")
    git("commit", "-qam", "edit spec")
    (tmp_path / "x.py").write_text("x = 1\n")
    git("add", ".")
    git("commit", "-qm", "code")
    monkeypatch.chdir(tmp_path)
    diff, _, _ = auto_diff(Path("specs/rl.md"))
    assert "x.py" in diff and "specs/rl.md" not in diff


def test_same_identifier_in_same_file_merges_despite_different_wording():
    from spec_council.check import _cluster_scope

    answers = [
        ("a", {"out_of_scope": [{"summary": "Chose time.monotonic() rather than wall-clock time. The spec does not say which clock to use.", "files": ["rate_limiter.py"]}]}),
        ("b", {"out_of_scope": [{"summary": "Used time.monotonic() instead of wall-clock time. This is an unrequested design choice, although it is reasonable.", "files": ["rate_limiter.py"]}]}),
        ("c", {"out_of_scope": [{"summary": "Added a threading.Lock for thread safety", "files": ["rate_limiter.py"]}]}),
    ]
    merged = _cluster_scope(answers)
    assert len(merged) == 2
    assert merged[0]["by"] == ["a", "b"]


def test_arrows_stay_readable_but_tags_do_not():
    from spec_council.check import safe_text

    out = safe_text("allow(user_id: str) -> bool; if a > b <script>x</script>")
    assert "-> bool" in out and "a > b" in out
    assert "<script>" not in out
