import os
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AwareDatetime, Field

from app.telemetry import Metric, Tool, read

mcp = FastMCP(
    "OpsPilot read-only telemetry",
    stateless_http=True,
    json_response=True,
    max_request_body_size=8192,
    transport_security=TransportSecuritySettings(
        allowed_hosts=os.getenv("MCP_ALLOWED_HOSTS", "opspilot-mcp:8000,127.0.0.1:*").split(","),
    ),
)


@mcp.tool()
async def read_telemetry(
    source: Tool,
    metric: Metric,
    at: AwareDatetime,
    minutes: Annotated[int, Field(ge=1, le=360)],
) -> dict[str, Any]:
    """Read a bounded slice of Messaging App metrics, logs, deploys, status, or runbooks."""
    if at > datetime.now(UTC) + timedelta(minutes=1):
        return {"error": "Requested sample time is in the future"}
    return await read(source, metric, at, minutes)


app = mcp.streamable_http_app()
