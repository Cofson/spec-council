"""LLM providers. Plain HTTP via urllib, so the package has no runtime dependencies."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field


class ProviderError(RuntimeError):
    pass


@dataclass
class Usage:
    """What a provider has used so far. Token counts come from the API responses;
    cost_usd only when the provider reports it (the claude CLI does)."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cost_known: bool = True  # False once any call came back without a cost

    def add(self, input_tokens: int = 0, output_tokens: int = 0, cost_usd: float | None = None) -> None:
        self.calls += 1
        self.input_tokens += int(input_tokens or 0)
        self.output_tokens += int(output_tokens or 0)
        if cost_usd is None:
            self.cost_known = False
        else:
            self.cost_usd += float(cost_usd)

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(self.calls + other.calls, self.input_tokens + other.input_tokens,
                     self.output_tokens + other.output_tokens, self.cost_usd + other.cost_usd,
                     self.cost_known and other.cost_known)

    def as_dict(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "cost_usd": round(self.cost_usd, 4) if self.cost_known and self.calls else None}

    def summary(self) -> str:
        if not self.calls:
            return "no model calls"
        cost = f" · ${self.cost_usd:.2f}" if self.cost_known else ""
        return f"{self.calls} model calls · {self.input_tokens:,} input / {self.output_tokens:,} output tokens{cost}"


def usage_since(before: Usage, after: Usage) -> Usage:
    return Usage(after.calls - before.calls, after.input_tokens - before.input_tokens,
                 after.output_tokens - before.output_tokens, after.cost_usd - before.cost_usd, after.cost_known)


def total_usage(providers) -> Usage:
    """Sum usage over providers, counting a provider shared by several roles once."""
    seen, total = set(), Usage()
    for p in providers:
        if id(p) not in seen:
            seen.add(id(p))
            total = total + p.usage
    return total


@dataclass
class Provider:
    name: str
    model: str
    usage: Usage = field(default_factory=Usage, compare=False, repr=False)

    def complete(self, system: str, prompt: str) -> str:  # pragma: no cover - interface
        raise NotImplementedError


def _post_json(url: str, payload: dict, headers: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = _redact(e.read().decode("utf-8", errors="replace")[:500])
        raise ProviderError(f"HTTP {e.code} from {_safe_url(url)}: {body}") from e
    except urllib.error.URLError as e:
        raise ProviderError(f"Could not reach {_safe_url(url)}: {e.reason}") from e


def _safe_url(url: str) -> str:
    """Drop the query string, where some APIs accept credentials."""
    return url.split("?", 1)[0]


def _redact(text: str) -> str:
    """Remove any configured API key that an error body echoes back."""
    for env in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        value = os.environ.get(env)
        if value and len(value) >= 8:
            text = text.replace(value, f"[{env}]")
    return text


def _key(env: str) -> str:
    value = os.environ.get(env)
    if not value:
        raise ProviderError(f"Set {env} to use this provider.")
    return value


class AnthropicProvider(Provider):
    def complete(self, system: str, prompt: str) -> str:
        data = _post_json(
            "https://api.anthropic.com/v1/messages",
            {
                "model": self.model,
                # Current Claude models always think, and thinking counts toward this limit.
                "max_tokens": 16000,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            {"x-api-key": _key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"},
        )
        u = data.get("usage") or {}
        self.usage.add(u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                       + u.get("cache_creation_input_tokens", 0), u.get("output_tokens", 0))
        return "".join(b.get("text", "") for b in data.get("content", []))


class OpenAIProvider(Provider):
    def complete(self, system: str, prompt: str) -> str:
        data = _post_json(
            "https://api.openai.com/v1/chat/completions",
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            },
            {"Authorization": f"Bearer {_key('OPENAI_API_KEY')}"},
        )
        u = data.get("usage") or {}
        self.usage.add(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
        return data["choices"][0]["message"]["content"]


class GeminiProvider(Provider):
    def complete(self, system: str, prompt: str) -> str:
        # Key goes in a header, not the URL, so it never shows up in error messages or logs.
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(self.model, safe='-._')}:generateContent"
        )
        data = _post_json(
            url,
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            },
            {"x-goog-api-key": _key("GEMINI_API_KEY")},
        )
        u = data.get("usageMetadata") or {}
        self.usage.add(u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0))
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)


