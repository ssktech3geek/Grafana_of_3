# LLM Flight Recorder

Observability **and self-healing** for a small RAG app (FastAPI + Chroma + any OpenAI-compatible LLM), built on
OpenTelemetry + Grafana (one `grafana/otel-lgtm` container). Hackathon Track 4: Observability for AI.

## Quick start
```bash
cp .env.example .env                              # PowerShell: Copy-Item .env.example .env   (then change ADMIN_TOKEN / HEALER_TOKEN)
docker compose --profile loadgen up --build       # Grafana stack + app + healer + steady traffic
pip install -r requirements-tools.txt             # for the scripts below (on your machine, not in Docker)
```
Grafana: http://localhost:3000 (admin / admin) -> Dashboards -> *LLM Flight Recorder* (5 views, linked at the top).
Healer status: http://localhost:9000/status. Configure `OPENAI_API_KEY` and `GROK_API_KEY` in `.env` for primary and fallback routing.

## Architecture
```mermaid
flowchart LR
  LG[loadgen<br/>X-Chaos / attacks] --> APP[FastAPI RAG app<br/>/ask /ask/stream /feedback]
  APP --> SP[rag.retrieval > prompt_build > generation > judge]
  APP -->|OTLP| L[grafana/otel-lgtm<br/>Prometheus Tempo Loki Grafana]
  L -->|alert webhook| H[healer]
  H -->|query metrics + traces| L
  H -->|PUT /admin/overrides<br/>auto-expiring| APP
  H -->|verify, else revert| L
  H -->|escalation with exact path| N[Discord / Slack / /status]
```

## Self-healing in one paragraph
Grafana fires an alert carrying a `playbook` label -> the healer **diagnoses** (top offender by label), applies an allow-listed,
auto-expiring **override** on the app, waits, **verifies** the same metric recovered, and otherwise **reverts and escalates** with the
exact path (dashboard, TraceQL query, span/attribute to inspect, config keys, what it already tried). Details: `docs/SELF_HEALING.md`.

| Fault (scenario) | Alert | Automatic repair | Result in drills |
|---|---|---|---|
| runaway loop (`runaway`) | Budget burn / Token jump / p95 | cap `max_loop_iterations` | healed |
| huge prompts (`huge_prompt`) | Token jump | cap context chars + TOP_K | designed, not drilled |
| rate limits (`rate_limit`) | Error spike | route to fallback model | healed |
| slow model (`slow`) | p95 latency | route to fallback model | designed, not drilled |
| bad retrieval (`bad_retrieval`) | Quality drop | abstain instead of guessing | mitigated + root cause escalated |
| prompt injection (`prompt_injection`) | Injection alert | block mode (+ throttle one-user floods) | healed |
| provider outage (`outage`) | Error spike | fallback tried, fails, reverted | **escalated with exact path** |

## Features added since v1
Dynamic cause per alert (top offender by label), 5 dashboards (Overview, Cost, Quality, Traces, Self-Healing), Discord/Slack relay,
prompt-injection guard + scenario, streaming `/ask/stream` with TTFT and tokens/sec, fallback routing, chaos markers on graphs
(`loadgen --grafana http://localhost:3000`), `scripts/verify_stack.py`, `pin_image.py`, `real_provider_check.py`, `headline.py`, `alert_sim.py`.

## Verify everything (in order)
1. `python scripts/smoke_test.py http://localhost:8000 <ADMIN_TOKEN>` -> `ALL OK`.
2. `python scripts/verify_stack.py` -> no `ERROR` rows; `EMPTY` just means that traffic type has not happened yet.
3. Open each dashboard; Explore > *FR Tempo*: `{ resource.service.name = "llm-flight-recorder" && name = "rag.ask" }`.
4. Failure drills (one at a time, normal traffic running): `python loadgen/loadgen.py --scenario runaway --rps 3 --duration 240 --grafana http://localhost:3000`, then `rate_limit`, `bad_retrieval`, `prompt_injection`, `outage`.
   Watch Alerting > Alert rules, then `http://localhost:9000/status`. Whole story: `--scenario heal_demo` (about 22 minutes).
5. No Grafana timing? `python scripts/alert_sim.py --healer http://localhost:9000 --token <HEALER_TOKEN>` evaluates the same rules itself.
6. Real provider: edit `.env`, `docker compose up -d --build app healer`, `docker compose exec app python scripts/real_provider_check.py`.
7. `python scripts/pin_image.py` once everything works.

## Regenerating Grafana files
Dashboards and alerts are generated: edit `grafana/gen/*.py` (thresholds are in `grafana/gen/alerts.py`, dict `T`), then `python -m grafana.gen.build`.

## Metric names (verified against a real Prometheus 3.16)
`llm_requests_total`, `llm_request_duration_seconds_*`, `llm_call_duration_seconds_*`, `llm_ttft_seconds_*`, `llm_tokens_total`,
`llm_cost_dollars_total{kind}`, `llm_feedback_total`, `llm_judge_faithfulness_*`, `llm_retrieval_*`, `llm_prompt_injection_total`,
`llm_ungrounded_answers_total`, `llm_fallbacks_total`, `llm_overrides_active`, `healer_*`. openlit adds `gen_ai_*` (names vary by version:
check Explore > Metrics browser, or `python scripts/check_stack.py`).

## Privacy and safety
`TELEMETRY_CONTENT=off|truncate|full` controls prompt text on spans. The healer can only set allow-listed overrides, each expiring in
at most one hour, behind a token; it has a dry-run mode, cooldowns and an hourly action limit. It never edits code or secrets.

## Troubleshooting
- **No dashboards / contact point**: provisioning paths assume `/otel-lgtm/grafana/conf/provisioning` (unverified on your image). Run
  `docker compose exec lgtm ls /otel-lgtm/grafana/conf/provisioning/*` and `docker compose logs lgtm | grep -i provision`. Fallback: import the JSON files by hand.
- **Alerts fire but the healer does nothing**: `docker compose logs healer`; check `HEALER_TOKEN` matches in `.env`; `HEALER_MODE=act`; Grafana > Alerting > Contact points shows `flight-recorder-healer`.
- **Healer cannot reach Prometheus/Tempo**: it uses `http://lgtm:9090` and `:3200` over the compose network; if the image binds them to localhost only, change `PROM_URL`/`TEMPO_URL` or run the healer with `network_mode: service:lgtm`.
- **Empty answers on Gemini**: thinking tokens eat `MAX_OUTPUT_TOKENS`; set `LLM_REASONING_EFFORT=low` and `MAX_OUTPUT_TOKENS=1024`.
- **Unknown model price**: add it to `app/pricing.py` (warning appears in the app log).
