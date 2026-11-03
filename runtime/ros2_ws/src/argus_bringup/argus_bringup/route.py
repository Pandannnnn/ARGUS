"""Pure route/frame helpers for the SITL smoke node (no ROS imports; unit-testable).

The configured route is in the ARGUS ``mission_enu`` frame (x east, y north, z up, metres)
whose origin is the vehicle's PX4 local-position origin. PX4 local position is NED.
"""

import math
from dataclasses import dataclass
from pathlib import Path

import yaml

MAX_SMOKE_ALTITUDE_M = 20.0
MAX_SMOKE_EXTENT_M = 50.0


@dataclass(frozen=True)
class Enu:
    east_m: float
    north_m: float
    up_m: float


@dataclass(frozen=True)
class SmokeRoute:
    takeoff_altitude_m: float
    waypoints: tuple[Enu, ...]
    acceptance_radius_m: float
    phase_timeout_s: float


def enu_to_ned(point: Enu) -> tuple[float, float, float]:
    """mission_enu → PX4 local NED: north, east, down."""

    return (point.north_m, point.east_m, -point.up_m)


def ned_to_enu(north_m: float, east_m: float, down_m: float) -> Enu:
    return Enu(east_m=east_m, north_m=north_m, up_m=-down_m)


def distance_m(a: Enu, b: Enu) -> float:
    return math.dist((a.east_m, a.north_m, a.up_m), (b.east_m, b.north_m, b.up_m))


def load_route(path: str | Path) -> SmokeRoute:
    """Load and bound-check a smoke route. Rejects anything outside the safe smoke box."""

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if data.get("frame_id") != "mission_enu":
        raise ValueError("route frame_id must be mission_enu")
    takeoff = float(data["takeoff_altitude_m"])
    waypoints = tuple(Enu(*(float(v) for v in w)) for w in data["waypoints"])
    route = SmokeRoute(
        takeoff_altitude_m=takeoff,
        waypoints=waypoints,
        acceptance_radius_m=float(data.get("acceptance_radius_m", 0.5)),
        phase_timeout_s=float(data.get("phase_timeout_s", 60.0)),
    )
    if not waypoints:
        raise ValueError("route needs at least one waypoint")
    values = [takeoff, route.acceptance_radius_m, route.phase_timeout_s]
    values += [c for w in waypoints for c in (w.east_m, w.north_m, w.up_m)]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("route values must be finite numbers")  # NaN would pass range checks
    if not 1.0 <= takeoff <= MAX_SMOKE_ALTITUDE_M:
        raise ValueError(f"takeoff altitude must be within 1..{MAX_SMOKE_ALTITUDE_M} m")
    for point in waypoints:
        if not 1.0 <= point.up_m <= MAX_SMOKE_ALTITUDE_M:
            raise ValueError(f"waypoint altitude outside 1..{MAX_SMOKE_ALTITUDE_M} m: {point}")
        if max(abs(point.east_m), abs(point.north_m)) > MAX_SMOKE_EXTENT_M:
            raise ValueError(f"waypoint outside ±{MAX_SMOKE_EXTENT_M} m smoke box: {point}")
    if not 0.1 <= route.acceptance_radius_m <= 2.0:
        raise ValueError("acceptance radius must be within 0.1..2 m")
    if route.phase_timeout_s <= 0:
        raise ValueError("phase timeout must be positive")
    return route
