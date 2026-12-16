"""Per-visitor rate limit for public hosting (protects your LLM quota). Internal traffic is exempt."""
from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from .config import settings

_hits: dict[str, deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str | None:
    """Public traffic always arrives through the reverse proxy, which sets X-Forwarded-For."""
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else None


def enforce(request: Request, chaos_token: str | None = None) -> None:
    limit = settings.rate_limit_per_min
    ip = client_ip(request)
    if not limit or ip is None:  # disabled, or internal caller (load generator, drills)
        return
    if settings.chaos_token and hmac.compare_digest(chaos_token or "", settings.chaos_token):
        return
    now = time.monotonic()
    q = _hits[ip]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, f"rate limit: {limit} requests per minute per visitor; try again shortly")
    q.append(now)
    if len(_hits) > 5000:  # keep memory bounded
        for k in [k for k, v in _hits.items() if not v][:2500]:
            del _hits[k]
