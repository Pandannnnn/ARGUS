"""Mission lifecycle tables. Revisions are immutable; review never mutates authorization.

No command or execution records exist in this slice: a mission under review, deferred or
rejected can never dispatch a flight.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import Enum, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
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
