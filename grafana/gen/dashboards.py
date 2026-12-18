"""The five provisioned dashboards: Overview, Cost, Quality, Traces, Self-Healing."""
from __future__ import annotations

from .common import F, SVC, Ids, panel, trace_table, write

REQ = f"llm_requests_total{{{F}}}"
COST = f"llm_cost_dollars_total{{{F}}}"
UP = f'llm_feedback_total{{{F},rating="up"}}'
HOURS_LEFT = "(max(llm_budget_daily_dollars) - sum(increase(llm_cost_dollars_total[24h]))) / (sum(rate(llm_cost_dollars_total[10m])) * 3600)"


def hq(q: float, metric: str, by: str = "", extra: str = "") -> str:
    return f"histogram_quantile({q}, sum by (le{by})(rate({metric}_bucket{{{F}{extra}}}[5m])))"


def overview() -> None:
    n, g = Ids(), []
    p = lambda *a, **k: g.append(panel(n(), *a, **k))  # noqa: E731
    p("Requests / min", "stat", 0, 0, 4, 4, [f"sum(rate({REQ}[5m]))*60"], decimals=1)
    p("Error rate", "stat", 4, 0, 4, 4, [f'100*(sum(rate(llm_requests_total{{{F},status="error"}}[5m])) or vector(0))/sum(rate({REQ}[5m]))'],
      "percent", decimals=1, thresholds=[(None, "green"), (5, "orange"), (20, "red")])
    p("p95 latency", "stat", 8, 0, 4, 4, [hq(0.95, "llm_request_duration_seconds")], "s", decimals=2, thresholds=[(None, "green"), (3, "orange"), (6, "red")])
    p("TTFT p95 (streaming)", "stat", 12, 0, 4, 4, [hq(0.95, "llm_ttft_seconds")], "s", decimals=2)
    p("Output tokens / sec", "stat", 16, 0, 4, 4, [f"sum(rate(llm_output_tokens_per_second_sum{{{F}}}[5m]))/sum(rate(llm_output_tokens_per_second_count{{{F}}}[5m]))"], decimals=0)
    p("Active healer overrides", "stat", 20, 0, 4, 4, ["max(llm_overrides_active) or vector(0)"], thresholds=[(None, "green"), (1, "purple")])
    p("Requests / min by status", "timeseries", 0, 4, 12, 8, [(f"sum by (status)(rate({REQ}[1m]))*60", "{{status}}")])
    p("Latency p50 / p95 / p99", "timeseries", 12, 4, 12, 8, [(hq(0.5, "llm_request_duration_seconds"), "p50"), (hq(0.95, "llm_request_duration_seconds"), "p95"), (hq(0.99, "llm_request_duration_seconds"), "p99")], "s")
    p("Tokens / min by type", "timeseries", 0, 12, 8, 8, [(f'sum by (type)(rate(llm_tokens_total{{{F},kind!="judge"}}[2m]))*60', "{{type}}")])
    p("RAG stage p95", "timeseries", 8, 12, 8, 8, [(hq(0.95, "rag_stage_duration_seconds", ",stage"), "{{stage}}")], "s")
    p("LLM call p95 by kind", "timeseries", 16, 12, 8, 8, [(hq(0.95, "llm_call_duration_seconds", ",kind", ',status="ok"'), "{{kind}}")], "s")
    p("Errors / min by type", "timeseries", 0, 20, 8, 8, [(f'sum by (error_type)(rate(llm_requests_total{{{F},status="error"}}[2m]))*60', "{{error_type}}")])
    p("Retries and fallbacks / min", "timeseries", 8, 20, 8, 8, [(f"sum by (error_type)(rate(llm_retries_total{{{F}}}[2m]))*60", "retry {{error_type}}"), (f"sum by (reason)(rate(llm_fallbacks_total{{{F}}}[2m]))*60", "fallback {{reason}}")])
    p("TTFT p50 / p95", "timeseries", 16, 20, 8, 8, [(hq(0.5, "llm_ttft_seconds"), "p50"), (hq(0.95, "llm_ttft_seconds"), "p95")], "s")
    write("fr-overview", "LLM Flight Recorder: Overview", g)


