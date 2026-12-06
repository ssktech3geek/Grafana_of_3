"""Playbook building blocks."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .prom import Prom


@dataclass
class Action:
    key: str
    value: Any
    why: str


@dataclass
class Diagnosis:
    summary: str                                   # one-line probable cause with the top offender
    facts: dict[str, Any] = field(default_factory=dict)
    offenders: dict[str, str] = field(default_factory=dict)
    baseline: float | None = None


@dataclass
class Playbook:
    name: str
    title: str
    diagnose: Callable[[Prom], Awaitable[Diagnosis]]
    plan: Callable[[Diagnosis], list[Action]]
    verify: Callable[[Prom, Diagnosis, int], Awaitable[bool | None]]  # True ok, False not ok, None no traffic
    trace_query: str          # TraceQL that finds the culprit traces
    wrong_span: str           # where in the trace the problem is visible
    config_keys: list[str]    # what a human would change for a permanent fix
    no_fix_reason: str        # why the system cannot repair this class of fault by itself
    lag_s: int = 180          # alert windows lag a fix: ignore re-fires this long after a verified repair
    root_cause_note: str = "" # non-empty => repair only mitigates; the provider must still fix the root cause


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"
