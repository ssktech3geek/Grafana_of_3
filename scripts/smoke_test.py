"""Checkpoint test for the app: python scripts/smoke_test.py [base_url]"""
import sys

import httpx

base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
ok = True


def check(name: str, cond: bool, extra: str = "") -> None:
    global ok
    ok &= cond
    print(("PASS " if cond else "FAIL ") + name, extra)


with httpx.Client(base_url=base, timeout=60) as c:
    h = c.get("/health").json()
    check("/health", h.get("status") == "ok", str(h))
    r = c.post("/ask", json={"question": "What are the library timings?", "user_id": "smoke"})
    j = r.json()
    check("/ask 200", r.status_code == 200, j.get("answer", str(j))[:90])
    check("/ask has trace_id + usage", bool(j.get("trace_id")) and j.get("usage", {}).get("input_tokens", 0) > 0, str(j.get("usage")))
    f = c.post("/feedback", json={"request_id": j.get("request_id", "x"), "rating": "up"})
    check("/feedback 200", f.status_code == 200, f.text)
    check("bad prompt_version -> 400", c.post("/ask", json={"question": "hello there", "prompt_version": "nope"}).status_code == 400)
print("ALL OK" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
