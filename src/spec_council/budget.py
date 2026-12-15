"""The approved budget of a build: storage, live spend and forecast (specs/budget-guard.md).

Files, in the repository's main working tree:

    runs/budgets/<id>-v<version>.json             the budget, warnings, stops
    runs/budgets/<id>-v<version>/<session>.json   what each session has spent
    runs/handoff/<id>-v<version>.md               written by the guard at the stop

Spend is read from Claude Code's transcripts: the messages on the spec branch,
in this repository, after the lock. Every message is counted once, by its ID.
A problem reading any of this raises Unavailable; it never counts as zero.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import pricing
from .spec import Spec, now_iso

ID_RE = re.compile(r"[a-z0-9-]+")
STEM_RE = re.compile(r"([a-z0-9-]+)-v(\d+)")
WARNING_LEVELS = (50, 80)
MARGIN_TURNS = 3


class BudgetError(ValueError):
    """A request that cannot be carried out; nothing was changed."""


class Unavailable(RuntimeError):
    """The spend cannot be tracked right now. Not the same as no budget, or no spend."""


# -- git --------------------------------------------------------------------------

def git(args: list[str], cwd: Path) -> str | None:
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace", timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


@dataclass
class Repo:
    top: Path            # the checkout we are in
    branch: str
    folders: list[Path]  # every worktree; the main one first

    @property
    def root(self) -> Path:
        return self.folders[0]

    @property
    def budgets(self) -> Path:
        return self.root / "runs" / "budgets"


def find_repo(cwd: Path) -> Repo | None:
    out = git(["rev-parse", "--show-toplevel", "--abbrev-ref", "HEAD"], cwd)
    if not out or len(out.splitlines()) < 2:
        return None
    top, branch = out.splitlines()[:2]
    listing = git(["worktree", "list", "--porcelain"], cwd) or ""
    folders = [Path(x[len("worktree "):]) for x in listing.splitlines() if x.startswith("worktree ")]
    return Repo(Path(top), branch, folders or [Path(top)])


# -- files ------------------------------------------------------------------------

@contextlib.contextmanager
def locked(repo: Repo, stem: str):
    """Exclusive lock for one build, so parallel hooks lose nothing (REQ-002)."""
    repo.budgets.mkdir(parents=True, exist_ok=True)
    with open(repo.budgets / f".{stem}.lock", "a+b") as f:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        except ImportError:  # Windows
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path: Path, data: dict) -> None:
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def stem_for(spec_id: str, version: int) -> str:
    if not ID_RE.fullmatch(spec_id):
        raise BudgetError(f"The spec id '{spec_id}' is used in file names and may only contain a-z, 0-9 and '-'.")
    return f"{spec_id}-v{version}"


def read_budget(repo: Repo, stem: str) -> dict | None:
    """The budget, or None when none was ever set. Raises Unavailable when it is lost or damaged (REQ-007)."""
    path = repo.budgets / f"{stem}.json"
    if not path.exists():
        if any((repo.budgets / stem).glob("*.json")):
            raise Unavailable(f"the budget file runs/budgets/{stem}.json is missing")
        return None
    try:
        b = json.loads(path.read_text(encoding="utf-8"))
        amount = b["budget_usd"]
        ok = (isinstance(amount, (int, float)) and math.isfinite(amount) and amount > 0 and isinstance(b["branch"], str)
              and isinstance(b["prices"], dict) and b["prices"]
              and all(isinstance(b[k], list) for k in ("changes", "warnings", "warned", "stops", "notes", "requirements")))
        datetime.fromisoformat(b["since"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Unavailable(f"the budget file runs/budgets/{stem}.json is unreadable") from e
    if not ok:
        raise Unavailable(f"the budget file runs/budgets/{stem}.json is damaged")
    return b


def save_budget(repo: Repo, stem: str, b: dict) -> None:
    write_json(repo.budgets / f"{stem}.json", b)


def active_stem(repo: Repo) -> str | None:
    """The build the checked-out branch belongs to: its newest spec version with a budget."""
    found: list[tuple[int, str]] = []
    if not repo.budgets.is_dir():
        return None
    for stem in {p.stem if p.suffix == ".json" else p.name for p in repo.budgets.iterdir()}:
        m = STEM_RE.fullmatch(stem)
        if not m:
            continue
        branch = f"spec/{m.group(1)}"
        for path in [repo.budgets / f"{stem}.json", *(repo.budgets / stem).glob("*.json")]:
            try:  # a damaged budget file still belongs to a branch: the sessions recorded it too
                branch = json.loads(path.read_text(encoding="utf-8"))["branch"]
                break
            except (OSError, ValueError, KeyError, TypeError):
                continue
        else:
            if not (repo.budgets / f"{stem}.json").exists():
                continue  # an empty folder is not a budget
        if branch == repo.branch:
            found.append((int(m.group(2)), stem))
    return max(found)[1] if found else None


# -- transcripts --------------------------------------------------------------------

def epoch(value) -> float | None:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return None


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


class Window:
    """Which messages belong to the build (the same rule as `actual`), and what they cost."""

    def __init__(self, repo: Repo, b: dict):
        self.branch, self.since, self.prices = b["branch"], epoch(b["since"]), b["prices"]
        self.roots = [os.path.realpath(f) for f in repo.folders]
        self._cwds: dict[str, bool] = {}

    def has(self, e: dict, ts: float | None) -> bool:
        if ts is None or ts < self.since or e.get("gitBranch") != self.branch:
            return False
        cwd = e.get("cwd")
        if not isinstance(cwd, str) or not cwd:
            return False
        if cwd not in self._cwds:
            c = os.path.realpath(cwd)
            self._cwds[cwd] = any(c == r or c.startswith(r + os.sep) for r in self.roots)
        return self._cwds[cwd]


def new_state(session: str, transcript: str, branch: str) -> dict:
    return {"session": session, "transcript": transcript, "branch": branch, "files": {}, "messages": {},
            "prompt_at": None, "unknown_models": [], "error": None, "told": None}


def state_path(repo: Repo, stem: str, session: str) -> Path:
    return repo.budgets / stem / (re.sub(r"[^A-Za-z0-9_-]", "_", session)[:100] + ".json")


def read_state(path: Path) -> dict | None:
    """One session's state, or None when it is missing or damaged (the caller rebuilds it)."""
    try:
        s = json.loads(path.read_text(encoding="utf-8"))
        ok = (isinstance(s["files"], dict) and isinstance(s["transcript"], str) and isinstance(s["session"], str)
              and all(isinstance(c, (int, float)) and isinstance(t, (int, float)) for c, t in s["messages"].values()))
        return s if ok and {"error", "told", "prompt_at", "unknown_models"} <= set(s) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def session_files(transcript: Path) -> list[Path]:
    """The session's transcript and those of its subagents."""
    sub = transcript.with_suffix("") / "subagents"
    return [transcript, *(sorted(sub.rglob("*.jsonl")) if sub.is_dir() else [])]


