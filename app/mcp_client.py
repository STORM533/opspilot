import os
from datetime import datetime
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app.telemetry import Metric, Tool, bounded


async def read_mcp(tool: Tool, metric: Metric, at: datetime, minutes: int) -> dict[str, Any]:
    url = os.getenv("MCP_URL", "http://opspilot-mcp:8000/mcp")
    async with streamablehttp_client(url, timeout=5, sse_read_timeout=5) as (
        receive,
        send,
        _,
    ):
        async with ClientSession(receive, send) as session:
            await session.initialize()
            result = await session.call_tool(
                "read_telemetry",
                {
                    "source": tool,
                    "metric": metric,
                    "at": at.isoformat(),
                    "minutes": minutes,
                },
            )
            if result.isError or result.structuredContent is None:
                return {"error": "MCP tool unavailable"}
            return bounded(result.structuredContent)
