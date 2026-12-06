"""Deterministic route compilation: a revision's envelope plus its zone's catalog entry.

Every route takes off at the ``mission_enu`` origin, climbs to the zone's route altitude,
flies its pattern at the zone's cruise speed and returns to the origin to land. Without a
survey selection it is the zone's lawnmower: east–west passes ``track_spacing_m`` apart
(alternating direction, starting on the southern pass, western end). The other patterns
(``patterns.py``) come from the envelope's survey selection. Every waypoint lies in the
zone shrunk by ``edge_margin_m``; the zone is convex, so every leg does too. Nothing here
reads clocks, telemetry or randomness: equal inputs give equal routes.
"""

import math

from argus_backend.features.missions.geometry import (
    HalfPlane,
    Point,
    chord,
    inset_half_planes,
    inside,
    is_convex,
)
from argus_backend.features.missions.patterns import require_current, survey_points
from argus_backend.features.missions.zones import CatalogZone, ZoneCatalog
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import (
    CompiledRoute,
    MissionEnvelope,
    Position,
    RejectionReason,
    RoutePattern,
    Waypoint,
)

GENERATOR_VERSIONS = {
    RoutePattern.LAWNMOWER: "lawnmower/1",
    RoutePattern.EXPANDING_SQUARE: "expanding_square/1",
    RoutePattern.PERIMETER_SWEEP: "perimeter_sweep/1",
    RoutePattern.SECTOR_SEARCH: "sector_search/1",
    RoutePattern.CORRIDOR_SCAN: "corridor_scan/1",
}
GENERATOR_VERSION = GENERATOR_VERSIONS[RoutePattern.LAWNMOWER]
VERTICAL_SPEED_M_S = 1.0
"""Assumed climb and descent rate for the duration estimate (below PX4 defaults)."""
DURATION_MARGIN = 1.2
MAX_WAYPOINTS = 200
ORIGIN = (0.0, 0.0)


def compile_for(envelope: MissionEnvelope, zones: ZoneCatalog) -> CompiledRoute:
    """Compile the route for an envelope already resolved from ``zones``."""

    return compile_route(envelope, zones.zones[envelope.zone.zone_id])


def compile_route(envelope: MissionEnvelope, entry: CatalogZone) -> CompiledRoute:
    settings = entry.route
    survey = envelope.survey
    pattern = RoutePattern.LAWNMOWER if survey is None else survey.pattern
    _require_within_limits(envelope, entry)
    polygon = envelope.zone.polygon_m
    if not is_convex(polygon):
        raise _geometry(f"the {pattern.value} pattern needs a convex zone polygon")
    planes = inset_half_planes(polygon, settings.edge_margin_m)
    if not inside(planes, ORIGIN):
        raise _geometry(
            f"the launch origin (0, 0) must lie at least {settings.edge_margin_m:g} m inside "
            f"{envelope.zone.zone_id}"
        )

    if survey is None:
        body, spacing = _lawnmower(envelope, entry, planes), settings.track_spacing_m
    else:
        require_current(survey, entry)
        body, spacing = survey_points(survey, entry, planes)
    points = [ORIGIN, *body, ORIGIN]
    points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
    if len(points) > MAX_WAYPOINTS:
        raise _geometry(f"the route needs {len(points)} waypoints; at most {MAX_WAYPOINTS}")
    if not all(inside(planes, p) for p in points):  # defence in depth; holds by construction
        raise _geometry("a compiled waypoint left the zone margin")

    length = sum(math.dist(a, b) for a, b in zip(points, points[1:], strict=False))
    duration = DURATION_MARGIN * (
        length / settings.cruise_speed_m_s + 2 * settings.altitude_m / VERTICAL_SPEED_M_S
    )
    duration = round(duration, 1)
    if duration > envelope.limits.max_duration_sim_s:
        raise RejectionError(
            422,
            RejectionReason.OUT_OF_ENVELOPE,
            f"the {pattern.value} route needs about {duration:g} s of simulated flight; "
            f"max_duration_sim_s is {envelope.limits.max_duration_sim_s:g}",
        )
    return CompiledRoute(
        schema_version=1,
        generator_version=GENERATOR_VERSIONS[pattern],
        pattern=pattern,
        survey=survey,
        zone_id=envelope.zone.zone_id,
        zone_digest=entry.flight_digest(),
        altitude_m=settings.altitude_m,
        cruise_speed_m_s=settings.cruise_speed_m_s,
        track_spacing_m=spacing,
        edge_margin_m=settings.edge_margin_m,
        waypoints=tuple(
            Waypoint(
                position=Position(
                    frame_id=envelope.zone.frame_id,
                    east_m=east + 0.0,  # normalise -0.0
                    north_m=north + 0.0,
                    up_m=settings.altitude_m,
                )
            )
            for east, north in points
        ),
        length_m=round(length, 3),
        estimated_duration_sim_s=duration,
    )


