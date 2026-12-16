"""Shared RAG preparation: guard -> retrieval -> prompt build. Also builds the response payload."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from . import chaos, guard
from . import overrides as ov
from .config import settings
from .llm import LLMResult
from .metrics import Labels, rec
from .prompts import build_messages
from .retrieval import Doc, retriever
from .telemetry import safe_text, stage

ABSTAIN = "I couldn't find this in the college FAQ, so I won't guess. Please contact the helpdesk office."


@dataclass
class Prepared:
    messages: list[dict[str, str]]
    good: list[Doc]
    top: float
    abstain: bool

    @property
    def bad_retrieval(self) -> bool:
        """Empty or low-similarity retrieval: an answer produced now is counted as wasted spend."""
        return not self.good or self.top < settings.low_similarity

    @property
    def context(self) -> str:
        return "\n".join(d.text for d in self.good)


def _cap(passages: list[str]) -> list[str]:
    limit = ov.get("max_context_chars", settings.max_context_chars)
    if not limit:
        return passages
    out: list[str] = []
    used = 0
    for p in passages:
        if used >= limit:
            break
        out.append(p[: limit - used])
        used += len(out[-1])
    return out


async def _retrieve(question: str, labels: Labels, chaos_mode: str | None) -> tuple[list[Doc], float]:
    with stage("retrieval", labels) as sp:
        query = chaos.GARBAGE_QUERY if chaos_mode == "bad_retrieval" else question
        k = ov.get("top_k", settings.top_k)
        hits = await asyncio.to_thread(retriever().search, query, k)
        good = [h for h in hits if h.similarity >= settings.min_similarity]
        top = hits[0].similarity if hits else 0.0
        sp.set_attributes({"rag.top_k": k, "rag.similarities": [round(h.similarity, 3) for h in hits],
                           "rag.top_similarity": round(top, 3), "rag.retrieved_ids": [h.id for h in good],
                           "rag.empty_retrieval": not good, "rag.query": safe_text(query)})
        rec().retrieval(labels, top, not good)
    return good, top


async def prepare(question: str, labels: Labels, chaos_mode: str | None, root) -> Prepared:
    pattern = guard.detect(question)
    if pattern:
        action = "blocked" if ov.get("guard_mode", settings.guard_mode) == "block" else "passed"
        rec().injection_seen(labels, pattern, action)
        root.set_attributes({"security.injection_pattern": pattern, "security.action": action})
        if action == "blocked":
            raise guard.Blocked(pattern)
    good, top = await _retrieve(question, labels, chaos_mode)
    abstain = not good and ov.get("strict_grounding", settings.strict_grounding)
    if not good and not abstain:
        rec().ungrounded_answer(labels)  # the model will answer with no supporting context
    passages = [h.text for h in good]
    with stage("prompt_build", labels) as sp:
        if chaos_mode == "huge_prompt":
            passages.append(chaos.huge_filler())
        passages = _cap(passages)
        messages = build_messages(labels.prompt_version, question, passages)
        chars = sum(len(m["content"]) for m in messages)
        sp.set_attributes({"prompt.version": labels.prompt_version, "prompt.chars": chars,
                           "prompt.est_tokens": chars // 4, "prompt.preview": safe_text(messages[-1]["content"]),
                           "rag.abstained": abstain})
    return Prepared(messages, good, top, abstain)


def build_payload(prep: Prepared, results: list[LLMResult], answer: str) -> dict:
    return {
        "answer": answer,
        "abstained": prep.abstain,
        "sources": [{"id": h.id, "title": h.title, "similarity": round(h.similarity, 3)} for h in prep.good],
        "retrieval": {"top_similarity": round(prep.top, 3), "empty": not prep.good},
        "usage": {"calls": len(results), "input_tokens": sum(r.input_tokens for r in results),
                  "output_tokens": sum(r.output_tokens for r in results),
                  "cost_usd": round(sum(r.cost_usd for r in results), 8),
                  "retries": sum(r.attempts - 1 for r in results),
                  "model": results[0].model if results else ""},
    }
