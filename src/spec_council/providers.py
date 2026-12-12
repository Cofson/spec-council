"""LLM providers. Plain HTTP via urllib, so the package has no runtime dependencies."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


class ProviderError(RuntimeError):
    pass


@dataclass
class Provider:
    name: str
    model: str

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
                "max_tokens": 4096,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            {"x-api-key": _key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"},
        )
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
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)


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
        cmd = [exe, "-p", "--output-format", "text", "--system-prompt", system, "--tools", ""]
        if self.model:
            cmd += ["--model", self.model]
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            raise ProviderError(f"claude CLI timed out after {self.timeout}s") from e
        if proc.returncode != 0:
            detail = (proc.stderr.strip() or proc.stdout.strip())[:500]
            raise ProviderError(f"claude CLI failed ({proc.returncode}): {_redact(detail)}")
        return proc.stdout


class MockProvider(Provider):
    """Offline provider for demos and tests. Deterministic, no network.

    Critics raise one issue per round and approve from round 3 on.
    The editor appends a short changelog entry to the spec.
    """

    def complete(self, system: str, prompt: str) -> str:
        if "checking whether a code change implements" in system:
            return _mock_check(prompt)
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
