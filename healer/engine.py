"""Detect -> diagnose -> repair -> verify -> (revert and) escalate with the exact path."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field

import httpx

from .config import Cfg
from .notify import Notifier
from . import diagnose, llm_summary, scorecard
from .report import build_escalation
from .prom import Prom, Tempo
from .registry import DASH, PLAYBOOKS
from .telemetry import HealerMetrics
from .types import Action, Diagnosis, Playbook

log = logging.getLogger("healer")


@dataclass
class Incident:
    playbook: str
    alert: str
    started: float = field(default_factory=time.time)
    state: str = "diagnosing"
    summary: str = ""
    applied: list[str] = field(default_factory=list)
    result: str = ""
    timeline: list[str] = field(default_factory=list)

    def note(self, msg: str) -> None:
        self.timeline.append(f"{time.strftime('%H:%M:%S')} {msg}")

    def view(self) -> dict:
        return {"playbook": self.playbook, "alert": self.alert, "state": self.state, "summary": self.summary,
                "applied": self.applied, "result": self.result, "age_s": int(time.time() - self.started), "timeline": self.timeline}


class Engine:
    def __init__(self, cfg: Cfg) -> None:
        self.cfg = cfg
        self.prom, self.tempo, self.notifier = Prom(cfg.prom_url), Tempo(cfg.tempo_url), Notifier(cfg)
        self.http = httpx.AsyncClient(timeout=10)
        self.active: dict[str, Incident] = {}
        self.history: deque[Incident] = deque(maxlen=50)
        self.finished_at: dict[str, float] = {}
        self.mitigated_until: dict[str, float] = {}  # a verified repair is still in force; metrics may just be lagging
        self.action_times: deque[float] = deque()
        self.metrics: HealerMetrics | None = None
        self.alert_events: deque[dict] = deque(maxlen=200)
        self.scorecard: list[dict] = []
        self.last_diag: dict[str, float] = {}
        try:
            self.metrics = HealerMetrics(cfg.otlp_endpoint, lambda: len(self.active), list(PLAYBOOKS))
        except Exception as exc:  # noqa: BLE001
            log.warning("healer metrics disabled: %s", exc)

    # ---------- alert log + scorecard ----------
    def record_alert(self, alert: dict) -> None:
        """Every firing alert is logged (metric + event list + annotation) before any repair logic runs."""
        labels = alert.get("labels", {})
        name = labels.get("alertname", "")
        self.alert_events.append({"ts": time.time(), "alert": name, "playbook": labels.get("playbook", "")})
        if self.metrics:
            self.metrics.alert_received(name)
        asyncio.create_task(self.annotate(f"alert fired: {name}", ["alert", labels.get("playbook", "")]))
        asyncio.create_task(self.diagnose_alert(alert))

    async def diagnose(self, labels: dict, annotations: dict, at: float | None = None) -> dict:
        """Rule-based diagnosis (top offender, probable cause, 3 worst traces, fix); optional LLM summary appended."""
        d = await diagnose.run(self.prom, self.tempo, self.cfg, labels, annotations, at)
        if self.cfg.diagnoser_llm:
            if summary := await llm_summary.summarize(self.cfg, d["text"]):
                d["text"] += f"\nPlain-English summary (LLM): {summary}"
        return d

    async def diagnose_alert(self, alert: dict) -> None:
        labels, name = alert.get("labels", {}), alert.get("labels", {}).get("alertname", "")
        if time.time() - self.last_diag.get(name, 0) < self.cfg.diagnosis_cooldown_s:
            return
        self.last_diag[name] = time.time()
        try:
            d = await self.diagnose(labels, alert.get("annotations", {}))
            await self.notifier.send("diagnosis", f"{name}: diagnosis", d["text"])
        except Exception as exc:  # noqa: BLE001 - a diagnosis failure must never block alert handling
            log.warning("diagnosis failed for %s: %s", name, exc)

    async def refresh_scorecard(self) -> None:
        self.scorecard = await scorecard.compute(self.prom, int(self.cfg.scorecard_hours * 3600))
        if self.metrics:
            self.metrics.set_scorecard(self.scorecard)

    # ---------- entry point ----------
    async def handle(self, alert: dict) -> str:
        labels = alert.get("labels", {})
        pb = PLAYBOOKS.get(labels.get("playbook", ""))
        if pb is None:
            await self.notifier.send("info", f"Alert without playbook: {labels.get('alertname')}", "No automatic repair exists; a human should look.")
            return "no_playbook"
        if pb.name in self.active:
            return "already_handling"
        if time.time() < self.mitigated_until.get(pb.name, 0):
            return "mitigation_active"
        if time.time() - self.finished_at.get(pb.name, 0) < self.cfg.cooldown_s:
            return "cooldown"
        inc = Incident(pb.name, labels.get("alertname", pb.title))
        self.active[pb.name] = inc
        asyncio.create_task(self._guarded(inc, pb))
        return "started"

    async def _guarded(self, inc: Incident, pb: Playbook) -> None:
        try:
            await self._run(inc, pb)
        except Exception as exc:  # noqa: BLE001
            log.exception("healer crashed on %s", pb.name)
            await self._escalate(inc, pb, Diagnosis("healer internal error"), f"the healer itself failed: {exc}")
        finally:
            self.active.pop(pb.name, None)
            self.finished_at[pb.name] = time.time()
            self.history.append(inc)

    # ---------- the loop ----------
    async def _run(self, inc: Incident, pb: Playbook) -> None:
        diag = await pb.diagnose(self.prom)
        inc.summary = diag.summary
        actions = pb.plan(diag)
        inc.note(f"diagnosis: {diag.summary}; plan: {[a.key for a in actions] or 'none'}")
        if not actions:
            return await self._escalate(inc, pb, diag, pb.no_fix_reason)
        plan_txt = "; ".join(f"{a.key}={a.value} ({a.why})" for a in actions)
        if self.cfg.mode != "act":
            inc.state, inc.result = "dry_run", "dry_run"
            await self.notifier.send("dry_run", f"{pb.title}: would repair", f"Cause: {diag.summary}\nWould apply: {plan_txt}\nSet HEALER_MODE=act to enable.")
            return self._count(pb, "dry_run")
        cutoff = time.time() - 3600
        while self.action_times and self.action_times[0] < cutoff:
            self.action_times.popleft()
        if len(self.action_times) + len(actions) > self.cfg.max_actions_per_hour:
            return await self._escalate(inc, pb, diag, "the healer hit its hourly action limit (safety rail)")
        await self.notifier.send("info", f"{pb.title}: repairing", f"Cause: {diag.summary}\nApplying: {plan_txt}")
        inc.state = "acting"
        for a in actions:
            if await self._apply(pb, a):
                inc.applied.append(a.key)
                self.action_times.append(time.time())
            else:
                await self._revert(pb, inc)
                return await self._escalate(inc, pb, diag, f"could not apply override '{a.key}' on the app")
        await self._annotate(f"healer applied {inc.applied}", pb)
        inc.state = "verifying"
        window = max(15, int(self.cfg.settle_s * 0.7))
        for attempt in (1, 2):
            await asyncio.sleep(self.cfg.settle_s)
            ok = await pb.verify(self.prom, diag, window)
            inc.note(f"verify #{attempt}: {ok}")
            if ok is not None:
                break
        if ok is True:
            return await self._recovered(inc, pb, diag)
        if ok is None:
            inc.state = inc.result = "inconclusive"
            await self.notifier.send("info", f"{pb.title}: repair applied, no traffic to verify", "Overrides stay until they expire on their own.")
            return self._count(pb, "inconclusive")
        await self._revert(pb, inc)
        await self._escalate(inc, pb, diag, f"the repair ({', '.join(inc.applied)}) did not bring the metric back; it was reverted")

    async def _recovered(self, inc: Incident, pb: Playbook, diag: Diagnosis) -> None:
        secs = time.time() - inc.started
        result = "mitigated" if pb.root_cause_note else "healed"
        inc.state = inc.result = result
        self.mitigated_until[pb.name] = time.time() + pb.lag_s
        await self.notifier.send(result, f"{pb.title}: {result} in {secs:.0f}s",
                                 f"Cause: {diag.summary}\nApplied: {inc.applied} (auto-expire in {self.cfg.override_ttl_s / 60:.0f} min)\nVerified: the metric is back to normal.")
        await self._annotate(f"healer {result}: {pb.name} in {secs:.0f}s", pb)
        self._count(pb, result, secs)
        if pb.root_cause_note:
            await self._escalate(inc, pb, diag, pb.root_cause_note, mitigated=True)

    # ---------- helpers ----------
    async def annotate(self, text: str, tags: list[str]) -> None:
        """Grafana annotation; GRAFANA_TOKEN (service account) preferred, admin basic auth as fallback."""
        kw = {"headers": {"Authorization": f"Bearer {self.cfg.grafana_token}"}} if self.cfg.grafana_token else {"auth": (self.cfg.grafana_user, self.cfg.grafana_password)}
        try:
            await self.http.post(f"{self.cfg.grafana_url}/api/annotations", json={"time": int(time.time() * 1000), "text": text, "tags": tags}, **kw)
        except httpx.HTTPError:
            pass

    def _count(self, pb: Playbook, result: str, secs: float | None = None) -> None:
        if self.metrics:
            self.metrics.incident(pb.name, result, secs)

    async def _apply(self, pb: Playbook, a: Action) -> bool:
        try:
            r = await self.http.put(f"{self.cfg.app_url}/admin/overrides", headers={"X-Admin-Token": self.cfg.admin_token},
                                    json={"key": a.key, "value": a.value, "ttl_s": self.cfg.override_ttl_s, "reason": f"healer:{pb.name}: {a.why}"})
            ok = r.status_code == 200
        except httpx.HTTPError as exc:
            log.warning("apply failed: %s", exc)
            ok = False
        if self.metrics:
            self.metrics.action(pb.name, a.key, "applied" if ok else "failed")
        return ok

    async def _revert(self, pb: Playbook, inc: Incident) -> None:
        for key in inc.applied:
            try:
                await self.http.delete(f"{self.cfg.app_url}/admin/overrides/{key}", headers={"X-Admin-Token": self.cfg.admin_token})
                if self.metrics:
                    self.metrics.action(pb.name, key, "reverted")
            except httpx.HTTPError as exc:
                log.warning("revert failed: %s", exc)
        inc.note(f"reverted {inc.applied}")

    async def _annotate(self, text: str, pb: Playbook) -> None:
        try:
            await self.annotate(text, ["healer", pb.name])
        except httpx.HTTPError:
            pass

    async def _escalate(self, inc: Incident, pb: Playbook, diag: Diagnosis, reason: str, mitigated: bool = False) -> None:
        traces = await self.tempo.search(pb.trace_query, 3)
        text = build_escalation(self.cfg, DASH.get(pb.name, "fr-overview"), pb, diag, reason, inc.applied, traces)
        if not mitigated:
            inc.state, inc.result = "escalated", "escalated"
            self._count(pb, "escalated")
        await self.notifier.send("escalation", f"{pb.title}: " + ("root cause still needs you" if mitigated else "could not self-heal"), text)

    def status(self) -> dict:
        return {"mode": self.cfg.mode, "settle_s": self.cfg.settle_s, "cooldown_s": self.cfg.cooldown_s,
                "active": [i.view() for i in self.active.values()], "history": [i.view() for i in self.history],
                "notifications": list(self.notifier.entries)[-20:]}
