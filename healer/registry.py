from __future__ import annotations

from .pb_cost_quality import COST, QUALITY
from .pb_runtime import ERRORS, LATENCY, SECURITY
from .pb_scenarios import FALLBACK, GROUNDING, LOOP, PROMPT_SIZE
from .types import Playbook

PLAYBOOKS: dict[str, Playbook] = {p.name: p for p in (ERRORS, LATENCY, COST, QUALITY, SECURITY,
                                                        FALLBACK, GROUNDING, LOOP, PROMPT_SIZE)}
