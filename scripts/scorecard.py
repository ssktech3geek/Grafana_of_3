"""Detection scorecard report: python scripts/scorecard.py [--prom http://localhost:9090] [--since 2h]

Prints one row per injected fault episode: which alert caught it and how many seconds later. Exit code 1 if any fault was missed,
so you can use it as an acceptance test after `loadgen.py --profile full_demo`."""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from healer import scorecard  # noqa: E402
from healer.prom import Prom  # noqa: E402


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", default="http://localhost:9090")
    ap.add_argument("--since", default="2h", help="e.g. 90m, 2h, 1d")
    a = ap.parse_args()
    secs = int(a.since[:-1]) * {"m": 60, "h": 3600, "d": 86400}[a.since[-1]]
    eps = await scorecard.compute(Prom(a.prom), secs)
    print(f"{'fault':20}{'started (UTC)':24}{'lasted':>8}  {'detected by':44}{'time to detect':>15}")
    for e in eps:
        if not e["expected"]:
            continue
        print(f"{e['fault']:20}{e['label']:24}{e['end'] - e['start']:>7.0f}s  {((e['alert'] + (' (already firing)' if e['carry_over'] else '')) or 'NOT DETECTED'):44}{(f'{e['ttd']:.0f}s' if e['detected'] else '-'):>15}")
    s = scorecard.summary(eps)
    print(f"\n{s['detected']} of {s['episodes']} injected faults detected ({s['coverage_pct']}%), mean time to detect {s['mean_ttd_s']}s"
          + (f". {s['carry_over']} of them were already firing from an earlier fault (overlapping incidents)." if s["carry_over"] else ""))
    print("SCORECARD PASSED" if s["episodes"] and not s["missed"] else "SCORECARD FAILED: " + ("no episodes found (did you inject faults and run the healer?)" if not s["episodes"] else f"{s['missed']} fault(s) not detected"))
    return 0 if s["episodes"] and not s["missed"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
