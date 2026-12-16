"""Exercise live telemetry and incident recovery in the local Compose project."""

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from time import monotonic, sleep
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = f"http://127.0.0.1:{os.getenv('OPSPILOT_PORT', '8000')}"
TARGET = f"http://127.0.0.1:{os.getenv('MESSAGING_PORT', '8080')}"
GRAFANA = f"http://127.0.0.1:{os.getenv('MESSAGING_GRAFANA_PORT', '3001')}"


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
    response = client.get(f"{API}/incidents")
    response.raise_for_status()
    return list(response.json())


def request_log(client: httpx.Client, request_id: str) -> list[dict[str, Any]]:
    response = client.get(
        f"{GRAFANA}/api/datasources/proxy/uid/messaging-loki/loki/api/v1/query_range",
        params={"query": f'{{service_name="messaging-api"}} | json | requestId="{request_id}"'},
    )
    response.raise_for_status()
    return list(response.json()["data"]["result"])


def main() -> None:
    compose("ps", "--status", "running", "app")
    with httpx.Client(timeout=5) as client:
        wait_for(lambda: client.get(f"{API}/readyz").is_success, "OpsPilot readiness")
        wait_for(lambda: client.get(f"{TARGET}/health").is_success, "Messaging App health")
        replicas = compose("ps", "-q", "--status", "running", "app").splitlines()
        if len(replicas) != 3:
            raise RuntimeError(f"Expected three API replicas, found {len(replicas)}")

        for index in range(1, 4):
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
            result = wait_for(lambda: request_log(client, request_id), "Loki request ID")
            assert all(entry["stream"]["service_name"] == "messaging-api" for entry in result)

        original = {item["id"] for item in incident_list(client)}
        try:
            compose("stop", "redis")

            def diagnosed() -> dict[str, Any] | None:
                return next(
                    (
                        item
                        for item in incident_list(client)
                        if item["id"] not in original
                        and item["labels"].get("alertname") == "MessagingRedisDown"
                        and item["report"]
                        and item["report"]["cause_code"] == "redis_unavailable"
                    ),
                    None,
                )

            incident = wait_for(diagnosed, "Redis outage investigation")
            assert incident is not None
            incident_id = incident["id"]
            trace = client.get(f"{API}/runs/{incident_id}/trace").json()
            assert any(entry["tool"] == "metrics" for entry in trace)
            assert {entry["tool"] for entry in trace} >= {"metrics", "logs"}
        finally:
            compose("start", "redis")

        wait_for(
            lambda: client.get(f"{API}/incidents/{incident_id}").json()["resolved_at"],
            "Alertmanager resolution",
        )
        print(f"Verified three replica logs and Redis outage/resolution for {incident_id}")


if __name__ == "__main__":
    main()
