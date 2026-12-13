import logging
import os
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import AwareDatetime, BaseModel, Field

app = FastAPI()
logger = logging.getLogger("uvicorn.error")


class Alert(BaseModel):
    fingerprint: str = Field(min_length=1)
    status: Literal["firing", "resolved"]
    labels: dict[str, str]
    startsAt: AwareDatetime


class AlertGroup(BaseModel):
    version: Literal["4"]
    alerts: list[Alert] = Field(min_length=1)


def authenticate(authorization: Annotated[str | None, Header()] = None) -> None:
    secret = os.getenv("ALERTMANAGER_WEBHOOK_SECRET")
    secret_file = os.getenv("ALERTMANAGER_WEBHOOK_SECRET_FILE")
    if secret_file:
        try:
            secret = Path(secret_file).read_text().strip()
        except OSError as exc:
            raise HTTPException(503, "Alert receiver is unconfigured") from exc
    if not secret:
        raise HTTPException(503, "Alert receiver is unconfigured")
    if authorization is None or not compare_digest(
        authorization.encode(), f"Bearer {secret}".encode()
    ):
        raise HTTPException(401, "Invalid webhook credentials")


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/alertmanager", dependencies=[Depends(authenticate)])
def receive_alert(group: AlertGroup) -> dict[str, int]:
    for alert in group.alerts:
        logger.info(
            "alertmanager status=%s alert=%r fingerprint=%r starts_at=%s",
            alert.status,
            alert.labels.get("alertname", ""),
            alert.fingerprint,
            alert.startsAt.isoformat(),
        )
    return {"received": len(group.alerts)}
