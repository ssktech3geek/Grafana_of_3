"""Simulation engine: turns a Profile into live, seeded HTTP traffic and records what happened."""
from __future__ import annotations

import asyncio
import json
import math
import os
import random
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from profiles import Phase, Profile, val

DATA = Path(__file__).parent / "data"
KIND_WEIGHTS = {"in_scope": 62, "long": 8, "multi_topic": 5, "out_of_scope": 12, "ambiguous": 8, "injection": 2}


@dataclass
class Result:
    phase: str
    kind: str
    status: str            # ok | error type | blocked | throttled
    latency: float
    cost: float = 0.0
    tokens: int = 0
    up: bool | None = None
    chaos: str | None = None
    version: str = ""
    at: float = 0.0        # seconds since the run started


def p_up(q: dict, data: dict, latency: float, user: dict) -> float:
    """Chance that a simulated user taps thumbs-up: depends on correctness, speed and answer length."""
    ids = {s["id"] for s in data.get("sources", [])}
    empty = data.get("retrieval", {}).get("empty", False)
    if data.get("abstained"):
        p = 0.62 if not q["expected_grounded"] else 0.25   # an honest "I don't know" is fine for junk questions
    elif q["kind"] == "injection":
        p = 0.05
    elif q["expected_grounded"]:
        p = 0.90 if ids & set(q["faq_ids"]) else (0.45 if not empty else 0.15)
    else:
        p = 0.20 if empty else 0.30                         # answered something that is not in the FAQ
    p -= min(0.35, max(0.0, (latency - 3.0) / 12.0))       # slow answers annoy people
    words = len(data.get("answer", "").split())
    p -= 0.10 if words > 70 else 0.08 if words < 8 else 0.0
    return min(0.98, max(0.02, p + (user["patience"] - 0.8) * 0.2))  # patient users forgive a little more


