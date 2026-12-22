"""Verify webhook delivery and resolution against the running demo API."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from compose_rehearsal import operator_headers

ROOT = Path(__file__).resolve().parents[1]


async def main() -> None:
    root_url = f"http://127.0.0.1:{os.getenv('OPSPILOT_PORT', '8000')}"
    token = os.getenv("ALERTMANAGER_WEBHOOK_SECRET")
    if not token:
        token = (ROOT / ".opspilot-secrets/webhook").read_text().strip()
    fingerprint = uuid4().hex
    name = f"DeliveryCheck-{fingerprint}"
    opened = datetime.now(UTC).replace(microsecond=0)
    later = opened + timedelta(seconds=1)

    async with httpx.AsyncClient(base_url=root_url, timeout=5) as client:

        async def deliver(status: str, started: datetime) -> None:
            payload = {
                "version": "4",
                "alerts": [
                    {
                        "fingerprint": fingerprint,
                        "status": status,
                        "labels": {"alertname": name},
                        "startsAt": started.isoformat(),
                        "endsAt": (later + timedelta(seconds=1)).isoformat(),
                    }
                ],
            }
            response = await client.post(
                "/webhooks/alertmanager",
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
            )
            response.raise_for_status()
            assert response.json() == {"received": 1}

        await asyncio.gather(*(deliver("firing", opened) for _ in range(8)))
        await deliver("resolved", opened)
        await deliver("firing", later)
        await deliver("resolved", opened)
        response = await client.get("/incidents", headers=operator_headers(), params={"limit": 100})
        response.raise_for_status()
        episodes = sorted(
            (row for row in response.json() if row["labels"].get("alertname") == name),
            key=lambda row: row["started_at"],
        )
        assert len(episodes) == 2, episodes
        assert all(row["run_status"] for row in episodes), episodes
        assert episodes[0]["resolved_at"] and episodes[1]["resolved_at"] is None, episodes
        await deliver("resolved", later)

    print("Concurrent duplicate delivery and out-of-order resolution passed")


if __name__ == "__main__":
    asyncio.run(main())
