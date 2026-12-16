"""Rule-based lenses: for each alert, which per-label breakdowns reveal the offender (model, prompt_version, feature, user_id, ...)."""
from __future__ import annotations

from dataclasses import dataclass

LABELS = ["prompt_version", "model", "feature", "user_id"]
STAGE_Q = "histogram_quantile(0.95, sum by (le,stage)(rate(rag_stage_duration_seconds_bucket[{w}])))"


@dataclass
class Lens:
    key: str
    label: str
    expr: str
    mode: str   # share = who contributes most | max = who is worst when high | min = who is worst when low


@dataclass
class Finding:
    key: str
    label: str
    value: str
    detail: str
    strength: float     # 0..1, how dominant
    dominant: bool
    number: float = 0.0
    ratio: float = 0.0


def for_alert(alert: str, w: str) -> list[Lens]:
    out: list[Lens] = []

    def per_label(key: str, tmpl: str, mode: str) -> None:
        out.extend(Lens(key, lab, tmpl.format(l=lab, w=w), mode) for lab in LABELS)

    def extra(key: str, label: str, tmpl: str, mode: str = "share") -> None:
        out.append(Lens(key, label, tmpl.format(w=w), mode))

    if alert == "Error rate spike":
        per_label("errors", 'sum by ({l})(rate(llm_requests_total{{status="error"}}[{w}]))', "share")
        extra("errors by type", "error_type", 'sum by (error_type)(rate(llm_requests_total{{status="error"}}[{w}]))')
    elif alert == "p95 latency high":
        per_label("p95 latency (s)", "histogram_quantile(0.95, sum by (le,{l})(rate(llm_request_duration_seconds_bucket[{w}])))", "max")
        extra("slowest stage p95 (s)", "stage", STAGE_Q, "max")
    elif alert in ("Budget burn rate", "Token usage per request jumped"):
        per_label("spend", "sum by ({l})(rate(llm_cost_dollars_total[{w}]))", "share")
        per_label("tokens per request", 'sum by ({l})(rate(llm_tokens_total{{kind!="judge"}}[{w}])) / sum by ({l})(rate(llm_requests_total{{status="ok"}}[{w}]))', "max")
        extra("wasted spend", "waste_type", 'sum by (waste_type)(rate(llm_cost_dollars_total{{waste_type!="none"}}[{w}]))')
    elif alert.startswith("Answer quality drop"):
        per_label("faithfulness", "sum by ({l})(rate(llm_judge_faithfulness_sum[{w}])) / sum by ({l})(rate(llm_judge_faithfulness_count[{w}]))", "min")
        per_label("ungrounded answers", "sum by ({l})(rate(llm_ungrounded_answers_total[{w}]))", "share")
    elif alert.startswith("Prompt injection"):
        per_label("injections that got through", 'sum by ({l})(rate(llm_prompt_injection_total{{action="passed"}}[{w}]))', "share")
        extra("injections by pattern", "pattern", 'sum by (pattern)(rate(llm_prompt_injection_total{{action="passed"}}[{w}]))')
    return out


def judge(lens: Lens, rows: list[tuple[str, float]]) -> Finding | None:
    rows = [(v, x) for v, x in rows if v != "" and x == x]
    is_label = lens.label in LABELS
    if not rows or (is_label and len(rows) < 2):   # a label with one value says nothing about who is to blame
        return None
    rows.sort(key=lambda r: r[1], reverse=lens.mode != "min")
    (top, tv), second = rows[0], (rows[1] if len(rows) > 1 else None)
    if lens.mode == "share":
        total = sum(x for _, x in rows)
        if total <= 0:
            return None
        share = tv / total
        dom = share >= 0.5 and (second is None or tv >= 1.5 * second[1])
        return Finding(lens.key, lens.label, top, f"{lens.label}={top} is {share:.0%} of {lens.key}", share, dom or not is_label, share)
    if second is None:
        return Finding(lens.key, lens.label, top, f"{lens.label}={top}: {tv:.3g}", 0.0, not is_label, tv)
    ratio = (tv / max(second[1], 1e-9)) if lens.mode == "max" else (max(second[1], 1e-9) / max(tv, 1e-9))
    word = "higher" if lens.mode == "max" else "lower"
    return Finding(lens.key, lens.label, top, f"{lens.label}={top}: {lens.key} {tv:.3g}, {ratio:.1f}x {word} than {second[0]} ({second[1]:.3g})",
                   min(ratio / 3, 1.0), ratio >= 1.4 or not is_label, tv, ratio)
