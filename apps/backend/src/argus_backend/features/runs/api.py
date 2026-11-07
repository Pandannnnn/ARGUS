"""Run use cases: start, end, read the active run and export a run's records."""

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from argus_backend.features.agent.models import AgentAnalysis, AnalysisStatus
from argus_backend.features.missions.executions import open_run_executions
from argus_backend.features.runs.manifest import build_manifest
from argus_backend.features.runs.models import Artifact, ClockKind, ModelExchange, Run, RunEvent
from argus_backend.features.runs.recording import active_run, record_event
from argus_backend.features.runs.repository import add_run, get_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, RejectionResult, Scope
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])

RunManager = Annotated[Principal, Depends(require_scope(Scope.RUN_MANAGE))]
ContextReader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404, 409)
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartRunRequest(_Model):
    label: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    clock_kind: ClockKind = ClockKind.SIMULATION


class RunView(_Model):
    run_id: UUID
    label: str | None
    clock_kind: ClockKind
    status: Literal["active", "ended"]
    created_at: datetime
    ended_at: datetime | None
    started_by: UUID | None


class EventView(_Model):
    event_id: UUID
    sequence: int
    event_type: str
    proposal_id: UUID | None
    mission_id: UUID | None
    revision: int | None
    approval_id: UUID | None
    execution_id: UUID | None
    plan_id: UUID | None
    principal_id: UUID | None
    sim_time_ns: int | None
    """Simulation clock of the run; null for events without simulation context."""
    recorded_at: datetime
    """Wall-clock time the backend recorded the event."""
    duration_wall_ms: float | None
    """Measured wall-clock processing/inference duration, if any."""
    payload: dict[str, Any]


class ModelExchangeView(_Model):
    exchange_id: UUID
    provider: str
    model: str
    request: Any
    response: Any | None
    error: str | None
    started_at: datetime
    duration_wall_ms: float | None


class ArtifactView(_Model):
    artifact_id: UUID
    path: str
    sha256: str
    size_bytes: int
    media_type: str
    created_at: datetime


class MissionCorrelation(_Model):
    proposal_ids: list[UUID]
    revisions: list[int]
    approval_ids: list[UUID]
    execution_ids: list[UUID]
    plan_ids: list[UUID]
    event_sequences: list[int]


class RunExport(_Model):
    schema_version: Literal[1] = 1
    run: RunView
    manifest: dict[str, Any] | None
    events: list[EventView]
    model_exchanges: list[ModelExchangeView]
    artifacts: list[ArtifactView]
    missions: dict[str, MissionCorrelation]
    """Proposal, revision, approval, execution and plan IDs grouped by mission."""


def _view(run: Run) -> RunView:
    return RunView(
        run_id=run.run_id,
        label=run.label,
        clock_kind=run.clock_kind,
        status="active" if run.ended_at is None else "ended",
        created_at=run.created_at,
        ended_at=run.ended_at,
        started_by=run.started_by,
    )


def _existing_run(session: Session, run_id: UUID) -> Run:
    run = get_run(session, run_id)
    if run is None:
        raise RejectionError(404, RejectionReason.NOT_FOUND, f"run {run_id} does not exist")
    return run


@router.post("", status_code=201, response_model=RunView, responses=REFUSALS)
def start_run(
    body: StartRunRequest, request: Request, session: DbSession, operator: RunManager
) -> RunView:
    """Start the single active run and snapshot configuration and versions."""

    if active_run(session) is not None:
        raise RejectionError(409, RejectionReason.INVALID_TRANSITION, "a run is already active")
    manifest = build_manifest(request.app.state.settings)
    zones = getattr(request.app.state, "zones", None)
    manifest["zone_catalog"] = zones.digest if zones is not None else None
    monitor = getattr(request.app.state, "report_monitor", None)
    manifest["report_monitor"] = monitor.manifest() if monitor is not None else None
    runner = getattr(request.app.state, "agent_runner", None)
    manifest["agent"] = (
        {
            "model": runner.config.client.model,
            "instructions_sha256": runner.config.instructions_sha256,
            "openclaw_agent": request.app.state.settings.openclaw_agent,
        }
        if runner is not None
        else None
    )
    try:
        run = add_run(
            session,
            run_id=uuid4(),
            clock_kind=body.clock_kind,
            label=body.label,
            created_at=datetime.now(UTC),
            started_by=operator.principal_id,
            manifest_json=json.dumps(manifest, sort_keys=True),
        )
    except IntegrityError as error:  # another request started a run concurrently
        raise RejectionError(
            409, RejectionReason.INVALID_TRANSITION, "a run is already active"
        ) from error
    record_event(
        session,
        "RunStarted",
        run_id=run.run_id,
        principal_id=operator.principal_id,
        payload={"label": body.label, "clock_kind": body.clock_kind.value},
    )
    return _view(run)


