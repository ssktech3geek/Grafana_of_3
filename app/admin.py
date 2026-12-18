"""Authenticated control surface used by the healer (and by you, for manual drills)."""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import overrides as ov
from .config import settings


def require_admin(x_admin_token: str = Header(default="")) -> None:
    if not settings.admin_token or not hmac.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(401, "missing or wrong X-Admin-Token")


router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class OverrideBody(BaseModel):
    key: str
    value: Any
    ttl_s: float = Field(900, ge=10, le=3600)
    reason: str = Field("", max_length=200)


@router.get("/overrides")
async def list_overrides() -> dict:
    return {"active": ov.snapshot(), "allowed": sorted(ov.ALLOWED)}


@router.put("/overrides")
async def put_override(body: OverrideBody) -> dict:
    try:
        value = ov.set_override(body.key, body.value, body.ttl_s, body.reason)
    except KeyError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, f"invalid value for {body.key}: {exc}") from exc
    return {"key": body.key, "value": value, "ttl_s": body.ttl_s}


@router.delete("/overrides/{key}")
async def delete_override(key: str) -> dict:
    return {"key": key, "cleared": ov.clear(key)}
