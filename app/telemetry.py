import json
import math
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import database
from app.safety import clean_text

Tool = Literal["metrics", "logs", "deploys", "status", "runbooks"]
Metric = Literal[
    "availability",
    "redis",
    "mongo",
    "replicas",
    "http_errors",
    "delivery",
    "connections",
    "cpu",
    "memory",
    "pool_timeouts",
    "retained_allocations",
    "unindexed_scans",
    "startup_config_errors",
    "cpu_limit_hits",
    "storage_full_errors",
    "expired_tls_errors",
    "socket_overflows",
    "upstream_429s",
]

METRICS: dict[Metric, str] = {
    "availability": 'min(up{job="messaging-api"})',
    "pool_timeouts": 'max(opspilot_lab_pool_timeouts{job="opspilot-lab"})',
    "retained_allocations": 'max(opspilot_lab_retained_allocations{job="opspilot-lab"})',
    "unindexed_scans": 'max(opspilot_lab_unindexed_scans{job="opspilot-lab"})',
    "startup_config_errors": 'max(opspilot_lab_startup_config_errors{job="opspilot-lab"})',
    "cpu_limit_hits": 'max(opspilot_lab_cpu_limit_hits{job="opspilot-lab"})',
    "storage_full_errors": 'max(opspilot_lab_storage_full_errors{job="opspilot-lab"})',
    "expired_tls_errors": 'max(opspilot_lab_expired_tls_errors{job="opspilot-lab"})',
    "socket_overflows": 'max(opspilot_lab_socket_overflows{job="opspilot-lab"})',
    "upstream_429s": 'max(opspilot_lab_upstream_429s{job="opspilot-lab"})',
    "redis": 'min(redis_up{job="messaging-api"})',
    "mongo": 'min(mongo_up{job="messaging-api"})',
    "replicas": 'sum(up{job="messaging-api"}) or vector(0)',
    "http_errors": "messaging:http_5xx:ratio5m",
    "delivery": "max(messaging:delivery:p95_seconds)",
    "connections": 'sum(ws_connections_active{job="messaging-api"})',
    "cpu": 'sum(opspilot_container_cpu_cores{job="opspilot-containers"})',
    "memory": 'sum(opspilot_container_memory_bytes{job="opspilot-containers"})',
}
ALERT_METRICS: dict[str, Metric] = {
    "TargetDown": "availability",
    "LabPoolTimeouts": "pool_timeouts",
    "LabRetainedAllocations": "retained_allocations",
    "LabUnindexedScans": "unindexed_scans",
    "LabStartupConfigErrors": "startup_config_errors",
    "LabCpuLimitHits": "cpu_limit_hits",
    "LabStorageFullErrors": "storage_full_errors",
    "LabExpiredTlsErrors": "expired_tls_errors",
    "LabSocketOverflows": "socket_overflows",
    "LabUpstream429S": "upstream_429s",
    "MessagingRedisDown": "redis",
    "MessagingMongoDown": "mongo",
    "MessagingApiScrapeMissing": "replicas",
    "MessagingHttpErrorRate": "http_errors",
    "MessagingDeliverySlow": "delivery",
    "MessagingSocketDrop": "connections",
}


