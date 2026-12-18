"""Playbooks for runtime faults: provider errors, latency, prompt injection."""
from __future__ import annotations

from .prom import Prom
from .types import Action, Diagnosis, Playbook

SERVICE = 'resource.service.name = "llm-flight-recorder"'
ROUTABLE = {"rate_limit", "timeout", "server_error", "connection"}


async def diag_errors(p: Prom) -> Diagnosis:
    et, v, total = await p.top('sum by (error_type)(rate(llm_requests_total{status="error"}[2m]))', "error_type")
    if et is None:
        return Diagnosis("error rate is elevated but no error_type series was found", offenders={})
    fallback_errors = await p.val('sum(rate(llm_call_duration_seconds_count{model=~"grok.*",status="error"}[2m]))') or 0.0
    return Diagnosis(f"top error type is '{et}' ({v / total * 100:.0f}% of errors)",
                     {"error_per_s": round(total, 3), "fallback_error_per_s": fallback_errors}, {"error_type": et})


def plan_errors(d: Diagnosis) -> list[Action]:
    # If Grok is failing too (for example the outage scenario), rerouting cannot heal it.
    # The engine records an escalation instead of falsely claiming recovery.
    if d.facts.get("fallback_error_per_s", 0) > 0:
        return []
    if d.offenders.get("error_type") in ROUTABLE:
        return [Action("force_fallback", True, "provider errors on the primary model: route traffic to the fallback model"),
                Action("retry_backoff_s", 1.0, "back off harder between retries")]
    return []


async def verify_errors(p: Prom, d: Diagnosis, w: int) -> bool | None:
    rate = await p.val(f'100 * (sum(rate(llm_requests_total{{status="error"}}[{w}s])) or vector(0)) / sum(rate(llm_requests_total[{w}s]))')
    return None if rate is None else rate < 5


async def diag_latency(p: Prom) -> Diagnosis:
    rows = await p.vec("histogram_quantile(0.95, sum by (le, stage)(rate(rag_stage_duration_seconds_bucket[2m])))")
    rows = [(m.get("stage", "?"), v) for m, v in rows]
    if not rows:
        return Diagnosis("latency is high but no stage timings are available")
    stage, v = max(rows, key=lambda r: r[1])
    calls = await p.val('sum(rate(llm_call_duration_seconds_count{kind!="judge"}[2m])) / sum(rate(llm_requests_total{status="ok"}[2m]))') or 1.0
    why = f"slowest stage is '{stage}' (p95 {v:.1f}s)"
    if calls > 2:  # many LLM calls per request = a loop, not a slow provider
        why = f"each request makes {calls:.1f} LLM calls (a runaway loop), so '{stage}' is slow (p95 {v:.1f}s)"
    return Diagnosis(why, {"p95_s": round(v, 2), "llm_calls_per_request": round(calls, 1)}, {"stage": stage})


def plan_latency(d: Diagnosis) -> list[Action]:
    if d.facts.get("llm_calls_per_request", 1) > 2:
        return [Action("max_loop_iterations", 2, "the slowness comes from a multi-call loop: cap its iterations")]
    if d.offenders.get("stage") == "generation":
        return [Action("force_fallback", True, "generation is the slow stage: route to the faster fallback model")]
    return []


async def verify_latency(p: Prom, d: Diagnosis, w: int) -> bool | None:
    v = await p.val(f"histogram_quantile(0.95, sum by (le)(rate(llm_request_duration_seconds_bucket[{w}s])))")
    return None if v is None else v < 5


async def diag_security(p: Prom) -> Diagnosis:
    pat, _, _ = await p.top('sum by (pattern)(rate(llm_prompt_injection_total{status=~"blocked|passed"}[2m]))', "pattern")
    user, uv, utotal = await p.top('sum by (user_id)(rate(llm_prompt_injection_total{status=~"blocked|passed"}[2m]))', "user_id")
    off = {"pattern": pat or "unknown"}
    share = uv / utotal if utotal else 0
    if user and share > 0.6:
        off["user_id"] = user
    return Diagnosis(f"prompt-injection pattern '{pat}' was detected" + (f", mostly from user '{user}'" if "user_id" in off else ""),
                     {"top_user_share": round(share, 2)}, off)


def plan_security(d: Diagnosis) -> list[Action]:
    acts = [Action("guard_mode", "block", "switch the injection guard from flag to block")]
    if "user_id" in d.offenders:
        acts.append(Action("throttle_users", d.offenders["user_id"], "one user is the source of most attempts"))
    return acts


async def verify_security(p: Prom, d: Diagnosis, w: int) -> bool | None:
    v = await p.val(f'sum(rate(llm_prompt_injection_total{{status="passed"}}[{w}s])) or vector(0)')
    return None if v is None else v < 0.001


ERRORS = Playbook("errors", "Error spike", diag_errors, plan_errors, verify_errors,
                  '{ ' + SERVICE + ' && name = "rag.ask" && status = error }',
                  "span rag.generation: event 'llm.attempt_failed' (error.type, model) and attribute llm.attempts",
                  ["OPENAI_API_KEY", "GROK_API_KEY", "OPENAI_MODEL", "GROK_MODEL"],
                  "the error type is not a transient provider fault (auth, bad request or unknown), so rerouting cannot help")
LATENCY = Playbook("latency", "Latency high", diag_latency, plan_latency, verify_latency,
                   '{ ' + SERVICE + ' && name = "rag.ask" && duration > 5s }',
                   "the slowest rag.<stage> span; for generation also llm.attempts and llm.model_used",
                   ["OPENAI_MODEL", "GROK_MODEL", "LLM_TIMEOUT_S", "TOP_K", "EMBEDDINGS"],
                   "the slow stage is not the model call (retrieval or prompt build), which needs an index or infrastructure fix")
SECURITY = Playbook("security", "Prompt injection", diag_security, plan_security, verify_security,
                    '{ ' + SERVICE + ' && name = "rag.ask" && span.security.action = "blocked" }',
                    "root span rag.ask: attributes security.injection_pattern and security.action",
                    ["GUARD_MODE", "app/guard.py PATTERNS"], "no safe automatic action exists")
