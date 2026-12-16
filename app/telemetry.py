import json
import os
from datetime import datetime, timedelta
from typing import Any, Literal, cast

import httpx
from sqlalchemy import text

from app.config import database
from app.safety import clean_text

Tool = Literal["metrics", "logs", "deploys", "status", "runbooks"]
Metric = Literal[
    "redis",
    "mongo",
    "replicas",
    "http_errors",
    "delivery",
    "connections",
    "cpu",
    "memory",
]

METRICS: dict[str, str] = {
    "redis": 'min(redis_up{job="messaging-api"})',
    "mongo": 'min(mongo_up{job="messaging-api"})',
    "replicas": 'sum(up{job="messaging-api"}) or vector(0)',
    "http_errors": "messaging:http_5xx:ratio5m",
    "delivery": "max(messaging:delivery:p95_seconds)",
    "connections": 'sum(ws_connections_active{job="messaging-api"})',
    "cpu": 'sum(rate(process_cpu_seconds_total{job="messaging-api"}[5m]))',
    "memory": 'sum(process_resident_memory_bytes{job="messaging-api"})',
}
ALERT_METRICS: dict[str, Metric] = {
    "MessagingRedisDown": "redis",
    "MessagingMongoDown": "mongo",
    "MessagingApiScrapeMissing": "replicas",
    "MessagingHttpErrorRate": "http_errors",
    "MessagingDeliverySlow": "delivery",
    "MessagingSocketDrop": "connections",
}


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
                "query": '{service_name="messaging-api"} | json | status >= 500',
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
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        return {"error": "GitHub deploy credentials unavailable"}
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(
            "https://api.github.com/repos/STORM533/messaging-app"
            "/actions/workflows/release-aws.yml/runs",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            params={
                "per_page": 5,
                "created": f"{(at - timedelta(minutes=minutes)).isoformat()}..{at.isoformat()}",
            },
        )
        response.raise_for_status()
    return {
        "runs": [
            {
                "sha": clean_text(str(row["head_sha"]))[:40],
                "status": clean_text(str(row["conclusion"]))[:32],
                "started": clean_text(str(row["created_at"]))[:40],
            }
            for row in response.json()["workflow_runs"]
        ]
    }


async def status(at: datetime) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=5) as client:
        rows = await prometheus(client, 'up{job="messaging-api"}', at)
    return {
        "replicas": [
            {"replica": index, "scrape_ok": row["value"][1] == "1"}
            for index, row in enumerate(rows[:10], start=1)
        ]
    }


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
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return {"error": f"{tool} data unavailable"}
