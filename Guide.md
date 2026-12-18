# Grafana of 3: LLM Observability Run Guide

This guide covers setup, normal requests, dashboards, traffic generation, chaos scenarios, and the healer. The application uses the OpenAI API as its primary provider and xAI's Grok API as its fallback. There is no mock LLM mode.

## 1. Services and local URLs

| Service | URL | Purpose |
| --- | --- | --- |
| FastAPI app | `http://localhost:8000` | RAG, LLM routing, streaming, health, and admin overrides |
| Grafana | `http://localhost:3000` | `fr-main` dashboard and the other provisioned dashboards |
| Prometheus | `http://localhost:9090` | Metrics and alert rule evaluation |
| OTLP HTTP | `http://localhost:4318` | OpenTelemetry ingestion from the app |
| Tempo | `http://localhost:3200` | Trace storage and search |
| Loki | `http://localhost:3100` | Log storage |
| Healer | `http://localhost:9000` | Alert receiver, diagnosis, and optional self-healing |

Grafana, Prometheus, Tempo, Loki, and OTLP run together in the `lgtm` Compose service. Chroma retrieves context for the sample college FAQ. The app exports traces and metrics to the LGTM service.

## 2. Prerequisites

- Windows 10/11 and Docker Desktop running in Linux-container mode.
- An OpenAI API key and an xAI API key for Grok. Groq Cloud keys are not xAI Grok keys and cannot be used as `GROK_API_KEY`.
- Optional: Gmail SMTP host, username, app password, and sender address if you want Grafana email delivery configured.
- Python 3.12 only if you want to run the helper scripts directly on Windows. The app itself runs in Docker.

Run the following commands from the repository root in PowerShell:

```powershell
Set-Location 'C:\path\to\Grafana_of_3'
```

## 3. Set up `.env`

The repository's `.env.example` documents the settings. The existing `.env` has been updated with the variable names used by this version; fill in the empty values in that file. Do not replace it with `.env.example`, since that would discard your existing key.

Required before `docker compose up`:

| Variable | Value |
| --- | --- |
| `OPENAI_API_KEY` | Your OpenAI API key |
| `OPENAI_MODEL` | Defaults to `gpt-4o-mini`; use a model enabled for your account |
| `GROK_API_KEY` | Your xAI API key |
| `GROK_API_BASE` | Keep `https://api.x.ai/v1` |
| `GROK_MODEL` | Defaults to `grok-2`; use a model enabled for your xAI account |
| `ADMIN_TOKEN` | A long, unique token for app admin endpoints; a random value is already in this checkout's `.env` |
| `HEALER_TOKEN` | A different long, unique token for Grafana-to-healer authentication; a random value is already in `.env` |
| `GRAFANA_PASSWORD` | A random Grafana admin password is already in `.env`; read it there when signing in |

Fallback routing is enabled by `AUTO_FALLBACK=true`. Use an xAI-issued key for `GROK_API_KEY`. If the value currently in `.env` came from Groq Cloud, replace it with an xAI key; the two providers have separate accounts and endpoints.

The app sends OpenAI `max_completion_tokens` and Grok `max_tokens`, matching the parameter each endpoint accepts. It omits custom `temperature` for OpenAI reasoning-model families such as GPT-6, which may only accept the default value.

For Gmail SMTP, create an app password in your Google account and set `GF_SMTP_USER`, `GF_SMTP_PASSWORD`, and `GF_SMTP_FROM_ADDRESS`. Set `GF_SMTP_ENABLED=true` when ready. The provisioned contact point currently sends alerts to the healer; SMTP credentials configure Grafana's mail transport, but an email contact point and notification policy must also be configured in Grafana to deliver alerts by email.

Keep `HEALER_MODE=dry_run` for initial setup. The healer reports proposed actions without applying them. Set it to `act` only when you want it to apply its allow-listed temporary overrides.

The app, healer, and Grafana load credentials from `.env` through Compose. Do not paste secret values into source files, shell history, or screenshots.

## 4. Build and start

Compose checks for the required keys and tokens and reports any missing ones before starting:

```powershell
docker compose config
docker compose up --build -d
docker compose ps
```

Wait for the app health check to pass, then inspect startup logs if needed:

```powershell
docker compose logs --tail 100 app
docker compose logs --tail 100 healer
docker compose logs --tail 100 lgtm
```

Open Grafana at `http://localhost:3000`. Sign in with `GRAFANA_USER` (defaults to `admin`) and `GRAFANA_PASSWORD`. Dashboards are provisioned automatically under the **LLM Flight Recorder** folder. Open **LLM Flight Recorder: Main** (`fr-main`). Other dashboards include overview, traces, quality, cost, and healing views.

## 5. Check health and make requests

Check app readiness and the configured provider names:

```powershell
Invoke-RestMethod http://localhost:8000/health
```

Send a regular question:

```powershell
$body = @{ question = 'How do I contact the college helpdesk?'; user_id = 'guide-user' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/ask -ContentType 'application/json' -Body $body
```

The response includes the answer, source passages, request and trace IDs, and usage/cost estimates. These prices are observability estimates, not a provider invoice.

The streaming endpoint uses server-sent events. In PowerShell, `curl.exe` avoids the `curl` alias:

```powershell
curl.exe -N -H "Content-Type: application/json" -d '{"question":"How do I contact the college helpdesk?","user_id":"guide-user"}' http://localhost:8000/ask/stream
```

The API also has `POST /feedback`, which accepts `request_id` and a rating of `up` or `down` for a recent request. See the `request_id` in the `/ask` response.

## 6. How fallback routing works

Normal generation is sent to OpenAI using `OPENAI_API_KEY` and `OPENAI_MODEL`. On rate limits, timeouts, connection/API failures, server errors, or quota-related responses, the app retries the primary according to `LLM_MAX_RETRIES`, then routes to xAI Grok using `GROK_API_KEY`, `GROK_API_BASE`, and `GROK_MODEL`. The fallback count and reason appear in Prometheus and `fr-main`.

The healer can set a temporary `force_fallback` override when it detects a provider issue. Overrides expire automatically. If either API key is invalid or lacks model access, inspect the app logs and verify the key with that provider; the key values are never printed by this guide.

## 7. Use the provisioned dashboard and telemetry

`fr-main` shows request volume, errors, p95 latency, active overrides, routing fallbacks, token usage, time to first token, prompt-injection blocks, logs, and trace search. Refresh is set to 10 seconds. The other dashboards provide more detailed traces, quality, cost, and healer views.

To inspect a trace, use its `trace_id` from an API response and search it in Grafana's Tempo data source or open the dashboard's trace panel. App logs are available in Grafana Explore through the Loki data source. Prometheus is available at `http://localhost:9090` for direct query checks; for example, `llm_requests_total` and `llm_fallbacks_total`.

The app exports metrics, traces, and OTLP logs to the LGTM endpoint. Request logs include OpenTelemetry trace context for correlation. The app truncates prompt content in telemetry by default. Avoid enabling full prompt capture if requests may contain sensitive data.

Some dashboard panels are event-specific and can correctly show **No data** until that event occurs: fallback routing needs an actual fallback; TTFT needs a successful `/ask/stream` request; prompt injection needs a blocked attack; and the override gauge stays at zero until an override is active. The request counter and latency panels should populate after regular requests, whether they succeed or fail.

The bundled load generator sends all scenarios to `/ask`, not `/ask/stream`, so running `normal`, `slow`, `rate_limit`, `prompt_injection`, or `heal_demo` alone will not produce TTFT samples. Token counters are recorded only after a provider returns a successful completion. The main trace panel searches for spans named `rag.ask`; traces still require telemetry export to Tempo and a dashboard time range containing the requests.

## 8. Run the load generator and chaos scenarios

The load generator sends real requests to the configured providers. Chaos scenarios inject failures or adversarial inputs; they do not replace the LLM with a local response generator. Provider calls can incur charges.

Run a 60-second normal traffic sample inside Docker:

```powershell
docker compose run --rm loadgen python loadgen/loadgen.py --base-url http://app:8000 --scenario normal --duration 60 --rps 1 --grafana http://lgtm:3000
```

Run a chaos scenario for 60 seconds (replace `slow` with a scenario below):