def cost() -> None:
    n, g = Ids(), []
    p = lambda *a, **k: g.append(panel(n(), *a, **k))  # noqa: E731
    p("Cost (selected range)", "stat", 0, 0, 5, 4, [f"sum(increase({COST}[$__range]))"], "currencyUSD", decimals=4)
    p("Cost per successful outcome", "stat", 5, 0, 5, 4, [f"sum(increase({COST}[$__range])) / sum(increase({UP}[$__range]))"], "currencyUSD", "Total cost (answers + judge + waste) / thumbs-up answers.", 5)
    p("Waste share (range)", "stat", 10, 0, 5, 4, [f'100*sum(increase(llm_cost_dollars_total{{{F},kind="waste"}}[$__range]))/sum(increase({COST}[$__range]))'], "percent", decimals=1)
    p("Burn rate now", "stat", 15, 0, 4, 4, [f"sum(rate({COST}[5m]))*3600"], "currencyUSD", decimals=3)
    p("Hours of daily budget left", "stat", 19, 0, 5, 4, [HOURS_LEFT], "h", decimals=1, thresholds=[(None, "red"), (4, "orange"), (12, "green")])
    p("Cost per hour by kind", "timeseries", 0, 4, 8, 8, [(f"sum by (kind)(rate({COST}[5m]))*3600", "{{kind}}")], "currencyUSD", "answer | waste (retries, failed calls, runaway loops) | judge")
    p("Cost per successful outcome (10m)", "timeseries", 8, 4, 8, 8, [f"sum(increase({COST}[10m])) / sum(increase({UP}[10m]))"], "currencyUSD")
    p("Waste share over time", "timeseries", 16, 4, 8, 8, [f'100*sum(rate(llm_cost_dollars_total{{{F},kind="waste"}}[5m]))/sum(rate({COST}[5m]))'], "percent")
    p("Hours of budget left (alert expression)", "timeseries", 0, 12, 8, 8, [HOURS_LEFT], "h", "Same expression the burn-rate alert uses; ignores the variables.")
    p("Cost per request by prompt_version", "timeseries", 8, 12, 8, 8, [(f"sum by (prompt_version)(rate({COST}[5m])) / sum by (prompt_version)(rate({REQ}[5m]))", "{{prompt_version}}")], "currencyUSD")
    p("Tokens per request by prompt_version", "timeseries", 16, 12, 8, 8, [(f'sum by (prompt_version)(rate(llm_tokens_total{{{F},kind!="judge"}}[5m])) / sum by (prompt_version)(rate(llm_requests_total{{{F},status="ok"}}[5m]))', "{{prompt_version}}")])
    p("Cost per hour by model", "timeseries", 0, 20, 12, 8, [(f"sum by (model)(rate({COST}[5m]))*3600", "{{model}}")], "currencyUSD", "Shows traffic moving to the fallback model after a healer action.")
    p("Top users by cost per hour", "timeseries", 12, 20, 12, 8, [(f"topk(5, sum by (user_id)(rate({COST}[5m]))*3600)", "{{user_id}}")], "currencyUSD")
    write("fr-cost", "LLM Flight Recorder: Cost", g)


def quality() -> None:
    n, g = Ids(), []
    p = lambda *a, **k: g.append(panel(n(), *a, **k))  # noqa: E731
    p("Avg faithfulness (judge)", "stat", 0, 0, 4, 4, [f"sum(rate(llm_judge_faithfulness_sum{{{F}}}[15m]))/sum(rate(llm_judge_faithfulness_count{{{F}}}[15m]))"], decimals=2, thresholds=[(None, "red"), (0.6, "orange"), (0.8, "green")])
    p("Thumbs-up rate", "stat", 4, 0, 4, 4, [f"sum(rate({UP}[15m])) / sum(rate(llm_feedback_total{{{F}}}[15m]))"], "percentunit", decimals=0)
    p("Empty-retrieval rate", "stat", 8, 0, 4, 4, [f"100*(sum(rate(llm_retrieval_empty_total{{{F}}}[5m])) or vector(0))/sum(rate({REQ}[5m]))"], "percent", decimals=0)
    p("Ungrounded answer rate", "stat", 12, 0, 4, 4, [f'100*(sum(rate(llm_ungrounded_answers_total{{{F}}}[5m])) or vector(0))/sum(rate(llm_requests_total{{{F},status="ok"}}[5m]))'], "percent", decimals=0)
    p("Injections passed / min", "stat", 16, 0, 4, 4, ['sum(rate(llm_prompt_injection_total{status="passed"}[2m]))*60 or vector(0)'], decimals=1, thresholds=[(None, "green"), (3, "red")])
    p("Injections blocked / min", "stat", 20, 0, 4, 4, ['sum(rate(llm_prompt_injection_total{status="blocked"}[2m]))*60 or vector(0)'], decimals=1)
    p("Faithfulness by prompt_version", "timeseries", 0, 4, 8, 8, [(f"sum by (prompt_version)(rate(llm_judge_faithfulness_sum{{{F}}}[10m]))/sum by (prompt_version)(rate(llm_judge_faithfulness_count{{{F}}}[10m]))", "{{prompt_version}}")])
    p("Thumbs-up rate by prompt_version", "timeseries", 8, 4, 8, 8, [(f"sum by (prompt_version)(rate({UP}[10m])) / sum by (prompt_version)(rate(llm_feedback_total{{{F}}}[10m]))", "{{prompt_version}}")], "percentunit")
    p("p95 latency by prompt_version", "timeseries", 16, 4, 8, 8, [(hq(0.95, "llm_request_duration_seconds", ",prompt_version"), "{{prompt_version}}")], "s")
    p("Avg top-1 similarity", "timeseries", 0, 12, 8, 8, [f"sum(rate(llm_retrieval_top_similarity_sum{{{F}}}[5m]))/sum(rate(llm_retrieval_top_similarity_count{{{F}}}[5m]))"])
    p("Empty retrieval and ungrounded answers / min", "timeseries", 8, 12, 8, 8, [(f"sum(rate(llm_retrieval_empty_total{{{F}}}[2m]))*60", "empty retrieval"), (f"sum(rate(llm_ungrounded_answers_total{{{F}}}[2m]))*60", "ungrounded answers")])
    p("Prompt injections / min by pattern and status", "timeseries", 16, 12, 8, 8, [("sum by (pattern, status)(rate(llm_prompt_injection_total[2m]))*60", "{{pattern}} ({{status}})")])
    p("Judged answers / min", "timeseries", 0, 20, 8, 8, [f"sum(rate(llm_judge_faithfulness_count{{{F}}}[5m]))*60"], desc="~20% of answers are sampled by the judge.")
    write("fr-quality", "LLM Flight Recorder: Quality and Safety", g)


