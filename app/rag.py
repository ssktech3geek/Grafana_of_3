"""Non-streaming RAG run: pipeline.prepare -> generation (+ simulated runaway loop) -> judge."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from opentelemetry.trace import SpanContext, Status, StatusCode

from . import guard, judge
from . import overrides as ov
from .config import settings
from .llm import LLMError, LLMResult, chat
from .metrics import Labels, rec
from .pipeline import ABSTAIN, Prepared, build_payload, prepare
from .telemetry import safe_text, stage, tracer

LOOP_PROMPT = ("Improve and expand your previous answer with more detail. "
               "End with the word FINAL only when it is perfect.")


@dataclass
class RagResult:
    payload: dict
    span_ctx: SpanContext
    labels: Labels


async def _generate(prep: Prepared, labels: Labels, chaos_mode: str | None) -> list[LLMResult]:
    with stage("generation", labels, **{"rag.loop.iteration": 1}):
        results = [await chat(prep.messages, labels, kind="answer", chaos=chaos_mode,
                              waste_type="bad_retrieval" if prep.bad_retrieval else "none")]
    if chaos_mode == "runaway":  # simulated agent bug: the stop condition is never met
        limit = ov.get("max_loop_iterations", settings.max_loop_iterations)  # hard guard (healer can lower it)
        history = prep.messages + [{"role": "assistant", "content": results[0].text}]
        while len(results) < limit:
            history.append({"role": "user", "content": LOOP_PROMPT})
            with stage("generation", labels, **{"rag.loop.iteration": len(results) + 1}):
                results.append(await chat(history, labels, kind="waste", waste_type="loop"))
            history.append({"role": "assistant", "content": results[-1].text})
    return results


async def run_rag(question: str, labels: Labels, chaos_mode: str | None) -> RagResult:
    request_id = uuid.uuid4().hex[:12]
    start, status, err = time.perf_counter(), "error", "none"
    with tracer.start_as_current_span("rag.ask") as root:
        ctx = root.get_span_context()
        trace_id = format(ctx.trace_id, "032x")
        root.set_attributes({**labels.span_attrs(), "rag.request_id": request_id,
                             "rag.chaos": chaos_mode or "none", "rag.question": safe_text(question)})
        try:
            prep = await prepare(question, labels, chaos_mode, root)
            results = [] if prep.abstain else await _generate(prep, labels, chaos_mode)
            answer = ABSTAIN if prep.abstain else results[0].text
            payload = build_payload(prep, results, answer)
            payload.update(request_id=request_id, trace_id=trace_id, prompt_version=labels.prompt_version,
                           model=payload["usage"]["model"] or labels.model)
            status = "ok"
            root.set_attribute("rag.bad_retrieval", prep.bad_retrieval)
            if not prep.abstain:
                root.set_attribute("rag.judged", judge.maybe_schedule(ctx, labels, question, answer, prep.context))
            return RagResult(payload, ctx, labels)
        except guard.Blocked as exc:
            status, err = "blocked", "injection"
            root.set_status(Status(StatusCode.ERROR, str(exc)))
            exc.trace_id, exc.request_id = trace_id, request_id  # type: ignore[attr-defined]
            raise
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
            rec().request(labels, status, err, time.perf_counter() - start)
