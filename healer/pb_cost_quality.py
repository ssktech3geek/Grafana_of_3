"""Playbooks for cost (budget burn, token jump) and answer quality."""
from __future__ import annotations

from .prom import Prom
from .types import Action, Diagnosis, Playbook, pct
from .pb_runtime import SERVICE

BASE_TOK = 'sum(increase(llm_tokens_total{kind!="judge"}[15m] offset 5m)) / sum(increase(llm_requests_total{status="ok"}[15m] offset 5m))'
BASE_BURN = 'sum(increase(llm_cost_dollars_total[15m] offset 5m)) * 4'


async def diag_cost(p: Prom) -> Diagnosis:
    waste = await p.val('sum(rate(llm_cost_dollars_total{kind="waste"}[2m])) / sum(rate(llm_cost_dollars_total[2m]))') or 0.0
    avg_in = await p.val('sum(rate(llm_tokens_total{kind!="judge",type="input"}[2m])) / sum(rate(llm_call_duration_seconds_count{kind!="judge",status="ok"}[2m]))') or 0.0
    burn = await p.val("sum(rate(llm_cost_dollars_total[2m])) * 3600") or 0.0
    user, uv, utotal = await p.top("sum by (user_id)(rate(llm_cost_dollars_total[2m]))", "user_id")
    share = uv / utotal if utotal else 0.0
    off = {"user_id": user} if user and share > 0.5 else {}
    facts = {"waste_share": round(waste, 2), "avg_input_tokens_per_call": round(avg_in), "burn_usd_per_h": round(burn, 3)}
    if waste > 0.4:
        why = f"{pct(waste)} of spend is waste (retries, failed calls, runaway loop iterations)"
    elif avg_in > 1500:
        why = f"prompts are huge: {avg_in:.0f} input tokens per call"
    else:
        why = f"spend is volume driven (${burn:.2f}/h)" + (f", {pct(share)} from user '{user}'" if off else "")
    return Diagnosis(why, facts, off, baseline=await p.val(BASE_TOK))


def plan_cost(d: Diagnosis) -> list[Action]:
    f = d.facts
    if f["waste_share"] > 0.4:
        return [Action("max_loop_iterations", 2, "cap the generation loop that is burning waste")]
    if f["avg_input_tokens_per_call"] > 1500:
        return [Action("max_context_chars", 3000, "cap the context that bloats prompts"), Action("top_k", 2, "retrieve fewer passages")]
    acts = [Action("force_fallback", True, "route to the cheaper fallback model")]
    if "user_id" in d.offenders:
        acts.append(Action("throttle_users", d.offenders["user_id"], "top spender drives most of the cost"))
    return acts


async def verify_cost(p: Prom, d: Diagnosis, w: int) -> bool | None:
    burn = await p.val(f"sum(rate(llm_cost_dollars_total[{w}s])) * 3600")
    if burn is None:
        return None
    budget = await p.val("max(llm_budget_daily_dollars)") or 5.0
    base = await p.val(BASE_BURN) or 0.0
    ok = burn < max(2 * budget / 24, 1.6 * base)
    tok = await p.val(f'sum(increase(llm_tokens_total{{kind!="judge"}}[{w}s])) / sum(increase(llm_requests_total{{status="ok"}}[{w}s]))')
    if tok is not None and d.baseline:
        ok = ok and tok < 1.6 * d.baseline
    return ok


async def diag_quality(p: Prom) -> Diagnosis:
    ung = await p.val('sum(rate(llm_ungrounded_answers_total[2m])) / sum(rate(llm_requests_total{status="ok"}[2m]))') or 0.0
    rows = await p.vec("sum by (prompt_version)(rate(llm_judge_faithfulness_sum[5m])) / sum by (prompt_version)(rate(llm_judge_faithfulness_count[5m]))")
    by_v = {m.get("prompt_version", "?"): v for m, v in rows}
    off: dict[str, str] = {}
    if len(by_v) >= 2 and max(by_v.values()) - min(by_v.values()) > 0.2:
        off["prompt_version"] = max(by_v, key=by_v.get)  # the version to pin
    why = f"{pct(ung)} of answers were generated with NO supporting context (empty retrieval)"
    if off:
        why += f"; prompt_version '{off['prompt_version']}' scores clearly better than the others"
    return Diagnosis(why, {"ungrounded_rate": round(ung, 3), "faithfulness_by_version": {k: round(v, 2) for k, v in by_v.items()}}, off)


def plan_quality(d: Diagnosis) -> list[Action]:
    acts = []
    if d.facts["ungrounded_rate"] > 0.05:
        acts.append(Action("strict_grounding", True, "answer 'I don't know' instead of guessing when nothing relevant is retrieved"))
    if "prompt_version" in d.offenders:
        acts.append(Action("prompt_version_pin", d.offenders["prompt_version"], "roll back to the better scoring prompt version"))
    return acts


async def verify_quality(p: Prom, d: Diagnosis, w: int) -> bool | None:
    ok_calls = await p.val(f'sum(increase(llm_requests_total{{status="ok"}}[{w}s]))')
    if not ok_calls:
        return None
    v = await p.val(f'sum(rate(llm_ungrounded_answers_total[{w}s])) / sum(rate(llm_requests_total{{status="ok"}}[{w}s]))')
    return (v or 0.0) < 0.01


COST = Playbook("cost_guard", "Cost / token spike", diag_cost, plan_cost, verify_cost,
                '{ ' + SERVICE + ' && name = "rag.generation" && span.rag.loop.iteration > 2 }',
                "rag.generation spans (attribute rag.loop.iteration) and rag.prompt_build (prompt.est_tokens)",
                ["MAX_LOOP_ITERATIONS", "MAX_CONTEXT_CHARS", "TOP_K", "BUDGET_DAILY_USD", "LLM_FALLBACK_MODEL"],
                "no safe automatic action exists")
QUALITY = Playbook("quality", "Answer quality drop", diag_quality, plan_quality, verify_quality,
                   '{ ' + SERVICE + ' && name = "rag.retrieval" && span.rag.empty_retrieval = true }',
                   "span rag.retrieval: rag.similarities, rag.top_similarity, rag.empty_retrieval; then rag.judge: judge.faithfulness",
                   ["data ingestion / re-index", "EMBEDDINGS", "MIN_SIMILARITY", "TOP_K", "PROMPT_VERSION"],
                   "answers are not ungrounded, so the drop comes from the model or prompt and needs a human review",
                   lag_s=330, root_cause_note="Retrieval is returning nothing relevant. The system now abstains instead of guessing (mitigation only): "
                                   "the index, embeddings or similarity threshold still need a human fix.")
