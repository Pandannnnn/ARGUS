"""Read-only Spatial Memory routes (#94): a run's sightings, every annotation's states and a
sighting's picture.

Operator only (``run:manage``): the descriptions come from a development model that is not
admitted, so they are for inspection and never reach OpenClaw's context or any decision.
Nothing here writes; sightings and annotations enter through the ingest.
"""

import base64
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from argus_backend.features.runs.recording import active_run
from argus_backend.features.spatial_memory.models import ObservationRecord
from argus_backend.features.spatial_memory.queries import (
    annotation_views,
    picture_artifact,
    sighting_views,
)
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, RejectionResult, Scope
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1", tags=["spatial-memory"])
Operator = Annotated[Principal, Depends(require_scope(Scope.RUN_MANAGE))]
RunFilter = Annotated[UUID | None, Query(description="A past run; default: the active run")]
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404)
}
AnnotationState = Literal["pending", "completed", "failed", "skipped"]
AnnotationKind = Literal["first_sighting", "reinspection", "periodic"]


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


class SightingView(_Model):
    observation_id: UUID
    uav_id: str
    capture_time_ns: int
    confidence: float
    estimate_status: Literal["resolved", "unresolved"] | None
    position_enu_m: PositionView | None
    """In the mission frame, when resolved."""
    unresolved_reason: str | None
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
    summary="List a run's sightings with their position and latest description",
)
def list_sightings(session: DbSession, _: Operator, run_id: RunFilter = None) -> list[dict]:
    selected = _run_id(session, run_id)
    return [] if selected is None else sighting_views(session, selected)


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
