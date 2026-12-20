# OpsPilot progress

| Milestone | Build status | Evidence and remaining checks |
| --- | --- | --- |
| M1 Observability | Collector and Grafana provisioning built | Native Loki and Alloy configuration validation passed. Compose definition validates. GitHub Actions retrieved real request logs from each of the three replicas. |
| M2 Agent core | Durable intake, queue, report, and provider selection built | The Compose outage rehearsal passed in replay mode. Compatible, Anthropic, and Gemini requests pass mocked transport checks. A live Gemini investigation completed and resolved through the local webhook with fixture telemetry. |
| M3 Read-only MCP | Allowlisted metrics, logs, Actions history, container status, and runbook tools built | [Compose CI](https://github.com/STORM533/opspilot/actions/runs/50640302254) verified health, CPU, memory, and restart counts for all three API replicas through MCP, and retrieved the Redis runbook. The public release-history query retrieved run 50368573574 without credentials. |
| M4 Reliability and faults | Bounded worker, lease recovery, provider fallback, and circuit breaker built | Native fixture covers Redis. Compose rehearsal supports Redis, MongoDB, and replica loss. Broader live fault captures and forced worker-crash rehearsal remain open. |
| M5 Dashboard and evals | Dashboard, feedback, replay suite, and optional Slack and Langfuse adapters built | The React build passed. Chromium verified incident selection, evidence links, feedback, and replay results. Forty deterministic cases passed, with three steps per run. Live-model baseline, manual timing comparison, and external integration checks remain open. |
| M6 Delivery | Local Compose packaging and automated rehearsal built | Deployment is pending discussion. The Kubernetes deployment, rollback evidence, and final video remain open. |

## Recorded checks

On 20 December 2026, a native run used the real Gemini 3.1 Flash-Lite API
with synthetic telemetry behind the MCP service. The API, PostgreSQL, Redis,
and ARQ worker accepted and investigated alert
`1ed63a84-611d-49fa-9051-322adea053bf`. The report cited the fixture Redis
availability metric and resolved after a second webhook. The provider
reported 2,798 tokens. OpsPilot estimated $0.001062 at configured paid-tier
rates. The fixture run is separate from the keyless Compose outage rehearsal.

The [GitHub Actions Compose rehearsal](https://github.com/STORM533/opspilot/actions/runs/49763655266)
retrieved logs from all three real Messaging App replicas, investigated
a Redis outage in replay mode, and verified alert resolution after Redis
restarted. It recorded incident `b304def3-d5fb-4ddd-9409-8eb901c08f86`.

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

Eight concurrent webhook deliveries of the same alert converged on one
run in a native PostgreSQL check. A late resolve for that episode kept
the newer episode open. Live model adapters were verified with mocked HTTP transports.
