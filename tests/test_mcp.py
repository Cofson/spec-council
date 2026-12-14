import io
import json
import subprocess
import sys
from pathlib import Path

from spec_council.mcp_server import Server, serve

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
MOCK = EXAMPLES / "agents.mock.toml"


def rpc(server, method, params=None, mid=1):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return server.handle(msg)


def call(server, name, **args):
    res = rpc(server, "tools/call", {"name": name, "arguments": args})["result"]
    return res["isError"], res["content"][0]["text"]


def test_initialize_and_list_tools(tmp_path):
    srv = Server(tmp_path, MOCK)
    init = rpc(srv, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}})["result"]
    assert init["protocolVersion"] == "2025-03-26" and init["serverInfo"]["name"] == "spec-council"
    assert rpc(srv, "initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == "2025-06-18"
    names = {t["name"] for t in rpc(srv, "tools/list")["result"]["tools"]}
    assert names == {"spec_new", "spec_draft", "spec_lint", "spec_lock", "spec_check", "spec_review"}
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert rpc(srv, "nope")["error"]["code"] == -32601


def test_new_lint_lock_flow(tmp_path):
    srv = Server(tmp_path, MOCK)
    err, text = call(srv, "spec_new", title="Rate limiter")
    assert not err and "specs/rate-limiter.md" in text
    err, text = call(srv, "spec_lint", path="specs/rate-limiter.md")
    assert not err and "2 requirement(s), status draft" in text
    err, text = call(srv, "spec_lock", path="specs/rate-limiter.md")
    assert not err and "version 1" in text
    assert call(srv, "spec_new", title="Rate limiter")[0]  # no overwrite


def test_paths_cannot_leave_the_project(tmp_path):
    srv = Server(tmp_path, MOCK)
    for bad in ("../outside.md", "/etc/passwd", "specs/../../x.md"):
        err, text = call(srv, "spec_lint", path=bad)
        assert err and "inside the project" in text
    err, text = call(srv, "spec_new", title="x", path="../escape.md")
    assert err and not (tmp_path.parent / "escape.md").exists()
    err, text = call(srv, "spec_lint", path="x.md", evil="1")
    assert err and "Unknown argument" in text


def test_check_through_mcp(tmp_path):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "rl.md").write_text((EXAMPLES / "rate-limiter-spec.md").read_text())
    git("add", ".")
    git("commit", "-qm", "spec")
    (tmp_path / "rl.py").write_text("# REQ-001\n# REQ-002\n")
    srv = Server(tmp_path, MOCK)
    err, text = call(srv, "spec_check", path="specs/rl.md")
    assert not err and "**2/3 covered**" in text and "Cost of this check" in text
    err, text = call(srv, "spec_review", path="specs/rl.md", rounds=2)
    assert not err and "Proposed spec: runs/review-" in text
    assert call(srv, "spec_review", path="specs/rl.md", rounds=99)[0]


def test_stdio_loop_and_bad_json(tmp_path):
    lines = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        "not json",
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]) + "\n"
    out = io.StringIO()
    serve(tmp_path, MOCK, io.StringIO(lines), out)
    replies = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [r.get("id") for r in replies] == [1, None, 2]
    assert replies[1]["error"]["code"] == -32700


def test_cli_mcp_subprocess(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "spec-council"), "mcp", "--config", str(MOCK)],
        input=json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}) + "\n",
        capture_output=True, text=True, cwd=tmp_path, timeout=30)
    assert proc.returncode == 0
    assert json.loads(proc.stdout.splitlines()[0])["id"] == 7  # stdout carries only protocol messages
