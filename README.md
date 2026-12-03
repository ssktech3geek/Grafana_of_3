# LLM Flight Recorder

Observability for a small RAG app (FastAPI + Chroma + any OpenAI-compatible LLM) using **OpenTelemetry + Grafana**
(single `grafana/otel-lgtm` container: Collector, Prometheus, Tempo, Loki, Grafana). Hackathon Track 4.

## Quick start
```bash
cp .env.example .env                              # Windows PowerShell: Copy-Item .env.example .env
docker compose --profile loadgen up --build       # Grafana stack + app + steady traffic
# or without traffic:  docker compose up --build
```
Open Grafana at http://localhost:3000 (admin / admin if asked) -> Dashboards -> *LLM Flight Recorder*.
The default `LLM_PROVIDER=mock` needs **no API key**; switch providers in `.env` (examples inside).
First start downloads a ~80 MB embedding model (set `EMBEDDINGS=hash` for a fully offline fallback).

Checks: `python scripts/smoke_test.py` (app) and `python scripts/check_stack.py` (Grafana, metrics, dashboards, alerts).
Local without Docker for the app: `pip install -r requirements.txt && uvicorn app.main:app` (collector must listen on :4318).

## Architecture
```mermaid
flowchart LR
  LG[loadgen.py<br/>X-Chaos header] -->|/ask /feedback| APP[FastAPI RAG app]
  APP --> R[rag.retrieval<br/>Chroma]
  APP --> P[rag.prompt_build]
  APP --> G[rag.generation<br/>OpenAI-compatible LLM]
  APP -.sampled 20%.-> J[rag.judge<br/>faithfulness 0-1]
  OL[openlit auto-instrumentation] --- APP
  APP -->|OTLP :4318| L[grafana/otel-lgtm]
  L --> PR[(Prometheus)] & T[(Tempo)] & LK[(Loki)]
  PR & T --> GF[Grafana: dashboard + alert rules]
```

## What maps to your requirements
| # | Feature | Where |
|---|---|---|
| 1 | Cost per successful outcome (waste = retries, failed calls, runaway loops) | `llm_cost_dollars_total{kind}` / `llm_feedback_total{rating="up"}`; `app/llm.py` |
| 2 | LLM-as-judge, ~20% sampled, async, linked to trace | `app/judge.py`; judge span is a child of the request's trace; histogram carries an exemplar |
| 3 | RAG spans + top-k similarities + empty flag | `rag.retrieval`, `rag.prompt_build`, `rag.generation` (`rag.similarities`, `rag.empty_retrieval`) |
| 4 | prompt_version / model / feature / user_id | every span and metric (`METRIC_USER_ID=false` drops user_id from metrics only) |
| 5 | Budget burn-rate alert | `fr-budget-burn-rate`: hours left = (budget - 24h spend) / hourly burn |
| 6 | Context-rich alerts | annotations `probable_cause`, `suggested_fix`, `dashboard` on all 5 rules |
| 7 | Failure injection | `loadgen/loadgen.py --scenario ...`, honoured by the app via `X-Chaos` |

Dashboards and alerts use **my own** metrics (`app/metrics.py`), whose Prometheus names are predictable. openlit adds the
`gen_ai.*` metrics and spans on top.

### Metric names in Prometheus (check them!)
OTel -> Prometheus renames: dots become `_`, counters get `_total`, unit `s` becomes `_seconds`, histograms become
`_bucket/_sum/_count`. The OTel GenAI conventions are experimental, so openlit's names (`gen_ai_client_token_usage_*`,
`gen_ai_client_operation_duration_seconds_*`) can differ by version. To verify: Grafana -> Explore -> *FR Prometheus*
-> Metrics browser, search `gen_ai` / `llm_`; or run `python scripts/check_stack.py`, which lists every name.

## Failure injection
`python loadgen/loadgen.py --scenario <name> [--duration 120] [--rps 1] [--chaos-ratio 1.0]`

| Scenario | What happens | Look at |
|---|---|---|
| `rate_limit` | simulated 429s with retries | error rate, retries, *Error rate spike* |
| `slow` | +~8s before the LLM call | p95 latency, *p95 latency high* |
| `huge_prompt` | ~6k tokens of junk context | tokens/request, *Token usage jumped*, cost |
| `bad_retrieval` | garbage query -> empty retrieval -> ungrounded answers | empty-retrieval rate, faithfulness, thumbs-up |
| `runaway` | simulated agent loop (guard: 8 calls) | waste cost, *Budget burn rate*, cost per outcome |
| `demo` | scripted: normal, slow, bad retrieval, runaway, normal | everything |

Compose: `SCENARIO=runaway docker compose --profile loadgen up loadgen` or
`docker compose run --rm loadgen python loadgen/loadgen.py --base-url http://app:8000 --scenario slow --duration 90`.

## 2-minute demo script
1. Run `normal` traffic for **3+ minutes beforehand** (alerts compare against a baseline). Show the dashboard: requests, p95, tokens, cost, cost per successful outcome, prompt_version comparison.
2. "Now production gets unlucky": `python loadgen/loadgen.py --scenario runaway --duration 150`.
3. Within ~1-2 min *Budget burn rate* and *Token usage jumped* go **Firing** (Alerting -> Alert rules). Read the `probable_cause` and `suggested_fix` annotations aloud.
4. Dashboard: the `waste` series in *Cost per hour by kind* explodes, cost per successful outcome rises.
5. Click a trace in *Recent traces* (or Explore -> FR Tempo): `rag.ask` shows 8 `rag.generation` spans with growing tokens. Root cause found.
6. Optional encore: `--scenario bad_retrieval` -> faithfulness drops, *Answer quality drop* fires. TraceQL: `{ name = "rag.judge" && span.judge.faithfulness < 0.5 }`.

## Privacy
`TELEMETRY_CONTENT=off|truncate|full` controls question/prompt text on our spans (default: truncated to 200 chars). openlit's own
message capture is enabled only in `full` mode. Prompts are never needed for any dashboard or alert.

## Troubleshooting
- **No dashboard / datasources in Grafana**: the provisioning mount paths assume the image layout `/otel-lgtm/grafana/conf/provisioning`.
  Check `docker compose exec lgtm ls /otel-lgtm/grafana/conf/provisioning/*` and `docker compose logs lgtm | grep -i provision`.
  Fallback: Grafana -> Dashboards -> New -> Import -> upload `grafana/provisioning/dashboards/json/flight-recorder-main.json`.
- **Panels empty**: send traffic and wait ~15 s (metrics export every 5 s). Run `check_stack.py`. If a name is missing, the app may not have reached the collector: `docker compose logs app | grep -i -E "openlit|otlp"`.
- **App unhealthy for a minute on first start**: embedding model download. Use `EMBEDDINGS=hash` if the network blocks it.
- **Real provider errors**: `auth` = wrong `LLM_API_KEY`; `bad_request` often = a model that rejects `max_tokens` or `temperature` (set `LLM_TEMPERATURE=-1`) or a wrong `LLM_MODEL`. Costs for unknown models use `DEFAULT_PRICE_*`; add the model to `app/pricing.py`.
- **Burn-rate alert never/always fires**: it is relative to `BUDGET_DAILY_USD`; mock traffic at 1 req/s burns about $6/day, so the default $5 is calibrated for the demo.
- **Alert says "no data"**: rules treat no data as OK; they need traffic in the last few minutes.
- **Pin the Grafana image**: after a working run, set `LGTM_IMAGE=grafana/otel-lgtm:<tag>` in `.env` so a future image change can't break provisioning.
