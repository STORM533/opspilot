"""Access policy for the operator API and the two machine clients."""

import json
import os
import re
from pathlib import Path
from secrets import compare_digest

from fastapi import HTTPException, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

# Independent per-minute quotas. Dashboard polling uses at most 60 reads/min per tab.
LIMITS = {"read": 300, "write": 30, "replay": 5, "denied": 12, "webhook": 120, "metrics": 60}


def secret(name: str) -> str:
    path = os.getenv(name + "_FILE")
    try:
        return Path(path).read_text().strip() if path else os.getenv(name, "").strip()
    except OSError:
        return ""


def identify(request: Request) -> tuple[str, str]:
    """Only server-configured names may become audit identities."""
    path = str(request.scope["path"])
    auth = request.headers.get("authorization", "").encode()

    def matches(value: str) -> bool:
        return bool(value) and compare_digest(auth, ("Bearer " + value).encode())

    if path in ("/webhooks/alertmanager", "/metrics"):
        webhook = path == "/webhooks/alertmanager"
        key = secret("ALERTMANAGER_WEBHOOK_SECRET" if webhook else "METRICS_TOKEN")
        if not key:
            raise HTTPException(503, "Service credential unavailable")
        if matches(key):
            return ("alertmanager", "webhook") if webhook else ("prometheus", "metrics")
        raise HTTPException(401, "Invalid service credential")

    try:
        operators = json.loads(os.getenv("OPERATOR_TOKENS") or "{}")
        if not isinstance(operators, dict) or any(
            not re.fullmatch(r"[a-zA-Z0-9_.-]{1,48}", name)
            or not isinstance(value, str)
            or not value.strip()
            for name, value in operators.items()
        ):
            raise ValueError
        primary = os.getenv("OPERATOR_TOKEN", "").strip() or secret("OPERATOR_TOKEN")
        if primary:
            if "operator" in operators:
                raise ValueError
            operators["operator"] = primary
        if len(set(operators.values())) != len(operators):
            raise ValueError
    except ValueError:
        raise HTTPException(503, "Invalid operator configuration") from None
    actor = next(
        (name for name, key in operators.items() if key != "local-operator" and matches(key)), None
    )
    if not actor:
        raise HTTPException(401, "Operator token required")
    if path == "/evals/run":
        return actor, "replay"
    return actor, "read" if request.method in ("GET", "HEAD") else "write"


async def audit(
    conn: AsyncConnection, actor: str, action: str, status: int, target: str | None = None
) -> None:
    await conn.execute(
        text("""
        INSERT INTO operator_events(actor,action,status,target)
        VALUES (:actor,:action,:status,:target)
    """),
        dict(actor=actor, action=action, status=status, target=target),
    )


async def admit(db: AsyncEngine, scope: str, client: str) -> int:
    """An atomic counter across API replicas. Return seconds to retry, or zero."""
    async with db.begin() as conn:
        row = (
            await conn.execute(
                text("""
            INSERT INTO api_limits(scope,client,window_start,hits)
            VALUES (:scope,:client,date_trunc('minute',now()),1)
            ON CONFLICT(scope,client) DO UPDATE SET
                hits = CASE WHEN api_limits.window_start < excluded.window_start
                            THEN 1 ELSE api_limits.hits + 1 END,
                window_start = excluded.window_start
            RETURNING hits, 60 - floor(extract(second FROM now()))::int AS retry
        """),
                {"scope": scope, "client": client},
            )
        ).one()
        if row.hits == 1:
            await conn.execute(
                text("""
                DELETE FROM api_limits WHERE window_start < now() - interval '1 hour'
            """)
            )
        if scope == "denied" and row.hits <= LIMITS[scope]:
            await audit(conn, "anonymous", "access.denied", 401)
        if row.hits > LIMITS[scope]:
            return int(row.retry)
        return 0
