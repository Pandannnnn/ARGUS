"""HTTP request and view models for mission review (backend ↔ dashboard; see OpenAPI)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from argus_backend.features.missions.models import (
    MissionOrigin,
    MissionStatus,
    ReviewAction,
)
from argus_backend.features.missions.readiness import ReadinessCode
from argus_contracts import (
    AuthorizationHash,
    CompiledRoute,
    Corridor,
    ExecutionCommand,
    ExecutionState,
    InterruptionPolicy,
    Landmark,
    MissionEnvelope,
    OperatingLimits,
    RoutePattern,
    SurveyRequest,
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
    survey: SurveyRequest | None = None
    """The survey pattern to fly; null (or ``lawnmower``) flies the zone's lawnmower. The
    backend resolves its references and applies the zone catalog's defaults and bounds."""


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


class ApproveRequest(_Model):
    expected_revision: Annotated[int, Field(ge=1)]
    """The revision the operator reviewed; a different current revision returns 409."""
    authorization_hash: AuthorizationHash
    """The envelope hash the operator reviewed; a different hash returns 409 hash_mismatch."""
    note: Annotated[str, Field(max_length=2000)] | None = None


class DispatchRequest(_Model):
    expected_revision: Annotated[int, Field(ge=1)]


class ResolveRequest(_Model):
    """Operator reconciliation of a queued or uncertain execution whose UAV is idle."""

    state: Literal["failed", "aborted"]
    note: Annotated[str, Field(min_length=1, max_length=2000)]


AbortAction = Literal["return_home", "land_here"]


class AbortRequest(_Model):
    """Operator abort. ``return_home`` flies back to the launch origin and lands;
    ``land_here`` lands in place."""

    action: AbortAction = "return_home"
    note: Annotated[str, Field(min_length=1, max_length=2000)] | None = None


class AbortOrder(_Model):
    """An abort the executor must carry out, delivered with every claim."""

    action: AbortAction
    requested_at: datetime


class ApprovalView(_Model):
    approval_id: UUID
    revision: int
    authorization_hash: str
    operator_principal_id: UUID
    approved_at: datetime


class ExecutionView(_Model):
    execution_id: UUID
    mission_id: UUID
    run_id: UUID
    approval_id: UUID
    uav_id: str
    revision: int
    authorization_hash: str
    plan_id: UUID
    route_hash: str
    state: ExecutionState
    uncertain_reason: str | None
    outcome_detail: str | None
    """Failure reason, expiry or the operator's reconciliation note."""
    issued_at: datetime
    expires_at: datetime
    first_claimed_at: datetime | None
    last_claimed_at: datetime | None
    claim_count: int
    updated_at: datetime
    abort: AbortOrder | None
    """A requested operator abort the executor has not yet confirmed."""


class ClaimResponse(_Model):
    """The UAV's open execution (the same command on every claim), or no work."""

    command: ExecutionCommand | None
    state: ExecutionState | None
    run_id: UUID | None
    """The run this execution is recorded in; executor events carry it in their metadata."""
    claim_count: int
    abort: AbortOrder | None = None
    """Set once the operator requested an abort of this execution."""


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
    run_id: UUID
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
    approval: ApprovalView | None
    """The approval of the current revision, while it stands."""
    executions: list[ExecutionView]
    """Every execution of this mission, newest first, refreshed when this view was generated."""


SurveySetting = Literal["track_spacing_m", "max_legs", "inset_m", "radius_m", "width_m"]


class SurveySettingView(_Model):
    """One setting an operator may choose for a pattern, with the zone catalog's bounds."""

    name: SurveySetting
    default: float
    """What the backend applies when the setting is omitted."""
    min: float
    max: float
    """Inclusive bounds; the backend refuses a value outside them."""
    integer: bool
    """Whole numbers only (``max_legs``)."""


class SurveyChoiceView(_Model):
    """A survey pattern the zone permits, as the Modify and manual-mission forms offer it."""

    pattern: RoutePattern
    reference: Literal["landmark", "corridor"] | None
    """The catalog reference the pattern needs (``landmark_id`` or ``corridor_id``), if any."""
    settings: list[SurveySettingView]
    """The pattern's bounded settings, in request order; empty for the lawnmower."""
    laps: int | None = None
    """``perimeter_sweep``: how many times the zone's catalog flies the loop. A reviewed
    catalog value, shown for information; no request can change it."""


class ZoneView(_Model):
    """A catalog zone as the operator and the manual-mission form see it."""

    zone_id: str
    frame_id: str
    polygon_m: list[tuple[float, float]]
    uav_ids: list[str]
    caps: OperatingLimits
    """Hard limits; a mission's limits must stay within them."""
    route_altitude_m: float
    route_cruise_speed_m_s: float
    scenario_verified: bool
    note: str | None
    survey_patterns: list[SurveyChoiceView]
    """Every pattern the zone permits, the lawnmower first (MIS-PAT02)."""
    landmarks: list[Landmark]
    """Where an expanding square or sector search may be centred."""
    corridors: list[Corridor]
    """What a corridor scan may follow."""