@router.post("/{run_id}/end", response_model=RunView, responses=REFUSALS)
def end_run(run_id: UUID, request: Request, session: DbSession, operator: RunManager) -> RunView:
    lock_for_write(session)  # refreshing open executions below may write
    run = _existing_run(session, run_id)
    if run.ended_at is not None:
        raise RejectionError(409, RejectionReason.INVALID_TRANSITION, "the run already ended")
    # A flight never outlives its run record: wait for, expire or resolve open executions.
    still_open = open_run_executions(session, run.run_id, request)
    if still_open:
        listed = ", ".join(f"{e.execution_id} ({e.state.value})" for e in still_open)
        raise RejectionError(
            409, RejectionReason.INVALID_TRANSITION, f"executions are still open: {listed}"
        )
    # An analysis records model exchanges and its outcome in this run: let it finish first.
    running = session.scalars(
        select(AgentAnalysis.analysis_id).where(
            AgentAnalysis.run_id == run.run_id,
            AgentAnalysis.status == AnalysisStatus.RUNNING,
        )
    ).all()
    if running:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            "an agent analysis is still running: " + ", ".join(map(str, running)),
        )
    record_event(session, "RunEnded", run_id=run.run_id, principal_id=operator.principal_id)
    run.ended_at = datetime.now(UTC)
    session.flush()
    return _view(run)


@router.get("", response_model=list[RunView], responses=REFUSALS)
def list_runs(session: DbSession, _: ContextReader) -> list[RunView]:
    """Every run, newest first (the dashboard's run picker)."""

    return [_view(run) for run in session.scalars(select(Run).order_by(Run.created_at.desc()))]


@router.get("/active", response_model=RunView, responses=REFUSALS)
def read_active_run(session: DbSession, _: ContextReader) -> RunView:
    run = active_run(session)
    if run is None:
        raise RejectionError(404, RejectionReason.NO_ACTIVE_RUN, "no run is active")
    return _view(run)


@router.get("/{run_id}/export", response_model=RunExport, responses=REFUSALS)
def export_run(run_id: UUID, session: DbSession, _: RunManager) -> RunExport:
    """Everything recorded for one run, with mission-level ID correlation."""

    run = _existing_run(session, run_id)
    return build_export(session, run)


def build_export(session: Session, run: Run) -> RunExport:
    events = session.scalars(
        select(RunEvent).where(RunEvent.run_id == run.run_id).order_by(RunEvent.sequence)
    ).all()
    exchanges = session.scalars(
        select(ModelExchange)
        .where(ModelExchange.run_id == run.run_id)
        .order_by(ModelExchange.started_at)
    ).all()
    artifacts = session.scalars(
        select(Artifact).where(Artifact.run_id == run.run_id).order_by(Artifact.created_at)
    ).all()

    mission_of_proposal = {
        e.proposal_id: e.mission_id for e in events if e.proposal_id and e.mission_id
    }
    missions: dict[str, dict[str, set]] = {}
    for event in events:
        mission_id = event.mission_id or mission_of_proposal.get(event.proposal_id)
        if mission_id is None:
            continue
        group = missions.setdefault(
            str(mission_id),
            {key: set() for key in MissionCorrelation.model_fields},
        )
        for key, value in (
            ("proposal_ids", event.proposal_id),
            ("revisions", event.revision),
            ("approval_ids", event.approval_id),
            ("execution_ids", event.execution_id),
            ("plan_ids", event.plan_id),
            ("event_sequences", event.sequence),
        ):
            if value is not None:
                group[key].add(value)

    return RunExport(
        run=_view(run),
        manifest=json.loads(run.manifest_json) if run.manifest_json else None,
        events=[
            EventView(
                event_id=e.event_id,
                sequence=e.sequence,
                event_type=e.event_type,
                proposal_id=e.proposal_id,
                mission_id=e.mission_id,
                revision=e.revision,
                approval_id=e.approval_id,
                execution_id=e.execution_id,
                plan_id=e.plan_id,
                principal_id=e.principal_id,
                sim_time_ns=e.sim_time_ns,
                recorded_at=e.recorded_at,
                duration_wall_ms=e.duration_wall_ms,
                payload=json.loads(e.payload_json),
            )
            for e in events
        ],
        model_exchanges=[
            ModelExchangeView(
                exchange_id=x.exchange_id,
                provider=x.provider,
                model=x.model,
                request=json.loads(x.request_json),
                response=json.loads(x.response_json) if x.response_json else None,
                error=x.error,
                started_at=x.started_at,
                duration_wall_ms=x.duration_wall_ms,
            )
            for x in exchanges
        ],
        artifacts=[
            ArtifactView(
                artifact_id=a.artifact_id,
                path=a.path,
                sha256=a.sha256,
                size_bytes=a.size_bytes,
                media_type=a.media_type,
                created_at=a.created_at,
            )
            for a in artifacts
        ],
        missions={
            mission_id: MissionCorrelation(
                **{key: sorted(values, key=str) for key, values in group.items()}
            )
            for mission_id, group in missions.items()
        },
    )
