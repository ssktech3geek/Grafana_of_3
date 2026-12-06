"""Healer web service: receives Grafana alert webhooks and runs the repair loop."""
from __future__ import annotations

import hmac
import logging

from fastapi import FastAPI, Header, HTTPException, Request

from .config import cfg
from .engine import Engine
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


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "mode": cfg.mode}


@app.post("/grafana/alerts")
async def alerts(request: Request, authorization: str = Header(default="")) -> dict:
    _auth(authorization)
    payload = await request.json()
    results = [await engine.handle(a) for a in payload.get("alerts", []) if a.get("status") == "firing"]
    return {"handled": results}


@app.post("/test/fire")
async def fire(playbook: str, authorization: str = Header(default="")) -> dict:
    """Manual drill: pretend Grafana fired the alert for this playbook."""
    _auth(authorization)
    return {"result": await engine.handle({"labels": {"alertname": f"manual:{playbook}", "playbook": playbook}})}


@app.get("/status")
async def status() -> dict:
    return engine.status()
