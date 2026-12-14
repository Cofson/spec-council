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
    assert {p.parent.name for p in skills} == {"new", "review", "lock", "implement", "check", "benchmark",
                                                "estimate", "actual", "build"}
    for p in skills:
        head = p.read_text().split("---")[1]
        assert f"name: {p.parent.name}" in head and "description:" in head


LAUNCHER_RULE = 'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" *)'


def test_skills_preapprove_the_launcher_and_use_it():
    for p in sorted((ROOT / "skills").glob("*/SKILL.md")):
        text = p.read_text()
        head = text.split("---")[1]
        assert "allowed-tools:" in head and LAUNCHER_RULE in head, p
        assert "PYTHONPATH" not in text, p  # one stable command, so the rule matches
        if p.parent.name != "implement":  # implement hands off to /spec-council:check
            assert '"${CLAUDE_PLUGIN_ROOT}/scripts/spec-council"' in text.split("---", 2)[2], p


def test_launcher_runs_without_install(tmp_path):
    import os
    import subprocess
    import sys

    launcher = ROOT / "scripts" / "spec-council"
    assert os.access(launcher, os.X_OK)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    out = subprocess.run([sys.executable, str(launcher), "--help"], cwd=tmp_path, env=env,
                         capture_output=True, text=True)
    assert out.returncode == 0 and "check" in out.stdout


def test_changelog_has_current_version():
    text = (ROOT / "CHANGELOG.md").read_text()
    assert f"## [{spec_council.__version__}]" in text
