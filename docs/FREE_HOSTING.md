# Free hosting from your own laptop (zero cost)

Your laptop runs everything in Docker. A free tunnel gives it a public https link. The link works **only while your laptop is on, awake,
online and Docker is running**. Cost: 0 (mock LLM, free tunnel, free Docker Desktop for personal/education use: check current terms).

## Pick a tunnel
| | Tailscale Funnel (recommended) | Cloudflare Quick Tunnel (backup) |
|---|---|---|
| Link | stable `https://<laptop>.<tailnet>.ts.net` | random `https://<words>.trycloudflare.com`, **new every run** |
| Account | free Tailscale account | none |
| Streaming answers | works | **not supported** (the page turns streaming off automatically) |
| Limits | non-configurable bandwidth limits; ports 443/8443/10000 | 200 in-flight requests, no uptime guarantee |
| Setup time | 10 min | 3 min |

## Before you start (once)
1. Docker Desktop running. Give it at least 4 GB (Settings > Resources); a laptop with 8 GB RAM or more is comfortable. Close heavy apps.
2. Stop the earlier dev stack so it does not eat RAM: `docker compose down` (in the project folder).
3. Windows: Settings > System > Power > set "Screen and sleep" to **Never** while plugged in (a sleeping laptop = a dead link).

## Path 1: Tailscale Funnel
1. Install Tailscale (`winget install Tailscale.Tailscale`, or tailscale.com/download) and sign in.
2. Open **PowerShell as Administrator** and run: `tailscale funnel 8080`
   A browser page asks you to approve enabling Funnel (and HTTPS certificates). Approve it. The window then prints
   `Available on the internet: https://<laptop>.<tailnet>.ts.net`. **Copy that URL.** Leave this window open
   (or use `tailscale funnel --bg 8080`). DNS for a new address can take up to 10 minutes to work.
3. In a normal PowerShell, in the project folder:
   ```powershell
   python scripts/make_env_prod.py --public-url https://<laptop>.<tailnet>.ts.net --http-port 8080
   python scripts/preflight.py .env.prod
   docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
   ```
   First start takes 5-10 minutes. Watch with `docker compose -f docker-compose.prod.yml ps` until `app` says healthy.
4. Test on the laptop, then through the internet:
   ```powershell
   python scripts/deploy_check.py http://localhost:8080
   python scripts/deploy_check.py https://<laptop>.<tailnet>.ts.net
   ```
5. Open the https link on your **phone using mobile data** (not your Wi-Fi). If it loads, anyone can open it.

## Path 2: Cloudflare Quick Tunnel
1. `winget install --id Cloudflare.cloudflared`
2. Start the tunnel and copy the `https://....trycloudflare.com` address it prints: `cloudflared tunnel --url http://localhost:8080`
   (leave the window open; the address changes every time you restart it).
3. Run the same three commands as Path 1 step 3 with that address. If the address changes later:
   `python scripts/make_env_prod.py --public-url <new address>` (keeps your secrets), then
   `docker compose -f docker-compose.prod.yml --env-file .env.prod up -d`.

## Daily use
- Start: Docker Desktop, then your tunnel, then `docker compose -f docker-compose.prod.yml --env-file .env.prod up -d`.
- Before presenting: leave it running 5 minutes (dashboards fill, baselines for alerts), then run one drill yourself.
- Stop: `docker compose -f docker-compose.prod.yml down`, and `tailscale funnel reset` (or Ctrl+C the Cloudflare tunnel).
- Your Grafana admin login (only you): `/grafana/login`, user `admin`, password = `GRAFANA_ADMIN_PASSWORD` in `.env.prod`. Visitors see dashboards read-only.

## Honest limits of free
- The link dies when the laptop sleeps, loses internet or Docker stops. **Record the backup video** (docs/PITCH.md) and keep screenshots.
- Free tunnels are not built for heavy traffic. The app limits each visitor to 20 questions/min; keep the mock LLM for the public link.
- Truly always-on and free needs a free cloud VM (for example Oracle Cloud's always-free tier; it asks for a card for verification and capacity is not guaranteed) or student credits. Then follow docs/DEPLOY.md, Way A.

## Not verified yet
I tested the app, proxy, web page, env generator and checks locally. I could not test Docker image builds, the Grafana container under `/grafana`,
or either tunnel. If `deploy_check.py` passes on localhost:8080 but fails on the public address, the tunnel is the problem; if it fails on both,
send me `docker compose -f docker-compose.prod.yml logs lgtm app --tail 60`.
