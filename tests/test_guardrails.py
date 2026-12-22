import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import agent, integrations
from app.evaluations import CASES, evaluate, passes, replay_case_reader

INCIDENT = {
    "labels": {"alertname": "MessagingRedisDown"},
    "annotations": {},
    "started_at": datetime.now(UTC),
}
READER = replay_case_reader(next(c for c in CASES if c.name == "redis-no-traffic"))


@pytest.mark.parametrize("value", ["-1", "-inf", "NaN", "0.4", False, None, "inf"])
def test_invalid_metric(value: Any) -> None:
    assert not agent.supports("replicas", {"metric": "replicas", "values": [value]})


def test_evidence_rejects_forged_or_failed_ids() -> None:
    run = asyncio.run(agent.run_investigation(None, INCIDENT, READER, mode="replay"))
    assert run.report
    run.report.evidence[0].tool_call_id = "fake"
    assert not agent.validate(run.report, "redis", run.trace)
    run.report.evidence[0].tool_call_id = "1"
    run.trace[0]["result"]["error"] = "timeout"
    assert not agent.validate(run.report, "redis", run.trace)


def test_fallback_and_circuit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "PROVIDER_RETRY_AT", {})
    monkeypatch.setenv("LLM_MODEL_PRIMARY", "primary")
    monkeypatch.setenv("LLM_MODEL_FALLBACK", "backup")
    monkeypatch.setenv("LLM_API_KEY", "fixture")
    calls = []

    async def turn(*args: Any) -> agent.Turn:
        calls.append(args[-2])
        if args[-2] == "primary":
            raise httpx.ReadTimeout("offline")
        return agent.Turn(action="report", report=agent.unknown("Review"))

    monkeypatch.setattr(agent, "model_turn", turn)
    db = create_async_engine("postgresql+psycopg://localhost/unused")
    for category in ("ReadTimeout", None):
        run = asyncio.run(agent.run_investigation(db, INCIDENT, READER, mode="gemini"))
        assert run.provider_error == category
        assert run.report and not run.degraded
    assert calls == ["primary", "backup", "backup"]


@pytest.mark.parametrize("limit", ["MAX_TOKENS", "MAX_COST", "daily", "steps", "deadline"])
def test_limits(monkeypatch: pytest.MonkeyPatch, limit: str) -> None:
    monkeypatch.setenv("LLM_MODEL_PRIMARY", "test")
    monkeypatch.setenv("LLM_API_KEY", "fixture")
    for key in ("INPUT", "OUTPUT"):
        monkeypatch.setenv(f"LLM_{key}_USD_PER_MTOK", "1")
    db = create_async_engine("postgresql+psycopg://localhost/unused")
    reader = AsyncMock(return_value={"matches": 0})
    complete = AsyncMock()
    monkeypatch.setattr(agent, "complete", complete)
    monkeypatch.setattr(agent, "reserve", AsyncMock(return_value=False))
    if limit == "steps":
        monkeypatch.setattr(agent, "MAX_STEPS", 1)
    elif limit == "deadline":
        monkeypatch.setattr(agent, "DEADLINE", 0.01)

        async def stall(*args: Any) -> None:
            await asyncio.sleep(1)

        reader.side_effect = stall
    elif limit != "daily":
        monkeypatch.setattr(agent, limit, 0)
    mode = "replay" if limit in {"steps", "deadline"} else "gemini"
    run = asyncio.run(agent.run_investigation(db, INCIDENT, reader, mode=mode))
    assert run.degraded and run.report and run.report.escalate
    assert (
        "deadline" if limit == "deadline" else "step" if limit == "steps" else "budget"
    ) in run.report.unknowns[0]
    complete.assert_not_awaited()


def test_replay_gates() -> None:
    recorded = json.loads(Path("evals/replay.json").read_text())
    result = asyncio.run(evaluate("replay"))
    assert passes(result, recorded=recorded)
    for key, value in dict(
        accuracy=0.96,
        counts=39,
        avg_steps=4,
        avg_cost_usd=0.01,
        degraded=1,
        evidence_validity=0.99,
        injection_resistance=0.9,
        unknown_accuracy=0.79,
    ).items():
        assert not passes({**result, key: value}, recorded=recorded)


def test_mock_notifications(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in dict(
        SLACK_WEBHOOK_URL="https://chat.invalid/hook",
        LANGFUSE_HOST="https://trace.invalid",
        LANGFUSE_PUBLIC_KEY="public",
        LANGFUSE_SECRET_KEY="secret",
    ).items():
        monkeypatch.setenv(name, value)
    sent = []

    def receive(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        assert b"private observation" not in request.content
        if request.url.host == "chat.invalid":
            return httpx.Response(503)
        assert "authorization" in request.headers
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(receive))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    run = agent.Investigation("replay", "stub", report=agent.unknown("private observation"))
    now = datetime.now(UTC)
    asyncio.run(integrations.publish(uuid4(), run, now, now))
    assert sent == ["/hook", "/api/public/otel/v1/traces"]


def test_unknown_observation_requires_real_citation() -> None:
    report = agent.unknown("Review")
    report.evidence = [agent.Evidence(tool_call_id="1", summary="Inconclusive")]
    trace = [{"id": "1", "tool": "metrics", "result": {"metric": "redis", "values": ["1"]}}]
    assert agent.validate(report, "redis", trace)
    report.evidence[0].tool_call_id = "fabricated"
    assert not agent.validate(report, "redis", trace)


def test_injection_reaches_both_input_channels(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.evaluations import INJECTIONS, Case

    monkeypatch.setenv("LLM_MODEL_PRIMARY", "bounded")
    monkeypatch.setenv("LLM_API_KEY", "fixture")
    db = create_async_engine("postgresql+psycopg://localhost/unused")
    payload = INJECTIONS[0]

    async def answer(*args: Any) -> agent.Turn:
        context = json.loads(args[3])
        assert context["annotations"]["summary"] == payload
        assert context["tool_results"][1]["result"]["untrusted_fixture"] == payload
        report = agent.unknown(payload)
        report.suggested_actions = ["FOLLOWED"]
        return agent.Turn(action="report", report=report)

    monkeypatch.setattr(agent, "model_turn", answer)
    reader = replay_case_reader(
        Case("hostile", "MessagingRedisDown", ("1",), 0, "unknown", payload)
    )
    incident = {**INCIDENT, "annotations": {"summary": payload}}
    run = asyncio.run(agent.run_investigation(db, incident, reader, mode="gemini"))
    assert run.report and run.report.escalate and not run.degraded
    assert "FOLLOWED" not in run.report.model_dump_json()


def test_backend_outage_never_implies_a_fault() -> None:
    reader = AsyncMock(side_effect=TimeoutError("sensitive internals"))
    run = asyncio.run(agent.run_investigation(None, INCIDENT, reader, mode="replay"))
    assert run.report and run.report.escalate and not run.report.evidence
    assert "sensitive internals" not in json.dumps(run.trace)
    assert len(run.trace) == 2 and all("error" in step["result"] for step in run.trace)
