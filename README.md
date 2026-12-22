# OpsPilot

OpsPilot investigates application alerts using read-only telemetry. The
dashboard links each supported diagnosis to its tool results and escalates
incidents with insufficient evidence.

```mermaid
flowchart LR
    App[Your application] --> Prometheus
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

## Connect your own application

Use **one isolated stack per application**. The standalone stack includes
OpsPilot, PostgreSQL and Redis. It needs an existing Prometheus and Alertmanager.
Loki is optional. The application can use any language and does not need an MCP SDK.
The separate Messaging App checkout is only needed for the bundled demo.

From a fresh checkout, create local configuration files. Keep existing files
if you have already configured secrets.

```sh
cp -n target.example.json target.json
cp -n .env.example .env
chmod 600 .env
python3 scripts/setup_access.py
```

1. In `.env`, set `PROM_URL` and, if available,
   `LOKI_URL`. Use URLs reachable from the MCP container. For example,
   `PROM_URL=http://prometheus:9090` works on a shared Docker network.
   Keep both the checkout and the webhook secret private.
2. In `target.json`, set the application name, Prometheus job and Loki
   `service_name`. For a first test with only Prometheus, use this minimal file.

```json
{
  "name": "Checkout API",
  "job": "checkout-api",
  "service": "checkout-api",
  "alerts": {"CheckoutTargetDown": "availability"}
}
```

3. Start the standalone stack. Recreate the services after changing the target file.

```sh
docker compose -f compose.standalone.yaml up -d --build
```

4. Add a rule like this under an existing Prometheus rule group. Change the job
   and alert name to match your target. Prometheus evaluates the rule.
   Alertmanager groups notifications and sends them to the receiver.

```yaml
- alert: CheckoutTargetDown
  expr: up{job="checkout-api"} == 0
  for: 30s
  labels:
    severity: warning
```

5. Add a receiver under Alertmanager's `receivers` and route the alert to
   `opspilot`. For Alertmanager running on the host, use the example below.
   For a container, attach it to the standalone monitoring network and use
   `http://opspilot:8000/webhooks/alertmanager`. Make the same webhook
   secret file (`.opspilot-secrets/webhook`) available to Alertmanager at the configured path.

```yaml
- name: opspilot
  webhook_configs:
    - url: http://127.0.0.1:8000/webhooks/alertmanager
      send_resolved: true
      http_config:
        authorization:
          credentials_file: /run/secrets/webhook_secret
```

