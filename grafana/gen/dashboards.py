"""The five provisioned dashboards (Overview, Cost, Quality, Traces, Self-Healing). Panels are grouped under row headers."""
from __future__ import annotations

from .common import F, SVC, VARS, W, Layout, textbox, write

REQ = f"llm_requests_total{{{F}}}"
COST = f"llm_cost_dollars_total{{{F}}}"
WASTE = f'llm_cost_dollars_total{{{F},waste_type!="none"}}'
UP = f'llm_feedback_total{{{F},rating="up"}}'
HOURS_LEFT = "(max(llm_budget_daily_dollars) - sum(increase(llm_cost_dollars_total[24h]))) / (sum(rate(llm_cost_dollars_total[10m])) * 3600)"
RED_GREEN = [(None, "green"), (5, "orange"), (20, "red")]


def hq(q: float, metric: str, by: str = "", extra: str = "") -> str:
    return f"histogram_quantile({q}, sum by (le{by})(rate({metric}_bucket{{{F}{extra}}}[{W}])))"


def overview() -> None:
    L = Layout()
    L.row("Health at a glance")
    L.add("Requests / min", "stat", 4, 4, [f"sum(rate({REQ}[{W}]))*60"], decimals=1)
    L.add("Error rate", "stat", 4, 4, [f'100*(sum(rate(llm_requests_total{{{F},status="error"}}[{W}])) or vector(0))/sum(rate({REQ}[{W}]))'], unit="percent", decimals=1, thresholds=RED_GREEN)
    L.add("p95 latency", "stat", 4, 4, [hq(0.95, "llm_request_duration_seconds")], unit="s", decimals=2, thresholds=[(None, "green"), (3, "orange"), (5, "red")])
    L.add("TTFT p95 (streaming)", "stat", 4, 4, [hq(0.95, "llm_ttft_seconds")], unit="s", decimals=2)
    L.add("Output tokens / sec", "stat", 4, 4, [f"sum(rate(llm_output_tokens_per_second_sum{{{F}}}[{W}]))/sum(rate(llm_output_tokens_per_second_count{{{F}}}[{W}]))"], decimals=0)
    L.add("Active healer overrides", "stat", 4, 4, ["max(llm_overrides_active) or vector(0)"], thresholds=[(None, "green"), (1, "purple")])
    L.row("Traffic and latency")
    L.add("Requests / min by status", "timeseries", 12, 8, [(f"sum by (status)(rate({REQ}[{W}]))*60", "{{status}}")])
    L.add("Latency p50 / p95 / p99", "timeseries", 12, 8, [(hq(0.5, "llm_request_duration_seconds"), "p50"), (hq(0.95, "llm_request_duration_seconds"), "p95"), (hq(0.99, "llm_request_duration_seconds"), "p99")], unit="s")
    L.row("Tokens and pipeline stages")
    L.add("Tokens / min by type", "timeseries", 8, 8, [(f'sum by (type)(rate(llm_tokens_total{{{F},kind!="judge"}}[{W}]))*60', "{{type}}")])
    L.add("RAG stage p95", "timeseries", 8, 8, [(hq(0.95, "rag_stage_duration_seconds", ",stage"), "{{stage}}")], unit="s")
    L.add("LLM call p95 by kind", "timeseries", 8, 8, [(hq(0.95, "llm_call_duration_seconds", ",kind", ',status="ok"'), "{{kind}}")], unit="s")
    L.row("Errors, retries and routing")
    L.add("Errors / min by type", "timeseries", 8, 8, [(f'sum by (error_type)(rate(llm_requests_total{{{F},status="error"}}[{W}]))*60', "{{error_type}}")])
    L.add("Retries and fallbacks / min", "timeseries", 8, 8, [(f"sum by (error_type)(rate(llm_retries_total{{{F}}}[{W}]))*60", "retry {{error_type}}"), (f"sum by (reason)(rate(llm_fallbacks_total{{{F}}}[{W}]))*60", "fallback {{reason}}")])
    L.add("TTFT p50 / p95", "timeseries", 8, 8, [(hq(0.5, "llm_ttft_seconds"), "p50"), (hq(0.95, "llm_ttft_seconds"), "p95")], unit="s")
    L.row("Cause: injected faults (orange = chaos, blue = alert fired, purple = healer, all dashboards)")
    L.add("Injected faults / min by fault", "timeseries", 24, 6, [(f"sum by (fault)(rate(llm_faults_injected_total[{W}]))*60", "{{fault}}")],
          desc="Every request that carried an injected fault. Lines up with the error, latency and cost panels above.")
    write("fr-overview", "LLM Flight Recorder: Overview", L.panels)


