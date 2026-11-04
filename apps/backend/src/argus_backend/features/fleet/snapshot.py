"""A read-only, plain-value view of one UAV for other capabilities (e.g. mission readiness)."""

from dataclasses import dataclass
from datetime import datetime

from argus_backend.features.fleet.availability import Assessment, assess
from argus_backend.features.fleet.models import Uav, UavTelemetry
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class UavSnapshot:
    uav_id: str
    retired: bool
    assessment: Assessment
    battery_pct: float | None
    east_m: float | None
    north_m: float | None


def uav_snapshot(
    session: Session, uav_id: str, now: datetime, stale_after_s: float
) -> UavSnapshot | None:
    """None when the UAV was never registered."""

    uav = session.get(Uav, uav_id)
    if uav is None:
        return None
    telemetry = session.get(UavTelemetry, uav_id)
    return UavSnapshot(
        uav_id=uav_id,
        retired=uav.retired_at is not None,
        assessment=assess(uav, telemetry, now, stale_after_s),
        battery_pct=telemetry.battery_pct if telemetry else None,
        east_m=telemetry.east_m if telemetry else None,
        north_m=telemetry.north_m if telemetry else None,
    )
