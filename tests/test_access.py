import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app import access, main

pytestmark = pytest.mark.skipif(os.getenv("RECOVERY_TEST") != "1", reason="isolated PostgreSQL")


def test_operator_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    # Exercise every protected path before testing revocation. Quotas are tested separately.
    monkeypatch.setitem(access.LIMITS, "denied", 20)
    url = make_url(os.environ["DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.database == "opspilot_test"
    db = create_async_engine(url)
    monkeypatch.setattr(main, "database", lambda: db)
    monkeypatch.setenv("OPERATOR_TOKEN", "local-operator")
    monkeypatch.setenv("OPERATOR_TOKENS", '{"reviewer":"private-fixture"}')
    monkeypatch.setenv("METRICS_TOKEN", "scrape-fixture")
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "hook-fixture")

    def bearer(value: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + value}

    async def check() -> None:
        origin = uuid4().hex
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app, client=(origin, 5000)),
            base_url="http://localhost",
        ) as api:
            assert (await api.get("/healthz")).status_code == 200
            for path in [
                "/settings",
                "/overview",
                "/incidents",
                "/operations",
                "/audit",
                "/runs/" + str(uuid4()) + "/trace",
                "/metrics",
            ]:
                assert (await api.get(path)).status_code == 401
            for secret in ("local-operator", "scrape-fixture", "hook-fixture"):
                assert (await api.get("/session", headers=bearer(secret))).status_code == 401
            assert (await api.get("/metrics", headers=bearer("scrape-fixture"))).status_code == 200
            api.headers.update(bearer("private-fixture"))
            assert (await api.get("/metrics")).status_code == 401
            assert (await api.post("/webhooks/alertmanager", json={})).status_code == 401
            assert (await api.get("/session")).json() == {"actor": "reviewer"}
            response = await api.get("/incidents")
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            assert (await api.put("/settings", json={"profile": "!"})).status_code == 422
            events = (await api.get("/audit?limit=50")).json()
            assert any(
                e["action"] == "PUT /settings" and e["status"] == 422 and e["actor"] == "reviewer"
                for e in events
            )
            assert "fixture" not in str(events)
            assert any(e["action"] == "access.denied" for e in events)
            monkeypatch.setenv("OPERATOR_TOKENS", '{"reviewer":"new-fixture"}')
            assert (await api.get("/session")).status_code == 401
            assert (await api.get("/session", headers=bearer("new-fixture"))).status_code == 200
        await db.dispose()

    asyncio.run(check())


def test_shared_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    url = make_url(os.environ["DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.database == "opspilot_test"
    db = create_async_engine(url)
    monkeypatch.setattr(main, "database", lambda: db)
    monkeypatch.setenv("OPERATOR_TOKEN", "private-fixture")
    monkeypatch.setitem(access.LIMITS, "denied", 2)
    monkeypatch.setitem(access.LIMITS, "read", 3)

    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app, client=(uuid4().hex, 9000)),
            base_url="http://localhost",
        ) as api:
            denied = await asyncio.gather(*(api.get("/session") for _ in range(4)))
            assert sorted(r.status_code for r in denied) == [401, 401, 429, 429]
            api.headers.update({"Authorization": "Bearer private-fixture"})
            reads = await asyncio.gather(*(api.get("/incidents") for _ in range(6)))
            assert sorted(r.status_code for r in reads) == [200, 200, 200, 429, 429, 429]
            assert all(
                1 <= int(r.headers["Retry-After"]) <= 60 for r in reads if r.status_code == 429
            )
            assert (await api.get("/readyz")).is_success
        await db.dispose()

    asyncio.run(check())
