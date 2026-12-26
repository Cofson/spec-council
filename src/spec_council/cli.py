"""Command line entry point.

    spec-council new "Title"                      start a spec from the template
    spec-council draft "plain English ..."        write a spec from a description (one model call)
    spec-council lint specs/x.md                  check the spec's structure
    spec-council review specs/x.md --config ...   multi-agent review, proposed spec
    spec-council lock specs/x.md                  mark an approved spec as locked
    spec-council benchmark                        how accurate is check? (cases with known answers)
    spec-council mcp                              MCP server over stdio, for Cursor, Codex and other clients
    spec-council check specs/x.md                 does the code change match the spec?
                                                  (uncommitted work, else the branch vs main)
    spec-council estimate specs/x.md              tokens and cost to build it, per requirement (P50/P90)
    spec-council actual specs/x.md                what the build really cost (needs noetivus)
    spec-council budget specs/x.md --set 1.50     approve a budget for the build; without options, show it
    spec-council guard install                    track the budget live in Claude Code and stop at the limit
    spec-council answer specs/x.md --answers a.json  fold answers to open questions into a draft
    spec-council specs | show <id> | calibration  what spec-council knows about the project

Add --json to draft, answer, lint, lock, specs, show, calibration, estimate, actual, budget and guard for
machine-readable output (docs/json-contract.md): apps such as Noetivus build on it.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from . import spec as specfmt
from .check import auto_diff, git_diff, run_check, to_json, to_markdown, worktree_diff
from .council import load_checkers, load_council
from .noetivus import NoetivusError
from .providers import ProviderError

CONFIG_HELP = ("Agents config (TOML). Default: .spec-council.toml in the current folder, "
               "else three reviewers through the local Claude Code CLI")
BENCH_SETS = {"basic": ("check",), "hard": ("check-hard",), "all": ("check", "check-hard")}
FAIL_LEVELS = {"none": None, "missing": {"missing"}, "partial": {"missing", "partial"}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="spec-council",
        description="Spec-first workflow for coding agents: write, review, lock and check specs.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="Start a spec from the template")
    new.add_argument("title", help="Spec title")
    new.add_argument("--out", type=Path, help="Where to write it (default: specs/<slug>.md)")
    new.add_argument("--force", action="store_true", help="Overwrite an existing file")

    draft = sub.add_parser("draft", help="Write a spec from a plain-English description")
    draft.add_argument("description", nargs="?", help="What to build, in plain English")
    draft.add_argument("--from", dest="from_file", type=Path, help="Read the description from a file ('-' for stdin)")
    draft.add_argument("--title", help="Use this title instead of the model's")
    draft.add_argument("--out", type=Path, help="Where to write it (default: specs/<slug>.md)")
    draft.add_argument("--force", action="store_true", help="Overwrite an existing file")
    draft.add_argument("--config", type=Path, help=CONFIG_HELP + " (the [editor] writes the draft)")
    draft.add_argument("--json", action="store_true", help=JSON_HELP)

    estimate = sub.add_parser("estimate", help="Token and cost estimate for building the spec, per requirement")
    estimate.add_argument("spec", type=Path)
    estimate.add_argument("--config", type=Path, help=CONFIG_HELP + " (the [editor] assigns size classes)")
    estimate.add_argument("--model", help="Price the build on this model (default: the calibration table's)")
    estimate.add_argument("--agent", default="claude-code", help="Build agent (default: claude-code; the only one calibrated so far)")
    estimate.add_argument("--noetivus", help="noetivus folder or script (else NOETIVUS_PATH, else `noetivus` on PATH)")
    estimate.add_argument("--out", type=Path, help="Also write the Markdown report here")
    estimate.add_argument("--json", action="store_true", help="Print JSON instead of Markdown")
    estimate.add_argument("--resize", action="store_true",
                          help="Ask the model for size classes again, even if a saved estimate has the same requirements")

    actual = sub.add_parser("actual", help="Actual Claude Code cost of building a locked spec (needs noetivus)")
    actual.add_argument("spec", type=Path)
    actual.add_argument("--until", help="End of the build window: YYYY-MM-DD, an ISO date-time with zone, or 'now' "
                             "(default: the last commit on the spec branch)")
    actual.add_argument("--branch", help="Branch the build ran on (default: recorded at lock time, else spec/<id>)")
    actual.add_argument("--noetivus", help="noetivus folder or script (else NOETIVUS_PATH, else `noetivus` on PATH)")
    actual.add_argument("--calibrate", action="store_true",
                        help="Add this build to your calibration history (from 5 builds on, estimates use it)")
    actual.add_argument("--force", action="store_true",
                        help="Calibrate even when more was spent outside the repository than inside it")
    actual.add_argument("--json", action="store_true", help="Print JSON instead of Markdown")

    # No abbreviations: the guard recognises these options by name.
    budget = sub.add_parser("budget", help="Show or set the approved budget of a build", allow_abbrev=False)
    budget.add_argument("spec", type=Path)
    change = budget.add_mutually_exclusive_group()
    change.add_argument("--set", dest="set_to", metavar="USD", help="Approve this budget, or p50 / p90 from the estimate")
    change.add_argument("--raise", dest="raise_by", metavar="USD", help="Increase the budget by this amount")
    budget.add_argument("--json", action="store_true", help=JSON_HELP)

    guard = sub.add_parser("guard", help="Claude Code hooks that track the budget and stop the build", allow_abbrev=False)
    actions = guard.add_subparsers(dest="action", required=True)
    g_install = actions.add_parser("install", help="Add the hooks and the status line to .claude/settings.local.json")
    g_install.add_argument("--json", action="store_true", help=JSON_HELP)
    g_uninstall = actions.add_parser("uninstall", help="Remove what install added")
    g_uninstall.add_argument("--json", action="store_true", help=JSON_HELP)
    g_status = actions.add_parser("status", help="Whether the budget guard is installed in this repository")
    g_status.add_argument("--json", action="store_true", help=JSON_HELP)
    hook = actions.add_parser("hook", help="(run by Claude Code)")
    hook.add_argument("event")
    line = actions.add_parser("statusline", help="(run by Claude Code)")
    line.add_argument("--wrap", help="The status line it replaced, encoded by install")

    answer = sub.add_parser("answer", help="Fold answers to a draft's open questions into the spec (one model call)")
    answer.add_argument("spec", type=Path)
    answer.add_argument("--answers", required=True, metavar="FILE",
                        help='JSON: [{"question": "...", "answer": "..."}] or {"question": "answer"}; "-" reads stdin')
    answer.add_argument("--config", type=Path, help=CONFIG_HELP + " (the [editor] revises the spec)")
    answer.add_argument("--json", action="store_true", help=JSON_HELP)

    lint = sub.add_parser("lint", help="Check a spec's structure (IDs, criteria, non-goals)")
    lint.add_argument("spec", type=Path)
    lint.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    lint.add_argument("--json", action="store_true", help=JSON_HELP)

    review = sub.add_parser("review", help="Run review rounds on a spec")
    review.add_argument("spec", type=Path, help="Path to the spec (Markdown)")
    review.add_argument("--config", type=Path, help=CONFIG_HELP)
    review.add_argument("--rounds", type=int, help="Override the number of rounds")
    review.add_argument("--out", type=Path, help="Output folder (default: runs/<timestamp>)")

    lock = sub.add_parser("lock", help="Mark an approved spec as locked (bumps version, records a hash)")
    lock.add_argument("spec", type=Path)
    lock.add_argument("--json", action="store_true", help=JSON_HELP)

    specs = sub.add_parser("specs", help="List the specs in specs/ with stage, estimate and actual cost")
    specs.add_argument("--json", action="store_true", help=JSON_HELP)

    show = sub.add_parser("show", help="One spec: requirements with sizes and costs, open questions, estimate, actual")
    show.add_argument("spec", help="Spec file or id")
    show.add_argument("--json", action="store_true", help=JSON_HELP)

    calib = sub.add_parser("calibration", help="Recorded builds against what the calibration table in use predicts")
    calib.add_argument("--agent", default="claude-code", help="Build agent (default: claude-code)")
    calib.add_argument("--json", action="store_true", help=JSON_HELP)

    check = sub.add_parser("check", help="Check a code change against the spec")
    check.add_argument("spec", type=Path)
    check.add_argument("--config", type=Path, help=CONFIG_HELP)
    src = check.add_mutually_exclusive_group()
    src.add_argument("--base", help="Compare the branch with this git ref, e.g. origin/main")
    src.add_argument("--worktree", action="store_true",
                     help="Check uncommitted changes, including new untracked files")
    src.add_argument("--diff", type=Path, help="Unified diff file, or '-' for stdin")
    check.add_argument("--mode", choices=["council", "single", "auto"],
                       help="All agents vote, one model, or auto: one model if the saved estimate marks the spec small")
    check.add_argument("--out", type=Path, help="Write the Markdown report here")
    check.add_argument("--json", type=Path, help="Write the JSON report here")
    check.add_argument("--fail-on", choices=sorted(FAIL_LEVELS), default="none",
                       help="Exit 3 if any requirement is at this level or worse (default: never)")

    bench = sub.add_parser("benchmark", help="Measure check's accuracy on cases with known answers")
    bench.add_argument("--set", dest="case_set", choices=sorted(BENCH_SETS), default="basic",
                       help="Bundled cases: basic (clear-cut), hard (subtle, multi-file) or all (default: basic)")
    bench.add_argument("--cases", type=Path, help="Your own folder of cases (overrides --set)")
    bench.add_argument("--config", type=Path, help=CONFIG_HELP)
    bench.add_argument("--mode", choices=["council", "single"], help="All agents vote, or one model")
    bench.add_argument("--out", type=Path, help="Write the Markdown results here")
    bench.add_argument("--json", type=Path, help="Write the JSON results here")

    mcp = sub.add_parser("mcp", help="Run an MCP server over stdio (for Cursor, Codex, Claude Desktop, ...)")
    mcp.add_argument("--config", type=Path, help=CONFIG_HELP)
    mcp.add_argument("--root", type=Path, help="Project folder the tools may use (default: current folder)")

    args = parser.parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except (ProviderError, NoetivusError, ValueError, KeyError) as e:
        if getattr(args, "json", None) is True:
            _emit("error", {"command": args.command, "error": str(e)})
        else:
            print(f"Error: {e}", file=sys.stderr)
        return 1


JSON_HELP = "Print JSON (see docs/json-contract.md) instead of text"
JSON_SCHEMA_VERSION = 1


def _emit(kind: str, data: dict) -> None:
    """Print one JSON document of the public contract (docs/json-contract.md)."""
    from . import __version__

    doc = {"kind": f"spec-council-{kind}", "schema_version": JSON_SCHEMA_VERSION, "tool_version": __version__}
    doc.update(data)
    print(json.dumps(doc, ensure_ascii=False, indent=2))


def cmd_new(args) -> int:
    out = args.out or Path("specs") / f"{specfmt.slugify(args.title)}.md"
    if out.exists() and not args.force:
        print(f"{out} already exists (use --force to overwrite).", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(specfmt.new_spec(args.title), encoding="utf-8")
    print(f"Created {out}. Fill it in, then: spec-council lint {out}")
    return 0


def cmd_draft(args) -> int:
    from .council import load_editor
    from .draft import DraftError, draft

    if args.from_file is not None:
        if args.description:
            raise ValueError("Give the description as an argument or with --from, not both.")
        if str(args.from_file) == "-":
            description = sys.stdin.read()
        elif not args.from_file.is_file():
            raise ValueError(f"Description file not found: {args.from_file}")
        else:
            description = args.from_file.read_text(encoding="utf-8")
    else:
        description = args.description or ""
    as_json = getattr(args, "json", False)
    if args.out and args.out.exists() and not args.force:
        if as_json:
            _emit("error", {"command": "draft", "error": f"{args.out} already exists", "code": "exists"})
        else:
            print(f"{args.out} already exists (use --force to overwrite).", file=sys.stderr)
        return 2
    editor = load_editor(args.config)
    try:
        result = draft(description, editor, title=args.title)
    except DraftError as e:
        failed = Path("runs") / f"draft-failed-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
        failed.parent.mkdir(parents=True, exist_ok=True)
        failed.write_text(e.answer, encoding="utf-8")
        if as_json:
            _emit("error", {"command": "draft", "error": "The drafted spec still has problems after one repair.",
                            "code": "draft_failed", "problems": e.found, "saved": str(failed),
                            "usage": e.usage.as_dict()})
            return 1
        print(f"Error: {e}\nThe last answer is in {failed}; nothing was written to specs/.", file=sys.stderr)
        print(f"Cost of this draft: {e.usage.summary()}", file=sys.stderr)
        return 1
    out = args.out or Path("specs") / f"{specfmt.slugify(result.title)}.md"
    if out.exists() and not args.force:
        if as_json:
            _emit("error", {"command": "draft", "error": f"{out} already exists; nothing was overwritten",
                            "code": "exists", "file": str(out), "usage": result.usage.as_dict()})
        else:
            print(f"{out} already exists (use --force to overwrite, or --out for another path).", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(result.text, encoding="utf-8")
    spec = specfmt.parse(result.text)
    if as_json:
        from .draft import open_questions

        _emit("draft", {"file": str(out), "id": spec.meta.get("id"), "title": result.title,
                        "status": spec.status, "version": spec.version,
                        "requirements": [{"id": r.id, "text": r.text, "criteria": r.criteria}
                                         for r in spec.requirements],
                        "open_questions": open_questions(result.text),
                        "attempts": result.attempts, "usage": result.usage.as_dict()})
        return 0
    print(f"Created {out}: {len(spec.requirements)} requirement(s), status draft.")
    opens = _open_questions(result.text)
    if opens:
        print("Open questions to decide:")
        for q in opens:
            print(f"  - {q}")
    print(f"Cost of this draft: {result.usage.summary()}")
    print(f"Next: review it (spec-council review {out}) or estimate it (spec-council estimate {out}).")
    return 0


def _open_questions(text: str) -> list[str]:
    out, inside = [], False
    for line in text.splitlines():
        h = specfmt.HEADING_RE.match(line)
        if h:
            inside = "open question" in h.group(2).lower()
            continue
        b = specfmt.BULLET_RE.match(line)
        if inside and b and b.group(1) == "" and b.group(2).strip().lower() not in ("none.", "none"):
            out.append(b.group(2).strip())
    return out


def cmd_estimate(args) -> int:
    from . import estimate as est
    from .council import load_editor

    spec = _load(args.spec)
    errors = [f for f in specfmt.lint(spec) if f.level == "error"]
    if errors:
        raise ValueError("Fix the spec first:\n" + "\n".join(str(e) for e in errors))
    from .council import read_config

    cfg, _ = read_config(args.config)
    small_below = float((cfg.get("economy") or {}).get("small_below", est.SMALL_BELOW))
    result = est.estimate(spec, args.spec, load_editor(args.config), agent=args.agent, model=args.model,
                          noetivus_path=args.noetivus, resize=args.resize, small_below=small_below)
    saved = est.save(result)
    md = est.to_markdown(result)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
    if args.json:
        from . import __version__

        print(json.dumps({**result.as_dict(), "tool_version": __version__, "saved": str(saved)},
                         indent=2, ensure_ascii=False))
    else:
        print(md)
        print(f"Saved to {saved}.")
    return 0


def cmd_actual(args) -> int:
    from . import actual as act

    spec = _load(args.spec)
    result = act.measure(spec, args.spec, until=args.until, branch=args.branch, noetivus_path=args.noetivus)
    saved = act.save(result)
    message = act.calibrate(result, force=args.force) if args.calibrate else None
    if args.json:
        data = result.as_dict()
        if message:
            data["calibration_message"] = message
        from . import __version__

        data["tool_version"], data["saved"] = __version__, str(saved)
        print(json.dumps(data, indent=2))
    else:
        print(act.to_markdown(result))
        print(f"Saved to {saved}.")
        if message:
            print(message)
        elif result.sessions and result.estimate:
            print("Add this build to your calibration history with --calibrate.")
    return 0


def cmd_budget(args) -> int:
    from . import budget as bud
    from . import guard

    spec = _load(args.spec)
    as_json = getattr(args, "json", False)
    message = None
    try:
        if args.set_to is not None or args.raise_by is not None:
            if args.set_to is not None:
                st, message = bud.set_budget(spec, args.spec, args.set_to)
            else:
                st, message = bud.raise_budget(spec, args.spec, args.raise_by)
            repo = bud.find_repo(args.spec.resolve().parent)
            if not as_json:
                print(message)
                if not guard.installed(repo.top):
                    print("Warning: the budget guard is not installed here, so nothing tracks this budget or stops the "
                          "build. Run `spec-council guard install`, then restart Claude Code.")
        else:
            repo, stem = bud.resolve(spec, args.spec)
            st = bud.refresh(repo, stem)
            if st is None:
                if as_json:
                    _emit("budget", {"file": str(args.spec), "id": spec.meta.get("id") or args.spec.stem,
                                     "stem": stem, "state": "none", "guard_installed": guard.installed(repo.top)})
                else:
                    print(f"{stem} has no budget. Set one with: spec-council budget {args.spec} --set <usd>")
                return 0
        if as_json:
            f = st.forecast
            _emit("budget", {"file": str(args.spec), "id": spec.meta.get("id") or args.spec.stem, "stem": st.stem,
                             "state": st.label, "budget_usd": round(st.amount, 6), "spent_usd": round(st.spend, 6),
                             "forecast_usd": None if f.usd is None else round(f.usd, 6),
                             "finished": sorted(f.finished), "requirements": len(st.budget["requirements"]),
                             "branch": st.budget.get("branch"), "since": st.budget.get("since"),
                             "stopped_at": st.budget["stops"][-1]["at"] if st.stopped else None,
                             "guard_installed": guard.installed(repo.top), "message": message})
            return 0
        print(bud.report(st))
    except bud.Unavailable as e:
        if as_json:
            _emit("error", {"command": "budget", "error": f"tracking unavailable: {e}", "code": "unavailable"})
            return 1
        print(f"State: tracking unavailable: {e}.\nTo repair it, set the budget again: "
              f"spec-council budget {args.spec} --set <usd>")
        return 1
    return 0


def cmd_guard(args) -> int:
    from . import guard

    if args.action == "hook":
        print(json.dumps(guard.hook_main(args.event, sys.stdin.read())))
    elif args.action == "statusline":
        print(guard.statusline(sys.stdin.read(), args.wrap))
    elif args.action == "status":
        top = bud_top(Path.cwd())
        if getattr(args, "json", False):
            _emit("guard", {"action": "status", "installed": guard.installed(top), "repository": str(top)})
        else:
            print("installed" if guard.installed(top) else "not installed")
    else:
        message = guard.install(Path.cwd()) if args.action == "install" else guard.uninstall(Path.cwd())
        if getattr(args, "json", False):
            top = bud_top(Path.cwd())
            _emit("guard", {"action": args.action, "installed": guard.installed(top), "repository": str(top),
                            "message": message})
        else:
            print(message)
    return 0


def bud_top(cwd: Path) -> Path:
    from . import budget as bud

    repo = bud.find_repo(cwd)
    if repo is None:
        raise ValueError(f"{cwd} is not in a git repository")
    return repo.top


def cmd_answer(args) -> int:
    from .council import load_editor
    from .draft import DraftError, open_questions, revise

    spec_path = args.spec
    _load(spec_path)
    text = spec_path.read_text(encoding="utf-8")
    raw = sys.stdin.read() if str(args.answers) == "-" else Path(args.answers).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise ValueError(f"--answers is not valid JSON: {e}") from e
    if isinstance(data, dict):
        pairs = [(str(q), str(a)) for q, a in data.items()]
    elif isinstance(data, list) and all(isinstance(x, dict) for x in data):
        pairs = [(str(x.get("question", "")), str(x.get("answer", ""))) for x in data]
    else:
        raise ValueError('--answers must be [{"question": ..., "answer": ...}] or {"question": "answer"}')
    pairs = [(q.strip(), a.strip()) for q, a in pairs if a.strip()]
    try:
        result = revise(text, pairs, load_editor(args.config))
    except DraftError as e:
        failed = Path("runs") / f"answer-failed-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
        failed.parent.mkdir(parents=True, exist_ok=True)
        failed.write_text(e.answer, encoding="utf-8")
        if args.json:
            _emit("error", {"command": "answer", "error": "The revised spec still has problems after one repair.",
                            "code": "draft_failed", "problems": e.found, "saved": str(failed),
                            "usage": e.usage.as_dict()})
            return 1
        print(f"Error: {e}\nThe last answer is in {failed}; {spec_path} was not changed.", file=sys.stderr)
        return 1
    spec_path.write_text(result.text, encoding="utf-8")
    spec = specfmt.parse(result.text)
    left = open_questions(result.text)
    if args.json:
        _emit("answer", {"file": str(spec_path), "id": spec.meta.get("id"), "status": spec.status,
                         "version": spec.version, "answered": len(pairs),
                         "requirements": [{"id": r.id, "text": r.text, "criteria": r.criteria}
                                          for r in spec.requirements],
                         "open_questions": left, "attempts": result.attempts, "usage": result.usage.as_dict()})
        return 0
    print(f"Updated {spec_path}: {len(pairs)} answer(s) applied, {len(spec.requirements)} requirement(s), "
          f"{len(left)} open question(s) left.")
    print(f"Cost: {result.usage.summary()}", file=sys.stderr)
    return 0


def _load(path: Path):
    if not path.exists():
        raise ValueError(f"Spec not found: {path}")
    return specfmt.load(path)


def cmd_lint(args) -> int:
    spec = _load(args.spec)
    findings = specfmt.lint(spec)
    errors = sum(f.level == "error" for f in findings)
    warnings = len(findings) - errors
    if getattr(args, "json", False):
        _emit("lint", {"file": str(args.spec), "id": spec.meta.get("id") or args.spec.stem, "status": spec.status,
                       "version": spec.version, "requirements": len(spec.requirements),
                       "errors": errors, "warnings": warnings,
                       "findings": [{"level": f.level, "message": f.message, "line": f.line} for f in findings]})
        return 1 if errors or (args.strict and warnings) else 0
    for f in findings:
        print(f)
    print(f"{args.spec}: {len(spec.requirements)} requirement(s), {errors} error(s), {warnings} warning(s), status {spec.status}")
    return 1 if errors or (args.strict and warnings) else 0


def cmd_review(args) -> int:
    spec = _load(args.spec)
    if spec.status == "locked":
        print("Note: this spec is locked. The review writes a proposed new version; lock again after accepting it.")
    out = args.out or Path("runs") / datetime.now().strftime("%Y%m%d-%H%M%S")
    council = load_council(args.config, rounds=args.rounds)
    council.run(args.spec.read_text(encoding="utf-8"), out_dir=out)
    print(f"\nDone. Proposed spec: {out / 'proposed_spec.md'}")
    print("Round-by-round reviews are in the round_XX folders. Review before accepting.")
    return 0


def cmd_lock(args) -> int:
    from .actual import current_branch

    _load(args.spec)
    branch = current_branch(args.spec.resolve().parent)
    text, spec = specfmt.lock(args.spec.read_text(encoding="utf-8"), branch=branch)
    args.spec.write_text(text, encoding="utf-8")
    if getattr(args, "json", False):
        _emit("lock", {"file": str(args.spec), "id": spec.meta.get("id") or args.spec.stem, "version": spec.version,
                       "requirements": len(spec.requirements), "locked_hash": spec.meta["locked_hash"],
                       "branch": spec.meta["branch"], "locked_at_time": spec.meta["locked_at_time"]})
        return 0
    print(f"Locked {args.spec}: version {spec.version}, {len(spec.requirements)} requirement(s), "
          f"hash {spec.meta['locked_hash']}, branch {spec.meta['branch']}, at {spec.meta['locked_at_time']}")
    return 0


def cmd_check(args) -> int:
    spec = _load(args.spec)
    messages = ""
    if args.base:
        diff, messages = git_diff(args.base)
        source = f"changes since {args.base}"
    elif args.worktree:
        diff, source = worktree_diff(), "uncommitted changes (including new files)"
    elif args.diff is not None:
        if str(args.diff) == "-":
            diff, source = sys.stdin.read(), "diff from stdin"
        else:
            if not args.diff.is_file():
                raise ValueError(f"Diff file not found: {args.diff}. --diff takes a file path, not diff text; use '-' to read stdin.")
            diff, source = args.diff.read_text(encoding="utf-8"), f"diff file {args.diff}"
    else:
        diff, messages, source = auto_diff(args.spec)
    mode, why = _check_mode(args.mode, spec, args.spec)
    print(f"Checking {source} against {args.spec} (mode: {mode}{' - ' + why if why else ''})", file=sys.stderr)
    report = run_check(spec, diff, load_checkers(args.config, mode), messages, source)
    md = to_markdown(report)
    if why:
        md = f"_Check mode: {mode} ({why})._\n\n" + md
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(to_json(report), encoding="utf-8")
    print(md)
    fail = FAIL_LEVELS[args.fail_on]
    if fail and any(r.status in fail for r in report.results):
        return 3
    return 0


def _check_mode(mode: str | None, spec, spec_path: Path) -> tuple[str | None, str]:
    """Resolve --mode auto from the saved estimate of the spec's current version."""
    if mode != "auto":
        return mode, ""
    from . import estimate as est

    saved = est.load_saved(spec.meta.get("id") or spec_path.stem, spec.version)
    if saved is None:
        return "council", "auto: no saved estimate for this version, so the full council"
    economy = saved.get("economy") or {}
    if economy.get("small"):
        return "single", f"auto: the estimate marks this spec small (P50 under ${economy.get('small_below', 1):.2f})"
    return "council", "auto: the estimate does not mark this spec small"


