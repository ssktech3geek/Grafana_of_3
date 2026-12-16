"""Notifications: always logged + kept for /status; optionally relayed to Discord and/or Slack."""
from __future__ import annotations

import logging
import time
from collections import deque

import httpx

from .config import Cfg

log = logging.getLogger("healer")
ICON = {"diagnosis": "[DIAGNOSIS]", "info": "[INFO]", "dry_run": "[DRY-RUN]", "healed": "[HEALED]", "mitigated": "[MITIGATED]", "escalation": "[NEEDS HUMAN]"}


class Notifier:
    def __init__(self, cfg: Cfg) -> None:
        self.cfg = cfg
        self.entries: deque[dict] = deque(maxlen=100)
        self.http = httpx.AsyncClient(timeout=8)

    async def send(self, kind: str, title: str, body: str) -> None:
        self.entries.append({"ts": int(time.time()), "kind": kind, "title": title, "body": body})
        text = f"{ICON.get(kind, '')} {title}\n{body}"
        log.info("NOTIFY %s", text.replace("\n", " | ")[:300])
        sent = False
        for url, payload in ((self.cfg.discord_url, {"content": text[:1900]}), (self.cfg.slack_url, {"text": text[:3500]}),
                             (f"{self.cfg.telegram_api}/bot{self.cfg.telegram_token}/sendMessage" if self.cfg.telegram_token and self.cfg.telegram_chat else "",
                              {"chat_id": self.cfg.telegram_chat, "text": text[:4000], "disable_web_page_preview": True})):
            if not url:
                continue
            sent = True
            try:
                resp = await self.http.post(url, json=payload)
                if resp.status_code >= 400:
                    log.warning("notification channel returned %s: %s", resp.status_code, resp.text[:120])
            except Exception as exc:  # noqa: BLE001 - a dead webhook must never break healing
                log.warning("webhook delivery failed: %s", exc)
        if not sent:
            print(f"\n{text}\n", flush=True)  # no chat channel configured: print the full message to the console
