"""Web dashboard (specs/web-dashboard.md)."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from spec_council import server as srv
from spec_council.cli import main

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "examples" / "agents.mock.toml"

SPEC = """---
id: shop
title: Shop
status: draft
version: 0
---

# Shop

## Non-goals
- Payments.

## Requirements
- REQ-001: List products.
  - Shows name and price.
- REQ-002: Add to cart.
  - Cart count goes up.
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEC_COUNCIL_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NOETIVUS_PATH", raising=False)
    proj = tmp_path / "proj"
    (proj / "specs").mkdir(parents=True)
    (proj / "specs" / "shop.md").write_text(SPEC)
    monkeypatch.chdir(proj)
    return proj


@pytest.fixture
def running(project):
    server = srv.make_server(project, "127.0.0.1", 0, noetivus_path=str(project / "missing"))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def test_req001_serves_page_and_is_read_only(running, project):
    before = sorted(p.relative_to(project) for p in project.rglob("*"))
    code, headers, body = get(running + "/")
    assert code == 200 and headers["Content-Type"].startswith("text/html")
    for method in ("PUT", "DELETE", "PATCH"):
        req = urllib.request.Request(running + "/api/specs", data=b"{}", method=method)
        try:
            urllib.request.urlopen(req, timeout=10)
            raise AssertionError("expected 405")
        except urllib.error.HTTPError as e:
            assert e.code == 405 and e.headers["Allow"] == "GET"
    req = urllib.request.Request(running + "/api/specs", data=b"{}", method="POST")
    try:
        urllib.request.urlopen(req, timeout=10)
        raise AssertionError("expected 405")
    except urllib.error.HTTPError as e:
        assert e.code == 405  # the only write is POST /api/draft
    for path in ("/api/specs", "/api/specs/shop", "/api/calibration", "/api/spending?days=30",
                 "/api/config", "/api/draft"):
        assert get(running + path)[0] == 200
    assert get(running + "/nope")[0] == 404
    assert sorted(p.relative_to(project) for p in project.rglob("*")) == before


def test_req001_loopback_detection():
    assert srv.is_loopback("127.0.0.1") and srv.is_loopback("localhost") and srv.is_loopback("::1")
    assert not srv.is_loopback("0.0.0.0") and not srv.is_loopback("192.168.1.5")


def test_req001_cli_warns_for_non_loopback_and_reports_busy_port(project, capsys, monkeypatch):
    server = srv.make_server(project, "127.0.0.1", 0)
    port = server.server_address[1]
    try:
        assert main(["serve", "--port", str(port)]) == 1
        assert "cannot listen on 127.0.0.1" in capsys.readouterr().err
    finally:
        server.server_close()

    calls = {}

    class Fake:
        server_address = ("0.0.0.0", 9999)
        drafts = None

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            calls["closed"] = True

    monkeypatch.setattr(srv, "make_server", lambda *a, **k: Fake())
    assert main(["serve", "--host", "0.0.0.0"]) == 0
    err = capsys.readouterr().err
    assert "Warning: listening on 0.0.0.0" in err and "http://127.0.0.1:9999/" in err and "Stopped." in err
    assert calls["closed"]


def test_req002_stages_and_summaries(project, capsys):
    (project / "specs" / "broken.md").write_bytes(b"\xff\xfe not utf-8")
    specs = {sp["id"]: sp for sp in srv.list_specs(project)}
    assert "error" in specs["broken"]
    assert specs["shop"]["stage"] == "draft" and specs["shop"]["estimate"] is None
    assert specs["shop"]["requirements"] == 2 and specs["shop"]["lint_errors"] == 0

    assert main(["lock", "specs/shop.md"]) == 0
    assert srv.list_specs(project)[1]["stage"] == "locked"
    assert main(["estimate", "specs/shop.md", "--config", str(MOCK)]) == 0
    shop = srv.list_specs(project)[1]
    assert shop["stage"] == "estimated" and shop["estimate"]["usd_p50"] > 0
    assert shop["estimate"]["small"] is True and sum(shop["estimate"]["sizes"].values()) == 2

    actual = {"kind": "spec-council-actual", "spec": {"id": "shop", "version": 1}, "cost_usd": 0.4,
              "preparation": {"cost_usd": 0.1}, "total_usd": 0.5, "ratio_to_p50": 1.1}
    (project / "runs" / "actuals").mkdir(parents=True)
    (project / "runs" / "actuals" / "shop-v1.json").write_text(json.dumps(actual))
    shop = srv.list_specs(project)[1]
    assert shop["stage"] == "built"
    assert shop["actual"] == {"total_usd": 0.5, "prep_usd": 0.1, "build_usd": 0.4, "ratio_to_p50": 1.1}


