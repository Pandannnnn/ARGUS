"""Principal kinds, scopes and rejection results.

Principals are established by backend authentication (issue M1-AUTH01), never by payload
claims. These contracts define which scopes each kind may ever hold.
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import UUID4, Field, field_validator, model_validator

from argus_contracts.common import ContractModel, SchemaVersion, UavId, unique_sorted


class PrincipalKind(StrEnum):
    OPERATOR = "operator"
    AGENT = "agent"
    """The OpenClaw tool handler."""
    EXECUTOR = "executor"
    """One UAV executor; bound to exactly one UAV."""


class Scope(StrEnum):
    MISSION_MANUAL = "mission:manual"
    MISSION_PROPOSE = "mission:propose"
    MISSION_REVIEW = "mission:review"
    MISSION_APPROVE = "mission:approve"
    MISSION_ADAPT = "mission:adapt"
    EXECUTION_CLAIM = "execution:claim"
    EXECUTION_REPORT = "execution:report"
    EXECUTION_ABORT = "execution:abort"
    CONTEXT_READ = "context:read"
    RUN_MANAGE = "run:manage"
    """Start, end and export recorded runs (operator only)."""


PERMITTED_SCOPES: dict[PrincipalKind, frozenset[Scope]] = {
    PrincipalKind.OPERATOR: frozenset(
        {
            Scope.MISSION_MANUAL,
            Scope.MISSION_REVIEW,
            Scope.MISSION_APPROVE,
            Scope.EXECUTION_ABORT,
            Scope.CONTEXT_READ,
            Scope.RUN_MANAGE,
        }
    ),
    PrincipalKind.AGENT: frozenset(
        {Scope.MISSION_PROPOSE, Scope.MISSION_ADAPT, Scope.CONTEXT_READ}
    ),
    PrincipalKind.EXECUTOR: frozenset({Scope.EXECUTION_CLAIM, Scope.EXECUTION_REPORT}),
}
"""The maximum scopes per kind. Only operators may approve or abort."""


class Principal(ContractModel):
    schema_version: SchemaVersion
    principal_id: UUID4
    kind: PrincipalKind
    scopes: Annotated[tuple[Scope, ...], Field(min_length=1)]
    uav_id: UavId | None = None

    @field_validator("scopes")
    @classmethod
    def _canonical_scopes(cls, scopes: tuple[Scope, ...]) -> tuple[Scope, ...]:
        return unique_sorted(scopes)

    @model_validator(mode="after")
    def _permitted(self) -> Self:
        excess = set(self.scopes) - PERMITTED_SCOPES[self.kind]
        if excess:
            names = ", ".join(sorted(s.value for s in excess))
            raise ValueError(f"{self.kind.value} principals cannot hold: {names}")
        if (self.kind is PrincipalKind.EXECUTOR) != (self.uav_id is not None):
            raise ValueError("uav_id is required for, and only for, executor principals")
        return self


class RejectionReason(StrEnum):
    MALFORMED = "malformed"
    UNSUPPORTED_VERSION = "unsupported_version"
    WRONG_PRINCIPAL = "wrong_principal"
    MISSING_SCOPE = "missing_scope"
    STALE_REVISION = "stale_revision"
    HASH_MISMATCH = "hash_mismatch"
    OUT_OF_ENVELOPE = "out_of_envelope"
    UNSUPPORTED_GEOMETRY = "unsupported_geometry"
    NOT_READY = "not_ready"
    EXPIRED = "expired"
    DUPLICATE = "duplicate"
    INVALID_TRANSITION = "invalid_transition"
    NO_ACTIVE_RUN = "no_active_run"
    NOT_FOUND = "not_found"
    UNKNOWN_REPORT = "unknown_report"
    UNRESOLVED_REFERENCE = "unresolved_reference"
    """A run profile names a resource that is missing, invalid, unsupported or not admitted."""
    NOT_RUN_PARTICIPANT = "not_run_participant"
    """A UAV outside the configured run's immutable participant set (ADR 0023)."""


class RejectionResult(ContractModel):
    """A refused request. A rejection never creates an executable command."""

    schema_version: SchemaVersion
    reason: RejectionReason
    detail: Annotated[str, Field(min_length=1, max_length=500)]
    expected_revision: Annotated[int, Field(ge=1)] | None = None
    actual_revision: Annotated[int, Field(ge=1)] | None = None

    @model_validator(mode="after")
    def _stale_names_revisions(self) -> Self:
        if self.reason is RejectionReason.STALE_REVISION and (
            self.expected_revision is None or self.actual_revision is None
        ):
            raise ValueError("stale_revision rejections require expected and actual revisions")
        return self