def reviewer_dir() -> str:
    """Folder the `claude` reviewer calls run in.

    Reviewers get the spec and diff in the prompt and have tools turned off, so
    they never need the project folder. Running them outside it keeps their
    transcripts out of the build's actual cost (`spec-council actual` counts
    sessions in the repository) and keeps the project's CLAUDE.md out of their
    context. Their cost is reported separately, as before.
    """
    base = os.environ.get("SPEC_COUNCIL_HOME") or os.path.join(os.path.expanduser("~"), ".spec-council")
    path = os.path.join(base, "reviewer-runs")
    os.makedirs(path, exist_ok=True)
    return path


class ClaudeCLIProvider(Provider):
    """Runs the local `claude` CLI in print mode, with tools turned off.

    Uses whatever account Claude Code is signed in with, so no API key is needed.
    `model` is optional (e.g. "sonnet", "opus"); empty means Claude Code's default.
    """

    timeout = 600

    def complete(self, system: str, prompt: str) -> str:
        exe = os.environ.get("SPEC_COUNCIL_CLAUDE_BIN") or shutil.which("claude")
        if not exe:
            raise ProviderError("The 'claude' CLI was not found on PATH. Install Claude Code or use another provider.")
        # JSON output carries the answer plus token usage and the cost Claude Code computed
        cmd = [exe, "-p", "--output-format", "json", "--system-prompt", system, "--tools", ""]
        if self.model:
            cmd += ["--model", self.model]
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout,
                                  cwd=reviewer_dir())
        except subprocess.TimeoutExpired as e:
            raise ProviderError(f"claude CLI timed out after {self.timeout}s") from e
        if proc.returncode != 0:
            detail = (proc.stderr.strip() or proc.stdout.strip())[:500]
            raise ProviderError(f"claude CLI failed ({proc.returncode}): {_redact(detail)}")
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            self.usage.add()  # an older CLI that ignored --output-format: keep the text, cost unknown
            return proc.stdout
        if not isinstance(data, dict) or "result" not in data:
            self.usage.add()
            return proc.stdout
        if data.get("is_error"):
            raise ProviderError(f"claude CLI reported an error: {_redact(str(data.get('result', ''))[:500])}")
        u = data.get("usage") or {}
        self.usage.add(u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                       + u.get("cache_creation_input_tokens", 0), u.get("output_tokens", 0),
                       data.get("total_cost_usd"))
        return str(data["result"])


