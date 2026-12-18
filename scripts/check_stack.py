"""Checks Grafana + Prometheus via Grafana's datasource proxy and lists the metric names that really exist.

  python scripts/check_stack.py [grafana_url]      (credentials are read from .env)
"""
import sys
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

G = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000"
AUTH = (os.getenv("GRAFANA_USER", "admin"), os.getenv("GRAFANA_PASSWORD", ""))
EXPECTED = ["llm_requests_total", "llm_request_duration_seconds_bucket", "llm_latency_seconds_bucket",
            "llm_tokens_total", "llm_cost_dollars_total",
            "llm_feedback_total", "llm_judge_faithfulness_bucket", "llm_retrieval_top_similarity_bucket",
            "rag_stage_duration_seconds_bucket", "llm_budget_daily_dollars", "llm_prompt_injection_total",
            "llm_prompt_size_bucket", "llm_fallbacks_total", "llm_overrides_active"]

with httpx.Client(base_url=G, auth=AUTH, timeout=15) as c:
    print("grafana:", c.get("/api/health").json())
    ds = {d["uid"]: d["name"] for d in c.get("/api/datasources").json()}
    print("datasources:", ds)
    names = c.get("/api/datasources/proxy/uid/fr-prometheus/api/v1/label/__name__/values").json().get("data", [])
    mine = sorted(n for n in names if n.startswith(("llm_", "rag_", "gen_ai", "db_client", "http_server")))
    print("\nmetric names seen by Prometheus:\n  " + "\n  ".join(mine or ["(none yet - send traffic, wait ~15s)"]))
    missing = [m for m in EXPECTED if m not in names]
    print("\nMISSING expected metrics:", missing or "none")
    dash = c.get("/api/search", params={"query": "LLM Flight Recorder"}).json()
    print("dashboards:", [d["title"] for d in dash])
    rules = c.get("/api/v1/provisioning/alert-rules").json()
    print("alert rules:", [r["title"] for r in rules])
sys.exit(1 if missing else 0)
