"""Traffic + failure-injection generator.

  python loadgen/loadgen.py --scenario normal
  python loadgen/loadgen.py --scenario rate_limit --duration 120
  python loadgen/loadgen.py --scenario demo        # scripted story: normal -> slow -> bad retrieval -> runaway -> normal
Scenarios: normal | rate_limit | slow | huge_prompt | bad_retrieval | runaway | demo
"""
from __future__ import annotations

import argparse
import asyncio
import random
import statistics
import time

import httpx

QUESTIONS = [
    "How do I pay my tuition fees?", "What are the library timings?", "How can I get a hostel room?",
    "What attendance do I need to sit for exams?", "How do I apply for revaluation of my answer sheet?",
    "I lost my ID card, what should I do?", "How much is the college bus pass?", "Who is eligible for scholarships?",
    "What marks do I need for campus placements?", "How do I get a bonafide certificate?",
    "How do I get an NOC for an internship?", "When are the semester exams held?", "How do I report a grievance?",
    "When is the technical festival?", "What is the Wi-Fi policy in computer labs?", "How does admission work?",
]
DEMO_PLAN = [("normal", 45), ("slow", 50), ("normal", 25), ("bad_retrieval", 60), ("normal", 25), ("runaway", 45), ("normal", 30)]


class Stats:
    def __init__(self) -> None:
        self.sent = self.ok = self.err = self.up = self.down = 0
        self.lat: list[float] = []
        self.errors: dict[str, int] = {}

    def line(self, tag: str) -> str:
        p95 = statistics.quantiles(self.lat, n=20)[18] if len(self.lat) >= 20 else (max(self.lat) if self.lat else 0)
        return (f"[{tag}] sent={self.sent} ok={self.ok} err={self.err} up={self.up} down={self.down} "
                f"p95={p95:.2f}s errors={self.errors}")


async def one_request(client: httpx.AsyncClient, st: Stats, scenario: str, args: argparse.Namespace) -> None:
    chaos = scenario if scenario != "normal" and random.random() < args.chaos_ratio else None
    body = {"question": random.choice(QUESTIONS), "user_id": f"user-{random.randint(1, args.users)}",
            "prompt_version": random.choice(args.versions)}
    headers = {"X-Chaos": chaos} if chaos else {}
    st.sent += 1
    start = time.perf_counter()
    try:
        r = await client.post("/ask", json=body, headers=headers)
    except httpx.HTTPError as exc:
        st.err += 1
        st.errors[type(exc).__name__] = st.errors.get(type(exc).__name__, 0) + 1
        return
    st.lat.append(time.perf_counter() - start)
    if r.status_code != 200:
        st.err += 1
        key = r.json().get("error", str(r.status_code)) if r.headers.get("content-type", "").startswith("application/json") else str(r.status_code)
        st.errors[key] = st.errors.get(key, 0) + 1
        return
    st.ok += 1
    data = r.json()
    p_up = 0.1 if data["retrieval"]["empty"] else (0.45 if chaos == "slow" else 0.8)  # simulated user satisfaction
    rating = "up" if random.random() < p_up else "down"
    await asyncio.sleep(random.uniform(0.2, 1.0))
    fb = await client.post("/feedback", json={"request_id": data["request_id"], "rating": rating})
    if fb.status_code == 200:
        st.up += rating == "up"
        st.down += rating == "down"


async def run_phase(client: httpx.AsyncClient, st: Stats, scenario: str, seconds: float, args: argparse.Namespace) -> None:
    print(f"--- phase: {scenario} for {'ever' if seconds <= 0 else f'{seconds:.0f}s'} @ {args.rps} req/s")
    end = time.monotonic() + seconds if seconds > 0 else float("inf")
    sem, tasks, last = asyncio.Semaphore(args.concurrency), set(), time.monotonic()

    async def guarded() -> None:
        async with sem:
            await one_request(client, st, scenario, args)

    while time.monotonic() < end:
        t = asyncio.create_task(guarded())
        tasks.add(t)
        t.add_done_callback(tasks.discard)
        await asyncio.sleep(random.expovariate(args.rps))  # Poisson arrivals
        if time.monotonic() - last > 5:
            print(st.line(scenario))
            last = time.monotonic()
    await asyncio.gather(*tasks, return_exceptions=True)


async def wait_for_app(client: httpx.AsyncClient) -> None:
    for _ in range(90):
        try:
            if (await client.get("/health")).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(2)
    raise SystemExit("app never became healthy; is it running? (docker compose logs app)")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="normal", choices=["normal", "rate_limit", "slow", "huge_prompt", "bad_retrieval", "runaway", "demo"])
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--duration", type=float, default=120, help="seconds; 0 = run until Ctrl+C")
    ap.add_argument("--rps", type=float, default=1.0)
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--users", type=int, default=8)
    ap.add_argument("--chaos-ratio", type=float, default=1.0, help="fraction of requests that get the failure injected")
    ap.add_argument("--versions", type=lambda s: s.split(","), default=["v1", "v2"])
    args = ap.parse_args()
    st = Stats()
    async with httpx.AsyncClient(base_url=args.base_url, timeout=120) as client:
        await wait_for_app(client)
        try:
            if args.scenario == "demo":
                for name, secs in DEMO_PLAN:
                    await run_phase(client, st, name, secs, args)
            else:
                await run_phase(client, st, args.scenario, args.duration, args)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
    print(st.line("final"))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("stopped")
