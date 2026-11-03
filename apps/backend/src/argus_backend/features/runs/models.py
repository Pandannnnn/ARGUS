"""Run identity table. Every event's ``run_id`` and simulation clock are scoped by a run."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import Enum, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class ClockKind(StrEnum):
    SIMULATION = "simulation"
    """Timestamps come from the simulator clock; a simulation reset starts a new run."""
    WALL = "wall"


class Run(Base):
    __tablename__ = "runs"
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
