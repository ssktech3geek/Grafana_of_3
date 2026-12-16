"""End-of-run summary and machine-readable report (the Stage 4 detection scorecard reads this file)."""
from __future__ import annotations

import json
import statistics as st
import time
from pathlib import Path

from profiles import Profile
from sim import Sim


def q(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(p * len(s)))] if s else 0.0


def stats(rows: list) -> dict:
    ok = [r for r in rows if r.status == "ok"]
    err = [r for r in rows if r.status not in ("ok", "blocked", "throttled")]
    fb = [r for r in ok if r.up is not None]
    return {"requests": len(rows), "ok": len(ok), "errors": len(err), "blocked": sum(r.status in ("blocked", "throttled") for r in rows),
            "error_rate": len(err) / len(rows) if rows else 0.0, "p50": q([r.latency for r in ok], .5), "p95": q([r.latency for r in ok], .95),
            "cost": sum(r.cost for r in rows), "tokens": sum(r.tokens for r in rows), "up_rate": sum(r.up for r in fb) / len(fb) if fb else 0.0}


def hms(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t))


def summarize(sim: Sim, profile: Profile, seed: int, report_path: str) -> None:
    rows, total = sim.results, stats(sim.results)
    errs: dict[str, int] = {}
    for r in rows:
        if r.status not in ("ok", "blocked", "throttled"):
            errs[r.status] = errs.get(r.status, 0) + 1
    print(f"\n=== {profile.name}: {profile.description} ===")
    print(f"seed={seed} speed={sim.speed}x duration={sim.t_end - sim.wall0:.0f}s")
    print(f"requests={total['requests']} ok={total['ok']} errors={total['errors']} ({total['error_rate']:.1%}) {errs or ''} blocked/throttled={total['blocked']}")
    print(f"latency p50={total['p50']:.2f}s p95={total['p95']:.2f}s | tokens={total['tokens']} | total cost=${total['cost']:.4f} | thumbs-up={total['up_rate']:.0%}\n")
    print(f"{'phase':20}{'starts':>9}{'req':>6}{'err%':>7}{'p95 s':>7}{'$/req':>10}{'up%':>6}   expected alert")
    phases = {}
    for ev in sim.phase_log:
        phases.setdefault(ev["name"], ev)
    entries = []
    for name, ev in phases.items():
        s = stats([r for r in rows if r.phase == name])
        print(f"{name:20}{hms(ev['start']):>9}{s['requests']:>6}{s['error_rate']:>7.0%}{s['p95']:>7.1f}{(s['cost'] / s['requests'] if s['requests'] else 0):>10.6f}{s['up_rate']:>6.0%}   {ev['alerts'] or '-'}")
        entries.append({**ev, "stats": s})
    versions = {v: stats([r for r in rows if r.version == v]) for v in sorted({r.version for r in rows})}
    if len(versions) > 1:
        print("\nBy prompt version: " + " | ".join(f"{v}: ${s['cost'] / max(1, s['requests']):.6f}/req, {s['tokens'] / max(1, s['ok']):.0f} tokens/req, up {s['up_rate']:.0%}" for v, s in versions.items()))
    try:
        Path(report_path).write_text(json.dumps({"profile": profile.name, "seed": seed, "speed": sim.speed, "started": sim.wall0, "ended": sim.t_end,
                                                 "totals": total, "errors": errs, "phases": entries}, indent=1), encoding="utf-8")
        print(f"\nreport written to {report_path}")
    except OSError as exc:
        print(f"\n(could not write report: {exc})")