def scan(state: dict, window: Window, extra: list[Path] = (), *, tolerant: bool = False) -> None:
    """Read what was appended since the last time (REQ-002).

    Raises Unavailable on a lost or malformed transcript. `tolerant` is for a
    budget the user sets again: it skips what cannot be read.
    """
    for gone in [f for f in state["files"] if not os.path.exists(f)]:
        if not tolerant:
            raise Unavailable(f"a transcript that was already counted is missing: {gone}")
        del state["files"][gone]
    for path in dict.fromkeys([*session_files(Path(state["transcript"])), *extra, *map(Path, state["files"])]):
        if not path.exists():
            continue  # not written yet: not a failure
        offset = state["files"].get(str(path), 0)
        try:
            with open(path, "rb") as f:
                if os.fstat(f.fileno()).st_size < offset:
                    offset = 0  # rewritten; messages are counted by ID, so reading again is safe
                f.seek(offset)
                data = f.read()
        except OSError as e:
            if tolerant:
                continue
            raise Unavailable(f"a transcript cannot be read: {path}") from e
        for line in data[:data.rfind(b"\n") + 1].splitlines(keepends=True):  # an incomplete last line waits
            if line.strip():
                try:
                    entry = json.loads(line)
                    if not isinstance(entry, dict):
                        raise ValueError("not an object")
                    _count(state, window, entry)
                except (ValueError, TypeError, AttributeError) as e:
                    if not tolerant:
                        raise Unavailable(f"a transcript has a malformed line: {path} at byte {offset}") from e
            offset += len(line)
            state["files"][str(path)] = offset


