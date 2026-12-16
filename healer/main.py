"""Healer web service: receives Grafana alert webhooks and runs the repair loop."""
from __future__ import annotations

import asyncio
import hmac
import logging

from fastapi import FastAPI, Header, HTTPException, Request

from .config import cfg
from .engine import Engine
from . import scorecard
from .registry import PLAYBOOKS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("healer")
app = FastAPI(title="LLM Flight Recorder - healer")
engine = Engine(cfg)


def _auth(authorization: str) -> None:
    if not hmac.compare_digest(authorization, f"Bearer {cfg.webhook_token}"):
        raise HTTPException(401, "bad bearer token")


@app.on_event("startup")
async def startup() -> None:
    log.info("healer ready: mode=%s playbooks=%s", cfg.mode, sorted(PLAYBOOKS))
    if cfg.webhook_token == "change-me-healer-token":
        log.warning("HEALER_TOKEN is the default; set a real one in .env")
    asyncio.create_task(_scorecard_loop())


async def _scorecard_loop() -> None:
    while True:
        try:
            await engine.refresh_scorecard()
        except Exception as exc:  # noqa: BLE001 - the scorecard must never take the healer down
            log.warning("scorecard refresh failed: %s", exc)
        await asyncio.sleep(20)


@app.get("/scorecard")
async def get_scorecard() -> dict:
    """Did an alert catch every injected fault? Per-episode time-to-detect, computed from Prometheus."""
    return {"summary": scorecard.summary(engine.scorecard), "episodes": engine.scorecard, "recent_alerts": list(engine.alert_events)[-30:]}


@app.post("/diagnose")
async def diagnose_now(alert: str, playbook: str = "", send: bool = False, at: float | None = None, authorization: str = Header(default="")) -> dict:
    """Run the diagnosis for an alert name right now (for drills and testing). send=true also delivers it to the configured channels."""
    _auth(authorization)
    d = await engine.diagnose({"alertname": alert, "playbook": playbook}, {}, at)
    if send:
        await engine.notifier.send("diagnosis", f"{alert}: diagnosis", d["text"])
    return d


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "mode": cfg.mode}


@app.post("/grafana/alerts")
async def alerts(request: Request, authorization: str = Header(default="")) -> dict:
    _auth(authorization)
    payload = await request.json()
    firing = [a for a in payload.get("alerts", []) if a.get("status") == "firing"]
    for a in firing:
        engine.record_alert(a)
    return {"handled": [await engine.handle(a) for a in firing]}


@app.post("/test/fire")
async def fire(playbook: str, authorization: str = Header(default="")) -> dict:
    """Manual drill: pretend Grafana fired the alert for this playbook."""
    _auth(authorization)
    return {"result": await engine.handle({"labels": {"alertname": f"manual:{playbook}", "playbook": playbook}})}


@app.get("/status")
async def status() -> dict:
    return engine.status()
