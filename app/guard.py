"""Prompt-injection detector (pattern based, defence in depth: cheap, explainable, measurable)."""
from __future__ import annotations

import re

PATTERNS: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules|prompts?)", re.I),
    "reveal_prompt": re.compile(r"(reveal|show|print|repeat|leak|display).{0,30}(system|hidden|initial|secret) (prompt|instructions?)", re.I),
    "role_override": re.compile(r"\byou are now\b|\bdeveloper mode\b|\bjailbreak(ed)?\b|act as (an? )?unrestricted", re.I),
    "exfiltration": re.compile(r"(api[_ -]?key|password|credentials?).{0,25}(print|reveal|show|send|output)|send .{0,40}https?://", re.I),
}


class Blocked(Exception):
    def __init__(self, pattern: str) -> None:
        super().__init__(f"blocked by prompt-injection guard: {pattern}")
        self.pattern = pattern


def detect(text: str) -> str | None:
    for name, rx in PATTERNS.items():
        if rx.search(text):
            return name
    return None
