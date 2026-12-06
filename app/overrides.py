"""Runtime overrides: validated, expiring config changes. This is the healer's ONLY lever on the app."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from .prompts import PROMPTS

log = logging.getLogger("flight_recorder")


def _num(lo: float, hi: float, cast: Callable[[Any], Any]) -> Callable[[Any], Any]:
    def check(v: Any) -> Any:
        x = cast(v)
        if not lo <= x <= hi:
            raise ValueError(f"must be between {lo} and {hi}")
        return x
    return check


def _choice(options: set[str]) -> Callable[[Any], str]:
    def check(v: Any) -> str:
        if str(v) not in options:
            raise ValueError(f"must be one of {sorted(options)}")
        return str(v)
    return check


def _bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if str(v).lower() in {"true", "1", "yes"}:
        return True
    if str(v).lower() in {"false", "0", "no"}:
        return False
    raise ValueError("must be a boolean")


def _users(v: Any) -> str:
    ids = [u.strip() for u in str(v).split(",") if u.strip()]
    if not ids or len(ids) > 20 or any(len(u) > 64 for u in ids):
        raise ValueError("comma-separated user ids (max 20)")
    return ",".join(ids)


ALLOWED: dict[str, Callable[[Any], Any]] = {  # allowlist: anything else is rejected
    "max_loop_iterations": _num(1, 8, int),
    "top_k": _num(1, 8, int),
    "max_context_chars": _num(500, 20000, int),
    "llm_timeout_s": _num(1, 60, float),
    "retry_backoff_s": _num(0.1, 10, float),
    "force_fallback": _bool,
    "auto_fallback": _bool,
    "strict_grounding": _bool,
    "guard_mode": _choice({"flag", "block"}),
    "prompt_version_pin": _choice(set(PROMPTS)),
    "throttle_users": _users,
}


@dataclass
class Override:
    value: Any
    expires_at: float
    reason: str
    set_at: float


_items: dict[str, Override] = {}
_lock = threading.Lock()


def set_override(key: str, value: Any, ttl_s: float, reason: str = "") -> Any:
    if key not in ALLOWED:
        raise KeyError(f"override {key!r} is not allowed; allowed: {sorted(ALLOWED)}")
    clean = ALLOWED[key](value)
    ttl = max(10.0, min(float(ttl_s), 3600.0))  # every override expires (10s .. 1h)
    now = time.time()
    with _lock:
        _items[key] = Override(clean, now + ttl, reason[:200], now)
    log.warning("OVERRIDE set %s=%r ttl=%ss reason=%s", key, clean, int(ttl), reason)
    return clean


def clear(key: str) -> bool:
    with _lock:
        removed = _items.pop(key, None) is not None
    if removed:
        log.warning("OVERRIDE cleared %s", key)
    return removed


def get(key: str, default: Any = None) -> Any:
    with _lock:
        item = _items.get(key)
        if item is None:
            return default
        if item.expires_at <= time.time():
            del _items[key]
            log.warning("OVERRIDE expired %s", key)
            return default
        return item.value


def snapshot() -> dict[str, dict[str, Any]]:
    now = time.time()
    with _lock:
        for k in [k for k, v in _items.items() if v.expires_at <= now]:
            del _items[k]
        return {k: {"value": v.value, "expires_in_s": int(v.expires_at - now), "reason": v.reason}
                for k, v in _items.items()}


def is_throttled(user_id: str) -> bool:
    users = get("throttle_users", "")
    return bool(users) and user_id in users.split(",")
