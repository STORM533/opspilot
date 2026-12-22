import asyncio
import os
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app import main, store, worker

pytestmark = pytest.mark.skipif(
    os.getenv("RECOVERY_TEST") != "1", reason="needs isolated PostgreSQL"
)


def isolated_db() -> AsyncEngine:
    url = make_url(os.environ["DATABASE_URL"])
    assert url.database == "opspilot_test" and url.host == "127.0.0.1"
    return create_async_engine(url)


async def create_run(db: AsyncEngine) -> UUID:
    fingerprint = uuid4().hex
    await store.ingest(
        db,
        [
            dict(
                fingerprint=fingerprint,
                status="firing",
                labels={"alertname": "MessagingRedisDown"},
                annotations={},
                startsAt=datetime.now(UTC),
            )
        ],
    )
    async with db.connect() as connection:
        value = await connection.scalar(
            text("SELECT id FROM incidents WHERE fingerprint=:f"), {"f": fingerprint}
        )
        assert isinstance(value, UUID)
        return value


def test_poison_job_and_concurrent_redrive(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    db = isolated_db()
    failure = AsyncMock(side_effect=RuntimeError("DO_NOT_LOG"))
    monkeypatch.setattr(worker, "database", lambda: db)
    monkeypatch.setattr(main, "database", lambda: db)
    monkeypatch.setattr(worker, "run_investigation", failure)
    monkeypatch.setenv("LLM_PROVIDER", "replay")
    monkeypatch.setenv("OPERATOR_TOKEN", "test")

    async def run() -> None:
        identifier = await create_run(db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://localhost"
        ) as client:
            headers = {"Authorization": "Bearer test"}
            path = f"/incidents/{identifier}"
            await worker.investigate({}, str(identifier))
            assert (await client.get(path, headers=headers)).json()["run_status"] == "queued"
            await worker.investigate({}, str(identifier))
            await worker.investigate({}, str(identifier))
            assert failure.await_count == 2
            incident = (await client.get(path, headers=headers)).json()
            assert incident["report"]["escalate"] and "DO_NOT_LOG" not in str(incident)
            assert (await client.get("/dead-letters")).status_code == 401
            monkeypatch.setenv("METRICS_TOKEN", "scraper")
            review = await client.post(
                f"{path}/feedback", headers=headers, json={"verdict": "correct"}
            )
            assert review.status_code == 404
            entries = (
                await client.get("/dead-letters", headers=headers, params={"limit": 100})
            ).json()
            entry = next(e for e in entries if e["run_id"] == str(identifier))
            assert entry["attempts"] == 2 and entry["id"] == incident["dead_letter_id"]
            assert (
                "opspilot_dead_letters"
                in (await client.get("/metrics", headers={"Authorization": "Bearer scraper"})).text
            )
            retry = f"/dead-letters/{entry['id']}/retry"
            assert (await client.post(retry)).status_code == 401
            async with db.connect() as c:
                assert not await c.scalar(
                    text("SELECT 1 FROM outbox WHERE run_id=:id"), {"id": identifier}
                )
            replies = await asyncio.gather(*(client.post(retry, headers=headers) for _ in range(4)))
            assert sorted(r.status_code for r in replies) == [202, 409, 409, 409]
            queued = (await client.get(path, headers=headers)).json()
            assert queued["run_status"] == "queued" and queued["dead_letter_id"] is None
            assert queued["report"] is None
            async with db.begin() as c:
                assert (
                    await c.scalar(
                        text("SELECT count(*) FROM outbox WHERE run_id=:id"), {"id": identifier}
                    )
                    == 1
                )
                await c.execute(text("DELETE FROM incidents WHERE id=:id"), {"id": identifier})
        await db.dispose()

    asyncio.run(run())
    assert "DO_NOT_LOG" not in caplog.text


@pytest.mark.parametrize("mode,budget", [("gemini", 1), ("replay", 2)])
def test_expired_workers_stop_at_budget(mode: str, budget: int) -> None:
    async def run() -> None:
        db = isolated_db()
        identifier = await create_run(db)
        for _ in range(budget):
            lease = uuid4()
            assert await store.claim(db, identifier, lease, mode=mode)
            await store.fail_attempt(db, identifier, uuid4())
            assert not await store.claim(db, identifier, uuid4(), mode=mode)
            async with db.begin() as c:
                await c.execute(
                    text("UPDATE runs SET lease_expires_at=now() WHERE id=:id"), {"id": identifier}
                )
        assert not await store.claim(db, identifier, uuid4(), mode="replay")
        async with db.begin() as c:
            assert (
                await c.scalar(
                    text("SELECT attempts FROM dead_letters WHERE run_id=:id"), {"id": identifier}
                )
                == budget
            )
            await c.execute(text("DELETE FROM incidents WHERE id=:id"), {"id": identifier})
        await db.dispose()

    asyncio.run(run())
