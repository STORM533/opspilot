import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from arq.connections import ArqRedis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.access import audit
from app.agent import unknown
from app.safety import clean_text


async def ingest(db: AsyncEngine, alerts: list[dict[str, Any]]) -> None:
    async with db.begin() as connection:
        for alert in sorted(alerts, key=lambda item: (item["fingerprint"], item["startsAt"])):
            resolved = alert["status"] == "resolved"
            parameters = {
                "id": uuid4(),
                "fingerprint": alert["fingerprint"],
                "start": alert["startsAt"],
                "resolved": ((alert["endsAt"] or datetime.now(UTC)) if resolved else None),
                "labels": json.dumps(
                    {
                        name: clean_text(value)[:256]
                        for name, value in alert["labels"].items()
                        if name in {"alertname", "job", "severity", "mode", "service"}
                    }
                ),
                "annotations": json.dumps(
                    {
                        name: clean_text(value)[:512]
                        for name, value in alert["annotations"].items()
                        if name in {"summary", "description"}
                    }
                ),
            }
            created = await connection.scalar(
                text("""
                INSERT INTO incidents
                    (id, fingerprint, started_at, resolved_at, labels, annotations)
                VALUES (:id, :fingerprint, :start, :resolved,
                        CAST(:labels AS jsonb), CAST(:annotations AS jsonb))
                ON CONFLICT (fingerprint, started_at) DO NOTHING
                RETURNING id
            """),
                parameters,
            )
            if resolved and not created:
                await connection.execute(
                    text("""
                    UPDATE incidents SET resolved_at = :resolved
                    WHERE fingerprint = :fingerprint AND started_at = :start
                      AND resolved_at IS NULL
                """),
                    parameters,
                )
            if created and not resolved:
                await connection.execute(text("INSERT INTO runs (id) VALUES (:id)"), parameters)
                await connection.execute(
                    text("INSERT INTO outbox (run_id) VALUES (:id)"), parameters
                )


async def dispatch(db: AsyncEngine, redis: ArqRedis) -> None:
    async with db.begin() as connection:
        await connection.execute(
            text("""
            INSERT INTO worker_heartbeat (seen_at) VALUES (now())
            ON CONFLICT (id) DO UPDATE SET seen_at = EXCLUDED.seen_at
        """)
        )
        ready = await connection.execute(
            text("""
            SELECT outbox.run_id FROM outbox JOIN runs ON runs.id = outbox.run_id
            WHERE next_attempt_at <= now()
              AND (status = 'queued' OR (status = 'running' AND lease_expires_at < now()))
            ORDER BY next_attempt_at LIMIT 50 FOR UPDATE OF outbox SKIP LOCKED
        """)
        )
        for run_id in ready.scalars():
            await redis.enqueue_job("investigate", str(run_id), _job_id=f"run-{run_id}")
            await connection.execute(
                text("""
                UPDATE outbox SET next_attempt_at = now() + interval '10 seconds'
                WHERE run_id = :id
            """),
                {"id": run_id},
            )


MAX_ATTEMPTS = 2


async def _park(connection: AsyncConnection, run_id: UUID, reason: str) -> None:
    """Caller holds the run lock. Save a safe escalation and stop outbox delivery atomically."""
    params = {
        "id": run_id,
        "letter": uuid4(),
        "reason": reason,
        "report": unknown(reason).model_dump_json(),
    }
    await connection.execute(
        text("""
        INSERT INTO dead_letters (id, run_id, attempts, reason)
        SELECT :letter, id, attempts, :reason FROM runs WHERE id = :id
    """),
        params,
    )
    await connection.execute(
        text("""
        UPDATE runs SET status='escalated', report=CAST(:report AS jsonb),
            finished_at=now(), lease_token=NULL, lease_expires_at=NULL
        WHERE id=:id
    """),
        params,
    )
    await connection.execute(text("DELETE FROM outbox WHERE run_id=:id"), params)


