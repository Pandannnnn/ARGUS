"""Mission proposal, authorization envelope, revision, approval and task-plan contracts.

A proposal is a request for review; it carries no authority. Authority exists only as an
operator approval bound to one immutable mission revision and its authorization hash.
Task plans are versioned separately and bind the authorization they execute under.
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import UUID4, AwareDatetime, Field, FiniteFloat, field_validator, model_validator

from argus_contracts.common import (
    AuthorizationHash,
    ContractModel,
    MissionFrameId,
    Position,
    SchemaVersion,
    Sha256Digest,
    UavId,
    ZoneId,
    sha256_digest,
    unique_sorted,
)


class TaskClass(StrEnum):
    ZONE_SURVEY = "zone_survey"


class RoutePattern(StrEnum):
    LAWNMOWER = "lawnmower"
    """Parallel passes across a convex zone, alternating direction."""


class InterruptionPolicy(StrEnum):
    """What the executor does after losing the ground link (PX4 failsafes are separate)."""

    COMPLETE_APPROVED_ROUTE = "complete_approved_route"
    RETURN_TO_LAUNCH = "return_to_launch"


Vertex = tuple[FiniteFloat, FiniteFloat]


def _orientation(a: Vertex, b: Vertex, c: Vertex) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _within_box(a: Vertex, b: Vertex, p: Vertex) -> bool:
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _on_segment(a: Vertex, b: Vertex, p: Vertex) -> bool:
    return _orientation(a, b, p) == 0 and _within_box(a, b, p)


def _segments_touch(a: Vertex, b: Vertex, c: Vertex, d: Vertex) -> bool:
    o1, o2 = _orientation(a, b, c), _orientation(a, b, d)
    o3, o4 = _orientation(c, d, a), _orientation(c, d, b)
    if ((o1 > 0 > o2) or (o1 < 0 < o2)) and ((o3 > 0 > o4) or (o3 < 0 < o4)):
        return True
    return any(
        (_on_segment(a, b, c), _on_segment(a, b, d), _on_segment(c, d, a), _on_segment(c, d, b))
    )


def _is_simple(polygon: tuple[Vertex, ...]) -> bool:
    """True when edges meet only at shared vertices of consecutive edges."""

    n = len(polygon)
    edges = [(polygon[i], polygon[(i + 1) % n]) for i in range(n)]
    for i, (a, b) in enumerate(edges):
        if a == b:
            return False
        for j in range(i + 1, n):
            c, d = edges[j]
            if j == i + 1 or (i == 0 and j == n - 1):
                # Consecutive edges share one vertex; they must not fold back onto each other.
                shared, far_i, far_j = (b, a, d) if j == i + 1 else (a, b, c)
                if _orientation(shared, far_i, far_j) == 0 and (
                    _within_box(shared, far_i, far_j) or _within_box(shared, far_j, far_i)
                ):
                    return False
            elif _segments_touch(a, b, c, d):
                return False
    return True


class Zone(ContractModel):
    zone_id: ZoneId
    frame_id: MissionFrameId
    polygon_m: Annotated[tuple[Vertex, ...], Field(min_length=3, max_length=64)]
    """Simple polygon vertices (east, north) in metres."""

    @field_validator("polygon_m")
    @classmethod
    def _non_degenerate(cls, polygon: tuple[Vertex, ...]) -> tuple[Vertex, ...]:
        doubled_area = sum(
            x1 * y2 - x2 * y1
            for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1], strict=True)
        )
        if abs(doubled_area) < 1e-9:
            raise ValueError("zone polygon must enclose a non-zero area")
        if not _is_simple(polygon):
            raise ValueError("zone polygon must be simple: edges may not cross or overlap")
        return polygon


class OperatingLimits(ContractModel):
    min_altitude_m: Annotated[float, Field(gt=0, le=120)]
    max_altitude_m: Annotated[float, Field(gt=0, le=120)]
    max_speed_m_s: Annotated[float, Field(gt=0, le=20)]
    max_duration_sim_s: Annotated[float, Field(gt=0, le=7200)]
    """Simulated mission time, not wall-clock processing time."""

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min_altitude_m > self.max_altitude_m:
            raise ValueError("min_altitude_m must not exceed max_altitude_m")
        return self


class MissionEnvelope(ContractModel):
    """Everything an operator authorizes. Its canonical hash is what approval binds."""

    objective: Annotated[str, Field(min_length=1, max_length=500)]
    zone: Zone
    uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1, max_length=1)]
    """M1 authorizes exactly one UAV, whose PX4 local origin defines ``mission_enu``."""
    task_classes: Annotated[tuple[TaskClass, ...], Field(min_length=1)]
    limits: OperatingLimits
    interruption_policy: InterruptionPolicy

    @field_validator("uav_ids", "task_classes")
    @classmethod
    def _canonical_sets[T: str](cls, values: tuple[T, ...]) -> tuple[T, ...]:
        return unique_sorted(values)


def authorization_hash(envelope: MissionEnvelope) -> str:
    """SHA-256 over the envelope's canonical JSON."""

    return sha256_digest(envelope)


