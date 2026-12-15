"""Drafting from the dashboard (specs/dashboard-draft.md)."""

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from spec_council import council
from spec_council import server as srv
from spec_council.cli import main
from spec_council.providers import Usage

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "examples" / "agents.mock.toml"

GOOD = ("# Word counter\n\n## Goal\nCount words.\n\n## Non-goals\n- Unicode tricks.\n\n## Requirements\n"
        "- REQ-001: Count words in a file.\n  - Prints the count.\n- REQ-002: Support --json.\n  - Prints JSON.\n"
        "  - Exit code 0.\n\n## Open questions\n- Should it read stdin?\n- Which encodings?\n")
BAD = "# T\n\n## Requirements\n- REQ-001: Do it.\n"


class Scripted:
    def __init__(self, answers, delay=0.0):
        self.answers, self.delay, self.usage, self.prompts = list(answers), delay, Usage(), []

    def complete(self, system, prompt):
        self.prompts.append(prompt)
        time.sleep(self.delay)
        self.usage.add(100, 50, 0.01)
        return self.answers.pop(0)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEC_COUNCIL_HOME", str(tmp_path / "home"))
    proj = tmp_path / "proj"
    (proj / "specs").mkdir(parents=True)
    (proj / ".spec-council.toml").write_text(MOCK.read_text())
    monkeypatch.chdir(tmp_path)  # not the project: the config must come from --project
    return proj


def start(project, **kw):
    server = srv.make_server(project, kw.pop("host", "127.0.0.1"), 0, **kw)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    page = urllib.request.urlopen(base + "/", timeout=10).read().decode()
    m = re.search(r'name="sc-token" content="([^"]*)"', page)
    return server, base, m.group(1)


