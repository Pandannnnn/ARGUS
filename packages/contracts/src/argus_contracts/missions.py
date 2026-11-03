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
    UavId,
    ZoneId,
    sha256_digest,
)


class TaskClass(StrEnum):
    ZONE_SURVEY = "zone_survey"


class InterruptionPolicy(StrEnum):
    """What the executor does after losing the ground link (PX4 failsafes are separate)."""

    COMPLETE_APPROVED_ROUTE = "complete_approved_route"
    RETURN_TO_LAUNCH = "return_to_launch"


Vertex = tuple[FiniteFloat, FiniteFloat]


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


def _unique_sorted[T: str](values: tuple[T, ...]) -> tuple[T, ...]:
    if len(set(values)) != len(values):
        raise ValueError("values must be unique")
    return tuple(sorted(values))


class MissionEnvelope(ContractModel):
    """Everything an operator authorizes. Its canonical hash is what approval binds."""

    objective: Annotated[str, Field(min_length=1, max_length=500)]
    zone: Zone
    uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1, max_length=3)]
    task_classes: Annotated[tuple[TaskClass, ...], Field(min_length=1)]
    limits: OperatingLimits
    interruption_policy: InterruptionPolicy

    @field_validator("uav_ids", "task_classes")
    @classmethod
    def _canonical_sets[T: str](cls, values: tuple[T, ...]) -> tuple[T, ...]:
        return _unique_sorted(values)


def authorization_hash(envelope: MissionEnvelope) -> str:
    """SHA-256 over the envelope's canonical JSON."""

    return sha256_digest(envelope)


class MissionRevision(ContractModel):
    schema_version: SchemaVersion
    mission_id: UUID4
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
    eligible_uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1, max_length=3)]
    requested_task_classes: Annotated[tuple[TaskClass, ...], Field(min_length=1)]
    requested_limits: OperatingLimits
    source_report_ids: Annotated[tuple[UUID4, ...], Field(min_length=1)]
    rationale: Annotated[str, Field(min_length=1, max_length=2000)]
    proposed_at: AwareDatetime

    @field_validator("eligible_uav_ids", "requested_task_classes")
    @classmethod
    def _canonical_sets[T: str](cls, values: tuple[T, ...]) -> tuple[T, ...]:
        return _unique_sorted(values)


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
