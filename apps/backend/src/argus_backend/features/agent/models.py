"""One row per OpenClaw analysis: what it was given, what it did and how it ended."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import Enum, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class AnalysisStatus(StrEnum):
    RUNNING = "running"
    PROPOSED = "proposed"
    NO_PROPOSAL = "no_proposal"
    FAILED = "failed"


class AnalysisTrigger(StrEnum):
    AUTOMATIC = "automatic"
    MANUAL = "manual"


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(
        kind,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda members: [member.value for member in members],
    )


class AgentAnalysis(Base):
    __tablename__ = "agent_analyses"

    analysis_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    trigger: Mapped[AnalysisTrigger] = mapped_column(_enum(AnalysisTrigger, "trigger"))
    status: Mapped[AnalysisStatus] = mapped_column(_enum(AnalysisStatus, "status"))
    report_ids_json: Mapped[str] = mapped_column(Text)
    """The reports this analysis was asked about (JSON list of IDs)."""
    reason: Mapped[str | None] = mapped_column(Text)
    """The model's no-proposal reason, or why the analysis failed."""
    failure_kind: Mapped[str | None] = mapped_column(String(32))
    mission_id: Mapped[UUID | None] = mapped_column(Uuid)
    proposal_id: Mapped[UUID | None] = mapped_column(Uuid)
    model: Mapped[str] = mapped_column(String(200))
    instructions_sha256: Mapped[str] = mapped_column(String(71))
    turns: Mapped[int] = mapped_column(Integer)
    refused_proposals: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
