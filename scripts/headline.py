"""Computes the numbers for your pitch from live data.

  python scripts/headline.py --prom http://localhost:9090 --since 30m
"""
import argparse

import httpx

a = argparse.ArgumentParser()
a.add_argument("--prom", default="http://localhost:9090")
a.add_argument("--since", default="30m")
args = a.parse_args()
c = httpx.Client(base_url=args.prom, timeout=15)


def q(expr: str) -> float | None:
    rows = c.get("/api/v1/query", params={"query": expr}).json()["data"]["result"]
    v = float(rows[0]["value"][1]) if rows else None
    return None if v is None or v != v else v  # NaN -> None


w = args.since
healed = q(f'sum(increase(healer_incidents_total{{result="healed"}}[{w}]))') or 0
mitigated = q(f'sum(increase(healer_incidents_total{{result="mitigated"}}[{w}]))') or 0
escal = q(f'sum(increase(healer_incidents_total{{result="escalated"}}[{w}]))') or 0
mttr = q(f"sum(increase(healer_time_to_recover_seconds_sum[{w}])) / sum(increase(healer_time_to_recover_seconds_count[{w}]))")
cost = q(f"sum(increase(llm_cost_dollars_total[{w}]))") or 0
waste = q(f'sum(increase(llm_cost_dollars_total{{kind="waste"}}[{w}]))') or 0
cpo = q(f'sum(increase(llm_cost_dollars_total[{w}])) / sum(increase(llm_feedback_total{{rating="up"}}[{w}]))')
total = healed + mitigated + escal
print(f"Window: last {w}")
print(f"Incidents: {total:.0f}  (healed {healed:.0f}, mitigated {mitigated:.0f}, escalated with exact path {escal:.0f})")
if total:
    print(f"Handled without a human: {(healed + mitigated) / total * 100:.0f}%")
print(f"Mean time to recover: {mttr:.0f}s" if mttr else "Mean time to recover: n/a")
print(f"Spend: ${cost:.4f}, of which waste ${waste:.4f} ({waste / cost * 100:.0f}%)" if cost else "Spend: n/a")
print(f"Cost per successful outcome: ${cpo:.5f}" if cpo else "Cost per successful outcome: n/a")
print("\nHeadline template: 'We auto-repaired X of Y injected faults in a median of Z seconds with no human; the rest were escalated with the exact trace path.'")
