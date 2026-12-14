"""Compliance check: does a code change do what the spec asks, and nothing else?

Each reviewer gets the spec's requirements and the diff, and answers in JSON:
for every requirement a status (covered, partial, missing, not_applicable) with
evidence, plus a list of changes the spec did not ask for. In council mode the
statuses are combined by majority vote; a tie goes to the weaker status, so the
report errs on the side of "look at this".

The result is an assessment for a person to read, not a merge gate by itself.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .providers import Provider, Usage, total_usage, usage_since
from .spec import Spec, requirements_hash

STATUSES = ("missing", "partial", "covered", "not_applicable")  # weakest first
ICON = {"covered": "✅ covered", "partial": "🟡 partial", "missing": "❌ missing", "not_applicable": "➖ n/a"}
MAX_DIFF_CHARS = 120_000
MAX_SCOPE_SHOWN = 8
OUTPUT_DIRS = ("runs/",)  # spec-council's own reports; never part of the change
REQ_ID_RE = re.compile(r"\bREQ-\d{1,4}\b")

CHECK_SYSTEM = """You are {name}, checking whether a code change implements a specification.
Your role: {role}

You get the spec's requirements (with IDs and acceptance criteria), its non-goals,
and a unified diff. For EVERY requirement decide:
- "covered": the diff implements it, including its acceptance criteria
- "partial": the diff implements part of it, or misses an acceptance criterion
- "missing": the diff does not implement it
- "not_applicable": the requirement cannot be judged from code (e.g. a process rule)
Judge only from the diff. Do not assume code exists outside it.
Also list changes in the diff that no requirement asks for (scope creep),
especially anything that touches a non-goal. At most 5 items, most important first,
one item per distinct change. Do not list tests or docs that only follow a change
you already listed, and do not list the spec itself.
The prompt says where the diff comes from (commits, or uncommitted work);
do not claim files were committed when the diff is uncommitted work.

Answer with JSON only, no prose, in exactly this shape:
{{"requirements": [{{"id": "REQ-001", "status": "covered", "evidence": "file.py: function f", "note": ""}}],
 "out_of_scope": [{{"summary": "what was changed", "files": ["path"]}}]}}"""


@dataclass
class ReqResult:
    id: str
    text: str
    status: str
    votes: dict[str, int] = field(default_factory=dict)
    evidence: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    referenced: bool = False


@dataclass
class CheckReport:
    spec: Spec
    results: list[ReqResult]
    out_of_scope: list[dict]
    reviewers: list[str]
    diff_truncated: bool = False
    raw: dict[str, str] = field(default_factory=dict)
    usage: Usage = field(default_factory=Usage)

    def counts(self) -> Counter:
        return Counter(r.status for r in self.results)

    def worst(self) -> str:
        present = {r.status for r in self.results}
        return next((s for s in STATUSES if s in present), "covered")


@dataclass
class Checker:
    name: str
    role: str
    provider: Provider

    def assess(self, prompt: str) -> tuple[dict, str]:
        text = self.provider.complete(CHECK_SYSTEM.format(name=self.name, role=self.role), prompt)
        return parse_json(text), text


def build_prompt(spec: Spec, diff: str, source: str = "") -> tuple[str, bool]:
    truncated = len(diff) > MAX_DIFF_CHARS
    if truncated:
        diff = diff[:MAX_DIFF_CHARS] + "\n[... diff truncated ...]\n"
    reqs = []
    for r in spec.requirements:
        crit = "".join(f"\n    - {c}" for c in r.criteria)
        reqs.append(f"- {r.id}: {r.text}{crit}")
    non_goals = _section(spec, ("non-goals", "non goals", "out of scope"))
    prompt = (
        f"Spec: {spec.title}\n"
        f"Diff source: {source or 'not stated'}\n\n<requirements>\n" + "\n".join(reqs) + "\n</requirements>\n\n"
        f"<non_goals>\n{non_goals or '(none listed)'}\n</non_goals>\n\n"
        f"<diff>\n{diff}\n</diff>"
    )
    return prompt, truncated


def _section(spec: Spec, names: tuple[str, ...]) -> str:
    out, inside = [], False
    for line in spec.body.splitlines():
        if line.startswith("#"):
            inside = any(n in line.lower() for n in names)
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a model answer (tolerates code fences and prose)."""
    text = text[:200_000]
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        data = json.loads(text[start : i + 1])
                        if isinstance(data, dict):
                            return data
                    except json.JSONDecodeError:
                        pass
                    break
        start = text.find("{", start + 1)
    return {}


