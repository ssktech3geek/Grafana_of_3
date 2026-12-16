"""Creates a Grafana service account + token for annotations (better than sharing the admin password).

  python scripts/create_grafana_token.py [--grafana http://localhost:3000] [--password admin]
Then add the printed line to .env and recreate the app/healer containers:  GRAFANA_TOKEN=glsa_..."""
import argparse
import sys

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--grafana", default="http://localhost:3000")
ap.add_argument("--user", default="admin")
ap.add_argument("--password", default="admin")
a = ap.parse_args()
name = "flight-recorder-annotator"
with httpx.Client(base_url=a.grafana, auth=(a.user, a.password), timeout=15) as c:
    r = c.post("/api/serviceaccounts", json={"name": name, "role": "Editor", "isDisabled": False})
    if r.status_code == 400 or r.status_code == 409:  # already exists: look it up
        found = c.get("/api/serviceaccounts/search", params={"query": name}).json().get("serviceAccounts", [])
        sa_id = found[0]["id"] if found else None
    elif r.status_code == 201 or r.status_code == 200:
        sa_id = r.json()["id"]
    else:
        sys.exit(f"could not create the service account: {r.status_code} {r.text[:200]}")
    if sa_id is None:
        sys.exit("service account exists but could not be found")
    t = c.post(f"/api/serviceaccounts/{sa_id}/tokens", json={"name": f"token-{__import__('time').strftime('%Y%m%d-%H%M%S')}"})
    if t.status_code not in (200, 201):
        sys.exit(f"could not create the token: {t.status_code} {t.text[:200]}")
    print("Add this line to .env (keep it secret), then: docker compose up -d --force-recreate app healer\n")
    print(f"GRAFANA_TOKEN={t.json()['key']}")
