"""Run EVERY dashboard panel query and alert expression against live Prometheus data.

  python scripts/verify_stack.py                              # via Grafana proxy (docker stack running)
  python scripts/verify_stack.py --prom http://localhost:9090 # straight at a Prometheus
Statuses: OK (data) | EMPTY (query valid, no series yet - send that kind of traffic) | ERROR (bad query: fix it).
"""
import argparse
import glob
import json
import re
import sys
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1] / "grafana" / "provisioning"
MACROS = [(r"\$__range", "15m"), (r"\$__rate_interval", "1m"), (r"\$(prompt_version|model|feature|user_id)", ".*")]


def prepare(expr: str) -> str:
    for pat, rep in MACROS:
        expr = re.sub(pat, rep, expr)
    return expr


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", help="direct Prometheus URL (skips Grafana)")
    ap.add_argument("--grafana", default="http://localhost:3000")
    a = ap.parse_args()
    if a.prom:
        client, path = httpx.Client(base_url=a.prom, timeout=20), "/api/v1/query"
    else:
        client = httpx.Client(base_url=a.grafana, auth=("admin", "admin"), timeout=20)
        path = "/api/datasources/proxy/uid/fr-prometheus/api/v1/query"

    def run(expr: str) -> tuple[str, str]:
        r = client.get(path, params={"query": prepare(expr)})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200 or body.get("status") != "success":
            return "ERROR", (body.get("error") or r.text)[:120]
        res = body["data"]["result"]
        return ("OK", f"{len(res)} series") if res else ("EMPTY", "no series")

    counts = {"OK": 0, "EMPTY": 0, "ERROR": 0}
    for f in sorted(glob.glob(str(ROOT / "dashboards" / "json" / "*.json"))):
        dash = json.loads(Path(f).read_text(encoding="utf-8"))
        print(f"\n== {dash['title']}")
        for p in dash["panels"]:
            for t in p.get("targets", []):
                if "expr" not in t:
                    continue  # Tempo/TraceQL panels are checked in Grafana Explore
                st, msg = run(t["expr"])
                counts[st] += 1
                print(f"  {st:5} {p['title'][:48]:48} {msg}" if st != "OK" else f"  OK    {p['title'][:48]}")
    print("\n== Alert rule expressions")
    for f in sorted(glob.glob(str(ROOT / "alerting" / "alerts-*.yaml"))):
        for g in yaml.safe_load(Path(f).read_text(encoding="utf-8"))["groups"]:
            for r in g["rules"]:
                expr = r["data"][0]["model"]["expr"]
                st, msg = run(expr)
                counts[st] += 1
                print(f"  {st:5} {r['title'][:48]:48} playbook={r['labels']['playbook']} {msg if st != 'OK' else ''}")
    print(f"\nSUMMARY: {counts}")
    return 1 if counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
