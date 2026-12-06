"""Price table (USD per 1M tokens: input, output) and cost helpers.

These are LIST prices used as a "shadow cost", so free-tier usage still produces
meaningful cost numbers. Verify against your provider's pricing page.
"""
from __future__ import annotations

import logging

from .config import settings

log = logging.getLogger("flight_recorder")

PRICES: dict[str, tuple[float, float]] = {
    "mock-llm-lite": (0.05, 0.20),
    "mock-llm": (0.15, 0.60),
    # Gemini 3.x Flash: introductory paid price per Google docs through 2026-12-31 (rises to 1.50/7.50 on 2027-01-01)
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.7-flash": (0.75, 3.75),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.0-flash": (0.10, 0.40),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o": (2.50, 10.00),
}
_warned: set[str] = set()


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token) used when a provider omits usage."""
    return max(1, len(text) // 4)


def price_for(model: str) -> tuple[float, float]:
    if settings.llm_provider == "ollama":
        return (0.0, 0.0)  # local inference: no per-token price
    name = model.split("/")[-1]
    for key in sorted(PRICES, key=len, reverse=True):  # longest prefix wins
        if name.startswith(key):
            return PRICES[key]
    if name not in _warned:
        _warned.add(name)
        log.warning("No price for model %r; using DEFAULT_PRICE_IN/OUT. Add it to pricing.py.", name)
    return (settings.default_price_in, settings.default_price_out)


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    p_in, p_out = price_for(model)
    return (input_tokens * p_in + output_tokens * p_out) / 1_000_000