```powershell
docker compose run --rm loadgen python loadgen/loadgen.py --base-url http://app:8000 --scenario slow --duration 60 --rps 1 --grafana http://lgtm:3000
```

Available scenarios:

| Scenario | Effect |
| --- | --- |
| `normal` | Regular FAQ traffic |
| `rate_limit` | Injects primary-provider rate limits; exercises fallback |
| `slow` | Delays primary-provider requests |
| `outage` | Injects provider outages, including fallback failures |
| `bad_retrieval` | Replaces the retrieval query to exercise grounding behavior |
| `huge_prompt` | Adds a large prompt to exercise prompt size and latency handling |
| `runaway` | Exercises the app's loop/iteration guard |
| `prompt_injection` | Sends attack phrases; the app should block them before provider calls |
| `demo` | Runs a sequence of traffic and chaos phases |
| `heal_demo` | Runs a longer sequence intended to exercise healer alerts and actions |

For a continuous normal traffic stream, set `--duration 0`; stop it with `Ctrl+C`. Lower `--rps` and duration while learning the system. The generator can annotate chaos phases on Grafana when passed `--grafana`.

To run the generator directly on Windows instead, activate the provided virtual environment if it is installed, then run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python loadgen/loadgen.py --base-url http://localhost:8000 --scenario normal --duration 60 --rps 1 --grafana http://localhost:3000
```

## 9. Healer modes and manual overrides

The healer receives Grafana webhooks at `http://localhost:9000/grafana/alerts`. It authenticates with `HEALER_TOKEN` and calls the app's admin API using `ADMIN_TOKEN`.

The provisioned alert policy sends every alert to the healer and continues to the provisioned Grafana `Email Alerting` contact point. Set `ALERT_EMAIL_TO` in `.env` to the destination address; SMTP transport uses the `GF_SMTP_*` settings. The alert rules cover rate-limit fallback, latency, provider errors, empty retrieval, oversized prompts, runaway loops, prompt-injection attempts, quality, and cost. `normal` is a baseline and should not fire an incident; `demo` and `heal_demo` combine the individual scenario signals. An alert still needs enough samples to cross its threshold and `for` window.

Scenario remediations are bounded and expire: rate limits force Grok temporarily; latency can force fallback or cap a runaway loop; empty retrieval enables strict grounding; oversized prompts cap context; loops cap iterations; prompt-injection attempts enforce block mode and throttle a dominant source user. If both providers fail (the `outage` scenario), the healer deliberately escalates instead of claiming it repaired an unavailable provider. A quality drop without a safe automated correction is also escalated.

After pulling these changes, regenerate provisioning files and recreate the services so Grafana loads the new rules and app/healer run the updated code:

```powershell
python -m grafana.gen.build
docker compose up -d --build app healer
docker compose up -d --force-recreate lgtm
```

Check `http://localhost:9000/status` and Grafana **Alerting → Alert rules** to confirm the new playbook labels and rules are loaded. Your `.env` currently has `HEALER_MODE=act`; actions will be applied automatically when a matching firing alert reaches the healer.

In `dry_run` mode, review proposed actions at:

```powershell
Invoke-RestMethod http://localhost:9000/status
```

To allow automatic actions, edit `.env` to set `HEALER_MODE=act`, then recreate the service:

```powershell
docker compose up -d --force-recreate healer
docker compose logs -f healer
```

Actions are limited to allow-listed app overrides and expire. To return to dry-run mode, set `HEALER_MODE=dry_run` and recreate the healer again. The `heal_demo` scenario generates traffic for observing this flow; it does not guarantee every alert fires immediately because Prometheus alert windows and healer settle times apply.

You can inspect active overrides with an authenticated GET:

```powershell
$adminToken = (Get-Content .env | Where-Object { $_ -like 'ADMIN_TOKEN=*' } | Select-Object -First 1) -replace '^ADMIN_TOKEN=', ''
$headers = @{ 'X-Admin-Token' = $adminToken }
Invoke-RestMethod -Headers $headers http://localhost:8000/admin/overrides
```

To force fallback briefly (TTL is in seconds):

