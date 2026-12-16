"""Print the rule-based diagnosis for an alert, from live or past Prometheus data.

  python scripts/diagnose.py --alert "Token usage per request jumped" --playbook cost_guard
  python scripts/diagnose.py --alert "Error rate spike" --playbook errors --at "2026-12-14 05:52:30"     (UTC, replays a past incident)
Add --tempo http://localhost:3200 to include the 3 worst traces (needs Tempo reachable)."""
import argparse
import asyncio
import calendar
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from healer import diagnose  # noqa: E402
from healer.config import cfg  # noqa: E402
from healer.prom import Prom, Tempo  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alert", required=True)
    ap.add_argument("--playbook", default="")
    ap.add_argument("--prom", default="http://localhost:9090")
    ap.add_argument("--tempo", default="")
    ap.add_argument("--at", default="", help="UTC time 'YYYY-MM-DD HH:MM:SS' or unix seconds; default now")
    a = ap.parse_args()
    at = None
    if a.at:
        at = float(a.at) if a.at.replace(".", "").isdigit() else calendar.timegm(time.strptime(a.at, "%Y-%m-%d %H:%M:%S"))
    d = await diagnose.run(Prom(a.prom), Tempo(a.tempo) if a.tempo else None, cfg, {"alertname": a.alert, "playbook": a.playbook}, {}, at)
    print(d["text"])


asyncio.run(main())