async def claim(db: AsyncEngine, run_id: UUID, lease: UUID, *, mode: str) -> dict[str, Any] | None:
    async with db.begin() as connection:
        params = {"id": run_id, "lease": lease, "provider": mode}
        result = await connection.execute(
            text("""
            SELECT incidents.labels, incidents.annotations, incidents.started_at,
                runs.attempts, runs.provider
            FROM runs JOIN incidents USING(id)
            WHERE runs.id=:id AND (status='queued'
              OR (status='running' AND lease_expires_at <= now()))
            FOR UPDATE OF runs
        """),
            params,
        )
        row = result.mappings().one_or_none()
        if row is None:
            return None
        # Never start a second paid attempt, even if the provider changed on restart.
        if row["attempts"] and (row["provider"] != "replay" or mode != "replay"):
            await _park(connection, run_id, "Live investigation interrupted")
            return None
        if row["attempts"] >= MAX_ATTEMPTS:
            await _park(connection, run_id, "Worker lease expired twice")
            return None
        await connection.execute(
            text("""
            UPDATE runs SET status='running',lease_token=:lease,provider=:provider,
                lease_expires_at=now()+interval '120 seconds',attempts=attempts+1
            WHERE id=:id
        """),
            params,
        )
        return {**row, "attempts": row["attempts"] + 1}


async def fail_attempt(db: AsyncEngine, run_id: UUID, lease: UUID) -> None:
    async with db.begin() as connection:
        result = await connection.execute(
            text("""
            SELECT attempts, provider FROM runs
            WHERE id=:id AND status='running' AND lease_token=:lease AND lease_expires_at>now()
            FOR UPDATE
        """),
            {"id": run_id, "lease": lease},
        )
        row = result.one_or_none()
        if row is None:
            return
        if row.provider != "replay" or row.attempts >= MAX_ATTEMPTS:
            await _park(connection, run_id, "Investigation failed in worker")
        else:
            # The existing outbox row schedules the next delivery.
            await connection.execute(
                text("""
                UPDATE runs SET status='queued',lease_token=NULL,lease_expires_at=NULL
                WHERE id=:id
            """),
                {"id": run_id},
            )


async def retry_letter(db: AsyncEngine, letter_id: UUID, actor: str) -> UUID | None:
    async with db.begin() as connection:
        run_id = await connection.scalar(
            text("""
            UPDATE dead_letters SET retried_at=now()
            WHERE id=:letter AND retried_at IS NULL
            RETURNING run_id
        """),
            {"letter": letter_id},
        )
        if run_id is None:
            return None
        params = {"id": run_id}
        await connection.execute(
            text("""
            UPDATE runs SET status='queued',attempts=0,finished_at=NULL,
                report=NULL,provider=NULL,created_at=now()
            WHERE id=:id
        """),
            params,
        )
        await connection.execute(text("INSERT INTO outbox (run_id) VALUES (:id)"), params)
        await audit(connection, actor, "investigation.retry", 202, str(run_id))
        return UUID(str(run_id))


async def finish(db: AsyncEngine, run_id: UUID, lease: UUID, values: dict[str, Any]) -> bool:
    async with db.begin() as connection:
        result = await connection.scalar(
            text("""
            UPDATE runs SET status = :status, report = CAST(:report AS jsonb),
                trace = CAST(:trace AS jsonb), provider = :provider, model = :model,
                prompt_version = :prompt_version, steps = :steps, tokens = :tokens,
                cost_usd = :cost, finished_at = now(),
                lease_token = NULL, lease_expires_at = NULL
            WHERE id = :id AND lease_token = :lease AND lease_expires_at > now()
            RETURNING id
        """),
            {**values, "id": run_id, "lease": lease},
        )
        if result:
            await connection.execute(text("DELETE FROM outbox WHERE run_id = :id"), {"id": run_id})
        return result is not None
