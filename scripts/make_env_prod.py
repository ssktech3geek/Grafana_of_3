"""Creates (or updates) .env.prod for a free laptop deployment.

  python scripts/make_env_prod.py --public-url https://my-laptop.tail1234.ts.net
  python scripts/make_env_prod.py --public-url https://random-words.trycloudflare.com --http-port 8080

First run: copies .env.prod.example and fills 4 fresh random secrets.
Later runs (for example a new tunnel URL): keeps your secrets and only updates PUBLIC_URL / HTTP_PORT.
Use --force to throw everything away and regenerate all secrets.
"""
import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ("GRAFANA_ADMIN_PASSWORD", "ADMIN_TOKEN", "HEALER_TOKEN", "CHAOS_TOKEN")


def set_line(text: str, key: str, value: str) -> str:
    line = f"{key}={value}"
    if re.search(rf"^{key}=.*$", text, re.M):
        return re.sub(rf"^{key}=.*$", lambda _: line, text, count=1, flags=re.M)
    return text.rstrip("\n") + f"\n{line}\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--public-url", required=True, help="the https address visitors will use (from Tailscale Funnel / Cloudflare)")
    ap.add_argument("--http-port", default="8080", help="local port the tunnel points at (default 8080)")
    ap.add_argument("--out", default=str(ROOT / ".env.prod"))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    url = a.public_url.strip().rstrip("/")
    if not (url.startswith("https://") or url.startswith("http://localhost")):
        sys.exit("PUBLIC_URL must start with https:// (tunnels always give an https address)")
    out = Path(a.out)
    fresh = a.force or not out.exists()
    text = (ROOT / ".env.prod.example").read_text(encoding="utf-8") if fresh else out.read_text(encoding="utf-8-sig")
    if fresh:
        for k in SECRETS:
            text = set_line(text, k, secrets.token_urlsafe(24))
        text = set_line(text, "SITE_ADDRESS", ":80")
    text = set_line(text, "PUBLIC_URL", url)
    text = set_line(text, "HTTP_PORT", a.http_port)
    out.write_text(text, encoding="utf-8", newline="\n")
    pw = re.search(r"^GRAFANA_ADMIN_PASSWORD=(.*)$", text, re.M).group(1)
    print(("Created " if fresh else "Updated (secrets kept) ") + str(out))
    print(f"PUBLIC_URL = {url}\nHTTP_PORT  = {a.http_port}")
    if fresh:
        print(f"\nGrafana admin login (for you only): user admin / password {pw}\nKeep .env.prod private. It is already excluded from the zip and from git.")
    print("\nNext: python scripts/preflight.py .env.prod")
    return 0


if __name__ == "__main__":
    sys.exit(main())
