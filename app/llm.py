"""OpenAI-compatible chat wrapper: retries, fallback routing, cost/token/latency metrics, failure injection."""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, replace

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import overrides as ov
from . import chaos as chaos_mod
from .chaos import ProviderOutage, SimulatedRateLimit, SimulatedTimeout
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
    model: str = ""


_client = None


def get_client():
    global _client
    if _client is None:
        from openai import AsyncOpenAI

        _client = AsyncOpenAI(base_url=settings.llm_base_url or None, api_key=settings.llm_api_key or "missing-key",
                              timeout=settings.llm_timeout_s, max_retries=0)  # we do our own counted retries
    return _client


def classify(exc: BaseException) -> str:
    import openai

    if isinstance(exc, (SimulatedRateLimit, openai.RateLimitError)):
        return "rate_limit"
    if isinstance(exc, (openai.APITimeoutError, asyncio.TimeoutError, SimulatedTimeout)):
        return "timeout"
    if isinstance(exc, ProviderOutage):
        return "server_error"
    if isinstance(exc, openai.APIConnectionError):
        return "connection"
    if isinstance(exc, openai.AuthenticationError):
        return "auth"
    if isinstance(exc, openai.BadRequestError):
        return "bad_request"
    if isinstance(exc, openai.APIStatusError):
        return "server_error" if exc.status_code >= 500 else "client_error"
    return "unknown"


async def chaos_gate(chaos: str | None, model: str) -> None:
    """Injected provider failures. rate_limit/slow hit only the primary model; outage hits every model."""
    if chaos == "outage":
        raise ProviderOutage("simulated 503 Service Unavailable")
    primary = model == settings.llm_model
    if chaos == "rate_limit" and primary and random.random() < settings.chaos_rate_limit_p:
        raise SimulatedRateLimit("simulated 429 Too Many Requests")
    if chaos == "timeout" and primary and random.random() < 0.9:
        await asyncio.sleep(0.4)
        raise SimulatedTimeout("simulated 504 Gateway Timeout")
    if chaos == "slow" and primary:
        await asyncio.sleep(settings.chaos_slow_seconds * chaos_mod.scale.get() * random.uniform(0.7, 1.3))


def request_kwargs(model: str, messages: list[dict[str, str]]) -> dict:
    kw: dict = {"model": model, "messages": messages, "max_tokens": settings.max_output_tokens}
    if settings.llm_temperature >= 0:
        kw["temperature"] = settings.llm_temperature
    if settings.llm_reasoning_effort:
        kw["reasoning_effort"] = settings.llm_reasoning_effort
    return kw


async def _call_once(messages: list[dict[str, str]], model: str, chaos: str | None):
    await chaos_gate(chaos, model)
    if settings.is_mock:
        return await mock_complete(messages, settings.max_output_tokens, model)
    resp = await get_client().chat.completions.create(**request_kwargs(model, messages))
    text = (resp.choices[0].message.content or "").strip()
    usage = resp.usage
    tin = usage.prompt_tokens if usage else estimate_tokens(" ".join(m["content"] for m in messages))
    tout = usage.completion_tokens if usage else estimate_tokens(text)
    return text, tin, tout


async def _attempts(messages: list[dict[str, str]], labels: Labels, kind: str, chaos: str | None, waste_type: str = "none") -> LLMResult:
    r, span, model = rec(), trace.get_current_span(), labels.model
    est_in = estimate_tokens(" ".join(m["content"] for m in messages))
    attempts = 0
    while True:
        attempts += 1
        start = time.perf_counter()
        try:
            text, tin, tout = await asyncio.wait_for(_call_once(messages, model, chaos),
                                                     timeout=ov.get("llm_timeout_s", settings.llm_timeout_s))
        except Exception as exc:  # noqa: BLE001
            etype = classify(exc)
            will_retry = etype in RETRYABLE and attempts <= settings.llm_max_retries
            r.call(labels, kind, False, time.perf_counter() - start)
            r.cost_add(labels, "waste", cost_usd(model, est_in, 0), "retry" if will_retry else "failed")  # conservative: prompt assumed billed
            span.add_event("llm.attempt_failed", {"error.type": etype, "attempt": attempts, "model": model})
            if will_retry:
                r.retry(labels, etype)
                await asyncio.sleep(ov.get("retry_backoff_s", settings.retry_backoff_s) * attempts)
                continue
            span.set_status(Status(StatusCode.ERROR, etype))
            span.record_exception(exc)
            raise LLMError(etype, str(exc)[:200] or etype) from exc
        usd = cost_usd(model, tin, tout)
        r.call(labels, kind, True, time.perf_counter() - start)
        r.token_use(labels, kind, tin, tout)
        r.cost_add(labels, kind, usd, waste_type)
        span.set_attributes({"gen_ai.usage.input_tokens": tin, "gen_ai.usage.output_tokens": tout,
                             "llm.cost_usd": round(usd, 8), "llm.attempts": attempts, "llm.model_used": model})
        return LLMResult(text, tin, tout, usd, attempts, model)


def pick_model(labels: Labels, model: str | None = None) -> str:
    if model:
        return model
    if ov.get("force_fallback", False) and settings.llm_fallback_model:
        return settings.llm_fallback_model
    return labels.model


async def chat(messages: list[dict[str, str]], labels: Labels, *, kind: str, chaos: str | None = None,
               model: str | None = None, waste_type: str = "none") -> LLMResult:
    """kind: answer | waste | judge. waste_type labels the cost (retry | failed | loop | bad_retrieval | none). Routing: force_fallback override, or auto fallback after exhausted retries."""
    span = trace.get_current_span()
    chosen = pick_model(labels, model)
    span.set_attributes({"gen_ai.operation.name": "chat", "gen_ai.system": settings.llm_provider,
                         "gen_ai.request.model": chosen, "llm.kind": kind})
    try:
        return await _attempts(messages, replace(labels, model=chosen), kind, chaos, waste_type)
    except LLMError as exc:
        fb = settings.llm_fallback_model
        auto = ov.get("auto_fallback", settings.auto_fallback)
        if kind == "judge" or not (fb and auto and chosen != fb and exc.error_type in RETRYABLE):
            raise
        rec().fallback(labels, exc.error_type)
        span.add_event("llm.fallback", {"from": chosen, "to": fb, "reason": exc.error_type})
        return await _attempts(messages, replace(labels, model=fb), kind, chaos, waste_type)
