"""Read reports and rejections of a run, and check the report IDs a mission cites."""

from collections.abc import Iterable
from typing import Annotated
from uuid import UUID

from argus_backend.features.reports.models import Report, ReportRejection
from argus_backend.features.reports.schemas import ReportRejectionView, ReportView
from argus_backend.features.runs.recording import active_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession
from argus_contracts import Principal, Scope
from fastapi import Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

Reader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]
RunFilter = Annotated[UUID | None, Query(description="A past run; default: the active run")]


def _run_id(session: Session, run_id: UUID | None) -> UUID | None:
    if run_id is not None:
        return run_id
    run = active_run(session)
    return run.run_id if run else None


def list_reports(session: DbSession, _: Reader, run_id: RunFilter = None) -> list[ReportView]:
    """Accepted reports, newest published first. Empty when no run is selected or active."""

    selected = _run_id(session, run_id)
    return [] if selected is None else report_views(session, selected)


def report_views(session: Session, run_id: UUID) -> list[ReportView]:
    """A run's accepted reports, newest published first (also the agent's read tools)."""

    rows = session.scalars(
        select(Report)
        .where(Report.run_id == run_id)
        .order_by(Report.published_at.desc(), Report.source_id, Report.item_id)
    )
    return [ReportView.model_validate(row, from_attributes=True) for row in rows]


def list_rejections(
    session: DbSession, _: Reader, run_id: RunFilter = None
) -> list[ReportRejectionView]:
    """What the poller refused and why, newest first."""

    selected = _run_id(session, run_id)
    if selected is None:
        return []
    rows = session.scalars(
        select(ReportRejection)
        .where(ReportRejection.run_id == selected)
        .order_by(ReportRejection.rejected_at.desc(), ReportRejection.line_number)
    )
    return [ReportRejectionView.model_validate(row, from_attributes=True) for row in rows]


def missing_reports(session: Session, run_id: UUID, report_ids: Iterable[UUID]) -> list[UUID]:
    """The cited IDs that are not accepted reports of ``run_id`` (Missions provenance check)."""

    wanted = set(report_ids)
    if not wanted:
        return []
    found = set(
        session.scalars(
            select(Report.report_id).where(Report.run_id == run_id, Report.report_id.in_(wanted))
        )
    )
    return sorted(wanted - found, key=str)
