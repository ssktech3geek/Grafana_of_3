# Self-healing design

**Scope.** Repairs runtime/config faults. It never changes code or secrets. If a fix needs code or a human decision it escalates.

## Loop
1. **Detect**: Grafana alert -> webhook `POST /grafana/alerts` (Bearer `HEALER_TOKEN`). The rule's `playbook` label picks the playbook.
2. **Diagnose**: PromQL finds the top offender (error_type, stage, prompt_version, user_id, pattern) and cost shape (waste share, tokens per call).
3. **Repair**: allow-listed overrides via `PUT /admin/overrides` (token, TTL, reason). Dry-run mode only reports.
4. **Verify**: after `HEALER_SETTLE_SECONDS`, re-query the same signal. `True` = healed; `None` (no traffic) = retry once, then "inconclusive".
5. **Revert + escalate** if verification fails. Escalation = dashboard, TraceQL for culprit traces (top 3 trace links from Tempo), span and attribute to inspect, config keys to change, what was tried.
6. **Mitigated** (not healed): the symptom is contained but the root cause remains (e.g. empty retrieval); the human still gets an escalation.

## Allow-listed overrides (`app/overrides.py`)
`max_loop_iterations` 1-8, `top_k` 1-8, `max_context_chars`, `llm_timeout_s`, `retry_backoff_s`, `force_fallback`, `auto_fallback`,
`strict_grounding`, `guard_mode` (flag|block), `prompt_version_pin`, `throttle_users`. TTL 10 s - 1 h.

## Safety rails
Allow-list + validation, token auth, dry-run, per-playbook cooldown, suppression window while a verified repair is in force
(`lag_s`, bounded so a new worse incident is not hidden), hourly action budget, auto-expiry, revert on failed verification,
audit log (app log, `/status`, Grafana annotations tagged `healer`), healer metrics (`healer_incidents_total`, `healer_actions_total`, `healer_time_to_recover_seconds`).
Playbooks are fixed rules: no LLM decides or triggers actions.

## Known limits
- Alert windows lag a fix (2-5 min), so diagnoses can reflect the previous fault for a moment (seen once in drills: an outage was first labelled `rate_limit`).
- Verification needs traffic. Thresholds were tuned on the mock; recalibrate on a real provider (`grafana/gen/alerts.py` `T`).
- Tempo trace lookup and Grafana explore links are untested against a real Tempo; the TraceQL is always included as text.
- One repair attempt per incident by design; a second identical attempt would not add information.