def cost() -> None:
    L = Layout()
    L.row("Spend")
    L.add("Cost (selected range)", "stat", 5, 4, [f"sum(increase({COST}[$__range]))"], unit="currencyUSD", decimals=4)
    L.add("Cost per successful outcome", "stat", 5, 4, [f"sum(increase({COST}[$__range])) / sum(increase({UP}[$__range]))"], unit="currencyUSD", decimals=5, desc="Total cost (answers + judge + waste) / thumbs-up answers.")
    L.add("Wasted spend (% of cost)", "stat", 5, 4, [f"100*sum(increase({WASTE}[$__range]))/sum(increase({COST}[$__range]))"], unit="percent", decimals=1, thresholds=[(None, "green"), (15, "orange"), (30, "red")],
          desc="Waste = retries + failed calls + runaway-loop calls + answers produced from empty or low-similarity retrieval.")
    L.add("Burn rate now", "stat", 4, 4, [f"sum(rate({COST}[{W}]))*3600"], unit="currencyUSD", decimals=3)
    L.add("Hours of daily budget left", "stat", 5, 4, [HOURS_LEFT], unit="h", decimals=1, thresholds=[(None, "red"), (4, "orange"), (12, "green")])
    L.row("Waste taxonomy: where the wasted money goes")
    L.add("Waste by type ($ per hour)", "timeseries", 12, 8, [(f'sum by (waste_type)(rate({WASTE}[{W}]))*3600', "{{waste_type}}")], unit="currencyUSD", stack=True,
          desc="retry = failed attempt that was retried | failed = call that finally failed | loop = runaway loop iterations | bad_retrieval = answers from empty/low-similarity retrieval")
    L.add("Waste by type (selected range)", "bargauge", 12, 8, [(f"sum by (waste_type)(increase({WASTE}[$__range]))", "{{waste_type}}")], unit="currencyUSD", decimals=5)
    L.row("Efficiency over time")
    L.add("Cost per hour by kind", "timeseries", 8, 8, [(f"sum by (kind)(rate({COST}[{W}]))*3600", "{{kind}}")], unit="currencyUSD", desc="answer | waste | judge")
    L.add("Wasted spend % over time", "timeseries", 8, 8, [f"100*sum(rate({WASTE}[{W}]))/sum(rate({COST}[{W}]))"], unit="percent")
    L.add("Cost per successful outcome (10m)", "timeseries", 8, 8, [f"sum(increase({COST}[10m])) / sum(increase({UP}[10m]))"], unit="currencyUSD")
    L.row("Prompt versions, models and users")
    L.add("Cost per request by prompt_version", "timeseries", 8, 8, [(f"sum by (prompt_version)(rate({COST}[{W}])) / sum by (prompt_version)(rate({REQ}[{W}]))", "{{prompt_version}}")], unit="currencyUSD")
    L.add("Tokens per request by prompt_version", "timeseries", 8, 8, [(f'sum by (prompt_version)(rate(llm_tokens_total{{{F},kind!="judge"}}[{W}])) / sum by (prompt_version)(rate(llm_requests_total{{{F},status="ok"}}[{W}]))', "{{prompt_version}}")])
    L.add("Hours of budget left (alert expression)", "timeseries", 8, 8, [HOURS_LEFT], unit="h", desc="Same expression as the burn-rate alert; ignores the variables.")
    L.add("Cost per hour by model", "timeseries", 12, 8, [(f"sum by (model)(rate({COST}[{W}]))*3600", "{{model}}")], unit="currencyUSD", desc="Traffic moving to the fallback model after a healer action shows up here.")
    L.add("Top users by cost per hour", "timeseries", 12, 8, [(f"topk(5, sum by (user_id)(rate({COST}[{W}]))*3600)", "{{user_id}}")], unit="currencyUSD")
    write("fr-cost", "LLM Flight Recorder: Cost", L.panels)


