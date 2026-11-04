"""Build fleet board views from the registry and latest telemetry."""

from datetime import datetime

from argus_backend.features.fleet.availability import assess
from argus_backend.features.fleet.models import Uav, UavTelemetry
from argus_backend.features.fleet.schemas import UavStatusView
from argus_contracts import Position


def uav_status(
    uav: Uav, telemetry: UavTelemetry | None, now: datetime, stale_after_s: float
) -> UavStatusView:
    result = assess(uav, telemetry, now, stale_after_s)
    t = telemetry
    return UavStatusView(
        uav_id=uav.uav_id,
        model=uav.model,
        namespace=uav.namespace,
        availability=result.availability,
        reasons=list(result.reasons),
        fresh=result.fresh,
        age_s=round(result.age_s, 3) if result.age_s is not None else None,
        received_at=t.received_at if t else None,
        sequence=t.sequence if t else None,
        px4_timestamp_us=t.px4_timestamp_us if t else None,
        position=Position(frame_id="mission_enu", east_m=t.east_m, north_m=t.north_m, up_m=t.up_m)
        if t
        else None,
        speed_m_s=t.speed_m_s if t else None,
        battery_pct=t.battery_pct if t else None,
        armed=t.armed if t else None,
        landed=t.landed if t else None,
        flight_mode=t.flight_mode if t else None,
        health_ok=t.health_ok if t else None,
        preflight_ok=t.preflight_ok if t else None,
        assigned_execution_id=uav.assigned_execution_id,
        reported_execution_id=t.reported_execution_id if t else None,
        telemetry_run_id=t.run_id if t else None,
    )
