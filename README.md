# OpsPilot

OpsPilot investigates Messaging App alerts using read-only telemetry. The
dashboard links each supported diagnosis to its tool results and escalates
incidents with insufficient evidence.

```mermaid
flowchart LR
    App[Messaging App] --> Prometheus
    App --> Alloy --> Loki
    Prometheus --> Alertmanager --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    DB --> Outbox --> Queue[(Redis)]
    Queue --> Worker
    Worker --> MCP
    MCP --> Prometheus
    MCP --> Loki
    Worker --> DB
    DB --> Dashboard
```

## Local build and demo

Use Docker Engine with Compose v2.24.4 or newer and keep the `opspilot` and `messaging-app`
checkouts beside each other. Run from the OpsPilot checkout.

```sh
openssl rand -hex 32 > .webhook-secret
chmod 644 .webhook-secret
docker compose up -d --build
```

Open the [OpsPilot dashboard](http://127.0.0.1:8000),
[Grafana](http://127.0.0.1:3001), or
[Messaging App](http://127.0.0.1:8080). The Grafana dashboard
**Messaging API Request Logs** accepts the `X-Request-Id` returned by
`curl -i http://127.0.0.1:8080/health`. The default operator token for feedback
and replay evaluations is `local-operator`. Configure ports and the operator
token using the gitignored `.env` described in [the example](.env.example).

Run the disposable Redis outage exercise after the stack starts. It checks
one request from each API replica, waits for the real Prometheus alert and its
investigation, then restarts Redis and waits for Alertmanager to resolve it.

```sh
uv sync --locked
uv run --locked python scripts/compose_rehearsal.py
docker compose down
```

`docker compose down` stops the stack and preserves local data volumes.
Add `--scenario mongo` or `--scenario replicas` to exercise those
failure paths. Add `--output /tmp/opspilot-fixture.json` to save the
sanitized trace with its expected cause.

The webhook file must be readable by the two demo containers and is ignored
by Git. Keep it in the local checkout.

## Model provider setup

Compose and CI default to deterministic replay, which needs zero model
credentials. Compose replay reads live telemetry. The evaluation runner
supplies fixed telemetry for tests.

To enable a live model, copy `.env.example` to the gitignored `.env` and fill in
`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL_PRIMARY`, and the input and output
prices per million tokens for that model. Use zero prices for a free local
endpoint. A fallback model uses the same provider and its own price settings.

| `LLM_PROVIDER` | Endpoint |
| --- | --- |
| `compatible` | Set `LLM_BASE_URL` to the API base URL, including its version prefix when required. OpsPilot appends `/chat/completions`. Set `LLM_COMPATIBLE_TOKEN_LIMIT_FIELD=max_completion_tokens` for APIs that use that field. |
| `anthropic` | Native Claude Messages API with an Anthropic API key. |
| `gemini` | Native Gemini generateContent API with a Gemini API key. |

After updating `.env`, run `docker compose up -d opspilot-worker` to apply
the worker settings. The next alert uses the configured provider. Re-run the
Redis rehearsal to exercise the live path. The trace
records the API mode and model. The worker reserves estimated cost before a
request and reconciles the run total when usage is present. [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) · [Claude Messages](https://platform.claude.com/docs/en/api/messages/create) · [Gemini generateContent](https://ai.google.dev/api/generate-content)

### Recover a failed investigation

An unexpected worker failure gets one automatic retry in replay mode. An
interrupted live attempt goes straight to the dead-letter queue to avoid a
second automatic charge. An uncertain diagnosis still goes to operator review.

Open the failed incident, enter the operator token and choose **Retry investigation**
after fixing the cause. This starts fresh on the same incident using the current
provider and can consume quota. For API clients, use a bearer operator token with
`GET /dead-letters` and `POST /dead-letters/{letter_id}/retry`. Only the first
request for a letter succeeds (202). Subsequent requests return 409.

Prometheus tracks open failures with `opspilot_dead_letters` and alerts on a
stale or missing heartbeat or a job pending for ten minutes. CI tests the rules
and simulates an aged heartbeat with a stopped worker in a disposable stack.

### Optional notifications

Local tests use loopback HTTP receivers for Slack and Langfuse. They don't
verify account credentials or delivery to a live workspace.

The worker can send a Slack summary when `SLACK_WEBHOOK_URL` is set. Set the
three `LANGFUSE_*` values to export timing, model, token, and cost metadata
through OpenTelemetry. These integrations are disabled with the example
configuration. [Slack webhooks](https://api.slack.com/messaging/webhooks) ·
[Langfuse OpenTelemetry integration](https://langfuse.com/integrations/native/opentelemetry)

## Checks

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked mypy app tests scripts
uv run --locked python -m pytest -q
uv run --locked python -m app.evaluations --baseline-file evals/replay.json
npm --prefix dashboard ci
npm --prefix dashboard run build
```

The [fault lab](scripts/fault_lab.py) covers nine isolated faults and a decoy.
Compose captures Redis, MongoDB and replica outages. The [evaluation runner](app/evaluations.py)
checks 30 labelled cases and ten hostile inputs. Export reviewed corrections
from the operator-authenticated `/feedback/cases` endpoint and pass the
result to `--reviews`. Use [the timing trial](scripts/triage_trial.py) with
the three Compose captures to compare operator and worker triage.
CI runs the crash and feedback tests with temporary PostgreSQL and Redis services.
The disposable Compose job uses a 256 MiB tmpfs for Loki to isolate its
write-ahead log from runner disk pressure. Local runs keep the persistent
`loki-data` volume. Loki throttles writes on a nearly full filesystem even
when its readiness endpoint responds successfully.

For a live baseline, the CLI needs a migrated PostgreSQL database and provider
settings exported into its environment. With Compose running, the following
uses the worker's configured provider and budget. Live requests consume quota.

```sh
docker compose exec -T opspilot-worker sh -c '
  .venv/bin/python -m app.evaluations --mode "$LLM_PROVIDER" --rpm 14 --output /tmp/live.json'
docker compose cp opspilot-worker:/tmp/live.json /tmp/live.json
```

Adjust the rate for your project. The runner waits for the circuit breaker
and retries a provider failure once per case. Steps, cost and duration include
that retry. The evaluation duration includes pacing and is separate from
the incident timeline.

## Security and operations

The dashboard binds to local loopback. Alertmanager authenticates with a
shared secret. Operator writes use the operator token. The worker invokes
fixed MCP tools with bounded arguments, and the tool service removes
sensitive log fields before returning data. A dedicated forwarder reads the demo
API containers' stdout, filters for HTTP request events and sends six
allowlisted fields to Alloy on an internal network. The one-second poll
reads up to 500 recent records per replica with a 60-second lookback.
High traffic or a collector outage can cause gaps. The metrics exporter
and log forwarder use the Docker socket, which grants access to the local Docker
daemon. Run the Compose demo on a trusted local Docker host. The metrics
exporter issues Docker GET requests for the Messaging API replicas and
publishes health, restart count, CPU cores, and cgroup memory to Prometheus.
The MCP server and worker receive telemetry through HTTP services and
have no Docker socket mount. Public deploy history works without a token.
`OPSPILOT_GITHUB_TOKEN` optionally supplies a read-only Actions credential.

## Contributing

Open a pull request and wait for the Python and Compose checks.
To enable the local direct-push guard in a fresh clone, run
`git config --local core.hooksPath .githooks` if you do not already use
a custom hook directory.
