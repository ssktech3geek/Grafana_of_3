"""Remembers recent requests so /feedback can attach a rating to the right labels and trace."""
from __future__ import annotations

from collections import OrderedDict

from opentelemetry.trace import SpanContext

from .metrics import Labels

_recent: OrderedDict[str, tuple[Labels, SpanContext]] = OrderedDict()
LIMIT = 5000


def remember(request_id: str, labels: Labels, span_ctx: SpanContext) -> None:
    _recent[request_id] = (labels, span_ctx)
    while len(_recent) > LIMIT:
        _recent.popitem(last=False)


def recall(request_id: str) -> tuple[Labels, SpanContext] | None:
    return _recent.get(request_id)
