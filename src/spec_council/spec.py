"""Spec format: frontmatter, requirement IDs, acceptance criteria, lint and lock.

A spec is a Markdown file. It may start with simple frontmatter:

    ---
    id: rate-limiter
    title: API rate limiter
    status: draft            # draft | locked
    version: 1
    ---

Requirements are bullets that start with an ID such as REQ-001. Indented
bullets under a requirement are its acceptance criteria:

    - REQ-001: Each API key gets 100 requests per minute.
      - A 101st request within the same minute is rejected.

No YAML library is used: frontmatter is flat `key: value` lines.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

REQ_RE = re.compile(r"^(\s*)[-*+]\s+\**\s*(REQ-\d{1,4})\s*\**\s*[:.)\-–]?\s*(.*)$")
BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
NON_GOALS = ("non-goals", "non goals", "out of scope", "ne-ciljevi")


@dataclass
class Requirement:
    id: str
    text: str
    line: int
    criteria: list[str] = field(default_factory=list)


@dataclass
class Spec:
    meta: dict[str, str]
    body: str
    requirements: list[Requirement]
    headings: list[str]

    @property
    def title(self) -> str:
        if self.meta.get("title"):
            return self.meta["title"]
        for h in self.headings:
            return re.sub(r"^spec:\s*", "", h, flags=re.IGNORECASE)
        return "Untitled spec"

    @property
    def status(self) -> str:
        return self.meta.get("status", "draft").lower()

    @property
    def version(self) -> int:
        try:
            return int(self.meta.get("version", "0"))
        except ValueError:
            return 0

    def requirement(self, req_id: str) -> Requirement | None:
        return next((r for r in self.requirements if r.id == req_id), None)


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines(keepends=True)
    if lines[0].strip() != "---":
        return {}, text
    meta: dict[str, str] = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return meta, "".join(lines[i + 1 :]).lstrip("\n")
        if ":" in line and not line.lstrip().startswith("#"):
            key, value = line.split(":", 1)
            value = value.split(" #", 1)[0].strip().strip('"').strip("'")
            meta[key.strip().lower()] = value
    return {}, text  # unterminated frontmatter: treat as plain body


def render_frontmatter(meta: dict[str, str]) -> str:
    if not meta:
        return ""
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in meta.items()) + "---\n\n"


def parse(text: str) -> Spec:
    meta, body = split_frontmatter(text)
    reqs: list[Requirement] = []
    headings: list[str] = []
    current: Requirement | None = None
    current_indent = 0
    offset = text.count("\n") - body.count("\n")  # line numbers relative to the file
    for n, line in enumerate(body.splitlines(), start=1 + offset):
        h = HEADING_RE.match(line)
        if h:
            headings.append(h.group(2).strip())
            current = None
            continue
        m = REQ_RE.match(line)
        if m:
            current = Requirement(id=m.group(2), text=m.group(3).strip(), line=n)
            current_indent = len(m.group(1))
            reqs.append(current)
            continue
        b = BULLET_RE.match(line)
        if b and current is not None:
            if len(b.group(1)) > current_indent:
                current.criteria.append(b.group(2).strip())
                continue
            current = None
        elif current is not None and line.strip() and not line.startswith(" "):
            current = None
    return Spec(meta=meta, body=body, requirements=reqs, headings=headings)


def load(path: Path) -> Spec:
    return parse(path.read_text(encoding="utf-8"))


@dataclass
class Finding:
    level: str  # "error" | "warning"
    message: str
    line: int | None = None

    def __str__(self) -> str:
        where = f"line {self.line}: " if self.line else ""
        return f"{self.level.upper()}: {where}{self.message}"


def lint(spec: Spec) -> list[Finding]:
    out: list[Finding] = []
    if not spec.headings and "title" not in spec.meta:
        out.append(Finding("error", "Spec has no title (add a '# Title' heading or 'title:' in frontmatter)."))
    if not spec.requirements:
        out.append(Finding("error", "No requirements found. Write them as bullets starting with an ID, e.g. '- REQ-001: ...'."))
    seen: dict[str, int] = {}
    for r in spec.requirements:
        if r.id in seen:
            out.append(Finding("error", f"{r.id} is used twice (first on line {seen[r.id]}).", r.line))
        seen.setdefault(r.id, r.line)
        if not r.text:
            out.append(Finding("error", f"{r.id} has no text.", r.line))
        if not r.criteria:
            out.append(Finding("warning", f"{r.id} has no acceptance criteria (indented bullets under it).", r.line))
    if not any(any(k in h.lower() for k in NON_GOALS) for h in spec.headings):
        out.append(Finding("warning", "No 'Non-goals' / 'Out of scope' section. Agents use it to spot scope creep."))
    if spec.status not in ("draft", "locked"):
        out.append(Finding("warning", f"Unknown status '{spec.status}'. Use 'draft' or 'locked'."))
    if spec.status == "locked" and spec.meta.get("locked_hash") != requirements_hash(spec):
        out.append(Finding("warning", "Spec is marked locked but its requirements changed after locking. Run 'spec-council lock' again."))
    return out


def requirements_hash(spec: Spec) -> str:
    """Hash of requirement IDs, texts and criteria. Prose edits elsewhere don't change it."""
    h = hashlib.sha256()
    for r in spec.requirements:
        h.update(f"{r.id}\x1f{' '.join(r.text.split())}\x1f".encode())
        for c in r.criteria:
            h.update(f"{' '.join(c.split())}\x1e".encode())
        h.update(b"\x1d")
    return h.hexdigest()[:16]