```powershell
$adminToken = (Get-Content .env | Where-Object { $_ -like 'ADMIN_TOKEN=*' } | Select-Object -First 1) -replace '^ADMIN_TOKEN=', ''
$headers = @{ 'X-Admin-Token' = $adminToken }
$override = @{ key = 'force_fallback'; value = $true; ttl_s = 300; reason = 'manual routing drill' } | ConvertTo-Json
Invoke-RestMethod -Method Put -Uri http://localhost:8000/admin/overrides -Headers $headers -ContentType 'application/json' -Body $override
```

To clear it before expiration:

```powershell
Invoke-RestMethod -Method Delete -Headers $headers http://localhost:8000/admin/overrides/force_fallback
```

For testing alert evaluation without waiting for Grafana's schedule, run this from a Python environment with the repository requirements installed:

```powershell
$healerToken = (Get-Content .env | Where-Object { $_ -like 'HEALER_TOKEN=*' } | Select-Object -First 1) -replace '^HEALER_TOKEN=', ''
python scripts/alert_sim.py --prom http://localhost:9090 --healer http://localhost:9000 --token $healerToken --duration 120
```

## 10. Useful checks and troubleshooting

Run the repository's helper scripts from the root with both app and tooling requirements installed. In PowerShell:

```powershell
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3.12 -m venv .venv }
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-tools.txt
$adminToken = (Get-Content .env | Where-Object { $_ -like 'ADMIN_TOKEN=*' } | Select-Object -First 1) -replace '^ADMIN_TOKEN=', ''
python scripts/smoke_test.py http://localhost:8000 $adminToken
python scripts/check_stack.py http://localhost:3000
python scripts/verify_stack.py
```

`smoke_test.py` checks app endpoints and admin authentication. `check_stack.py` checks Grafana, datasources, dashboards, and metric names. `verify_stack.py` checks the provisioned expressions; an empty result may simply mean that metric has not received traffic yet.

Common issues:

- **Compose says a required variable is missing:** fill the empty `OPENAI_API_KEY`, `GROK_API_KEY`, `ADMIN_TOKEN`, `HEALER_TOKEN`, or `GRAFANA_PASSWORD` in `.env`, then rerun `docker compose config`.
- **OpenAI returns “Unsupported parameter: max_tokens”:** rebuild the app so it uses `max_completion_tokens` for OpenAI, then retry: `docker compose up -d --build app`. Check that the running image was recreated with `docker compose ps` and `docker compose logs --tail 50 app`.
- **OpenAI says `temperature` only supports the default:** rebuild the app so GPT-5/GPT-6 and o-series requests omit custom temperature: `docker compose up -d --build app`.
- **Grok fallback returns an authentication or model error:** confirm `GROK_API_KEY` is an xAI key, `GROK_API_BASE` is `https://api.x.ai/v1`, and the selected Grok model is enabled for the account. A Groq Cloud key will not work.
- **OpenAI calls fail:** check `OPENAI_API_KEY`, `OPENAI_MODEL`, account quota, and `docker compose logs app`.
- **Dashboard has no request or latency data:** first get a successful response from `/ask`, wait 10–15 seconds for export, set Grafana to **Last 15 minutes**, and refresh. In Grafana Explore with `FR Prometheus`, query `llm_requests_total`, `llm_latency_seconds_bucket`, and `llm_tokens_total`. If those are empty, check `docker compose logs --tail 100 app lgtm` and verify Prometheus at `http://localhost:9090`.
- **Fallback, TTFT, injection, or override panels show no data:** generate the corresponding event listed in section 7. A zero override count and no fallback series are normal when no override or fallback has occurred.
- **Loki logs panel is empty:** rebuild the app after the OTLP log-export change, make a request, wait for export, and refresh the dashboard. Check app logs for `OTLP log export started`; if initialization failed, its warning will give the cause.
- **Healer does not act:** confirm Grafana alert rules are firing, `HEALER_TOKEN` matches across services, and `HEALER_MODE=act`. Check Grafana's Alerting pages and healer logs.
- **Grafana email is not sent:** SMTP settings only configure transport. Add an email contact point and route the intended alerts to it in Grafana.

Stop the stack and remove its containers with:

```powershell
docker compose down
```

To also delete persistent Chroma data, use `docker compose down -v`; this removes the app's named data volumes.
