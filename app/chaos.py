"""Failure injection. Only active when CHAOS_ENABLED=true and the request has an X-Chaos header."""
from __future__ import annotations

from .config import settings

MODES = {"rate_limit", "slow", "huge_prompt", "bad_retrieval", "runaway", "outage"}

GARBAGE_QUERY = "zxqv plugh frobnicate banana quantum spaceship umbrella recipe volcano"

_FILLER = (
    "Archived circular text unrelated to the question: the committee reviewed the "
    "annual inventory of laboratory consumables and recorded the revised schedule. "
)


class SimulatedRateLimit(Exception):
    """Stands in for an HTTP 429 from the LLM provider."""


def parse(header_value: str | None) -> str | None:
    if not settings.chaos_enabled or not header_value:
        return None
    mode = header_value.strip().lower()
    return mode if mode in MODES else None


def huge_filler(chars: int = 24000) -> str:
    """~6k tokens of irrelevant text appended to the context (the 'huge prompt' failure)."""
    return (_FILLER * (chars // len(_FILLER) + 1))[:chars]


class ProviderOutage(Exception):
    """Stands in for an HTTP 503 from the provider; hits EVERY model, so no fallback can fix it."""