def quality() -> None:
    L = Layout()
    L.row("Answer quality")
    L.add("Avg faithfulness (judge)", "stat", 4, 4, [f"sum(rate(llm_judge_faithfulness_sum{{{F}}}[15m]))/sum(rate(llm_judge_faithfulness_count{{{F}}}[15m]))"], decimals=2, thresholds=[(None, "red"), (0.7, "orange"), (0.85, "green")])
    L.add("Thumbs-up rate", "stat", 4, 4, [f"sum(rate({UP}[15m])) / sum(rate(llm_feedback_total{{{F}}}[15m]))"], unit="percentunit", decimals=0)
    L.add("Empty-retrieval rate", "stat", 4, 4, [f"100*(sum(rate(llm_retrieval_empty_total{{{F}}}[{W}])) or vector(0))/sum(rate({REQ}[{W}]))"], unit="percent", decimals=0)
    L.add("Ungrounded answer rate", "stat", 4, 4, [f'100*(sum(rate(llm_ungrounded_answers_total{{{F}}}[{W}])) or vector(0))/sum(rate(llm_requests_total{{{F},status="ok"}}[{W}]))'], unit="percent", decimals=0)
    L.add("Injections passed / min", "stat", 4, 4, [f'sum(rate(llm_prompt_injection_total{{{F},action="passed"}}[{W}]))*60 or vector(0)'], decimals=1, thresholds=[(None, "green"), (3, "red")])
    L.add("Injections blocked / min", "stat", 4, 4, [f'sum(rate(llm_prompt_injection_total{{{F},action="blocked"}}[{W}]))*60 or vector(0)'], decimals=1)
    L.row("Quality trends by prompt version")
    L.add("Faithfulness by prompt_version", "timeseries", 8, 8, [(f"sum by (prompt_version)(rate(llm_judge_faithfulness_sum{{{F}}}[10m]))/sum by (prompt_version)(rate(llm_judge_faithfulness_count{{{F}}}[10m]))", "{{prompt_version}}")])
    L.add("Thumbs-up rate by prompt_version", "timeseries", 8, 8, [(f"sum by (prompt_version)(rate({UP}[10m])) / sum by (prompt_version)(rate(llm_feedback_total{{{F}}}[10m]))", "{{prompt_version}}")], unit="percentunit")
    L.add("p95 latency by prompt_version", "timeseries", 8, 8, [(hq(0.95, "llm_request_duration_seconds", ",prompt_version"), "{{prompt_version}}")], unit="s")
    L.row("Retrieval health")
    L.add("Avg top-1 similarity", "timeseries", 8, 8, [f"sum(rate(llm_retrieval_top_similarity_sum{{{F}}}[{W}]))/sum(rate(llm_retrieval_top_similarity_count{{{F}}}[{W}]))"])
    L.add("Empty retrieval and ungrounded answers / min", "timeseries", 8, 8, [(f"sum(rate(llm_retrieval_empty_total{{{F}}}[{W}]))*60", "empty retrieval"), (f"sum(rate(llm_ungrounded_answers_total{{{F}}}[{W}]))*60", "ungrounded answers")])
    L.add("Spend on bad-retrieval answers ($/h)", "timeseries", 8, 8, [f'sum(rate(llm_cost_dollars_total{{{F},waste_type="bad_retrieval"}}[{W}]))*3600'], unit="currencyUSD", desc="Money spent on answers produced from empty or low-similarity retrieval.")
    L.row("Safety and judge coverage")
    L.add("Prompt injections / min by pattern and action", "timeseries", 12, 8, [(f"sum by (pattern, action)(rate(llm_prompt_injection_total{{{F}}}[{W}]))*60", "{{pattern}} ({{action}})")])
    L.add("Judged answers / min", "timeseries", 12, 8, [f"sum(rate(llm_judge_faithfulness_count{{{F}}}[5m]))*60"], desc="About 20% of answers are sampled by the judge.")
    write("fr-quality", "LLM Flight Recorder: Quality and Safety", L.panels)


def traces() -> None:
    q = lambda extra: "{ " + SVC + extra + " }"  # noqa: E731
    L = Layout()
    L.row("Find a trace")
    L.n += 1
    L.panels.append({"id": L.n, "title": "Trace by ID (type it in the Trace ID box above)", "type": "traces", "datasource": {"type": "tempo", "uid": "fr-tempo"},
                     "gridPos": {"x": 0, "y": L.y, "w": 24, "h": 10}, "targets": [{"datasource": {"type": "tempo", "uid": "fr-tempo"}, "queryType": "traceql", "refId": "A", "query": "${trace_id}"}],
                     "fieldConfig": {"defaults": {}, "overrides": []}, "options": {}})
    L.y += 10
    L.row("Recent and problem traces")
    for title, expr in [("Recent requests", q(' && name = "rag.ask"')), ("Failed requests", q(' && name = "rag.ask" && status = error')),
                        ("Slow requests (>3s)", q(' && name = "rag.ask" && duration > 3s')), ("Low faithfulness (judge < 0.5)", q(' && name = "rag.judge" && span.judge.faithfulness < 0.5')),
                        ("Runaway loops (iteration > 2)", q(' && name = "rag.generation" && span.rag.loop.iteration > 2')), ("Empty retrieval", q(' && name = "rag.retrieval" && span.rag.empty_retrieval = true')),
                        ("Bad-retrieval answers", q(' && name = "rag.ask" && span.rag.bad_retrieval = true')), ("Injection passed", q(' && name = "rag.ask" && span.security.action = "passed"'))]:
        L.trace(title, expr)
    write("fr-traces", "LLM Flight Recorder: Traces", L.panels, variables=False, extra_vars=[textbox("trace_id", "Trace ID")], refresh="30s")


