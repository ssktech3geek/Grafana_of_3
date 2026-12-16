"""Central configuration. Every knob comes from environment variables (or .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _s(name: str, default: str) -> str:
    value = os.getenv(name, default).strip()
    return value.split("#", 1)[0].strip() if "#" in value else value  # tolerate inline comments left in .env


def _b(name: str, default: bool) -> bool:
    return _s(name, str(default)).lower() in {"1", "true", "yes", "on"}


def _f(name: str, default: float) -> float:
    try:
        return float(_s(name, str(default)))
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(_s(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    service_name: str
    environment: str
    telemetry_enabled: bool
    otlp_endpoint: str
    llm_provider: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_fallback_model: str
    llm_reasoning_effort: str
    auto_fallback: bool
    retry_backoff_s: float
    admin_token: str
    guard_mode: str
    strict_grounding: bool
    max_context_chars: int
    llm_temperature: float
    llm_timeout_s: float
    llm_max_retries: int
    max_output_tokens: int
    judge_mode: str
    judge_model: str
    judge_sample_rate: float
    embeddings: str
    chroma_path: str
    top_k: int
    min_similarity: float
    low_similarity: float
    metric_export_ms: int
    prompt_version: str
    telemetry_content: str
    telemetry_max_chars: int
    metric_user_id: bool
    budget_daily_usd: float
    chaos_enabled: bool
    demo_mode: bool
    chaos_token: str
    rate_limit_per_min: int
    drill_seconds: int
    drill_cooldown_s: int
    chaos_slow_seconds: float
    chaos_rate_limit_p: float
    max_loop_iterations: int
    default_price_in: float
    default_price_out: float

    @property
    def is_mock(self) -> bool:
        return self.llm_provider == "mock"


def load() -> Settings:
    provider = _s("LLM_PROVIDER", "mock").lower()
    model = _s("LLM_MODEL", "") or ("mock-llm" if provider == "mock" else "gemini-3.8-flash")
    emb = _s("EMBEDDINGS", "default").lower()
    return Settings(
        service_name=_s("SERVICE_NAME", "llm-flight-recorder"),
        environment=_s("ENVIRONMENT", "demo"),
        telemetry_enabled=_b("TELEMETRY_ENABLED", True),
        otlp_endpoint=_s("OTLP_ENDPOINT", "http://localhost:4318"),
        llm_provider=provider,
        llm_base_url=_s("LLM_BASE_URL", ""),
        llm_api_key=_s("LLM_API_KEY", ""),
        llm_model=model,
        llm_fallback_model=_s("LLM_FALLBACK_MODEL", "") or ("mock-llm-lite" if provider == "mock" else ""),
        llm_reasoning_effort=_s("LLM_REASONING_EFFORT", ""),
        auto_fallback=_b("AUTO_FALLBACK", False),
        retry_backoff_s=_f("RETRY_BACKOFF_S", 0.4),
        admin_token=_s("ADMIN_TOKEN", "change-me-admin-token"),
        guard_mode=_s("GUARD_MODE", "flag").lower(),
        strict_grounding=_b("STRICT_GROUNDING", False),
        max_context_chars=_i("MAX_CONTEXT_CHARS", 0),
        llm_temperature=_f("LLM_TEMPERATURE", 0.2),
        llm_timeout_s=_f("LLM_TIMEOUT_S", 30),
        llm_max_retries=_i("LLM_MAX_RETRIES", 2),
        max_output_tokens=_i("MAX_OUTPUT_TOKENS", 500),
        judge_mode=_s("JUDGE_MODE", "auto").lower(),
        judge_model=_s("JUDGE_MODEL", "") or model,
        judge_sample_rate=_f("JUDGE_SAMPLE_RATE", 0.2),
        embeddings=emb,
        chroma_path=_s("CHROMA_PATH", "./.chroma"),
        top_k=_i("TOP_K", 4),
        min_similarity=_f("MIN_SIMILARITY", 0.12 if emb == "hash" else 0.30),
        low_similarity=_f("LOW_SIMILARITY", 0.18 if emb == "hash" else 0.45),
        metric_export_ms=_i("METRIC_EXPORT_INTERVAL_MS", 5000),
        prompt_version=_s("PROMPT_VERSION", "v1"),
        telemetry_content=_s("TELEMETRY_CONTENT", "truncate").lower(),
        telemetry_max_chars=_i("TELEMETRY_MAX_CHARS", 200),
        metric_user_id=_b("METRIC_USER_ID", True),
        budget_daily_usd=_f("BUDGET_DAILY_USD", 5.0),
        chaos_enabled=_b("CHAOS_ENABLED", True),
        demo_mode=_b("DEMO_MODE", False),
        chaos_token=_s("CHAOS_TOKEN", ""),
        rate_limit_per_min=_i("RATE_LIMIT_PER_MIN", 0),
        drill_seconds=_i("DRILL_SECONDS", 240),
        drill_cooldown_s=_i("DRILL_COOLDOWN_SECONDS", 240),
        chaos_slow_seconds=_f("CHAOS_SLOW_SECONDS", 8.0),
        chaos_rate_limit_p=_f("CHAOS_RATE_LIMIT_P", 0.85),
        max_loop_iterations=_i("MAX_LOOP_ITERATIONS", 8),
        default_price_in=_f("DEFAULT_PRICE_IN", 0.15),
        default_price_out=_f("DEFAULT_PRICE_OUT", 0.60),
    )


settings = load()
