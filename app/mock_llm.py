"""Offline stand-in for an LLM so the whole stack demos with zero API keys."""
from __future__ import annotations

import asyncio
import random
import re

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


async def mock_complete(messages: list[dict[str, str]], max_tokens: int) -> tuple[str, int, int]:
    context, question, detailed = _parse(messages)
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
    tin = estimate_tokens(" ".join(m["content"] for m in messages))
    tout = min(estimate_tokens(text), max_tokens)
    await asyncio.sleep(random.uniform(0.25, 0.7) + tout * 0.003 + tin * 0.00004)
    return text, tin, tout
