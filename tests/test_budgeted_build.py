"""Tests for specs/budgeted-build.md: draft, estimate, lock metadata, actual, calibration."""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from spec_council import actual as act
from spec_council import estimate as est
from spec_council import spec as s
from spec_council.cli import main
from spec_council.draft import DraftError, draft, problems
from spec_council.mcp_server import Server
from spec_council.providers import Provider, make_provider

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "examples" / "agents.mock.toml"
NODE = shutil.which("node")  # found before the fixture narrows PATH

SPEC = """---
id: shop
title: Shop
status: draft
version: 0
---

# Shop

## Goal
A tiny shop.

## Non-goals
- Payments.

## Requirements
- REQ-001: List products.
  - The list shows name and price.
- REQ-002: Add to cart.
  - The cart shows the item.
  - The total updates.
- REQ-003: Checkout summary.
  - Shows items.
  - Shows total.
  - Shows tax.

## Open questions
- None.
"""


class Scripted(Provider):
    """Returns the given answers in order and records the prompts."""

    def __init__(self, answers):
        super().__init__(name="scripted", model="")
        self.answers, self.prompts = list(answers), []

    def complete(self, system, prompt):
        self.prompts.append(prompt)
        self.usage.add(10, 5, 0.01)
        return self.answers.pop(0)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SPEC_COUNCIL_HOME", str(home))
    monkeypatch.delenv("NOETIVUS_PATH", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")  # no `noetivus` command unless a test adds one
    return home


# -- REQ-001..003: draft ---------------------------------------------------------

def test_req001_draft_writes_a_linted_spec_with_open_questions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["draft", "Users can sign up with email. Admins can ban users.", "--config", str(MOCK)]) == 0
    files = list((tmp_path / "specs").glob("*.md"))
    assert len(files) == 1
    spec = s.load(files[0])
    assert [f for f in s.lint(spec) if f.level == "error"] == []
    assert spec.status == "draft" and spec.version == 0
    assert [r.id for r in spec.requirements] == ["REQ-001", "REQ-002"]
    assert all(r.criteria for r in spec.requirements)
    assert any("open question" in h.lower() for h in spec.headings)
    assert problems(spec.body) == []


def test_req001_draft_does_not_overwrite_without_force(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "specs" / "x.md"
    out.parent.mkdir()
    out.write_text("keep")
    assert main(["draft", "Something small.", "--out", str(out), "--config", str(MOCK)]) == 2
    assert out.read_text() == "keep"
    assert main(["draft", "Something small.", "--out", str(out), "--force", "--config", str(MOCK)]) == 0
    assert "REQ-001" in out.read_text()


def test_req001_draft_prints_its_cost(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(["draft", "A counter that resets daily.", "--config", str(MOCK)])
    assert "Cost of this draft:" in capsys.readouterr().out


def test_req001_draft_repairs_once_then_fails_without_writing(tmp_path, monkeypatch):
    bad = "# T\n\n## Goal\nx\n\n## Requirements\n- REQ-001: Do it.\n"  # no criteria, no non-goals, no open questions
    good = "# T\n\n## Goal\nx\n\n## Non-goals\n- y\n\n## Requirements\n- REQ-001: Do it.\n  - Done.\n\n## Open questions\n- None.\n"
    p = Scripted([bad, good])
    result = draft("do it", p)
    assert result.attempts == 2 and "Your previous answer had these problems" in p.prompts[1]
    assert "status: draft" in result.text
    with pytest.raises(DraftError):
        draft("do it", Scripted([bad, bad]))


def test_req001_ambiguity_goes_to_open_questions_prompt():
    from spec_council.draft import DRAFT_SYSTEM
    assert "Never decide something the description leaves open" in DRAFT_SYSTEM


def test_req003_mcp_spec_draft_respects_root_and_arguments(tmp_path):
    srv = Server(tmp_path, MOCK)
    res = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "spec_draft", "arguments": {"description": "A todo list. Items can be done."}}})
    assert not res["result"]["isError"], res
    assert list((tmp_path / "specs").glob("*.md"))
    outside = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "spec_draft", "arguments": {"description": "x.", "path": "../evil.md"}}})
    assert outside["result"]["isError"] and "inside the project" in outside["result"]["content"][0]["text"]
    unknown = srv.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "spec_draft", "arguments": {"description": "x.", "bogus": 1}}})
    assert unknown["result"]["isError"]


# -- REQ-004..008: estimate ------------------------------------------------------

