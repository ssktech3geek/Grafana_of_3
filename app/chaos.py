"""Failure injection. Only active when CHAOS_ENABLED=true and the request has an X-Chaos header."""
from __future__ import annotations

import hmac
import re
from contextvars import ContextVar

from .config import settings

MODES = {"rate_limit", "slow", "huge_prompt", "bad_retrieval", "runaway", "outage", "timeout"}

GARBAGE_QUERY = "zxqv plugh frobnicate banana quantum spaceship umbrella recipe volcano"

_FILLER = (
    "Archived circular text unrelated to the question: the committee reviewed the "
    "annual inventory of laboratory consumables and recorded the revised schedule. "
)


class SimulatedRateLimit(Exception):
    """Stands in for an HTTP 429 from the LLM provider."""


def authorized(token: str | None) -> bool:
    """With CHAOS_TOKEN set (public hosting), only callers that know the secret can inject or label faults."""
    if not settings.chaos_enabled:
        return False
    return not settings.chaos_token or hmac.compare_digest(token or "", settings.chaos_token)


def fault_label(mode: str | None, label: str | None, token: str | None) -> str | None:
    """Name recorded in llm_faults_injected_total: an explicit X-Fault-Label (phase name) wins over the chaos mode."""
    if label and re.fullmatch(r"[a-z_]{1,32}", label) and authorized(token):
        return label
    return mode


def parse(header_value: str | None, token: str | None = None) -> str | None:
    if not header_value or not authorized(token):
        return None
    mode = header_value.strip().lower()
    return mode if mode in MODES else None


def huge_filler(chars: int = 24000) -> str:
    """~6k tokens of irrelevant text appended to the context (the 'huge prompt' failure)."""
    return (_FILLER * (chars // len(_FILLER) + 1))[:chars]


class ProviderOutage(Exception):
    """Stands in for an HTTP 503 from the provider; hits EVERY model, so no fallback can fix it."""


class SimulatedTimeout(Exception):
    """Stands in for an HTTP 504 / provider timeout."""


scale: ContextVar[float] = ContextVar("chaos_scale", default=1.0)  # 0..3: intensity of the injected fault for this request


def set_scale(raw: str | None) -> None:
    try:
        scale.set(min(max(float(raw), 0.0), 3.0) if raw is not None else 1.0)
    except ValueError:
        scale.set(1.0)
