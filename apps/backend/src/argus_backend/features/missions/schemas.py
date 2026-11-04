"""HTTP request and view models for mission review (backend ↔ dashboard; see OpenAPI)."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from argus_backend.features.missions.models import (
    MissionOrigin,
    MissionStatus,
    ReviewAction,
)
from argus_backend.features.missions.readiness import ReadinessCode
from argus_contracts import (
    CompiledRoute,
    InterruptionPolicy,
    MissionEnvelope,
    OperatingLimits,
    TaskClass,
    UavId,
    ZoneId,
)
from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MissionSpec(_Model):
    """Everything the operator can set; the backend resolves the zone from the catalog."""

    objective: Annotated[str, Field(min_length=1, max_length=500)]
    zone_id: ZoneId
    uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1, max_length=1)]
    task_classes: Annotated[tuple[TaskClass, ...], Field(min_length=1)]
    limits: OperatingLimits
    interruption_policy: InterruptionPolicy = InterruptionPolicy.COMPLETE_APPROVED_ROUTE


class ManualMissionRequest(MissionSpec):
    source_report_ids: tuple[UUID, ...] = ()
    note: Annotated[str, Field(max_length=2000)] | None = None


class ReviewRequest(_Model):
    action: ReviewAction
    expected_revision: Annotated[int, Field(ge=1)]
    """The revision the operator reviewed; a different current revision returns 409."""
    mission: MissionSpec | None = None
    """Required for ``modify`` (the complete new mission); not allowed otherwise."""
    note: Annotated[str, Field(max_length=2000)] | None = None


class RevisionView(_Model):
    revision_id: UUID
    revision: int
    envelope: MissionEnvelope
    authorization_hash: str
    route: CompiledRoute | None
    """The deterministic route compiled for this revision (null only before M1-VAL01)."""
    route_hash: str | None
    created_by: UUID
    created_at: datetime


class ReadinessProblemView(_Model):
    code: ReadinessCode
    detail: str


class ReadinessView(_Model):
    """Whether the current revision's route could fly now. Never blocks review."""

    ready: bool
    uav_id: str
    evaluated_at: datetime
    stale_after_s: float
    min_battery_pct: float
    problems: list[ReadinessProblemView]


class DecisionView(_Model):
    action: ReviewAction
    expected_revision: int
    resulting_revision: int
    resulting_status: MissionStatus
    principal_id: UUID
    note: str | None
    decided_at: datetime


class MissionSummary(_Model):
    mission_id: UUID
    origin: MissionOrigin
    status: MissionStatus
    current_revision: int
    objective: str
    zone_id: str
    created_at: datetime


class MissionView(_Model):
    mission_id: UUID
    run_id: UUID
    origin: MissionOrigin
    status: MissionStatus
    current_revision: int
    proposal_id: UUID | None
    rationale: str | None
    source_report_ids: list[UUID]
    created_by: UUID
    created_at: datetime
    revisions: list[RevisionView]
    """Every revision, oldest first; earlier revisions are never changed."""
    decisions: list[DecisionView]
    readiness: ReadinessView
    """Evaluated for the current revision when this view was generated."""
