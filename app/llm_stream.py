"""Streaming generation with time-to-first-token (TTFT) and tokens/second metrics."""
from __future__ import annotations

import time
from dataclasses import replace
from typing import AsyncIterator

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import overrides as ov
from .config import settings
from .llm import RETRYABLE, LLMError, LLMResult, _get_client, classify, chaos_gate, pick_model, request_kwargs
from .metrics import Labels, rec
from .pricing import cost_usd, estimate_tokens


async def _tokens(messages: list[dict[str, str]], model: str) -> AsyncIterator[tuple[str, int | None, int | None]]:
    """Yields (chunk, input_tokens, output_tokens); token counts are only set on the last item."""
    kw = request_kwargs(model, messages)
    stream = await _get_client(model).chat.completions.create(**kw, stream=True, stream_options={"include_usage": True})
    async for chunk in stream:
        if chunk.usage:
            yield "", chunk.usage.prompt_tokens, chunk.usage.completion_tokens
        elif chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content, None, None


async def stream_chat(messages: list[dict[str, str]], labels: Labels, chaos: str | None,
                      model_override: str | None = None) -> AsyncIterator[str | LLMResult]:
    """Yields text chunks, then one final LLMResult. No mid-stream retries (a stream cannot be replayed)."""
    r, span = rec(), trace.get_current_span()
    model = pick_model(labels, model_override)
    lab = replace(labels, model=model)
    span.set_attributes({"gen_ai.operation.name": "chat", "gen_ai.request.model": model, "llm.kind": "answer",
                         "llm.streaming": True})
    if ov.get("force_fallback", False) and model == settings.llm_fallback_model and labels.model != model:
        r.fallback(labels, "override")
        span.add_event("llm.fallback", {"from": labels.model, "to": model, "reason": "override"})
    est_in = estimate_tokens(" ".join(m["content"] for m in messages))
    start, first, parts, tin, tout = time.perf_counter(), None, [], None, None
    try:
        await chaos_gate(chaos, model)
        async for piece, a, b in _tokens(messages, model):
            if piece:
                if first is None:
                    first = time.perf_counter() - start
                    span.set_attribute("llm.ttft_s", round(first, 3))
                parts.append(piece)
                yield piece
            if a is not None:
                tin, tout = a, b
    except Exception as exc:  # noqa: BLE001
        etype = classify(exc)
        r.call(lab, "answer", False, time.perf_counter() - start)
        r.cost_add(lab, "waste", cost_usd(model, est_in, 0))
        span.set_status(Status(StatusCode.ERROR, etype))
        span.record_exception(exc)
        fallback = settings.llm_fallback_model
        if (not parts and ov.get("auto_fallback", settings.auto_fallback) and fallback
                and model != fallback and etype in RETRYABLE):
            r.fallback(labels, etype)
            span.add_event("llm.fallback", {"from": model, "to": fallback, "reason": etype})
            async for fallback_item in stream_chat(messages, labels, chaos, fallback):
                yield fallback_item
            return
        raise LLMError(etype, str(exc)[:200] or etype) from exc
    text = "".join(parts).strip()
    tin = tin if tin is not None else est_in
    tout = tout if tout is not None else estimate_tokens(text)
    total = time.perf_counter() - start
    usd = cost_usd(model, tin, tout)
    r.call(lab, "answer", True, total)
    r.token_use(lab, "answer", tin, tout)
    r.cost_add(lab, "answer", usd)
    if first is not None:
        gen_time = max(total - first, 1e-3)
        r.stream(lab, first, tout / gen_time)
    span.set_attributes({"gen_ai.usage.input_tokens": tin, "gen_ai.usage.output_tokens": tout, "llm.cost_usd": round(usd, 8)})
    yield LLMResult(text, tin, tout, usd, 1, model)
