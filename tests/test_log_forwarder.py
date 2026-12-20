import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app import log_forwarder


def frame(payload: bytes) -> bytes:
    data = b"2026-12-20T15:00:00.123456789Z " + payload + b"\n"
    return b"\x01\x00\x00\x00" + len(data).to_bytes(4, "big") + data


def test_checkpoint_after_delivery_only(monkeypatch: pytest.MonkeyPatch) -> None:
    identifier = "a" * 64
    monkeypatch.setattr(log_forwarder, "discover", AsyncMock(return_value={2: identifier}))
    line = dict(
        event="http_request",
        requestId="probe",
        method="GET",
        route="/health",
        durationMs=1,
        status=200,
        secret="private",
    )
    body = frame(b"invalid") + frame(b'{"event":"other"}') + frame(json.dumps(line).encode())
    assert not log_forwarder.requests(body[:-1], 0)
    attempts = []

    def docker(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/v1.44/containers/{identifier}/logs"
        assert request.url.params["timestamps"] == "true"
        return httpx.Response(200, content=body)

    def alloy(request: httpx.Request) -> httpx.Response:
        assert b"private" not in request.content
        (stream,) = json.loads(request.content)["streams"]
        assert stream["stream"] == {
            "service_name": "messaging-api",
            "replica": "opspilot-demo-app-2",
        }
        ((stamp, record),) = stream["values"]
        assert stamp.endswith("123456789") and json.loads(record)["requestId"] == "probe"
        attempts.append(stamp)
        return httpx.Response(503 if len(attempts) == 1 else 204)

    async def run() -> None:
        positions: dict[str, int] = {}
        async with (
            httpx.AsyncClient(
                transport=httpx.MockTransport(docker), base_url="http://docker/v1.44/"
            ) as engine,
            httpx.AsyncClient(transport=httpx.MockTransport(alloy)) as client,
        ):
            with pytest.raises(httpx.HTTPStatusError):
                await log_forwarder.ship(engine, client, positions)
            assert not positions
            await log_forwarder.ship(engine, client, positions)
            await log_forwarder.ship(engine, client, positions)
            assert positions[identifier] == int(attempts[0]) and len(attempts) == 2

    asyncio.run(run())
