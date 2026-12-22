"""Exercise live telemetry and incident recovery in the local Compose project."""

import argparse
import json
import os
import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = f"http://127.0.0.1:{os.getenv('OPSPILOT_PORT', '8000')}"
TARGET = f"http://127.0.0.1:{os.getenv('MESSAGING_PORT', '8080')}"
GRAFANA = f"http://127.0.0.1:{os.getenv('MESSAGING_GRAFANA_PORT', '3001')}"
SCENARIOS = {
    "redis": ("redis", "MessagingRedisDown", "redis_unavailable"),
    "mongo": ("mongo", "MessagingMongoDown", "mongo_unavailable"),
    "replicas": ("app", "MessagingApiScrapeMissing", "replica_missing"),
}


def operator_headers() -> dict[str, str]:
    token = os.getenv("OPERATOR_TOKEN") or (ROOT / ".opspilot-secrets/operator").read_text().strip()
    return {"Authorization": f"Bearer {token}"}


def compose(*args: str) -> str:
    return subprocess.check_output(
        ["docker", "compose", "--project-name", "opspilot-demo", *args],
        cwd=ROOT,
        text=True,
        timeout=60,
    ).strip()


def wait_for[T](check: Callable[[], T], description: str, timeout: int = 100) -> T:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (httpx.HTTPError, subprocess.CalledProcessError, KeyError):
            pass
        sleep(2)
    raise TimeoutError(description)


def incident_list(client: httpx.Client) -> list[dict[str, Any]]:
    response = client.get(f"{API}/incidents", headers=operator_headers())
    response.raise_for_status()
    return list(response.json())


def request_log(client: httpx.Client, ids: list[str], index: int) -> bool:
    response = client.get(
        f"{GRAFANA}/api/datasources/proxy/uid/messaging-loki/loki/api/v1/query_range",
        params={"query": '{service_name="messaging-api"}', "limit": 500},
    )
    response.raise_for_status()
    streams = response.json()["data"]["result"]
    if len(ids) % 5 == 0:
        print("Loki replicas", [s["stream"].get("replica") for s in streams], flush=True)
    for stream in streams:
        if stream["stream"].get("replica") != f"opspilot-demo-app-{index}":
            continue
        for _, line in stream["values"]:
            record = json.loads(line)
            if record.get("requestId") in ids and record.get("route") == "/health":
                return True
    return False


def main(scenario: str, output: Path | None) -> None:
    target, alert, cause = SCENARIOS[scenario]
    with httpx.Client(timeout=5) as client:
        wait_for(lambda: client.get(f"{API}/readyz").is_success, "OpsPilot readiness")
        wait_for(lambda: client.get(f"{TARGET}/health").is_success, "Messaging App health")
        replicas = compose("ps", "-q", "--status", "running", "app").splitlines()
        if len(replicas) != 3:
            raise RuntimeError(f"Expected three API replicas, found {len(replicas)}")

        for index in range(1, 4):
            request_ids: list[str] = []

            def collected_request() -> bool:
                request_id = compose(
                    "exec",
                    "-T",
                    "--index",
                    str(index),
                    "app",
                    "node",
                    "-e",
                    "fetch('http://127.0.0.1:3000/health')"
                    ".then(response => console.log(response.headers.get('x-request-id')))",
                )
                if not request_id or request_id == "null":
                    raise RuntimeError("Missing request ID")
                request_ids.append(request_id)
                return request_log(client, request_ids, index)

            wait_for(collected_request, f"Loki request log from API replica {index}")

        original = {item["id"] for item in incident_list(client)}
        try:
            compose("stop", target)

            def diagnosed() -> dict[str, Any] | None:
                return next(
                    (
                        item
                        for item in incident_list(client)
                        if item["id"] not in original
                        and item["labels"].get("alertname") == alert
                        and item["report"]
                        and item["report"]["cause_code"] == cause
                    ),
                    None,
                )

            incident = wait_for(diagnosed, f"{scenario} outage investigation")
            assert incident is not None
            incident_id = incident["id"]
            trace = client.get(f"{API}/runs/{incident_id}/trace", headers=operator_headers()).json()
            tools = {entry["tool"] for entry in trace}
            assert "metrics" in tools
            if incident["provider"] == "replay":
                assert "logs" in tools
        finally:
            compose("start", target)

        wait_for(
            lambda: client.get(f"{API}/incidents/{incident_id}", headers=operator_headers()).json()[
                "resolved_at"
            ],
            "Alertmanager resolution",
        )
        if output:
            output.write_text(
                json.dumps(
                    {
                        "scenario": scenario,
                        "provider": incident["provider"],
                        "triage_seconds": (
                            datetime.fromisoformat(incident["finished_at"])
                            - datetime.fromisoformat(incident["received_at"])
                        ).total_seconds(),
                        "alert": alert,
                        "expected_cause": cause,
                        "report": incident["report"],
                        "trace": trace,
                    },
                    indent=2,
                )
                + "\n"
            )
        print(f"Verified three replica logs and {scenario} outage/resolution for {incident_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default="redis")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    main(args.scenario, args.output)
