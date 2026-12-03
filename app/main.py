"""FastAPI entrypoint: /ask, /feedback, /health."""
from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from opentelemetry.trace import SpanContext
from pydantic import BaseModel, Field

from . import chaos
from .config import settings
from .metrics import Labels, rec
from .telemetry import child_of, init_telemetry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("flight_recorder")
TELEMETRY_ON = init_telemetry()  # must run before the first LLM / Chroma call

from .llm import LLMError  # noqa: E402
from .prompts import PROMPTS  # noqa: E402
from .rag import run_rag  # noqa: E402
from .retrieval import retriever  # noqa: E402

HTTP_FOR = {"rate_limit": 429, "timeout": 504, "auth": 502, "bad_request": 502}
_recent: OrderedDict[str, tuple[Labels, SpanContext]] = OrderedDict()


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
    log.info("ready: provider=%s model=%s docs=%d telemetry=%s", settings.llm_provider, settings.llm_model, n,
             TELEMETRY_ON)
    yield


app = FastAPI(title="LLM Flight Recorder - sample RAG app", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "provider": settings.llm_provider, "model": settings.llm_model,
            "telemetry": TELEMETRY_ON, "chaos_enabled": settings.chaos_enabled,
            "docs_indexed": await asyncio.to_thread(lambda: retriever().count())}


@app.post("/ask")
async def ask(body: AskRequest, x_chaos: str | None = Header(default=None)):
    version = body.prompt_version or settings.prompt_version
    if version not in PROMPTS:
        raise HTTPException(400, f"unknown prompt_version {version!r}; known: {sorted(PROMPTS)}")
    labels = Labels(version, settings.llm_model, body.feature, body.user_id)
    try:
        result = await run_rag(body.question, labels, chaos.parse(x_chaos))
    except LLMError as exc:
        body_out = {"error": exc.error_type, "message": str(exc), "request_id": exc.request_id, "trace_id": exc.trace_id}
        return JSONResponse(body_out, status_code=HTTP_FOR.get(exc.error_type, 502))
    _recent[result.payload["request_id"]] = (labels, result.span_ctx)
    while len(_recent) > 5000:
        _recent.popitem(last=False)
    return result.payload


@app.post("/feedback")
async def feedback(body: FeedbackRequest) -> dict:
    entry = _recent.get(body.request_id)
    if entry is None:
        raise HTTPException(404, "unknown or expired request_id")
    labels, span_ctx = entry
    rec().rate(labels, body.rating)
    with child_of(span_ctx, "rag.feedback") as span:  # shows up inside the original trace
        span.set_attributes({**labels.span_attrs(), "feedback.rating": body.rating})
    return {"status": "recorded", "request_id": body.request_id, "rating": body.rating}
