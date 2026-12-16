"""FastAPI entrypoint: /ask, /ask/stream, /feedback, /health, /admin/*."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import chaos
from . import overrides as ov
from .config import settings
from .metrics import Labels, rec
from .telemetry import child_of, init_telemetry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("flight_recorder")
TELEMETRY_ON = init_telemetry()  # must run before the first LLM / Chroma call

from . import admin, demo, guard, ratelimit, store  # noqa: E402
from .llm import LLMError  # noqa: E402
from .prompts import PROMPTS  # noqa: E402
from .rag import run_rag  # noqa: E402
from .retrieval import retriever  # noqa: E402
from .stream import stream_rag  # noqa: E402

HTTP_FOR = {"rate_limit": 429, "timeout": 504, "auth": 502, "bad_request": 502}


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    user_id: str = Field("anon", max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    prompt_version: str | None = None
    feature: str = Field("college_faq", max_length=40, pattern=r"^[A-Za-z0-9_-]+$")


class FeedbackRequest(BaseModel):
    request_id: str
    rating: Literal["up", "down"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    n = await asyncio.to_thread(lambda: retriever().count())  # loads embedding model + indexes the FAQ
    if settings.admin_token == "change-me-admin-token":
        log.warning("ADMIN_TOKEN is the default; set a real one in .env before sharing this service")
    log.info("ready: provider=%s model=%s fallback=%s docs=%d telemetry=%s", settings.llm_provider,
             settings.llm_model, settings.llm_fallback_model or "-", n, TELEMETRY_ON)
    yield


app = FastAPI(title="LLM Flight Recorder - sample RAG app", lifespan=lifespan,
              docs_url=None if settings.demo_mode else "/docs", redoc_url=None,
              openapi_url=None if settings.demo_mode else "/openapi.json")  # no API explorer on a public host
app.include_router(admin.router)
if settings.demo_mode:
    app.include_router(demo.router)


def _labels(body: AskRequest) -> Labels:
    version = ov.get("prompt_version_pin") or body.prompt_version or settings.prompt_version
    if version not in PROMPTS:
        raise HTTPException(400, f"unknown prompt_version {version!r}; known: {sorted(PROMPTS)}")
    return Labels(version, settings.llm_model, body.feature, body.user_id)


def _chaos(mode: str | None, token: str | None, scale: str | None, label: str | None = None) -> str | None:
    parsed = chaos.parse(mode, token)
    if parsed:
        chaos.set_scale(scale)
    if fault := chaos.fault_label(parsed, label, token):
        rec().fault_injected(fault)
    return parsed


def _throttled(labels: Labels):
    if ov.is_throttled(labels.user_id):
        rec().request(labels, "throttled", "throttled", 0.0)
        return JSONResponse({"error": "throttled", "message": "temporarily rate limited by the healer"}, status_code=429)
    return None


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "provider": settings.llm_provider, "model": settings.llm_model,
            "fallback_model": settings.llm_fallback_model or None, "telemetry": TELEMETRY_ON,
            "chaos_enabled": settings.chaos_enabled, "overrides": list(ov.snapshot()),
            "docs_indexed": await asyncio.to_thread(lambda: retriever().count()), "faq_hash": retriever().faq_hash}


@app.post("/ask")
async def ask(body: AskRequest, request: Request, x_chaos: str | None = Header(default=None),
              x_chaos_token: str | None = Header(default=None),
              x_chaos_scale: str | None = Header(default=None),
              x_fault_label: str | None = Header(default=None)):
    ratelimit.enforce(request, x_chaos_token)
    labels = _labels(body)
    if (blocked := _throttled(labels)) is not None:
        return blocked
    try:
        result = await run_rag(body.question, labels, _chaos(x_chaos, x_chaos_token, x_chaos_scale, x_fault_label))
    except guard.Blocked as exc:
        return JSONResponse({"error": "blocked_by_guard", "pattern": exc.pattern,
                             "trace_id": getattr(exc, "trace_id", "")}, status_code=400)
    except LLMError as exc:
        return JSONResponse({"error": exc.error_type, "message": str(exc), "request_id": exc.request_id,
                             "trace_id": exc.trace_id}, status_code=HTTP_FOR.get(exc.error_type, 502))
    store.remember(result.payload["request_id"], labels, result.span_ctx)
    return result.payload


@app.post("/ask/stream")
async def ask_stream(body: AskRequest, request: Request, x_chaos: str | None = Header(default=None),
                     x_chaos_token: str | None = Header(default=None),
                     x_chaos_scale: str | None = Header(default=None),
              x_fault_label: str | None = Header(default=None)):
    ratelimit.enforce(request, x_chaos_token)
    labels = _labels(body)
    if (blocked := _throttled(labels)) is not None:
        return blocked
    return StreamingResponse(stream_rag(body.question, labels, _chaos(x_chaos, x_chaos_token, x_chaos_scale, x_fault_label)), media_type="text/event-stream")


@app.post("/feedback")
async def feedback(body: FeedbackRequest) -> dict:
    entry = store.recall(body.request_id)
    if entry is None:
        raise HTTPException(404, "unknown or expired request_id")
    labels, span_ctx = entry
    rec().rate(labels, body.rating)
    with child_of(span_ctx, "rag.feedback") as span:  # shows up inside the original trace
        span.set_attributes({**labels.span_attrs(), "feedback.rating": body.rating})
    return {"status": "recorded", "request_id": body.request_id, "rating": body.rating}
