"""Server-Sent Events variant of /ask: tokens stream out, TTFT and tokens/sec are recorded."""
from __future__ import annotations

import json
import time
import uuid
from typing import AsyncIterator

from . import guard, judge, store
from .llm import LLMError, LLMResult
from .llm_stream import stream_chat
from .metrics import Labels, rec
from .pipeline import ABSTAIN, build_payload, prepare
from .telemetry import safe_text, stage, tracer


def sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def stream_rag(question: str, labels: Labels, chaos_mode: str | None) -> AsyncIterator[str]:
    request_id = uuid.uuid4().hex[:12]
    start, status, err = time.perf_counter(), "error", "none"
    with tracer.start_as_current_span("rag.ask") as root:
        ctx = root.get_span_context()
        trace_id = format(ctx.trace_id, "032x")
        root.set_attributes({**labels.span_attrs(), "rag.request_id": request_id, "rag.streaming": True,
                             "rag.chaos": chaos_mode or "none", "rag.question": safe_text(question)})
        try:
            prep = await prepare(question, labels, chaos_mode, root)
            yield sse("meta", {"request_id": request_id, "trace_id": trace_id})
            results: list[LLMResult] = []
            if prep.abstain:
                yield sse("token", ABSTAIN)
            else:
                with stage("generation", labels, **{"rag.loop.iteration": 1}):
                    async for item in stream_chat(prep.messages, labels, chaos_mode, "bad_retrieval" if prep.bad_retrieval else "none"):
                        if isinstance(item, LLMResult):
                            results.append(item)
                        else:
                            yield sse("token", item)
            answer = ABSTAIN if prep.abstain else results[0].text
            payload = build_payload(prep, results, answer)
            payload.update(request_id=request_id, trace_id=trace_id, prompt_version=labels.prompt_version,
                           model=payload["usage"]["model"] or labels.model)
            status = "ok"
            store.remember(request_id, labels, ctx)
            if not prep.abstain:
                judge.maybe_schedule(ctx, labels, question, answer, prep.context)
            yield sse("done", payload)
        except guard.Blocked as exc:
            status, err = "blocked", "injection"
            yield sse("error", {"error": "blocked_by_guard", "pattern": exc.pattern, "trace_id": trace_id})
        except LLMError as exc:
            err = exc.error_type
            yield sse("error", {"error": exc.error_type, "message": str(exc), "trace_id": trace_id})
        finally:
            rec().request(labels, status, err, time.perf_counter() - start)
