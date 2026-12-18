"""A tiny stand-in for Grafana alerting: evaluates the provisioned alert rules and POSTs Grafana-format
webhooks to the healer. Lets you test self-healing without waiting on Grafana's evaluation cycle.

  python scripts/alert_sim.py --prom http://localhost:9090 --healer http://localhost:9000 --token <HEALER_TOKEN>
"""
import argparse
import glob
import os
import time
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1] / "grafana" / "provisioning" / "alerting"
OPS = {"gt": lambda v, t: v > t, "lt": lambda v, t: v < t}


def load_rules() -> list[dict]:
    rules = []
    for f in sorted(glob.glob(str(ROOT / "alerts-*.yaml"))):
        for g in yaml.safe_load(Path(f).read_text(encoding="utf-8"))["groups"]:
            rules += g["rules"]
    return rules


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", default="http://localhost:9090")
    ap.add_argument("--healer", default="http://localhost:9000")
    ap.add_argument("--token", default=os.getenv("HEALER_TOKEN", ""))
    ap.add_argument("--interval", type=float, default=10)
    ap.add_argument("--for-scale", type=float, default=0.5, help="multiply each rule's 'for' (0.5 = twice as fast)")
    ap.add_argument("--duration", type=float, default=0, help="seconds, 0 = forever")
    a = ap.parse_args()
    rules, pending, notified = load_rules(), {}, {}
    prom, healer = httpx.Client(base_url=a.prom, timeout=15), httpx.Client(base_url=a.healer, timeout=15)
    end = time.time() + a.duration if a.duration else float("inf")
    print(f"simulating {len(rules)} alert rules every {a.interval}s")
    while time.time() < end:
        for r in rules:
            expr = r["data"][0]["model"]["expr"]
            cond = r["data"][2]["model"]["conditions"][0]["evaluator"]
            rows = prom.get("/api/v1/query", params={"query": expr}).json()["data"]["result"]
            value = float(rows[0]["value"][1]) if rows else None
            firing = value is not None and OPS[cond["type"]](value, cond["params"][0])
            uid = r["uid"]
            if not firing:
                pending.pop(uid, None)
                continue
            pending.setdefault(uid, time.time())
            hold = float(r["for"].rstrip("ms")) * (60 if r["for"].endswith("m") else 1) * a.for_scale
            if time.time() - pending[uid] >= hold and time.time() - notified.get(uid, 0) > 60:
                notified[uid] = time.time()
                body = {"status": "firing", "alerts": [{"status": "firing", "labels": {**r["labels"], "alertname": r["title"]},
                                                        "annotations": r["annotations"], "valueString": f"B={value}"}]}
                resp = healer.post("/grafana/alerts", json=body, headers={"Authorization": f"Bearer {a.token}"})
                print(f"{time.strftime('%H:%M:%S')} FIRING {r['title']} value={value:.3g} -> healer {resp.status_code} {resp.text[:80]}")
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