def combine(spec: Spec, answers: list[tuple[str, dict]], referenced: set[str]) -> tuple[list[ReqResult], list[dict]]:
    results = []
    for req in spec.requirements:
        votes: Counter = Counter()
        evidence, notes = [], []
        for who, data in answers:
            item = next(
                (x for x in data.get("requirements", []) if isinstance(x, dict) and x.get("id") == req.id),
                None,
            )
            status = str(item.get("status", "")).lower() if item else ""
            if status not in STATUSES:
                status = "missing"
                notes.append(f"{who}: not assessed")
            votes[status] += 1
            if item and item.get("evidence"):
                evidence.append(str(item["evidence"]))
            if item and item.get("note"):
                notes.append(f"{who}: {item['note']}")
        top = max(votes.values()) if votes else 0
        tied = [s for s in STATUSES if votes.get(s) == top]
        status = tied[0] if tied else "missing"
        results.append(
            ReqResult(req.id, req.text, status, dict(votes), _dedupe(evidence), notes, req.id in referenced)
        )
    scope = _cluster_scope(answers)
    return results, scope


_WORD_RE = re.compile(r"[a-z0-9_.]{3,}")


def _words(text: str) -> set[str]:
    return {w.strip(".") for w in _WORD_RE.findall(text.lower())} - {""}


def _code_tokens(words: set[str]) -> set[str]:
    """Identifiers such as time.monotonic, _state or calls.log: strong evidence of the same change."""
    return {w for w in words if "." in w or "_" in w}


def _cluster_scope(answers: list[tuple[str, dict]]) -> list[dict]:
    """Merge out-of-scope items that several reviewers describe in different words.

    Two items are the same change when they share files and some wording, or when
    their wording overlaps strongly. Clusters raised by more reviewers come first.
    """
    clusters: list[dict] = []
    for who, data in answers:
        for item in (data.get("out_of_scope") or [])[:10]:
            if not isinstance(item, dict) or not str(item.get("summary", "")).strip():
                continue
            summary = str(item["summary"]).strip()
            files = {f for f in (item.get("files") or []) if isinstance(f, str)}
            words = _words(summary)
            for c in clusters:
                inter = len(words & c["words"])
                jac = inter / max(1, len(words | c["words"]))
                same_code = bool(_code_tokens(words) & _code_tokens(c["words"]))
                same_files = bool(files and files & c["files"])
                if (same_files and (jac >= 0.2 or same_code)) or (same_code and jac >= 0.15) or jac >= 0.5:
                    c["files"] |= files
                    c["words"] |= words
                    if who not in c["by"]:
                        c["by"].append(who)
                    break
            else:
                clusters.append({"summary": summary, "files": files, "words": words, "by": [who]})
    clusters.sort(key=lambda c: -len(c["by"]))
    return [{"summary": c["summary"], "files": sorted(c["files"]), "by": c["by"]} for c in clusters]


def _dedupe(items: list[str]) -> list[str]:
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def referenced_ids(diff: str, messages: str = "") -> set[str]:
    """Requirement IDs mentioned in added lines or commit messages."""
    added = "\n".join(l for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
    return set(REQ_ID_RE.findall(added + "\n" + messages))


def run_check(spec: Spec, diff: str, checkers: list[Checker], messages: str = "", source: str = "") -> CheckReport:
    if not spec.requirements:
        raise ValueError("The spec has no requirements with IDs (e.g. '- REQ-001: ...'). Run 'spec-council lint'.")
    if not diff.strip():
        raise ValueError("The diff is empty: nothing to check.")
    prompt, truncated = build_prompt(spec, diff, source)
    before = total_usage([c.provider for c in checkers])
    answers, raw = [], {}
    for c in checkers:
        data, text = c.assess(prompt)
        answers.append((c.name, data))
        raw[c.name] = text
    results, scope = combine(spec, answers, referenced_ids(diff, messages))
    used = usage_since(before, total_usage([c.provider for c in checkers]))
    return CheckReport(spec, results, scope, [c.name for c in checkers], truncated, raw, used)


SAFE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@{}^~-]*$")


