# OpsPilot

OpsPilot receives monitoring alerts from the Messaging App. The first slice
routes Prometheus alerts through Alertmanager to an authenticated FastAPI
receiver. Incident storage and investigations are scheduled for M2.

## Run the local demo

Keep the `messaging-app` and `opspilot` checkouts in the same parent directory.
From Messaging App, use its [local setup guide](../messaging-app/README.md#run-locally-with-compose)
to prepare any app configuration you need. Docker Compose runs the demo under
a separate project name. Stop any stack already using the local app or Grafana
ports before starting the demo.

From the Messaging App checkout:

```sh
openssl rand -hex 32 > ../opspilot/.webhook-secret
compose_demo() {
  docker compose -p opspilot-demo -f compose.yaml -f compose.monitoring.yaml \
    -f ../opspilot/deploy/monitoring/compose.yaml "$@"
}
compose_demo up -d --build
compose_demo stop app
compose_demo logs -f opspilot
```

After the 30-second rule hold and Alertmanager's group wait, expect a
`MessagingApiScrapeMissing` firing event and an HTTP 200 in the receiver logs.
Exit the log stream with Ctrl+C, then run `compose_demo start app` to restore the
local replicas. Once all three are scraped successfully, Alertmanager can send
the resolved event. Run `compose_demo down` when finished.

The receiver and Alertmanager use the Compose monitoring network with no
published ports. The shared secret is mounted from a local gitignored file.
The receiver logs only the alert name, status, fingerprint, and start time
from each delivery. Retries can produce duplicate log entries.

## Run the Python checks

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked mypy app tests
uv run --locked python -m pytest -q
```

See the [milestone tracker](docs/PROGRESS.md) and [M1 study guide](docs/study/m1.md).
