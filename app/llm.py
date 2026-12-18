"""OpenAI-compatible chat wrapper: retries, fallback routing, cost/token/latency metrics, failure injection."""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, replace

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import overrides as ov
from .chaos import ProviderOutage, SimulatedRateLimit
from .config import settings
from .metrics import Labels, rec
from .pricing import cost_usd, estimate_tokens

RETRYABLE = {"rate_limit", "timeout", "connection", "server_error", "auth"}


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


_clients = {}


def get_client():
    return _get_client(settings.llm_model)


def _get_client(model: str | None):
    provider = "grok" if model == settings.llm_fallback_model else "openai"
    if provider not in _clients:
        from openai import AsyncOpenAI
        key = settings.grok_api_key if provider == "grok" else settings.llm_api_key
        base = settings.grok_api_base if provider == "grok" else None
        _clients[provider] = AsyncOpenAI(base_url=base, api_key=key, timeout=settings.llm_timeout_s, max_retries=0)
    return _clients[provider]


def classify(exc: BaseException) -> str:
    import openai

    if isinstance(exc, (SimulatedRateLimit, openai.RateLimitError)):
        return "rate_limit"
    if isinstance(exc, (openai.APITimeoutError, asyncio.TimeoutError)):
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
        return "server_error" if exc.status_code >= 500 or exc.status_code in {402, 403, 429} else "client_error"
    if isinstance(exc, openai.APIError):
        return "server_error"
    return "unknown"


async def chaos_gate(chaos: str | None, model: str) -> None:
    """Injected provider failures. rate_limit/slow hit only the primary model; outage hits every model."""
    if chaos == "outage":
        raise ProviderOutage("simulated 503 Service Unavailable")
    primary = model == settings.llm_model
    if chaos == "rate_limit" and primary and random.random() < settings.chaos_rate_limit_p:
        raise SimulatedRateLimit("simulated 429 Too Many Requests")
    if chaos == "slow" and primary:
        await asyncio.sleep(settings.chaos_slow_seconds * random.uniform(0.7, 1.3))


def request_kwargs(model: str, messages: list[dict[str, str]]) -> dict:
    # OpenAI's newer chat models require max_completion_tokens. xAI's
    # OpenAI-compatible endpoint continues to accept max_tokens.
    token_limit = "max_tokens" if model == settings.llm_fallback_model else "max_completion_tokens"
    kw: dict = {"model": model, "messages": messages, token_limit: settings.max_output_tokens}
    model_id = model.lower()
    reasoning_model = model_id.startswith(("o1", "o3", "o4", "gpt-5", "gpt-6"))
    is_grok = model == settings.llm_fallback_model
    if settings.llm_temperature >= 0 and (is_grok or not reasoning_model):
        kw["temperature"] = settings.llm_temperature
    if settings.llm_reasoning_effort:
        kw["reasoning_effort"] = settings.llm_reasoning_effort
    return kw


async def _call_once(messages: list[dict[str, str]], model: str, chaos: str | None):
    await chaos_gate(chaos, model)
    resp = await _get_client(model).chat.completions.create(**request_kwargs(model, messages))
    text = (resp.choices[0].message.content or "").strip()
    usage = resp.usage
    tin = usage.prompt_tokens if usage else estimate_tokens(" ".join(m["content"] for m in messages))
    tout = usage.completion_tokens if usage else estimate_tokens(text)
    return text, tin, tout


async def _attempts(messages: list[dict[str, str]], labels: Labels, kind: str, chaos: str | None) -> LLMResult:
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
            r.call(labels, kind, False, time.perf_counter() - start)
            r.cost_add(labels, "waste", cost_usd(model, est_in, 0))  # conservative: assume prompt was billed
            span.add_event("llm.attempt_failed", {"error.type": etype, "attempt": attempts, "model": model})
            if etype in RETRYABLE and attempts <= settings.llm_max_retries:
                r.retry(labels, etype)
                await asyncio.sleep(ov.get("retry_backoff_s", settings.retry_backoff_s) * attempts)
                continue
            span.set_status(Status(StatusCode.ERROR, etype))
            span.record_exception(exc)
            raise LLMError(etype, str(exc)[:200] or etype) from exc
        usd = cost_usd(model, tin, tout)
        r.call(labels, kind, True, time.perf_counter() - start)
        r.token_use(labels, kind, tin, tout)
        r.cost_add(labels, kind, usd)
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
               model: str | None = None) -> LLMResult:
    """kind: answer | waste | judge. Routing: force_fallback override, or auto fallback after exhausted retries."""
    span = trace.get_current_span()
    chosen = pick_model(labels, model)
    span.set_attributes({"gen_ai.operation.name": "chat", "gen_ai.system": "grok" if chosen == settings.llm_fallback_model else "openai",
                         "gen_ai.request.model": chosen, "llm.kind": kind})
    if ov.get("force_fallback", False) and chosen == settings.llm_fallback_model and labels.model != chosen:
        rec().fallback(labels, "override")
        span.add_event("llm.fallback", {"from": labels.model, "to": chosen, "reason": "override"})
    try:
        return await _attempts(messages, replace(labels, model=chosen), kind, chaos)
    except LLMError as exc:
        fb = settings.llm_fallback_model
        auto = ov.get("auto_fallback", settings.auto_fallback)
        if kind == "judge" or not (fb and auto and chosen != fb and exc.error_type in RETRYABLE):
            raise
        rec().fallback(labels, exc.error_type)
        span.add_event("llm.fallback", {"from": chosen, "to": fb, "reason": exc.error_type})
        return await _attempts(messages, replace(labels, model=fb), kind, chaos)
