"""Scenario-specific playbooks for routing, retrieval, prompt size, and loop containment."""
from __future__ import annotations

from .pb_runtime import SERVICE
from .prom import Prom
from .types import Action, Diagnosis, Playbook


async def diag_fallback(p: Prom) -> Diagnosis:
    rate = await p.val('sum(rate(llm_fallbacks_total{reason="rate_limit"}[2m]))') or 0.0
    return Diagnosis(f"OpenAI rate-limit fallback rate is {rate:.2f}/s", {"fallback_per_s": rate})


def plan_fallback(_: Diagnosis) -> list[Action]:
    return [Action("force_fallback", True, "avoid repeatedly hitting the rate-limited primary provider")]


async def verify_fallback(p: Prom, _: Diagnosis, w: int) -> bool | None:
    rate = await p.val(f'(sum(rate(llm_requests_total{{status="error"}}[{w}s])) or vector(0)) / sum(rate(llm_requests_total[{w}s]))')
    return None if rate is None else rate < 0.05


async def diag_grounding(p: Prom) -> Diagnosis:
    ratio = await p.val('(sum(rate(llm_retrieval_empty_total[2m])) or vector(0)) / sum(rate(llm_requests_total[2m]))') or 0.0
    return Diagnosis(f"empty retrieval rate is {ratio:.0%}", {"empty_ratio": ratio})


def plan_grounding(_: Diagnosis) -> list[Action]:
    return [Action("strict_grounding", True, "abstain instead of generating unsupported answers when retrieval is empty")]


async def verify_grounding(p: Prom, _: Diagnosis, w: int) -> bool | None:
    calls = await p.val(f'sum(increase(llm_requests_total{{status="ok"}}[{w}s]))')
    if not calls:
        return None
    ratio = await p.val(f'(sum(rate(llm_ungrounded_answers_total[{w}s])) or vector(0)) / sum(rate(llm_requests_total{{status="ok"}}[{w}s]))')
    return None if ratio is None else ratio < 0.01


async def diag_prompt_size(p: Prom) -> Diagnosis:
    value = await p.val('histogram_quantile(0.95, sum by (le)(rate(llm_prompt_size_bucket[2m])))') or 0.0
    return Diagnosis(f"p95 prepared prompt size is {value:.0f} characters", {"p95_chars": value})


def plan_prompt_size(_: Diagnosis) -> list[Action]:
    return [Action("max_context_chars", 3000, "temporarily cap context size to reduce oversized prompts")]


async def verify_prompt_size(p: Prom, _: Diagnosis, w: int) -> bool | None:
    value = await p.val(f'histogram_quantile(0.95, sum by (le)(rate(llm_prompt_size_bucket[{w}s])))')
    return None if value is None else value < 5000


async def diag_loop(p: Prom) -> Diagnosis:
    ratio = await p.val('(sum(rate(llm_call_duration_seconds_count{kind="waste",status="ok"}[2m])) or vector(0)) / sum(rate(llm_requests_total[2m]))') or 0.0
    return Diagnosis(f"waste generation calls per request is {ratio:.2f}", {"waste_per_request": ratio})


def plan_loop(_: Diagnosis) -> list[Action]:
    return [Action("max_loop_iterations", 2, "cap repeated generation calls while the loop fault is investigated")]


async def verify_loop(p: Prom, _: Diagnosis, w: int) -> bool | None:
    ratio = await p.val(f'(sum(rate(llm_call_duration_seconds_count{{kind="waste",status="ok"}}[{w}s])) or vector(0)) / sum(rate(llm_requests_total[{w}s]))')
    return None if ratio is None else ratio <= 1.1


FALLBACK = Playbook("fallback", "Primary rate limit", diag_fallback, plan_fallback, verify_fallback,
                    '{ ' + SERVICE + ' && name = "rag.generation" && event = "llm.fallback" }',
                    'rag.generation event llm.fallback and attributes llm.model_used / llm.attempts',
                    ["OPENAI_API_KEY", "GROK_API_KEY", "AUTO_FALLBACK"], "fallback traffic is failing too; escalate to a human")
GROUNDING = Playbook("grounding", "Empty retrieval", diag_grounding, plan_grounding, verify_grounding,
                     '{ ' + SERVICE + ' && name = "rag.retrieval" && span.rag.empty_retrieval = true }',
                     "rag.retrieval attributes rag.empty_retrieval and rag.top_similarity",
                     ["EMBEDDINGS", "MIN_SIMILARITY", "TOP_K", "retrieval index"],
                     "strict grounding contains unsupported answers, but retrieval/index quality needs a human fix",
                     root_cause_note="Strict grounding is a safety mitigation; repair the retrieval index or settings to restore evidence.")
PROMPT_SIZE = Playbook("prompt_size", "Oversized prompt", diag_prompt_size, plan_prompt_size, verify_prompt_size,
                       '{ ' + SERVICE + ' && name = "rag.prompt_build" && span.prompt.chars > 5000 }',
                       "rag.prompt_build attribute prompt.chars and prompt.est_tokens",
                       ["MAX_CONTEXT_CHARS", "TOP_K", "prompt template"], "the user-supplied prompt itself may exceed the safe size limit")
LOOP = Playbook("loop_guard", "Runaway generation loop", diag_loop, plan_loop, verify_loop,
                '{ ' + SERVICE + ' && name = "rag.generation" && span.rag.loop.iteration > 2 }',
                "rag.generation attribute rag.loop.iteration and llm.attempts",
                ["MAX_LOOP_ITERATIONS", "agent stop condition"], "the temporary iteration cap contains the loop; repair its stop condition")