class MissionRevision(ContractModel):
    schema_version: SchemaVersion
    mission_id: UUID4
    revision_id: UUID4
    """Identity of this immutable revision; ``revision`` is its order within the mission."""
    revision: Annotated[int, Field(ge=1)]
    envelope: MissionEnvelope
    authorization_hash: AuthorizationHash

    @model_validator(mode="after")
    def _hash_matches(self) -> Self:
        if self.authorization_hash != authorization_hash(self.envelope):
            raise ValueError("authorization_hash does not match the envelope content")
        return self


class MissionProposal(ContractModel):
    """An agent's structured request for operator review. Never grants flight authority."""

    schema_version: SchemaVersion
    proposal_id: UUID4
    objective: Annotated[str, Field(min_length=1, max_length=500)]
    zone_id: ZoneId
    eligible_uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1, max_length=1)]
    requested_task_classes: Annotated[tuple[TaskClass, ...], Field(min_length=1)]
    requested_limits: OperatingLimits
    source_report_ids: Annotated[tuple[UUID4, ...], Field(min_length=1)]
    rationale: Annotated[str, Field(min_length=1, max_length=2000)]
    proposed_at: AwareDatetime

    @field_validator("eligible_uav_ids", "requested_task_classes")
    @classmethod
    def _canonical_sets[T: str](cls, values: tuple[T, ...]) -> tuple[T, ...]:
        return unique_sorted(values)


class ApprovalRecord(ContractModel):
    """Operator approval of exactly one mission revision and authorization hash."""

    schema_version: SchemaVersion
    approval_id: UUID4
    mission_id: UUID4
    revision: Annotated[int, Field(ge=1)]
    authorization_hash: AuthorizationHash
    operator_principal_id: UUID4
    approved_at: AwareDatetime


class Waypoint(ContractModel):
    position: Position
    hold_sim_s: Annotated[float, Field(ge=0, le=600)] = 0.0


class TaskPlan(ContractModel):
    """A separately versioned executable plan bound to one approved authorization."""

    schema_version: SchemaVersion
    plan_id: UUID4
    plan_version: Annotated[int, Field(ge=1)]
    mission_id: UUID4
    authorization_revision: Annotated[int, Field(ge=1)]
    authorization_hash: AuthorizationHash
    uav_id: UavId
    task_class: TaskClass
    waypoints: Annotated[tuple[Waypoint, ...], Field(min_length=1, max_length=200)]
    cruise_speed_m_s: Annotated[float, Field(gt=0, le=20)]


class CompiledRoute(ContractModel):
    """The deterministic route compiled for one mission revision, shown before approval.

    It is derived only from the revision's envelope and its zone's reviewed route settings,
    so equal inputs give equal routes. It carries no authority: approval binds the envelope,
    and dispatch rechecks the route against current conditions.
    """

    schema_version: SchemaVersion
    generator_version: Annotated[str, Field(pattern=r"^[a-z]+/[0-9]+$")]
    pattern: RoutePattern
    zone_id: ZoneId
    zone_digest: Sha256Digest
    """Hash of the zone's flight-relevant catalog entry (shape, UAVs, caps, route settings)."""
    altitude_m: Annotated[float, Field(gt=0, le=120)]
    cruise_speed_m_s: Annotated[float, Field(gt=0, le=20)]
    track_spacing_m: Annotated[float, Field(gt=0, le=100)]
    edge_margin_m: Annotated[float, Field(ge=0, le=100)]
    waypoints: Annotated[tuple[Waypoint, ...], Field(min_length=1, max_length=200)]
    """Flown in order after takeoff at the origin; the vehicle lands after the last one."""
    length_m: Annotated[float, Field(ge=0)]
    """Horizontal path length from the origin through every waypoint."""
    estimated_duration_sim_s: Annotated[float, Field(gt=0, le=7200)]
    """Simulated flight time: horizontal legs at cruise speed plus climb and descent, with a
    20% margin (``lawnmower/1`` has no holds)."""


def route_hash(route: CompiledRoute) -> str:
    """SHA-256 over the route's canonical JSON."""

    return sha256_digest(route)
