"""Shared helpers to generate Grafana dashboard JSON (one panel per line keeps diffs readable)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "provisioning"
DS = {"type": "prometheus", "uid": "fr-prometheus"}
TEMPO = {"type": "tempo", "uid": "fr-tempo"}
F = 'prompt_version=~"$prompt_version",model=~"$model",feature=~"$feature"'
SVC = 'resource.service.name = "llm-flight-recorder"'


def panel(pid: int, title: str, kind: str, x: int, y: int, w: int, h: int, queries: list, unit: str = "none",
          desc: str = "", decimals: int | None = None, thresholds: list | None = None) -> dict:
    targets = []
    for i, q in enumerate(queries):
        expr, legend = q if isinstance(q, tuple) else (q, "")
        targets.append({"datasource": DS, "expr": expr, "legendFormat": legend or "__auto", "refId": chr(65 + i)})
    d: dict = {"unit": unit}
    if decimals is not None:
        d["decimals"] = decimals
    if thresholds:
        d["thresholds"] = {"mode": "absolute", "steps": [{"color": c, "value": v} for v, c in thresholds]}
        d["color"] = {"mode": "thresholds"}
    p = {"id": pid, "title": title, "type": kind, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "description": desc, "targets": targets, "fieldConfig": {"defaults": d, "overrides": []}}
    p["options"] = ({"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value"} if kind == "stat"
                    else {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}})
    return p


def trace_table(pid: int, title: str, x: int, y: int, query: str, w: int = 12, h: int = 8) -> dict:
    return {"id": pid, "title": title, "type": "table", "datasource": TEMPO, "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "targets": [{"datasource": TEMPO, "queryType": "traceql", "refId": "A", "limit": 15, "tableType": "traces", "query": query}],
            "fieldConfig": {"defaults": {}, "overrides": []}, "options": {}}


class Ids:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> int:
        self.n += 1
        return self.n


def var(name: str) -> dict:
    q = f"label_values(llm_requests_total, {name})"
    return {"name": name, "label": name, "type": "query", "datasource": DS, "query": q, "definition": q, "refresh": 2,
            "includeAll": True, "multi": True, "allValue": ".*", "current": {"text": "All", "value": "$__all"}, "sort": 1}


def annotation(name: str, tag: str, color: str) -> dict:
    return {"name": name, "enable": True, "iconColor": color, "datasource": {"type": "grafana", "uid": "-- Grafana --"},
            "target": {"type": "tags", "limit": 100, "matchAny": False, "tags": [tag]}}


def write(uid: str, title: str, panels: list[dict], variables: bool = True, refresh: str = "10s") -> None:
    head = {"uid": uid, "title": title, "tags": ["flight-recorder"], "timezone": "browser", "schemaVersion": 39, "version": 1,
            "editable": True, "refresh": refresh, "time": {"from": "now-30m", "to": "now"},
            "links": [{"title": "Flight Recorder views", "type": "dashboards", "tags": ["flight-recorder"], "asDropdown": False,
                       "includeVars": False, "keepTime": True, "icon": "external link"}],
            "templating": {"list": [var(v) for v in ("prompt_version", "model", "feature")] if variables else []},
            "annotations": {"list": [annotation("Healer actions", "healer", "purple"), annotation("Chaos injected", "chaos", "orange")]}}
    body = ",\n".join("  " + json.dumps(p, separators=(",", ":")) for p in panels)
    text = json.dumps(head, indent=1)[:-2] + ',\n "panels": [\n' + body + "\n ]\n}\n"
    json.loads(text)  # fail loudly if invalid
    out = ROOT / "dashboards" / "json" / f"{uid}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out.name}: {len(panels)} panels")
