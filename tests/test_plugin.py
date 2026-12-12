"""Guards for the Claude Code plugin files.

Older Claude Code versions reject a plugin.json with any key they don't know
(e.g. "displayName" failed with "Unrecognized key"), so keep the manifest to
fields every supported version accepts.
"""

import json
from pathlib import Path

import spec_council

ROOT = Path(__file__).resolve().parent.parent
PORTABLE_KEYS = {
    "name", "version", "description", "author", "homepage", "repository", "license", "keywords",
    "commands", "agents", "hooks", "mcpServers",
}


def test_plugin_manifest_uses_only_portable_keys():
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    assert set(manifest) <= PORTABLE_KEYS, set(manifest) - PORTABLE_KEYS


def test_versions_match():
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert manifest["version"] == spec_council.__version__
    assert f'version = "{spec_council.__version__}"' in pyproject


def test_every_skill_has_name_and_description():
    skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
    assert {p.parent.name for p in skills} == {"new", "review", "lock", "implement", "check"}
    for p in skills:
        head = p.read_text().split("---")[1]
        assert f"name: {p.parent.name}" in head and "description:" in head
