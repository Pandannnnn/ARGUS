"""Run identity table. Every event's ``run_id`` and simulation clock are scoped by a run."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import CheckConstraint, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class ClockKind(StrEnum):
    SIMULATION = "simulation"
    """Timestamps come from the simulator clock; a simulation reset starts a new run."""
    WALL = "wall"


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (CheckConstraint("clock_kind IN ('simulation', 'wall')", name="clock_kind"),)

    run_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    clock_kind: Mapped[ClockKind] = mapped_column(String(16))
    label: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
