"""Async LLM-as-judge: scores faithfulness (0-1) of sampled answers, inside the original trace."""
from __future__ import annotations

import asyncio
import logging
import random
import re

from opentelemetry.trace import SpanContext, Status, StatusCode

from .config import settings
from .llm import chat
from .metrics import Labels, rec
from .mock_llm import support
from .telemetry import child_of

log = logging.getLogger("flight_recorder")
_tasks: set[asyncio.Task] = set()
_sem = asyncio.Semaphore(2)  # never let judging starve real traffic
SCORE = re.compile(r'"?score"?\s*[:=]\s*([01](?:\.\d+)?)')
SYSTEM = ('You are a strict evaluator. Score FAITHFULNESS from 0 to 1: the share of claims in ANSWER that are '
          'supported by CONTEXT (1 = fully supported, 0 = unsupported). Reply with JSON only: {"score": <number>}')


def _use_llm() -> bool:
    return settings.judge_mode == "llm" or (settings.judge_mode == "auto" and not settings.is_mock)


async def _score(labels: Labels, question: str, answer: str, context: str) -> float:
    if not _use_llm():
        return round(0.05 if not context.strip() else support(answer, context), 3)
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"CONTEXT:\n{context or '(empty)'}\n\nQUESTION: {question}\n\nANSWER: {answer}"}]
    res = await chat(msgs, labels, kind="judge", model=settings.judge_model)
    m = SCORE.search(res.text)
    if not m:
        raise ValueError(f"unparseable judge reply: {res.text[:80]!r}")
    return max(0.0, min(1.0, float(m.group(1))))


async def _run(span_ctx: SpanContext, labels: Labels, question: str, answer: str, context: str) -> None:
    async with _sem:
        with child_of(span_ctx, "rag.judge") as span:  # same trace_id as the request
            span.set_attributes({**labels.span_attrs(), "judge.mode": "llm" if _use_llm() else "heuristic"})
            try:
                score = await _score(labels, question, answer, context)
            except Exception as exc:  # noqa: BLE001 - judging must never affect users
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                log.warning("judge failed: %s", exc)
                return
            span.set_attribute("judge.faithfulness", score)
            rec().judge(labels, score)  # recorded inside the span -> exemplar carries the trace id


def maybe_schedule(span_ctx: SpanContext, labels: Labels, question: str, answer: str, context: str) -> bool:
    if random.random() >= settings.judge_sample_rate:
        return False
    task = asyncio.create_task(_run(span_ctx, labels, question, answer, context))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True