def cmd_benchmark(args) -> int:
    from . import benchmark

    if args.cases is not None:
        if not args.cases.is_dir():
            raise ValueError(f"Cases folder not found: {args.cases}")
        cases = [args.cases]
    else:
        bundled = Path(__file__).resolve().parents[2] / "benchmarks"
        cases = [bundled / name for name in BENCH_SETS[args.case_set]]
        missing = [c for c in cases if not c.is_dir()]
        if missing:
            raise ValueError(f"Bundled cases not found: {', '.join(map(str, missing))}. Use --cases.")
    checkers = load_checkers(args.config, args.mode)
    print(f"Running {len(benchmark.load_cases(cases))} cases from {', '.join(map(str, cases))}", file=sys.stderr)
    results, summary = benchmark.run_benchmark(cases, checkers, log=lambda m: print(m, file=sys.stderr))
    names = [c.name for c in checkers]
    md = benchmark.to_markdown(results, summary, names)
    for path, text in ((args.out, md), (args.json, benchmark.to_json(results, summary, names) if args.json else None)):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    print(md)
    return 0


def cmd_specs(args) -> int:
    from .inventory import list_specs

    project = Path.cwd()
    items = list_specs(project)
    if args.json:
        _emit("specs", {"project": str(project), "specs": items})
        return 0
    if not items:
        print("No specs in specs/.")
        return 0
    for sp in items:
        if "error" in sp:
            print(f"{sp['file']}: cannot read: {sp['error']}")
            continue
        e, a = sp["estimate"], sp["actual"]
        cost = f"P50 ${e['usd_p50']:.2f}" if e and e.get("usd_p50") is not None else "no estimate"
        spent = f", actual ${a['total_usd']:.2f}" if a and a.get("total_usd") is not None else ""
        print(f"{sp['id']:<32} v{sp['version']:<3} {sp['stage']:<10} {sp['requirements']:>3} req  {cost}{spent}")
    return 0