def _count(state: dict, window: Window, e: dict) -> None:
    kind = e.get("type")
    if kind == "user":
        if _is_prompt(e):
            ts = epoch(e.get("timestamp"))
            if ts and ts > (state["prompt_at"] or 0):
                state["prompt_at"] = ts
        return
    if kind != "assistant":
        return
    m = e.get("message") or {}
    if e.get("isApiErrorMessage") is True or m.get("model") == "<synthetic>" or not m.get("id") or not m.get("usage"):
        return
    ts = epoch(e.get("timestamp"))
    if not window.has(e, ts):
        return
    model = m.get("model") or "unknown"
    cost, known = pricing.message_cost(model, m["usage"], window.prices)
    if not known and model not in state["unknown_models"]:
        state["unknown_models"].append(model)
    prev = state["messages"].get(m["id"])
    if prev is None:
        state["messages"][m["id"]] = [cost, ts]
    elif cost > prev[0]:  # one response spans several lines; the early ones may be partial
        state["messages"][m["id"]] = [cost, prev[1]]


def _is_prompt(e: dict) -> bool:
    """Something the user typed, not a tool result, a skill's text or a task notification."""
    if e.get("isMeta") or e.get("isSidechain"):
        return False
    origin = e.get("origin")
    if isinstance(origin, dict) and origin.get("kind"):
        return origin["kind"] == "human"
    content = (e.get("message") or {}).get("content")
    if isinstance(content, list):
        return not any(isinstance(c, dict) and c.get("type") == "tool_result" for c in content)
    return isinstance(content, str)


def projects_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def repo_transcripts(repo: Repo, since: float) -> list[Path]:
    """Main transcripts of sessions in this repository that were written to after the lock."""
    out = []
    base = projects_dir()
    if not base.is_dir():
        return out
    prefixes = {re.sub(r"[^A-Za-z0-9]", "-", str(p)) for f in repo.folders for p in (f, os.path.realpath(f))}
    for d in base.iterdir():
        if any(d.name == p or d.name.startswith(p + "-") for p in prefixes):
            for t in d.glob("*.jsonl"):
                with contextlib.suppress(OSError):
                    if max(f.stat().st_mtime for f in session_files(t)) >= since:
                        out.append(t)
    return sorted(out)


def load_states(repo: Repo, stem: str, window: Window) -> dict[Path, dict]:
    """Every session's state. A damaged one is rebuilt from its transcript (REQ-007)."""
    states = {}
    for path in sorted((repo.budgets / stem).glob("*.json")):
        if path.name.startswith("."):
            continue
        state = read_state(path)
        if state is None:
            transcript = next(iter(projects_dir().glob(f"*/{path.stem}.jsonl")), None)
            if transcript is None:
                raise Unavailable(f"the session state {path.name} is damaged and its transcript was not found")
            state = new_state(path.stem, str(transcript), window.branch)
            scan(state, window)
            write_json(path, state)
        states[path] = state
    return states


def messages(states) -> dict[str, list]:
    """Message ID -> [cost, time] over all sessions. Resumed sessions copy messages; each counts once."""
    out: dict[str, list] = {}
    for s in states:
        for mid, (cost, ts) in s["messages"].items():
            prev = out.get(mid)
            if prev is None:
                out[mid] = [cost, ts]
            else:
                out[mid] = [max(cost, prev[0]), min(ts, prev[1])]
    return out


# -- forecast (REQ-004) ----------------------------------------------------------------

