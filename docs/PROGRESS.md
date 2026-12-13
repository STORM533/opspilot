# OpsPilot progress

## M1 Observability

| Backlog | Status | Evidence or next action |
| --- | --- | --- |
| OPS-01 Repository and Python tooling | Local checks pass | Python 3.12, uv lockfile, Ruff, mypy, pytest, pre-commit, and CI workflow. CI awaits a hosted run. |
| OPS-02 Messaging App metrics | Reused | Messaging App commit `d69522b` serves Prometheus metrics and discovers the three local API replicas through Compose DNS. |
| OPS-03 Monitoring stack | Partial | Reused Prometheus and Grafana. Configured Alertmanager routing. The merged Compose config validated. Add Loki and verify application log ingestion. |
| OPS-04 Alert rules | Reused | The Messaging App rule file defines nine alerts, including `MessagingApiScrapeMissing`. |
| OPS-05 Alertmanager webhook | Implemented | The receiver validates the shared secret and alert payload. Five pytest cases pass and the real alert delivery returned HTTP 200. |

Local commands and the stop/start scenario are in the [README](../README.md).
See the [M1 study guide](study/m1.md) for the event path and failure behavior.

Compose configuration validation completed with Compose v2.39.4. This
workspace has no Docker daemon, so the full Compose stack still needs a
runtime check. A native Prometheus 2.53.5 and Alertmanager 0.28.1
run used the existing Messaging App rules and loopback endpoints. With no
Messaging App replica available to scrape, Prometheus fired
`MessagingApiScrapeMissing`. OpsPilot accepted the authenticated webhook
and logged fingerprint `020c785a9f9b6a13` at 13:29 UTC on 13 December 2026.

The local Python workflow passed:

```sh
uv run --locked ruff check .
uv run --locked mypy app tests
uv run --locked python -m pytest -q
```

Next M1 slice is Loki ingestion for Messaging App logs, followed by a
Grafana LogQL query that finds a known request. M2 begins with durable
incident intake and fingerprint deduplication.
