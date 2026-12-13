"""Measure how accurate `check` is on cases with a known answer.

A case is a folder with:
    spec.md         the spec
    change.diff     a unified diff
    expected.json   {"requirements": {"REQ-001": ["covered"], "REQ-002": ["missing", "partial"]},
                     "out_of_scope_keywords": ["sms", "calls.log|file"],
                     "no_out_of_scope_keywords": ["database"]}

An optional "why" map explains, per requirement, what the planted problem is, so
anyone can audit the expected answer; it is shown next to every miss.

Each requirement lists the statuses that count as correct (some gaps are fairly
"missing" or "partial"). A keyword entry may hold alternatives separated by "|";
it is found when any alternative appears in an out-of-scope item's summary or files.

Reported metrics:
    accuracy        requirements whose status is one of the accepted ones
    gap recall      planted gaps (no "covered" accepted) that were not reported as covered
    false alarms    requirements that should be covered but came back missing or partial
    scope recall    planted out-of-scope changes that were reported
    scope noise     forbidden keywords that showed up in out-of-scope items
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import spec as specfmt
from .check import Checker, run_check
from .providers import total_usage, usage_since


@dataclass
class CaseResult:
    name: str
    about: str
    seconds: float
    reqs: list[dict] = field(default_factory=list)  # id, expected, got, ok
    scope_found: list[tuple[str, bool]] = field(default_factory=list)
    scope_noise: list[str] = field(default_factory=list)
    scope_items: list[dict] = field(default_factory=list)
    error: str = ""


def load_cases(roots: Path | list[Path]) -> list[Path]:
    roots = [roots] if isinstance(roots, Path) else roots
    cases = [p for root in roots for p in sorted(root.iterdir()) if (p / "expected.json").is_file()]
    if not cases:
        raise ValueError(f"No benchmark cases (folders with expected.json) in {', '.join(map(str, roots))}")
    return cases


def _scope_text(items: list[dict]) -> str:
    return "\n".join(f"{i.get('summary', '')} {' '.join(i.get('files') or [])}" for i in items).lower()


def run_case(path: Path, checkers: list[Checker]) -> CaseResult:
    expected = json.loads((path / "expected.json").read_text(encoding="utf-8"))
    result = CaseResult(path.name, expected.get("about", ""), 0.0)
    spec = specfmt.load(path / "spec.md")
    diff = (path / "change.diff").read_text(encoding="utf-8")
    start = time.monotonic()
    try:
        report = run_check(spec, diff, checkers, source="benchmark diff (new files)")
    except Exception as e:  # a failing case must not stop the run
        result.error = f"{type(e).__name__}: {e}"
        result.seconds = time.monotonic() - start
        return result
    result.seconds = time.monotonic() - start
    got = {r.id: r.status for r in report.results}
    detail = {r.id: r for r in report.results}
    why = expected.get("why", {})
    for req_id, accepted in expected.get("requirements", {}).items():
        status = got.get(req_id, "missing")
        d = detail.get(req_id)
        result.reqs.append({"id": req_id, "expected": accepted, "got": status, "ok": status in accepted,
                            "why": why.get(req_id, ""),
                            # what the reviewers said, so every miss and false alarm can be audited
                            "votes": dict(d.votes) if d else {},
                            "evidence": list(d.evidence) if d else [],
                            "notes": list(d.notes) if d else []})
    result.scope_items = report.out_of_scope
    text = _scope_text(report.out_of_scope)
    for kw in expected.get("out_of_scope_keywords", []):
        result.scope_found.append((kw, any(alt.strip().lower() in text for alt in kw.split("|"))))
    for kw in expected.get("no_out_of_scope_keywords", []):
        if any(alt.strip().lower() in text for alt in kw.split("|")):
            result.scope_noise.append(kw)
    return result


def summarize(results: list[CaseResult]) -> dict:
    reqs = [r for c in results for r in c.reqs]
    gaps = [r for r in reqs if "covered" not in r["expected"]]
    should_cover = [r for r in reqs if r["expected"] == ["covered"]]
    scope = [ok for c in results for _, ok in c.scope_found]
    forbidden = sum(len(c.scope_noise) for c in results)

    def ratio(n: int, d: int) -> dict:
        return {"hit": n, "of": d, "rate": round(n / d, 3) if d else None}

    return {
        "cases": len(results),
        "errors": sum(bool(c.error) for c in results),
        "accuracy": ratio(sum(r["ok"] for r in reqs), len(reqs)),
        "gap_recall": ratio(sum(r["got"] != "covered" for r in gaps), len(gaps)),
        "false_alarms": ratio(sum(r["got"] in ("missing", "partial") for r in should_cover), len(should_cover)),
        "scope_recall": ratio(sum(scope), len(scope)),
        "scope_noise": forbidden,
        "seconds_total": round(sum(c.seconds for c in results), 1),
    }


def run_benchmark(root: Path | list[Path], checkers: list[Checker], log=print) -> tuple[list[CaseResult], dict]:
    before = total_usage([c.provider for c in checkers])
    results = []
    for path in load_cases(root):
        log(f"  {path.name} ...")
        results.append(run_case(path, checkers))
    summary = summarize(results)
    used = usage_since(before, total_usage([c.provider for c in checkers]))
    summary["usage"] = used.as_dict()
    summary["usage_text"] = used.summary()
    return results, summary


def _cut(text: str, limit: int = 400) -> str:
    text = " ".join(text.split()).replace("|", "/")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _kw(keyword: str) -> str:
    return keyword.replace("|", " / ")  # a raw "|" would split the Markdown table cell


def _pct(m: dict) -> str:
    return "n/a" if m["rate"] is None else f"{m['rate'] * 100:.0f}% ({m['hit']}/{m['of']})"


def to_markdown(results: list[CaseResult], summary: dict, reviewers: list[str]) -> str:
    lines = [
        "# spec-council check benchmark",
        "",
        f"Reviewers: {', '.join(reviewers)} · {summary['cases']} cases · {summary['seconds_total']}s total"
        + (f" · {summary['errors']} case(s) errored" if summary["errors"] else "")
        + (f" · {summary['usage_text']}" if summary.get("usage_text") else ""),
        "",
        "| Metric | Result | Meaning |",
        "|---|---|---|",
        f"| Accuracy | {_pct(summary['accuracy'])} | Requirement statuses that match the expected answer |",
        f"| Gap recall | {_pct(summary['gap_recall'])} | Planted gaps not reported as covered |",
        f"| False alarms | {_pct(summary['false_alarms'])} | Implemented requirements reported as missing or partial (lower is better) |",
        f"| Scope recall | {_pct(summary['scope_recall'])} | Planted out-of-scope changes that were reported |",
        f"| Scope noise | {summary['scope_noise']} | Forbidden topics that showed up as out-of-scope (lower is better) |",
        "",
        "| Case | Requirements (got / expected) | Out of scope | Time |",
        "|---|---|---|---|",
    ]
    for c in results:
        if c.error:
            lines.append(f"| {c.name} | ⚠️ {c.error[:80]} | | {c.seconds:.0f}s |")
            continue
        reqs = ", ".join(
            f"{'✅' if r['ok'] else '❌'} {r['id']} {r['got']}" + ("" if r["ok"] else f" (want {'/'.join(r['expected'])})")
            for r in c.reqs
        )
        scope = ", ".join(f"{'✅' if ok else '❌'} {_kw(kw)}" for kw, ok in c.scope_found)
        if c.scope_noise:
            scope += (", " if scope else "") + ", ".join(f"⚠️ {_kw(kw)}" for kw in c.scope_noise)
        lines.append(f"| {c.name} | {reqs} | {scope or '—'} | {c.seconds:.0f}s |")
    def said(r: dict) -> str:
        votes = ", ".join(f"{k} {v}" for k, v in sorted(r.get("votes", {}).items()))
        # every reviewer's note, each shortened on its own, so one long note can't hide the others
        words = " / ".join(_cut(w, 300) for w in (r.get("notes") or []) + (r.get("evidence") or [])[:2])
        return (f" Votes: {votes}." if votes else "") + (f" Reviewers said: {words}" if words else "")

    gaps = [(c.name, r) for c in results for r in c.reqs if not r["ok"] and "covered" not in r["expected"]]
    alarms = [(c.name, r) for c in results for r in c.reqs if not r["ok"] and "covered" in r["expected"]]
    if gaps:
        lines += ["", "### Missed gaps: what was planted, what the reviewers said", ""]
        lines += [f"- **{n} {r['id']}** (got {r['got']}): {r.get('why') or 'no explanation recorded'}.{said(r)}"
                  for n, r in gaps]
    if alarms:
        lines += ["", "### False alarms: working code that was flagged", "",
                  "Check each one: sometimes the reviewers are right and the expected answer is too strict.", ""]
        lines += [f"- **{n} {r['id']}** (got {r['got']}, expected {'/'.join(r['expected'])}).{said(r)}" for n, r in alarms]
    noisy = [(c.name, kw, c.scope_items) for c in results for kw in c.scope_noise]
    if noisy:
        lines += ["", "### Scope noise: what was flagged", ""]
        for n, kw, items in noisy:
            hits = [i["summary"] for i in items if any(a.strip().lower() in
                    f"{i.get('summary', '')} {' '.join(i.get('files') or [])}".lower() for a in kw.split("|"))]
            lines.append(f"- **{n}** ({_kw(kw)}): {_cut('; '.join(hits))}")
    return "\n".join(lines) + "\n"


def to_json(results: list[CaseResult], summary: dict, reviewers: list[str]) -> str:
    return json.dumps(
        {
            "reviewers": reviewers,
            "summary": summary,
            "cases": [
                {"name": c.name, "about": c.about, "seconds": round(c.seconds, 1), "error": c.error,
                 "requirements": c.reqs,
                 "out_of_scope_found": [{"keyword": k, "found": ok} for k, ok in c.scope_found],
                 "out_of_scope_noise": c.scope_noise,
                 "out_of_scope_items": c.scope_items}
                for c in results
            ],
        },
        indent=2,
        ensure_ascii=False,
    )