@dataclass
class Forecast:
    finished: list[dict] = field(default_factory=list)    # {id, sha, subject, at}
    unfinished: list[dict] = field(default_factory=list)  # {id, text, usd or None}
    usd: float | None = None


def finished_requirements(repo: Repo, branch: str, since: float) -> dict[str, dict]:
    """Requirement ID -> the first commit after the lock whose `Spec-Finished:` trailer names it."""
    fmt = "%H%x1f%cI%x1f%s%x1f%(trailers:key=Spec-Finished,valueonly,separator=%x2C)%x1e"
    log = git(["log", "--reverse", f"--since={int(since)}", f"--format={fmt}", branch, "--"], repo.top) or ""
    out: dict[str, dict] = {}
    for rec in log.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) != 4:
            continue
        at = epoch(parts[1])
        if at is None or at < since:
            continue
        for rid in re.findall(r"REQ-\d{1,4}", parts[3]):
            out.setdefault(rid, {"id": rid, "sha": parts[0], "subject": parts[2], "at": at})
    return out


def load_estimate(repo: Repo, stem: str, locked_hash: str | None) -> dict | None:
    for top in dict.fromkeys((repo.top, repo.root)):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            e = json.loads((top / "runs" / "estimates" / f"{stem}.json").read_text(encoding="utf-8"))
            if locked_hash is None or e["spec"].get("locked_hash") == locked_hash:
                return e
    return None


def forecast(requirements: list[dict], done: dict[str, dict], estimate: dict | None, msgs: dict[str, list]) -> Forecast:
    """Spend so far + the unfinished requirements, scaled by how the finished ones compared with the estimate.

    The estimate has a one-off session base next to the per-requirement figures.
    The spend includes that shared cost, so the base is part of the estimate it
    is compared with; until a requirement is finished it is still to come.
    """
    usd = {r["id"]: r.get("usd_p50") for r in (estimate or {}).get("requirements", [])}
    f = Forecast()
    for r in requirements:
        if r["id"] in done:
            f.finished.append(done[r["id"]])
        else:
            f.unfinished.append({**r, "usd": usd.get(r["id"])})
    if not all(isinstance(usd.get(r["id"]), (int, float)) for r in requirements):
        return f
    base = ((estimate or {}).get("base") or {}).get("usd_p50") or 0.0
    spend = sum(c for c, _ in msgs.values())
    if f.finished:
        cutoff = max(d["at"] for d in f.finished) + 1  # commit times have no fractions of a second
        before = sum(c for c, t in msgs.values() if t < cutoff)
        estimated = base + sum(usd[d["id"]] for d in f.finished)
        scale, to_come = (before / estimated if estimated > 0 and before > 0 else 1.0), 0.0
    else:
        before, scale, to_come = 0.0, 1.0, base
    in_progress = spend - before
    rest = [u["usd"] * scale for u in f.unfinished]
    if rest:  # work in progress is in the spend already: do not count it twice
        rest[0] = max(0.0, rest[0] + to_come - in_progress)
    f.usd = spend + sum(rest)
    return f


# -- the state of a build -----------------------------------------------------------------

@dataclass
class Status:
    stem: str
    budget: dict
    msgs: dict[str, list]
    forecast: Forecast

    @property
    def amount(self) -> float:
        return self.budget["budget_usd"]

    @property
    def spend(self) -> float:
        return sum(c for c, _ in self.msgs.values())

    @property
    def margin(self) -> float:
        last = sorted(self.msgs.values(), key=lambda m: m[1])[-MARGIN_TURNS:]
        return sum(c for c, _ in last) / len(last) if last else 0.0

    @property
    def stop_point(self) -> float:
        return self.amount - self.margin

    @property
    def stopped(self) -> bool:
        return is_stopped(self.budget)

    @property
    def label(self) -> str:
        return "stopped" if self.stopped else "warned" if self.budget["warned"] else "ok"

    def spend_after_stop(self) -> float:
        """Spend after the first stop that was never cleared."""
        if not self.stopped:
            return 0.0
        at = epoch(self.budget["stops"][-1]["at"])
        return sum(c for c, t in self.msgs.values() if t > at)


