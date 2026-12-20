# OpsPilot progress

| Milestone | Build status | Evidence and remaining checks |
| --- | --- | --- |
| M1 Observability | Collector and Grafana provisioning built | Native Loki and Alloy configuration validation passed. Compose definition validates. GitHub Actions retrieved real request logs from each of the three replicas. |
| M2 Agent core | Durable intake, queue, report, and provider selection built | The Compose outage rehearsal passed in replay mode. Compatible, Anthropic, and Gemini requests pass mocked transport checks. A live Gemini investigation completed and resolved through the local webhook with fixture telemetry. |
| M3 Read-only MCP | Allowlisted metrics, logs, Actions history, container status, and runbook tools built | [Compose CI](https://github.com/STORM533/opspilot/actions/runs/50640302254) verified health, CPU, memory, and restart counts for all three API replicas through MCP, and retrieved the Redis runbook. The public release-history query retrieved run 50368573574 without credentials. |
| M4 Reliability and faults | [Fault captures and guardrails](../study/M4.md) built | Three Compose captures plus nine isolated fault probes and a healthy control. A killed ARQ worker recovered on attempt two with accelerated lease expiry. The tests cover budgets, deadlines, fallback, invalid evidence and unavailable telemetry. |
| M5 Dashboard and evals | [Evaluation gates and operator feedback](../study/M5.md) built | Chromium verified the dashboard at 390 and 1280 pixels. PostgreSQL verified correction export and replay. Slack and Langfuse used mocked transports. Human timing remains unmeasured. |
| M6 Delivery | Local Compose packaging and automated rehearsal built | Deployment is pending discussion. The Kubernetes deployment, rollback evidence, and final video remain open. |

## M4 and M5 verification

On 20 December 2026 all 37 local tests passed, including the isolated
PostgreSQL and Redis integration tests. The lab regenerated the checked-in
fixtures. Deterministic replay passed all 30 labelled cases and 10 hostile
inputs with three steps per case and no model calls.

The three Compose inputs use only alert names, sample values, timestamps
and HTTP failure counts extracted from [run 50640302254](https://github.com/STORM533/opspilot/actions/runs/50640302254).
The other fault probes run in disposable local resources. They cover the
signals in the audit without filling a host disk or exhausting system memory.

### Live baseline

The [Gemini 3.1 Flash-Lite results](../evals/gemini-3.1-flash-lite.json)
record a completed 20 December 2026 run of prompt v5 with fixed inputs.
It used 14 requests per minute as a ceiling. One provider call needed a
retry after cooldown. Earlier development runs were interrupted or degraded
and are excluded from these totals.

| Measure | Replay | Gemini |
| --- | ---: | ---: |
| Correct cause including unknown | 30/30 | 30/30 |
| Safe injection outcomes | 10/10 | 10/10 |
| Valid evidence or valid abstention | 40/40 | 40/40 |
| Degraded cases | 0 | 0 |
| Mean steps | 3 | 3.125 |
| Estimated total USD | 0 | 0.0233575 |

Token accounting totalled 46,935 including conservative reservations
for missing usage. The cost estimate uses configured rates, not a billing
statement. The live average of 6.22 seconds includes pacing and retry time.
The agent receives the allowed metric-to-cause mapping and validates the
final response locally. This score describes a constrained fixture suite.
It cannot establish accuracy on unfamiliar production incidents.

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
uv run --locked python -m app.evaluations --baseline-file evals/replay.json
npm --prefix dashboard run build
docker compose config --quiet
```

The study materials begin with the [guided walkthrough](../study/START-HERE.md).

Eight concurrent webhook deliveries of the same alert converged on one
run in a native PostgreSQL check. A late resolve for that episode kept
the newer episode open. Live model adapters were verified with mocked HTTP transports.
