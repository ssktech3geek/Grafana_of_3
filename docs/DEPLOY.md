# Putting LLM Flight Recorder on one public link

Everything is reachable from ONE address. Caddy (a reverse proxy) is the only thing exposed to the internet:

| Path | Goes to | Public? |
|---|---|---|
| `/` | the web page (`web/index.html`): chat, drills, dashboards, explainer | yes |
| `/api/*` | the RAG app (`/api/ask`, `/api/ask/stream`, `/api/feedback`, `/api/demo/*`, `/api/health`) | yes, rate limited |
| `/grafana/*` | Grafana (read-only for visitors, admin login for you) | yes |
| `/healer/status` | the healer's live incident feed (read only) | yes |
| `/api/admin/*`, `/api/docs`, healer webhook, `/healer/test` | control plane | **blocked (404)** |

## Why not Vercel / Netlify
They host static pages and short serverless functions. This project needs always-on services (app, Prometheus, Tempo, Grafana,
the healer) with disks and background loops, so it needs a machine that runs containers. A static page on Vercel is possible, but we
already serve the front page from the same machine, which keeps it to one link and avoids cross-site (CORS) problems.

## Choose a way

| Way | Cost | Time | Link | Use it when |
|---|---|---|---|---|
| **A. One small cloud server (VPS) + Docker Compose + Caddy** | about 4-25 USD/month, or free with student credits / an always-free tier | 45 min | permanent HTTPS | **the real deployment** |
| **B. Your laptop + Cloudflare Tunnel** | free | 15 min | random `https://....trycloudflare.com`, changes every run, works only while your laptop is on | demo day, or as a backup link |
| C. Laptop + ngrok | free tier | 15 min | one free static domain on some plans | alternative to B |
| D. PaaS (Render, Railway, Fly.io) | paid for this size | hours | HTTPS | not recommended: needs many services, disks and 4 GB RAM |
| E. Vercel / Netlify | free | - | - | not possible for the backend (see above) |

Server size: **2 vCPU, 4 GB RAM, 20 GB disk** minimum (the Grafana bundle alone uses 1-1.5 GB). With 2 GB add swap or it may be killed.
Always-free tiers (for example Oracle Cloud) and student credit packs change over time: check current offers. ARM servers should work
if the Grafana image publishes an arm64 build; verify with `docker compose pull`.

## Step 0: preflight (do this first, on your laptop)
```bash
cp .env.prod.example .env.prod
python3 -c "import secrets;print(secrets.token_urlsafe(24))"      # run 4 times: one per secret
# fill GRAFANA_ADMIN_PASSWORD, ADMIN_TOKEN, HEALER_TOKEN, CHAOS_TOKEN, SITE_ADDRESS, PUBLIC_URL
python3 scripts/preflight.py .env.prod                            # must print PREFLIGHT PASSED
```
What the settings protect: `CHAOS_TOKEN` stops strangers injecting failures with a header; `RATE_LIMIT_PER_MIN` protects your LLM quota;
`DEMO_MODE=true` hides the API docs and turns on the drill buttons; the four secrets must all be different.

## Way A: cloud server (recommended)
1. Create an Ubuntu 22.04/24.04 server (2 vCPU / 4 GB). In its firewall / security group open **TCP 80, TCP 443, UDP 443** and SSH (22).
2. Choose the address:
   - own domain: add an `A` record to the server IP; `SITE_ADDRESS=example.com`, `PUBLIC_URL=https://example.com`.
   - no domain: use your IP with dashes + `.sslip.io`, e.g. IP `203.0.113.10` -> `SITE_ADDRESS=203-0-113-10.sslip.io`, `PUBLIC_URL=https://203-0-113-10.sslip.io`. (Shared free domains can hit certificate limits; DuckDNS is a free fallback.)
3. On the server:
   ```bash
   curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker $USER      # log out and in again
   ```
4. Copy the project (from your laptop): `scp llm-flight-recorder.zip .env.prod USER@SERVER_IP:~` then on the server `unzip llm-flight-recorder.zip && mv .env.prod llm-flight-recorder/ && cd llm-flight-recorder`.
5. Start: `docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build` (first start 5-10 min: image build + model download).
6. Check: `docker compose -f docker-compose.prod.yml ps` (all Up, app healthy), then `python3 scripts/deploy_check.py https://YOUR-ADDRESS` (needs `pip install httpx`; you can run it from your laptop).
7. Open `https://YOUR-ADDRESS`. Click **Break & heal**, start a drill, watch the **Healer, live** feed and the **Dashboards** tab.

## Way B: laptop + Cloudflare Tunnel (fast, temporary)
1. Install: `winget install Cloudflare.cloudflared` (Windows) or see Cloudflare's docs.
2. In `.env.prod` set `SITE_ADDRESS=:80`, `HTTP_PORT=8080`. Start the tunnel first: `cloudflared tunnel --url http://localhost:8080` and copy the `https://xxxx.trycloudflare.com` it prints.
3. Put that URL in `PUBLIC_URL`, then run the same compose command as Way A. Share the tunnel URL. When you stop the tunnel the link dies; a new run gives a new link.

## Day-2 operations
- Logs: `docker compose -f docker-compose.prod.yml logs -f app healer` (add `lgtm` or `caddy`).
- Update: replace the files, then rerun the `up -d --build` command.
- Stop: `... down` (data volumes stay; add `-v` to wipe everything).
- Pin the Grafana image after the first good run: `python3 scripts/pin_image.py` (set `LGTM_IMAGE` in `.env.prod`).
- Real LLM: edit the commented block in `.env.prod`, keep `RATE_LIMIT_PER_MIN` low, `... up -d --build app healer`.
- Costs: the mock LLM is free; the server is the only cost.

## Not verified yet (read this)
I tested the app, healer and web page behind a real Caddy and the safeguards (blocked paths, rate limit, chaos token, drills, streaming) on one machine.
I could NOT test: building the Docker images, the Grafana container itself (sub-path hosting under `/grafana`, anonymous viewer, embedding, `/data` persistence),
Let's Encrypt certificates, or arm64. If `deploy_check.py` fails only on the two Grafana lines, the cause is the Grafana sub-path settings in
`docker-compose.prod.yml`: send me `docker compose -f docker-compose.prod.yml logs lgtm --tail 60`.

## Troubleshooting
| Symptom | Fix |
|---|---|
| Browser shows a certificate error | DNS not pointing to the server yet, or ports 80/443 closed; check `docker compose ... logs caddy` |
| Page loads but "offline" chip | app not healthy yet (model download); wait, then `logs app` |
| Dashboards tab blank | Grafana still starting, or sub-path setting: open `/grafana/` directly; check `logs lgtm` |
| Drill buttons disabled | `CHAOS_TOKEN` missing or `CHAOS_ENABLED=false`; or a drill/cooldown is active |
| Healer feed empty after a drill | alerts need 2-4 minutes; check Grafana alert rules and `logs healer` |
| Visitors get "too many questions" | raise `RATE_LIMIT_PER_MIN` (mind your LLM quota) |
