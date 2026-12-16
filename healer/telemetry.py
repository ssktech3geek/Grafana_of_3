"""The healer reports its own metrics (OTLP) so healing is visible on the dashboard."""
from __future__ import annotations

import logging

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.metrics import Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from .scorecard import ALERTS

log = logging.getLogger("healer")


class HealerMetrics:
    def __init__(self, otlp_endpoint: str, active_fn, playbooks: list[str]) -> None:
        reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=f"{otlp_endpoint.rstrip('/')}/v1/metrics"),
                                               export_interval_millis=5000)
        provider = MeterProvider(resource=Resource.create({"service.name": "llm-healer"}), metric_readers=[reader])
        m = provider.get_meter("llm-healer")
        self.actions = m.create_counter("healer_actions", description="Overrides applied by outcome")
        self.incidents = m.create_counter("healer_incidents", description="Incidents by final result")
        self.recover = m.create_histogram("healer_time_to_recover", unit="s", description="Detection to verified recovery",
                                          explicit_bucket_boundaries_advisory=[5, 10, 20, 30, 60, 90, 120, 180, 300, 600])
        for pb in playbooks:  # a new series that starts at 1 shows increase()=0, so start every series at 0
            for result in ("healed", "mitigated", "escalated", "dry_run", "inconclusive"):
                self.incidents.add(0, {"playbook": pb, "result": result})
        self.alerts = m.create_counter("healer_alerts_received", description="Firing alerts delivered by Grafana, by alert name")
        for name in ALERTS:
            self.alerts.add(0, {"alertname": name})
        self._episodes: list[dict] = []
        m.create_observable_gauge("healer_time_to_detect_seconds", callbacks=[self._ttd], description="Seconds from fault injection to the alert, per episode")
        m.create_observable_gauge("healer_fault_detected", callbacks=[self._detected], description="1 if an alert caught the injected fault, else 0")
        m.create_observable_gauge("healer_detection_coverage", callbacks=[self._coverage], description="Percent of injected fault episodes that an alert caught")
        m.create_observable_gauge("healer_active_incidents", callbacks=[lambda _: [Observation(active_fn())]])

    def alert_received(self, name: str) -> None:
        self.alerts.add(1, {"alertname": name})

    def set_scorecard(self, episodes: list[dict]) -> None:
        self._episodes = episodes[-20:]

    def _ttd(self, _):
        return [Observation(e["ttd"], {"fault": e["fault"], "alert": e["alert"], "episode": e["label"]}) for e in self._episodes if e["detected"]]

    def _detected(self, _):
        return [Observation(1 if e["detected"] else 0, {"fault": e["fault"], "episode": e["label"]}) for e in self._episodes if e["expected"]]

    def _coverage(self, _):
        scored = [e for e in self._episodes if e["expected"]]
        return [Observation(100 * sum(e["detected"] for e in scored) / len(scored))] if scored else []

    def action(self, playbook: str, key: str, outcome: str) -> None:
        self.actions.add(1, {"playbook": playbook, "action": key, "outcome": outcome})

    def incident(self, playbook: str, result: str, seconds: float | None = None) -> None:
        self.incidents.add(1, {"playbook": playbook, "result": result})
        if seconds is not None and result in {"healed", "mitigated"}:
            self.recover.record(seconds, {"playbook": playbook, "result": result})