def _lawnmower(
    envelope: MissionEnvelope, entry: CatalogZone, planes: list[HalfPlane]
) -> list[Point]:
    settings = entry.route
    polygon = envelope.zone.polygon_m
    points: list[Point] = []
    south = min(north for _, north in polygon) + settings.edge_margin_m
    north_limit = max(north for _, north in polygon) - settings.edge_margin_m
    passes = 0
    k = 0
    while (row := _mm(south + k * settings.track_spacing_m)) <= north_limit + 1e-9:
        k += 1
        span = chord(planes, row)
        if span is None:
            continue
        west, east = _mm_up(span[0]), _mm_down(span[1])
        if west > east:
            continue
        ends = [(west, row), (east, row)]
        points += ends if passes % 2 == 0 else ends[::-1]
        passes += 1
        if len(points) + 1 > MAX_WAYPOINTS:
            raise _geometry(f"the route needs more than {MAX_WAYPOINTS} waypoints")
    if passes == 0:
        raise _geometry(
            f"no pass of {envelope.zone.zone_id} fits inside a {settings.edge_margin_m:g} m "
            f"edge margin at {settings.track_spacing_m:g} m spacing"
        )
    return points


def _require_within_limits(envelope: MissionEnvelope, entry: CatalogZone) -> None:
    settings = entry.route
    limits = envelope.limits
    problems = []
    if not limits.min_altitude_m <= settings.altitude_m <= limits.max_altitude_m:
        problems.append(
            f"route altitude {settings.altitude_m:g} m is outside "
            f"{limits.min_altitude_m:g}..{limits.max_altitude_m:g} m"
        )
    if settings.cruise_speed_m_s > limits.max_speed_m_s:
        problems.append(
            f"route speed {settings.cruise_speed_m_s:g} m/s exceeds {limits.max_speed_m_s:g} m/s"
        )
    if entry.min_safe_altitude_m is not None and settings.altitude_m < entry.min_safe_altitude_m:
        problems.append(  # the catalog already refuses this; defence in depth
            f"route altitude {settings.altitude_m:g} m is below the scene's minimum safe "
            f"altitude {entry.min_safe_altitude_m:g} m"
        )
    if problems:
        raise RejectionError(
            422,
            RejectionReason.OUT_OF_ENVELOPE,
            f"{envelope.zone.zone_id} route settings exceed the limits: {'; '.join(problems)}",
        )


def _geometry(detail: str) -> RejectionError:
    return RejectionError(422, RejectionReason.UNSUPPORTED_GEOMETRY, detail)


def _mm(value: float) -> float:
    return round(value, 3)


def _mm_up(value: float) -> float:
    """Round towards the interior at the western end of a pass."""

    return math.ceil(round(value * 1000, 6)) / 1000


def _mm_down(value: float) -> float:
    return math.floor(round(value * 1000, 6)) / 1000