class Target(BaseModel):
    """Operator-owned configuration. No URLs or expressions come from webhooks."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    job: str = Field(pattern=r"^[A-Za-z0-9_.:/-]{1,128}$")
    service: str = Field(pattern=r"^[A-Za-z0-9_.:/-]{1,128}$")
    alerts: dict[str, Metric] = Field(default_factory=dict)
    queries: dict[Metric, str] = Field(default_factory=dict)
    repository: str = Field(default="", pattern=r"^[\w.-]+/[\w.-]+$")
    workflow: str = Field(default="", pattern=r"^[\w.-]+$")


def load_target() -> Target:
    path = os.getenv("OPSPILOT_TARGET")
    if not path:
        return Target(
            name="Messaging App",
            job="messaging-api",
            service="messaging-api",
            repository="STORM533/messaging-app",
            workflow="release-aws.yml",
        )
    target = Target.model_validate_json(Path(path).read_text())
    for alert, metric_name in target.alerts.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]{0,127}", alert):
            raise ValueError("Invalid alert name")
        if alert in ALERT_METRICS and ALERT_METRICS[alert] != metric_name:
            raise ValueError("Cannot redefine a built-in alert")
    return target


TARGET = load_target()
ALERT_METRICS.update(TARGET.alerts)
if os.getenv("OPSPILOT_TARGET"):
    # Standalone installs only query the selected job and explicitly configured signals.
    METRICS.clear()
    METRICS.update({"availability": f'min(up{{job="{TARGET.job}"}})', **TARGET.queries})
    for signal in TARGET.alerts.values():
        if signal not in METRICS:
            raise ValueError(f"Missing Prometheus query for {signal}")


def bounded(value: dict[str, Any]) -> dict[str, Any]:
    serialized = json.dumps(value, ensure_ascii=True)
    if len(serialized) <= 4096:
        return value
    return {"error": "Tool result exceeded 4 KB"}


async def prometheus(client: httpx.AsyncClient, query: str, at: datetime) -> list[Any]:
    response = await client.get(
        f"{os.getenv('PROM_URL', 'http://prometheus:9090')}/api/v1/query",
        params={"query": query, "time": at.timestamp()},
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise ValueError("Prometheus query failed")
    return cast(list[Any], payload["data"]["result"])


async def metric(metric_name: Metric, at: datetime) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=5) as client:
        rows = await prometheus(client, METRICS[metric_name], at)
    values = [row["value"][1] for row in rows[:5]]
    return {"metric": metric_name, "values": values, "sample_at": at.isoformat()}


async def logs(at: datetime, minutes: int) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(
            f"{os.getenv('LOKI_URL', 'http://loki:3100')}/loki/api/v1/query_range",
            params={
                "query": f'{{service_name="{TARGET.service}"}} | json | status >= 500',
                "start": int((at - timedelta(minutes=minutes)).timestamp() * 1_000_000_000),
                "end": int(at.timestamp() * 1_000_000_000),
                "limit": 20,
                "direction": "backward",
            },
        )
        response.raise_for_status()
    body = response.json()
    if body.get("status") != "success":
        raise ValueError("Loki query failed")
    result = []
    for stream in body["data"]["result"]:
        for timestamp, line in stream["values"]:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                result.append(
                    {
                        "time_ns": timestamp,
                        "route": clean_text(str(record.get("route", "")))[:80],
                        "status": clean_text(str(record.get("status", "")))[:10],
                        "request_id": clean_text(str(record.get("requestId", "")))[:50],
                    }
                )
    return {"matches": len(result), "requests": result[:12]}


async def deploys(at: datetime, minutes: int) -> dict[str, Any]:
    if not TARGET.repository or not TARGET.workflow:
        return {"error": "Deployment history is not configured"}
    token = os.getenv("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    end = at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    start = (at - timedelta(minutes=minutes)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(
            f"https://api.github.com/repos/{TARGET.repository}"
            f"/actions/workflows/{TARGET.workflow}/runs",
            headers=headers,
            params={"per_page": 5, "created": f"{start}..{end}"},
        )
        response.raise_for_status()
    return {
        "runs": [
            {
                "run_id": int(row["id"]),
                "sha": clean_text(str(row["head_sha"]))[:40],
                "status": clean_text(str(row["conclusion"] or row["status"]))[:32],
                "started": clean_text(str(row["created_at"]))[:40],
            }
            for row in response.json()["workflow_runs"][:5]
        ]
    }


CONTAINER_FIELDS = {
    "opspilot_container_running": "running",
    "opspilot_container_health": "health",
    "opspilot_container_restarts": "restart_count",
    "opspilot_container_cpu_cores": "cpu_cores",
    "opspilot_container_memory_bytes": "memory_bytes",
}


async def status(at: datetime) -> dict[str, Any]:
    if os.getenv("OPSPILOT_TARGET"):
        return {"error": "Demo container collector disabled"}
    names = "|".join(("up", *CONTAINER_FIELDS))
    async with httpx.AsyncClient(timeout=5) as client:
        rows = await prometheus(client, f'{{job="opspilot-containers",__name__=~"{names}"}}', at)
    collector_up = any(row["metric"]["__name__"] == "up" and row["value"][1] == "1" for row in rows)
    if not collector_up:
        return {"error": "Container telemetry unavailable"}
    replicas: dict[int, dict[str, Any]] = {}
    for row in rows:
        labels = row["metric"]
        field = CONTAINER_FIELDS.get(labels["__name__"])
        replica = labels.get("replica", "")
        if field is None or replica not in tuple(str(number) for number in range(1, 11)):
            continue
        value = float(row["value"][1])
        if not math.isfinite(value) or value < 0:
            continue
        record = replicas.setdefault(
            int(replica),
            {
                "replica": int(replica),
                "running": None,
                "health": "unknown",
                "restart_count": None,
                "cpu_cores": None,
                "memory_bytes": None,
            },
        )
        if field == "health":
            if value == 1 and labels.get("state") in {"healthy", "unhealthy", "starting"}:
                record[field] = labels["state"]
        elif field == "running":
            record[field] = value == 1
        elif field in {"restart_count", "memory_bytes"}:
            record[field] = int(value)
        else:
            record[field] = value
    return {"sample_at": at.isoformat(), "replicas": [replicas[key] for key in sorted(replicas)]}


async def runbooks(metric_name: Metric) -> dict[str, Any]:
    async with database().connect() as connection:
        result = await connection.execute(
            text("""
                SELECT key, title, left(content, 512) AS excerpt FROM runbooks
                WHERE document @@ websearch_to_tsquery('english', :query) LIMIT 3
            """),
            {"query": metric_name},
        )
        return {"runbooks": [dict(row) for row in result.mappings()]}


async def read(tool: Tool, metric_name: Metric, at: datetime, minutes: int) -> dict[str, Any]:
    try:
        match tool:
            case "metrics":
                value = await metric(metric_name, at)
            case "logs":
                value = await logs(at, minutes)
            case "deploys":
                value = await deploys(at, minutes)
            case "status":
                value = await status(at)
            case "runbooks":
                value = await runbooks(metric_name)
        return bounded(value)
    except (httpx.HTTPError, SQLAlchemyError, KeyError, ValueError, TypeError):
        return {"error": f"{tool} data unavailable"}
