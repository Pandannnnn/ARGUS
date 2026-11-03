"""Run records: identity and manifest, consequential events, model exchanges and artifacts.

Every event's ``run_id`` and simulation clock are scoped by a run. Simulation time, wall-clock
receipt time and measured wall durations are separate columns and are never mixed.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import (
    BigInteger,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column


class ClockKind(StrEnum):
    SIMULATION = "simulation"
    """Timestamps come from the simulator clock; a simulation reset starts a new run."""
    WALL = "wall"


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        # At most one active (not yet ended) run.
        Index(
            "uq_runs_one_active",
            text("(ended_at IS NULL)"),
            unique=True,
            sqlite_where=text("ended_at IS NULL"),
        ),
    )

    run_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    clock_kind: Mapped[ClockKind] = mapped_column(
        Enum(
            ClockKind,
            name="clock_kind",
            native_enum=False,
            create_constraint=True,
            length=16,
            values_callable=lambda kinds: [kind.value for kind in kinds],
        )
    )
    label: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    started_by: Mapped[UUID | None] = mapped_column(Uuid)
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    manifest_json: Mapped[str | None] = mapped_column(Text)
    """Configuration/version snapshot taken when the run started (JSON, no secrets)."""


class RunEvent(Base):
    """Append-only consequential event, correlated by proposal/mission/approval/execution."""

    __tablename__ = "run_events"
    __table_args__ = (UniqueConstraint("run_id", "sequence"),)

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(64))
    proposal_id: Mapped[UUID | None] = mapped_column(Uuid)
    mission_id: Mapped[UUID | None] = mapped_column(Uuid)
    revision: Mapped[int | None] = mapped_column(Integer)
    approval_id: Mapped[UUID | None] = mapped_column(Uuid)
    execution_id: Mapped[UUID | None] = mapped_column(Uuid)
    plan_id: Mapped[UUID | None] = mapped_column(Uuid)
    principal_id: Mapped[UUID | None] = mapped_column(Uuid)
    sim_time_ns: Mapped[int | None] = mapped_column(BigInteger)
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)
    duration_wall_ms: Mapped[float | None] = mapped_column(Float)
    payload_json: Mapped[str] = mapped_column(Text)


class ModelExchange(Base):
    """One model request with its actual response or error (credentials redacted)."""

    __tablename__ = "model_exchanges"

    exchange_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    request_json: Mapped[str] = mapped_column(Text)
    response_json: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime)
    duration_wall_ms: Mapped[float | None] = mapped_column(Float)


class Artifact(Base):
    """A file-backed artifact referenced by identity and checksum, never stored inline."""

    __tablename__ = "artifacts"

    artifact_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    path: Mapped[str] = mapped_column(String(500))
    """Relative to the data directory."""
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    media_type: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
