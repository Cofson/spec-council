"""Command line entry point.

    spec-council new "Title"                      start a spec from the template
    spec-council lint specs/x.md                  check the spec's structure
    spec-council review specs/x.md --config ...   multi-agent review, proposed spec
    spec-council lock specs/x.md                  mark an approved spec as locked
    spec-council benchmark                        how accurate is check? (cases with known answers)
    spec-council mcp                              MCP server over stdio, for Cursor, Codex and other clients
    spec-council check specs/x.md                 does the code change match the spec?
                                                  (uncommitted work, else the branch vs main)
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from . import spec as specfmt
from .check import auto_diff, git_diff, run_check, to_json, to_markdown, worktree_diff
from .council import load_checkers, load_council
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
    except (ProviderError, ValueError, KeyError) as e:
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
    _load(args.spec)
    text, spec = specfmt.lock(args.spec.read_text(encoding="utf-8"))
    args.spec.write_text(text, encoding="utf-8")
    print(f"Locked {args.spec}: version {spec.version}, {len(spec.requirements)} requirement(s), hash {spec.meta['locked_hash']}")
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


COMMANDS = {"mcp": cmd_mcp, "benchmark": cmd_benchmark, "new": cmd_new, "lint": cmd_lint, "review": cmd_review, "lock": cmd_lock, "check": cmd_check}


if __name__ == "__main__":
    raise SystemExit(main())
