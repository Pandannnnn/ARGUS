"""Survey patterns besides the lawnmower (MIS-PAT01): resolution and deterministic geometry.

A ``SurveyRequest`` (from OpenClaw's ``submit_proposal`` or an operator) names a pattern, its
catalog references and optional settings. ``resolve_survey`` checks it against the zone's
``survey_patterns``: the pattern must be permitted, every reference must exist, omitted
settings take the catalog default and given ones must lie within its bounds. The result, a
``SurveySelection`` with every setting explicit and every reference with its geometry, goes
into the envelope, so the authorization hash binds it.

``survey_points`` turns a selection into the pattern's waypoints (east, north), rounded to the
millimetre. Every point must lie inside the zone shrunk by its edge margin; the zone is
convex, so every leg does too. A pattern that does not fit is refused with the largest
setting that would, never clipped. Nothing here reads clocks, telemetry or randomness.

Geometry, in ``mission_enu`` (bearings clockwise from north):

- ``expanding_square``: from the landmark, legs north, east, south, west, … whose lengths
  grow by ``track_spacing_m`` every second leg (1, 1, 2, 2, 3, 3, … × spacing).
- ``perimeter_sweep``: one counter-clockwise loop of the zone boundary moved ``inset_m``
  inwards, starting and ending at its vertex nearest the launch origin; flown ``laps`` times
  when the zone's catalog says so (default once).
- ``sector_search``: three triangles through the landmark (the IAMSAR sector search with
  120° turns): out north to ``radius_m``, across to bearing 60°, back through the landmark
  to 240°, across to 300°, through the landmark to 120°, across to 180°, and back to the
  landmark.
- ``corridor_scan``: lanes parallel to the corridor's centre line covering ``width_m``,
  spaced at most the zone's ``track_spacing_m`` apart (one lane on the centre line when the
  width fits one spacing), flown alternately along and against the corridor, starting with
  the lane on its right.
"""

import math
from collections.abc import Iterable, Sequence

from argus_backend.features.missions.geometry import (
    ROUNDING_M,
    HalfPlane,
    Point,
    clip,
    inset_half_planes,
    inside,
    reach,
)
from argus_backend.features.missions.zones import Bound, CatalogZone, SurveyPatterns
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import (
    CorridorScan,
    ExpandingSquare,
    PerimeterSweep,
    RejectionReason,
    RoutePattern,
    SectorSearch,
    SurveyRequest,
    SurveySelection,
)

SETTINGS: dict[RoutePattern, tuple[str, ...]] = {
    RoutePattern.LAWNMOWER: (),
    RoutePattern.EXPANDING_SQUARE: ("landmark_id", "track_spacing_m", "max_legs"),
    RoutePattern.PERIMETER_SWEEP: ("inset_m",),
    RoutePattern.SECTOR_SEARCH: ("landmark_id", "radius_m"),
    RoutePattern.CORRIDOR_SCAN: ("corridor_id", "width_m"),
}
"""The request fields each pattern takes; any other given field is refused."""
REQUEST_FIELDS = (
    "landmark_id",
    "corridor_id",
    "track_spacing_m",
    "max_legs",
    "inset_m",
    "radius_m",
    "width_m",
)
_ROOT3_2 = math.sqrt(3) / 2
SECTOR_BEARINGS: dict[int, Point] = {
    0: (0.0, 1.0),
    60: (_ROOT3_2, 0.5),
    120: (_ROOT3_2, -0.5),
    180: (0.0, -1.0),
    240: (-_ROOT3_2, -0.5),
    300: (-_ROOT3_2, 0.5),
}
"""Unit (east, north) vectors of the sector-search corners, by bearing."""
SECTOR_ORDER = (0, 60, None, 240, 300, None, 120, 180, None)
"""Corners in flight order; None is the landmark itself."""


# --- resolution ------------------------------------------------------------------------------