def is_stopped(b: dict) -> bool:
    return bool(b["stops"]) and not b["stops"][-1].get("cleared_at")


def status(repo: Repo, stem: str, b: dict, states) -> Status:
    msgs = messages(states)
    done = finished_requirements(repo, b["branch"], epoch(b["since"]))
    return Status(stem, b, msgs, forecast(b["requirements"], done, load_estimate(repo, stem, b.get("locked_hash")), msgs))


def record_spend(st: Status) -> None:
    """Keep the figures in the budget file current (REQ-005)."""
    after = st.spend_after_stop()
    st.budget["spend"] = {"usd": round(st.spend, 6), "remaining_usd": round(max(0.0, st.amount - st.spend), 6),
                          "overshoot_usd": round(max(0.0, st.spend - st.amount), 6), "after_stop_usd": round(after, 6),
                          "updated_at": now_iso()}


def _update_all(repo: Repo, stem: str, b: dict, *, tolerant: bool) -> dict[Path, dict]:
    """Bring every session of the build up to date, in memory."""
    window = Window(repo, b)
    if tolerant:
        paths = sorted((repo.budgets / stem).glob("*.json"))
        states = {p: s for p in paths if not p.name.startswith(".") and (s := read_state(p))}
    else:
        states = load_states(repo, stem, window)
    for t in repo_transcripts(repo, window.since):
        states.setdefault(state_path(repo, stem, t.stem), new_state(t.stem, str(t), b["branch"]))
    for s in states.values():
        scan(s, window, tolerant=tolerant)
        s["error"] = s["told"] = None
    return {p: s for p, s in states.items() if s["messages"] or p.exists()}


def refresh(repo: Repo, stem: str) -> Status | None:
    """Read all transcripts of the build and return its status; None when it has no budget."""
    with locked(repo, stem):
        b = read_budget(repo, stem)
        if b is None:
            return None
        states = _update_all(repo, stem, b, tolerant=False)
        for p, s in states.items():
            write_json(p, s)
        st = status(repo, stem, b, states.values())
        record_spend(st)
        save_budget(repo, stem, b)
        return st


# -- setting it (REQ-001) --------------------------------------------------------------------

def parse_amount(text: str) -> float:
    try:
        v = float(text)
    except ValueError:
        raise BudgetError(f"'{text}' is not an amount in dollars.") from None
    if not math.isfinite(v) or v <= 0:
        raise BudgetError(f"The amount must be a number greater than zero, not '{text}'.")
    return v


def resolve(spec: Spec, spec_path: Path) -> tuple[Repo, str]:
    if spec.status != "locked" or not spec.meta.get("locked_at_time"):
        raise BudgetError("A budget needs a locked spec. Lock it with `spec-council lock`.")
    stem = stem_for(spec.meta.get("id") or spec_path.stem, spec.version)
    repo = find_repo(spec_path.resolve().parent)
    if repo is None:
        raise BudgetError("A budget needs a git repository with at least one commit: "
                          "spend is measured on the spec's branch.")
    return repo, stem


def _prices(noetivus_path: str | None) -> tuple[dict, str]:
    from . import noetivus as noet

    with contextlib.suppress(noet.NoetivusError, ValueError, OSError):
        raw = noet.prices(noet.locate(noetivus_path))
        need = ("input", "write5m", "write1h", "hit", "output")
        table = {m: p for m, p in raw["prices"].items() if all(isinstance(p.get(k), (int, float)) for k in need)}
        if table:
            return table, str(raw.get("asOf") or "unknown")
    return pricing.BUNDLED_RAW, pricing.BUNDLED_AS_OF