def traces() -> None:
    q = lambda extra: "{ " + SVC + extra + " }"  # noqa: E731
    items = [("Recent requests", q(' && name = "rag.ask"')), ("Failed requests", q(' && name = "rag.ask" && status = error')),
             ("Slow requests (>3s)", q(' && name = "rag.ask" && duration > 3s')), ("Low faithfulness (judge < 0.5)", q(' && name = "rag.judge" && span.judge.faithfulness < 0.5')),
             ("Runaway loops (iteration > 2)", q(' && name = "rag.generation" && span.rag.loop.iteration > 2')), ("Empty retrieval", q(' && name = "rag.retrieval" && span.rag.empty_retrieval = true')),
             ("Injection blocked", q(' && name = "rag.ask" && span.security.action = "blocked"')), ("Injection passed", q(' && name = "rag.ask" && span.security.action = "passed"')),
             ("Healer-fallback calls", q(' && name = "rag.generation" && span.llm.model_used =~ ".*lite.*"'))]
    g = [trace_table(i + 1, t, (i % 2) * 12, (i // 2) * 8, expr) for i, (t, expr) in enumerate(items)]
    write("fr-traces", "LLM Flight Recorder: Traces", g, variables=False, refresh="30s")


def healing() -> None:
    n, g = Ids(), []
    p = lambda *a, **k: g.append(panel(n(), *a, **k))  # noqa: E731
    p("Healed", "stat", 0, 0, 4, 4, ['sum(increase(healer_incidents_total{result="healed"}[$__range])) or vector(0)'], thresholds=[(None, "green")])
    p("Mitigated", "stat", 4, 0, 4, 4, ['sum(increase(healer_incidents_total{result="mitigated"}[$__range])) or vector(0)'], thresholds=[(None, "blue")])
    p("Escalated to a human", "stat", 8, 0, 4, 4, ['sum(increase(healer_incidents_total{result="escalated"}[$__range])) or vector(0)'], thresholds=[(None, "red")])
    p("Active incidents", "stat", 12, 0, 4, 4, ["max(healer_active_incidents) or vector(0)"])
    p("Avg time to recover", "stat", 16, 0, 4, 4, ["sum(increase(healer_time_to_recover_seconds_sum[$__range])) / sum(increase(healer_time_to_recover_seconds_count[$__range]))"], "s", decimals=0)
    p("Overrides applied", "stat", 20, 0, 4, 4, ['sum(increase(healer_actions_total{outcome="applied"}[$__range])) or vector(0)'])
    p("Incidents by playbook and result", "timeseries", 0, 4, 12, 8, [("sum by (playbook, result)(increase(healer_incidents_total[5m]))", "{{playbook}}: {{result}}")])
    p("Actions by outcome", "timeseries", 12, 4, 12, 8, [("sum by (action, outcome)(increase(healer_actions_total[5m]))", "{{action}}: {{outcome}}")])
    p("Error rate (purple lines = healer actions)", "timeseries", 0, 12, 8, 8, ['100*(sum(rate(llm_requests_total{status="error"}[1m])) or vector(0))/sum(rate(llm_requests_total[1m]))'], "percent")
    p("Burn rate $/h", "timeseries", 8, 12, 8, 8, ["sum(rate(llm_cost_dollars_total[1m]))*3600"], "currencyUSD")
    p("Active overrides", "timeseries", 16, 12, 8, 8, ["max(llm_overrides_active)"])
    p("Time to recover p50 / p95", "timeseries", 0, 20, 12, 8, [("histogram_quantile(0.5, sum by (le)(rate(healer_time_to_recover_seconds_bucket[1h])))", "p50"), ("histogram_quantile(0.95, sum by (le)(rate(healer_time_to_recover_seconds_bucket[1h])))", "p95")], "s")
    write("fr-healing", "LLM Flight Recorder: Self-Healing", g, variables=False)
