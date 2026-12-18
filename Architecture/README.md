# Architecture diagrams

Open each `.drawio` file with diagrams.net (draw.io) or the VS Code draw.io extension. Every chart is an editable native diagrams.net XML document.

## Architecture and feature views

- `00-overall-architecture.drawio` - Compose services, provider paths, telemetry, Grafana, provisioned email, and healer webhook.
- `01-request-rag-workflow.drawio` - API request, guard, retrieval, prompt build, generation, judge, response, and feedback.
- `02-provider-routing-and-fallback.drawio` - OpenAI primary, retries, Grok fallback, override, and routing telemetry.
- `03-prompt-injection-guard.drawio` - Detection, block path, aligned alert selector, and security playbook.
- `04-chaos-injection-engine.drawio` - Loadgen headers and adversarial prompt path into app chaos behavior.
- `05-telemetry-and-correlation.drawio` - OTLP signals and Prometheus/Tempo/Loki/Grafana relationships.
- `06-streaming-and-ttft.drawio` - SSE path and TTFT/token metric recording.
- `07-healer-and-runtime-overrides.drawio` - Alert webhook, diagnosis, dry-run/act, override TTL, and verification.
- `08-alerting-and-email-routing.drawio` - Alert evaluation routes firing alerts to the healer and provisions an email contact point.
- `09-quality-cost-and-feedback.drawio` - Token/cost accounting, sampled judge, and user feedback.
- `10-environment-and-secret-boundaries.drawio` - `.env`, Compose injection, secret consumers, and Git exclusion.

## Loadgen scenario views

- `11-scenario-normal.drawio`
- `12-scenario-rate-limit.drawio`
- `13-scenario-slow.drawio`
- `14-scenario-bad-retrieval.drawio`
- `15-scenario-huge-prompt.drawio`
- `16-scenario-runaway.drawio`
- `17-scenario-prompt-injection.drawio`
- `18-scenario-outage.drawio`
- `19-scenario-demo.drawio`
- `20-scenario-heal-demo.drawio`

Scenario timings and effects match `loadgen/loadgen.py`. The scenario coverage diagram marks matching alert/playbook paths and notes when a combined outage is intentionally escalated.
## Operational coverage and presentation

- `21-total-mechanisms-and-alert-coverage.drawio` - end-to-end request, routing, telemetry, alerting, and healing map.
- `22-scenario-alert-rule-coverage.drawio` - all 10 scenarios mapped to the current alert and healer playbooks.
- `23-judge-demo-walkthrough.drawio` - ordered judge presentation with the now-connected injection alert/healer flow.

