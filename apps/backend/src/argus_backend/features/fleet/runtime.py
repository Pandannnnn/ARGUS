"""Executors report what their UAV's runtime actually loaded (#97, launch verification).

The latest report per UAV replaces the previous one. During a configured run, a report that
changes how the participant compares with the run's fixed configuration is logged in the run
(``RuntimeChanged``); the run's snapshot never changes.
"""

from typing import Annotated

from argus_backend.features.fleet.models import UavRuntimeReport
from argus_backend.features.fleet.registry import active_uav
from argus_backend.features.fleet.schemas import RuntimeAck, RuntimeReport, RuntimeReportView
from argus_backend.features.runs.launch import record_runtime_change
from argus_backend.infrastructure.auth import require_executor_for, require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, Scope
from fastapi import Depends, Request

Reporter = Annotated[Principal, Depends(require_scope(Scope.EXECUTION_REPORT))]
Reader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]


def ingest_runtime(
    uav_id: str,
    report: RuntimeReport,
    request: Request,
    session: DbSession,
    executor: Reporter,
) -> RuntimeAck:
    require_executor_for(executor, uav_id)
    lock_for_write(session)  # ordered with the configured-run start check
    active_uav(session, uav_id)
    now = request.app.state.clock()
    row = session.get(UavRuntimeReport, uav_id)
    if (
        row is not None
        and row.executor_instance_id == report.executor_instance_id
        and report.sequence <= row.sequence
    ):
        return RuntimeAck(
            accepted=False,
            detail=f"sequence {report.sequence} is not newer than {row.sequence}; ignored",
        )
    if row is None:
        row = UavRuntimeReport(uav_id=uav_id)
        session.add(row)
    row.executor_instance_id = report.executor_instance_id
    row.sequence = report.sequence
    row.received_at = now
    row.report_json = report.model_dump_json()
    session.flush()
    record_runtime_change(session, row, now, request.app.state.settings.telemetry_stale_s)
    return RuntimeAck(accepted=True, detail="stored")


def read_runtime(uav_id: str, request: Request, session: DbSession, _: Reader) -> RuntimeReportView:
    """The latest runtime identity reported for this UAV, as received."""

    active_uav(session, uav_id)
    row = session.get(UavRuntimeReport, uav_id)
    if row is None:
        raise RejectionError(
            404, RejectionReason.NOT_FOUND, f"{uav_id}'s executor has reported no runtime identity"
        )
    now = request.app.state.clock()
    return RuntimeReportView(
        uav_id=uav_id,
        received_at=row.received_at,
        age_s=round(max(0.0, (now - row.received_at).total_seconds()), 3),
        report=RuntimeReport.model_validate_json(row.report_json),
    )