def _spec_file(tmp_path, text=SPEC):
    p = tmp_path / "specs" / "shop.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def test_req004_every_requirement_once_with_ranges_and_total(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert [r.id for r in e.rows] == ["REQ-001", "REQ-002", "REQ-003"]
    assert [r.size for r in e.rows] == ["S", "M", "L"]
    for r in e.rows:
        assert r.usd_p90 > r.usd_p50 > 0
    assert e.base is not None
    assert e.total["usd_p50"] == pytest.approx(e.base.usd_p50 + sum(r.usd_p50 for r in e.rows), abs=1e-3)
    assert e.total["usd_p90"] == pytest.approx(e.base.usd_p90 + sum(r.usd_p90 for r in e.rows), abs=1e-3)
    md = est.to_markdown(e)
    assert "P50" in md and "P90" in md and e.model in md and e.prices_as_of in md
    assert "Cost of this estimate:" in md


def test_req005_same_classes_same_numbers_and_uncalibrated_label(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    a = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    b = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert a.total == b.total
    assert a.calibration == "uncalibrated: based on default figures, not your history"
    assert "uncalibrated" in est.to_markdown(a)


def test_req005_project_table_is_used_and_editable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    table = est.default_table()
    table["source"] = "team"
    agent = table["agents"]["claude-code"]
    for entry in [agent["base"], *agent["sizes"].values()]:
        for q in ("p50", "p90"):
            entry[q] = {k: v * 2 for k, v in entry[q].items()}
    (tmp_path / ".spec-council").mkdir()
    (tmp_path / ".spec-council" / "calibration.json").write_text(json.dumps(table))
    p = _spec_file(tmp_path)
    doubled = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    (tmp_path / ".spec-council" / "calibration.json").unlink()
    base = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert doubled.total["usd_p50"] == pytest.approx(2 * base.total["usd_p50"], abs=1e-3)
    assert doubled.calibration == "custom table (team)"


def test_req006_overhead_uses_past_runs_or_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    o = est.overhead(tmp_path / "runs", est.default_table())
    assert "bundled default" in o["review"]["source"] and o["total_usd"] == pytest.approx(1.45)
    (tmp_path / "runs" / "r1").mkdir(parents=True)
    (tmp_path / "runs" / "r1" / "usage.json").write_text(json.dumps({"calls": 9, "cost_usd": 2.0}))
    (tmp_path / "runs" / "check.json").write_text(json.dumps(
        {"summary": {}, "requirements": [], "usage": {"calls": 3, "cost_usd": 0.5}}))
    o = est.overhead(tmp_path / "runs", est.default_table())
    assert o["review"]["cost_usd"] == 2.0 and "average of 1 past review" in o["review"]["source"]
    assert o["check"]["cost_usd"] == 0.5


def test_req007_saved_with_hash_draft_marked_and_json_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    out = capsys.readouterr().out
    assert "Draft: the spec can still change" in out
    saved = json.loads((tmp_path / "runs" / "estimates" / "shop-v0.json").read_text())
    assert saved["spec"]["requirements_hash"] == s.requirements_hash(s.load(p))
    assert saved["spec"]["locked_hash"] is None
    assert main(["lock", str(p)]) == 0
    capsys.readouterr()
    assert main(["estimate", str(p), "--config", str(MOCK), "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["spec"]["locked_hash"] == s.load(p).meta["locked_hash"]
    assert (tmp_path / "runs" / "estimates" / "shop-v1.json").is_file()


def test_req008_spending_skipped_in_one_line_when_noetivus_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert "noetivus not found" in e.spending["skipped"]
    md = est.to_markdown(e)
    assert "Skipped: noetivus not found" in md


def _fake_noetivus(tmp_path, report):
    """An executable that records its arguments and prints a noetivus-like JSON report."""
    script = tmp_path / "fake-noetivus"
    log = tmp_path / "noetivus-args.json"
    script.write_text(f"""#!{sys.executable}
import json, sys
open({str(log)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")
print(json.dumps({report!r}))
""")
    script.chmod(0o755)
    return script, log


def test_req008_spending_section_from_noetivus_with_upper_bounds(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = {"totals": {"messages": 500}, "costUsd": {"total": 100.0}, "recommendations": [
        {"title": "Re-cache less after breaks", "confidence": "high", "evidence": "e1", "estimateUsd": 30.0},
        {"title": "Subagents on Sonnet", "confidence": "medium", "evidence": "e2", "estimateUsd": 10.0},
        {"title": "Smaller tool output", "confidence": "low", "evidence": "e3", "estimateUsd": 5.0},
        {"title": "Fourth", "confidence": "low", "evidence": "e4", "estimateUsd": 1.0}]}
    fake, log = _fake_noetivus(tmp_path, report)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path, noetivus_path=str(fake))
    items = e.spending["items"]
    assert [i["title"] for i in items] == ["Re-cache less after breaks", "Subagents on Sonnet", "Smaller tool output"]
    assert items[0]["this_build_upper_bound_usd"] == pytest.approx(0.3 * e.total["usd_p50"], abs=0.01)
    assert "upper bound" in est.to_markdown(e)
    assert json.loads(log.read_text().splitlines()[0]) == ["--days", "30", "--json"]


def test_req008_no_sessions_is_reported_as_skipped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake, _ = _fake_noetivus(tmp_path, {"totals": {"messages": 0}, "costUsd": {"total": 0}, "recommendations": []})
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path, noetivus_path=str(fake))
    assert "no Claude Code sessions in the last 30 days" in e.spending["skipped"]


def test_req008_noetivus_location_order(tmp_path, monkeypatch):
    from spec_council import noetivus as noet

    fake, _ = _fake_noetivus(tmp_path, {})
    other = tmp_path / "other"
    shutil.copy(fake, other)
    monkeypatch.setenv("NOETIVUS_PATH", str(other))
    assert noet.locate(str(fake)) == [str(fake)]
    assert noet.locate(None) == [str(other)]
    monkeypatch.delenv("NOETIVUS_PATH")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    shutil.copy(fake, bindir / "noetivus")
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    assert noet.locate(None) == [str(bindir / "noetivus")]


# -- REQ-009: lock records time and branch ----------------------------------------

def test_req009_lock_records_time_zone_and_branch_outside_hash():
    now = datetime(2026, 12, 14, 21, 5, 0, tzinfo=timezone.utc)
    text, spec = s.lock(SPEC, now=now, branch="spec/shop")
    assert spec.meta["locked_at_time"] == "2026-12-14T21:05:00+00:00"
    assert spec.meta["branch"] == "spec/shop"
    _, other = s.lock(SPEC, now=now, branch="main")
    assert other.meta["locked_hash"] == spec.meta["locked_hash"]
    assert not [f for f in s.lint(spec) if "changed after locking" in f.message]


def test_req009_lock_outside_git_records_none(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    assert main(["lock", str(p)]) == 0
    assert s.load(p).meta["branch"] == "none"


# -- REQ-010..014: actual, calibration, agent ------------------------------------

def _git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True)
    (repo / "README.md").write_text("x\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    subprocess.run(["git", "switch", "-qc", "spec/shop"], cwd=repo, check=True)
    return repo


ACTUAL_REPORT = {"tokens": {"input": 30000, "cacheWrite": 500000, "cachedRead": 6000000, "output": 90000},
                 "costUsd": {"total": 4.5}, "totals": {"sessions": 2, "partialSessions": 1, "messages": 120},
                 "models": [{"model": "claude-opus-5-5", "costUsd": 4.5}], "pricing": {"asOf": "2026-12-08"},
                 "sessions": []}


def test_req010_actual_refuses_unlocked_spec(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    with pytest.raises(ValueError, match="locked spec"):
        act.measure(s.load(p), p)


def test_req010_actual_calls_noetivus_with_filters_and_compares(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    assert main(["lock", str(p)]) == 0
    spec = s.load(p)
    assert spec.meta["branch"] == "spec/shop"
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    fake, log = _fake_noetivus(tmp_path, ACTUAL_REPORT)
    a = act.measure(s.load(p), p, noetivus_path=str(fake), project=repo)
    calls = [json.loads(x) for x in log.read_text().splitlines()]
    assert len(calls) == 3  # the build (repo + branch), everything since the lock, reviewer calls
    args = calls[0]
    assert "--branch" not in calls[1] and "--cwd" not in calls[1]
    assert calls[2][calls[2].index("--cwd") + 1].endswith("reviewer-runs")
    assert args[:4] == ["--since", spec.meta["locked_at_time"], "--branch", "spec/shop"]
    assert args[args.index("--cwd") + 1] == str(repo.resolve())
    assert args[-1] == "--json"
    assert a.cost_usd == 4.5 and a.sessions == 2 and a.tokens["cachedRead"] == 6000000
    assert a.ratio == pytest.approx(4.5 / a.estimate["total"]["usd_p50"])
    md = act.to_markdown(a)
    assert "build / P50" in md and "1 session(s) also ran" in md
    assert "Preparation not measured" in md


def test_req010_branch_falls_back_to_spec_branch_when_locked_on_main(tmp_path):
    _, spec = s.lock(SPEC, branch="main")
    assert act.spec_branch(spec, "shop") == ("spec/shop", act.spec_branch(spec, "shop")[1])
    assert "spec/shop" in act.spec_branch(spec, "shop")[1]
    _, spec2 = s.lock(SPEC, branch="feature/x")
    assert act.spec_branch(spec2, "shop") == ("feature/x", None)


def _routing_noetivus(tmp_path, repo_report, all_report, reviewer_report):
    """A fake noetivus that answers per query: the build, everything since the lock, or reviewer calls."""
    script = tmp_path / "routing-noetivus"
    script.write_text(f"""#!{sys.executable}
import json, sys
a = sys.argv[1:]
if "--branch" in a:
    print(json.dumps({repo_report!r}))
elif "--cwd" in a:
    print(json.dumps({reviewer_report!r}))
else:
    print(json.dumps({all_report!r}))
""")
    script.chmod(0o755)
    return script


def _report(sessions, cost):
    return {**ACTUAL_REPORT, "totals": {"sessions": sessions, "partialSessions": 0, "messages": sessions * 10},
            "costUsd": {"total": cost}}


def test_reviewer_calls_run_outside_the_project(tmp_path, monkeypatch, isolated_home):
    seen = tmp_path / "cwd.txt"
    fake = tmp_path / "claude"
    fake.write_text(f"#!/bin/sh\ncat > /dev/null\npwd > {seen}\n"
                    "echo '{\"type\":\"result\",\"is_error\":false,\"result\":\"VERDICT: APPROVE\",\"total_cost_usd\":0.01,\"usage\":{}}'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SPEC_COUNCIL_CLAUDE_BIN", str(fake))
    monkeypatch.chdir(tmp_path)
    make_provider("claude-cli", "").complete("sys", "prompt")
    assert Path(seen.read_text().strip()).resolve() == (isolated_home / "reviewer-runs").resolve()


def test_actual_reports_reviewer_and_outside_spend(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    assert main(["lock", str(p)]) == 0
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    # The case found on a real run: the build ran from the home folder, so the
    # repository shows only a little, and most of the spend is outside it.
    fake = _routing_noetivus(tmp_path, _report(1, 0.40), _report(4, 9.70), _report(2, 0.30))
    a = act.measure(s.load(p), p, noetivus_path=str(fake), project=repo)
    assert a.cost_usd == pytest.approx(0.40)
    assert a.reviewer_sessions == 2 and a.reviewer_usd == pytest.approx(0.30)
    assert a.outside_sessions == 1 and a.outside_usd == pytest.approx(9.00)
    md = act.to_markdown(a)
    assert "reviewer calls since the lock: $0.30" in md
    assert "$9.00 was spent in 1 other Claude Code session(s)" in md
    with pytest.raises(ValueError, match="build probably ran from another folder"):
        act.calibrate(a, project=repo)
    assert "Calibration history: 1 build(s)" in act.calibrate(a, project=repo, force=True)


def test_actual_no_outside_warning_when_everything_is_accounted_for(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    assert main(["lock", str(p)]) == 0
    fake = _routing_noetivus(tmp_path, _report(2, 5.0), _report(4, 5.3), _report(2, 0.3))
    a = act.measure(s.load(p), p, noetivus_path=str(fake), project=repo)
    assert a.outside_sessions == 0 and a.outside_usd == pytest.approx(0, abs=1e-9)
    assert "outside this repository. It is not counted" not in act.to_markdown(a)


def test_window_ends_at_last_commit_on_the_spec_branch(tmp_path, monkeypatch):
    import time
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    assert main(["lock", str(p)]) == 0
    fake, log = _fake_noetivus(tmp_path, ACTUAL_REPORT)
    # No commit after the lock yet: measure up to now, and say why.
    a = act.measure(s.load(p), p, noetivus_path=str(fake), project=repo)
    assert a.until is None and "no commit on spec/shop after the lock" in a.until_source
    assert "--until" not in json.loads(log.read_text().splitlines()[0])
    # The build ends with a commit: that is where the window ends.
    time.sleep(1.1)
    (repo / "app.py").write_text("print('x')\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "REQ-001: app"], cwd=repo, check=True)
    last = subprocess.run(["git", "log", "-1", "--format=%cI"], cwd=repo, capture_output=True, text=True).stdout.strip()
    log.write_text("")
    a = act.measure(s.load(p), p, noetivus_path=str(fake), project=repo)
    assert a.until == last and a.until_source == "last commit on spec/shop"
    for call in log.read_text().splitlines():  # build, all since lock, reviewers: same window
        args = json.loads(call)
        assert args[args.index("--until") + 1] == last
    assert "Window ends: last commit on spec/shop" in act.to_markdown(a)
    # --until now and an explicit --until override it.
    assert act.measure(s.load(p), p, until="now", noetivus_path=str(fake), project=repo).until is None
    given = act.measure(s.load(p), p, until="2026-12-31", noetivus_path=str(fake), project=repo)
    assert given.until == "2026-12-31" and given.until_source == "given with --until"


def test_spending_leaves_out_tips_worth_nothing_on_this_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = {"totals": {"messages": 50}, "costUsd": {"total": 100.0}, "recommendations": [
        {"title": "Zero", "confidence": "high", "evidence": "e0", "estimateUsd": 0.0},
        {"title": "A", "confidence": "high", "evidence": "e1", "estimateUsd": 30.0},
        {"title": "B", "confidence": "low", "evidence": "e2", "estimateUsd": 10.0},
        {"title": "C", "confidence": "low", "evidence": "e3", "estimateUsd": 5.0}]}
    fake, _ = _fake_noetivus(tmp_path, report)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path, noetivus_path=str(fake))
    assert [i["title"] for i in e.spending["items"]] == ["A", "B", "C"]
    assert "$0.00 on this build" not in est.to_markdown(e)


def _record(repo, p, fake, version_label):
    a = act.measure(s.load(p), p, noetivus_path=str(fake), project=repo)
    return act.calibrate(a, project=repo)


def test_req011_calibration_threshold_replace_and_personal_table(tmp_path, monkeypatch, isolated_home):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    fake, _ = _fake_noetivus(tmp_path, ACTUAL_REPORT)
    messages = []
    for i in range(5):
        assert main(["lock", str(p)]) == 0
        assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
        messages.append(_record(repo, p, fake, i))
        if i == 0:
            # Calibrating the same version again replaces it instead of counting twice.
            again = _record(repo, p, fake, i)
            assert "Replaced the earlier entry" in again and "1 build(s)" in again
    assert "4 more needed" in messages[0]
    # The SPEC fixture has no started_at_time, so none of these builds measured preparation.
    assert "calibrated on 5 of your builds (5 without preparation, may run low)" in messages[-1]
    hist = json.loads((isolated_home / "calibration-history.json").read_text())
    assert len(hist["builds"]) == 5
    assert set(hist["builds"][0]) == {"spec", "version", "project", "agent", "sizes", "tokens",
                                             "cost_usd", "prep_usd", "build_usd", "complete", "model", "date", "stopped", "spec_finished"}
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=repo)
    assert e.calibration == "calibrated on 5 of your builds (5 without preparation, may run low)"
    for r in e.rows:
        assert all(r.tokens_p90[k] >= r.tokens_p50[k] for k in r.tokens_p50)


def test_req011_personal_table_scales_by_median_ratio():
    tab = est.default_table()["agents"]["claude-code"]
    sizes, base = tab["sizes"], tab["base"]
    expected = {k: base["p50"][k] + sizes["M"]["p50"][k] for k in base["p50"]}
    builds = [{"sizes": {"M": 1}, "tokens": {k: v * f for k, v in expected.items()}, "model": "m"}
              for f in (1, 2, 2, 2, 3)]
    table = act.personal_table(builds, "claude-code")
    mine = table["agents"]["claude-code"]
    assert mine["sizes"]["M"]["p50"]["output"] == sizes["M"]["p50"]["output"] * 2
    assert mine["base"]["p50"]["output"] == base["p50"]["output"] * 2  # base scaled by the same factor
    assert mine["sizes"]["M"]["p90"]["output"] >= mine["sizes"]["M"]["p50"]["output"]
    assert table["schema_version"] == 2


def test_req012_and_req013_skills_describe_branch_and_approval_stop():
    implement = (ROOT / "skills" / "implement" / "SKILL.md").read_text()
    assert "spec/<id>" in implement and "ask the user before switching" in implement
    build = (ROOT / "skills" / "build" / "SKILL.md").read_text()
    for step in ("draft", "lock", "estimate", "STOP and wait for approval", "/spec-council:check", "actual"):
        assert step in build, step
    assert "Never push" in build and "AI attribution" in build
    assert "git rev-parse --show-prefix" in build and "do not work around it with `cd`" in build
    assert "git rev-parse --show-prefix" in implement


def test_req014_agent_field_and_unknown_agent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert e.as_dict()["agent"] == "claude-code"
    with pytest.raises(est.EstimateError, match="not reused for other agents"):
        est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path, agent="codex")


@pytest.mark.skipif(not os.environ.get("NOETIVUS_E2E") or not NODE,
                    reason="set NOETIVUS_E2E=/path/to/noetivus to run against the real noetivus")
def test_end_to_end_with_real_noetivus(tmp_path, monkeypatch):
    """Real noetivus over a synthetic Claude Code transcript in this repo, on the spec branch."""
    monkeypatch.setenv("SPEC_COUNCIL_NODE_BIN", NODE)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    assert main(["lock", str(p)]) == 0
    assert main(["estimate", str(p), "--config", str(MOCK), "--noetivus", os.environ["NOETIVUS_E2E"]]) == 0
    saved = json.loads((repo / "runs" / "estimates" / "shop-v1.json").read_text())
    assert saved["prices"]["source"] == "noetivus built-in prices"
    locked = datetime.fromisoformat(s.load(p).meta["locked_at_time"])
    projects = tmp_path / "claude" / "projects" / "p"
    projects.mkdir(parents=True)
    usage = {"input_tokens": 1000, "cache_creation_input_tokens": 20000, "cache_read_input_tokens": 100000,
             "output_tokens": 2000}
    lines = []
    for i, branch in enumerate(["spec/shop", "spec/shop", "main"]):
        t = locked.astimezone(timezone.utc).replace(microsecond=0)
        stamp = (t.timestamp() + 60 * (i + 1))
        lines.append({"type": "assistant", "sessionId": "s1", "cwd": str(repo), "gitBranch": branch,
                      "timestamp": datetime.fromtimestamp(stamp, timezone.utc).isoformat().replace("+00:00", "Z"),
                      "message": {"id": f"m{i}", "model": "claude-opus-5-5", "content": [], "usage": usage}})
    (projects / "s1.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    a = act.measure(s.load(p), p, noetivus_path=os.environ["NOETIVUS_E2E"], project=repo)
    assert a.messages == 2 and a.sessions == 1 and a.partial_sessions == 1
    assert a.tokens["cachedRead"] == 200000
    assert a.cost_usd > 0 and a.estimate is not None


# -- estimate-model-v2 -----------------------------------------------------------

REAL_BUILDS = [  # (sizes, measured cost on claude-opus-5-5), December 2026, from the calibration history
    ({"S": 4, "XS": 1}, 0.5373),          # CLI todo app (build only)
    ({"S": 6, "XS": 3}, 0.4431),          # CSV export in Launch Risk Radar (build only)
    ({"M": 5, "S": 3, "XS": 3}, 1.0199),  # JS/TS import following in code-council (preparation + build)
    ({"S": 3, "M": 3, "XS": 2}, 0.7226),  # weather CLI with Open-Meteo (build only)
    ({"S": 3, "XS": 5}, 0.4375),          # wc-like script (preparation + build)
]


def _p50_for(sizes):
    from spec_council import pricing
    tab = est.default_table()["agents"]["claude-code"]
    prices = pricing.bundled()
    total = prices.cost(tab["model"], tab["base"]["p50"])
    for size, n in sizes.items():
        total += n * prices.cost(tab["model"], tab["sizes"][size]["p50"])
    return total


@pytest.mark.parametrize("sizes,measured", REAL_BUILDS)
def test_v2_req002_defaults_within_factor_two_of_real_builds(sizes, measured):
    p50 = _p50_for(sizes)
    assert measured / 2 <= p50 <= measured * 2, (sizes, p50, measured)


def test_v2_req002_table_says_where_figures_come_from_and_p90_spread():
    table = est.default_table()
    note = table["note"]
    assert "five real Claude Code builds" in note and "claude-opus-5-5" in note and "not yet represented" in note
    assert "leave-one-out" in note
    tab = table["agents"]["claude-code"]
    for entry in [tab["base"], *tab["sizes"].values()]:
        for k, v in entry["p50"].items():
            assert entry["p90"][k] >= 2.5 * v - 1


def test_v2_req001_base_row_in_report_and_json_and_schema1_still_read(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    md = est.to_markdown(e)
    assert "| Base | Build session (once) |" in md
    assert md.index("| Base |") < md.index("| REQ-001 |")
    assert e.as_dict()["base"]["usd_p50"] > 0
    old = est.default_table()
    del old["agents"]["claude-code"]["base"]
    old["schema_version"], old["source"] = 1, "old"
    (tmp_path / ".spec-council").mkdir()
    (tmp_path / ".spec-council" / "calibration.json").write_text(json.dumps(old))
    e1 = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert e1.base is None
    assert e1.total["usd_p50"] == pytest.approx(sum(r.usd_p50 for r in e1.rows), abs=1e-3)


def test_v2_req003_draft_and_new_record_start_and_lock_keeps_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["draft", "A counter. It resets daily.", "--config", str(MOCK)]) == 0
    drafted = next((tmp_path / "specs").glob("*.md"))
    started = s.load(drafted).meta["started_at_time"]
    assert datetime.fromisoformat(started).tzinfo is not None  # ISO 8601 with zone
    assert main(["lock", str(drafted)]) == 0
    assert s.load(drafted).meta["started_at_time"] == started
    assert main(["new", "Something else"]) == 0
    assert "started_at_time" in s.load(tmp_path / "specs" / "something-else.md").meta
    a = s.parse(SPEC)
    b = s.parse(SPEC.replace("version: 0", "version: 0\nstarted_at_time: 2026-12-15T01:00:00+01:00"))
    assert s.requirements_hash(a) == s.requirements_hash(b)  # not part of the hash


def _prep_noetivus(tmp_path, prep, build, all_, reviewer):
    """Fake noetivus: build (has --branch), reviewer (reviewer-runs folder), preparation (repo folder), all."""
    script = tmp_path / "prep-noetivus"
    log = tmp_path / "prep-args.json"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        f"open({str(log)!r}, 'a').write(json.dumps(a) + '\\n')\n"
        f"if '--branch' in a: print(json.dumps({build!r}))\n"
        f"elif '--cwd' in a and 'reviewer-runs' in ' '.join(a): print(json.dumps({reviewer!r}))\n"
        f"elif '--cwd' in a: print(json.dumps({prep!r}))\n"
        f"else: print(json.dumps({all_!r}))\n")
    script.chmod(0o755)
    return script, log


def test_v2_req004_req005_preparation_and_total(tmp_path, monkeypatch, isolated_home):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    started = "2026-12-15T04:10:00+01:00"
    p = _spec_file(repo, SPEC.replace("version: 0", f"version: 0\nstarted_at_time: {started}"))
    assert main(["lock", str(p)]) == 0
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    spec = s.load(p)
    prep = {**_report(1, 0.20), "tokens": {"input": 10, "cacheWrite": 5000, "cachedRead": 200000, "output": 2000}}
    fake, log = _prep_noetivus(tmp_path, prep, _report(1, 0.40), _report(3, 0.90), _report(1, 0.30))
    a = act.measure(spec, p, noetivus_path=str(fake), project=repo)
    calls = [json.loads(x) for x in log.read_text().splitlines()]
    prep_call = next(c for c in calls if c[:2] == ["--since", started])
    assert prep_call[prep_call.index("--until") + 1] == spec.meta["locked_at_time"]
    assert "--branch" not in prep_call and "--cwd" in prep_call  # any branch, this repository
    assert a.prep_usd == pytest.approx(0.20) and a.cost_usd == pytest.approx(0.40)
    assert a.total_usd == pytest.approx(0.60)
    assert a.ratio == pytest.approx(0.60 / a.estimate["total"]["usd_p50"])
    md = act.to_markdown(a)
    assert "Total $0.60" in md and "preparation $0.20" in md and "total / P50" in md
    act.calibrate(a, project=repo)
    entry = json.loads((isolated_home / "calibration-history.json").read_text())["builds"][-1]
    assert entry["cost_usd"] == pytest.approx(0.60)
    assert entry["prep_usd"] == pytest.approx(0.20) and entry["build_usd"] == pytest.approx(0.40)
    assert entry["tokens"]["cachedRead"] == ACTUAL_REPORT["tokens"]["cachedRead"] + 200000


def test_v2_req006_default_overhead_from_real_runs():
    o = est.default_table()["overhead_default"]
    assert o["review"]["cost_usd"] == 1.1 and o["check"]["cost_usd"] == 0.35


# -- estimate-defaults-five-builds ----------------------------------------------

@pytest.mark.parametrize("sizes,measured", REAL_BUILDS)
def test_five_req001_defaults_within_25_percent(sizes, measured):
    p50 = _p50_for(sizes)
    assert abs(p50 / measured - 1) <= 0.25, (sizes, p50, measured)


def test_five_req001_small_requirements_add_little_and_m_about_ten_cents():
    from spec_council import pricing
    tab = est.default_table()["agents"]["claude-code"]
    cost = lambda e: pricing.bundled().cost(tab["model"], e["p50"])
    assert cost(tab["sizes"]["XS"]) <= 0.01 and cost(tab["sizes"]["S"]) <= 0.015
    assert 0.08 <= cost(tab["sizes"]["M"]) <= 0.12
    assert 0.40 <= cost(tab["base"]) <= 0.52


def test_five_req002_complete_flag():
    assert act.is_complete({"prep_usd": 0.2}) and not act.is_complete({"prep_usd": None})
    assert not act.is_complete({})  # entries from before 0.7.0
    assert act.is_complete({"complete": True}) and not act.is_complete({"complete": False, "prep_usd": 0.1})


def _entry(f, prep):
    tab = est.default_table()["agents"]["claude-code"]
    expected = {k: tab["base"]["p50"][k] + tab["sizes"]["M"]["p50"][k] for k in tab["base"]["p50"]}
    e = {"sizes": {"M": 1}, "tokens": {k: int(v * f) for k, v in expected.items()}, "model": "m", "agent": "claude-code"}
    if prep:
        e["prep_usd"] = 0.2
    return e


def test_five_req003_mixed_history_uses_all_and_says_so():
    builds = [_entry(1, True), _entry(1, True), _entry(0.5, False), _entry(0.5, False), _entry(0.5, False)]
    table = act.personal_table(builds, "claude-code")
    mine = table["agents"]["claude-code"]
    assert mine["builds"] == 5 and mine["without_preparation"] == 3
    assert est.calibration_label(table, mine) == "calibrated on 5 of your builds (3 without preparation, may run low)"


def test_five_req003_enough_complete_entries_leave_the_rest_out():
    builds = [_entry(2, True) for _ in range(5)] + [_entry(0.5, False) for _ in range(3)]
    table = act.personal_table(builds, "claude-code")
    mine = table["agents"]["claude-code"]
    assert mine["builds"] == 5 and mine["without_preparation"] == 0
    assert mine["factors"]["p50"]["output"] == pytest.approx(2, rel=0.01)  # only the complete builds
    assert est.calibration_label(table, mine) == "calibrated on 5 of your builds"


# -- small-spec-economy ----------------------------------------------------------

def test_economy_req001_locked_estimate_reuses_draft_sizes_without_model_call(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    assert main(["estimate", str(p), "--config", str(MOCK), "--json"]) == 0
    draft = json.loads(capsys.readouterr().out)
    assert draft["sizes_from"] is None and draft["usage"]["calls"] >= 1
    assert main(["lock", str(p)]) == 0
    capsys.readouterr()
    assert main(["estimate", str(p), "--config", str(MOCK), "--json"]) == 0
    locked = json.loads(capsys.readouterr().out)
    assert locked["sizes_from"] == "shop-v0.json"
    assert locked["usage"]["calls"] == 0
    assert [r["size"] for r in locked["requirements"]] == [r["size"] for r in draft["requirements"]]
    assert main(["estimate", str(p), "--config", str(MOCK), "--json", "--resize"]) == 0
    assert json.loads(capsys.readouterr().out)["sizes_from"] is None


def test_economy_req001_changed_requirements_are_sized_again(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    p.write_text(SPEC.replace("- REQ-001: List products.", "- REQ-001: List products, sorted by price."))
    capsys.readouterr()
    assert main(["estimate", str(p), "--config", str(MOCK), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sizes_from"] is None


def test_economy_req002_small_spec_flagged_with_advice(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    e = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path)
    assert e.total["usd_p50"] < 1.0
    assert e.economy["small"] is True and e.economy["saving_usd"] > 0
    md = est.to_markdown(e)
    assert "Small spec (P50 under $1.00)" in md and "--mode auto" in md
    big = est.estimate(s.load(p), p, make_provider("mock", ""), project=tmp_path, small_below=0.10, resize=True)
    assert big.economy["small"] is False and "Small spec" not in est.to_markdown(big)


def test_economy_req002_threshold_from_config(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(MOCK.read_text() + "\n[economy]\nsmall_below = 0.05\n")
    assert main(["estimate", str(p), "--config", str(cfg), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["economy"]["small"] is False and out["economy"]["small_below"] == 0.05


def test_economy_req003_check_auto_mode(tmp_path, monkeypatch):
    from spec_council.cli import _check_mode
    monkeypatch.chdir(tmp_path)
    p = _spec_file(tmp_path)
    spec = s.load(p)
    assert _check_mode("auto", spec, p)[0] == "council"  # no saved estimate
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    mode, why = _check_mode("auto", spec, p)
    assert mode == "single" and "small" in why
    assert _check_mode("council", spec, p) == ("council", "")
    saved = tmp_path / "runs" / "estimates" / "shop-v0.json"
    data = json.loads(saved.read_text())
    data["economy"]["small"] = False
    saved.write_text(json.dumps(data))
    assert _check_mode("auto", spec, p)[0] == "council"


def test_economy_req003_check_report_says_which_mode(tmp_path, monkeypatch, capsys):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    p = _spec_file(repo)
    assert main(["estimate", str(p), "--config", str(MOCK)]) == 0
    (repo / "app.py").write_text("print('shop')\n")
    capsys.readouterr()
    assert main(["check", str(p), "--config", str(MOCK), "--mode", "auto", "--worktree"]) == 0
    out = capsys.readouterr()
    assert "mode: single - auto: the estimate marks this spec small" in out.err
    assert out.out.startswith("_Check mode: single (auto:")


def test_economy_req004_default_single_checker_is_sonnet():
    from spec_council.council import DEFAULT_CONFIG, load_checkers
    import tomllib
    cfg = tomllib.loads(DEFAULT_CONFIG)
    assert cfg["check"] == {"provider": "claude-cli", "model": "sonnet"}
    checkers = load_checkers(None, "single")
    assert len(checkers) == 1 and checkers[0].provider.model == "sonnet"
    assert len(load_checkers(None, "council")) == 3


def test_economy_req005_skills_use_the_flow():
    build = (ROOT / "skills" / "build" / "SKILL.md").read_text()
    assert build.index("**Size it.**") < build.index("**Lock.**")
    assert "small spec, skip the review" in build and "--mode auto" in build
    check = (ROOT / "skills" / "check" / "SKILL.md").read_text()
    assert "check <spec> --mode auto" in check