def resolve_survey(request: SurveyRequest | None, entry: CatalogZone) -> SurveySelection | None:
    """The catalog-checked selection for ``request``; None for the zone's lawnmower."""

    if request is None:
        return None
    zone_id = entry.zone.zone_id
    pattern = request.pattern
    given = [name for name in REQUEST_FIELDS if getattr(request, name) is not None]
    extra = [name for name in given if name not in SETTINGS[pattern]]
    if extra:
        takes = (
            f"takes no settings: it flies {zone_id}'s reviewed route"
            if pattern is RoutePattern.LAWNMOWER
            else f"takes only {', '.join(SETTINGS[pattern])}"
        )
        raise _malformed(f"{pattern.value} {takes}; remove {', '.join(extra)}")
    if pattern is RoutePattern.LAWNMOWER:
        return None
    patterns = entry.survey_patterns
    permitted = patterns.permitted() if patterns is not None else [RoutePattern.LAWNMOWER]
    if pattern not in permitted:
        raise _out_of_envelope(
            f"{zone_id} does not permit {pattern.value}; it permits "
            f"{', '.join(p.value for p in permitted)}"
        )
    assert patterns is not None  # permitted() lists more than the lawnmower
    if pattern is RoutePattern.EXPANDING_SQUARE:
        bounds = patterns.expanding_square
        return ExpandingSquare(
            pattern=pattern,
            landmark=_landmark(request, patterns, zone_id),
            track_spacing_m=_setting(
                "track_spacing_m", request.track_spacing_m, bounds.track_spacing_m, "m", zone_id
            ),
            max_legs=int(_setting("max_legs", request.max_legs, bounds.max_legs, "", zone_id)),
        )
    if pattern is RoutePattern.PERIMETER_SWEEP:
        bounds = patterns.perimeter_sweep
        return PerimeterSweep(
            pattern=pattern,
            inset_m=_setting("inset_m", request.inset_m, bounds.inset_m, "m", zone_id),
        )
    if pattern is RoutePattern.SECTOR_SEARCH:
        bounds = patterns.sector_search
        return SectorSearch(
            pattern=pattern,
            landmark=_landmark(request, patterns, zone_id),
            radius_m=_setting("radius_m", request.radius_m, bounds.radius_m, "m", zone_id),
        )
    bounds = patterns.corridor_scan
    corridor_id = request.corridor_id
    known = _listing(c.corridor_id for c in patterns.corridors)
    if corridor_id is None:
        raise _malformed(f"corridor_scan needs corridor_id, one of {known}")
    corridor = patterns.corridor(corridor_id)
    if corridor is None:
        raise _out_of_envelope(f"unknown corridor {corridor_id!r} in {zone_id}; known: {known}")
    return CorridorScan(
        pattern=pattern,
        corridor=corridor,
        width_m=_setting("width_m", request.width_m, bounds.width_m, "m", zone_id),
    )


def request_for(selection: SurveySelection) -> SurveyRequest:
    """The request that resolves to ``selection`` (every setting explicit)."""

    if isinstance(selection, ExpandingSquare):
        return SurveyRequest(
            pattern=selection.pattern,
            landmark_id=selection.landmark.landmark_id,
            track_spacing_m=selection.track_spacing_m,
            max_legs=selection.max_legs,
        )
    if isinstance(selection, PerimeterSweep):
        return SurveyRequest(pattern=selection.pattern, inset_m=selection.inset_m)
    if isinstance(selection, SectorSearch):
        return SurveyRequest(
            pattern=selection.pattern,
            landmark_id=selection.landmark.landmark_id,
            radius_m=selection.radius_m,
        )
    return SurveyRequest(
        pattern=selection.pattern,
        corridor_id=selection.corridor.corridor_id,
        width_m=selection.width_m,
    )


def require_current(selection: SurveySelection, entry: CatalogZone) -> None:
    """Refuse a selection the zone's catalog would no longer resolve to the same thing."""

    try:
        current = resolve_survey(request_for(selection), entry)
    except RejectionError as error:
        raise _out_of_envelope(
            f"the {selection.pattern.value} selection no longer fits {entry.zone.zone_id}'s "
            f"catalog ({error.result.detail})"
        ) from error
    if current != selection:
        raise _out_of_envelope(
            f"{entry.zone.zone_id}'s catalog changed the {selection.pattern.value} references; "
            "submit the mission again"
        )


def _landmark(request: SurveyRequest, patterns: SurveyPatterns, zone_id: str):
    known = _listing(m.landmark_id for m in patterns.landmarks)
    if request.landmark_id is None:
        raise _malformed(f"{request.pattern.value} needs landmark_id, one of {known}")
    landmark = patterns.landmark(request.landmark_id)
    if landmark is None:
        raise _out_of_envelope(
            f"unknown landmark {request.landmark_id!r} in {zone_id}; known: {known}"
        )
    return landmark