def _git(*args: str, cwd: Path | None = None, ok=(0,)) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if proc.returncode not in ok:
        raise ValueError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def git_diff(base: str, cwd: Path | None = None) -> tuple[str, str]:
    """Diff and commit messages from the merge base of `base` to HEAD."""
    # A ref starting with "-" would be read as a git option (e.g. --output=FILE writes a file).
    if not SAFE_REF_RE.match(base) or ".." in base:
        raise ValueError(f"Not a valid git ref: {base!r}")
    diff = _git("diff", f"{base}...HEAD", cwd=cwd)
    messages = _git("log", f"{base}..HEAD", "--format=%B", cwd=cwd)
    return diff, messages


MAX_UNTRACKED_BYTES = 200_000


def _has_head(cwd: Path | None) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=cwd,
                          capture_output=True).returncode == 0


def worktree_diff(cwd: Path | None = None, exclude: tuple[str, ...] = (), against: str = "HEAD") -> str:
    """The working tree compared with `against` (default HEAD), plus new untracked files.

    With `against` = HEAD this is the uncommitted work. With `against` = a merge base it
    is everything done on the branch: commits and uncommitted edits together.
    `git diff` alone misses files that were never added, which is exactly where
    a fresh implementation usually lives, so untracked files are diffed against
    /dev/null without touching the index. Binary and very large files are skipped,
    and so are the spec itself and spec-council's own reports.
    """
    pathspec = ["--", "."] + [f":(exclude){x}" for x in (*exclude, *OUTPUT_DIRS)]
    if _has_head(cwd):
        parts = [_git("diff", against, *pathspec, cwd=cwd)]
    else:
        parts = [_git("diff", "--cached", *pathspec, cwd=cwd)]
    untracked = _git("ls-files", "--others", "--exclude-standard", "-z", cwd=cwd).split("\0")
    root = Path(cwd or ".")
    for name in sorted(n for n in untracked if n):
        if name in exclude or name.startswith(OUTPUT_DIRS):
            continue
        path = root / name
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_UNTRACKED_BYTES:
                continue
        except OSError:
            continue
        # exit code 1 just means "files differ"
        out = _git("diff", "--no-index", "--", "/dev/null", name, cwd=cwd, ok=(0, 1))
        if out and "Binary files" not in out.splitlines()[-1]:
            parts.append(out)
    return "".join(parts)


def default_base(cwd: Path | None = None) -> str | None:
    """First of origin/main, origin/master, main, master that exists and isn't HEAD itself."""
    if not _has_head(cwd):
        return None
    head = _git("rev-parse", "HEAD", cwd=cwd).strip()
    for ref in ("origin/main", "origin/master", "main", "master"):
        proc = subprocess.run(["git", "rev-parse", "--verify", "-q", ref], cwd=cwd, capture_output=True, text=True)
        if proc.returncode == 0 and proc.stdout.strip() != head:
            return ref
    return None


def auto_diff(spec_path: Path | None = None, cwd: Path | None = None) -> tuple[str, str, str]:
    """Pick what to check when neither --base nor --diff is given.

    On a branch: everything done since it left main/master, committed or not, so a
    stray untracked file can't hide the committed work. On main itself (or with no
    main to compare to): the uncommitted work.
    Returns (diff, commit messages, description).
    """
    if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=cwd, capture_output=True).returncode != 0:
        raise ValueError("Not a git repository. Pass --diff FILE (or '-' for stdin).")
    exclude: tuple[str, ...] = ()
    if spec_path is not None:
        try:
            top = Path(_git("rev-parse", "--show-toplevel", cwd=cwd).strip())
            exclude = (str(spec_path.resolve().relative_to(top.resolve())),)
        except ValueError:
            pass
    base = default_base(cwd)
    if base is not None:
        merge_base = _git("merge-base", base, "HEAD", cwd=cwd).strip()
        diff = worktree_diff(cwd, exclude, against=merge_base)
        messages = _git("log", f"{base}..HEAD", "--format=%B", cwd=cwd)
        source = f"everything on this branch since {base} (commits and uncommitted work, including new files)"
    else:
        diff, messages = worktree_diff(cwd, exclude), ""
        source = "uncommitted changes (including new files)"
    if not diff.strip():
        raise ValueError(
            "Nothing to check: no changes since main/master and no uncommitted work. "
            "Make the change (on a branch or uncommitted), or pass --base REF or --diff FILE."
        )
    return diff, messages, source


