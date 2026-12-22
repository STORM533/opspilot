# OpsPilot

[![Checks](https://github.com/STORM533/opspilot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/STORM533/opspilot/actions/workflows/ci.yml)
[![Kubernetes rehearsal](https://github.com/STORM533/opspilot/actions/workflows/rehearsal.yml/badge.svg?branch=main)](https://github.com/STORM533/opspilot/actions/workflows/rehearsal.yml)

OpsPilot investigates Alertmanager alerts and shows the evidence behind each diagnosis. Open an incident to see what changed, inspect the metrics and logs, and decide what to check next.

For example, when an API loses its Redis connection, OpsPilot checks Redis availability at the time of the alert. If the sample is missing, it flags the incident for review. Its tools are read-only, so remediation stays with the operator.

## Try it locally

The demo includes a [messaging app](https://github.com/STORM533/messaging-app), Prometheus, Alertmanager, Loki and Grafana. It uses live telemetry with deterministic replay. No model API key is required.

You'll need Git, Python 3, Docker and Docker Compose v2.24.4 or later. Clone both repositories into the same parent directory. Use a trusted Docker host because the demo collectors read the Docker socket.

```sh
git clone https://github.com/STORM533/opspilot.git
git clone https://github.com/STORM533/messaging-app.git
cd opspilot
python3 scripts/setup_access.py
docker compose up -d --build
```

Open [OpsPilot](http://127.0.0.1:8000) and sign in with the token from `cat .opspilot-secrets/operator` in a private terminal. Keep the secrets directory out of version control.

### Investigate your first incident

With [uv](https://docs.astral.sh/uv/) installed, run this command against the disposable demo only.

```sh
uv run --locked python scripts/compose_rehearsal.py
```

The exercise stops the demo app's Redis service, waits for a diagnosis, then restores Redis and verifies recovery. Open **Incidents** and select **MessagingRedisDown** to inspect the evidence. Stop the demo with `docker compose down`.

## Connect your application

Use the standalone stack if you already run Prometheus and Alertmanager. Loki is optional. Each stack monitors one application, in any language, without an application SDK.

From the OpsPilot repository root, prepare the configuration.

```sh
cp -n .env.example .env
cp -n target.example.json target.json
chmod 600 .env
python3 scripts/setup_access.py
```

1. Set `PROM_URL` and optionally `LOKI_URL` in `.env`. Use addresses reachable from the containers.
2. Edit `target.json` using the [example](target.example.json) to match your Prometheus job, Loki service and alert names. The example maps a failed scrape to `availability` and a custom cache metric to `redis`.
3. Run `docker compose -f compose.standalone.yaml up -d --build`.
4. Route matching Alertmanager alerts to `/webhooks/alertmanager` with the generated webhook token. Enable resolved notifications so OpsPilot can track recovery.

<details>
<summary>Example Prometheus rule and Alertmanager receiver</summary>

Add this rule to a Prometheus rule group for the example target.

```yaml
- alert: CheckoutTargetDown
  expr: up{job="checkout-api"} == 0
  for: 30s
```

Add the following entry to Alertmanager's `receivers` and route `CheckoutTargetDown` to `opspilot`. Make `.opspilot-secrets/webhook` available at the credentials path below. The URL assumes Alertmanager runs on the host. On the same Docker network, use `http://opspilot:8000/webhooks/alertmanager`.

```yaml
- name: opspilot
  webhook_configs:
    - url: http://127.0.0.1:8000/webhooks/alertmanager
      send_resolved: true
      http_config:
        authorization:
          credentials_file: /run/secrets/webhook_secret
```

</details>

## Models and integrations

| Option | Configuration |
| --- | --- |
| Replay | Enabled by default. No credentials or model charges. |
| Live model | Set `LLM_PROVIDER` to `gemini`, `anthropic` or `compatible`. Supply the model ID, credentials and token prices in [`.env`](.env.example). For Chat Completions endpoints, also set `LLM_BASE_URL`. |
| Slack | Set `SLACK_WEBHOOK_URL` for incident summaries. |
| Langfuse | Set `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` for tracing. |

After editing `.env`, rerun the startup command for your stack. Choose the active model in **Settings**. Live requests consume provider quota.

## Development

Run the [test suite](tests/) with `uv run --locked python -m pytest -q`. The [CI workflow](.github/workflows/ci.yml) includes database recovery tests, Compose drills and 40 replay cases. The [Kubernetes workflow](.github/workflows/rehearsal.yml) exercises alert delivery, diagnosis, recovery and rollback in a disposable kind cluster.
