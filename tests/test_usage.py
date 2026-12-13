import json
from pathlib import Path

from spec_council import providers
from spec_council.check import Checker, run_check, to_json, to_markdown
from spec_council.council import Agent, Council
from spec_council.providers import Usage, make_provider, total_usage
from spec_council import spec as s

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def fake_claude(tmp_path, monkeypatch, result, cost=0.0123, inp=1000, out=200):
    payload = json.dumps({"type": "result", "is_error": False, "result": result, "total_cost_usd": cost,
                          "usage": {"input_tokens": inp, "cache_read_input_tokens": 50, "output_tokens": out}})
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\ncat > /dev/null\ncat <<'JSON'\n" + payload + "\nJSON\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SPEC_COUNCIL_CLAUDE_BIN", str(fake))


def test_claude_cli_json_output_records_cost(tmp_path, monkeypatch):
    fake_claude(tmp_path, monkeypatch, "VERDICT: APPROVE")
    p = make_provider("claude-cli", "")
    assert p.complete("sys", "prompt") == "VERDICT: APPROVE"
    assert p.usage.as_dict() == {"calls": 1, "input_tokens": 1050, "output_tokens": 200, "cost_usd": 0.0123}


def test_claude_cli_error_result_raises(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text('#!/bin/sh\ncat > /dev/null\necho \'{"type":"result","is_error":true,"result":"rate limited"}\'\n')
    fake.chmod(0o755)
    monkeypatch.setenv("SPEC_COUNCIL_CLAUDE_BIN", str(fake))
    import pytest

    with pytest.raises(providers.ProviderError, match="rate limited"):
        make_provider("claude-cli", "").complete("s", "p")


def test_api_providers_record_tokens_without_cost(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k" * 20)
    monkeypatch.setattr(providers, "_post_json", lambda *a, **k: {
        "content": [{"text": "hi"}], "usage": {"input_tokens": 10, "output_tokens": 5}})
    p = make_provider("anthropic", "m")
    p.complete("s", "p")
    assert p.usage.as_dict() == {"calls": 1, "input_tokens": 10, "output_tokens": 5, "cost_usd": None}
    assert "$" not in p.usage.summary()


def test_check_report_states_its_cost(tmp_path, monkeypatch):
    answer = json.dumps({"requirements": [{"id": "REQ-001", "status": "covered"}], "out_of_scope": []})
    fake_claude(tmp_path, monkeypatch, answer, cost=0.02)
    checkers = [Checker(f"r{i}", "role", make_provider("claude-cli", "")) for i in range(3)]
    spec = s.load(EXAMPLES / "rate-limiter-spec.md")
    report = run_check(spec, (EXAMPLES / "rate-limiter.diff").read_text(), checkers)
    assert report.usage.calls == 3 and abs(report.usage.cost_usd - 0.06) < 1e-9
    assert "Cost of this check: 3 model calls" in to_markdown(report) and "$0.06" in to_markdown(report)
    assert json.loads(to_json(report))["usage"]["cost_usd"] == 0.06


def test_review_writes_usage_and_counts_shared_provider_once(tmp_path):
    p = make_provider("mock", "")
    council = Council(critics=[Agent("a", "r", p), Agent("b", "r", p)], editor=p, rounds=2)
    council.run("# Spec\n\nDo it.", out_dir=tmp_path, log=lambda *_: None)
    data = json.loads((tmp_path / "usage.json").read_text())
    assert data["calls"] == council.usage.calls == p.usage.calls  # one shared provider, not triple-counted


def test_usage_sums_and_unknown_cost():
    a, b = Usage(), Usage()
    a.add(10, 1, 0.5)
    b.add(5, 1)  # no cost reported
    total = a + b
    assert total.calls == 2 and total.input_tokens == 15 and total.as_dict()["cost_usd"] is None
    assert total_usage([]).summary() == "no model calls"
