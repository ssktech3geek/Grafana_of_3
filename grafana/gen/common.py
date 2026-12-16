"""Shared helpers to generate Grafana dashboard JSON. Tunables come from env vars so you can retune without editing code:
  GRAFANA_RATE_WINDOW (default 1m)  window for rate()/quantile panels. Rule of thumb: at least 4 x METRIC_EXPORT_INTERVAL_MS.
                                    Shorter = incidents show sooner but graphs are noisier; longer = smoother but slower to react.
  GRAFANA_REFRESH (default 5s)      dashboard auto-refresh."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "provisioning"
W = os.getenv("GRAFANA_RATE_WINDOW", "1m")
REFRESH = os.getenv("GRAFANA_REFRESH", "5s")
DS = {"type": "prometheus", "uid": "fr-prometheus"}
TEMPO = {"type": "tempo", "uid": "fr-tempo"}
F = 'prompt_version=~"$prompt_version",model=~"$model",feature=~"$feature",user_id=~"$user_id"'
SVC = 'resource.service.name = "llm-flight-recorder"'
VARS = ("prompt_version", "model", "feature", "user_id")


def window_seconds(w: str) -> int:
    n, unit = int(w[:-1]), w[-1]
    return n * {"s": 1, "m": 60, "h": 3600}[unit]


def check_window() -> None:
    export = int(os.getenv("METRIC_EXPORT_INTERVAL_MS", "5000")) / 1000
    if window_seconds(W) < 4 * export:
        print(f"WARNING: GRAFANA_RATE_WINDOW={W} is shorter than 4 x the {export:.0f}s metric export interval; rate() panels will be gappy.")


def panel(pid: int, title: str, kind: str, x: int, y: int, w: int, h: int, queries: list, unit: str = "none",
          desc: str = "", decimals: int | None = None, thresholds: list | None = None, stack: bool = False) -> dict:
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
    if stack:
        d["custom"] = {"stacking": {"mode": "normal"}, "fillOpacity": 35}
    p = {"id": pid, "title": title, "type": kind, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "description": desc, "targets": targets, "fieldConfig": {"defaults": d, "overrides": []}}
    if kind == "stat":
        p["options"] = {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value"}
    elif kind == "table":
        for t in targets:
            t.update({"format": "table", "instant": True})
        p["transformations"] = [{"id": "organize", "options": {"excludeByName": {"Time": True, "__name__": True, "job": True, "instance": True}}}]
        p["options"] = {"showHeader": True}
    elif kind == "bargauge":
        p["options"] = {"reduceOptions": {"calcs": ["lastNotNull"]}, "orientation": "horizontal", "displayMode": "gradient"}
    else:
        p["options"] = {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}}
    return p


def trace_table(pid: int, title: str, x: int, y: int, query: str, w: int = 12, h: int = 8) -> dict:
    return {"id": pid, "title": title, "type": "table", "datasource": TEMPO, "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "targets": [{"datasource": TEMPO, "queryType": "traceql", "refId": "A", "limit": 15, "tableType": "traces", "query": query}],
            "fieldConfig": {"defaults": {}, "overrides": []}, "options": {}}


class Layout:
    """Places panels left to right, wrapping at 24 columns, grouped under row headers."""

    def __init__(self) -> None:
        self.n, self.x, self.y, self.rowh, self.panels = 0, 0, 0, 0, []

    def _newline(self) -> None:
        if self.x:
            self.y, self.x, self.rowh = self.y + self.rowh, 0, 0

    def row(self, title: str) -> None:
        self._newline()
        self.n += 1
        self.panels.append({"id": self.n, "type": "row", "title": title, "collapsed": False, "panels": [], "gridPos": {"h": 1, "w": 24, "x": 0, "y": self.y}})
        self.y += 1

    def add(self, title: str, kind: str, w: int, h: int, queries: list, **kw) -> None:
        if self.x + w > 24:
            self._newline()
        self.n += 1
        self.panels.append(panel(self.n, title, kind, self.x, self.y, w, h, queries, **kw))
        self.x += w
        self.rowh = max(self.rowh, h)

    def trace(self, title: str, query: str, w: int = 12, h: int = 8) -> None:
        if self.x + w > 24:
            self._newline()
        self.n += 1
        self.panels.append(trace_table(self.n, title, self.x, self.y, query, w, h))
        self.x += w
        self.rowh = max(self.rowh, h)


def var(name: str) -> dict:
    q = f"label_values(llm_requests_total, {name})"
    return {"name": name, "label": name, "type": "query", "datasource": DS, "query": q, "definition": q, "refresh": 2,
            "includeAll": True, "multi": True, "allValue": ".*", "current": {"text": "All", "value": "$__all"}, "sort": 1}


def textbox(name: str, label: str) -> dict:
    return {"name": name, "label": label, "type": "textbox", "query": "", "current": {"text": "", "value": ""}, "options": [{"selected": True, "text": "", "value": ""}]}


def annotation(name: str, tag: str, color: str) -> dict:
    return {"name": name, "enable": True, "iconColor": color, "datasource": {"type": "grafana", "uid": "-- Grafana --"},
            "target": {"type": "tags", "limit": 100, "matchAny": False, "tags": [tag]}}


def write(uid: str, title: str, panels: list[dict], variables: bool = True, extra_vars: list[dict] | None = None, refresh: str | None = None) -> None:
    templ = ([var(v) for v in VARS] if variables else []) + (extra_vars or [])
    head = {"uid": uid, "title": title, "tags": ["flight-recorder"], "timezone": "browser", "schemaVersion": 39, "version": 1,
            "editable": True, "refresh": refresh or REFRESH, "time": {"from": "now-30m", "to": "now"},
            "links": [{"title": "Flight Recorder views", "type": "dashboards", "tags": ["flight-recorder"], "asDropdown": False,
                       "includeVars": False, "keepTime": True, "icon": "external link"}],
            "templating": {"list": templ},
            "annotations": {"list": [annotation("Chaos injected", "chaos", "orange"), annotation("Alerts fired", "alert", "blue"), annotation("Healer actions", "healer", "purple")]}}
    body = ",\n".join("  " + json.dumps(p, separators=(",", ":")) for p in panels)
    text = json.dumps(head, indent=1)[:-2] + ',\n "panels": [\n' + body + "\n ]\n}\n"
    json.loads(text)  # fail loudly if invalid
    used = set(re.findall(r"\$([a-z_]+)", body)) - {"__range", "__rate_interval", "__all"}
    undefined = used - {t["name"] for t in templ}
    if undefined:
        raise SystemExit(f"{uid}: queries use undefined variables {sorted(undefined)}")
    out = ROOT / "dashboards" / "json" / f"{uid}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out.name}: {sum(p['type'] != 'row' for p in panels)} panels, {sum(p['type'] == 'row' for p in panels)} rows, {len(templ)} variables")
