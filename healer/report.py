"""Builds the human-readable escalation: the EXACT path from symptom to fault."""
from __future__ import annotations

import json
import urllib.parse

from .config import Cfg
from .types import Diagnosis, Playbook


def trace_link(cfg: Cfg, trace_id: str) -> str:
    panes = {"a": {"datasource": "fr-tempo", "queries": [{"refId": "A", "datasource": {"type": "tempo", "uid": "fr-tempo"},
                                                          "queryType": "traceql", "query": trace_id}]}}
    return f"{cfg.grafana_public_url}/explore?schemaVersion=1&orgId=1&panes={urllib.parse.quote(json.dumps(panes))}"


def build_escalation(cfg: Cfg, dashboard: str, pb: Playbook, diag: Diagnosis, reason: str, tried: list[str], traces: list[dict]) -> str:
    lines = [f"What happened: {diag.summary}", f"Why a human is needed: {reason}", "", "Exact path to the fault:",
             f"  1. Dashboard: {cfg.grafana_public_url}/d/{dashboard}", "  2. Culprit traces (TraceQL in Explore > FR Tempo): " + pb.trace_query]
    for t in traces:
        lines.append(f"     - {t.get('rootTraceName', 'trace')} {t.get('durationMs', '?')}ms {trace_link(cfg, t['traceID'])}")
    if not traces:
        lines.append("     (no trace returned by Tempo; run the TraceQL above)")
    lines += [f"  3. Look at: {pb.wrong_span}", f"  4. Permanent fix lives in: {', '.join(pb.config_keys)}"]
    if diag.offenders:
        lines.append(f"  Top offender: {diag.offenders}")
    if diag.facts:
        lines.append(f"  Numbers: {diag.facts}")
    lines.append(f"System already tried: {tried or 'nothing'}")
    return "\n".join(lines)
