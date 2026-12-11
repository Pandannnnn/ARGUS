"""Spatial Memory routes.

Read-only (#94): a run's sightings, every annotation's states and a sighting's picture.
``GET /sightings?mission_id=`` keeps those a mission's drone captured between dispatch and
landing (#165), from the flight windows Missions derives from its execution events.
Operator only (``run:manage``): the descriptions come from a development model that is not
admitted, so they are for inspection and never reach OpenClaw's context or any decision.

Live synchronization (#95): ``POST /executors/{id}/sync`` is the one write, by that UAV's
executor only: a batch of its observation journal, acknowledged contiguously
(:mod:`live_sync`). ``GET /sync`` shows each stream's progress to the operator.
"""

import base64
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from argus_backend.features.missions.flight_windows import mission_flight_windows
from argus_backend.features.runs.recording import active_run
from argus_backend.features.spatial_memory.live_sync import SyncAck, SyncBatch, receive, sync_status
from argus_backend.features.spatial_memory.models import ObservationRecord
from argus_backend.features.spatial_memory.queries import (
    annotation_views,
    picture_artifact,
    sighting_views,
)
from argus_backend.infrastructure.auth import require_executor_for, require_scope
from argus_backend.infrastructure.database import DbSession
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, RejectionResult, Scope
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1", tags=["spatial-memory"])
Operator = Annotated[Principal, Depends(require_scope(Scope.RUN_MANAGE))]
Executor = Annotated[Principal, Depends(require_scope(Scope.EXECUTION_REPORT))]
RunFilter = Annotated[UUID | None, Query(description="A past run; default: the active run")]
MissionFilter = Annotated[
    UUID | None,
    Query(
        description="Only this mission's sightings: by its UAVs, between each execution's "
        "dispatch and landing (#165); the run defaults to the mission's"
    ),
]
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404)
}
SYNC_REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 409)
}
AnnotationState = Literal["pending", "completed", "failed", "skipped"]
AnnotationKind = Literal["first_sighting", "reinspection", "periodic", "after_landing"]
"""``after_landing``: described after the flight (#162), on the first sighting's own capture."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnnotationStateView(_Model):
    status: AnnotationState
    recorded_at: datetime


class AnnotationView(_Model):
    """One request's annotation: its latest state and the states before it."""

    annotation_id: UUID
    capture_id: UUID
    kind: AnnotationKind
    """In flight (``first_sighting``, ``reinspection``, ``periodic``) or ``after_landing``: a
    first sighting without an in-flight description, described after the flight (#162)."""
    uav_id: str
    capture_time_ns: int
    observation_id: UUID | None
    """The sighting it describes; null for a periodic frame (never a sighting)."""
    image_id: str | None
    status: AnnotationState
    reason: str | None
    """``<code>`` or ``<code>: <detail>``: queue_full, stale, run_ended, timeout,
    model_unavailable or malformed_output."""
    answer: dict[str, Any] | None
    """The validated description (completed only)."""
    raw_output: str | None
    model: str
    model_revision: str
    admitted: bool
    model_label: str
    """"development model, not admitted" until M3 admits a model."""
    requested_at: datetime
    finished_at: datetime | None
    states: list[AnnotationStateView]


class PositionView(_Model):
    east_m: float
    north_m: float
    up_m: float


class SyncStreamView(_Model):
    """One executor journal stream of the run (#95) and how far it has arrived."""

    stream_id: UUID
    uav_id: str
    acked_through: int
    """Every entry up to here is durably received with its files."""
    highest_received: int
    entries: dict[str, int]
    """Received entries by state: applied, repeat, waiting, excluded, refused."""
    kinds: dict[str, int]
    waiting: dict[str, int]
    """Staged entries by what they wait for (pose, airborne window, sighting...)."""
    excluded: dict[str, int]
    refused: list[dict[str, Any]]
    vehicle_refusals: dict[str, int]
    """What the vehicle's journal refused to record, by reason (``buffer_full``)."""
    journal: dict[str, Any] | None
    """The executor's latest buffer report: bytes used and limit, paused sources."""
    stages: dict[str, Any]
    last_contact_at: datetime


