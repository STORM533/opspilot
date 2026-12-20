import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.container_metrics import NUMBER, PROJECT, SERVICE, collect, render
from app.telemetry import status


def test_exporter_reads_only_matching_compose_replicas() -> None:
    live = "a" * 64
    stopped = "b" * 64
    paths: list[str] = []
    labels = {PROJECT: "opspilot-demo", SERVICE: "app"}

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        paths.append(request.url.path)
        if request.url.path.endswith("/containers/json"):
            assert json.loads(request.url.params["filters"])["label"] == [
                f"{PROJECT}=opspilot-demo",
                f"{SERVICE}=app",
            ]
            return httpx.Response(
                200,
                json=[
                    {"Id": live, "Labels": {**labels, NUMBER: "1"}},
                    {"Id": stopped, "Labels": {**labels, NUMBER: "2"}},
                    {"Id": "c" * 64, "Labels": {**labels, SERVICE: "redis", NUMBER: "3"}},
                ],
            )
        if request.url.path.endswith("/json"):
            running = live in request.url.path
            return httpx.Response(
                200,
                json={
                    "Config": {"Labels": labels},
                    "State": {"Running": running, "Health": {"Status": "healthy"}},
                    "RestartCount": 2,
                },
            )
        assert live in request.url.path
        assert request.url.params["stream"] == "false"
        return httpx.Response(
            200,
            json={
                "cpu_stats": {
                    "online_cpus": 4,
                    "system_cpu_usage": 300,
                    "cpu_usage": {"total_usage": 180},
                },
                "precpu_stats": {"system_cpu_usage": 100, "cpu_usage": {"total_usage": 130}},
                "memory_stats": {"usage": 4096},
            },
        )

    async def run() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            base_url="http://docker/v1.44/",
        ) as client:
            return render(await collect(client))

    result = asyncio.run(run()).decode()
    assert 'opspilot_container_cpu_cores{replica="1"} 1.0' in result
    assert 'opspilot_container_memory_bytes{replica="1"} 4096.0' in result
    assert 'opspilot_container_health{replica="1",state="healthy"} 1.0' in result
    assert 'opspilot_container_running{replica="2"} 0.0' in result
    assert 'opspilot_container_restarts{replica="2"} 2.0' in result
    assert all("c" * 64 not in path for path in paths)


def test_status_distinguishes_stopped_container_from_missing_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def sample(client: httpx.AsyncClient, query: str, at: datetime) -> list[Any]:
        assert 'job="opspilot-containers"' in query
        return [
            {"metric": {"__name__": "up"}, "value": [0, "1"]},
            {
                "metric": {"__name__": "opspilot_container_running", "replica": "2"},
                "value": [0, "0"],
            },
            {
                "metric": {"__name__": "opspilot_container_restarts", "replica": "2"},
                "value": [0, "2"],
            },
        ]

    monkeypatch.setattr("app.telemetry.prometheus", sample)
    result = asyncio.run(status(datetime.now(UTC)))
    assert result["replicas"] == [
        {
            "replica": 2,
            "running": False,
            "health": "unknown",
            "restart_count": 2,
            "cpu_cores": None,
            "memory_bytes": None,
        }
    ]
