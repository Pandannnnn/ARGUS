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


class ToolCheckView(_Model):
    ok: bool
    checked_at: datetime
    detail: str


class AgentStatus(_Model):
    configured: bool
    """False when ARGUS_OPENCLAW_TOKEN or ARGUS_AGENT_PRINCIPAL_ID is unset."""
    busy: bool
    """An analysis is running right now."""
    model: str | None
    openclaw_agent: str | None
    pending_report_ids: list[UUID]
    """Accepted reports of the active run that no analysis has taken yet."""
    tool_check: ToolCheckView | None = None
    """Whether OpenClaw forwarded ARGUS tools at the latest check (none before the first)."""
