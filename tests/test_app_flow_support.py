"""answer, budget --json, guard --json, dashboard removal (specs/app-flow-support.md)."""

import json
import subprocess
from pathlib import Path

import pytest

from spec_council import __version__
from spec_council.cli import main

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "examples" / "agents.mock.toml"

SPEC = """---
id: wc
title: Word count
status: draft
version: 0
started_at_time: 2026-12-26T10:00:00+01:00
---

# Word count

## Goal
Count words.

## Non-goals
- Unicode tricks.

## Requirements
- REQ-001: Count words in a file.
  - Prints the count.

## Open questions
- Should it read stdin?
- Which output formats?
"""


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEC_COUNCIL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    r = tmp_path / "proj"
    (r / "specs").mkdir(parents=True)
    (r / "specs" / "wc.md").write_text(SPEC)
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "init")
    monkeypatch.chdir(r)
    return r


def run(capsys, *argv, stdin=None, monkeypatch=None):
    if stdin is not None:
        import io
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def test_req001_answer_folds_answers(repo, capsys, monkeypatch):
    answers = json.dumps([{"question": "Should it read stdin?", "answer": "Yes, when no file is given."},
                          {"question": "Which output formats?", "answer": ""}])
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", "-", "--config", str(MOCK), "--json",
                    stdin=answers, monkeypatch=monkeypatch)
    assert code == 0, doc
    assert doc["kind"] == "spec-council-answer" and doc["tool_version"] == __version__
    assert doc["answered"] == 1 and doc["open_questions"] == ["Which output formats?"]
    assert [r["id"] for r in doc["requirements"]] == ["REQ-001", "REQ-002"]
    assert doc["status"] == "draft" and doc["version"] == 0 and doc["usage"]["calls"] == 1
    text = (repo / "specs" / "wc.md").read_text()
    assert "started_at_time: 2026-12-26T10:00:00+01:00" in text and "id: wc" in text
    assert "Should it read stdin?" not in text.split("## Open questions")[1]


def test_req001_answer_object_form_and_file(repo, capsys):
    f = repo / "a.json"
    f.write_text(json.dumps({"Which output formats?": "Plain text and JSON."}))
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", str(f), "--config", str(MOCK), "--json")
    assert code == 0 and doc["open_questions"] == ["Should it read stdin?"]


def test_req001_answer_refusals(repo, capsys):
    f = repo / "a.json"
    f.write_text(json.dumps({"Not asked?": "x"}))
    before = (repo / "specs" / "wc.md").read_text()
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", str(f), "--config", str(MOCK), "--json")
    assert code == 1 and "Not an open question" in doc["error"]
    f.write_text("not json")
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", str(f), "--json")
    assert code == 1 and "not valid JSON" in doc["error"]
    f.write_text(json.dumps({"Should it read stdin?": "   "}))
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", str(f), "--config", str(MOCK), "--json")
    assert code == 1 and "No answers" in doc["error"]
    assert (repo / "specs" / "wc.md").read_text() == before
    main(["lock", "specs/wc.md"])
    capsys.readouterr()
    f.write_text(json.dumps({"Should it read stdin?": "yes"}))
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", str(f), "--config", str(MOCK), "--json")
    assert code == 1 and "locked" in doc["error"]


def test_req001_answer_failed_keeps_spec(repo, capsys, monkeypatch):
    from spec_council import council
    from spec_council.providers import Usage

    class Bad:
        usage = Usage()

        def complete(self, system, prompt):
            self.usage.add(10, 10, 0.001)
            return "# T\n\n## Requirements\n- REQ-001: x.\n"

    monkeypatch.setattr(council, "load_editor", lambda cfg: Bad())
    before = (repo / "specs" / "wc.md").read_text()
    f = repo / "a.json"
    f.write_text(json.dumps({"Should it read stdin?": "yes"}))
    code, doc = run(capsys, "answer", "specs/wc.md", "--answers", str(f), "--json")
    assert code == 1 and doc["code"] == "draft_failed" and Path(doc["saved"]).is_file()
    assert (repo / "specs" / "wc.md").read_text() == before


def test_req002_budget_json(repo, capsys):
    code, doc = run(capsys, "budget", "specs/wc.md", "--json")
    assert code == 1 and doc["kind"] == "spec-council-error" and "locked spec" in doc["error"]
    main(["lock", "specs/wc.md"])
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "lock")
    capsys.readouterr()
    code, doc = run(capsys, "budget", "specs/wc.md", "--json")
    assert code == 0, doc
    assert doc["kind"] == "spec-council-budget" and doc["state"] == "none" and doc["stem"] == "wc-v1"
    assert doc["guard_installed"] is False
    code, doc = run(capsys, "budget", "specs/wc.md", "--set", "2.50", "--json")
    assert code == 0, doc
    assert doc["state"] == "ok" and doc["budget_usd"] == 2.5 and doc["spent_usd"] == 0
    assert doc["requirements"] == 1 and doc["finished"] == [] and doc["message"]
    code, doc = run(capsys, "budget", "specs/wc.md", "--json")
    assert doc["budget_usd"] == 2.5 and doc["message"] is None and doc["stopped_at"] is None


def test_req003_guard_json(repo, capsys):
    code, doc = run(capsys, "guard", "status", "--json")
    assert code == 0 and doc["kind"] == "spec-council-guard" and doc["installed"] is False
    code, doc = run(capsys, "guard", "install", "--json")
    assert code == 0 and doc["installed"] is True and doc["message"]
    assert Path(doc["repository"]) == repo.resolve()
    assert run(capsys, "guard", "status", "--json")[1]["installed"] is True
    code, doc = run(capsys, "guard", "uninstall", "--json")
    assert doc["installed"] is False


def test_req004_dashboard_removed(capsys):
    with pytest.raises(SystemExit):
        main(["serve"])
    assert not (ROOT / "src" / "spec_council" / "server.py").exists()
    assert not (ROOT / "src" / "spec_council" / "web").exists()
    assert "Noetivus app" in (ROOT / "README.md").read_text()


def test_req005_hygiene_and_docs():
    assert not (ROOT / "build").exists() or not any((ROOT / "build").rglob("*.py"))
    assert "build/" in (ROOT / ".gitignore").read_text()
    contract = (ROOT / "docs" / "json-contract.md").read_text()
    for needle in ("answer <spec> --answers FILE --json", "budget <spec>", "guard install | uninstall | status --json",
                   "unavailable"):
        assert needle in contract
    for f in (".claude-plugin/plugin.json", "directory/.claude-plugin/plugin.json"):
        assert json.loads((ROOT / f).read_text())["version"] == __version__
