"""Mission lifecycle tables. Revisions are immutable; review never mutates authorization.

Only an approved mission can be dispatched, and dispatch creates exactly one execution with
a persisted identity before any executor sees it (M1-MIS02).
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from argus_contracts import ExecutionState
from sqlalchemy import (
    BigInteger,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(
        kind,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda members: [member.value for member in members],
    )


class MissionOrigin(StrEnum):
    AGENT = "agent"
    MANUAL = "manual"


class MissionStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    DEFERRED = "deferred"
    REJECTED = "rejected"
    """Final: a retry needs a new proposal."""
    APPROVED = "approved"
    """The current revision is approved; it may be dispatched."""
    DISPATCHED = "dispatched"
    """An execution of the approved revision is open."""
    COMPLETED = "completed"
    """Final: an execution completed."""


class ReviewAction(StrEnum):
    MODIFY = "modify"
    DEFER = "defer"
    REOPEN = "reopen"
    REJECT = "reject"


class Mission(Base):
    __tablename__ = "missions"

    mission_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    origin: Mapped[MissionOrigin] = mapped_column(_enum(MissionOrigin, "mission_origin"))
    proposal_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    proposal_sha256: Mapped[str | None] = mapped_column(String(71))
    """Hash of the submitted proposal, so an exact retry can be recognized."""
    rationale: Mapped[str | None] = mapped_column(Text)
    status: Mapped[MissionStatus] = mapped_column(_enum(MissionStatus, "mission_status"))
    current_revision: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class MissionRevisionRecord(Base):
    __tablename__ = "mission_revisions"
    __table_args__ = (UniqueConstraint("mission_id", "revision"),)

    revision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(ForeignKey("missions.mission_id"))
    revision: Mapped[int] = mapped_column(Integer)
    envelope_json: Mapped[str] = mapped_column(Text)
    authorization_hash: Mapped[str] = mapped_column(String(71))
    created_by: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ReviewDecision(Base):
    __tablename__ = "review_decisions"

    decision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(ForeignKey("missions.mission_id"))
    action: Mapped[ReviewAction] = mapped_column(_enum(ReviewAction, "review_action"))
    expected_revision: Mapped[int] = mapped_column(Integer)
    resulting_revision: Mapped[int] = mapped_column(Integer)
    resulting_status: Mapped[MissionStatus] = mapped_column(
        _enum(MissionStatus, "resulting_status")
    )
    principal_id: Mapped[UUID] = mapped_column(Uuid)
    note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(UtcDateTime)


class MissionSourceReport(Base):
    """Provenance: the reports a mission was proposed from."""

    __tablename__ = "mission_source_reports"

    mission_id: Mapped[UUID] = mapped_column(ForeignKey("missions.mission_id"), primary_key=True)
    report_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)


class RoutePlan(Base):
    """The compiled route of one immutable revision, exactly as shown for review."""

    __tablename__ = "route_plans"

    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("mission_revisions.revision_id"), primary_key=True
    )
    route_json: Mapped[str] = mapped_column(Text)
    route_hash: Mapped[str] = mapped_column(String(71))
    generator_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Approval(Base):
    """An operator approval of one revision and authorization hash (``ApprovalRecord``)."""

    __tablename__ = "approvals"

    approval_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(ForeignKey("missions.mission_id"))
    revision: Mapped[int] = mapped_column(Integer)
    authorization_hash: Mapped[str] = mapped_column(String(71))
    operator_principal_id: Mapped[UUID] = mapped_column(Uuid)
    approved_at: Mapped[datetime] = mapped_column(UtcDateTime)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """Set when a modify or defer of the approved mission cancels this approval."""


class Execution(Base):
    """One identified attempt to fly an approved revision; the persisted dispatch ledger."""

    __tablename__ = "executions"

    execution_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(ForeignKey("missions.mission_id"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    approval_id: Mapped[UUID] = mapped_column(ForeignKey("approvals.approval_id"))
    uav_id: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(Integer)
    authorization_hash: Mapped[str] = mapped_column(String(71))
    plan_id: Mapped[UUID] = mapped_column(Uuid)
    route_hash: Mapped[str] = mapped_column(String(71))
    command_json: Mapped[str] = mapped_column(Text)
    """The ``ExecutionCommand`` exactly as delivered on every claim."""
    state: Mapped[ExecutionState] = mapped_column(_enum(ExecutionState, "execution_state"))
    state_before_uncertain: Mapped[ExecutionState | None] = mapped_column(
        _enum(ExecutionState, "state_before_uncertain")
    )
    uncertain_reason: Mapped[str | None] = mapped_column(Text)
    outcome_detail: Mapped[str | None] = mapped_column(Text)
    """Failure reason, expiry or the operator's reconciliation note."""
    issued_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    first_claimed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_claimed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    claim_count: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)
    abort_action: Mapped[str | None] = mapped_column(String(16))
    """``return_home`` or ``land_here`` once an operator requested an abort."""
    abort_requested_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    abort_principal_id: Mapped[UUID | None] = mapped_column(Uuid)
    abort_note: Mapped[str | None] = mapped_column(Text)


class ExecutionEventRecord(Base):
    """Each executor event once, keyed by its event ID, so repeated delivery is idempotent."""

    __tablename__ = "execution_events"

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    execution_id: Mapped[UUID] = mapped_column(ForeignKey("executions.execution_id"))
    state: Mapped[ExecutionState] = mapped_column(_enum(ExecutionState, "execution_event_state"))
    sim_time_ns: Mapped[int] = mapped_column(BigInteger)
    received_at: Mapped[datetime] = mapped_column(UtcDateTime)
    event_json: Mapped[str] = mapped_column(Text)
