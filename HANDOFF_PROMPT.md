# Handoff prompt (paste into another LLM together with the project zip)

```text
ROLE: senior backend + observability engineer. I am a student in India (limited time/money; free tiers and local tools; intermediate Python).
You are taking over a finished-but-partly-unverified hackathon project. Read the attached zip first. Do NOT rebuild it. Change only what I ask.

HACKATHON: Track 4, Observability for AI: monitor an LLM-powered app with Grafana and OpenTelemetry (latency, tokens, errors, inference cost; dashboards, traces, actionable alerts).

PROJECT "LLM Flight Recorder"
- app/: FastAPI RAG app (/ask, /ask/stream SSE, /feedback, /health, /admin/overrides). Chroma retrieval (ONNX MiniLM or EMBEDDINGS=hash), OpenAI-compatible client, offline mock LLM (default),
  prompt versions v1/v2, async LLM-as-judge (20% sampled, child span in the original trace), prompt-injection guard (flag|block), fallback model routing,
  runtime overrides (allow-listed, validated, auto-expiring) = the healer's only lever, failure injection via X-Chaos header
  (rate_limit, slow, huge_prompt, bad_retrieval, runaway, outage).
- Telemetry: openlit + OTel -> OTLP -> grafana/otel-lgtm. Spans rag.ask > rag.retrieval, rag.prompt_build, rag.generation (+rag.judge, rag.feedback). Custom metrics only (names verified in a real Prometheus 3.16):
  llm_requests_total{status,error_type}, llm_request_duration_seconds, llm_call_duration_seconds{kind}, llm_ttft_seconds, llm_output_tokens_per_second, llm_tokens_total{kind,type},
  llm_cost_dollars_total{kind=answer|waste|judge}, llm_feedback_total, llm_judge_faithfulness, llm_retrieval_empty_total, llm_retrieval_top_similarity, llm_ungrounded_answers_total,
  llm_prompt_injection_total{pattern,action}, llm_fallbacks_total, llm_retries_total, llm_overrides_active, llm_budget_daily_dollars, rag_stage_duration_seconds{stage}, healer_*.
  All carry prompt_version, model, feature, user_id (METRIC_USER_ID toggle).
- grafana/gen/ (generators) -> grafana/provisioning/: 3 datasources (uids fr-prometheus, fr-tempo, fr-loki), 5 dashboards (fr-overview, fr-cost, fr-quality, fr-traces, fr-healing),
  6 alert rules (labels carry `playbook`), contact point + policy sending every alert to the healer webhook. Regenerate with `python -m grafana.gen.build`. "$$" escapes "$" in Grafana YAML.
- healer/: FastAPI service. /grafana/alerts (Bearer HEALER_TOKEN), /test/fire, /status. Playbooks: errors, latency, cost_guard, quality, security. Loop: diagnose (PromQL top offender) -> plan ->
  apply overrides -> wait HEALER_SETTLE_SECONDS -> verify same signal -> healed | mitigated (root cause still escalated) | revert + escalate with the exact path (dashboard, TraceQL, span/attribute, config keys, what was tried).
  Safety: dry_run mode, cooldown, lag suppression, hourly action limit, TTL, allow-list, no LLM decisions. Notifies Discord/Slack if webhooks are set; always logs and serves /status.
- loadgen/loadgen.py scenarios: normal, rate_limit, slow, huge_prompt, bad_retrieval, runaway, outage, prompt_injection, demo, heal_demo; --grafana marks chaos on graphs.
- scripts/: smoke_test, check_stack, verify_stack (runs every panel+alert query), alert_sim (fake Grafana alerting), pin_image, real_provider_check, headline.
- docs/: SELF_HEALING.md, PITCH.md. README.md has the verification order.

VERIFIED (sandbox, no Docker, real Prometheus 3.16 via OTLP): app endpoints, all chaos modes, streaming, guard, overrides, fallback, throttle; 64 dashboard/alert queries valid (45 returned data, 19 empty only because that traffic had not occurred);
healer drills with simulated alerting: runaway -> healed, rate_limit -> healed, prompt_injection -> healed, bad_retrieval -> mitigated + root-cause escalation, outage -> reverted + escalated with exact path.
NOT VERIFIED: Docker images build/run; grafana/otel-lgtm internal paths (/otel-lgtm/grafana/conf/provisioning/...), ports (Prometheus 9090, Tempo 3200, Loki 3100) and reachability from other containers;
Grafana provisioning of alerts/contact point (webhook auth fields, "$HEALER_TOKEN" expansion); Tempo search + Explore deep links; exemplars; TraceQL table panels; any real provider
(Gemini endpoint https://generativelanguage.googleapis.com/v1beta/openai/ and models gemini-3.8-flash / gemini-3.6-flash were seen in Google docs on 2026-12-05 but pricing 0.75/3.75 per 1M is an introductory price to 2026-12-31: re-check);
openlit gen_ai_* metric names.

KNOWN LIMITS: mock judge is lexical overlap; costs are list-price shadow costs; failures are simulated; thresholds tuned on the mock; alert windows lag fixes by 2-5 min; engine.py is ~190 lines;
in-memory feedback store; judge runs in-process; no auth on /ask; LGTM data not persisted.

RULES: complete files, no placeholders, files <~150 lines, type hints, pinned versions, secrets only in .env, redact prompt content (TELEMETRY_CONTENT), work in stages with
(a) changed files (b) commands (c) checkpoint test with expected output (d) likely failure + fix, then stop for my "next". Ask at most 3 questions if truly ambiguous.
GOTCHAS: pkill -f patterns can kill your own shell; Prometheus increase() misses the first increment of a brand-new series (zero-initialise counters); OTel->Prometheus naming adds _total/_seconds;
Grafana expands $VAR in provisioning YAML.

FIRST TASK: (1) read the zip, (2) summarise in <=10 lines, (3) list the 5 riskiest unverified assumptions, (4) wait.
```