class SightingView(_Model):
    observation_id: UUID
    uav_id: str
    capture_time_ns: int
    confidence: float
    estimate_status: Literal["resolved", "unresolved"] | None
    position_enu_m: PositionView | None
    """In the mission frame, when resolved."""
    unresolved_reason: str | None
    """``depth_pending`` while a live sighting's depth has not joined yet (#95)."""
    depth: Literal["pending", "joined", "recorded", "none"]
    """Pending: not judged yet; joined: arrived later as an update; recorded: with the
    sighting (after-flight ingest); none: the depth stage never judged the region."""
    source: Literal["live-sync", "ingest"]
    memory_revision: int | None
    picture: Literal["crop", "frame"]
    """What ``/sightings/{id}/picture`` returns: the annotation crop, or the left image."""
    annotation: AnnotationView | None
    """The latest request's annotation; null when none was bound."""
    annotation_requests: int


class PictureView(_Model):
    observation_id: UUID
    view: Literal["crop", "frame"]
    media_type: str
    sha256: str
    data_base64: str


def _run_id(session: Session, run_id: UUID | None) -> UUID | None:
    if run_id is not None:
        return run_id
    run = active_run(session)
    return run.run_id if run else None


@router.get(
    "/sightings",
    response_model=list[SightingView],
    responses=REFUSALS,
    summary="List a run's or one mission's sightings with their position and latest description",
)
def list_sightings(
    session: DbSession, _: Operator, run_id: RunFilter = None, mission_id: MissionFilter = None
) -> list[dict]:
    if mission_id is None:
        selected = _run_id(session, run_id)
        return [] if selected is None else sighting_views(session, selected)
    mission_run, windows = mission_flight_windows(session, mission_id)
    if run_id is not None and run_id != mission_run:
        return []
    return sighting_views(
        session, mission_run, lambda uav, t: any(w.contains(uav, t) for w in windows)
    )


@router.get(
    "/annotations",
    response_model=list[AnnotationView],
    responses=REFUSALS,
    summary="List every annotation of a run with its pending, completed, failed or skipped state",
)
def list_annotations(
    session: DbSession,
    _: Operator,
    run_id: RunFilter = None,
    kind: AnnotationKind | None = None,
    status: AnnotationState | None = None,
) -> list[dict]:
    selected = _run_id(session, run_id)
    if selected is None:
        return []
    return annotation_views(session, selected, kind=kind, status=status)


@router.get(
    "/sightings/{observation_id}/picture",
    response_model=PictureView,
    responses=REFUSALS,
    summary="A sighting's picture: its annotation crop, else its left image",
)
def sighting_picture(
    observation_id: UUID, request: Request, session: DbSession, _: Operator
) -> PictureView:
    if session.get(ObservationRecord, observation_id) is None:
        raise RejectionError(404, RejectionReason.NOT_FOUND, f"no sighting {observation_id}")
    artifact, crop = picture_artifact(session, observation_id)
    path = request.app.state.settings.data_dir / artifact.path
    if not path.is_file():
        raise RejectionError(404, RejectionReason.NOT_FOUND, f"{artifact.path} is missing")
    return PictureView(
        observation_id=observation_id,
        view="crop" if crop else "frame",
        media_type=artifact.media_type,
        sha256="sha256:" + artifact.sha256,
        data_base64=base64.b64encode(path.read_bytes()).decode("ascii"),
    )


@router.post(
    "/executors/{uav_id}/sync",
    response_model=SyncAck,
    responses=SYNC_REFUSALS,
    summary="Upload a batch of this executor's observation journal (#95)",
)
def sync_batch(uav_id: str, batch: SyncBatch, request: Request, executor: Executor) -> SyncAck:
    require_executor_for(executor, uav_id)
    state = request.app.state
    return receive(state.database, state.settings.data_dir, uav_id, batch, state.clock())


@router.get(
    "/sync",
    response_model=list[SyncStreamView],
    responses=REFUSALS,
    summary="Each executor journal stream of a run and how far it has been received",
)
def list_sync(session: DbSession, _: Operator, run_id: RunFilter = None) -> list[dict]:
    selected = _run_id(session, run_id)
    return [] if selected is None else sync_status(session, selected)
