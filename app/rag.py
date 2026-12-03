"""The RAG pipeline: retrieval -> prompt build -> generation (+ optional runaway loop) -> judge."""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass

from opentelemetry.trace import SpanContext, Status, StatusCode

from . import chaos, judge
from .config import settings
from .llm import LLMError, LLMResult, chat
from .metrics import Labels, rec
from .prompts import build_messages
from .retrieval import retriever
from .telemetry import safe_text, stage, tracer

LOOP_PROMPT = ("Improve and expand your previous answer with more detail. "
               "End with the word FINAL only when it is perfect.")


@dataclass
class RagResult:
    payload: dict
    span_ctx: SpanContext
    labels: Labels


async def _retrieve(question: str, labels: Labels, chaos_mode: str | None):
    with stage("retrieval", labels) as sp:
        query = chaos.GARBAGE_QUERY if chaos_mode == "bad_retrieval" else question
        hits = await asyncio.to_thread(retriever().search, query, settings.top_k)
        good = [h for h in hits if h.similarity >= settings.min_similarity]
        top = hits[0].similarity if hits else 0.0
        sp.set_attributes({"rag.top_k": settings.top_k, "rag.similarities": [round(h.similarity, 3) for h in hits],
                           "rag.top_similarity": round(top, 3), "rag.retrieved_ids": [h.id for h in good],
                           "rag.empty_retrieval": not good, "rag.query": safe_text(query)})
        rec().retrieval(labels, top, not good)
    return good, top


async def _pipeline(question: str, labels: Labels, chaos_mode: str | None) -> tuple[dict, str, str]:
    good, top = await _retrieve(question, labels, chaos_mode)
    passages = [h.text for h in good]
    with stage("prompt_build", labels) as sp:
        if chaos_mode == "huge_prompt":
            passages.append(chaos.huge_filler())
        messages = build_messages(labels.prompt_version, question, passages)
        chars = sum(len(m["content"]) for m in messages)
        sp.set_attributes({"prompt.version": labels.prompt_version, "prompt.chars": chars,
                           "prompt.est_tokens": chars // 4, "prompt.preview": safe_text(messages[-1]["content"])})
    with stage("generation", labels, **{"rag.loop.iteration": 1}):
        results: list[LLMResult] = [await chat(messages, labels, kind="answer", chaos=chaos_mode)]
    answer = results[0].text
    if chaos_mode == "runaway":  # simulated agent bug: the stop condition is never met
        history = messages + [{"role": "assistant", "content": answer}]
        while len(results) < settings.max_loop_iterations:  # hard guard so the demo ends
            history.append({"role": "user", "content": LOOP_PROMPT})
            with stage("generation", labels, **{"rag.loop.iteration": len(results) + 1}):
                results.append(await chat(history, labels, kind="waste"))
            history.append({"role": "assistant", "content": results[-1].text})
    payload = {
        "answer": answer,
        "sources": [{"id": h.id, "title": h.title, "similarity": round(h.similarity, 3)} for h in good],
        "retrieval": {"top_similarity": round(top, 3), "empty": not good},
        "usage": {"calls": len(results), "input_tokens": sum(r.input_tokens for r in results),
                  "output_tokens": sum(r.output_tokens for r in results),
                  "cost_usd": round(sum(r.cost_usd for r in results), 8),
                  "retries": sum(r.attempts - 1 for r in results)},
    }
    return payload, "\n".join(passages[: len(good)]), answer


async def run_rag(question: str, labels: Labels, chaos_mode: str | None) -> RagResult:
    request_id = uuid.uuid4().hex[:12]
    start, ok, err = time.perf_counter(), False, "none"
    with tracer.start_as_current_span("rag.ask") as root:
        ctx = root.get_span_context()
        trace_id = format(ctx.trace_id, "032x")
        root.set_attributes({**labels.span_attrs(), "rag.request_id": request_id,
                             "rag.chaos": chaos_mode or "none", "rag.question": safe_text(question)})
        try:
            payload, context, answer = await _pipeline(question, labels, chaos_mode)
            ok = True
            payload.update(request_id=request_id, trace_id=trace_id, prompt_version=labels.prompt_version,
                           model=labels.model)
            root.set_attribute("rag.judged", judge.maybe_schedule(ctx, labels, question, answer, context))
            return RagResult(payload, ctx, labels)
        except LLMError as exc:
            err, exc.trace_id, exc.request_id = exc.error_type, trace_id, request_id
            root.set_status(Status(StatusCode.ERROR, exc.error_type))
            root.record_exception(exc)
            raise
        except Exception as exc:  # noqa: BLE001
            err = "internal"
            root.set_status(Status(StatusCode.ERROR, str(exc)))
            root.record_exception(exc)
            raise
        finally:
            rec().request(labels, ok, err, time.perf_counter() - start)
