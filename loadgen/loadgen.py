"""Traffic generator CLI.

Realistic profiles (new):   python loadgen/loadgen.py --profile full_demo --seed 42
                            python loadgen/loadgen.py --profile daily_wave --duration 30m      (warm-up: fills graphs before a demo)
Classic one-fault drills:   python loadgen/loadgen.py --scenario runaway --duration 240
Profiles: baseline daily_wave burst latency_incident error_storm cost_spike quality_regression full_demo
Flags: --speed N (play the timeline N times faster) --seed N (repeatable) --rps N (base request rate) --duration 90s|30m|1h|seconds
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys

import httpx

import legacy
from profiles import NAMES, build
from report import summarize
from sim import Sim

SCENARIOS = ["normal", "rate_limit", "slow", "huge_prompt", "bad_retrieval", "runaway", "outage", "prompt_injection", "demo", "heal_demo"]


def seconds(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([smh]?)", text.strip().lower())
    if not m:
        raise argparse.ArgumentTypeError("use 90, 90s, 30m or 1h")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", choices=NAMES, help="realistic traffic story (preferred)")
    ap.add_argument("--scenario", choices=SCENARIOS, help="classic single-fault drill")
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--duration", type=seconds, default=None, help="default: one full profile pass; 0 = until Ctrl+C")
    ap.add_argument("--rps", type=float, default=None, help="base requests/second (profiles: 1.5, scenarios: 1.0)")
    ap.add_argument("--speed", type=float, default=1.0, help="time compression of the profile timeline")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--concurrency", type=int, default=40)
    ap.add_argument("--users", type=int, default=8, help="classic scenarios only")
    ap.add_argument("--chaos-ratio", type=float, default=1.0, help="classic scenarios only")
    ap.add_argument("--versions", type=lambda s: s.split(","), default=["v1", "v2"], help="classic scenarios only")
    ap.add_argument("--grafana", default="", help="Grafana URL to mark phases on graphs, e.g. http://localhost:3000")
    ap.add_argument("--report", default="loadgen/last_run.json")
    return ap


async def main(args: argparse.Namespace) -> None:
    if not args.profile:
        args.scenario = args.scenario or "normal"
        args.duration = 120 if args.duration is None else args.duration
        args.rps = args.rps or 1.0
        return await legacy.run(args)
    profile, base = build(args.profile, args.rps or 1.5), args.rps or 1.5
    duration = args.duration if args.duration is not None else profile.length / args.speed
    duration = duration or float("inf")
    async with httpx.AsyncClient(base_url=args.base_url, timeout=30) as client:
        await legacy.wait_for_app(client)
    sim = Sim(args.base_url, args.seed, args.speed, args.grafana, args.concurrency)
    print(f"running {profile.name} for {duration:.0f}s at {args.speed}x, base {base} req/s, seed {args.seed}")
    await sim.run(profile, duration, base)
    summarize(sim, profile, args.seed, args.report)


if __name__ == "__main__":
    try:
        asyncio.run(main(parser().parse_args()))
    except KeyboardInterrupt:
        print("stopped")
        sys.exit(130)
