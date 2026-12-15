"""Claude list prices for turning token estimates into dollars.

The figures come from noetivus' built-in table when noetivus is available
(see noetivus.py), otherwise from the copy below. Both carry the date they
were checked. On Pro, Max, Team and Enterprise seats the dollar figures are
API-equivalent usage, not an amount billed.
"""

from __future__ import annotations

import re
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


# -- price of one transcript message (budget guard) -----------------------------
#
# `spec-council actual` takes the build's cost from noetivus. The budget guard
# prices each message itself, inside a hook, and must reach the same figure, so
# this is noetivus' messageCost: 1-hour cache writes, fast mode, US-only
# inference and the long-prompt rate included.

def _p(input_, write5m, write1h, hit, output, **extra) -> dict:
    return {"input": input_, "write5m": write5m, "write1h": write1h, "hit": hit, "output": output, **extra}


# Copied from noetivus src/claude-pricing.js, checked on BUNDLED_AS_OF.
BUNDLED_RAW: dict[str, dict] = {
    "claude-fable-5-2": _p(8, 10, 16, 0.2, 40, fast=[16, 80]),
    "claude-mythos-5-2": _p(8, 10, 16, 0.2, 40, fast=[16, 80]),
    "claude-fable-5-1": _p(10, 12.5, 20, 0.25, 50),
    "claude-mythos-5-1": _p(10, 12.5, 20, 0.25, 50),
    "claude-fable-5": _p(10, 12.5, 20, 1, 50),
    "claude-mythos-5": _p(10, 12.5, 20, 1, 50),
    "claude-opus-5-5": _p(4, 5, 8, 0.2, 20, fast=[8, 40]),
    "claude-opus-5": _p(5, 6.25, 10, 0.5, 25, fast=[10, 50]),
    "claude-opus-4-8": _p(5, 6.25, 10, 0.5, 25),
    "claude-opus-4-7": _p(5, 6.25, 10, 0.5, 25),
    "claude-opus-4-6": _p(5, 6.25, 10, 0.5, 25),
    "claude-opus-4-5": _p(5, 6.25, 10, 0.5, 25, noGeo=True),
    "claude-opus-4-1": _p(15, 18.75, 30, 1.5, 75, noGeo=True),
    "claude-opus-4": _p(15, 18.75, 30, 1.5, 75, noGeo=True),
    "claude-sonnet-5-5": _p(2, 2.5, 4, 0.1, 10),
    "claude-sonnet-5": _p(2, 2.5, 4, 0.2, 10),
    "claude-sonnet-4-6": _p(3, 3.75, 6, 0.3, 15),
    "claude-sonnet-4-5": _p(3, 3.75, 6, 0.3, 15, noGeo=True),
    "claude-sonnet-4": _p(3, 3.75, 6, 0.3, 15, noGeo=True),
    "claude-haiku-5-5": _p(0.1, 0.125, 0.2, 0.01, 0.5,
                           over={"threshold": 100000, "prices": _p(0.5, 0.625, 1, 0.05, 2.5)}),
    "claude-haiku-4-5": _p(1, 1.25, 2, 0.1, 5, noGeo=True),
}

_DATED = re.compile(r"-\d{8}")


def raw_price_key(model: str, table: dict) -> str | None:
    """The table key for a transcript's model id, matched as noetivus does (exact, or followed by a date)."""
    m = (model or "").lower()
    start = m.find("claude-")
    if start < 0:
        return None
    m = re.sub(r"\[[^\]]*\]$", "", m[start:])
    for key in sorted(table, key=len, reverse=True):
        if m == key or (m.startswith(key) and _DATED.match(m, len(key))):
            return key
    return None


def message_cost(model: str, usage: dict, table: dict) -> tuple[float, bool]:
    """(USD, known model?) for one API response. An unknown model gets the highest known rates (REQ-007)."""
    key = raw_price_key(model, table)
    if key:
        price = table[key]
    else:
        price = {k: max(p[k] for p in table.values()) for k in ("input", "write5m", "write1h", "hit", "output")}

    def n(v) -> int:
        return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0

    inp, hit, out = n(usage.get("input_tokens")), n(usage.get("cache_read_input_tokens")), n(usage.get("output_tokens"))
    write = n(usage.get("cache_creation_input_tokens"))
    write1h = min(write, n((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens")))
    over = price.get("over")
    if over and inp + hit + write > over["threshold"]:
        price = {**price, **over["prices"]}
    ri, r5, r1, rh, ro = (price[k] for k in ("input", "write5m", "write1h", "hit", "output"))
    if usage.get("speed") == "fast" and price.get("fast"):
        fi, fo = price["fast"]
        k = fi / ri
        ri, r5, r1, rh, ro = fi, r5 * k, r1 * k, rh * k, fo
    geo = 1.1 if usage.get("inference_geo") == "us" and not price.get("noGeo") else 1
    return (inp * ri + (write - write1h) * r5 + write1h * r1 + hit * rh + out * ro) * geo / 1e6, key is not None
