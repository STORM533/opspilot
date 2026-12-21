import json
import logging
import os
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx

from app.agent import FAULTS, PROMPT_VERSION, Investigation, supports
from app.telemetry import ALERT_METRICS

logger = logging.getLogger(__name__)


def slack_summary(run: Investigation, severity: str) -> str:
    """Only publish verified numbers and local descriptions, never incoming prose."""
    level = severity.lower()
    if level not in {
        "critical",
        "warning",
        "info",
        "error",
        "high",
        "medium",
        "low",
        "p0",
        "p1",
        "p2",
        "p3",
    }:
        level = "unknown"
    cause = "Unknown · operator review needed"
    evidence = "No confirmed metric"
    report = run.report
    if report and report.cause_code != "unknown":
        cited = {item.tool_call_id for item in report.evidence}
        for entry in run.trace:
            if entry["tool"] != "metrics" or entry["id"] not in cited:
                continue
            result = entry["result"]
            metric = next((m for m in ALERT_METRICS.values() if m == result.get("metric")), None)
            if metric and supports(metric, result) and FAULTS[metric][1] == report.cause_code:
                cause = FAULTS[metric][2]
                numbers = [int(float(value)) for value in result["values"]]
                value = min(numbers) if metric in ("redis", "mongo", "replicas") else max(numbers)
                evidence = f"{metric} = {value} (tool {entry['id']})"
                break
    return f"OpsPilot · {level.upper()}\n{cause}\nEvidence · {evidence}"


async def publish(
    run_id: UUID,
    run: Investigation,
    started: datetime,
    finished: datetime,
    *,
    severity: str = "unknown",
    alert_name: str = "unknown",
) -> None:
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
                            f"{slack_summary(run, severity)}\n"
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
                    json=trace_payload(run_id, run, started, finished, alert_name=alert_name),
                )
                response.raise_for_status()
                body = response.json() if response.content else {}
                partial = body.get("partialSuccess", {}) if isinstance(body, dict) else None
                if not isinstance(partial, dict) or partial.get("rejectedSpans", 0) not in (0, "0"):
                    logger.warning("Langfuse rejected investigation trace %s", run_id)
            except (httpx.HTTPError, ValueError):
                logger.warning("Langfuse delivery failed for investigation %s", run_id)


def trace_payload(
    run_id: UUID,
    run: Investigation,
    started: datetime,
    finished: datetime,
    *,
    alert_name: str = "unknown",
) -> dict[str, Any]:
    # Restrict previews to known alert names and validated report fields.
    alert = alert_name if alert_name in ALERT_METRICS else "unknown"
    cause = run.report.cause_code if run.report else "unknown"
    escalated = run.report is None or run.report.escalate
    preview_input = json.dumps({"alert": alert, "metric": ALERT_METRICS.get(alert)})
    preview_output = json.dumps({"cause_code": cause, "escalated": escalated})
    attributes = {
        "langfuse.observation.input": preview_input,
        "langfuse.observation.output": preview_output,
        "langfuse.trace.input": preview_input,
        "langfuse.trace.output": preview_output,
        "langfuse.trace.name": "opspilot-investigation",
        "opspilot.cause_code": cause,
        "opspilot.provider": run.provider,
        "opspilot.model": run.model,
        "opspilot.prompt_version": PROMPT_VERSION,
        "opspilot.steps": str(run.steps),
        "opspilot.tokens": str(run.tokens),
        "opspilot.cost_usd": str(run.cost),
        "opspilot.escalated": str(escalated).lower(),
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