def lock(text: str, today: date | None = None, now: datetime | None = None,
         branch: str | None = None) -> tuple[str, Spec]:
    """Return the spec text marked as locked, with a bumped version and a requirements hash.

    Also records when (locked_at_time, with time zone) and on which git branch the
    spec was locked, so `spec-council actual` can measure the build from that point.
    Neither is part of the requirements hash.
    """
    spec = parse(text)
    errors = [f for f in lint(spec) if f.level == "error"]
    if errors:
        raise ValueError("Cannot lock a spec with errors:\n" + "\n".join(str(e) for e in errors))
    meta = dict(spec.meta)
    meta.setdefault("title", spec.title)
    meta["status"] = "locked"
    meta["version"] = str(spec.version + 1)
    moment = now or datetime.now().astimezone()
    meta["locked_at"] = (today or moment.date()).isoformat()
    meta["locked_at_time"] = moment.isoformat(timespec="seconds")
    meta["branch"] = (branch or "none").strip() or "none"
    meta["locked_hash"] = requirements_hash(spec)
    new_text = render_frontmatter(meta) + spec.body
    return new_text, parse(new_text)


# Letters that Unicode does not decompose into a base letter plus a mark.
_TRANSLIT = str.maketrans({"đ": "dj", "Đ": "Dj", "ß": "ss", "æ": "ae", "Æ": "Ae", "ø": "o", "Ø": "O",
                           "œ": "oe", "Œ": "Oe", "ł": "l", "Ł": "L", "þ": "th", "ı": "i"})


def slugify(title: str) -> str:
    """ASCII file name from a title: 'Praćenje đaka' -> 'pracenje-djaka' (accents kept as base letters)."""
    import unicodedata

    text = unicodedata.normalize("NFKD", title.translate(_TRANSLIT))
    text = "".join(c for c in text if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "spec"


TEMPLATE = """---
id: {slug}
title: {title}
status: draft
version: 0
started_at_time: {started}
---

# {title}

## Goal
What problem this solves and for whom, in two or three sentences.

## Non-goals
- What this work deliberately does not do.

## Requirements
- REQ-001: The first thing the system must do.
  - An acceptance criterion someone can check.
- REQ-002: The second thing the system must do.
  - An acceptance criterion someone can check.

## Open questions
- Anything still undecided.
"""


def now_iso() -> str:
    """Local time with time zone, to the second (used for started_at_time and locked_at_time)."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_spec(title: str) -> str:
    return TEMPLATE.format(title=title.strip(), slug=slugify(title), started=now_iso())
