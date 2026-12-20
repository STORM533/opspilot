import logging
import os
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx

from app.agent import PROMPT_VERSION, Investigation

logger = logging.getLogger(__name__)


async def publish(
    run_id: UUID,
    run: Investigation,
    started: datetime,
    finished: datetime,
) -> None:
    root_cause = run.report.cause_code if run.report else "unknown"
    slack_url = os.getenv("SLACK_WEBHOOK_URL")
    dashboard_url = os.getenv("OPSPILOT_DASHBOARD_URL", "http://127.0.0.1:8000")
    langfuse_url = os.getenv("LANGFUSE_HOST")
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    if not slack_url and not (langfuse_url and public_key and secret_key):
        return

    async with httpx.AsyncClient(timeout=4) as client:
        if slack_url:
            try:
                response = await client.post(
                    slack_url,
                    json={
                        "text": (
                            f"OpsPilot investigation · {root_cause}\n"
                            f"{dashboard_url.rstrip('/')}/?incident={run_id}"
                        ),
                        "mrkdwn": False,
                        "unfurl_links": False,
                    },
                )
                response.raise_for_status()
            except httpx.HTTPError:
                logger.warning("Slack delivery failed for investigation %s", run_id)
        if langfuse_url and public_key and secret_key:
            try:
                response = await client.post(
                    langfuse_url.rstrip("/") + "/api/public/otel/v1/traces",
                    auth=(public_key, secret_key),
                    headers={"x-langfuse-ingestion-version": "4"},
                    json=trace_payload(run_id, run, started, finished),
                )
                response.raise_for_status()
                if response.json().get("partialSuccess", {}).get("rejectedSpans"):
                    logger.warning("Langfuse rejected investigation trace %s", run_id)
            except (httpx.HTTPError, ValueError):
                logger.warning("Langfuse delivery failed for investigation %s", run_id)


def trace_payload(
    run_id: UUID,
    run: Investigation,
    started: datetime,
    finished: datetime,
) -> dict[str, Any]:
    attributes = {
        "langfuse.trace.name": "opspilot-investigation",
        "opspilot.provider": run.provider,
        "opspilot.model": run.model,
        "opspilot.prompt_version": PROMPT_VERSION,
        "opspilot.steps": str(run.steps),
        "opspilot.tokens": str(run.tokens),
        "opspilot.cost_usd": str(run.cost),
        "opspilot.escalated": str(run.report is None or run.report.escalate).lower(),
    }
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": "opspilot"}}]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "opspilot.worker"},
                        "spans": [
                            {
                                "traceId": run_id.hex,
                                "spanId": run_id.hex[-16:],
                                "name": "opspilot-investigation",
                                "kind": 1,
                                "startTimeUnixNano": str(int(started.timestamp() * 1_000_000_000)),
                                "endTimeUnixNano": str(int(finished.timestamp() * 1_000_000_000)),
                                "attributes": [
                                    {"key": key, "value": {"stringValue": value}}
                                    for key, value in attributes.items()
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }
