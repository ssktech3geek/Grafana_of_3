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
Healer status: http://localhost:9000/status. Default `LLM_PROVIDER=mock` needs **no API key**.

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

## Check every feature, one by one
See the step-by-step runbook in the conversation, or run the pieces yourself: `scripts/smoke_test.py`, `scripts/check_dataset.py`, `scripts/stream_demo.py`, `scripts/verify_stack.py`, `scripts/check_names.py`, `loadgen/loadgen.py --profile/--scenario`, `scripts/scorecard.py`, `scripts/diagnose.py`.

## Dummy data (Stage 1)
`python scripts/generate_dataset.py --seed 42` rewrites `app/data/faq.json` (100 entries, 10 categories, short/medium/long answers),
`loadgen/data/questions.json` (300 questions: in-scope, out-of-scope, long, ambiguous, injection, multi-topic) and `loadgen/data/users.json`
(30 users: 3 heavy, 7 medium, 20 light). Same seed gives identical files. The app re-indexes Chroma automatically when `faq.json` changes
(the index name contains the file hash). Check it with `python scripts/check_dataset.py`.

## Realistic traffic profiles (Stage 2)
```bash
python loadgen/loadgen.py --profile full_demo --seed 42            # the 10-minute story, repeatable
python loadgen/loadgen.py --profile full_demo --speed 3            # same story in about 3.5 minutes
python loadgen/loadgen.py --profile daily_wave --duration 30m      # warm-up: three compressed "days" to fill the graphs
```
Profiles: `baseline`, `daily_wave`, `burst`, `latency_incident`, `error_storm`, `cost_spike` (rolls out the verbose prompt v3),
`quality_regression`, `full_demo`. `--speed` compresses the timeline (not the request latencies), `--seed` makes the traffic plan identical
every run, `--duration` takes `90`, `90s`, `30m` or `1h`. Users, questions and thumbs-up behaviour come from `loadgen/data/`; thumbs-up
depends on whether the answer was grounded, how slow it was and how long it was. Every run prints a summary with the expected alerts per
phase and writes `loadgen/last_run.json`. The old one-fault drills still work: `--scenario runaway --duration 240`.
Mock latency is log-normal (p50 about 1.2 s, p95 about 3 s, rare long-tail outliers); tune it with `MOCK_LATENCY`, repeat it with `MOCK_SEED`.
Inside the container no history is back-filled: Prometheus only accepts live data, so graphs fill in real time.

## Dashboards, variables and waste taxonomy (Stage 3)
- **Variables** on Overview, Cost and Quality: `model`, `prompt_version`, `feature`, `user_id` (multi-select, "All", matched with `=~`), and a **Trace ID** textbox on the Traces dashboard (paste an ID from a response or a log).
- **Rows** group every dashboard (for example Spend / Waste taxonomy / Efficiency / Prompt versions on Cost).
- **Waste taxonomy** (`llm_cost_dollars_total{waste_type}`): `retry` (a failed attempt that was retried), `failed` (a call that finally failed), `loop` (runaway-loop iterations),
  `bad_retrieval` (answers produced from empty or low-similarity retrieval, `LOW_SIMILARITY`), `none` (useful spend). The Cost dashboard shows **% of spend wasted**, a stacked
  $/h breakdown and a by-type bar. `kind="waste"` still means retry + failed + loop, so the healer is unaffected.
- **Tuning** (trade-off: faster incidents vs noisier graphs and more samples stored):
  `METRIC_EXPORT_INTERVAL_MS` (default 5000) is how often the app pushes metrics; `GRAFANA_RATE_WINDOW` (default `1m`) is the `rate()` window used by panels and the latency/error/injection alerts;
  `GRAFANA_REFRESH` (default `5s`). Keep the window at least 4 x the export interval (the generator warns otherwise).
  Change them and run `python -m grafana.gen.build`. Expect detection about: window + alert `for` (1 min) + 30 s evaluation.
- **Checks**: `python scripts/check_names.py` (offline: every metric and label in dashboards/alerts exists in the code, variables are defined) and
  `python scripts/verify_stack.py` (runs every query on live data).

## Annotations and the detection scorecard (Stage 4)
**Annotations (cause and effect on every graph).** Every dashboard shows three annotation layers on all time-series panels: orange = chaos injected (each loadgen phase is a shaded
region, each drill a marker), blue = an alert fired, purple = the healer acted. Loadgen, drills and the healer post them to the Grafana API. Preferred auth is a service-account token:
`python scripts/create_grafana_token.py` prints `GRAFANA_TOKEN=...` for `.env` (admin basic auth is the fallback). Run loadgen with `--grafana http://localhost:3000`.
No token or Grafana? The fallback ledger is a metric: `llm_faults_injected_total{fault}` counts every request that carries an injected fault (graphed on Overview).

**Detection scorecard (did an alert catch every injected fault?).** Ground truth is `llm_faults_injected_total` (loadgen labels each fault phase with `X-Fault-Label`, chaos modes label themselves);
detection is `healer_alerts_received_total` (the healer counts every firing alert Grafana sends it). The healer pairs them every 20 s and publishes
`healer_time_to_detect_seconds`, `healer_fault_detected`, `healer_detection_coverage` (Self-Healing dashboard: coverage, missed faults, time-to-detect table), plus `GET /scorecard`.
Acceptance test after a run: `python scripts/scorecard.py --since 2h` (exit code 1 if any fault was missed).
Sample result (mock LLM, `full_demo --speed 1`, simulated alerting, healer in dry-run): latency incident caught in 65 s, error storm 55 s, cost spike 70 s,
quality regression 45 s (that alert was already firing because the verbose prompt of the cost spike also lowers faithfulness; the scorecard flags such carry-over). 4 of 4, mean 60 s.
Set `SCORECARD_LOOKBACK_HOURS` (default 3) to look further back. Resolution is about +/- 10 s. Important: a fault shorter than the alert window cannot be caught, so run `--profile full_demo` at `--speed 1` (or 2) for a fair test; at `--speed 4` the scorecard correctly reports misses.

## Self-diagnosing alerts (Stage 5)
Every firing alert gets a short, rule-based diagnosis (no LLM needed), sent once per alert per `DIAGNOSIS_COOLDOWN_SECONDS` (default 300):
```
Token usage per request jumped at 05:55:00 UTC
Top offender: prompt_version=v3 is 87% of spend
Also: wasted spend is 100% bad_retrieval; prompt_version=v3: tokens per request 641, 1.7x higher than v2 (373)
Probable cause: prompt_version=v3 uses 641 tokens per request, 1.7x the next one ...
Worst traces: 1. rag.ask 9800ms <Grafana Explore link> ...   (the 3 slowest traces for the offender)
Suggested fix: ...   Auto-repair: playbook 'cost_guard' (act)
```
How: Grafana's alert webhook goes to the healer (the provisioned contact point is unchanged); the healer breaks the alert's metric down by `model`, `prompt_version`, `feature` and
`user_id` (plus error type, stage, waste type or injection pattern), names a label only if it clearly dominates (at least 50% share or 1.4x worse than the next), asks Tempo for the worst
traces of that offender, and delivers the message. We extended the healer instead of adding a second service: it already receives the webhook and queries Prometheus and Tempo.
- **Delivery** (any combination, all optional): `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` (create a bot with @BotFather, send it a message, read your chat id from `https://api.telegram.org/bot<token>/getUpdates`),
  `SLACK_WEBHOOK_URL`, `DISCORD_WEBHOOK_URL`. With none set, the full message is printed to the healer's console (`docker compose logs healer`).
- **Optional LLM summary**: `DIAGNOSER_LLM=true` appends a 3-sentence plain-English summary using `LLM_PROVIDER/LLM_BASE_URL/LLM_MODEL` (only the diagnosis text is sent; skipped for the mock provider).
- **Try it without waiting for an alert**: `curl -X POST "http://localhost:9000/diagnose?alert=Error%20rate%20spike&playbook=errors&send=true" -H "Authorization: Bearer <HEALER_TOKEN>"`,
  or replay a past incident from the command line: `python scripts/diagnose.py --alert "Token usage per request jumped" --playbook cost_guard --at "2026-12-14 05:55:00"`.

## Put it on one public link
Zero cost from your laptop: `docs/FREE_HOSTING.md` (Tailscale Funnel or Cloudflare tunnel, `scripts/make_env_prod.py`). On a server: `docs/DEPLOY.md`: preflight (`scripts/preflight.py`), then `docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build` on a small server, or a Cloudflare Tunnel from your laptop. Check with `scripts/deploy_check.py <url>`.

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