class MockProvider(Provider):
    """Offline provider for demos and tests. Deterministic, no network.

    Critics raise one issue per round and approve from round 3 on.
    The editor appends a short changelog entry to the spec.
    """

    def complete(self, system: str, prompt: str) -> str:
        self.usage.add(len(system + prompt) // 4, 50, 0.0)  # rough, so reports have something to show offline
        if "checking whether a code change implements" in system:
            return _mock_check(prompt)
        if "You write a specification from a plain-English description" in system:
            return _mock_draft(prompt)
        if "You revise a draft specification using the user's answers" in system:
            return _mock_revise(prompt)
        if "You estimate how much work a coding agent" in system:
            return _mock_sizes(prompt)
        round_no = _extract_round(prompt)
        if "You are the editor" in system:
            spec = prompt.split("<spec>", 1)[1].split("</spec>", 1)[0].strip()
            return f"{spec}\n\n<!-- revised in round {round_no} by mock editor -->"
        if round_no >= 3:
            return "VERDICT: APPROVE\n\nNo blocking issues left."
        return (
            "VERDICT: REVISE\n\n"
            f"- [round {round_no}] Error handling is not specified for the main flow.\n"
            f"- [round {round_no}] Acceptance criteria should be measurable."
        )


def _mock_check(prompt: str) -> str:
    """Covered if the requirement ID shows up in an added line of the diff, else missing."""
    import re

    reqs = prompt.split("<requirements>", 1)[1].split("</requirements>", 1)[0]
    diff = prompt.split("<diff>", 1)[1] if "<diff>" in prompt else ""
    added = "\n".join(l for l in diff.splitlines() if l.startswith("+"))
    items = []
    for req_id in re.findall(r"^- (REQ-\d+):", reqs, flags=re.MULTILINE):
        hit = req_id in added
        items.append({
            "id": req_id,
            "status": "covered" if hit else "missing",
            "evidence": "diff mentions " + req_id if hit else "",
            "note": "",
        })
    # Flag a non-goal when its first meaningful word appears in an added line.
    scope = []
    non_goals = prompt.split("<non_goals>", 1)[1].split("</non_goals>", 1)[0] if "<non_goals>" in prompt else ""
    for goal in re.findall(r"^\s*[-*]\s+(.+)$", non_goals, flags=re.MULTILINE):
        words = [w for w in re.findall(r"[A-Za-z]+", goal) if len(w) > 3]
        if not words:
            continue
        word, files, current = words[0].lower(), [], ""
        for line in diff.splitlines():
            if line.startswith("+++ b/"):
                current = line[6:]
            elif line.startswith("+") and word in line.lower() and current not in files:
                files.append(current)
        if files:
            scope.append({"summary": f"Touches a non-goal: {goal.strip()}", "files": files})
    return json.dumps({"requirements": items, "out_of_scope": scope})


def _mock_draft(prompt: str) -> str:
    """One requirement per sentence of the description, each with one criterion."""
    import re

    desc = prompt.split("<description>", 1)[1].split("</description>", 1)[0].strip()
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", desc) if x.strip()]
    title = " ".join(re.findall(r"[A-Za-z0-9]+", sentences[0])[:5]) or "Draft"
    reqs = "\n".join(f"- REQ-{i:03d}: {x.rstrip('.!?')}.\n  - It can be shown that: {x.rstrip('.!?').lower()}."
                     for i, x in enumerate(sentences, 1))
    return (f"# {title}\n\n## Goal\n{desc}\n\n## Non-goals\n- Anything the description does not mention.\n\n"
            f"## Requirements\n{reqs}\n\n## Open questions\n- None.\n")


def _mock_revise(prompt: str) -> str:
    """Each answer becomes a new requirement; answered questions leave Open questions."""
    import re

    body = prompt.split("<spec>", 1)[1].split("</spec>", 1)[0].strip()
    qa = prompt.split("<answers>", 1)[1].split("</answers>", 1)[0]
    pairs = re.findall(r"^Q: (.*)\nA: (.*)$", qa, flags=re.MULTILINE)
    head, _, rest = body.partition("## Open questions")
    last = max([int(n) for n in re.findall(r"REQ-(\d+):", head)] or [0])
    new = "".join(f"- REQ-{last + i:03d}: {a.strip().rstrip('.')}.\n  - Decided: {q.strip()}\n"
                  for i, (q, a) in enumerate(pairs, 1))
    answered = {q.strip() for q, _ in pairs}
    left = [l for l in rest.splitlines() if l.startswith("- ") and l[2:].strip() not in answered
            and l[2:].strip().lower() not in ("none.", "none")]
    return head.rstrip() + "\n" + new + "\n## Open questions\n" + ("\n".join(left) if left else "- None.") + "\n"


def _mock_sizes(prompt: str) -> str:
    """Size by the number of acceptance criteria: 0-1 S, 2 M, 3 L, more XL."""
    import re

    reqs = prompt.split("<requirements>", 1)[1].split("</requirements>", 1)[0]
    items, current, count = [], None, 0
    for line in reqs.splitlines() + ["- REQ-END:"]:
        m = re.match(r"^- (REQ-[\w]+):", line)
        if m:
            if current:
                size = "S" if count <= 1 else "M" if count == 2 else "L" if count == 3 else "XL"
                items.append({"id": current, "size": size, "reason": f"{count} acceptance criteria"})
            current, count = m.group(1), 0
        elif line.startswith("  - "):
            count += 1
    return json.dumps({"requirements": items})


def _extract_round(prompt: str) -> int:
    marker = "Review round "
    if marker in prompt:
        tail = prompt.split(marker, 1)[1]
        digits = "".join(ch for ch in tail[:4] if ch.isdigit())
        if digits:
            return int(digits)
    return 1


PROVIDERS = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "gemini": GeminiProvider,
    "claude-cli": ClaudeCLIProvider,
    "mock": MockProvider,
}


def make_provider(name: str, model: str) -> Provider:
    try:
        cls = PROVIDERS[name]
    except KeyError:
        raise ProviderError(
            f"Unknown provider '{name}'. Use one of: {', '.join(sorted(PROVIDERS))}."
        ) from None
    return cls(name=name, model=model)