def set_budget(spec: Spec, spec_path: Path, amount: str, noetivus_path: str | None = None) -> tuple[Status, str]:
    """Approve a budget, or replace it. Also repairs tracking (REQ-007)."""
    from .actual import spec_branch

    repo, stem = resolve(spec, spec_path)
    locked_hash = spec.meta.get("locked_hash")
    if amount.lower() in ("p50", "p90"):
        e = load_estimate(repo, stem, locked_hash)
        if e is None:
            raise BudgetError(f"No saved estimate for {stem}: run `spec-council estimate` first, or give an amount.")
        usd = parse_amount(str(e["total"][f"usd_{amount.lower()}"]))
    else:
        usd = parse_amount(amount)
    with locked(repo, stem):
        try:
            old = read_budget(repo, stem)
        except Unavailable:
            old = None
        prices, as_of = _prices(noetivus_path)
        b = dict(old) if old else {
            "kind": "spec-council-budget", "schema_version": 1, "spec": {"id": stem.rsplit("-v", 1)[0], "version": spec.version},
            "set_at": now_iso(), "changes": [], "warnings": [], "warned": [], "stops": [],
            "notes": [], "forecast_noted": None, "unknown_models_told": []}
        b.update(spec_path=os.path.relpath(spec_path.resolve(), os.path.realpath(repo.top)),
                 branch=spec_branch(spec, b["spec"]["id"])[0],
                 since=spec.meta["locked_at_time"], locked_hash=locked_hash, prices=prices, prices_as_of=as_of,
                 requirements=[{"id": r.id, "text": r.text} for r in spec.requirements])
        states = _update_all(repo, stem, b, tolerant=True)
        msg = _change(repo, stem, b, states, usd, "set")
        return msg


def raise_budget(spec: Spec, spec_path: Path, amount: str) -> tuple[Status, str]:
    repo, stem = resolve(spec, spec_path)
    by = parse_amount(amount)
    with locked(repo, stem):
        b = read_budget(repo, stem)
        if b is None:
            raise BudgetError(f"{stem} has no budget yet. Set one with --set.")
        states = _update_all(repo, stem, b, tolerant=False)
        return _change(repo, stem, b, states, b["budget_usd"] + by, "raise")


def _change(repo: Repo, stem: str, b: dict, states: dict[Path, dict], usd: float, action: str) -> tuple[Status, str]:
    before = b.get("budget_usd")
    b["budget_usd"] = round(usd, 6)
    st = status(repo, stem, b, states.values())
    if st.amount < st.spend:
        raise BudgetError(f"{money(st.amount)} is below the spend so far ({money(st.spend)}). Nothing was changed.")
    b["changes"].append({"at": now_iso(), "action": action, "from": before, "to": b["budget_usd"]})
    b["warned"] = [lv for lv in b["warned"] if st.spend >= st.amount * lv / 100]  # re-arm the others
    b["notes"] = []  # undelivered notes are about the old budget
    message = f"Budget for {stem}: {money(st.amount)}."
    if st.stopped:
        if st.spend < st.stop_point:
            b["stops"][-1]["cleared_at"] = now_iso()
            message += " The stop is cleared; the build can continue."
        else:
            message += f" The build stays stopped: {_needed(st)}"
    record_spend(st)
    for p, s in states.items():
        write_json(p, s)
    save_budget(repo, stem, b)
    return st, message


def smallest_raise(st: Status) -> float:
    """Dollars, rounded up to a cent, that put the stop point above the spend."""
    return (math.floor(round((st.spend - st.stop_point) * 100, 6)) + 1) / 100


def _needed(st: Status) -> str:
    return f"raise it by at least {money(smallest_raise(st))} to continue."


# -- text -------------------------------------------------------------------------------------

def money(v: float | None) -> str:
    return "n/a" if v is None else f"${v:.2f}"


def report(st: Status) -> str:
    b, f = st.budget, st.forecast
    lines = [f"Budget for {st.stem}: {money(st.amount)}", f"Spent so far: {money(st.spend)}",
             f"Forecast: {money(f.usd)}" + ("" if f.usd is not None else " (no usable saved estimate)"),
             f"State: {st.label}",
             f"Finished requirements: {len(f.finished)} of {len(b['requirements'])}"]
    if st.stopped:
        lines.append(f"Stopped at {b['stops'][-1]['at']}. " + _needed(st).capitalize())
    return "\n".join(lines)
