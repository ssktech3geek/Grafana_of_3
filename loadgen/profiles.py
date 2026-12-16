"""Traffic profiles. A profile is a list of phases; each phase sets the request rate, which faults are injected and which prompt versions run.

Numbers may be constants or functions of seconds since the phase began, which is how ramps and waves are expressed.
Profile time is compressed by --speed (speed 2 plays a 10-minute story in 5 minutes)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Union

Num = Union[float, Callable[[float], float]]


def val(x: Num, t: float) -> float:
    return float(x(t)) if callable(x) else float(x)


def ramp(a: float, b: float, dur: float) -> Callable[[float], float]:
    return lambda t: a + (b - a) * min(max(t / dur, 0.0), 1.0)


def tri(peak: float, up: float, down: float) -> Callable[[float], float]:
    """0 -> peak over `up` seconds, then back to 0 over `down` seconds."""
    return lambda t: peak * (t / up if t < up else max(0.0, 1 - (t - up) / down))


def gauss(x: float, mu: float, sd: float) -> float:
    return math.exp(-((x - mu) ** 2) / (2 * sd * sd))


@dataclass
class Phase:
    name: str
    start: float
    end: float
    rps: Num
    mix: dict[str, Num] = field(default_factory=dict)       # fault mode -> probability per request
    versions: dict[str, Num] = field(default_factory=lambda: {"v1": 1.0, "v2": 1.0})  # relative weights
    scale: Num = 1.0                                         # fault intensity (slow-down multiplier)
    alerts: str = ""                                         # what you should see


@dataclass
class Profile:
    name: str
    length: float
    phases: list[Phase]
    description: str

    def phase_at(self, t: float) -> Phase:
        return next((p for p in self.phases if p.start <= t < p.end), self.phases[-1])


def quiet(a: float, b: float, rps: Num, name: str = "normal") -> Phase:
    return Phase(name, a, b, rps)


def day_wave(base: float, day: float = 600.0) -> Callable[[float], float]:
    def rate(t: float) -> float:
        h = (t % day) / day * 24
        return base * (0.12 + 1.0 * gauss(h, 10, 1.7) + 0.85 * gauss(h, 15, 1.9) + 0.3 * gauss(h, 20, 2.2))
    return rate


SLOW = "p95 latency high (above 5 s): about 1-2 min after the slowdown passes half strength"
STORM = "Error rate spike (above 20%): about 1-2 min after the storm starts"
COST = "Token usage per request jumped (needs about 5 min of earlier traffic as baseline); watch 'Tokens per request by prompt_version'"
QUAL = "Answer quality drop (faithfulness below 0.7): about 2-4 min after the degradation passes 40%"


def build(name: str, b: float = 1.5) -> Profile:
    n = quiet
    if name == "baseline":
        return Profile(name, 600, [n(0, 600, b)], "steady traffic with small jitter")
    if name == "daily_wave":
        return Profile(name, 600, [n(0, 600, day_wave(b), "day")], "a full day in 10 minutes: morning and afternoon peaks, quiet night")
    if name == "burst":
        return Profile(name, 600, [n(0, 120, b), Phase("burst", 120, 160, 5 * b), n(160, 300, b), Phase("burst", 300, 360, 5 * b),
                                   n(360, 470, b), Phase("burst", 470, 500, 5 * b), n(500, 600, b)], "three 5x traffic spikes of 30 to 60 s")
    if name == "latency_incident":
        return Profile(name, 600, [n(0, 150, b), Phase("latency_incident", 150, 390, b, {"slow": 0.85}, scale=tri(1.0, 150, 90), alerts=SLOW), n(390, 600, b)],
                       "p95 climbs gradually, then the provider recovers")
    if name == "error_storm":
        return Profile(name, 600, [n(0, 200, b), Phase("error_storm", 200, 320, b, {"rate_limit": 0.5, "timeout": 0.4}, alerts=STORM), n(320, 600, b)],
                       "two minutes of 429 and 504 errors, then recovery")
    if name == "cost_spike":
        return Profile(name, 600, [n(0, 180, b), Phase("cost_spike", 180, 420, b, versions={"v1": 1.0, "v2": 1.0, "v3": ramp(0, 20.0, 60)}, alerts=COST), n(420, 600, b)],
                       "a verbose prompt v3 is rolled out and tokens per request jump")
    if name == "quality_regression":
        return Profile(name, 600, [n(0, 150, b), Phase("quality_regression", 150, 420, b, {"bad_retrieval": ramp(0.0, 0.8, 150)}, alerts=QUAL), n(420, 600, b)],
                       "retrieval degrades: faithfulness falls and thumbs-down rises")
    if name == "full_demo":
        return Profile(name, 600, [
            n(0, 40, b), Phase("burst", 40, 70, 5 * b), Phase("latency_incident", 70, 170, b, {"slow": 0.85}, scale=tri(1.0, 35, 65), alerts=SLOW),
            n(170, 200, b), Phase("error_storm", 200, 310, b, {"rate_limit": 0.5, "timeout": 0.4}, alerts=STORM), n(310, 340, b),
            Phase("cost_spike", 340, 450, b, versions={"v1": 1.0, "v2": 1.0, "v3": ramp(0, 20.0, 30)}, alerts=COST),
            Phase("quality_regression", 450, 570, b, {"bad_retrieval": ramp(0.0, 0.8, 45)}, alerts=QUAL), n(570, 600, b, "recovery")],
            "the 10-minute story: normal, burst, latency incident, error storm, cost spike, quality regression, recovery (about 1-2 min per incident)")
    raise ValueError(f"unknown profile {name!r}")


NAMES = ["baseline", "daily_wave", "burst", "latency_incident", "error_storm", "cost_spike", "quality_regression", "full_demo"]
