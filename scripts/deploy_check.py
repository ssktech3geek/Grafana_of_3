"""Run AFTER you deploy:  python3 scripts/deploy_check.py https://your-address
Checks that the one public link works and that private things are NOT public."""
import sys

import httpx

base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost").rstrip("/")
ok = True


def check(name: str, cond: bool, extra: str = "") -> None:
    global ok
    ok &= cond
    print(("PASS " if cond else "FAIL ") + name, extra)


with httpx.Client(base_url=base, timeout=60, follow_redirects=True) as c:
    r = c.get("/")
    check("front page loads", r.status_code == 200 and "LLM Flight Recorder" in r.text)
    h = c.get("/api/health")
    check("API health", h.status_code == 200 and h.json().get("status") == "ok", str(h.json() if h.status_code == 200 else h.status_code))
    a = c.post("/api/ask", json={"question": "What are the library timings?", "user_id": "deploy-check"})
    check("ask works", a.status_code == 200 and bool(a.json().get("answer")), a.json().get("answer", "")[:60] if a.status_code == 200 else str(a.status_code))
    check("streaming works", c.post("/api/ask/stream", json={"question": "How do I pay my fees?"}).text.count("event: token") > 0)
    check("healer status is public", c.get("/healer/status").status_code == 200)
    check("demo controls enabled", c.get("/api/demo/status").json().get("enabled") is True)
    g = c.get("/grafana/api/health")
    check("Grafana reachable under /grafana", g.status_code == 200, g.text[:60])
    check("Grafana dashboards visible without login", c.get("/grafana/api/search?query=Flight").status_code == 200)
    for path in ("/api/admin/overrides", "/api/docs", "/api/openapi.json", "/healer/test/fire"):
        check(f"{path} is NOT public", c.get(path).status_code == 404)
    check("chaos header ignored without token", c.post("/api/ask", json={"question": "library timings"}, headers={"X-Chaos": "outage"}).status_code == 200)
print("ALL OK" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
