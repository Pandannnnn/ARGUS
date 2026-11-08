"""Agent HTTP routes: the operator's manual trigger and the analysis history."""

import json
from typing import Annotated, Any
from uuid import UUID

from argus_backend.features.agent.models import AgentAnalysis
from argus_backend.features.agent.schemas import (
    AgentStatus,
    AnalysisView,
    AnalyzeAccepted,
    ToolCheckView,
)
from argus_backend.features.runs.recording import active_run, require_active_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, RejectionResult, Scope
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 409)
}
Operator = Annotated[Principal, Depends(require_scope(Scope.MISSION_REVIEW))]
Reader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]


@router.post("/analyze", status_code=202, response_model=AnalyzeAccepted, responses=REFUSALS)
def analyze(request: Request, session: DbSession, _: Operator) -> AnalyzeAccepted:
    """Analyze the unanalyzed reports now instead of waiting for them to settle."""

    runner = getattr(request.app.state, "agent_runner", None)
    if runner is None:
        raise RejectionError(
            409, RejectionReason.NOT_READY, "the OpenClaw agent is not configured on this backend"
        )
    require_active_run(session)
    if runner.busy:
        raise RejectionError(409, RejectionReason.INVALID_TRANSITION, "an analysis is running")
    pending = runner.pending()
    if not pending:
        raise RejectionError(
            409, RejectionReason.INVALID_TRANSITION, "every accepted report was already analyzed"
        )
    runner.request_manual()
    return AnalyzeAccepted(accepted=True, report_ids=[UUID(r) for r in pending])


@router.get("/analyses", response_model=list[AnalysisView], responses=REFUSALS)
def list_analyses(
    session: DbSession,
    _: Reader,
    run_id: Annotated[UUID | None, Query(description="A past run; default: the active run")] = None,
) -> list[AnalysisView]:
    """Every analysis of the run, newest first, with its outcome."""

    if run_id is None:
        run = active_run(session)
        if run is None:
            return []
        run_id = run.run_id
    rows = session.scalars(
        select(AgentAnalysis)
        .where(AgentAnalysis.run_id == run_id)
        .order_by(AgentAnalysis.started_at.desc())
    )
    return [
        AnalysisView(
            analysis_id=row.analysis_id,
            run_id=row.run_id,
            trigger=row.trigger,
            status=row.status,
            report_ids=[UUID(r) for r in json.loads(row.report_ids_json)],
            reason=row.reason,
            failure_kind=row.failure_kind,
            mission_id=row.mission_id,
            proposal_id=row.proposal_id,
            model=row.model,
            instructions_sha256=row.instructions_sha256,
            turns=row.turns,
            refused_proposals=row.refused_proposals,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )
        for row in rows
    ]


@router.get("/status", response_model=AgentStatus, responses=REFUSALS)
def agent_status(request: Request, _: Reader) -> AgentStatus:
    """Whether OpenClaw is configured and busy, and which reports await analysis."""

    runner = getattr(request.app.state, "agent_runner", None)
    if runner is None:
        return AgentStatus(
            configured=False, busy=False, model=None, openclaw_agent=None, pending_report_ids=[]
        )
    return AgentStatus(
        configured=True,
        busy=runner.busy,
        model=runner.config.client.model,
        openclaw_agent=request.app.state.settings.openclaw_agent,
        pending_report_ids=[UUID(r) for r in runner.pending()],
        tool_check=(
            ToolCheckView(
                ok=runner.tool_check.ok,
                checked_at=runner.tool_check.checked_at,
                detail=runner.tool_check.detail,
            )
            if runner.tool_check
            else None
        ),
    )
