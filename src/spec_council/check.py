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

from .providers import Provider
from .spec import Spec, requirements_hash

STATUSES = ("missing", "partial", "covered", "not_applicable")  # weakest first
ICON = {"covered": "✅ covered", "partial": "🟡 partial", "missing": "❌ missing", "not_applicable": "➖ n/a"}
MAX_DIFF_CHARS = 120_000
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
especially anything that touches a non-goal.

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


def build_prompt(spec: Spec, diff: str) -> tuple[str, bool]:
    truncated = len(diff) > MAX_DIFF_CHARS
    if truncated:
        diff = diff[:MAX_DIFF_CHARS] + "\n[... diff truncated ...]\n"
    reqs = []
    for r in spec.requirements:
        crit = "".join(f"\n    - {c}" for c in r.criteria)
        reqs.append(f"- {r.id}: {r.text}{crit}")
    non_goals = _section(spec, ("non-goals", "non goals", "out of scope"))
    prompt = (
        f"Spec: {spec.title}\n\n<requirements>\n" + "\n".join(reqs) + "\n</requirements>\n\n"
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
    scope: list[dict] = []
    seen = set()
    for who, data in answers:
        for item in data.get("out_of_scope", []) or []:
            if not isinstance(item, dict) or not item.get("summary"):
                continue
            key = item["summary"].strip().lower()
            if key in seen:
                continue
            seen.add(key)
            scope.append({"summary": item["summary"].strip(), "files": item.get("files", []), "by": who})
    return results, scope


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


def run_check(spec: Spec, diff: str, checkers: list[Checker], messages: str = "") -> CheckReport:
    if not spec.requirements:
        raise ValueError("The spec has no requirements with IDs (e.g. '- REQ-001: ...'). Run 'spec-council lint'.")
    if not diff.strip():
        raise ValueError("The diff is empty: nothing to check.")
    prompt, truncated = build_prompt(spec, diff)
    answers, raw = [], {}
    for c in checkers:
        data, text = c.assess(prompt)
        answers.append((c.name, data))
        raw[c.name] = text
    results, scope = combine(spec, answers, referenced_ids(diff, messages))
    return CheckReport(spec, results, scope, [c.name for c in checkers], truncated, raw)


SAFE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@{}^~-]*$")


def git_diff(base: str, cwd: Path | None = None) -> tuple[str, str]:
    """Diff and commit messages from the merge base of `base` to HEAD."""
    # A ref starting with "-" would be read as a git option (e.g. --output=FILE writes a file).
    if not SAFE_REF_RE.match(base) or ".." in base:
        raise ValueError(f"Not a valid git ref: {base!r}")

    def git(*args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise ValueError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc.stdout

    diff = git("diff", f"{base}...HEAD")
    messages = git("log", f"{base}..HEAD", "--format=%B")
    return diff, messages


def safe_text(text: str) -> str:
    """Neutralise model- and diff-derived text before it goes into a Markdown report.

    Reports end up as PR comments. Model output is shaped by the diff, which is untrusted,
    so it must not be able to add HTML, hidden comments, images or links, @-mention people,
    or break out of a table cell.
    """
    text = " ".join(str(text).split())
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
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
        for item in report.out_of_scope:
            files = ", ".join(f"`{safe_text(f)}`" for f in (item.get("files") or [])[:5] if isinstance(f, str))
            lines.append(f"- {_cell(item['summary'], 300)}" + (f" ({files})" if files else ""))
        lines.append("")
    if report.diff_truncated:
        lines.append(f"> The diff was longer than {MAX_DIFF_CHARS:,} characters and was cut. Requirements in the cut part may show as missing.")
        lines.append("")
    if spec.status != "locked":
        lines.append("> The spec is not locked. Lock it (`spec-council lock`) once it is approved, so checks run against a fixed version.")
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
        },
        indent=2,
        ensure_ascii=False,
    )
