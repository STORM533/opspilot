import json
import os
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from arq.connections import RedisSettings
from arq.cron import cron

from app.agent import PROMPT_VERSION, Investigation, run_investigation, unknown
from app.config import database
from app.integrations import publish
from app.mcp_client import read_mcp
from app.store import claim, dispatch, finish


async def deliver(ctx: dict[str, Any]) -> None:
    await dispatch(database(), ctx["redis"])


async def investigate(ctx: dict[str, Any], identifier: str) -> None:
    run_id, lease = UUID(identifier), uuid4()
    db = database()
    incident = await claim(db, run_id, lease)
    if incident is None:
        return
    started = datetime.now(UTC)
    mode = os.getenv("LLM_PROVIDER", "replay")
    if incident["attempts"] > 1 and mode != "replay":
        run = Investigation(mode, "unavailable", report=unknown("Previous run interrupted"))
    else:
        run = await run_investigation(db, incident, read_mcp, mode=mode)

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
        await publish(run_id, run, started, datetime.now(UTC))


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://opspilot-redis:6379"))
    functions = [investigate]
    cron_jobs = [cron(deliver, second=set(range(0, 60, 5)), run_at_startup=True)]
    max_jobs = 3
    job_timeout = 100
    keep_result = 0
    max_tries = 1
