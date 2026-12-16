"""Self-diagnosing alerts: top offending label, probable cause, the 3 worst traces with links, and a suggested fix. Rule based, no LLM needed."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from .config import Cfg
from .lenses import LABELS, Finding, Lens, for_alert, judge
from .pb_runtime import SERVICE
from .prom import Prom, Tempo
from .registry import DASH, PLAYBOOKS
from .report import trace_link

HINTS = {"rate_limit": "the provider is throttling the primary model", "timeout": "calls to the provider are timing out",
         "server_error": "the provider is returning 5xx errors (check its status page)", "auth": "the API key is wrong or expired",
         "bad_request": "the request itself is rejected (model name or parameters)", "connection": "the provider cannot be reached"}


def pick(F: dict[str, list[Finding]], key: str) -> Finding | None:
    items = [f for f in F.get(key, []) if f.dominant]
    return max(items, key=lambda f: f.strength) if items else None


def cause(name: str, F: dict[str, list[Finding]], top: Finding | None, empty_rate: float | None = None) -> str:
    where = f" It is concentrated in {top.label}={top.value}." if top else " No single model, prompt version, feature or user stands out, so look at the provider or infrastructure."
    if name == "Error rate spike":
        et = pick(F, "errors by type")
        return (f"Errors are mostly '{et.value}' ({et.strength:.0%}): {HINTS.get(et.value, 'see the error type')}." if et else "Errors have no dominant type.") + where
    if name == "p95 latency high":
        st = pick(F, "slowest stage p95 (s)")
        return (f"The slowest pipeline stage is '{st.value}' (p95 {st.number:.1f}s)." if st else "No stage timings available.") + where
    if name in ("Budget burn rate", "Token usage per request jumped"):
        tok, waste = pick(F, "tokens per request"), pick(F, "wasted spend")
        bits = [f"{tok.label}={tok.value} uses {tok.number:.0f} tokens per request, {tok.ratio:.1f}x the next one" if tok else "", f"wasted spend is mostly '{waste.value}' ({waste.strength:.0%})" if waste and waste.strength >= 0.4 else ""]
        text = "; ".join(b for b in bits if b)
        return (text[0].upper() + text[1:] + ".") if text else "Spend is growing evenly." + where
    if name.startswith("Answer quality drop"):
        low, ung = pick(F, "faithfulness"), pick(F, "ungrounded answers")
        return " ".join([f"Answers for {low.label}={low.value} are the least faithful ({low.number:.2f})." if low else "", f"Ungrounded answers (empty retrieval) come mostly from {ung.label}={ung.value}." if ung else "",
                         f"Retrieval found nothing relevant for {empty_rate:.0%} of requests." if empty_rate is not None and empty_rate >= 0.1 else "",
                         "Retrieval is probably returning nothing relevant or a prompt change is encouraging unsupported claims." if not low and not ung and not (empty_rate or 0) >= 0.1 else ""]).strip()
    if name.startswith("Prompt injection"):
        pat = pick(F, "injections by pattern")
        return (f"The pattern '{pat.value}' ({pat.strength:.0%}) is getting through the guard." if pat else "Injection attempts are passing the guard.") + where
    return "No rule-based explanation exists for this alert." + where


async def run(prom: Prom, tempo: Tempo | None, cfg: Cfg, labels: dict[str, str], annotations: dict[str, str], at: float | None = None) -> dict[str, Any]:
    name, sev = labels.get("alertname", "alert"), labels.get("severity", "")
    pb = PLAYBOOKS.get(labels.get("playbook", ""))
    lenses: list[Lens] = for_alert(name, cfg.diagnosis_window)
    results = await asyncio.gather(*(prom.vec(lens.expr, at) for lens in lenses))
    F: dict[str, list[Finding]] = {}
    for lens, rows in zip(lenses, results):
        if (f := judge(lens, [(m.get(lens.label, ""), v) for m, v in rows])):
            F.setdefault(f.key, []).append(f)
    contenders = [f for fs in F.values() for f in fs if f.label in LABELS and f.dominant]
    top = max(contenders, key=lambda f: f.strength) if contenders else None
    extras = [f.detail for fs in F.values() for f in fs if f.label not in LABELS and f.dominant][:3]
    others = [f.detail for f in sorted(contenders, key=lambda f: -f.strength) if f is not top][:2]
    empty_rate = await prom.val(f"sum(rate(llm_retrieval_empty_total[{cfg.diagnosis_window}])) / sum(rate(llm_requests_total[{cfg.diagnosis_window}]))", at) if name.startswith("Answer quality") else None
    query = pb.trace_query if pb else f'{{ {SERVICE} && name = "rag.ask" }}'
    if top:
        query = query[:query.rindex("}")].rstrip() + f' && span.{top.label} = "{top.value}" }}'
    traces = sorted(await tempo.search(query, 20), key=lambda t: -float(t.get("durationMs", 0)))[:3] if tempo else []
    when = time.strftime("%H:%M:%S UTC", time.gmtime(at or time.time()))
    lines = [f"{name}{f' ({sev})' if sev else ''} at {when}",
             f"Top offender: {top.detail}" if top else "Top offender: none (no single model, prompt version, feature or user dominates)"]
    if extras or others:
        lines.append("Also: " + "; ".join(extras + others))
    lines += [f"Probable cause: {cause(name, F, top, empty_rate)}", "Worst traces:"]
    lines += [f"  {i}. {t.get('rootTraceName', 'trace')} {t.get('durationMs', '?')}ms {trace_link(cfg, t['traceID'])}" for i, t in enumerate(traces, 1)] or [f"  (none returned; run in Explore > FR Tempo: {query})"]
    lines.append(f"Dashboard: {cfg.grafana_public_url}/d/{DASH.get(pb.name, 'fr-overview') if pb else 'fr-overview'}")
    lines.append(f"Suggested fix: {annotations.get('suggested_fix') or (', '.join(pb.config_keys) if pb else 'inspect the traces above')}")
    lines.append(f"Auto-repair: playbook '{pb.name}' ({cfg.mode})" if pb else "Auto-repair: none (no playbook for this alert)")
    return {"text": "\n".join(lines), "top": top.__dict__ if top else None, "traces": traces, "query": query,
            "findings": {k: [f.__dict__ for f in v] for k, v in F.items()}}
