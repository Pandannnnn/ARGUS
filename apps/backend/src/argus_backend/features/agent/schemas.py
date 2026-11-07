"""Agent analysis views and the manual trigger's answer."""

from datetime import datetime
from uuid import UUID

from argus_backend.features.agent.models import AnalysisStatus, AnalysisTrigger
from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalysisView(_Model):
    analysis_id: UUID
    run_id: UUID
    trigger: AnalysisTrigger
    status: AnalysisStatus
    report_ids: list[UUID]
    reason: str | None
    """The model's no-proposal reason, or why the analysis failed."""
    failure_kind: str | None
    mission_id: UUID | None
    proposal_id: UUID | None
    model: str
    instructions_sha256: str
    turns: int
    refused_proposals: int
    started_at: datetime
    finished_at: datetime | None


class AnalyzeAccepted(_Model):
    accepted: bool
    report_ids: list[UUID]
    """The reports the requested analysis will take."""