Open [Overview](http://127.0.0.1:8000). Check the worker indicator and
the application in Settings. Test on a disposable scrape target. A zero
`up` sample confirms a failed scrape. Missing data alone cannot establish a cause.
Loki queries expect JSON logs with numeric HTTP `status`, `route` and `requestId`.
The [example target](target.example.json) also maps a custom Redis readiness
metric to the built-in Redis check. Queries come from operator configuration.
Use signals with matching semantics. Unrecognized alerts escalate for review.
Optional `repository` and `workflow` fields enable GitHub Actions lookups.
The dashboard and read APIs assume a trusted local network. Keep the loopback
binding unless you provide access controls.

## Bundled Messaging App demo

Use Docker Engine with Compose v2.24.4 or newer and keep the `opspilot` and `messaging-app`
checkouts beside each other. Run from the OpsPilot checkout.

```sh
python3 scripts/setup_access.py
docker compose up -d --build
```

Open the [OpsPilot dashboard](http://127.0.0.1:8000),
[Grafana](http://127.0.0.1:3001), or
[Messaging App](http://127.0.0.1:8080). The Grafana dashboard
**Messaging API Request Logs** accepts the `X-Request-Id` returned by
`curl -i http://127.0.0.1:8080/health`. Sign in with the generated token from
`.opspilot-secrets/operator`. Configure ports using the gitignored `.env`
described in [the example](.env.example).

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

Keep the entire `.opspilot-secrets` directory private. Only mount the webhook
file into Alertmanager and the metrics file into Prometheus.

## Disposable Kubernetes rehearsal

On a Docker host with kind, kubectl and Python 3.12, use a fresh cluster
and a new capture directory. Allow the runner to use loopback port 18000.

```sh
(
  set -eu
  kind create cluster --name rehearsal --wait 120s
  trap 'kind delete cluster --name rehearsal' EXIT
  docker build -t opspilot:rehearsal .
  docker build -t opspilot-lab:rehearsal -f deploy/k8s/lab/Dockerfile .
  kind load docker-image --name rehearsal opspilot:rehearsal opspilot-lab:rehearsal
  REVISION=$(git rev-parse HEAD) python3 deploy/k8s/rehearse.py kind /tmp/opspilot-trials --context kind-rehearsal
)
```

The runner creates and deletes its own namespace, generates temporary
credentials, and uses replay. Prometheus scrapes bounded lab probes and
a dedicated Redis dependency. Alertmanager sends real firing and resolved
webhooks. Each of the nine probes, the Redis outage and the healthy control
must yield the expected diagnosis. The runner then breaks readiness, rolls
back the API and verifies that the incidents survive. Captures include
alert-to-report and webhook-to-report times. Add `--repeat 3` for three
rounds. These probes measure the investigation pipeline under controlled
conditions. The Compose drills exercise the Messaging App itself.

For a dedicated k3s sandbox import both tagged images into its container
runtime, use `k3s` in place of `kind` in the Python command and specify
that sandbox's context. Verify the CNI enforces NetworkPolicy. The runner
uses ephemeral storage and removes the test namespace. The host and any
cloud resources remain your responsibility.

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

Use **Settings** to switch between replay and worker-configured models.
Sign in and save a selection. PostgreSQL retains the choice
for future investigations. Existing investigations keep their original profile.
Additional models can use different providers. For example, in `.env` add
a local Chat Completions endpoint reachable from the worker.

```dotenv
LLM_PROFILES='[{"id":"local","provider":"compatible","model":"your-model-id","base_url":"http://inference:8080/v1","input_price":0,"output_price":0}]'
```

Use `api_key` for authenticated profiles, and set real prices per million tokens.
Only the worker receives credentials. The daily spending limit covers all profiles.
After editing the environment, recreate the worker with
`docker compose -f compose.standalone.yaml up -d opspilot-worker` or
`docker compose up -d opspilot-worker` for the bundled demo. The trace
records the API mode and model. The worker reserves estimated cost before a
request and reconciles the run total when usage is present. [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) · [Claude Messages](https://platform.claude.com/docs/en/api/messages/create) · [Gemini generateContent](https://ai.google.dev/api/generate-content)

### Recover a failed investigation

An unexpected worker failure gets one automatic retry in replay mode. An
interrupted live attempt goes straight to the dead-letter queue to avoid a
second automatic charge. An uncertain diagnosis still goes to operator review.

Open the failed incident and choose **Retry investigation**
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

The dashboard binds to loopback. Before starting either stack, run
`python3 scripts/setup_access.py`. This preserves existing files. Sign in
using the value of `cat .opspilot-secrets/operator` in a private terminal.
The browser holds it in memory until sign-out or reload. API clients send
`Authorization: Bearer <token>`. Only the sign-in shell, static assets,
`/healthz` and `/readyz` are public. Use HTTPS outside loopback.

The API reads the generated operator, webhook and metrics files separately.
Remove any old default operator token from `.env`. A nonempty `OPERATOR_TOKEN`
overrides the operator file. Optional `OPERATOR_TOKENS` accepts a JSON object
mapping additional operator names to distinct tokens. All operators have
the same permissions. Use **Settings → Operator activity** to review sign-ins,
denied access and actions. The audit records exclude request bodies and tokens.

Run `python3 scripts/setup_access.py --rotate operator` to replace a generated
credential. Substitute `webhook` or `metrics` for the machine credentials.
Update any external consumers and recreate affected containers with
`docker compose up -d --force-recreate` using the same Compose file as startup.
Rotate environment overrides at their source.

PostgreSQL tracks per-client IP limits per minute across API replicas.
The limits are 300 reads, 30 writes, 5 evaluation runs, 120 webhook calls,
60 scrapes and 12 denied requests. A 429 response includes `Retry-After`.

The worker invokes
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