def call(base, path, body=None, token=None, headers=None, raw=None):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    h = {"Content-Type": "application/json"} if data is not None else {}
    if token is not None:
        h["X-Spec-Council-Token"] = token
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=data, headers=h, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def wait_done(base, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        _, j = call(base, "/api/draft")
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("draft did not finish")


def test_req002_draft_writes_spec_and_reports_it(project, monkeypatch):
    monkeypatch.setattr(council, "load_editor", lambda cfg: Scripted([GOOD]))
    server, base, token = start(project)
    try:
        assert token
        assert call(base, "/api/draft")[1] == {"state": "idle"}
        code, j = call(base, "/api/draft", {"description": "Count words, like wc.", "title": ""}, token)
        assert code == 202 and j["state"] == "running"
        j = wait_done(base)
        assert j["state"] == "done" and j["file"] == "specs/word-counter.md" and j["id"] == "word-counter"
        assert [r["id"] for r in j["requirements"]] == ["REQ-001", "REQ-002"] and j["requirements"][1]["criteria"] == 2
        assert j["open_questions"] == ["Should it read stdin?", "Which encodings?"]
        assert j["usage"]["cost_usd"] == pytest.approx(0.01) and j["attempts"] == 1
        text = (project / "specs" / "word-counter.md").read_text()
        assert "status: draft" in text and "started_at_time:" in text
        detail = call(base, "/api/specs/word-counter")[1]
        assert detail["open_questions"] == ["Should it read stdin?", "Which encodings?"]
    finally:
        server.shutdown()
        server.server_close()


def test_req002_uses_project_config_and_real_mock_draft(project):
    server, base, token = start(project)  # no monkeypatch: the project's mock config drafts
    try:
        cfg = call(base, "/api/config")[1]
        assert cfg["drafts"] is True and cfg["editor"]["provider"] == "mock"
        assert cfg["editor"]["config"].endswith(".spec-council.toml")
        call(base, "/api/draft", {"description": "A todo list. Items can be done."}, token)
        j = wait_done(base)
        assert j["state"] == "done" and (project / j["file"]).is_file()
    finally:
        server.shutdown()
        server.server_close()


def test_req002_one_at_a_time_and_never_overwrites(project, monkeypatch):
    monkeypatch.setattr(council, "load_editor", lambda cfg: Scripted([GOOD], delay=0.5))
    (project / "specs" / "word-counter.md").write_text("mine\n")
    server, base, token = start(project)
    try:
        assert call(base, "/api/draft", {"description": "x."}, token)[0] == 202
        code, j = call(base, "/api/draft", {"description": "y."}, token)
        assert code == 409 and "already running" in j["error"]
        assert call(base, "/api/draft")[1]["elapsed_s"] >= 0
        j = wait_done(base)
        assert j["state"] == "failed" and "already exists" in j["error"] and "different title" in j["error"]
        assert (project / "specs" / "word-counter.md").read_text() == "mine\n"
    finally:
        server.shutdown()
        server.server_close()


def test_req002_failed_draft_saved_under_runs(project, monkeypatch):
    monkeypatch.setattr(council, "load_editor", lambda cfg: Scripted([BAD, BAD]))
    server, base, token = start(project)
    try:
        call(base, "/api/draft", {"description": "do it"}, token)
        j = wait_done(base)
        assert j["state"] == "failed" and j["problems"] and j["saved"].startswith("runs/draft-failed-")
        assert (project / j["saved"]).is_file() and list((project / "specs").glob("*.md")) == []
        assert j["usage"]["calls"] == 2
    finally:
        server.shutdown()
        server.server_close()


def test_req002_provider_error_reported(project, monkeypatch):
    def boom(cfg):
        raise council.ProviderError("claude CLI not found") if hasattr(council, "ProviderError") else RuntimeError("x")
    monkeypatch.setattr(council, "load_editor", boom)
    server, base, token = start(project)
    try:
        call(base, "/api/draft", {"description": "x."}, token)
        j = wait_done(base)
        assert j["state"] == "failed" and j["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_req003_token_origin_body_checks(project, monkeypatch):
    monkeypatch.setattr(council, "load_editor", lambda cfg: Scripted([GOOD]))
    server, base, token = start(project)
    try:
        ok = {"description": "Count words."}
        assert call(base, "/api/draft", ok)[0] == 403  # no token
        assert call(base, "/api/draft", ok, "wrong")[0] == 403
        assert call(base, "/api/draft", ok, token, {"Origin": "https://evil.example"})[0] == 403
        assert call(base, "/api/draft", ok, token, {"Content-Type": "text/plain"})[0] == 400
        assert call(base, "/api/draft", raw=b"not json", token=token)[0] == 400
        assert call(base, "/api/draft", raw=b"x" * (65 * 1024), token=token)[0] == 413
        assert call(base, "/api/draft", {"description": "  "}, token)[0] == 400
        assert call(base, "/api/draft", {"description": "x" * 20001}, token)[0] == 400
        assert call(base, "/api/draft", {"description": "x", "title": "t" * 201}, token)[0] == 400
        assert call(base, "/api/draft")[1] == {"state": "idle"}  # nothing started
        code, _ = call(base, "/api/draft", ok, token, {"Origin": base})
        assert code == 202
        wait_done(base)
    finally:
        server.shutdown()
        server.server_close()


def test_req003_token_changes_per_start(project):
    a, _, ta = start(project)
    b, _, tb = start(project)
    try:
        assert ta and tb and ta != tb
    finally:
        for s_ in (a, b):
            s_.shutdown()
            s_.server_close()


def test_req003_drafting_off_with_flag_or_public_host(project):
    server, base, token = start(project, allow_drafts=False)
    try:
        assert token == ""
        cfg = call(base, "/api/config")[1]
        assert cfg["drafts"] is False and "--no-drafts" in cfg["drafts_off"]
        code, j = call(base, "/api/draft", {"description": "x."}, "anything")
        assert code == 403 and "Drafting is off" in j["error"]
        assert call(base, "/api/draft")[1] == {"state": "disabled"}
    finally:
        server.shutdown()
        server.server_close()
    public = srv.make_server(project, "0.0.0.0", 0)
    try:
        assert public.drafts is None and "0.0.0.0" in public.drafts_off_reason
    finally:
        public.server_close()


def test_req003_cli_flags(project, monkeypatch, capsys):
    seen = {}

    class Fake:
        server_address = ("127.0.0.1", 9999)
        drafts = None

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    def fake(*a, **k):
        seen.update(k)
        return Fake()

    monkeypatch.setattr(srv, "make_server", fake)
    assert main(["serve", "--project", str(project), "--no-drafts"]) == 0
    assert seen["allow_drafts"] is False and "Read-only." in capsys.readouterr().err
    Fake.drafts = object()
    assert main(["serve", "--project", str(project)]) == 0
    assert seen["allow_drafts"] is True and "Drafting new specs from the page is on" in capsys.readouterr().err


def test_req004_and_req001_page_has_new_spec_tab():
    page = (ROOT / "src" / "spec_council" / "web" / "index.html").read_text()
    for needle in ('href="#/new"', "Draft spec", "X-Spec-Council-Token", "__SPEC_COUNCIL_TOKEN__",
                   "spec-council estimate", "spec-council lock", "Open questions", "Drafting is off"):
        assert needle in page


def test_req005_readme():
    readme = (ROOT / "README.md").read_text()
    for needle in ("New spec", "POST /api/draft", "GET /api/draft", "/api/config", "--no-drafts", "X-Spec-Council-Token"):
        assert needle in readme
