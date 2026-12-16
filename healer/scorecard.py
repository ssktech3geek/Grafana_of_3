"""Detection scorecard: did an alert catch every injected fault, and how fast?

Ground truth = llm_faults_injected_total{fault} (the app counts every request that carries an injected fault).
Detection   = healer_alerts_received_total{alertname} (the healer counts every firing alert Grafana sends it).
Both live in Prometheus, so the scorecard survives restarts and is computed from two range queries."""
from __future__ import annotations

import time
from typing import Any

from .prom import Prom

# fault label (loadgen phase name or chaos mode) -> alerts that should catch it
EXPECTED: dict[str, list[str]] = {
    "latency_incident": ["p95 latency high"], "slow": ["p95 latency high"],
    "error_storm": ["Error rate spike"], "rate_limit": ["Error rate spike"], "timeout": ["Error rate spike"], "outage": ["Error rate spike"],
    "cost_spike": ["Token usage per request jumped", "Budget burn rate"], "runaway": ["Token usage per request jumped", "Budget burn rate"],
    "huge_prompt": ["Token usage per request jumped", "Budget burn rate"],
    "quality_regression": ["Answer quality drop (faithfulness)"], "bad_retrieval": ["Answer quality drop (faithfulness)"],
    "prompt_injection": ["Prompt injection getting through"],
}
ALERTS = sorted({a for v in EXPECTED.values() for a in v})
GAP = 90        # seconds without injected requests that end an episode
GRACE = 600     # an alert may fire up to 10 minutes after the injection ended (rate windows lag)
STEP = 5


def clusters(points: list[tuple[float, float]], gap: float = GAP) -> list[tuple[float, float]]:
    """(start, end) of runs of positive samples; a pause longer than `gap` starts a new run."""
    out: list[list[float]] = []
    for t, v in points:
        if v <= 0:
            continue
        if out and t - out[-1][1] <= gap:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [(a, b) for a, b in out]


def label(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(ts))


async def compute(prom: Prom, lookback_s: int = 3 * 3600) -> list[dict[str, Any]]:
    now = time.time()
    injected = await prom.range("sum by (fault)(increase(llm_faults_injected_total[30s]))", now - lookback_s, now, STEP)  # type: ignore[attr-defined]
    fired: dict[str, list[float]] = {}
    for a in ALERTS:
        rows = await prom.range(f'sum(increase(healer_alerts_received_total{{alertname="{a}"}}[30s]))', now - lookback_s, now, STEP)  # type: ignore[attr-defined]
        fired[a] = [s for s, _ in clusters(rows[0][1], 15)] if rows else []  # one entry per notification
    episodes = []
    for metric, points in injected:
        fault = metric.get("fault", "?")
        for start, end in clusters(points):
            expected = EXPECTED.get(fault, [])
            hits = sorted((t, a) for a in expected for t in fired.get(a, []) if start - STEP <= t <= end + GRACE)
            first = hits[0] if hits else None
            # an expected alert that was already firing just before this fault began (caused by an earlier fault) is reported, not hidden
            carry = any(start - 180 <= t < start - STEP for a in expected for t in fired.get(a, []))
            episodes.append({"fault": fault, "start": start, "end": end, "label": label(start), "expected": expected, "carry_over": carry,
                             "detected": first is not None, "alert": first[1] if first else "", "ttd": max(0.0, first[0] - start) if first else None})
    return sorted(episodes, key=lambda e: e["start"])


def summary(episodes: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [e for e in episodes if e["expected"]]
    done = [e for e in scored if e["detected"]]
    return {"episodes": len(scored), "detected": len(done), "missed": len(scored) - len(done),
            "carry_over": sum(e.get("carry_over", False) for e in done),
            "coverage_pct": round(100 * len(done) / len(scored), 1) if scored else None,
            "mean_ttd_s": round(sum(e["ttd"] for e in done) / len(done), 1) if done else None}
