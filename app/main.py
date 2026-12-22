import logging
import os
from pathlib import Path
from typing import Annotated, Any, Literal, get_args
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Gauge,
    generate_latest,
)
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.base import RequestResponseEndpoint

from app.access import admit, audit, identify
from app.agent import Cause
from app.config import database
from app.evaluations import evaluate
from app.safety import clean_text
from app.store import ingest, retry_letter
from app.telemetry import ALERT_METRICS

app = FastAPI(openapi_url=None)
logger = logging.getLogger("uvicorn.error")


class Alert(BaseModel):
    fingerprint: str = Field(min_length=1, max_length=128)
    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(max_length=64)
    annotations: dict[str, str] = Field(default_factory=dict, max_length=32)
    startsAt: AwareDatetime
    endsAt: AwareDatetime | None = None


class AlertGroup(BaseModel):
    version: Literal["4"]
    alerts: list[Alert] = Field(min_length=1, max_length=100)


class Feedback(BaseModel):
    verdict: Literal["correct", "wrong", "partial"]
    expected_cause: Cause | None = None
    note: str = Field(default="", max_length=1000)


@app.middleware("http")
async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
    path = str(request.scope["path"])
    if path in {"/", "/healthz", "/readyz"} or path.startswith("/assets/"):
        return await call_next(request)

    client = request.client.host if request.client else "unknown"
    try:
        try:
            actor, scope = identify(request)
        except HTTPException as error:
            if error.status_code != 401:
                return JSONResponse({"detail": error.detail}, status_code=error.status_code)
            actor, scope = "anonymous", "denied"
        retry = await admit(database(), scope, client)
        if retry:
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={
                    "Retry-After": str(retry),
                    **({"WWW-Authenticate": "Bearer"} if scope == "denied" else {}),
                },
            )
        if scope == "denied":
            return JSONResponse(
                {"detail": "Invalid credentials"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state.actor = actor
        response = await call_next(request)
        # Successful mutations are recorded inside the transaction that changes state.
        # Limit metadata to the route template, never query strings or submitted values.
        if scope in {"write", "replay"} or path in {
            "/session",
            "/feedback",
            "/feedback/cases",
            "/audit",
            "/dead-letters",
        }:
            if not getattr(request.state, "audited", False):
                route = getattr(request.scope.get("route"), "path", "unknown")
                async with database().begin() as conn:
                    await audit(conn, actor, f"{request.method} {route}", response.status_code)
        response.headers["Cache-Control"] = "no-store"
        return response
    except SQLAlchemyError:
        logger.error("Operator API storage unavailable")
        return JSONResponse({"detail": "Storage unavailable"}, status_code=503)


@app.get("/session")
async def session(request: Request) -> dict[str, str]:
    return {"actor": request.state.actor}


@app.get("/audit")
async def events(limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[dict[str, Any]]:
    async with database().connect() as conn:
        rows = await conn.execute(
            text("""
            SELECT id,occurred_at,actor,action,target,status
            FROM operator_events ORDER BY id DESC LIMIT :limit
        """),
            {"limit": limit},
        )
        return [dict(row) for row in rows.mappings()]


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
async def readiness() -> dict[str, str]:
    try:
        async with database().connect() as connection:
            await connection.execute(text("SELECT 1 FROM incidents LIMIT 1"))
    except (KeyError, SQLAlchemyError) as exc:
        raise HTTPException(503, "Incident store unavailable") from exc
    return {"status": "ready"}


class ModelChoice(BaseModel):
    profile: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")


@app.get("/settings")
async def settings() -> dict[str, Any]:
    async with database().connect() as connection:
        row = (
            await connection.execute(
                text("""
            SELECT selected, catalog FROM model_settings
        """)
            )
        ).one()
    if not row.catalog:
        raise HTTPException(503, "Waiting for worker settings")
    selected = row.selected or row.catalog["default"]
    if selected not in row.catalog["profiles"]:
        selected = "replay"
    return {**row.catalog, "selected": selected}


@app.put("/settings")
async def update_settings(choice: ModelChoice, request: Request) -> dict[str, str]:
    async with database().begin() as connection:
        saved = await connection.scalar(
            text("""
            UPDATE model_settings SET selected=:choice
            WHERE jsonb_exists(catalog->'profiles',:choice) RETURNING selected
        """),
            {"choice": choice.profile},
        )
        if not saved:
            raise HTTPException(409, "Profile unavailable")
        await audit(connection, request.state.actor, "settings.profile", 200, choice.profile)
        request.state.audited = True
    return {"selected": str(saved)}


@app.get("/overview")
async def overview(days: int = 1) -> dict[str, Any]:
    if days not in (1, 7, 30):
        raise HTTPException(422, "Invalid overview period")
    async with database().connect() as connection:
        result = await connection.execute(
            text("""
            SELECT greatest(0, least(23, floor(extract(epoch FROM (now()-received_at))
                      / :width)::integer)) AS bucket,
                count(*) AS total, count(resolved_at) AS resolved,
                count(*) FILTER (WHERE dead_letters.id IS NOT NULL OR
                    (runs.status='escalated' AND resolved_at IS NULL)) AS attention,
                sum(coalesce(tokens,0)) AS tokens, sum(coalesce(cost_usd,0)) AS cost,
                sum(extract(epoch FROM (finished_at-received_at)))
                    FILTER (WHERE dead_letters.id IS NULL) AS duration,
                count(finished_at) FILTER (WHERE dead_letters.id IS NULL) AS reports
            FROM incidents LEFT JOIN runs ON incidents.id=runs.id
            LEFT JOIN dead_letters ON dead_letters.run_id=runs.id AND retried_at IS NULL
            WHERE received_at >= now() - :days * interval '24 hours'
            GROUP BY bucket
        """),
            {"width": days * 3600, "days": days},
        )
        rows = list(result.mappings())
    buckets = [0] * 24
    for row in rows:
        buckets[23 - row["bucket"]] = row["total"]
    totals = {
        key: sum(r[key] or 0 for r in rows)
        for key in ("total", "resolved", "attention", "tokens", "cost", "duration", "reports")
    }
    return {**totals, "buckets": buckets}


@app.get("/operations")
async def operations() -> dict[str, Any]:
    async with database().connect() as connection:
        age = await connection.scalar(
            text("SELECT extract(epoch FROM now()-max(seen_at)) FROM worker_heartbeat")
        )
    return {
        "heartbeat_age_seconds": float(age) if age is not None else None,
        "worker_healthy": age is not None and age < 30,
        "causes": get_args(Cause),
    }


@app.get("/metrics")
async def metrics() -> Response:
    registry = CollectorRegistry()
    heartbeat = Gauge("opspilot_heartbeat_timestamp", "Latest worker heartbeat", registry=registry)
    letters = Gauge("opspilot_dead_letters", "Unretried failed investigations", registry=registry)
    oldest = Gauge("opspilot_oldest_pending_timestamp", "Oldest outstanding job", registry=registry)
    incidents = Gauge("opspilot_incidents", "Incident count", ["status"], registry=registry)
    tokens = Gauge("opspilot_persisted_tokens", "Model tokens in persisted runs", registry=registry)
    cost = Gauge("opspilot_persisted_cost_usd", "Cost in persisted runs", registry=registry)
    duration = Gauge(
        "opspilot_mean_time_to_report_seconds",
        "Mean elapsed time from accepted alert to finished report",
        registry=registry,
    )
    async with database().connect() as connection:
        letters.set(
            await connection.scalar(
                text("SELECT count(*) FROM dead_letters WHERE retried_at IS NULL")
            )
        )
        oldest.set(
            await connection.scalar(
                text("""
            SELECT COALESCE(extract(epoch FROM min(created_at)),0)
            FROM runs WHERE status IN ('queued','running')
        """)
            )
        )
        heartbeat.set(
            await connection.scalar(
                text("""
            SELECT COALESCE(max(extract(epoch FROM seen_at)), 0) FROM worker_heartbeat
        """)
            )
        )
        result = await connection.execute(
            text("""
            SELECT CASE WHEN resolved_at IS NULL THEN 'open' ELSE 'resolved' END status,
                   count(*) AS total FROM incidents GROUP BY 1
        """)
        )
        for status, total in result:
            incidents.labels(status=status).set(total)
        model_stats = await connection.execute(
            text("""
            SELECT COALESCE(sum(tokens), 0), COALESCE(sum(cost_usd), 0),
                   COALESCE(avg(extract(epoch FROM finished_at - received_at)), 0)
            FROM runs JOIN incidents USING (id) WHERE finished_at IS NOT NULL
        """)
        )
        total_tokens, total_cost, mean_duration = model_stats.one()
        tokens.set(total_tokens)
        cost.set(total_cost)
        duration.set(mean_duration)
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)


@app.post("/webhooks/alertmanager")
async def receive_alert(group: AlertGroup) -> dict[str, int]:
    try:
        await ingest(database(), [alert.model_dump() for alert in group.alerts])
    except (KeyError, SQLAlchemyError) as exc:
        logger.warning("Incident storage unavailable during alert delivery")
        raise HTTPException(503, "Incident store unavailable") from exc
    return {"received": len(group.alerts)}


INCIDENT_QUERY = """
    SELECT incidents.id, incidents.labels, started_at, received_at, resolved_at,
        runs.status AS run_status, runs.provider, runs.model, runs.tokens, runs.steps,
        runs.prompt_version, runs.cost_usd, runs.report, runs.finished_at,
        dead_letters.id AS dead_letter_id
    FROM incidents LEFT JOIN runs ON runs.id = incidents.id
    LEFT JOIN dead_letters ON dead_letters.run_id=runs.id AND dead_letters.retried_at IS NULL
"""


@app.get("/dead-letters")
async def dead_letters(
    limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0
) -> list[dict[str, Any]]:
    async with database().connect() as connection:
        rows = await connection.execute(
            text("""
            SELECT id,run_id,failed_at,reason,attempts FROM dead_letters
            WHERE retried_at IS NULL ORDER BY failed_at,id LIMIT :limit OFFSET :offset
        """),
            {"limit": limit, "offset": offset},
        )
        return [dict(row) for row in rows.mappings()]


@app.post("/dead-letters/{letter_id}/retry", status_code=202)
async def retry_dead_letter(letter_id: UUID, request: Request) -> dict[str, UUID]:
    run_id = await retry_letter(database(), letter_id, request.state.actor)
    if run_id is None:
        raise HTTPException(409, "Dead letter unavailable or already retried")
    request.state.audited = True
    return {"run_id": run_id}


@app.get("/incidents")
async def incidents(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, Any]]:
    async with database().connect() as connection:
        result = await connection.execute(
            text(
                INCIDENT_QUERY
                + " ORDER BY received_at DESC, incidents.id LIMIT :limit OFFSET :offset"
            ),
            {"limit": limit, "offset": offset},
        )
        return [dict(row) for row in result.mappings()]


@app.get("/incidents/{incident_id}")
async def incident(incident_id: UUID) -> dict[str, Any]:
    async with database().connect() as connection:
        row = await connection.execute(
            text(INCIDENT_QUERY + " WHERE incidents.id = :id"), {"id": incident_id}
        )
        result = row.mappings().one_or_none()
        if result is None:
            raise HTTPException(404, "Incident not found")
        return dict(result)


@app.get("/runs/{run_id}/trace")
async def trace(run_id: UUID) -> list[dict[str, Any]]:
    async with database().connect() as connection:
        value = await connection.scalar(
            text("SELECT trace FROM runs WHERE id = :id"), {"id": run_id}
        )
        if value is None:
            raise HTTPException(404, "Run not found")
        return list(value)


@app.post(
    "/incidents/{incident_id}/feedback",
    status_code=201,
)
async def feedback(incident_id: UUID, data: Feedback, request: Request) -> dict[str, UUID]:
    identifier = uuid4()
    async with database().begin() as connection:
        written = await connection.scalar(
            text("""
            INSERT INTO feedback (id, run_id, verdict, note, expected_cause)
            SELECT :id, id, :verdict, :note,
              CASE WHEN :verdict='correct' THEN report->>'cause_code'
                   ELSE CAST(:expected AS text) END FROM runs WHERE id = :run AND report IS NOT NULL
              AND NOT EXISTS (
                SELECT 1 FROM dead_letters WHERE run_id=runs.id AND retried_at IS NULL
              )
            RETURNING id
        """),
            {
                "id": identifier,
                "run": incident_id,
                "verdict": data.verdict,
                "expected": data.expected_cause,
                "note": clean_text(data.note),
            },
        )
        if written is None:
            raise HTTPException(404, "Completed report not found")
        await audit(
            connection, request.state.actor, "feedback." + data.verdict, 201, str(incident_id)
        )
        request.state.audited = True
    return {"id": identifier}


@app.get("/feedback")
async def export_feedback() -> list[dict[str, Any]]:
    async with database().connect() as connection:
        result = await connection.execute(
            text("""
            SELECT feedback.id, run_id, verdict, note, expected_cause,
                   feedback.created_at, labels, report
            FROM feedback JOIN runs ON run_id = runs.id JOIN incidents ON runs.id = incidents.id
            ORDER BY feedback.created_at DESC LIMIT 1000
        """)
        )
        return [dict(row) for row in result.mappings()]


@app.get("/feedback/cases")
async def export_cases() -> list[dict[str, Any]]:
    """Only export the latest labelled review and minimal numeric telemetry."""
    async with database().connect() as connection:
        rows = await connection.execute(
            text("""
            SELECT DISTINCT ON (run_id) feedback.id, labels->>'alertname' AS alert,
                   expected_cause, trace
            FROM feedback JOIN runs ON run_id=runs.id JOIN incidents ON runs.id=incidents.id
            ORDER BY run_id,feedback.created_at DESC,feedback.id DESC LIMIT 1000
        """)
        )
    cases = []
    for identifier, alert, expected, trace in rows:
        if expected not in get_args(Cause) or alert not in ALERT_METRICS:
            continue
        metric = ALERT_METRICS[alert]
        samples = next(
            (
                entry["result"].get("values", [])
                for entry in trace
                if entry["tool"] == "metrics" and entry["result"].get("metric") == metric
            ),
            None,
        )
        if samples is None:
            continue
        failures = next(
            (entry["result"].get("matches", 0) for entry in trace if entry["tool"] == "logs"), 0
        )
        cases.append(
            dict(
                name=f"review-{identifier}",
                alert=alert,
                samples=samples,
                http_failures=failures,
                expected=expected,
            )
        )
    return cases


@app.post("/evals/run")
async def run_evaluations() -> dict[str, Any]:
    return await evaluate("replay")


dashboard = Path(os.getenv("DASHBOARD_DIR", "dashboard/dist"))
if (dashboard / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=dashboard / "assets"), name="dashboard-assets")


@app.get("/", include_in_schema=False)
async def dashboard_page() -> FileResponse:
    if not (dashboard / "index.html").is_file():
        raise HTTPException(404, "Dashboard build unavailable")
    return FileResponse(dashboard / "index.html")
