"""Sends streaming questions so the time-to-first-token (TTFT) panels fill, and prints what a user would feel.

  python scripts/stream_demo.py --n 20 [--base-url http://localhost:8000]"""
import argparse
import json
import random
import statistics as st
import time
from pathlib import Path

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=20)
ap.add_argument("--base-url", default="http://localhost:8000")
ap.add_argument("--seed", type=int, default=42)
a = ap.parse_args()
qs = [q for q in json.loads((Path(__file__).resolve().parents[1] / "loadgen/data/questions.json").read_text(encoding="utf-8")) if q["kind"] == "in_scope"]
rng, ttft, total = random.Random(a.seed), [], []
with httpx.Client(base_url=a.base_url, timeout=120) as c:
    for i in range(a.n):
        q = rng.choice(qs)["text"]
        start, first, tokens = time.monotonic(), None, 0
        with c.stream("POST", "/ask/stream", json={"question": q, "user_id": f"stream-{i % 5}"}) as r:
            event = ""
            for line in r.iter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:") and event == "token":
                    tokens += 1
                    first = first or time.monotonic() - start
        total.append(time.monotonic() - start)
        ttft.append(first or total[-1])
        print(f"{i + 1:>3}. first token {ttft[-1] * 1000:6.0f} ms | total {total[-1]:5.2f} s | {tokens:3d} chunks | {q[:60]}")
print(f"\nTTFT median {st.median(ttft) * 1000:.0f} ms, p95 {sorted(ttft)[int(0.95 * len(ttft)) - 1] * 1000:.0f} ms | total median {st.median(total):.2f} s")
print("Now open Grafana > Overview: 'TTFT p95' and 'Output tokens / sec' fill after about 15 seconds.")
