"""Custom OTel instruments. Created lazily so they bind to the provider openlit installs.

Names are chosen so the Prometheus names are predictable (counters get _total,
unit "s" histograms get _seconds). Dashboards and alerts depend ONLY on these.
"""
from __future__ import annotations

from dataclasses import dataclass

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Observation

from .config import settings

SECONDS = [0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 12, 20, 30, 60]
UNIT = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]


@dataclass(frozen=True)
class Labels:
    """Dimensions attached to every span and metric."""

    prompt_version: str
    model: str
    feature: str
    user_id: str

    def attrs(self, **extra: str) -> dict[str, str]:
        d = {"prompt_version": self.prompt_version, "model": self.model, "feature": self.feature}
        if settings.metric_user_id:  # high-cardinality: disable with METRIC_USER_ID=false
            d["user_id"] = self.user_id
        d.update(extra)
        return d

    def span_attrs(self) -> dict[str, str]:
        return {"prompt_version": self.prompt_version, "model": self.model,
                "feature": self.feature, "user_id": self.user_id}


class Recorder:
    def __init__(self) -> None:
        m = metrics.get_meter("llm-flight-recorder", "1.0.0")
        self.requests = m.create_counter("llm_requests", description="/ask requests by outcome")
        self.latency = m.create_histogram("llm_latency", unit="s", description="End-to-end LLM request latency",
                                          explicit_bucket_boundaries_advisory=SECONDS)
        self.duration = m.create_histogram("llm_request_duration", unit="s", description="End-to-end /ask latency",
                                           explicit_bucket_boundaries_advisory=SECONDS)
        self.call_duration = m.create_histogram("llm_call_duration", unit="s", description="Single LLM call latency",
                                                explicit_bucket_boundaries_advisory=SECONDS)
        self.stage_duration = m.create_histogram("rag_stage_duration", unit="s", description="RAG stage latency",
                                                 explicit_bucket_boundaries_advisory=SECONDS)
        self.tokens = m.create_counter("llm_tokens", description="Tokens by kind and type")
        self.cost = m.create_counter("llm_cost_dollars", description="Inference cost in USD by kind")
        self.retries = m.create_counter("llm_retries", description="LLM call retries")
        self.feedback = m.create_counter("llm_feedback", description="User thumbs up/down")
        self.empty = m.create_counter("llm_retrieval_empty", description="Requests with empty retrieval")
        self.similarity = m.create_histogram("llm_retrieval_top_similarity", description="Top-1 cosine similarity",
                                             explicit_bucket_boundaries_advisory=UNIT)
        self.faith = m.create_histogram("llm_judge_faithfulness", description="LLM-as-judge faithfulness 0-1",
                                        explicit_bucket_boundaries_advisory=UNIT)
        m.create_observable_gauge("llm_budget_daily_dollars", callbacks=[self._budget],
                                  description="Configured daily budget in USD")
        self.ttft = m.create_histogram("llm_ttft", unit="s", description="Time to first token (streaming)",
                                       explicit_bucket_boundaries_advisory=SECONDS)
        self.prompt_size = m.create_histogram("llm_prompt_size", description="Prepared prompt size in characters",
                                               explicit_bucket_boundaries_advisory=[500, 1000, 2000, 3000, 5000, 8000, 12000, 20000, 30000])
        self.tps = m.create_histogram("llm_output_tokens_per_second", description="Streaming output speed",
                                      explicit_bucket_boundaries_advisory=[5, 10, 20, 40, 80, 160, 320])
        self.fallbacks = m.create_counter("llm_fallbacks", description="Calls routed to the fallback model")
        self.injection = m.create_counter("llm_prompt_injection", description="Prompt-injection attempts by action")
        self.ungrounded = m.create_counter("llm_ungrounded_answers", description="Answers generated with empty retrieval")
        m.create_observable_gauge("llm_overrides_active", callbacks=[self._overrides],
                                  description="Active runtime overrides (set by the healer)")

    @staticmethod
    def _budget(_: CallbackOptions):
        yield Observation(settings.budget_daily_usd)

    @staticmethod
    def _overrides(_: CallbackOptions):
        from . import overrides  # local import avoids a circular dependency
        yield Observation(len(overrides.snapshot()))

    def request(self, l: Labels, status: str, error_type: str, seconds: float, endpoint: str = "/ask") -> None:
        a = l.attrs(status=status, error_type=error_type or "none", endpoint=endpoint)
        self.requests.add(1, a)
        self.duration.record(seconds, a)
        self.latency.record(seconds, a)

    def call(self, l: Labels, kind: str, ok: bool, seconds: float) -> None:
        self.call_duration.record(seconds, l.attrs(kind=kind, status="ok" if ok else "error"))

    def token_use(self, l: Labels, kind: str, tin: int, tout: int) -> None:
        self.tokens.add(tin, l.attrs(kind=kind, type="input"))
        self.tokens.add(tout, l.attrs(kind=kind, type="output"))

    def cost_add(self, l: Labels, kind: str, usd: float) -> None:
        self.cost.add(usd, l.attrs(kind="waste" if kind == "waste" else "normal"))

    def retry(self, l: Labels, error_type: str) -> None:
        self.retries.add(1, l.attrs(error_type=error_type))

    def rate(self, l: Labels, rating: str) -> None:
        self.feedback.add(1, l.attrs(rating=rating))

    def retrieval(self, l: Labels, top_similarity: float, empty: bool) -> None:
        self.similarity.record(top_similarity, l.attrs())
        if empty:
            self.empty.add(1, l.attrs())

    def stage(self, l: Labels, name: str, seconds: float) -> None:
        self.stage_duration.record(seconds, l.attrs(stage=name))

    def judge(self, l: Labels, score: float) -> None:
        self.faith.record(score, l.attrs())

    def stream(self, l: Labels, ttft: float, tokens_per_s: float) -> None:
        self.ttft.record(ttft, l.attrs())
        self.tps.record(tokens_per_s, l.attrs())

    def fallback(self, l: Labels, reason: str) -> None:
        self.fallbacks.add(1, l.attrs(from_model="openai", to_model="grok", reason=reason))

    def injection_seen(self, l: Labels, pattern: str, action: str) -> None:
        self.injection.add(1, {"status": action, "user_id": l.user_id, "pattern": pattern})

    def ungrounded_answer(self, l: Labels) -> None:
        self.ungrounded.add(1, l.attrs())


_rec: Recorder | None = None


def rec() -> Recorder:
    global _rec
    if _rec is None:
        _rec = Recorder()
    return _rec
