"""Export local Messaging App container metrics without exposing Docker to MCP."""

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
PROJECT = "com.docker.compose.project"
SERVICE = "com.docker.compose.service"
NUMBER = "com.docker.compose.container-number"
ONEOFF = "com.docker.compose.oneoff"
TARGET = {PROJECT: "opspilot-demo", SERVICE: "app"}


@dataclass
class Container:
    replica: int
    running: bool
    health: str
    restarts: int
    cpu_cores: float | None = None
    memory_bytes: int | None = None


def cpu_cores(stats: dict[str, Any]) -> float | None:
    now = stats.get("cpu_stats", {})
    previous = stats.get("precpu_stats", {})
    total = now.get("system_cpu_usage", 0)
    prior_total = previous.get("system_cpu_usage", 0)
    current_usage = now.get("cpu_usage", {})
    cores = now.get("online_cpus") or len(current_usage.get("percpu_usage", []) or [])
    if prior_total <= 0 or total <= prior_total or cores <= 0:
        return None
    usage = current_usage.get("total_usage", 0) - previous.get("cpu_usage", {}).get(
        "total_usage", 0
    )
    return (usage / (total - prior_total)) * cores if usage >= 0 else None


async def sample(client: httpx.AsyncClient, identifier: str, replica: int) -> Container | None:
    response = await client.get(f"containers/{identifier}/json")
    if response.status_code == 404:
        return None
    response.raise_for_status()
    details = response.json()
    labels = details["Config"]["Labels"] or {}
    if any(labels.get(key) != value for key, value in TARGET.items()):
        return None
    state = details["State"]
    running = state["Running"]
    health = (state.get("Health") or {}).get("Status") if running else None
    container = Container(
        replica=replica,
        running=running,
        health=health if health in {"starting", "healthy", "unhealthy"} else "unknown",
        restarts=details["RestartCount"],
    )
    if running:
        try:
            response = await client.get(
                f"containers/{identifier}/stats", params={"stream": "false"}
            )
            response.raise_for_status()
            stats = response.json()
            container.cpu_cores = cpu_cores(stats)
            container.memory_bytes = stats.get("memory_stats", {}).get("usage")
        except (httpx.HTTPError, TypeError, ValueError):
            # A container can stop while Docker is sampling its resource counters.
            pass
    return container


async def discover(client: httpx.AsyncClient) -> dict[int, str]:
    response = await client.get(
        "containers/json",
        params={
            "all": "true",
            "filters": json.dumps(
                {
                    "label": [f"{key}={value}" for key, value in TARGET.items()],
                }
            ),
        },
    )
    response.raise_for_status()
    targets: dict[int, str] = {}
    for row in response.json():
        labels = row.get("Labels") or {}
        replica = labels.get(NUMBER, "")
        identifier = row["Id"]
        if (
            all(labels.get(key) == value for key, value in TARGET.items())
            and labels.get(ONEOFF, "").lower() != "true"
            and replica in {str(number) for number in range(1, 11)}
            and len(identifier) == 64
            and all(char in "0123456789abcdef" for char in identifier)
        ):
            targets[int(replica)] = identifier
    return targets


async def collect(client: httpx.AsyncClient) -> list[Container]:
    targets = await discover(client)
    samples = await asyncio.gather(
        *(sample(client, identifier, replica) for replica, identifier in sorted(targets.items()))
    )
    return [container for container in samples if container is not None]


def render(containers: list[Container]) -> bytes:
    registry = CollectorRegistry()
    health = Gauge(
        "opspilot_container_health", "Docker health state", ["replica", "state"], registry=registry
    )
    running = Gauge(
        "opspilot_container_running", "Container running", ["replica"], registry=registry
    )
    restarts = Gauge(
        "opspilot_container_restarts", "Docker restart count", ["replica"], registry=registry
    )
    cpu = Gauge("opspilot_container_cpu_cores", "CPU use in cores", ["replica"], registry=registry)
    memory = Gauge(
        "opspilot_container_memory_bytes", "Cgroup memory usage", ["replica"], registry=registry
    )
    for container in containers:
        labels = {"replica": str(container.replica)}
        health.labels(**labels, state=container.health).set(1)
        running.labels(**labels).set(int(container.running))
        restarts.labels(**labels).set(container.restarts)
        if container.cpu_cores is not None:
            cpu.labels(**labels).set(container.cpu_cores)
        if container.memory_bytes is not None:
            memory.labels(**labels).set(container.memory_bytes)
    return generate_latest(registry)


@app.get("/metrics", response_class=Response)
async def metrics() -> Response:
    try:
        async with httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds="/var/run/docker.sock"),
            base_url="http://docker/v1.44/",
            timeout=3,
        ) as client:
            return Response(render(await collect(client)), media_type=CONTENT_TYPE_LATEST)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(503, "Container metrics unavailable") from exc
