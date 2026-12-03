"""OpenAI-compatible chat wrapper: retries, cost/token/latency metrics, failure injection."""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from .chaos import SimulatedRateLimit
from .config import settings
from .metrics import Labels, rec
from .mock_llm import mock_complete
from .pricing import cost_usd, estimate_tokens

RETRYABLE = {"rate_limit", "timeout", "connection", "server_error"}


class LLMError(Exception):
    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.trace_id = ""
        self.request_id = ""


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    attempts: int


_client = None


def _get_client():
    global _client
    if _client is None:
        from openai import AsyncOpenAI

        _client = AsyncOpenAI(base_url=settings.llm_base_url or None, api_key=settings.llm_api_key or "missing-key",
                              timeout=settings.llm_timeout_s, max_retries=0)  # we do our own counted retries
    return _client


def classify(exc: Exception) -> str:
    import openai

    if isinstance(exc, (SimulatedRateLimit, openai.RateLimitError)):
        return "rate_limit"
    if isinstance(exc, (openai.APITimeoutError, asyncio.TimeoutError)):
        return "timeout"
    if isinstance(exc, openai.APIConnectionError):
        return "connection"
    if isinstance(exc, openai.AuthenticationError):
        return "auth"
    if isinstance(exc, openai.BadRequestError):
        return "bad_request"
    if isinstance(exc, openai.APIStatusError):
        return "server_error" if exc.status_code >= 500 else "client_error"
    return "unknown"


async def _call_once(messages: list[dict[str, str]], model: str, max_tokens: int, chaos: str | None):
    if chaos == "rate_limit" and random.random() < settings.chaos_rate_limit_p:
        raise SimulatedRateLimit("simulated 429 Too Many Requests")
    if chaos == "slow":
        await asyncio.sleep(settings.chaos_slow_seconds * random.uniform(0.7, 1.3))
    if settings.is_mock:
        return await mock_complete(messages, max_tokens)
    kwargs: dict = {"model": model, "messages": messages, "max_tokens": max_tokens}
    if settings.llm_temperature >= 0:
        kwargs["temperature"] = settings.llm_temperature
    resp = await _get_client().chat.completions.create(**kwargs)
    text = (resp.choices[0].message.content or "").strip()
    usage = resp.usage
    tin = usage.prompt_tokens if usage else estimate_tokens(" ".join(m["content"] for m in messages))
    tout = usage.completion_tokens if usage else estimate_tokens(text)
    return text, tin, tout


async def chat(messages: list[dict[str, str]], labels: Labels, *, kind: str, chaos: str | None = None,
               model: str | None = None) -> LLMResult:
    """kind: answer | waste | judge. Waste = loop iterations and failed attempts (counted in cost)."""
    r, span = rec(), trace.get_current_span()
    model = model or labels.model
    span.set_attributes({"gen_ai.operation.name": "chat", "gen_ai.system": settings.llm_provider,
                         "gen_ai.request.model": model, "llm.kind": kind})
    est_in = estimate_tokens(" ".join(m["content"] for m in messages))
    attempts = 0
    while True:
        attempts += 1
        start = time.perf_counter()
        try:
            text, tin, tout = await _call_once(messages, model, settings.max_output_tokens, chaos)
        except Exception as exc:  # noqa: BLE001
            etype = classify(exc)
            r.call(labels, kind, False, time.perf_counter() - start)
            r.cost_add(labels, "waste", cost_usd(model, est_in, 0))  # conservative: assume prompt was billed
            span.add_event("llm.attempt_failed", {"error.type": etype, "attempt": attempts})
            if etype in RETRYABLE and attempts <= settings.llm_max_retries:
                r.retry(labels, etype)
                await asyncio.sleep(0.4 * attempts)
                continue
            span.set_status(Status(StatusCode.ERROR, etype))
            span.record_exception(exc)
            raise LLMError(etype, str(exc)[:200]) from exc
        usd = cost_usd(model, tin, tout)
        r.call(labels, kind, True, time.perf_counter() - start)
        r.token_use(labels, kind, tin, tout)
        r.cost_add(labels, kind, usd)
        span.set_attributes({"gen_ai.usage.input_tokens": tin, "gen_ai.usage.output_tokens": tout,
                             "llm.cost_usd": round(usd, 8), "llm.attempts": attempts})
        return LLMResult(text, tin, tout, usd, attempts)
