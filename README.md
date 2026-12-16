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

## OpenAI demo

Default Compose and CI use the deterministic replay provider. Replay in
Compose reads live telemetry. The evaluation runner supplies fixed telemetry
for tests.

For the real investigation, use a gitignored `.env` with
`LLM_PROVIDER=openai`, an OpenAI API key, the selected model ID, and that
model's current input and output prices per million tokens. Set the fallback
model and its prices together if you want fallback. Rerun
`docker compose up -d --build` and reproduce the Redis exercise. The worker
reserves estimated cost before requests and uses returned usage when
available. The trace identifies the provider and model. See the
[OpenAI structured outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs).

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
uv run --locked python -m app.evaluations --baseline 1
npm --prefix dashboard ci
npm --prefix dashboard run build
```

The replay cases cover the initial Redis, MongoDB, and scrape diagnosis
rules and verify escalation for ambiguous symptoms. The replay score
measures those inputs. Live OpenAI accuracy needs a separate observed run.

## Security and operations

The dashboard binds to local loopback. Alertmanager authenticates with a
shared secret. Operator writes use the operator token. The worker invokes
fixed MCP tools with bounded arguments, and the tool service removes
sensitive log fields before returning data. Only Alloy mounts the Docker
socket. Use that collector on a trusted local Docker host.

The [progress tracker](docs/PROGRESS.md) records implementation and observed
checks. Start with the [study folder](study/START-HERE.md) for a guided tour.
