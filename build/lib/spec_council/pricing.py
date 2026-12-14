"""Claude list prices for turning token estimates into dollars.

The figures come from noetivus' built-in table when noetivus is available
(see noetivus.py), otherwise from the copy below. Both carry the date they
were checked. On Pro, Max, Team and Enterprise seats the dollar figures are
API-equivalent usage, not an amount billed.
"""

from __future__ import annotations

from dataclasses import dataclass

BUCKETS = ("input", "cacheWrite", "cachedRead", "output")

# USD per million tokens: input, 5-minute cache write, cache read, output.
# Copied from noetivus src/claude-pricing.js (source: platform.claude.com pricing).
BUNDLED_AS_OF = "2026-12-08"
BUNDLED_SOURCE = "bundled copy of noetivus src/claude-pricing.js"
BUNDLED_PRICES: dict[str, dict[str, float]] = {
    "claude-fable-5-2": {"input": 8, "cacheWrite": 10, "cachedRead": 0.2, "output": 40},
    "claude-opus-5-5": {"input": 4, "cacheWrite": 5, "cachedRead": 0.2, "output": 20},
    "claude-sonnet-5-5": {"input": 2, "cacheWrite": 2.5, "cachedRead": 0.1, "output": 10},
    "claude-haiku-5-5": {"input": 0.1, "cacheWrite": 0.125, "cachedRead": 0.01, "output": 0.5},
}


@dataclass
class PriceTable:
    prices: dict[str, dict[str, float]]
    as_of: str
    source: str

    def model_prices(self, model: str) -> dict[str, float]:
        key = price_key(model, self.prices)
        if key is None:
            known = ", ".join(sorted(self.prices))
            raise ValueError(f"No price for model '{model}'. Known models: {known}.")
        return self.prices[key]

    def cost(self, model: str, tokens: dict[str, float]) -> float:
        p = self.model_prices(model)
        return sum(tokens.get(k, 0) * p[k] for k in BUCKETS) / 1_000_000


def price_key(model: str, table: dict) -> str | None:
    """Match a model id (possibly with a date or provider suffix) to a table key, longest key first."""
    m = (model or "").lower()
    start = m.find("claude-")
    if start < 0:
        return None
    m = m[start:]
    for key in sorted(table, key=len, reverse=True):
        if m == key or m.startswith(key + "-") or m.startswith(key + "["):
            return key
    return None


def bundled() -> PriceTable:
    return PriceTable(dict(BUNDLED_PRICES), BUNDLED_AS_OF, BUNDLED_SOURCE)


def from_noetivus(raw: dict) -> PriceTable:
    """Convert noetivus' CLAUDE_PRICES ({input, write5m, write1h, hit, output}) to our buckets."""
    prices = {}
    for model, p in (raw.get("prices") or {}).items():
        try:
            prices[model] = {"input": float(p["input"]), "cacheWrite": float(p["write5m"]),
                             "cachedRead": float(p["hit"]), "output": float(p["output"])}
        except (KeyError, TypeError, ValueError):
            continue
    if not prices:
        raise ValueError("noetivus returned no usable prices")
    return PriceTable(prices, str(raw.get("asOf") or "unknown"), "noetivus built-in prices")
