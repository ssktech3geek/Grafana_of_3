"""python -m grafana.gen.build  -> regenerates every dashboard and alert file under grafana/provisioning/."""
from __future__ import annotations

from . import alerts, dashboards

if __name__ == "__main__":
    for fn in (dashboards.overview, dashboards.cost, dashboards.quality, dashboards.traces, dashboards.healing):
        fn()
    alerts.build()
