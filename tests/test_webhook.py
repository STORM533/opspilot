from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(autouse=True)
def isolate_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.main.admit", AsyncMock(return_value=0))
    monkeypatch.setattr("app.main.database", lambda: object())


client = TestClient(app)
payload = {
    "version": "4",
    "alerts": [
        {
            "fingerprint": "abc123",
            "status": "firing",
            "labels": {"alertname": "MessagingApiScrapeMissing"},
            "startsAt": "2026-12-13T10:00:00Z",
        }
    ],
}


@pytest.mark.parametrize(
    ("secret", "authorization", "expected"),
    [
        (None, None, 503),
        ("test-secret", None, 401),
        ("test-secret", "Bearer wrong-secret", 401),
        ("test-secret", "Bearer test-secret", 200),
    ],
)
def test_alert_delivery(
    monkeypatch: pytest.MonkeyPatch,
    secret: str | None,
    authorization: str | None,
    expected: int,
) -> None:
    monkeypatch.setattr("app.main.database", lambda: object())
    intake = AsyncMock()
    monkeypatch.setattr("app.main.ingest", intake)
    monkeypatch.delenv("ALERTMANAGER_WEBHOOK_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", secret)
    headers = {"Authorization": authorization} if authorization is not None else {}
    response = client.post("/webhooks/alertmanager", json=payload, headers=headers)
    assert response.status_code == expected
    if expected == 200:
        assert response.json() == {"received": 1}
        intake.assert_awaited_once()
    else:
        intake.assert_not_called()


def test_invalid_alert_group(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "test-secret")
    response = client.post(
        "/webhooks/alertmanager",
        json={"version": "4", "alerts": []},
        headers={"Authorization": "Bearer test-secret"},
    )
    assert response.status_code == 422
