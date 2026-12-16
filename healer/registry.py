from __future__ import annotations

from .pb_cost_quality import COST, QUALITY
from .pb_runtime import ERRORS, LATENCY, SECURITY
from .types import Playbook

DASH = {"errors": "fr-overview", "latency": "fr-overview", "cost_guard": "fr-cost", "quality": "fr-quality", "security": "fr-quality"}
PLAYBOOKS: dict[str, Playbook] = {p.name: p for p in (ERRORS, LATENCY, COST, QUALITY, SECURITY)}
