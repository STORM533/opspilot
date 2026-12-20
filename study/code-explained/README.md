# Follow a Redis alert through the code

| Read in order | What to find |
| --- | --- |
| [Compose overlay](../../deploy/monitoring/compose.yaml) | Monitoring owns target data collection. The worker reaches MCP across the investigations network. |
| [Webhook and endpoints](../../app/main.py) | Find `receive_alert`, then find the list and trace endpoints the browser uses. |
| [Migration](../../migrations/versions/0001_incidents.py) and [store](../../app/store.py) | Follow the unique fingerprint and start time through intake, queue dispatch, and completion. |
| [ARQ worker](../../app/worker.py) | Follow the lease token through an investigation to its final report. |
| [Agent](../../app/agent.py) | Find the replay and live-provider branches and the evidence validation that runs after either. |
| [Telemetry](../../app/telemetry.py) | Find the allowlisted Redis query and the Loki query for readiness failures. |
| [Dashboard](../../dashboard/src/main.tsx) | See how the report's evidence IDs link to expandable tool results. |

Work through the [milestone guides](../INDEX.md) for run commands,
failure exercises, and vocabulary.