def _find_spec(ref: str) -> Path:
    path = Path(ref)
    if path.suffix == ".md" or path.is_file():
        if not path.is_file():
            raise ValueError(f"Spec not found: {ref}")
        return path
    candidate = Path("specs") / f"{ref}.md"
    if candidate.is_file():
        return candidate
    for p in sorted(Path("specs").glob("*.md")) if Path("specs").is_dir() else []:
        try:
            if specfmt.load(p).meta.get("id") == ref:
                return p
        except Exception:  # noqa: BLE001
            continue
    raise ValueError(f"No spec with id or file '{ref}' in specs/")


def cmd_show(args) -> int:
    from .inventory import spec_detail

    path = _find_spec(args.spec)
    detail = spec_detail(Path.cwd(), specfmt.load(path).meta.get("id") or path.stem)
    if detail is None:
        raise ValueError(f"{path} is not in specs/ of this folder")
    if args.json:
        _emit("show", detail)
        return 0
    print(f"{detail['title']} ({detail['file']}, v{detail['version']}, {detail['stage']})")
    for r in detail["requirements"]:
        cost = f"${r['usd_p50']:.2f}" if r.get("usd_p50") is not None else "-"
        print(f"  {r['id']}  {r.get('size') or '-':<2}  {cost:>7}  {r['text']}")
    if detail["open_questions"]:
        print("Open questions:")
        for q in detail["open_questions"]:
            print(f"  - {q}")
    return 0