def safe_text(text: str) -> str:
    """Neutralise model- and diff-derived text before it goes into a Markdown report.

    Reports end up as PR comments. Model output is shaped by the diff, which is untrusted,
    so it must not be able to add HTML, hidden comments, images or links, @-mention people,
    or break out of a table cell.
    """
    text = " ".join(str(text).split())
    # "<" is enough to stop HTML tags and comments; leaving ">" readable keeps "->" and "a > b" intact.
    text = text.replace("&", "&amp;").replace("<", "&lt;")
    text = re.sub(r"!?\[([^\]]*)\]\(([^)]*)\)", r"\1", text)  # [label](url) and ![img](url) -> label
    text = re.sub(r"(?<![\w`])@(?=[A-Za-z0-9])", "@\u200b", text)  # no notifications
    text = text.replace("|", "\\|").replace("`", "'")
    return text


def _cell(text: str, limit: int = 90) -> str:
    text = safe_text(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def to_markdown(report: CheckReport) -> str:
    spec = report.spec
    c = report.counts()
    total = len(report.results)
    lock_line = f"locked v{spec.version}" if spec.status == "locked" else "draft (not locked)"
    if spec.status == "locked" and spec.meta.get("locked_hash") != requirements_hash(spec):
        lock_line += ", changed after locking"
    lines = [
        "<!-- spec-council:check -->",
        f"## Spec check: {safe_text(spec.title)}",
        "",
        f"Spec: {lock_line} · Reviewers: {', '.join(report.reviewers)}",
        "",
        f"**{c.get('covered', 0)}/{total} covered** · {c.get('partial', 0)} partial · "
        f"{c.get('missing', 0)} missing · {c.get('not_applicable', 0)} n/a · "
        f"{len(report.out_of_scope)} change(s) outside the spec",
        "",
        "| ID | Requirement | Status | Referenced | Evidence / notes |",
        "|---|---|---|---|---|",
    ]
    for r in report.results:
        detail = "; ".join(r.evidence[:2] + r.notes[:2]) or ""
        votes = ""
        if len(report.reviewers) > 1 and len(r.votes) > 1:
            votes = " (" + ", ".join(f"{k} {v}" for k, v in sorted(r.votes.items())) + ")"
        lines.append(
            f"| {r.id} | {_cell(r.text, 70)} | {ICON[r.status]}{votes} | {'yes' if r.referenced else '—'} | {_cell(detail)} |"
        )
    lines.append("")
    if report.out_of_scope:
        lines.append("### Changes the spec did not ask for")
        multi = len(report.reviewers) > 1
        for item in report.out_of_scope[:MAX_SCOPE_SHOWN]:
            files = ", ".join(f"`{safe_text(f)}`" for f in (item.get("files") or [])[:5] if isinstance(f, str))
            by = len(item.get("by") or [])
            who = f" — {by} of {len(report.reviewers)} reviewers" if multi else ""
            lines.append(f"- {_cell(item['summary'], 300)}" + (f" ({files})" if files else "") + who)
        hidden = len(report.out_of_scope) - MAX_SCOPE_SHOWN
        if hidden > 0:
            lines.append(f"- …and {hidden} more (see the JSON report)")
        lines.append("")
    if report.diff_truncated:
        lines.append(f"> The diff was longer than {MAX_DIFF_CHARS:,} characters and was cut. Requirements in the cut part may show as missing.")
        lines.append("")
    if spec.status != "locked":
        lines.append("> The spec is not locked. Lock it (`spec-council lock`) once it is approved, so checks run against a fixed version.")
        lines.append("")
    lines.append(f"_Cost of this check: {report.usage.summary()}._")
    lines.append("")
    lines.append("_Proposed assessment by spec-council, not a verdict. A person decides whether the change matches the spec._")
    return "\n".join(lines) + "\n"


def to_json(report: CheckReport) -> str:
    return json.dumps(
        {
            "spec": {
                "title": report.spec.title,
                "status": report.spec.status,
                "version": report.spec.version,
                "requirements_hash": requirements_hash(report.spec),
            },
            "reviewers": report.reviewers,
            "summary": dict(report.counts()),
            "requirements": [
                {
                    "id": r.id,
                    "text": r.text,
                    "status": r.status,
                    "votes": r.votes,
                    "referenced": r.referenced,
                    "evidence": r.evidence,
                    "notes": r.notes,
                }
                for r in report.results
            ],
            "out_of_scope": report.out_of_scope,
            "diff_truncated": report.diff_truncated,
            "usage": report.usage.as_dict(),
        },
        indent=2,
        ensure_ascii=False,
    )
