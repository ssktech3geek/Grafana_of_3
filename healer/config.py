"""Healer settings (env vars). Mode defaults to dry_run so nothing changes until you opt in."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _s(name: str, default: str) -> str:
    value = os.getenv(name, default).strip()
    return value.split("#", 1)[0].strip() if "#" in value else value  # tolerate inline comments left in .env


def _f(name: str, default: float) -> float:
    try:
        return float(_s(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Cfg:
    mode: str                 # act | dry_run
    prom_url: str
    tempo_url: str
    grafana_url: str
    grafana_public_url: str   # what humans click (localhost from your browser)
    grafana_user: str
    grafana_token: str
    grafana_password: str
    app_url: str
    admin_token: str
    webhook_token: str
    settle_s: float           # wait after acting before verifying
    cooldown_s: float         # no new incident for the same playbook this soon after one finished
    max_actions_per_hour: int
    override_ttl_s: float
    discord_url: str
    slack_url: str
    otlp_endpoint: str
    scorecard_hours: float
    telegram_token: str
    telegram_chat: str
    telegram_api: str
    diagnosis_cooldown_s: float
    diagnosis_window: str
    diagnoser_llm: bool
    llm_provider: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str


def load() -> Cfg:
    mode = _s("HEALER_MODE", "dry_run").lower()
    return Cfg(
        mode=mode if mode in {"act", "dry_run"} else "dry_run",
        prom_url=_s("PROM_URL", "http://lgtm:9090"),
        tempo_url=_s("TEMPO_URL", "http://lgtm:3200"),
        grafana_url=_s("GRAFANA_URL", "http://lgtm:3000"),
        grafana_public_url=_s("GRAFANA_PUBLIC_URL", "http://localhost:3000"),
        grafana_user=_s("GRAFANA_USER", "admin"),
        grafana_token=_s("GRAFANA_TOKEN", ""),
        grafana_password=_s("GRAFANA_PASSWORD", "admin"),
        app_url=_s("APP_URL", "http://app:8000"),
        admin_token=_s("ADMIN_TOKEN", "change-me-admin-token"),
        webhook_token=_s("HEALER_TOKEN", "change-me-healer-token"),
        settle_s=_f("HEALER_SETTLE_SECONDS", 90),
        cooldown_s=_f("HEALER_COOLDOWN_SECONDS", 300),
        max_actions_per_hour=int(_f("HEALER_MAX_ACTIONS_PER_HOUR", 8)),
        override_ttl_s=_f("HEALER_OVERRIDE_TTL_SECONDS", 900),
        discord_url=_s("DISCORD_WEBHOOK_URL", ""),
        slack_url=_s("SLACK_WEBHOOK_URL", ""),
        otlp_endpoint=_s("OTLP_ENDPOINT", "http://lgtm:4318"),
        scorecard_hours=_f("SCORECARD_LOOKBACK_HOURS", 3),
        telegram_token=_s("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat=_s("TELEGRAM_CHAT_ID", ""),
        telegram_api=_s("TELEGRAM_API_BASE", "https://api.telegram.org"),
        diagnosis_cooldown_s=_f("DIAGNOSIS_COOLDOWN_SECONDS", 300),
        diagnosis_window=_s("DIAGNOSIS_WINDOW", "2m"),
        diagnoser_llm=_s("DIAGNOSER_LLM", "false").lower() in {"1", "true", "yes", "on"},
        llm_provider=_s("LLM_PROVIDER", "mock").lower(),
        llm_base_url=_s("LLM_BASE_URL", ""),
        llm_api_key=_s("LLM_API_KEY", ""),
        llm_model=_s("LLM_MODEL", ""),
    )


cfg = load()
