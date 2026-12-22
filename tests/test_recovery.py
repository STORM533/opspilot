"""Exercise real PostgreSQL leases, Redis and a killed ARQ process on isolated CI services."""

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import uuid4

import psycopg
import pytest
from redis import Redis
from sqlalchemy.engine import make_url

from app.config import database
from app.store import ingest

WORKER = """
import asyncio
import os
import arq
from app import worker

async def fixture(tool, metric, at, minutes):
    if os.getenv("STALL")=="yes":
        await asyncio.sleep(60)
    if tool=="metrics":
        return {"metric":metric,"values":["0"]}
    return {"matches":0}

worker.read_mcp=fixture
arq.run_worker(worker.WorkerSettings)
"""


@pytest.mark.skipif(os.getenv("RECOVERY_TEST") != "1", reason="needs isolated PostgreSQL and Redis")
def test_recover_after_sigkill() -> None:
    url = make_url(os.environ["DATABASE_URL"])
    redis_url = make_url(os.environ["REDIS_URL"])
    assert url.host == redis_url.host == "127.0.0.1"
    assert url.database == "opspilot_test" and redis_url.database == "15"
    queue: Redis = Redis.from_url(os.environ["REDIS_URL"])
    fp = uuid4().hex

    async def seed() -> None:
        db = database()
        await ingest(
            db,
            [
                dict(
                    fingerprint=fp,
                    status="firing",
                    labels={"alertname": "MessagingRedisDown"},
                    annotations={},
                    startsAt=datetime.now(UTC),
                )
            ],
        )
        await db.dispose()

    asyncio.run(seed())
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(hide_password=False), autocommit=True
    ) as pg:
        row = pg.execute("SELECT id FROM incidents WHERE fingerprint=%s", (fp,)).fetchone()
        assert row
        run_id = row[0]
        for stall, expected in (("yes", "running"), ("no", "complete")):
            env = {k: os.environ[k] for k in ("PATH", "DATABASE_URL", "REDIS_URL")}
            proc = subprocess.Popen([sys.executable, "-c", WORKER], env={**env, "STALL": stall})
            try:
                deadline = monotonic() + 25
                while True:
                    row = pg.execute(
                        "SELECT status,attempts,report FROM runs WHERE id=%s", (run_id,)
                    ).fetchone()
                    assert row and proc.poll() is None and monotonic() < deadline
                    if row[0] == expected:
                        break
                    sleep(0.1)
            finally:
                proc.kill()
                proc.wait(timeout=5)
            if stall == "yes":
                assert row[1] == 1 and row[2] is None
                # Accelerate only the two clocks for this job after the process is dead.
                assert queue.expire("arq:in-progress:run-" + str(run_id), 1)
                pg.execute(
                    """UPDATE runs SET lease_expires_at=now()-interval '1 second'
                           WHERE id=%s""",
                    (run_id,),
                )
            else:
                assert row[1] == 2 and row[2]["cause_code"] == "redis_unavailable"
                assert not pg.execute("SELECT 1 FROM outbox WHERE run_id=%s", (run_id,)).fetchone()


@pytest.mark.skipif(os.getenv("RECOVERY_TEST") != "1", reason="needs isolated PostgreSQL")
def test_feedback_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from pydantic import TypeAdapter

    from app.agent import unknown
    from app.config import engine
    from app.evaluations import Case, evaluate
    from app.main import app

    url = make_url(os.environ["DATABASE_URL"])
    assert url.database == "opspilot_test" and url.host == "127.0.0.1"
    engine.cache_clear()
    monkeypatch.setenv("OPERATOR_TOKEN", "fixture")
    headers = {"Authorization": "Bearer fixture"}
    with TestClient(app) as client:
        assert client.get("/operations", headers=headers).status_code == 200
        assert client.get("/feedback/cases").status_code == 401
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(hide_password=False)
        ) as pg:
            identifier = uuid4()
            pg.execute(
                """INSERT INTO incidents(id,fingerprint,started_at,labels,annotations)
              VALUES (%s,%s,now(),'{"alertname":"MessagingRedisDown"}','{}')""",
                (identifier, str(identifier)),
            )
            pg.execute(
                """INSERT INTO runs(id,report,trace,status)
              VALUES (%s,%s::jsonb,
              '[{"id":"1","elapsed_ms":1,"tool":"metrics",
                 "result":{"metric":"redis","values":["0"]}}]',
              'escalated')""",
                (identifier, unknown("Review").model_dump_json()),
            )
        feedback = client.post(
            f"/incidents/{identifier}/feedback",
            headers=headers,
            json=dict(verdict="wrong", expected_cause="redis_unavailable", note="private review"),
        )
        assert feedback.status_code == 201
        exported = client.get("/feedback/cases", headers=headers)
        assert "private review" not in exported.text
        cases = TypeAdapter(list[Case]).validate_json(exported.content)
        match = next(x for x in cases if x.name == "review-" + feedback.json()["id"])
        assert match.expected == "redis_unavailable"
        result = asyncio.run(evaluate("replay", extra=(match,)))
        assert result["accuracy"] == 1 and result["counts"] == 41
    engine.cache_clear()
