"""Executors report their own UAV's status; the latest report replaces the previous one."""

from typing import Annotated

from argus_backend.features.fleet.availability import assess
from argus_backend.features.fleet.models import UavTelemetry
from argus_backend.features.fleet.registry import active_uav
from argus_backend.features.fleet.schemas import TelemetryAck, TelemetryReport
from argus_backend.features.runs.recording import active_run, record_event
from argus_backend.infrastructure.auth import require_executor_for, require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_contracts import Principal, Scope
from fastapi import Depends, Request

Reporter = Annotated[Principal, Depends(require_scope(Scope.EXECUTION_REPORT))]


def ingest_telemetry(
    uav_id: str,
    report: TelemetryReport,
    request: Request,
    session: DbSession,
    executor: Reporter,
) -> TelemetryAck:
    require_executor_for(executor, uav_id)
    lock_for_write(session)
    uav = active_uav(session, uav_id)
    now = request.app.state.clock()
    stale_after_s = request.app.state.settings.telemetry_stale_s
    telemetry = session.get(UavTelemetry, uav_id)

    detail = "stored"
    if telemetry is not None and report.sequence <= telemetry.sequence:
        current = assess(uav, telemetry, now, stale_after_s)
        if current.fresh:
            # A late report while newer data is current: ignore, so the board never goes back.
            return TelemetryAck(
                accepted=False,
                detail=f"sequence {report.sequence} is not newer than {telemetry.sequence}; ignored",
                availability=current.availability,
            )
        # The stored report is already stale, so a lower sequence means the executor
        # restarted and counts from the beginning again: accept it as the new baseline.
        detail = f"stored; sequence restarted from {telemetry.sequence} (previous report stale)"

    previous = telemetry.last_availability if telemetry is not None else None
    run = active_run(session)
    if telemetry is None:
        telemetry = UavTelemetry(uav_id=uav_id)
        session.add(telemetry)
    telemetry.sequence = report.sequence
    telemetry.received_at = now
    telemetry.px4_timestamp_us = report.px4_timestamp_us
    telemetry.east_m = report.position.east_m
    telemetry.north_m = report.position.north_m
    telemetry.up_m = report.position.up_m
    telemetry.speed_m_s = report.speed_m_s
    telemetry.battery_pct = report.battery_pct
    telemetry.armed = report.armed
    telemetry.landed = report.landed
    telemetry.flight_mode = report.flight_mode
    telemetry.health_ok = report.health_ok
    telemetry.preflight_ok = report.preflight_ok
    telemetry.reported_execution_id = report.execution_id
    telemetry.run_id = run.run_id if run else None

    result = assess(uav, telemetry, now, stale_after_s)
    telemetry.last_availability = result.availability.value
    session.flush()
    if run is not None and result.availability.value != previous:
        record_event(
            session,
            "UavAvailabilityChanged",
            run_id=run.run_id,
            execution_id=report.execution_id,
            principal_id=executor.principal_id,
            sim_time_ns=report.px4_timestamp_us * 1000,
            payload={
                "uav_id": uav_id,
                "from": previous,
                "to": result.availability.value,
                "reasons": list(result.reasons),
                "sequence": report.sequence,
            },
        )
    return TelemetryAck(accepted=True, detail=detail, availability=result.availability)
