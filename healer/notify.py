"""Notifications: always logged + kept for /status; optionally relayed to Discord and/or Slack."""
from __future__ import annotations

import logging
import time
from collections import deque

import httpx

from .config import Cfg

log = logging.getLogger("healer")
ICON = {"info": "[INFO]", "dry_run": "[DRY-RUN]", "healed": "[HEALED]", "mitigated": "[MITIGATED]", "escalation": "[NEEDS HUMAN]"}


class Notifier:
    def __init__(self, cfg: Cfg) -> None:
        self.cfg = cfg
        self.entries: deque[dict] = deque(maxlen=100)
        self.http = httpx.AsyncClient(timeout=8)

    async def send(self, kind: str, title: str, body: str) -> None:
        self.entries.append({"ts": int(time.time()), "kind": kind, "title": title, "body": body})
        text = f"{ICON.get(kind, '')} {title}\n{body}"
        log.warning("NOTIFY %s", text.replace("\n", " | ")[:400])
        for url, payload in ((self.cfg.discord_url, {"content": text[:1900]}), (self.cfg.slack_url, {"text": text[:3500]})):
            if not url:
                continue
            try:
                await self.http.post(url, json=payload)
            except Exception as exc:  # noqa: BLE001 - a dead webhook must never break healing
                log.warning("webhook delivery failed: %s", exc)
