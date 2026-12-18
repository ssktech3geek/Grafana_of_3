"""OpenTelemetry bootstrap (via openlit), span helpers and prompt redaction."""
from __future__ import annotations

import logging
import os
import time
import atexit
from contextlib import contextmanager
from typing import Iterator

from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, Span, SpanContext

from .config import settings
from .metrics import Labels, rec

log = logging.getLogger("flight_recorder")
tracer = trace.get_tracer("llm-flight-recorder", "1.0.0")


def init_telemetry() -> bool:
    """Start OTLP log export and OpenLIT instrumentation without blocking app startup."""
    if not settings.telemetry_enabled:
        log.info("Telemetry disabled (TELEMETRY_ENABLED=false)")
        return False
    os.environ.setdefault("OTEL_EXPORTER_OTLP_ENDPOINT", settings.otlp_endpoint)
    os.environ.setdefault("OTEL_METRIC_EXPORT_INTERVAL", "5000")  # demo-friendly: push every 5s
    os.environ.setdefault("OTEL_BSP_SCHEDULE_DELAY", "1000")
    try:
        from opentelemetry._logs import set_logger_provider
        from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
        from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.resources import Resource

        provider = LoggerProvider(resource=Resource.create({
            "service.name": settings.service_name,
            "deployment.environment.name": settings.environment,
        }))
        provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(
            endpoint=f"{settings.otlp_endpoint.rstrip('/')}/v1/logs")))
        set_logger_provider(provider)
        handler = LoggingHandler(level=logging.NOTSET, logger_provider=provider)
        handler._flight_recorder_otlp = True  # type: ignore[attr-defined]
        root = logging.getLogger()
        if not any(getattr(h, "_flight_recorder_otlp", False) for h in root.handlers):
            root.addHandler(handler)
        atexit.register(provider.shutdown)
        log.info("OTLP log export started -> %s/v1/logs", settings.otlp_endpoint.rstrip('/'))
    except Exception as exc:  # noqa: BLE001
        log.warning("OTLP log export init failed (%s); continuing without Loki export", exc)
    try:
        import openlit

        openlit.init(
            application_name=settings.service_name,
            environment=settings.environment,
            otlp_endpoint=settings.otlp_endpoint,
            # openlit records full prompts if True, so only allow it in "full" mode
            capture_message_content=settings.telemetry_content == "full",
        )
        log.info("openlit started -> %s", settings.otlp_endpoint)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("openlit init failed (%s); continuing without auto-instrumentation", exc)
        return False


def safe_text(text: str) -> str:
    """Privacy control for prompt/question text placed on spans (TELEMETRY_CONTENT)."""
    mode = settings.telemetry_content
    if mode == "off":
        return f"<redacted {len(text)} chars>"
    limit = settings.telemetry_max_chars
    if mode == "truncate" and len(text) > limit:
        return f"{text[:limit]}...[+{len(text) - limit} chars]"
    return text


@contextmanager
def stage(name: str, labels: Labels, **attrs: object) -> Iterator[Span]:
    """A RAG stage = one span (rag.<name>) + one rag_stage_duration sample."""
    start = time.perf_counter()
    with tracer.start_as_current_span(f"rag.{name}") as span:
        span.set_attributes(labels.span_attrs())
        for k, v in attrs.items():
            span.set_attribute(k, v)  # type: ignore[arg-type]
        try:
            yield span
        finally:
            rec().stage(labels, name, time.perf_counter() - start)


def child_of(span_ctx: SpanContext, name: str):
    """Start a span inside an already-finished trace (used by the async judge and feedback)."""
    ctx = trace.set_span_in_context(NonRecordingSpan(span_ctx))
    return tracer.start_as_current_span(name, context=ctx)
