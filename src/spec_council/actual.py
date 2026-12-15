"""Actual cost of a build, and calibration (`spec-council actual`).

The actual cost is what Claude Code spent in this repository (and its git
worktrees) on the spec's branch, from the moment the spec was locked. noetivus
reads that from Claude Code's local transcripts; nothing leaves the machine.

`--calibrate` records the build in ~/.spec-council/calibration-history.json
(only size classes and token and dollar totals). From five builds on, it writes
a personal calibration table that `estimate` uses instead of the defaults.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import budget as bud
from . import estimate as est
from . import noetivus as noet
from .pricing import BUCKETS
from .providers import reviewer_dir
from .spec import Spec

MAIN_BRANCHES = {"main", "master", "none", "HEAD", ""}


# -- git ----------------------------------------------------------------------

def _git(args: list[str], cwd: Path) -> str | None:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def current_branch(cwd: Path) -> str:
    """The checked-out branch, or 'none' outside a git repository or on a detached HEAD."""
    name = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd)
    return name if name and name != "HEAD" else "none"


def repo_folders(cwd: Path) -> list[Path]:
    """The repository root plus every worktree of it."""
    top = _git(["rev-parse", "--show-toplevel"], cwd)
    if not top:
        return [cwd.resolve()]
    folders = [Path(top)]
    listing = _git(["worktree", "list", "--porcelain"], cwd) or ""
    for line in listing.splitlines():
        if line.startswith("worktree "):
            p = Path(line[len("worktree "):])
            if p not in folders:
                folders.append(p)
    return folders


def spec_branch(spec: Spec, spec_id: str) -> tuple[str, str | None]:
    """Branch the build happened on, and a note when it was not the one recorded at lock time."""
    recorded = spec.meta.get("branch", "")
    if recorded and recorded not in MAIN_BRANCHES:
        return recorded, None
    fallback = f"spec/{spec_id}"
    why = f"the spec was locked on '{recorded or 'an unknown branch'}', so the build branch {fallback} is used"
    return fallback, why


# -- actual -------------------------------------------------------------------

@dataclass
class Actual:
    spec_id: str
    version: int
    branch: str
    branch_note: str | None
    since: str
    until: str | None
    folders: int
    sessions: int
    partial_sessions: int
    messages: int
    tokens: dict
    cost_usd: float
    models: list
    estimate: dict | None
    estimate_note: str | None
    prices_as_of: str
    outside_sessions: int = 0
    outside_usd: float = 0.0
    reviewer_sessions: int = 0
    reviewer_usd: float = 0.0
    until_source: str = ""
    prep_started: str | None = None
    prep_sessions: int = 0
    prep_tokens: dict | None = None
    prep_usd: float | None = None
    budget: dict | None = None
    budget_note: str | None = None
    spec_finished: bool | None = None  # None: no commit says which requirements are finished

    @property
    def stopped(self) -> bool:
        return bool(self.budget and self.budget["stops"])

    @property
    def total_usd(self) -> float:
        return self.cost_usd + (self.prep_usd or 0.0)

    @property
    def total_tokens(self) -> dict:
        prep = self.prep_tokens or {}
        return {k: self.tokens.get(k, 0) + prep.get(k, 0) for k in BUCKETS}

    @property
    def ratio(self) -> float | None:
        if not self.estimate:
            return None
        p50 = self.estimate["total"]["usd_p50"]
        return self.total_usd / p50 if p50 else None

    def as_dict(self) -> dict:
        return {"kind": "spec-council-actual", "schema_version": 1,
                "spec": {"id": self.spec_id, "version": self.version}, "branch": self.branch,
                "branch_note": self.branch_note, "window": {"since": self.since, "until": self.until, "until_source": self.until_source},
                "folders": self.folders, "sessions": self.sessions, "partial_sessions": self.partial_sessions,
                "messages": self.messages, "tokens": self.tokens, "cost_usd": round(self.cost_usd, 4),
                "preparation": None if self.prep_usd is None else {
                    "since": self.prep_started, "sessions": self.prep_sessions, "tokens": self.prep_tokens,
                    "cost_usd": round(self.prep_usd, 4)},
                "total_usd": round(self.total_usd, 4),
                "models": self.models, "prices_as_of": self.prices_as_of,
                "estimate": None if not self.estimate else {
                    "usd_p50": self.estimate["total"]["usd_p50"], "usd_p90": self.estimate["total"]["usd_p90"],
                    "calibration": self.estimate.get("calibration", {}).get("label")},
                "estimate_note": self.estimate_note,
                "budget": self.budget_dict(), "budget_note": self.budget_note, "spec_finished": self.spec_finished,
                "outside": {"sessions": self.outside_sessions, "cost_usd": round(self.outside_usd, 4)},
                "reviewers": {"sessions": self.reviewer_sessions, "cost_usd": round(self.reviewer_usd, 4)},
                "ratio_to_p50": None if self.ratio is None else round(self.ratio, 3)}

    def budget_dict(self) -> dict | None:
        """The budget and how the build ended against it (budget-guard REQ-006)."""
        if not self.budget:
            return None
        b, usd = self.budget, self.budget["budget_usd"]
        return {"budget_usd": usd, "changes": b["changes"], "warnings": b["warnings"], "stops": b["stops"],
                "stopped": self.stopped, "final_usd": round(self.cost_usd, 4),
                "remaining_usd": round(max(0.0, usd - self.cost_usd), 4),
                "overshoot_usd": round(max(0.0, self.cost_usd - usd), 4), "guard": b.get("spend")}


def measure(spec: Spec, spec_path: Path, *, until: str | None = None, branch: str | None = None,
            noetivus_path: str | None = None, project: Path | None = None) -> Actual:
    project = project or Path.cwd()
    if spec.status != "locked":
        raise ValueError("actual needs a locked spec: it measures the build from the moment of locking. "
                         "Lock it with `spec-council lock`.")
    since = spec.meta.get("locked_at_time")
    if not since:
        raise ValueError("This spec was locked before spec-council recorded lock times. "
                         "Lock it again (`spec-council lock`) before building, then measure.")
    spec_id = spec.meta.get("id") or spec_path.stem
    if branch:
        b, note = branch, None
    else:
        b, note = spec_branch(spec, spec_id)
    folders = repo_folders(spec_path.resolve().parent)
    until, until_source = build_end(until, b, since, spec_path.resolve().parent)
    cmd = noet.locate(noetivus_path)
    args = ["--since", since, "--branch", b]
    for f in folders:
        args += ["--cwd", str(f)]
    if until:
        args += ["--until", until]
    rep = noet.run_report(cmd, args)
    if rep.get("empty"):
        tokens, cost, sessions, partial, messages, models, as_of = ({k: 0 for k in BUCKETS}, 0.0, 0, 0, 0, [], "")
    else:
        tokens = {k: int((rep.get("tokens") or {}).get(k, 0)) for k in BUCKETS}
        cost = float((rep.get("costUsd") or {}).get("total") or 0)
        totals = rep.get("totals") or {}
        sessions, partial, messages = totals.get("sessions", 0), totals.get("partialSessions", 0), totals.get("messages", 0)
        models = [{"model": m.get("model"), "cost_usd": round(float(m.get("costUsd") or 0), 4)}
                  for m in rep.get("models") or []]
        as_of = (rep.get("pricing") or {}).get("asOf", "")
    saved = est.load_saved(spec_id, spec.version, project)
    est_note = None
    if saved is None:
        est_note = f"no saved estimate for {spec_id} v{spec.version} (run `spec-council estimate` on the locked spec)"
    elif saved["spec"].get("locked_hash") != spec.meta.get("locked_hash"):
        est_note = "the saved estimate was made on a different version of the requirements"
    # Everything spent since the lock, and the part that was spec-council's own
    # reviewer calls (they run in their own folder). What is left happened in
    # other folders: other work, or this build run from outside the repository.
    # Preparation: writing the spec and reading the code, from the start of the
    # spec to the lock, in this repository, on any branch.
    started = spec.meta.get("started_at_time")
    prep_s, prep_tok, prep_usd = 0, None, None
    if started:
        prep_args = ["--since", started, "--until", since]
        for f in folders:
            prep_args += ["--cwd", str(f)]
        prep = noet.run_report(cmd, prep_args)
        prep_s, prep_usd = _totals(prep)
        prep_tok = {k: int((prep.get("tokens") or {}).get(k, 0)) for k in BUCKETS}
    window = ["--since", since] + (["--until", until] if until else [])
    all_s, all_usd = _totals(noet.run_report(cmd, window))
    rev_s, rev_usd = _totals(noet.run_report(cmd, window + ["--cwd", reviewer_dir()]))
    out_s = max(0, all_s - sessions - rev_s)
    out_usd = max(0.0, all_usd - cost - rev_usd)
    budget, budget_note, finished = _budget(spec, spec_id, b, since, spec_path)
    return Actual(spec_id, spec.version, b, note, since, until, len(folders), sessions, partial, messages,
                  tokens, cost, models, saved, est_note, as_of, out_s, out_usd, rev_s, rev_usd, until_source,
                  started, prep_s, prep_tok, prep_usd, budget, budget_note, finished)


def _budget(spec: Spec, spec_id: str, branch: str, since: str, spec_path: Path) -> tuple[dict | None, str | None, bool | None]:
    """The approved budget, a note when it cannot be read, and whether every requirement is finished."""
    repo = bud.find_repo(spec_path.resolve().parent)
    if repo is None:
        return None, None, None
    done = bud.finished_requirements(repo, branch, bud.epoch(since) or 0.0)
    finished = all(r.id in done for r in spec.requirements) if done else None
    try:
        st = bud.refresh(repo, bud.stem_for(spec_id, spec.version))
        return (st.budget if st else None), None, finished
    except bud.BudgetError:
        return None, None, finished  # an id that cannot have a budget
    except bud.Unavailable as e:
        note = f"budget tracking is unavailable: {e}"
        try:
            return bud.read_budget(repo, bud.stem_for(spec_id, spec.version)), note, finished
        except bud.Unavailable:
            return None, note, finished


def build_end(until: str | None, branch: str, since: str, cwd: Path) -> tuple[str | None, str]:
    """Where the build window ends, and why.

    Default: the last commit on the spec branch. The build ends with a commit;
    what comes after (the agent's summary, questions, calibration) is not part
    of building, and measuring "until now" would count it, and count it again
    on every later run. `--until now` measures up to now; any other value is
    passed to noetivus as given.
    """
    if until and until.lower() != "now":
        return until, "given with --until"
    if until:
        return None, "now (--until now)"
    last = _git(["log", "-1", "--format=%cI", branch, "--"], cwd)
    if last:
        try:
            if datetime.fromisoformat(last) > datetime.fromisoformat(since):
                return last, f"last commit on {branch}"
        except ValueError:
            pass
    return None, f"now: no commit on {branch} after the lock yet"


def _totals(rep: dict) -> tuple[int, float]:
    if rep.get("empty"):
        return 0, 0.0
    return int((rep.get("totals") or {}).get("sessions") or 0), float((rep.get("costUsd") or {}).get("total") or 0)


def save(a: Actual, project: Path | None = None) -> Path:
    out = (project or Path.cwd()) / "runs" / "actuals" / f"{a.spec_id}-v{a.version}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(a.as_dict(), indent=2) + "\n", encoding="utf-8")
    return out


def to_markdown(a: Actual) -> str:
    total_tokens = sum(a.tokens.values())
    lines = [f"# Actual cost: {a.spec_id} v{a.version}", "",
             f"Claude Code sessions in this repository ({a.folders} folder(s)) on branch `{a.branch}`, "
             f"since {a.since}" + (f" until {a.until}" if a.until else " until now") + "."]
    if a.until_source:
        lines.append(f"Window ends: {a.until_source}." + (
            " Messages after it (summaries, questions) are not part of the build. Uncommitted work after the last "
            "commit is not counted either: commit it, or pass --until now." if a.until_source.startswith("last commit")
            else ""))
    if a.branch_note:
        lines.append(f"Note: {a.branch_note}.")
    lines += [""]
    if a.prep_usd is not None:
        lines += [f"**Total {est.usd(a.total_usd)}** = preparation {est.usd(a.prep_usd)} "
                  f"(spec and reading the code, {a.prep_sessions} session(s), since {a.prep_started}) "
                  f"+ build {est.usd(a.cost_usd)}." + (f" Prices as of {a.prices_as_of}." if a.prices_as_of else ""), ""]
    else:
        lines += ["Preparation not measured: this spec has no started_at_time (it was not made with "
                  "`spec-council draft` or `new` 0.7.0+), so only the build is compared with the estimate.", ""]
    lines += [f"Build: **{est.usd(a.cost_usd)}** at list price"
              + f" · {a.sessions} session(s) · {a.messages} messages · {est.tok(total_tokens)} tokens", "",
              "| Token type | Tokens |", "|---|---|"]
    for k, label in (("cachedRead", "cache reads"), ("cacheWrite", "cache writes"), ("input", "uncached input"),
                     ("output", "output")):
        lines.append(f"| {label} | {a.tokens[k]:,} |")
    lines.append("")
    if a.estimate:
        e = a.estimate["total"]
        verdict = ""
        if a.ratio is not None:
            if a.total_usd > e["usd_p90"]:
                verdict = " Above the P90 estimate."
            elif a.total_usd < e["usd_p50"]:
                verdict = " Below the likely (P50) estimate."
            else:
                verdict = " Between P50 and P90."
        lines.append(f"Estimate: {est.usd(e['usd_p50'])} likely, up to {est.usd(e['usd_p90'])} · "
                     f"{'total' if a.prep_usd is not None else 'build'} / P50 = "
                     f"{a.ratio:.2f}.{verdict}" if a.ratio is not None else
                     f"Estimate: {est.usd(e['usd_p50'])}–{est.usd(e['usd_p90'])}.")
    if a.estimate_note:
        lines.append(f"Estimate: {a.estimate_note}.")
    lines += _budget_lines(a)
    if a.reviewer_sessions:
        lines += ["", f"spec-council's own reviewer calls since the lock: {est.usd(a.reviewer_usd)} in "
                  f"{a.reviewer_sessions} session(s). Not part of the build cost; the estimate shows them as overhead."]
    if a.outside_sessions:
        lines += ["", f"Warning: {est.usd(a.outside_usd)} was spent in {a.outside_sessions} other Claude Code session(s) "
                  "since the lock, outside this repository. It is not counted. If this build ran from another folder "
                  "(Claude Code started outside the repository), the figure above is too low: start Claude Code "
                  "inside the repository and build again."]
    if a.partial_sessions:
        lines += ["", f"Warning: {a.partial_sessions} session(s) also ran before the lock, on another branch or in "
                  "another folder. Only their matching messages are counted, but shared context means part of "
                  "their cost may belong to other work."]
    if not a.sessions:
        lines += ["", "No matching sessions yet: build on the spec's branch in this repository, then run this again."]
    return "\n".join(lines) + "\n"


def _budget_lines(a: Actual) -> list[str]:
    d = a.budget_dict()
    lines = ["", "## Budget", ""] if d or a.budget_note else []
    if d:
        end = f"{est.usd(d['overshoot_usd'])} over" if d["overshoot_usd"] else f"{est.usd(d['remaining_usd'])} left"
        lines.append(f"Final build spend {est.usd(d['final_usd'])} of the approved {est.usd(d['budget_usd'])}: {end}.")
        lines += [f"- {c['at']}: " + (f"approved {est.usd(c['to'])}" if c["from"] is None else
                                      f"{'raised' if c['action'] == 'raise' else 'changed'} from {est.usd(c['from'])} "
                                      f"to {est.usd(c['to'])}") for c in d["changes"]]
        lines += [f"- {w['at']}: warning at {w['level']}% ({est.usd(w['spend_usd'])} spent)" for w in d["warnings"]]
        for s in d["stops"]:
            lines.append(f"- {s['at']}: stopped at {est.usd(s['spend_usd'])}"
                         + (f", continued at {s['cleared_at']}" if s.get("cleared_at") else ", not continued"))
        if not d["stops"]:
            lines.append("- The build was not stopped.")
        g = d["guard"]
        if g:
            lines.append(f"- The guard counted {est.usd(g['usd'])} up to {g['updated_at']}"
                         + (f", of which {est.usd(g['after_stop_usd'])} after the stop" if g["after_stop_usd"] else "") + ".")
    if a.budget_note:
        lines.append(f"Warning: {a.budget_note}.")
    return lines


# -- calibration --------------------------------------------------------------

def history_path() -> Path:
    return est.home_dir() / "calibration-history.json"


def _project_key(project: Path) -> str:
    top = _git(["rev-parse", "--show-toplevel"], project) or str(project.resolve())
    return hashlib.sha256(top.encode()).hexdigest()[:12]


def calibrate(a: Actual, project: Path | None = None, agent: str = est.DEFAULT_AGENT, force: bool = False) -> str:
    """Record this build and rebuild the personal table when there are enough builds. Returns a message."""
    project = project or Path.cwd()
    if not a.estimate:
        raise ValueError("Cannot calibrate without the saved estimate for this spec version: "
                         "it holds the size classes. Run `spec-council estimate` on the locked spec first.")
    if a.estimate.get("agent", agent) != agent:
        raise ValueError(f"The saved estimate is for agent '{a.estimate.get('agent')}', not '{agent}'.")
    if not a.sessions:
        raise ValueError("No matching sessions, so there is nothing to calibrate with.")
    if a.outside_usd > a.cost_usd and not force:
        raise ValueError(
            f"Not calibrated: more was spent outside this repository since the lock ({est.usd(a.outside_usd)}) "
            f"than inside it ({est.usd(a.cost_usd)}), so the build probably ran from another folder and the "
            "actual cost is incomplete. If that spend was unrelated work, run again with --force.")
    sizes: dict[str, int] = {}
    for r in a.estimate["requirements"]:
        sizes[r["size"]] = sizes.get(r["size"], 0) + 1
    dominant = max(a.models, key=lambda m: m["cost_usd"])["model"] if a.models else None
    entry = {"spec": a.spec_id, "version": a.version, "project": _project_key(project), "agent": agent,
             "sizes": sizes, "tokens": a.total_tokens, "cost_usd": round(a.total_usd, 4),
             "prep_usd": None if a.prep_usd is None else round(a.prep_usd, 4), "build_usd": round(a.cost_usd, 4),
             "complete": a.prep_usd is not None,
             "stopped": a.stopped, "spec_finished": a.spec_finished,
             "model": dominant,
             "date": datetime.now().astimezone().date().isoformat()}
    path = history_path()
    hist = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"kind": "spec-council-history", "builds": []}
    builds = [b for b in hist["builds"]
              if not (b["spec"] == entry["spec"] and b["version"] == entry["version"] and b["project"] == entry["project"])]
    replaced = len(builds) != len(hist["builds"])
    builds.append(entry)
    hist["builds"] = builds
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(hist, indent=2) + "\n", encoding="utf-8")
    mine = [b for b in builds if b.get("agent") == agent and is_usable(b)]
    left_out = "" if is_usable(entry) else (" This build was stopped before the spec was finished, so it is recorded "
                                            "but not used for your figures.")
    msg = ("Replaced the earlier entry for this spec version. " if replaced else "") + \
        f"Calibration history: {len(mine)} build(s) for {agent}." + left_out
    if len(mine) < est.MIN_PERSONAL_BUILDS:
        need = est.MIN_PERSONAL_BUILDS - len(mine)
        return msg + f" {need} more needed before estimates use your own figures; until then they stay on the defaults."
    table = personal_table(mine, agent)
    used = table["agents"][agent]
    out = est.home_dir() / "calibration.json"
    out.write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    note = ""
    if (project / ".spec-council" / "calibration.json").is_file():
        note = " This project has its own .spec-council/calibration.json, which still takes precedence here."
    return msg + f" Personal table written to {out}; estimates now say '{est.calibration_label(table, used)}'." + note


def is_usable(entry: dict) -> bool:
    """A build stopped at its budget that never finished the spec says nothing about its full cost.

    Entries from before budgets have neither field and are used as before.
    """
    return not entry.get("stopped") or entry.get("spec_finished") is True


def is_complete(entry: dict) -> bool:
    """Whether a history entry includes preparation (entries from before 0.7.0 do not)."""
    if "complete" in entry:
        return bool(entry["complete"])
    return isinstance(entry.get("prep_usd"), (int, float))


def personal_table(builds: list[dict], agent: str) -> dict:
    """Default table scaled per token type by how your builds compared with it.

    For each build, expected = default base + default increments for its size
    classes, and ratio = actual tokens / expected, per token type. The base and
    every increment are scaled by the same factors: P50 by the median ratio,
    P90 by the 90th-percentile ratio (never below the median).
    """
    builds = [b for b in builds if is_usable(b)]
    complete = [b for b in builds if is_complete(b)]
    without = len(builds) - len(complete)
    if len(complete) >= est.MIN_PERSONAL_BUILDS:
        builds, without = complete, 0  # enough comparable entries: leave out the ones without preparation
    default = est.default_table()
    agents = default["agents"]
    tab = agents[agent] if agent in agents else agents[est.DEFAULT_AGENT]
    sizes, base = tab["sizes"], tab.get("base")
    factors50, factors90 = {}, {}
    for k in BUCKETS:
        ratios = []
        for b in builds:
            expected = (base["p50"].get(k, 0) if base else 0) + \
                sum(sizes[s]["p50"].get(k, 0) * n for s, n in b["sizes"].items() if s in sizes)
            if expected > 0:
                ratios.append(b["tokens"].get(k, 0) / expected)
        if not ratios:
            factors50[k] = factors90[k] = 1.0
            continue
        ratios.sort()
        med = statistics.median(ratios)
        q90 = ratios[min(len(ratios) - 1, int(0.9 * len(ratios)))]
        factors50[k], factors90[k] = med, max(q90, med)

    def scale(entry: dict) -> dict:
        out = {"meaning": entry.get("meaning", ""),
               "p50": {k: int(entry["p50"].get(k, 0) * factors50[k]) for k in BUCKETS},
               "p90": {k: int(entry["p90"].get(k, 0) * factors90[k]) for k in BUCKETS}}
        for k in BUCKETS:  # P90 never below P50
            out["p90"][k] = max(out["p90"][k], out["p50"][k])
        return out

    models = [b["model"] for b in builds if b.get("model")]
    model = max(set(models), key=models.count) if models else tab["model"]
    agent_tab = {"model": model, "builds": len(builds), "without_preparation": without,
                 "sizes": {s: scale(e) for s, e in sizes.items()},
                 "factors": {"p50": factors50, "p90": factors90}}
    if base:
        agent_tab["base"] = scale(base)
    return {"kind": "spec-council-calibration", "schema_version": 2, "source": "personal",
            "note": "Written by `spec-council actual --calibrate` from your own builds. Delete it to go back to the defaults.",
            "agents": {agent: agent_tab}, "overhead_default": default["overhead_default"]}
