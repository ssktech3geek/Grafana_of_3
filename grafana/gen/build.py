"""python -m grafana.gen.build  -> regenerates every dashboard and alert file under grafana/provisioning/.
Env: GRAFANA_RATE_WINDOW (default 1m), GRAFANA_REFRESH (default 5s), METRIC_EXPORT_INTERVAL_MS (for the window sanity check)."""
from __future__ import annotations

from . import alerts, dashboards
from .common import check_window

if __name__ == "__main__":
    check_window()
    for fn in (dashboards.overview, dashboards.cost, dashboards.quality, dashboards.traces, dashboards.healing):
        fn()
    alerts.build()
