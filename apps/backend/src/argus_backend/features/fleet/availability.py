"""Availability from explicit freshness, health, flight state and execution — never from HTTP."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from argus_backend.features.fleet.models import Uav, UavTelemetry


class Availability(StrEnum):
    AVAILABLE = "available"
    BUSY = "busy"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class Assessment:
    availability: Availability
    reasons: tuple[str, ...]
    fresh: bool
    age_s: float | None


def assess(
    uav: Uav, telemetry: UavTelemetry | None, now: datetime, stale_after_s: float
) -> Assessment:
    if telemetry is None:
        return Assessment(Availability.UNAVAILABLE, ("no telemetry received",), False, None)
    age_s = max(0.0, (now - telemetry.received_at).total_seconds())
    fresh = age_s <= stale_after_s
    reasons: list[str] = []
    if not fresh:
        reasons.append(f"stale: no telemetry for {age_s:.0f} s")
    if not telemetry.health_ok:
        reasons.append("autopilot health check failing")
    if not telemetry.preflight_ok:
        reasons.append("pre-flight checks failing")
    assigned, reported = uav.assigned_execution_id, telemetry.reported_execution_id
    if assigned is not None and reported is not None and assigned != reported:
        reasons.append(f"execution mismatch: assigned {assigned}, reported {reported}")
    if reasons:
        return Assessment(Availability.UNAVAILABLE, tuple(reasons), fresh, age_s)
    if assigned is not None or reported is not None:
        return Assessment(
            Availability.BUSY, (f"running execution {assigned or reported}",), fresh, age_s
        )
    if telemetry.armed or not telemetry.landed:
        return Assessment(Availability.UNAVAILABLE, ("not landed and disarmed",), fresh, age_s)
    return Assessment(Availability.AVAILABLE, (), fresh, age_s)