def cmd_calibration(args) -> int:
    from .inventory import calibration

    data = calibration(Path.cwd(), args.agent)
    if data.get("error"):
        raise ValueError(data["error"])
    if args.json:
        _emit("calibration", data)
        return 0
    print(f"Table: {data['source']} ({data['label']}), priced as {data['model']}")
    for b in data["builds"]:
        err = f"{b['error'] * 100:+.0f}%" if b.get("error") is not None else "-"
        print(f"  {b['spec']:<24} actual ${b['actual_usd'] or 0:.2f}  predicted ${b['predicted_p50'] or 0:.2f}  {err}")
    if data["mean_abs_error"] is not None:
        print(f"Mean absolute error: {data['mean_abs_error'] * 100:.0f}%")
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import serve

    return serve(args.root, args.config)


COMMANDS = {"budget": cmd_budget, "guard": cmd_guard, "draft": cmd_draft, "answer": cmd_answer, "estimate": cmd_estimate, "actual": cmd_actual, "mcp": cmd_mcp, "benchmark": cmd_benchmark, "new": cmd_new, "lint": cmd_lint, "review": cmd_review, "lock": cmd_lock, "check": cmd_check, "specs": cmd_specs, "show": cmd_show, "calibration": cmd_calibration}


if __name__ == "__main__":
    raise SystemExit(main())
