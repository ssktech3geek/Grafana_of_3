"""Run BEFORE you deploy:  python3 scripts/preflight.py .env.prod
Checks the settings that decide whether a public deployment is safe and will work."""
import re
import sys
from pathlib import Path

path = Path(sys.argv[1] if len(sys.argv) > 1 else ".env.prod")
if not path.exists():
    sys.exit(f"{path} not found. Run: cp .env.prod.example {path}")
env, inline = {}, []
for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    if re.search(r"\s#", v):
        inline.append(n)
    env[k.strip()] = v.strip()
fails, warns = [], []


def need(cond: bool, msg: str) -> None:
    (None if cond else fails.append(msg))


def secret(name: str) -> str:
    v = env.get(name, "")
    need(len(v) >= 16 and not v.startswith("change-me"), f"{name} must be a random value of 16+ characters")
    return v


secrets_ = [secret(n) for n in ("GRAFANA_ADMIN_PASSWORD", "ADMIN_TOKEN", "HEALER_TOKEN", "CHAOS_TOKEN")]
need(len({s for s in secrets_ if s}) == len([s for s in secrets_ if s]), "the four secrets must all be different")
need(not inline, f"inline # comments after values on lines {inline}: Docker keeps them as part of the value")
site, public = env.get("SITE_ADDRESS", ""), env.get("PUBLIC_URL", "")
need(bool(site), "SITE_ADDRESS is empty")
need(public.startswith(("http://", "https://")) and not public.endswith("/"), "PUBLIC_URL must start with http(s):// and have no trailing slash")
if site and not site.startswith(":") and public:
    need(site in public, f"PUBLIC_URL ({public}) should contain SITE_ADDRESS ({site})")
    need(public.startswith("https://"), "with a real SITE_ADDRESS the public link is HTTPS: PUBLIC_URL must start with https://")
need(env.get("DEMO_MODE", "").lower() == "true", "DEMO_MODE should be true for a public link (hides API docs, enables drills)")
need(env.get("HEALER_MODE") == "act", "HEALER_MODE should be act, otherwise drills only show 'would repair'")
provider = env.get("LLM_PROVIDER", "mock")
if provider != "mock":
    need(bool(env.get("LLM_API_KEY")), "LLM_API_KEY is empty but LLM_PROVIDER is not mock")
    need(0 < int(env.get("RATE_LIMIT_PER_MIN", "0") or 0) <= 20, "with a real provider keep RATE_LIMIT_PER_MIN between 1 and 20 to protect your quota")
    warns.append("real provider: set a spending cap or use a free-tier key; a public link can be abused")
if int(env.get("RATE_LIMIT_PER_MIN", "0") or 0) == 0:
    warns.append("RATE_LIMIT_PER_MIN=0 means visitors are not rate limited")
if env.get("CHAOS_ENABLED", "true").lower() != "true":
    warns.append("CHAOS_ENABLED is false: the 'Break & heal' drills will not work")
for f in fails:
    print("FAIL", f)
for w in warns:
    print("WARN", w)
print("\nPREFLIGHT PASSED" if not fails else f"\nPREFLIGHT FAILED ({len(fails)} problem(s))")
sys.exit(1 if fails else 0)
