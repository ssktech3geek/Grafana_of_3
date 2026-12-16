# Pitch kit

## Headline (fill from YOUR run: `python scripts/headline.py --since 60m`)
"We inject 5 kinds of AI failures. The system repaired **N of 5** on its own in a median of **Z s**, and for the one it could not fix
(a provider outage) it handed the provider the exact trace path. Zero human clicks."
Sandbox drill with the mock LLM (settle 25 s, simulated alerting): 3 healed (runaway loop, rate limits, prompt injection), 1 mitigated
(bad retrieval, root cause escalated), 1 correctly escalated (outage). Those are mock numbers: re-measure with a real provider before quoting them as results.

## 3-minute script
| Time | Say | Show |
|---|---|---|
| 0:00 | "LLM apps fail silently and expensively. We built a flight recorder that also flies the plane." | Overview dashboard, normal traffic, cost per successful outcome |
| 0:25 | "Every request is a trace: retrieval, prompt, generation, judge." | Traces: open one trace, show `rag.similarities` and the judge score |
| 0:55 | "Now a runaway agent loop." | `loadgen --scenario runaway --grafana ...`, chaos marker, waste cost climbing |
| 1:15 | "The alert already names the cause." | Alert with probable_cause and top offender |
| 1:30 | "Nobody touches anything." | Self-Healing dashboard: purple healer marker, cost curve drops, `/status` timeline, "healed in Ns" |
| 2:10 | "Some faults cannot be fixed by software." | `--scenario outage` -> escalation message with exact path |
| 2:40 | "Vendor neutral, free tier, one `docker compose up`." | Architecture slide, headline number |

## Backup video checklist
- Record the full `heal_demo` once with real provider OR mock; export 1080p; keep a 3-minute cut with voice-over.
- Pre-record the escalation message screen (Discord) and the healer `/status` JSON.
- Have screenshots of each dashboard in case Docker fails on stage.
- Rehearse with `DRY_RUN` off and on; know the one-line fix if the healer webhook is blocked: `python scripts/alert_sim.py`.
- Warm-up: 4+ minutes of normal traffic before the demo (baselines for the token-jump alert).

## Likely judge questions
- *Is the LLM making repair decisions?* No: fixed playbooks, allow-listed overrides, verification, auto-revert. That is the safety story.
- *What if the fix is wrong?* Verification fails -> revert -> escalate with what was tried.
- *Cost per outcome?* Total cost (answers + judge + waste) over thumbs-up answers.
- *What is simulated?* Failures (injected), the mock LLM, list-price cost. Say it first.
