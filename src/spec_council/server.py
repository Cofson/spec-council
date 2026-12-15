"""Local, read-only web dashboard: `spec-council serve`.

Shows the project's specs, saved estimates and actual costs, the calibration
history and (on request) noetivus spending, from the files spec-council already
writes. It only reads: GET requests only, no file writes, no model calls.
"""

from __future__ import annotations

import ipaddress
import json
import statistics
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import estimate as est
from . import noetivus as noet
from . import pricing
from . import spec as s

DEFAULT_PORT = 8765
SPENDING_DAYS = (7, 30, 90)


# -- data -----------------------------------------------------------------------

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
        return {"id": spec_id, "file": f"specs/{path.name}", "title": spec.title, "status": spec.status,
                "version": spec.version, "meta": {k: v for k, v in spec.meta.items() if k != "title"},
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


def spending(days: int, noetivus_path: str | None = None) -> dict:
    """REQ-005: where Claude Code money went over the last N days, from noetivus."""
    try:
        cmd = noet.locate(noetivus_path)
        rep = noet.run_report(cmd, ["--days", str(days)])
    except noet.NoetivusError as e:
        return {"days": days, "error": str(e)}
    if rep.get("empty"):
        return {"days": days, "error": rep.get("message") or "noetivus found no Claude Code sessions"}
    cost = rep.get("costUsd") or {}
    total = float(cost.get("total") or 0)
    buckets = [{"bucket": k, "tokens": (rep.get("tokens") or {}).get(k, 0), "usd": round(float(cost.get(k) or 0), 4),
                "share": round(float(cost.get(k) or 0) / total, 4) if total else 0.0} for k in pricing.BUCKETS]
    models = [{"model": m.get("model"), "usd": round(float(m.get("costUsd") or 0), 4),
               "share": round(float(m.get("costUsd") or 0) / total, 4) if total else 0.0}
              for m in rep.get("models") or []]
    recs = [{"title": r.get("title", ""), "confidence": r.get("confidence", ""), "evidence": r.get("evidence", ""),
             "actions": r.get("actions") or [], "upper_bound_usd": round(float(r.get("estimateUsd") or 0), 2)}
            for r in rep.get("recommendations") or []]
    totals = rep.get("totals") or {}
    return {"days": days, "total_usd": round(total, 2), "sessions": totals.get("sessions"),
            "messages": totals.get("messages"), "buckets": buckets, "models": models, "recommendations": recs,
            "pricing": rep.get("pricing")}


# -- server ---------------------------------------------------------------------

def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def make_handler(project: Path, noetivus_path: str | None = None):
    page = resources.files("spec_council").joinpath("web/index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        server_version = "spec-council"

        def log_message(self, fmt, *args):  # quiet console
            pass

        def do_GET(self):  # noqa: N802
            url = urlsplit(self.path)
            route = url.path.rstrip("/") or "/"
            try:
                if route in ("/", "/index.html"):
                    self._send(200, page, "text/html; charset=utf-8")
                elif route == "/api/specs":
                    self._json(200, {"project": str(project), "specs": list_specs(project)})
                elif route.startswith("/api/specs/"):
                    detail = spec_detail(project, unquote(route[len("/api/specs/"):]))
                    if detail is None:
                        self._json(404, {"error": "No spec with that id."})
                    else:
                        self._json(200, detail)
                elif route == "/api/calibration":
                    self._json(200, calibration(project))
                elif route == "/api/spending":
                    raw = (parse_qs(url.query).get("days") or ["30"])[0]
                    days = int(raw) if raw.isdigit() else 0
                    if days not in SPENDING_DAYS:
                        self._json(400, {"error": f"days must be one of {', '.join(map(str, SPENDING_DAYS))}."})
                    else:
                        self._json(200, spending(days, noetivus_path))
                else:
                    self._json(404, {"error": "Not found."})
            except Exception as e:  # noqa: BLE001 - report instead of dropping the connection
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        def _read_only(self):
            self.send_response(405)
            self.send_header("Allow", "GET")
            body = json.dumps({"error": "This dashboard is read-only."}).encode()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_PUT = do_PATCH = do_DELETE = _read_only  # noqa: N815

        def _json(self, code: int, data: dict):
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def make_server(project: Path, host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                noetivus_path: str | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(project.resolve(), noetivus_path))