def test_req003_detail(project, running, capsys):
    assert main(["lock", "specs/shop.md"]) == 0
    assert main(["estimate", "specs/shop.md", "--config", str(MOCK)]) == 0
    code, _, body = get(running + "/api/specs/shop")
    d = json.loads(body)
    assert code == 200 and d["version"] == 1 and d["stage"] == "estimated"
    assert [r["id"] for r in d["requirements"]] == ["REQ-001", "REQ-002"]
    assert all(r["size"] and r["usd_p50"] is not None for r in d["requirements"])
    assert d["estimate"]["base"]["usd_p50"] > 0 and d["estimate"]["economy"]["small"] is True
    assert d["estimate"]["calibration"]
    assert d["actual"] is None
    assert get(running + "/api/specs/nope")[0] == 404


def test_req004_calibration(project):
    assert srv.calibration(project)["builds"] == []
    home = project.parent / "home"
    home.mkdir()
    hist = {"kind": "spec-council-history", "builds": [
        {"spec": "wc", "version": 1, "agent": "claude-code", "sizes": {"S": 3, "XS": 5}, "cost_usd": 0.4375,
         "prep_usd": 0.3007, "build_usd": 0.1369, "complete": True, "date": "2026-12-14"},
        {"spec": "todo", "version": 1, "agent": "claude-code", "sizes": {"S": 4, "XS": 1}, "cost_usd": 0.5373,
         "prep_usd": None, "build_usd": 0.5373, "complete": False, "date": "2026-12-12"},
        {"spec": "other", "version": 1, "agent": "codex", "sizes": {"S": 1}, "cost_usd": 1.0}]}
    (home / "calibration-history.json").write_text(json.dumps(hist))
    c = srv.calibration(project)
    assert [b["spec"] for b in c["builds"]] == ["wc", "todo"]
    assert c["source"] == "default" and "uncalibrated" in c["label"]
    for b in c["builds"]:
        assert 0.3 < b["predicted_p50"] < 0.8  # 0.7.1 defaults: about $0.5 for these sizes
        assert b["error"] == pytest.approx((b["predicted_p50"] - b["actual_usd"]) / b["actual_usd"], abs=1e-3)
    assert c["mean_abs_error"] == pytest.approx(sum(abs(b["error"]) for b in c["builds"]) / 2, abs=1e-3)


def test_req005_spending_errors_and_days(running):
    code, _, body = get(running + "/api/spending?days=30")
    d = json.loads(body)
    assert code == 200 and d["days"] == 30 and "noetivus" in d["error"]
    assert get(running + "/api/spending?days=5")[0] == 400
    assert get(running + "/api/specs")[0] == 200  # the rest still works


@pytest.mark.skipif(not shutil.which("node") or not Path("/home/claude/noetivus").is_dir(), reason="needs noetivus")
def test_req005_spending_with_noetivus(tmp_path, monkeypatch):
    claude = tmp_path / ".claude" / "projects" / "p"
    claude.mkdir(parents=True)
    msg = {"type": "assistant", "timestamp": "2026-12-15T10:00:00Z", "sessionId": "s1", "cwd": str(tmp_path),
           "message": {"id": "m1", "model": "claude-opus-5-5", "role": "assistant", "content": [],
                       "usage": {"input_tokens": 10, "cache_creation_input_tokens": 1000,
                                 "cache_read_input_tokens": 5000, "output_tokens": 200}}}
    (claude / "s1.jsonl").write_text(json.dumps(msg) + "\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    d = srv.spending(90, "/home/claude/noetivus")
    assert "error" not in d, d
    assert d["total_usd"] >= 0 and [b["bucket"] for b in d["buckets"]] == ["input", "cacheWrite", "cachedRead", "output"]
    assert abs(sum(b["share"] for b in d["buckets"]) - 1) < 0.01
    assert d["models"] and d["models"][0]["model"].startswith("claude-opus")


def test_req006_page_is_self_contained():
    page = (ROOT / "src" / "spec_council" / "web" / "index.html").read_text()
    for marker in ('src="http', "src='http", 'href="http', "@import", "url(http", "cdn."):
        assert marker not in page
    assert "prefers-color-scheme: dark" in page and 'name="viewport"' in page
    for endpoint in ("/api/specs", "/api/calibration", "/api/spending"):
        assert endpoint in page
    readme = (ROOT / "README.md").read_text()
    for endpoint in ("/api/specs/<id>", "/api/calibration", "/api/spending?days="):
        assert endpoint in readme
