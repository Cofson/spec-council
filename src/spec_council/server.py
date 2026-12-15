"""Local, read-only web dashboard: `spec-council serve`.

Shows the project's specs, saved estimates and actual costs, the calibration
history and (on request) noetivus spending, from the files spec-council already
writes. It only reads: GET requests only, no file writes, no model calls.
"""

from __future__ import annotations

import ipaddress
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import noetivus as noet
from . import pricing

DEFAULT_PORT = 8765
SPENDING_DAYS = (7, 30, 90)


# -- data (shared with the JSON commands) ---------------------------------------

from .inventory import calibration, list_specs, spec_detail  # noqa: E402,F401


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