def _setting(name: str, value: float | None, bound: Bound, unit: str, zone_id: str) -> float:
    if value is None:
        return bound.default
    if not bound.min <= value <= bound.max:
        unit = f" {unit}" if unit else ""
        raise _out_of_envelope(
            f"{name} {value:g}{unit} is outside {zone_id}'s bounds "
            f"{bound.min:g}..{bound.max:g}{unit} (default {bound.default:g})"
        )
    return value


# --- geometry --------------------------------------------------------------------------------


def survey_points(
    selection: SurveySelection, entry: CatalogZone, planes: Sequence[HalfPlane]
) -> tuple[list[Point], float | None]:
    """The pattern's waypoints (without the launch origin) and its track spacing, if any.

    ``planes`` is the zone shrunk by its edge margin; a point outside it is refused.
    """

    zone_id = entry.zone.zone_id
    margin = entry.route.edge_margin_m
    if isinstance(selection, ExpandingSquare):
        return _expanding_square(selection, planes, zone_id, margin), selection.track_spacing_m
    if isinstance(selection, PerimeterSweep):
        return _perimeter(selection, entry, planes), None
    if isinstance(selection, SectorSearch):
        return _sector(selection, planes, zone_id, margin), None
    return _corridor(selection, entry, planes)


def _expanding_square(
    selection: ExpandingSquare, planes: Sequence[HalfPlane], zone_id: str, margin: float
) -> list[Point]:
    landmark = selection.landmark
    east, north = landmark.position_m
    points = [(_mm(east), _mm(north))]
    headings = ((0, 1), (1, 0), (0, -1), (-1, 0))  # north, east, south, west
    for leg in range(1, selection.max_legs + 1):
        length = ((leg + 1) // 2) * selection.track_spacing_m
        step_east, step_north = headings[(leg - 1) % 4]
        east, north = east + step_east * length, north + step_north * length
        point = (_mm(east), _mm(north))
        if not inside(planes, point):
            raise _out_of_envelope(
                f"the expanding square around {landmark.landmark_id} leaves "
                f"{zone_id}'s {margin:g} m edge margin on leg {leg}: at "
                f"{selection.track_spacing_m:g} m spacing at most {leg - 1} legs fit; choose "
                "fewer max_legs or a smaller track_spacing_m"
            )
        points.append(point)
    return points


def _perimeter(
    selection: PerimeterSweep, entry: CatalogZone, planes: Sequence[HalfPlane]
) -> list[Point]:
    polygon = entry.zone.polygon_m
    loop: list[Point] = []
    # Exactly at the inset when its millimetre rounding stays inside the edge margin;
    # otherwise 1 mm further in, which rounding can never undo.
    for extra in (0.0, ROUNDING_M):
        exact = clip(polygon, inset_half_planes(polygon, selection.inset_m + extra))
        loop = [(_mm(e), _mm(n)) for e, n in exact]
        if loop and all(inside(planes, p) for p in loop):
            break
    if len(loop) < 3:
        raise _out_of_envelope(
            f"an inset of {selection.inset_m:g} m leaves no perimeter inside "
            f"{entry.zone.zone_id}; choose a smaller inset_m"
        )
    if _doubled_area(loop) < 0:
        loop.reverse()  # counter-clockwise
    start = min(range(len(loop)), key=lambda i: (round(math.hypot(*loop[i]), 6), loop[i]))
    loop = loop[start:] + loop[:start]
    patterns = entry.survey_patterns
    laps = (patterns.perimeter_sweep.laps if patterns and patterns.perimeter_sweep else None) or 1
    return [*loop * laps, loop[0]]


def _sector(
    selection: SectorSearch, planes: Sequence[HalfPlane], zone_id: str, margin: float
) -> list[Point]:
    landmark = selection.landmark
    centre = landmark.position_m
    radius = selection.radius_m
    points = []
    for bearing in SECTOR_ORDER:
        if bearing is None:
            points.append((_mm(centre[0]), _mm(centre[1])))
            continue
        unit = SECTOR_BEARINGS[bearing]
        points.append((_mm(centre[0] + radius * unit[0]), _mm(centre[1] + radius * unit[1])))
    if not all(inside(planes, p) for p in points):
        fits = min(reach(planes, centre, unit) for unit in SECTOR_BEARINGS.values())
        raise _out_of_envelope(
            f"a sector search of radius {radius:g} m around {landmark.landmark_id} leaves "
            f"{zone_id}'s {margin:g} m edge margin; at most {_floor_cm(fits):g} m fits there: "
            "choose a smaller radius_m"
        )
    return points


def _corridor(
    selection: CorridorScan, entry: CatalogZone, planes: Sequence[HalfPlane]
) -> tuple[list[Point], float]:
    corridor = selection.corridor
    width = selection.width_m
    spacing = entry.route.track_spacing_m
    lanes = _lane_count(width, spacing)
    lane_width = width / lanes
    miters = _miters(corridor.path_m)
    points: list[Point] = []
    for lane in range(lanes):
        offset = -width / 2 + (lane + 0.5) * lane_width  # negative: right of the corridor
        line = [
            (_mm(v[0] + offset * m[0]), _mm(v[1] + offset * m[1]))
            for v, m in zip(corridor.path_m, miters, strict=True)
        ]
        points += line if lane % 2 == 0 else line[::-1]
    if not all(inside(planes, p) for p in points):
        raise _out_of_envelope(
            f"a corridor scan {width:g} m wide along {corridor.corridor_id} leaves"
            f" {entry.zone.zone_id}'s {entry.route.edge_margin_m:g} m edge margin; at "
            f"most {_widest_corridor(corridor.path_m, miters, planes, spacing):g} m fits there: "
            "choose a smaller width_m"
        )
    return points, round(lane_width, 3)


def _lane_count(width: float, spacing: float) -> int:
    return max(1, math.ceil(width / spacing - 1e-9))


def _miters(path: Sequence[Point]) -> list[Point]:
    """Per vertex, the offset of a lane 1 m to the left of the centre line (mitred joins)."""

    normals = []
    for a, b in zip(path, path[1:], strict=False):
        length = math.dist(a, b)
        normals.append((-(b[1] - a[1]) / length, (b[0] - a[0]) / length))
    miters = [normals[0]]
    for before, after in zip(normals, normals[1:], strict=False):
        scale = 1 + before[0] * after[0] + before[1] * after[1]  # ≥ 1 for turns up to 90°
        miters.append(((before[0] + after[0]) / scale, (before[1] + after[1]) / scale))
    miters.append(normals[-1])
    return miters


def _widest_corridor(
    path: Sequence[Point], miters: Sequence[Point], planes: Sequence[HalfPlane], spacing: float
) -> float:
    """The widest scan whose outermost lanes stay inside ``planes`` (0 when none does)."""

    half = math.inf  # how far a lane may be offset on either side
    for vertex, miter in zip(path, miters, strict=True):
        stretch = math.hypot(*miter)
        for side in (1, -1):
            unit = (side * miter[0] / stretch, side * miter[1] / stretch)
            half = min(half, reach(planes, vertex, unit) / stretch)
    if half < 0:
        return 0.0
    best = spacing  # one lane on the centre line
    for lanes in range(2, 65):
        # Outermost lane offset: width/2 − width/(2·lanes) ≤ half.
        widest = min(lanes * spacing, 2 * half * lanes / (lanes - 1))
        if widest > (lanes - 1) * spacing:
            best = max(best, widest)
    return _floor_cm(best)


def _doubled_area(polygon: Sequence[Point]) -> float:
    n = len(polygon)
    return sum(
        polygon[i][0] * polygon[(i + 1) % n][1] - polygon[(i + 1) % n][0] * polygon[i][1]
        for i in range(n)
    )


def _mm(value: float) -> float:
    return round(value, 3) + 0.0  # normalise -0.0


def _floor_cm(value: float) -> float:
    return max(0.0, math.floor(round(value * 100, 6)) / 100)


def _listing(ids: Iterable[str]) -> str:
    """Catalog IDs for a refusal, kept well inside its 500-character detail."""

    text = ", ".join(ids)
    return text if len(text) <= 240 else text[:237] + "…"


def _malformed(detail: str) -> RejectionError:
    return RejectionError(422, RejectionReason.MALFORMED, _capped(detail))


def _out_of_envelope(detail: str) -> RejectionError:
    return RejectionError(422, RejectionReason.OUT_OF_ENVELOPE, _capped(detail))


def _capped(detail: str) -> str:
    """``RejectionResult.detail`` holds at most 500 characters."""

    return detail if len(detail) <= 500 else detail[:499] + "…"
