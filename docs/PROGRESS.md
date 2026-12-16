# OpsPilot progress

| Milestone | Build status | Evidence and remaining checks |
| --- | --- | --- |
| M1 Observability | Collector and Grafana provisioning built | Native Loki and Alloy configuration validation passed. Compose definition validates. The GitHub Actions rehearsal checks Docker log collection. |
| M2 Agent core | Durable intake, queue, report, and provider selection built | Native Redis-outage rehearsal produced and resolved a cited incident. The rehearsal used a simulated Messaging App scrape target and a synthetic Loki readiness record. The real OpenAI demonstration needs configured credentials and prices. |
| M3 Read-only MCP | Allowlisted metrics, logs, Actions history, status, and runbook tools built | Native MCP served two real backend queries in the investigation. GitHub deploy-history access needs a read-only credential. Container resource and restart collection remains open. |
| M4 Reliability and faults | Bounded worker, lease recovery, provider fallback, and circuit breaker built | Native Redis fixture and Compose scenario cover Redis. Broader live fault captures and forced worker-crash rehearsal remain open. |
| M5 Dashboard and evals | Dashboard, feedback, replay suite, and optional Slack and Langfuse adapters built | The React production build passed. Forty deterministic cases passed, with three steps per run. Live-model baseline, manual timing comparison, and external integration checks remain open. |
| M6 Delivery | Local Compose packaging and automated rehearsal built | Deployment is pending discussion. The Kubernetes deployment, rollback evidence, and final video remain open. |

## Recorded checks

On 16 December 2026, Prometheus evaluated the Messaging App Redis alert
against a local fixture exporter. Alertmanager delivered the firing and
resolved webhooks with HTTP 200. PostgreSQL stored the incident, the ARQ
worker received it through Redis, and MCP returned a real Prometheus
sample of `0` and a Loki readiness log. Replay reported
`redis_unavailable` with two evidence links for incident
`93c39ed7-059a-47a6-b663-c543cf03b3df`. Changing the fixture to healthy
resolved the incident. The report was persisted 4.74 seconds after the
webhook was accepted in this fixture rehearsal.

The local checks were run with Python 3.12, PostgreSQL 18.3, Redis 8.0.5,
Loki 3.7.0, Alloy 1.12.2, and Alertmanager 0.28.1. Compose uses PostgreSQL 16.

```sh
uv run --locked ruff check .
uv run --locked mypy app tests scripts
uv run --locked python -m pytest -q
uv run --locked python -m app.evaluations --baseline 1
npm --prefix dashboard run build
docker compose config --quiet
```

The study materials begin with the [guided walkthrough](../study/START-HERE.md).