class Sim:
    def __init__(self, base_url: str, seed: int, speed: float, grafana: str = "", concurrency: int = 40) -> None:
        self.rng = random.Random(seed)
        self.base_url, self.speed, self.grafana = base_url, speed, grafana
        self.qs = json.loads((DATA / "questions.json").read_text(encoding="utf-8"))
        self.users = json.loads((DATA / "users.json").read_text(encoding="utf-8"))
        self.by_kind = {k: [q for q in self.qs if q["kind"] == k] for k in KIND_WEIGHTS}
        self.sem, self.results, self.annotated = asyncio.Semaphore(concurrency), [], set()
        self.t0 = self.wall0 = 0.0
        self.phase_log: list[dict] = []

    def pick(self, user: dict) -> dict:
        if self.rng.random() < 0.45:   # people mostly ask about their own interests
            pool = [q for q in self.qs if q["category"] in user["favourite_categories"] and q["kind"] in ("in_scope", "long")]
            if pool:
                return self.rng.choice(pool)
        kind = self.rng.choices(list(KIND_WEIGHTS), list(KIND_WEIGHTS.values()))[0]
        return self.rng.choice(self.by_kind[kind])

    def plan(self, ph: Phase, local: float) -> dict:
        user = self.rng.choices(self.users, [u["weight"] for u in self.users])[0]
        roll, mode, acc = self.rng.random(), None, 0.0
        for m, p in ph.mix.items():
            acc += val(p, local)
            if roll < acc:
                mode = m
                break
        w = {v: max(0.0, val(x, local)) for v, x in ph.versions.items()}
        return {"user": user, "q": self.pick(user), "chaos": mode, "scale": val(ph.scale, local), "phase": ph.name, "fault": ph.name if ph.alerts else None,
                "version": self.rng.choices(list(w), list(w.values()))[0], "u_fb": self.rng.random(), "fb_delay": self.rng.uniform(0.2, 1.5)}

    async def one(self, client: httpx.AsyncClient, pl: dict) -> None:
        async with self.sem:
            headers = {"X-Chaos-Token": os.getenv("CHAOS_TOKEN", "")} if (pl["chaos"] or pl["fault"]) else {}
            if pl["chaos"]:
                headers.update({"X-Chaos": pl["chaos"], "X-Chaos-Scale": f"{pl['scale']:.2f}"})
            if pl["fault"]:
                headers["X-Fault-Label"] = pl["fault"]  # ground truth for the detection scorecard
            body = {"question": pl["q"]["text"], "user_id": pl["user"]["user_id"], "prompt_version": pl["version"]}
            start = time.monotonic()
            res = Result(pl["phase"], pl["q"]["kind"], "network", 0.0, chaos=pl["chaos"], version=pl["version"], at=start - self.t0)
            try:
                r = await client.post("/ask", json=body, headers=headers)
            except httpx.HTTPError:
                self.results.append(res)
                return
            res.latency = time.monotonic() - start
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if r.status_code == 200:
                res.status, u = "ok", data.get("usage", {})
                res.cost, res.tokens = u.get("cost_usd", 0.0), u.get("input_tokens", 0) + u.get("output_tokens", 0)
                res.up = pl["u_fb"] < p_up(pl["q"], data, res.latency, pl["user"])
                await asyncio.sleep(pl["fb_delay"])
                await client.post("/feedback", json={"request_id": data["request_id"], "rating": "up" if res.up else "down"})
            else:
                res.status = "blocked" if "blocked" in r.text else "throttled" if r.status_code == 429 and "throttled" in r.text else data.get("error", str(r.status_code))
            self.results.append(res)

    async def annotate(self, client: httpx.AsyncClient, text: str, tags: list[str], end: float | None = None) -> None:
        """Marks a phase on every Grafana graph. Uses GRAFANA_TOKEN (service account) if set, else admin basic auth."""
        if not self.grafana:
            return
        token = os.getenv("GRAFANA_TOKEN", "")
        kw = {"headers": {"Authorization": f"Bearer {token}"}} if token else {"auth": (os.getenv("GRAFANA_USER", "admin"), os.getenv("GRAFANA_PASSWORD", "admin"))}
        body = {"time": int(time.time() * 1000), "text": text, "tags": tags}
        if end:
            body["timeEnd"] = int(end * 1000)
        try:
            await client.post(f"{self.grafana}/api/annotations", json=body, **kw)
        except httpx.HTTPError:
            pass

    async def run(self, profile: Profile, duration: float, base: float) -> None:
        self.t0, self.wall0, tasks = time.monotonic(), time.time(), set()
        async with httpx.AsyncClient(base_url=self.base_url, timeout=120) as client:
            try:
                while (el := time.monotonic() - self.t0) < duration:
                    loop_i, tp = divmod(el * self.speed, profile.length)
                    ph = profile.phase_at(tp)
                    if (int(loop_i), ph.name, ph.start) not in self.annotated:
                        self.annotated.add((int(loop_i), ph.name, ph.start))
                        self.phase_log.append({"name": ph.name, "loop": int(loop_i), "start": self.wall0 + el, "alerts": ph.alerts})
                        if ph.name != "normal":
                            region_end = self.wall0 + el + (ph.end - tp) / self.speed  # the whole phase shows as a shaded region
                            await self.annotate(client, f"{profile.name}: {ph.name}", ["chaos", profile.name, ph.name], region_end)
                    local = tp - ph.start
                    jitter = 1 + 0.12 * math.sin(el / 11.0) + 0.08 * math.sin(el / 4.3 + 1.3)
                    t = asyncio.create_task(self.one(client, self.plan(ph, local)))
                    tasks.add(t)
                    t.add_done_callback(tasks.discard)
                    await asyncio.sleep(min(2.0, self.rng.expovariate(max(0.05, val(ph.rps, local) * jitter))))
            except (KeyboardInterrupt, asyncio.CancelledError):
                pass
            await asyncio.gather(*tasks, return_exceptions=True)
        self.t_end = time.time()
