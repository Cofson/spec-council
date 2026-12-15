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

    estimate = sub.add_parser("estimate", help="Token and cost estimate for building the spec, per requirement")
    estimate.add_argument("spec", type=Path)
    estimate.add_argument("--config", type=Path, help=CONFIG_HELP + " (the [editor] assigns size classes)")
    estimate.add_argument("--model", help="Price the build on this model (default: the calibration table's)")
    estimate.add_argument("--agent", default="claude-code", help="Build agent (default: claude-code; the only one calibrated so far)")
    estimate.add_argument("--noetivus", help="noetivus folder or script (else NOETIVUS_PATH, else `noetivus` on PATH)")
    estimate.add_argument("--out", type=Path, help="Also write the Markdown report here")
    estimate.add_argument("--json", action="store_true", help="Print JSON instead of Markdown")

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
    budget.add_argument("--noetivus", help="noetivus folder or script, for prices")

    guard = sub.add_parser("guard", help="Claude Code hooks that track the budget and stop the build", allow_abbrev=False)
    actions = guard.add_subparsers(dest="action", required=True)
    actions.add_parser("install", help="Add the hooks and the status line to .claude/settings.local.json")
    actions.add_parser("uninstall", help="Remove what install added")
    hook = actions.add_parser("hook", help="(run by Claude Code)")
    hook.add_argument("event")
    line = actions.add_parser("statusline", help="(run by Claude Code)")
    line.add_argument("--wrap", help="The status line it replaced, encoded by install")

    lint = sub.add_parser("lint", help="Check a spec's structure (IDs, criteria, non-goals)")
    lint.add_argument("spec", type=Path)
    lint.add_argument("--strict", action="store_true", help="Treat warnings as errors")

    review = sub.add_parser("review", help="Run review rounds on a spec")
    review.add_argument("spec", type=Path, help="Path to the spec (Markdown)")
    review.add_argument("--config", type=Path, help=CONFIG_HELP)
    review.add_argument("--rounds", type=int, help="Override the number of rounds")
    review.add_argument("--out", type=Path, help="Output folder (default: runs/<timestamp>)")

    lock = sub.add_parser("lock", help="Mark an approved spec as locked (bumps version, records a hash)")
    lock.add_argument("spec", type=Path)

    check = sub.add_parser("check", help="Check a code change against the spec")
    check.add_argument("spec", type=Path)
    check.add_argument("--config", type=Path, help=CONFIG_HELP)
    src = check.add_mutually_exclusive_group()
    src.add_argument("--base", help="Compare the branch with this git ref, e.g. origin/main")
    src.add_argument("--worktree", action="store_true",
                     help="Check uncommitted changes, including new untracked files")
    src.add_argument("--diff", type=Path, help="Unified diff file, or '-' for stdin")
    check.add_argument("--mode", choices=["council", "single"], help="All agents vote, or one model")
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
        print(f"Error: {e}", file=sys.stderr)
        return 1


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
    if args.out and args.out.exists() and not args.force:
        print(f"{args.out} already exists (use --force to overwrite).", file=sys.stderr)
        return 2
    editor = load_editor(args.config)
    try:
        result = draft(description, editor, title=args.title)
    except DraftError as e:
        failed = Path("runs") / f"draft-failed-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
        failed.parent.mkdir(parents=True, exist_ok=True)
        failed.write_text(e.answer, encoding="utf-8")
        print(f"Error: {e}\nThe last answer is in {failed}; nothing was written to specs/.", file=sys.stderr)
        print(f"Cost of this draft: {e.usage.summary()}", file=sys.stderr)
        return 1
    out = args.out or Path("specs") / f"{specfmt.slugify(result.title)}.md"
    if out.exists() and not args.force:
        print(f"{out} already exists (use --force to overwrite, or --out for another path).", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(result.text, encoding="utf-8")
    spec = specfmt.parse(result.text)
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
    result = est.estimate(spec, args.spec, load_editor(args.config), agent=args.agent, model=args.model,
                          noetivus_path=args.noetivus)
    saved = est.save(result)
    md = est.to_markdown(result)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
    if args.json:
        print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False))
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
    try:
        if args.set_to or args.raise_by:
            if args.set_to:
                st, message = bud.set_budget(spec, args.spec, args.set_to, args.noetivus)
            else:
                st, message = bud.raise_budget(spec, args.spec, args.raise_by)
            print(message)
            repo = bud.find_repo(args.spec.resolve().parent)
            if not guard.installed(repo.top):
                print("Warning: the budget guard is not installed here, so nothing tracks this budget or stops the "
                      "build. Run `spec-council guard install`, then restart Claude Code.")
        else:
            repo, stem = bud.resolve(spec, args.spec)
            st = bud.refresh(repo, stem)
            if st is None:
                print(f"{stem} has no budget. Set one with: spec-council budget {args.spec} --set <usd>")
                return 0
        print(bud.report(st))
    except bud.Unavailable as e:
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
    else:
        print(guard.install(Path.cwd()) if args.action == "install" else guard.uninstall(Path.cwd()))
    return 0


def _load(path: Path):
    if not path.exists():
        raise ValueError(f"Spec not found: {path}")
    return specfmt.load(path)


def cmd_lint(args) -> int:
    spec = _load(args.spec)
    findings = specfmt.lint(spec)
    for f in findings:
        print(f)
    errors = sum(f.level == "error" for f in findings)
    warnings = len(findings) - errors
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
    print(f"Checking {source} against {args.spec}", file=sys.stderr)
    report = run_check(spec, diff, load_checkers(args.config, args.mode), messages, source)
    md = to_markdown(report)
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


def cmd_mcp(args) -> int:
    from .mcp_server import serve

    return serve(args.root, args.config)


COMMANDS = {"budget": cmd_budget, "guard": cmd_guard, "draft": cmd_draft, "estimate": cmd_estimate, "actual": cmd_actual, "mcp": cmd_mcp, "benchmark": cmd_benchmark, "new": cmd_new, "lint": cmd_lint, "review": cmd_review, "lock": cmd_lock, "check": cmd_check}


if __name__ == "__main__":
    raise SystemExit(main())
