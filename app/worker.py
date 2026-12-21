import json
import logging
import os
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from arq.connections import RedisSettings
from arq.cron import cron

from app.agent import PROMPT_VERSION, run_investigation, unknown
from app.config import database, model_overrides, model_setting
from app.integrations import publish
from app.mcp_client import read_mcp
from app.profiles import active_settings, register
from app.store import claim, dispatch, fail_attempt, finish


async def deliver(ctx: dict[str, Any]) -> None:
    await dispatch(database(), ctx["redis"])


async def investigate(ctx: dict[str, Any], identifier: str) -> None:
    token = model_overrides.set(await active_settings(database()))
    try:
        await investigate_selected(identifier)
    finally:
        model_overrides.reset(token)


async def investigate_selected(identifier: str) -> None:
    run_id, lease = UUID(identifier), uuid4()
    db = database()
    mode = model_setting("LLM_PROVIDER", "replay")
    incident = await claim(db, run_id, lease, mode=mode)
    if incident is None:
        return
    started = datetime.now(UTC)
    try:
        run = await run_investigation(db, incident, read_mcp, mode=mode)
    except Exception as exc:
        # Keep provider bodies and telemetry out of logs and the dead-letter queue.
        await fail_attempt(db, run_id, lease)
        logging.getLogger(__name__).error(
            "Investigation %s failed (%s)", run_id, type(exc).__name__
        )
        return

    report = run.report or unknown("The investigation ended without a report")
    written = await finish(
        db,
        run_id,
        lease,
        {
            "status": "escalated" if report.escalate else "complete",
            "report": report.model_dump_json(),
            "trace": json.dumps(run.trace),
            "provider": run.provider,
            "model": run.model,
            "prompt_version": PROMPT_VERSION,
            "steps": run.steps,
            "tokens": run.tokens,
            "cost": run.cost,
        },
    )

    if written:
        await publish(
            run_id,
            run,
            started,
            datetime.now(UTC),
            alert_name=incident["labels"].get("alertname", "unknown"),
            severity=incident["labels"].get("severity", "unknown"),
        )


async def startup(ctx: dict[str, Any]) -> None:
    await register(database())


class WorkerSettings:
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://opspilot-redis:6379"))
    functions = [investigate]
    cron_jobs = [cron(deliver, second=set(range(0, 60, 5)), run_at_startup=True)]
    max_jobs = 3
    job_timeout = 100
    keep_result = 0
    max_tries = 2
