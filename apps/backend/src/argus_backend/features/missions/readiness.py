"""Whether a compiled route could fly now: zone, catalog and UAV conditions at one instant.

Readiness never blocks review; it is shown with the mission and must pass again at
dispatch (M1-MIS02). ``evaluate`` is pure: the same route, catalog entry and UAV snapshot
always give the same result.
"""

from dataclasses import dataclass
from enum import StrEnum

from argus_backend.features.fleet.availability import Availability
from argus_backend.features.fleet.snapshot import UavSnapshot
from argus_backend.features.missions.geometry import inset_half_planes, inside
from argus_backend.features.missions.zones import CatalogZone
from argus_contracts import CompiledRoute, MissionEnvelope


class ReadinessCode(StrEnum):
    NO_ROUTE = "no_route"
    ZONE_UNKNOWN = "zone_unknown"
    ZONE_CHANGED = "zone_changed"
    ZONE_NOT_SCENARIO_VERIFIED = "zone_not_scenario_verified"
    UAV_UNREGISTERED = "uav_unregistered"
    UAV_RETIRED = "uav_retired"
    TELEMETRY_STALE = "telemetry_stale"
    UAV_UNAVAILABLE = "uav_unavailable"
    BATTERY_LOW = "battery_low"
    OUTSIDE_ZONE = "outside_zone"


@dataclass(frozen=True)
class Problem:
    code: ReadinessCode
    detail: str


@dataclass(frozen=True)
class Readiness:
    uav_id: str
    problems: tuple[Problem, ...]

    @property
    def ready(self) -> bool:
        return not self.problems


def evaluate(
    route: CompiledRoute | None,
    envelope: MissionEnvelope,
    entry: CatalogZone | None,
    uav: UavSnapshot | None,
    *,
    min_battery_pct: float,
) -> Readiness:
    uav_id = envelope.uav_ids[0]  # M1 envelopes name exactly one UAV
    problems: list[Problem] = []

    def fail(code: ReadinessCode, detail: str) -> None:
        problems.append(Problem(code, detail))

    zone_id = envelope.zone.zone_id
    if route is None:
        fail(ReadinessCode.NO_ROUTE, "this revision has no compiled route")
    if entry is None:
        fail(ReadinessCode.ZONE_UNKNOWN, f"{zone_id} is no longer in the zone catalog")
    else:
        if route is not None and route.zone_digest != entry.flight_digest():
            fail(ReadinessCode.ZONE_CHANGED, f"{zone_id} changed after the route was compiled")
        if entry.scenario_verification is None:
            fail(
                ReadinessCode.ZONE_NOT_SCENARIO_VERIFIED,
                f"{zone_id} has not been verified against its simulated scene",
            )

    if uav is None:
        fail(ReadinessCode.UAV_UNREGISTERED, f"{uav_id} is not a registered UAV")
    elif uav.retired:
        fail(ReadinessCode.UAV_RETIRED, f"{uav_id} is retired")
    else:
        assessment = uav.assessment
        if not assessment.fresh:
            age = (
                "no telemetry received"
                if assessment.age_s is None
                else f"no telemetry for {assessment.age_s:.0f} s"
            )
            fail(ReadinessCode.TELEMETRY_STALE, f"{uav_id}: {age}")
        others = [r for r in assessment.reasons if not r.startswith(("stale:", "no telemetry"))]
        if assessment.availability is not Availability.AVAILABLE and others:
            fail(ReadinessCode.UAV_UNAVAILABLE, f"{uav_id}: {'; '.join(others)}")
        if uav.battery_pct is not None and uav.battery_pct < min_battery_pct:
            fail(
                ReadinessCode.BATTERY_LOW,
                f"{uav_id} battery {uav.battery_pct:g}% is below {min_battery_pct:g}%",
            )
        if uav.east_m is not None and uav.north_m is not None:
            planes = inset_half_planes(envelope.zone.polygon_m, 0.0)
            if not inside(planes, (uav.east_m, uav.north_m)):
                fail(
                    ReadinessCode.OUTSIDE_ZONE,
                    f"{uav_id} at ({uav.east_m:g}, {uav.north_m:g}) is outside {zone_id}",
                )
    return Readiness(uav_id=uav_id, problems=tuple(problems))
