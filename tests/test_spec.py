from datetime import date
from pathlib import Path

import pytest

from spec_council import spec as s
from spec_council.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

GOOD = """---
title: Demo
status: draft
version: 0
---

# Demo

## Non-goals
- Nothing fancy.

## Requirements
- REQ-001: Do A.
  - A is visible.
- **REQ-002**: Do B.
  - B is fast.
  - B is logged.
- REQ-003 Do C without criteria.

Some prose after.
"""


def test_parse_requirements_and_criteria():
    spec = s.parse(GOOD)
    assert [r.id for r in spec.requirements] == ["REQ-001", "REQ-002", "REQ-003"]
    assert spec.requirements[1].text == "Do B."
    assert spec.requirements[1].criteria == ["B is fast.", "B is logged."]
    assert spec.requirements[2].criteria == []
    assert spec.title == "Demo" and spec.status == "draft" and spec.version == 0


def test_line_numbers_count_frontmatter():
    spec = s.parse(GOOD)
    lines = GOOD.splitlines()
    assert lines[spec.requirements[0].line - 1].startswith("- REQ-001")


def test_lint_flags_problems():
    findings = s.lint(s.parse("# T\n\n- REQ-001: A\n- REQ-001: B\n- REQ-002:\n"))
    msgs = [str(f) for f in findings]
    assert any("used twice" in m for m in msgs)
    assert any("REQ-002 has no text" in m for m in msgs)
    assert any("Non-goals" in m for m in msgs)
    assert any("no acceptance criteria" in m for m in msgs)


def test_lint_no_requirements_is_error():
    findings = s.lint(s.parse("# Title\n\nJust prose.\n"))
    assert any(f.level == "error" and "No requirements" in f.message for f in findings)


def test_lock_bumps_version_and_detects_later_changes():
    text, spec = s.lock(GOOD, today=date(2026, 12, 12))
    assert spec.status == "locked" and spec.version == 1
    assert spec.meta["locked_at"] == "2026-12-12"
    assert not [f for f in s.lint(spec) if "changed after locking" in f.message]
    # prose edits keep the lock valid
    assert s.requirements_hash(s.parse(text.replace("Some prose", "Other prose"))) == spec.meta["locked_hash"]
    # requirement edits break it
    changed = s.parse(text.replace("Do A.", "Do A twice."))
    assert any("changed after locking" in f.message for f in s.lint(changed))
    # locking again bumps the version
    _, again = s.lock(text)
    assert again.version == 2


def test_lock_refuses_errors():
    with pytest.raises(ValueError, match="Cannot lock"):
        s.lock("# T\n\nno requirements\n")


def test_new_template_lints_clean(tmp_path):
    out = tmp_path / "specs" / "x.md"
    assert main(["new", "Rate Limiter!", "--out", str(out)]) == 0
    spec = s.load(out)
    assert spec.meta["id"] == "rate-limiter"
    assert not [f for f in s.lint(spec) if f.level == "error"]
    assert main(["new", "Rate Limiter!", "--out", str(out)]) == 2  # no overwrite


def test_cli_lint_and_lock(tmp_path):
    path = tmp_path / "spec.md"
    path.write_text((EXAMPLES / "rate-limiter-spec.md").read_text())
    assert main(["lint", str(path), "--strict"]) == 0
    assert main(["lock", str(path)]) == 0
    assert s.load(path).status == "locked"
    assert main(["lint", str(tmp_path / "missing.md")]) == 1
