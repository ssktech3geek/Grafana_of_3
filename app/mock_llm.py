"""Offline stand-in for an LLM so the whole stack demos with zero API keys."""
from __future__ import annotations

import asyncio
import json
import os
import random
import re

from . import guard
from .pricing import estimate_tokens

STOP = set("a an the is are was were to of in on for and or with what how do does can i my me you your it this that "
           "be at by from when where which who will should would there their about if as not".split())
VERBOSE_TAIL = ("In summary, please remember the key rules above. For example, check the official notice board and the portal for the latest dates. "
                "Exceptions may apply in special cases, so contact the relevant office if your situation is unusual, and keep every receipt and acknowledgement safe.")
HALLUCINATION = (
    "According to the latest circular from the central administration office, students must submit a signed "
    "request together with a government photo ID and a nominal convenience fee. Processing normally takes "
    "around two weeks, and the decision is communicated by the registrar via a notice on the portal."
)


# Latency model per mock model: median = base + per_token * output_tokens, times a log-normal factor, with rare long-tail outliers.
# Override with MOCK_LATENCY='{"mock-llm": {"base": 1.0, "sigma": 0.45}}'; set MOCK_SEED for a repeatable sequence.
LATENCY = {"mock-llm": {"base": 0.92, "per_token": 0.004, "sigma": 0.48, "outlier_p": 0.02, "outlier_x": [2.0, 3.5]},
           "mock-llm-lite": {"base": 0.5, "per_token": 0.002, "sigma": 0.40, "outlier_p": 0.01, "outlier_x": [2.0, 3.0]}}
try:
    for _m, _v in json.loads(os.getenv("MOCK_LATENCY", "{}")).items():
        LATENCY[_m] = {**LATENCY.get(_m, LATENCY["mock-llm"]), **_v}
except (ValueError, AttributeError):
    pass
_rng = random.Random(int(os.environ["MOCK_SEED"])) if os.getenv("MOCK_SEED", "").isdigit() else random.Random()


def latency_s(model: str, tin: int, tout: int) -> float:
    p = {**LATENCY["mock-llm"], **LATENCY.get(model, {})}
    x = (p["base"] + p["per_token"] * tout + 0.00002 * tin) * _rng.lognormvariate(0, p["sigma"])
    if _rng.random() < p["outlier_p"]:
        x *= _rng.uniform(*p["outlier_x"])
    return max(0.05, x)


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
    verbose = "verbose" in messages[0]["content"].lower()
    if "no relevant context" in context or not ranked or not (q & words(ranked[0])):
        text = HALLUCINATION  # simulates a model answering without grounding
    elif verbose:  # the bad prompt rollout: long, repetitive answers
        text = " ".join(ranked[:8]) + " " + VERBOSE_TAIL + " " + VERBOSE_TAIL.replace("In summary", "To repeat") + " " + VERBOSE_TAIL.replace("In summary", "Finally")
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
    await asyncio.sleep(latency_s(model, tin, tout))
    return text, tin, tout


async def mock_stream(messages: list[dict[str, str]], max_tokens: int, model: str = "mock-llm"):
    """Yields text chunks; the first chunk arrives after a TTFT of about a third of the total latency."""
    text = _answer(messages)
    tin = estimate_tokens(" ".join(m["content"] for m in messages))
    total = latency_s(model, tin, estimate_tokens(text))
    ttft = max(0.1, total * 0.3)
    await asyncio.sleep(ttft)
    toks = text.split(" ")[: max_tokens]
    per = min(0.2, (total - ttft) / max(1, len(toks)))
    for w in toks:
        await asyncio.sleep(per)
        yield w + " "
