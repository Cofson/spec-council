"""JSON contract (specs/json-contract.md, docs/json-contract.md)."""

import json
from pathlib import Path

import pytest

from spec_council import __version__
from spec_council.cli import main

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "examples" / "agents.mock.toml"

SPEC = """---
id: shop
title: Shop
status: draft
version: 0
---

# Shop

## Non-goals
- Payments.

## Requirements
- REQ-001: List products.
  - Shows name and price.
- REQ-002: Add to cart.
  - Cart count goes up.

## Open questions
- Guest checkout?
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEC_COUNCIL_HOME", str(tmp_path / "home"))
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "shop.md").write_text(SPEC)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr().out
    doc = json.loads(out)  # exactly one JSON document on stdout
    return code, doc


def envelope(doc, kind):
    assert doc["kind"] == f"spec-council-{kind}"
    assert doc["schema_version"] == 1 and doc["tool_version"] == __version__


def test_req001_error_envelope(project, capsys):
    code, doc = run(capsys, "show", "nope", "--json")
    assert code == 1
    envelope(doc, "error")
    assert doc["command"] == "show" and "nope" in doc["error"]


def test_req002_draft_json(project, capsys):
    code, doc = run(capsys, "draft", "A todo list. Items can be done.", "--config", str(MOCK), "--json")
    assert code == 0
    envelope(doc, "draft")
    assert doc["file"].startswith("specs/") and Path(doc["file"]).is_file()
    assert doc["status"] == "draft" and doc["version"] == 0 and doc["attempts"] == 1
    assert [r["id"] for r in doc["requirements"]] == ["REQ-001", "REQ-002"]
    assert all(isinstance(r["criteria"], list) and r["criteria"] for r in doc["requirements"])
    assert doc["open_questions"] == [] and doc["usage"]["calls"] == 1

    code, doc = run(capsys, "draft", "A todo list. Items can be done.", "--config", str(MOCK), "--json")
    assert code == 2
    envelope(doc, "error")
    assert doc["code"] == "exists" and "nothing was overwritten" in doc["error"]


def test_req002_draft_failed_json(project, capsys, monkeypatch):
    from spec_council import council
    from spec_council.providers import Usage

    class Bad:
        usage = Usage()

        def complete(self, system, prompt):
            self.usage.add(10, 10, 0.001)
            return "# T\n\n## Requirements\n- REQ-001: x.\n"

    monkeypatch.setattr(council, "load_editor", lambda cfg: Bad())
    import spec_council.cli as cli
    monkeypatch.setattr(cli, "load_editor", lambda cfg: Bad(), raising=False)
    code, doc = run(capsys, "draft", "x", "--json")
    assert code == 1 and doc["code"] == "draft_failed"
    assert doc["problems"] and Path(doc["saved"]).is_file() and doc["usage"]["calls"] == 2


def test_req003_lint_and_lock_json(project, capsys):
    code, doc = run(capsys, "lint", "specs/shop.md", "--json")
    assert code == 0
    envelope(doc, "lint")
    assert doc["id"] == "shop" and doc["requirements"] == 2 and doc["errors"] == 0
    assert isinstance(doc["findings"], list)

    (project / "specs" / "bad.md").write_text("# Bad\n")
    code, doc = run(capsys, "lint", "specs/bad.md", "--json")
    assert code == 1 and doc["errors"] >= 1
    assert {"level", "message", "line"} <= set(doc["findings"][0])

    code, doc = run(capsys, "lock", "specs/shop.md", "--json")
    assert code == 0
    envelope(doc, "lock")
    assert doc["version"] == 1 and len(doc["locked_hash"]) == 16 and doc["locked_at_time"]


def test_req004_specs_show_calibration(project, capsys):
    code, doc = run(capsys, "specs", "--json")
    assert code == 0
    envelope(doc, "specs")
    assert doc["project"] == str(project)
    shop = doc["specs"][0]
    assert shop["id"] == "shop" and shop["stage"] == "draft" and shop["estimate"] is None

    main(["lock", "specs/shop.md"])
    main(["estimate", "specs/shop.md", "--config", str(MOCK)])
    capsys.readouterr()
    code, doc = run(capsys, "specs", "--json")
    assert doc["specs"][0]["stage"] == "estimated" and doc["specs"][0]["estimate"]["usd_p50"] > 0

    for ref in ("shop", "specs/shop.md"):
        code, doc = run(capsys, "show", ref, "--json")
        assert code == 0
        envelope(doc, "show")
        assert doc["open_questions"] == ["Guest checkout?"]
        assert [r["size"] is not None for r in doc["requirements"]] == [True, True]
        assert doc["estimate"]["base"] and doc["actual"] is None

    code, doc = run(capsys, "calibration", "--json")
    assert code == 0
    envelope(doc, "calibration")
    assert doc["builds"] == [] and doc["source"] == "default" and doc["mean_abs_error"] is None


def test_req004_text_modes(project, capsys):
    assert main(["specs"]) == 0 and "shop" in capsys.readouterr().out
    assert main(["show", "shop"]) == 0 and "Guest checkout?" in capsys.readouterr().out
    assert main(["calibration"]) == 0 and "Table: default" in capsys.readouterr().out


def test_req001_estimate_json_has_tool_version(project, capsys):
    code, doc = run(capsys, "estimate", "specs/shop.md", "--config", str(MOCK), "--json")
    assert code == 0 and doc["kind"] == "spec-council-estimate" and doc["tool_version"] == __version__
    assert Path(doc["saved"]).is_file()


def test_req005_docs():
    contract = (ROOT / "docs" / "json-contract.md").read_text()
    for cmd in ("specs --json", "show <id or file> --json", "calibration --json", "draft", "lint <spec> --json",
                "lock <spec> --json", "estimate <spec> --json", "actual <spec> --json", "schema_version",
                "spec-council-error", "exists", "draft_failed"):
        assert cmd in contract
    assert "docs/json-contract.md" in (ROOT / "README.md").read_text()


def test_slugify_keeps_accented_letters():
    from spec_council.spec import slugify
    assert slugify("Aplikacija za praćenje treninga") == "aplikacija-za-pracenje-treninga"
    assert slugify("Đački dnevnik: šta, čemu, žurka") == "djacki-dnevnik-sta-cemu-zurka"
    assert slugify("Café Straße") == "cafe-strasse"
    assert slugify("Купить") == "spec"  # no Latin letters: fall back as before
    assert slugify("Plain ASCII title 2") == "plain-ascii-title-2"
