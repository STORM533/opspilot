"""Verify the worker's MCP connection from inside the Compose project."""

import asyncio
from datetime import UTC, datetime

import httpx

from app.mcp_client import read_mcp


async def main() -> None:
    async with asyncio.timeout(90):
        while True:
            try:
                result = await read_mcp("status", "replicas", datetime.now(UTC), 5)
            except (httpx.HTTPError, ExceptionGroup):
                await asyncio.sleep(2)
                continue
            replicas = result.get("replicas", [])
            if len(replicas) == 3 and all(
                row["health"] == "healthy"
                and row["running"]
                and row["restart_count"] is not None
                and row["restart_count"] >= 0
                and row["cpu_cores"] is not None
                and row["memory_bytes"] is not None
                and row["memory_bytes"] > 0
                for row in replicas
            ):
                break
            await asyncio.sleep(2)
    for name in ("cpu", "memory"):
        metric = await read_mcp("metrics", name, datetime.now(UTC), 5)
        assert metric["values"] and float(metric["values"][0]) >= 0, metric

    guide = await read_mcp("runbooks", "redis", datetime.now(UTC), 5)
    assert any(row["key"] == "redis" for row in guide["runbooks"]), guide
    print("MCP returned health, CPU, memory, restart counts, and Redis runbook for the live stack")


if __name__ == "__main__":
    asyncio.run(main())
