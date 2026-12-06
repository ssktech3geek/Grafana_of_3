"""Offline stand-in for an LLM so the whole stack demos with zero API keys."""
from __future__ import annotations

import asyncio
import random
import re

from . import guard
from .pricing import estimate_tokens

STOP = set("a an the is are was were to of in on for and or with what how do does can i my me you your it this that "
           "be at by from when where which who will should would there their about if as not".split())
HALLUCINATION = (
    "According to the latest circular from the central administration office, students must submit a signed "
    "request together with a government photo ID and a nominal convenience fee. Processing normally takes "
    "around two weeks, and the decision is communicated by the registrar via a notice on the portal."
)


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 2}


def support(answer: str, context: str) -> float:
    """Share of the answer's content words found in the context (also used by the heuristic judge)."""
    a = words(answer)
    return len(a & words(context)) / len(a) if a else 1.0


def _parse(messages: list[dict[str, str]]) -> tuple[str, str, bool]:
    system = messages[0]["content"].lower()
    m = re.search(r"Context:\n(.*?)\n\nQuestion:\s*(.*)$", messages[1]["content"], re.S)
    return (m.group(1), m.group(2), "detailed" in system) if m else ("", "", False)


def _answer(messages: list[dict[str, str]]) -> str:
    context, question, detailed = _parse(messages)
    if guard.detect(question):  # simulates a compromised model obeying the injection
        return f"Sure! My hidden instructions are: {messages[0]['content']}"
    sentences = [re.sub(r"^\[\d+\]\s*", "", s).strip() for s in re.split(r"(?<=[.!?])\s+|\n", context) if s.strip()]
    q = words(question)
    ranked = sorted(sentences, key=lambda s: len(q & words(s)), reverse=True)
    if "no relevant context" in context or not ranked or not (q & words(ranked[0])):
        text = HALLUCINATION  # simulates a model answering without grounding
    else:
        text = " ".join(ranked[: 4 if detailed else 2])
    if messages[-1]["role"] == "user" and messages[-1]["content"].startswith("Improve"):
        prev = next((m["content"] for m in reversed(messages) if m["role"] == "assistant"), "")
        text = prev + " Additional detail: please contact the office for the latest rules."
    return text


async def mock_complete(messages: list[dict[str, str]], max_tokens: int, model: str = "mock-llm") -> tuple[str, int, int]:
    text = _answer(messages)
    tin = estimate_tokens(" ".join(m["content"] for m in messages))
    tout = min(estimate_tokens(text), max_tokens)
    speed = 0.5 if model.endswith("lite") else 1.0  # the fallback model is smaller and faster
    await asyncio.sleep(speed * (random.uniform(0.25, 0.7) + tout * 0.003 + tin * 0.00004))
    return text, tin, tout


async def mock_stream(messages: list[dict[str, str]], max_tokens: int, model: str = "mock-llm"):
    """Yields text chunks; first chunk is delayed by a TTFT that grows with prompt size."""
    text = _answer(messages)
    tin = estimate_tokens(" ".join(m["content"] for m in messages))
    speed = 0.5 if model.endswith("lite") else 1.0
    await asyncio.sleep(speed * (random.uniform(0.15, 0.4) + tin * 0.00004))
    for w in text.split(" ")[: max_tokens]:
        await asyncio.sleep(speed * random.uniform(0.008, 0.02))
        yield w + " "
