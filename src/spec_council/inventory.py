"""What spec-council knows about a project, as plain data.

Used by the JSON commands (`specs`, `show`, `calibration`) that apps build on,
and by the built-in dashboard. Read-only.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from . import estimate as est
from . import pricing
from . import spec as s


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _spec_files(project: Path) -> list[Path]:
    folder = project / "specs"
    return sorted(folder.glob("*.md")) if folder.is_dir() else []


def _saved(project: Path, kind: str, spec_id: str, version: int) -> dict | None:
    return _read_json(project / "runs" / kind / f"{spec_id}-v{version}.json")


def _stage(spec: s.Spec, estimate: dict | None, actual: dict | None) -> str:
    if actual:
        return "built"
    if estimate:
        return "estimated"
    return "locked" if spec.status == "locked" else "draft"


def _estimate_summary(e: dict | None) -> dict | None:
    if not e:
        return None
    sizes: dict[str, int] = {}
    for r in e.get("requirements", []):
        sizes[r["size"]] = sizes.get(r["size"], 0) + 1
    total = e.get("total") or {}
    return {"usd_p50": total.get("usd_p50"), "usd_p90": total.get("usd_p90"), "sizes": sizes,
            "small": bool((e.get("economy") or {}).get("small")), "model": e.get("model"),
            "calibration": (e.get("calibration") or {}).get("label"), "created": e.get("created")}


def _actual_summary(a: dict | None) -> dict | None:
    if not a:
        return None
    prep = a.get("preparation") or {}
    return {"total_usd": a.get("total_usd"), "prep_usd": prep.get("cost_usd"), "build_usd": a.get("cost_usd"),
            "ratio_to_p50": a.get("ratio_to_p50")}


def list_specs(project: Path) -> list[dict]:
    """REQ-002: every spec in specs/ with its stage, latest estimate and actual."""
    out = []
    for path in _spec_files(project):
        try:
            spec = s.load(path)
        except Exception as e:  # noqa: BLE001 - one bad file must not break the page
            out.append({"id": path.stem, "file": f"specs/{path.name}", "error": str(e)})
            continue
        spec_id = spec.meta.get("id") or path.stem
        e = _saved(project, "estimates", spec_id, spec.version)
        a = _saved(project, "actuals", spec_id, spec.version)
        errors = [f for f in s.lint(spec) if f.level == "error"]
        out.append({"id": spec_id, "file": f"specs/{path.name}", "title": spec.title, "status": spec.status,
                    "version": spec.version, "requirements": len(spec.requirements), "lint_errors": len(errors),
                    "stage": _stage(spec, e, a), "estimate": _estimate_summary(e), "actual": _actual_summary(a)})
    return out


def spec_detail(project: Path, spec_id: str) -> dict | None:
    """REQ-003: requirements with size and cost, against the actual cost."""
    for path in _spec_files(project):
        try:
            spec = s.load(path)
        except Exception:  # noqa: BLE001
            continue
        if (spec.meta.get("id") or path.stem) != spec_id:
            continue
        e = _saved(project, "estimates", spec_id, spec.version)
        a = _saved(project, "actuals", spec_id, spec.version)
        sized = {r["id"]: r for r in (e or {}).get("requirements", [])}
        reqs = []
        for r in spec.requirements:
            row = sized.get(r.id) or {}
            reqs.append({"id": r.id, "text": r.text, "size": row.get("size"), "reason": row.get("reason"),
                         "usd_p50": row.get("usd_p50"), "usd_p90": row.get("usd_p90")})
        from .draft import open_questions

        return {"id": spec_id, "file": f"specs/{path.name}", "title": spec.title, "status": spec.status,
                "version": spec.version, "meta": {k: v for k, v in spec.meta.items() if k != "title"},
                "open_questions": open_questions(path.read_text(encoding="utf-8")),
                "lint": [str(f) for f in s.lint(spec)], "stage": _stage(spec, e, a), "requirements": reqs,
                "estimate": None if not e else {
                    **_estimate_summary(e), "base": e.get("base"), "economy": e.get("economy"),
                    "sizes_from": e.get("sizes_from"), "prices": e.get("prices")},
                "actual": a}
    return None


def calibration(project: Path, agent: str = est.DEFAULT_AGENT) -> dict:
    """REQ-004: recorded builds against what the table in use now predicts."""
    table, source, path = est.load_table(project)
    try:
        tab = est.agent_table(table, agent)
    except est.EstimateError as e:
        return {"error": str(e), "builds": []}
    model = tab.get("model") or "claude-opus-5-5"
    prices = pricing.bundled()
    base = tab.get("base") or {}

    def predict(sizes: dict) -> float | None:
        tokens = {k: (base.get("p50") or {}).get(k, 0) for k in pricing.BUCKETS}
        for size, n in sizes.items():
            entry = tab["sizes"].get(size)
            if entry is None:
                return None
            for k in pricing.BUCKETS:
                tokens[k] += entry["p50"].get(k, 0) * n
        try:
            return round(prices.cost(model, tokens), 4)
        except ValueError:
            return None

    hist = _read_json(est.home_dir() / "calibration-history.json") or {}
    builds, errors = [], []
    for b in hist.get("builds", []):
        if b.get("agent", agent) != agent:
            continue
        p50 = predict(b.get("sizes") or {})
        actual_usd = b.get("cost_usd")
        err = None
        if p50 and actual_usd:
            err = round((p50 - actual_usd) / actual_usd, 4)
            errors.append(abs(err))
        builds.append({"spec": b.get("spec"), "version": b.get("version"), "date": b.get("date"),
                       "sizes": b.get("sizes"), "model": b.get("model"), "complete": b.get("complete"),
                       "prep_usd": b.get("prep_usd"), "build_usd": b.get("build_usd"),
                       "actual_usd": actual_usd, "predicted_p50": p50, "error": err})
    return {"agent": agent, "model": model, "source": source, "table": str(path),
            "label": est.calibration_label(table, tab), "builds": builds,
            "mean_abs_error": round(statistics.mean(errors), 4) if errors else None,
            "min_personal_builds": est.MIN_PERSONAL_BUILDS}


