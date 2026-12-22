import asyncio
import json
import os
import subprocess
import sys

import httpx
import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app import main, profiles
from app.agent import supports
from app.config import model_overrides, model_setting

PROFILE = {
    "id": "internal",
    "provider": "compatible",
    "model": "local-model",
    "base_url": "http://private.invalid/v1",
    "api_key": "fixture-credential",
    "input_price": 0,
    "output_price": 0,
}


def test_standalone_target() -> None:
    script = """
from app.telemetry import ALERT_METRICS, METRICS, TARGET
assert ALERT_METRICS["CheckoutCacheDown"]=="redis"
assert TARGET.job==TARGET.service=="checkout-api"
assert METRICS["redis"]=='min(checkout_cache_ready{job="checkout-api"})'
assert METRICS["availability"]=='min(up{job="checkout-api"})'
assert set(METRICS)=={"availability","redis"}
assert not TARGET.repository
"""
    subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "OPSPILOT_TARGET": "target.example.json"},
        check=True,
    )
    for sample in ([], ["1"], ["NaN"], ["0"]):
        assert supports("availability", {"metric": "availability", "values": sample}) == (
            sample == ["0"]
        )


def test_profile_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROFILES", json.dumps([PROFILE]))
    monkeypatch.setenv("LLM_API_KEY", "original")
    monkeypatch.setenv("LLM_MODEL_FALLBACK", "original-model")
    extra = profiles.profiles()["internal"].settings()

    async def check(values: dict[str, str] | None, expected: str) -> None:
        token = model_overrides.set(values)
        try:
            await asyncio.sleep(0)
            assert model_setting("LLM_API_KEY") == expected
            if values is not None:
                assert not model_setting("LLM_MODEL_FALLBACK")
        finally:
            model_overrides.reset(token)

    async def run() -> None:
        await asyncio.gather(
            check(extra, "fixture-credential"),
            check(None, "original"),
            check({"LLM_PROVIDER": "replay"}, ""),
        )

    asyncio.run(run())
    monkeypatch.setenv("LLM_PROFILES", json.dumps([PROFILE, PROFILE]))
    with pytest.raises(ValueError, match="Duplicate"):
        profiles.profiles()


@pytest.mark.skipif(os.getenv("RECOVERY_TEST") != "1", reason="needs isolated PostgreSQL")
def test_operator_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    url = make_url(os.environ["DATABASE_URL"])
    assert url.database == "opspilot_test" and url.host == "127.0.0.1"
    db = create_async_engine(url)
    monkeypatch.setattr(main, "database", lambda: db)
    monkeypatch.setenv("OPERATOR_TOKEN", "fixture")
    monkeypatch.setenv("LLM_PROFILES", json.dumps([PROFILE]))
    monkeypatch.setenv("LLM_PROVIDER", "replay")

    async def run() -> None:
        await profiles.register(db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://localhost"
        ) as api:
            settings = await api.get("/settings", headers={"Authorization": "Bearer fixture"})
            assert (
                "fixture-credential" not in settings.text and "private.invalid" not in settings.text
            )
            assert settings.json()["profiles"]["internal"]["model"] == "local-model"
            body = {"profile": "internal"}
            assert (await api.put("/settings", json=body)).status_code == 401
            api.headers["Authorization"] = "Bearer fixture"
            assert (await api.put("/settings", json={"profile": "missing"})).status_code == 409
            assert (await api.put("/settings", json=body)).status_code == 200
            await profiles.register(db)
            assert (await profiles.active_settings(db) or {})["LLM_MODEL_PRIMARY"] == "local-model"
            assert (await api.put("/settings", json={"profile": "replay"})).status_code == 200
            assert (await profiles.active_settings(db) or {})["LLM_PROVIDER"] == "replay"
            assert (await api.get("/overview?days=4")).status_code == 422
            for days in [1, 7, 30]:
                result = (await api.get(f"/overview?days={days}")).json()
                assert len(result["buckets"]) == 24 and sum(result["buckets"]) == result["total"]
        await db.dispose()

    asyncio.run(run())
