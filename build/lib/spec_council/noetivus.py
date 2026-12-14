"""Finding and running noetivus (https://github.com/cofson/noetivus).

noetivus reads Claude Code's local session transcripts and reports tokens and
cost. spec-council uses it for three things: list prices, the user's spending
recommendations (estimate), and the actual cost of a build (actual).

Where noetivus is looked for, in order:
1. --noetivus PATH
2. the NOETIVUS_PATH environment variable
3. a `noetivus` command on PATH

PATH may be the noetivus repository folder, its scripts/claude-report.js, the
bundled dist/noetivus-report.mjs, or an executable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


class NoetivusError(RuntimeError):
    pass


def locate(explicit: str | Path | None = None) -> list[str]:
    """Return the command prefix that runs the noetivus report, or raise NoetivusError."""
    candidates: list[tuple[str, str]] = []
    if explicit:
        candidates.append(("--noetivus", str(explicit)))
    if os.environ.get("NOETIVUS_PATH"):
        candidates.append(("NOETIVUS_PATH", os.environ["NOETIVUS_PATH"]))
    for origin, raw in candidates:
        return _command_for(Path(raw).expanduser(), origin)
    exe = shutil.which("noetivus")
    if exe:
        return [exe]
    raise NoetivusError("noetivus not found (use --noetivus PATH, set NOETIVUS_PATH, or put `noetivus` on PATH)")


def _command_for(path: Path, origin: str) -> list[str]:
    if path.is_dir():
        for rel in ("scripts/claude-report.js", "dist/noetivus-report.mjs"):
            if (path / rel).is_file():
                return [_node(), str(path / rel)]
        raise NoetivusError(f"{origin}: {path} has no scripts/claude-report.js")
    if path.is_file():
        if path.suffix in (".js", ".mjs"):
            return [_node(), str(path)]
        if os.access(path, os.X_OK):
            return [str(path)]
    raise NoetivusError(f"{origin}: {path} is not a noetivus folder, script or executable")


def _node() -> str:
    node = os.environ.get("SPEC_COUNCIL_NODE_BIN") or shutil.which("node")
    if not node:
        raise NoetivusError("Node.js is needed to run noetivus but `node` was not found on PATH")
    return node


def run_report(cmd: list[str], args: list[str], timeout: int = 180) -> dict:
    """Run the report with --json and return the parsed JSON."""
    try:
        proc = subprocess.run(cmd + args + ["--json"], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise NoetivusError(f"noetivus timed out after {timeout}s") from e
    except OSError as e:
        raise NoetivusError(f"could not run noetivus: {e}") from e
    if proc.returncode != 0:
        detail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()
        raise NoetivusError("noetivus failed: " + (detail[-1] if detail else f"exit {proc.returncode}"))
    out = proc.stdout.strip()
    if not out.startswith("{"):
        # "No Claude Code messages found ..." is printed as text even with --json.
        return {"empty": True, "message": out.splitlines()[0] if out else "no output"}
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        raise NoetivusError(f"noetivus printed invalid JSON: {e}") from e


def prices(cmd: list[str]) -> dict:
    """noetivus' built-in price table: {"asOf": ..., "prices": {...}}. Needs a script path, not an executable."""
    script = next((c for c in cmd if c.endswith((".js", ".mjs"))), None)
    if script is None:
        raise NoetivusError("prices are read from the noetivus source; an executable was given")
    pricing = Path(script).resolve().parent.parent / "src" / "claude-pricing.js"
    if not pricing.is_file():
        raise NoetivusError("noetivus src/claude-pricing.js not found")
    code = ("import(process.argv[1]).then(m => console.log(JSON.stringify("
            "{asOf: m.PRICING_AS_OF, prices: m.CLAUDE_PRICES})))")
    try:
        proc = subprocess.run([cmd[0], "--input-type=module", "-e", code, pricing.as_uri()],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NoetivusError(f"could not read noetivus prices: {e}") from e
    if proc.returncode != 0:
        raise NoetivusError("could not read noetivus prices")
    return json.loads(proc.stdout)
