"""Static name check (no Docker needed): every metric and label used by dashboards and alerts must really be produced by the code.

  python scripts/check_names.py
Reads instruments from app/metrics.py and healer/telemetry.py, applies the OTel -> Prometheus naming rules
(counter -> _total, unit "s" -> _seconds, histogram -> _bucket/_sum/_count) and checks grafana/provisioning/**."""
import glob
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BUILTIN_LABELS = {"le", "job", "instance", "__name__"}
HEALER_LABELS = {"playbook", "action", "outcome", "result", "fault", "alert", "episode", "alertname"}


def instruments() -> tuple[set[str], set[str]]:
    names: set[str] = set()
    labels = set(HEALER_LABELS) | BUILTIN_LABELS | {"prompt_version", "model", "feature", "user_id"}
    for f in ("app/metrics.py", "healer/telemetry.py"):
        src = (ROOT / f).read_text(encoding="utf-8")
        for kind, name, rest in re.findall(r'create_(counter|histogram|observable_gauge)\(\s*"([a-z_]+)"([^)]*)\)', src):
            base = name + ("_seconds" if 'unit="s"' in rest else "")
            names |= {base + "_total"} if kind == "counter" else {base + s for s in ("_bucket", "_sum", "_count")} if kind == "histogram" else {name}
        for call in re.findall(r"attrs\(([^)]*)\)", src):
            labels |= set(re.findall(r"(\w+)=", call))
    return names, labels


def exprs() -> list[tuple[str, str]]:
    out = []
    for f in sorted(glob.glob(str(ROOT / "grafana/provisioning/dashboards/json/*.json"))):
        for p in json.loads(Path(f).read_text(encoding="utf-8"))["panels"]:
            out += [(f"{Path(f).stem}: {p['title']}", t["expr"]) for t in p.get("targets", []) if "expr" in t]
    for f in sorted(glob.glob(str(ROOT / "grafana/provisioning/alerting/alerts-*.yaml"))):
        for g in yaml.safe_load(Path(f).read_text(encoding="utf-8"))["groups"]:
            out += [(f"alert: {r['title']}", r["data"][0]["model"]["expr"]) for r in g["rules"]]
    return out


def main() -> int:
    names, labels = instruments()
    bad, checked = [], 0
    for where, expr in exprs():
        for m in re.findall(r"\b((?:llm|rag|healer)_[a-z_]+)", expr):
            checked += 1
            if m not in names:
                bad.append(f"{where}: unknown metric {m}")
        used = set()
        for sel in re.findall(r"\{([^{}]*)\}", expr):
            used |= set(re.findall(r"([a-z_]+)\s*(?:=~|!=|!~|=)", sel))
        for by in re.findall(r"by \(([^)]*)\)", expr):
            used |= {x.strip() for x in by.split(",") if x.strip()}
        for lab in used - labels:
            bad.append(f"{where}: unknown label {lab}")
    for b in bad:
        print("FAIL", b)
    print(f"checked {len(exprs())} expressions, {checked} metric references, {len(names)} known metric names, {len(labels)} known labels")
    print("NAMES OK" if not bad else f"{len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
