"""Read bounded Docker stdout frames from the demo API and forward request events."""

import asyncio
import json
from datetime import datetime
from time import time

import httpx

from app.container_metrics import discover

FIELDS = ("event", "requestId", "method", "route", "status", "durationMs")


def requests(body: bytes, after: int) -> list[list[str]]:
    values = []
    while len(body) >= 8:
        length = int.from_bytes(body[4:8], "big")
        frame = body[8 : 8 + length]
        body = body[8 + length :]
        if len(frame) != length or len(frame) > 8192:
            continue
        stamp, _, payload = frame.partition(b" ")
        try:
            seconds, _, fraction = stamp.decode().removesuffix("Z").partition(".")
            epoch = int(datetime.fromisoformat(seconds + "+00:00").timestamp())
            ns = epoch * 10**9 + int(fraction.ljust(9, "0")[:9])
            if ns <= after:
                continue
            row = json.loads(payload)
        except (UnicodeError, ValueError, OverflowError):
            continue
        if not isinstance(row, dict) or row.get("event") != "http_request":
            continue
        if not all(isinstance(row.get(k), (str, float, int)) for k in FIELDS):
            continue
        record = {key: row[key] for key in FIELDS}
        values.append([str(ns), json.dumps(record, separators=(",", ":"))])
    return values


async def ship(
    engine: httpx.AsyncClient, alloy: httpx.AsyncClient, positions: dict[str, int]
) -> None:
    for replica, identifier in (await discover(engine)).items():
        after = positions.get(identifier, 0)
        res = await engine.get(
            f"containers/{identifier}/logs",
            params={
                "stdout": "true",
                "timestamps": "true",
                "tail": 500,
                "since": max(int(time()) - 60, after // 10**9),
            },
        )
        if res.status_code == 404:
            continue
        res.raise_for_status()
        values = requests(res.content, after)
        if not values:
            continue
        labels = {"service_name": "messaging-api", "replica": f"opspilot-demo-app-{replica}"}
        response = await alloy.post(
            "http://alloy:3500/loki/api/v1/push",
            json={"streams": [{"stream": labels, "values": values}]},
        )
        response.raise_for_status()
        if not after:
            print("Forwarding API replica", replica, "to Alloy")
        positions[identifier] = int(values[-1][0])


async def main() -> None:
    positions: dict[str, int] = {}
    async with (
        httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds="/var/run/docker.sock"),
            base_url="http://docker/v1.44/",
            timeout=4,
        ) as engine,
        httpx.AsyncClient(timeout=4) as alloy,
    ):
        ready = False
        while True:
            try:
                if not ready:
                    health = await alloy.get("http://loki:3100/ready")
                    if health.status_code != 200:
                        print("Waiting for Loki readiness", health.status_code)
                        await asyncio.sleep(2)
                        continue
                    ready = True
                    print("Loki ready")
                await ship(engine, alloy, positions)
            except httpx.HTTPError as exc:
                print("Log transfer failed", type(exc).__name__, exc.request.url.host)
                ready = False
            except (ValueError, KeyError, TypeError) as exc:
                print("Log transfer failed", type(exc).__name__)
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