def healing() -> None:
    L = Layout()
    L.row("Outcomes")
    L.add("Healed", "stat", 4, 4, ['sum(increase(healer_incidents_total{result="healed"}[$__range])) or vector(0)'], thresholds=[(None, "green")])
    L.add("Mitigated", "stat", 4, 4, ['sum(increase(healer_incidents_total{result="mitigated"}[$__range])) or vector(0)'], thresholds=[(None, "blue")])
    L.add("Escalated to a human", "stat", 4, 4, ['sum(increase(healer_incidents_total{result="escalated"}[$__range])) or vector(0)'], thresholds=[(None, "red")])
    L.add("Active incidents", "stat", 4, 4, ["max(healer_active_incidents) or vector(0)"])
    L.add("Avg time to recover", "stat", 4, 4, ["sum(increase(healer_time_to_recover_seconds_sum[$__range])) / sum(increase(healer_time_to_recover_seconds_count[$__range]))"], unit="s", decimals=0)
    L.add("Overrides applied", "stat", 4, 4, ['sum(increase(healer_actions_total{outcome="applied"}[$__range])) or vector(0)'])
    L.row("Detection scorecard: did an alert catch every injected fault?")
    L.add("Detection coverage", "stat", 4, 4, ["max(healer_detection_coverage)"], unit="percent", decimals=0, thresholds=[(None, "red"), (100, "green")],
          desc="Share of injected-fault episodes that an alert caught. Goal: 100%.")
    L.add("Faults missed", "stat", 4, 4, ["count(healer_fault_detected == 0) or vector(0)"], thresholds=[(None, "green"), (1, "red")])
    L.add("Avg time to detect", "stat", 4, 4, ["avg(healer_time_to_detect_seconds)"], unit="s", decimals=0)
    L.add("Injected faults / min", "timeseries", 12, 4, [(f"sum by (fault)(rate(llm_faults_injected_total[{W}]))*60", "{{fault}}")])
    L.add("Time to detect per injected fault (seconds)", "table", 12, 8, ["healer_time_to_detect_seconds"], desc="One row per injected fault episode: which alert caught it and how many seconds after the injection began.")
    L.add("Faults NOT detected (value 0)", "table", 12, 8, ["healer_fault_detected == 0"])
    L.add("Alerts received / 5 min", "timeseries", 24, 6, [("sum by (alertname)(increase(healer_alerts_received_total[5m]))", "{{alertname}}")])
    L.row("What the healer did")
    L.add("Incidents by playbook and result", "timeseries", 12, 8, [("sum by (playbook, result)(increase(healer_incidents_total[5m]))", "{{playbook}}: {{result}}")])
    L.add("Actions by outcome", "timeseries", 12, 8, [("sum by (action, outcome)(increase(healer_actions_total[5m]))", "{{action}}: {{outcome}}")])
    L.row("Effect on the system (purple lines = healer actions)")
    L.add("Error rate", "timeseries", 8, 8, [f'100*(sum(rate(llm_requests_total{{status="error"}}[{W}])) or vector(0))/sum(rate(llm_requests_total[{W}]))'], unit="percent")
    L.add("Burn rate $/h", "timeseries", 8, 8, [f"sum(rate(llm_cost_dollars_total[{W}]))*3600"], unit="currencyUSD")
    L.add("Active overrides", "timeseries", 8, 8, ["max(llm_overrides_active)"])
    L.add("Time to recover p50 / p95", "timeseries", 12, 8, [("histogram_quantile(0.5, sum by (le)(rate(healer_time_to_recover_seconds_bucket[1h])))", "p50"), ("histogram_quantile(0.95, sum by (le)(rate(healer_time_to_recover_seconds_bucket[1h])))", "p95")], unit="s")
    write("fr-healing", "LLM Flight Recorder: Self-Healing", L.panels, variables=False)
