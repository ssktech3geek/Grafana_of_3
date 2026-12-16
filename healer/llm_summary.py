"""Optional plain-English summary of a rule-based diagnosis (DIAGNOSER_LLM=true). Only the diagnosis text is sent, never secrets."""
from __future__ import annotations

import logging

import httpx

from .config import Cfg

log = logging.getLogger("healer")
SYSTEM = ("You are an on-call SRE assistant. Rewrite the diagnosis below in at most 3 short sentences for a non-expert: what is wrong, "
          "who or what is causing it, and the first thing to check. Do not invent facts that are not in the text.")


async def summarize(cfg: Cfg, text: str) -> str:
    if cfg.llm_provider == "mock" or not cfg.llm_base_url or not cfg.llm_model:
        return ""
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(f"{cfg.llm_base_url.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {cfg.llm_api_key}"} if cfg.llm_api_key else {},
                             json={"model": cfg.llm_model, "max_tokens": 200, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text[:3000]}]})
            r.raise_for_status()
            return (r.json()["choices"][0]["message"]["content"] or "").strip()
    except Exception as exc:  # noqa: BLE001 - the rule-based diagnosis is already complete without it
        log.warning("LLM summary skipped: %s", exc)
        return ""
