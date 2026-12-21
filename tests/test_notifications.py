"""Use only loopback endpoints and synthetic data to verify both HTTP deliveries."""

import asyncio
import base64
import json
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from uuid import uuid4

import pytest

from app.agent import Investigation, run_investigation, unknown
from app.evaluations import Case, replay_case_reader
from app.integrations import publish, slack_summary


def test_local_receivers(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    packets: list[tuple[str, str | None, dict[str, Any]]] = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            data = self.rfile.read(int(self.headers["Content-Length"]))
            packets.append((self.path, self.headers.get("Authorization"), json.loads(data)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                b"ok" if self.path == "/slack" else b'{"partialSuccess":{"rejectedSpans":"0"}}'
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        host = f"http://127.0.0.1:{server.server_port}"
        for key, value in {
            "SLACK_WEBHOOK_URL": host + "/slack",
            "OPSPILOT_DASHBOARD_URL": "http://127.0.0.1:8000/",
            "LANGFUSE_HOST": host,
            "LANGFUSE_PUBLIC_KEY": "local",
            "LANGFUSE_SECRET_KEY": "private",
            "NO_PROXY": "127.0.0.1",
        }.items():
            monkeypatch.setenv(key, value)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        run_id = uuid4()
        now = datetime.now(UTC)
        try:
            run = asyncio.run(
                run_investigation(
                    None,
                    {
                        "labels": {"alertname": "MessagingRedisDown"},
                        "annotations": {},
                        "started_at": now,
                    },
                    replay_case_reader(
                        Case(
                            "test", "MessagingRedisDown", ("0",), 5, "redis_unavailable", "RAW_LOG"
                        )
                    ),
                    mode="replay",
                )
            )
            assert run.report
            run.report.evidence[0].summary = "UNTRUSTED_SUMMARY"
            asyncio.run(
                publish(
                    run_id,
                    run,
                    now,
                    datetime.now(UTC),
                    severity="critical",
                    alert_name="MessagingRedisDown",
                )
            )
        finally:
            server.shutdown()
            thread.join(2)
    slack, trace = packets
    assert slack[:2] == ("/slack", None)
    assert slack[2]["mrkdwn"] is False and not slack[2]["unfurl_links"]
    text = slack[2]["text"]
    assert "CRITICAL" in text and "Redis was unreachable" in text
    assert "redis = 0 (tool 1)" in text and f"http://127.0.0.1:8000/?incident={run_id}" in text
    assert trace[0] == "/api/public/otel/v1/traces"
    assert trace[1] == "Basic " + base64.b64encode(b"local:private").decode()
    span = trace[2]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    assert span["traceId"] == run_id.hex
    fields = {a["key"]: a["value"]["stringValue"] for a in span["attributes"]}
    assert fields["opspilot.cause_code"] == "redis_unavailable"
    for prefix in ("langfuse.trace", "langfuse.observation"):
        assert json.loads(fields[prefix + ".input"]) == {
            "alert": "MessagingRedisDown",
            "metric": "redis",
        }
        assert json.loads(fields[prefix + ".output"]) == {
            "cause_code": "redis_unavailable",
            "escalated": False,
        }
    assert fields["opspilot.steps"] == "3"
    assert "rejected" not in caplog.text
    for value in ("RAW_LOG", "UNTRUSTED_SUMMARY", "private"):
        assert value not in json.dumps([slack[2], trace[2]])


def test_notification_never_relays_alert_prose() -> None:
    run = Investigation("replay", "stub", report=unknown("private material"))
    summary = slack_summary(run, "<!channel>")
    assert "UNKNOWN" in summary and "No confirmed metric" in summary
    assert "channel" not in summary and "private" not in summary
