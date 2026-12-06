"""Planar geometry for convex zones in ``mission_enu`` (east, north metres).

A convex polygon is the intersection of its edge half-planes. Shifting every half-plane
inward by a margin gives the region whose points are at least that far from the boundary;
it is convex too, so any straight leg between two of its points stays inside it.
"""

import math
from collections.abc import Sequence

Point = tuple[float, float]
HalfPlane = tuple[float, float, float]
"""``(a, b, c)``: the points with ``a·east + b·north <= c``."""

TOLERANCE_M = 1e-9


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def is_convex(polygon: Sequence[Point]) -> bool:
    """True when every turn has the same direction (collinear vertices allowed).

    Assumes a simple polygon, which the ``Zone`` contract already enforces.
    """

    n = len(polygon)
    turns = [_cross(polygon[i], polygon[(i + 1) % n], polygon[(i + 2) % n]) for i in range(n)]
    return all(t >= 0 for t in turns) or all(t <= 0 for t in turns)


def inset_half_planes(polygon: Sequence[Point], margin_m: float) -> list[HalfPlane]:
    """Half-planes of a convex polygon, each moved ``margin_m`` towards the interior."""

    n = len(polygon)
    doubled_area = sum(
        polygon[i][0] * polygon[(i + 1) % n][1] - polygon[(i + 1) % n][0] * polygon[i][1]
        for i in range(n)
    )
    sign = 1.0 if doubled_area > 0 else -1.0  # counter-clockwise: interior on the left
    planes = []
    for i in range(n):
        (px, py), (qx, qy) = polygon[i], polygon[(i + 1) % n]
        dx, dy = qx - px, qy - py
        length = math.hypot(dx, dy)
        if length == 0:
            continue
        a, b = sign * dy / length, -sign * dx / length
        planes.append((a, b, a * px + b * py - margin_m))
    return planes


def inside(planes: Sequence[HalfPlane], point: Point) -> bool:
    return all(a * point[0] + b * point[1] <= c + TOLERANCE_M for a, b, c in planes)


def chord(planes: Sequence[HalfPlane], north_m: float) -> tuple[float, float] | None:
    """The east interval where the line ``north = north_m`` lies inside, or None."""

    low, high = -math.inf, math.inf
    for a, b, c in planes:
        rest = c - b * north_m
        if abs(a) < 1e-12:
            if rest < -TOLERANCE_M:
                return None
        elif a > 0:
            high = min(high, rest / a)
        else:
            low = max(low, rest / a)
    if low > high + TOLERANCE_M or math.isinf(low) or math.isinf(high):
        return None
    return low, max(low, high)


ROUNDING_M = 0.001
"""Extra inset for points that are computed, then rounded to the millimetre: rounding moves a
point by at most √2 · 0.5 mm, so it stays inside the region it was computed for."""


def clip(polygon: Sequence[Point], planes: Sequence[HalfPlane]) -> list[Point]:
    """The convex ``polygon`` cut down to ``planes`` (Sutherland–Hodgman), in its own order.

    Returns fewer than three points when nothing of positive area is left.
    """

    points = list(polygon)
    for a, b, c in planes:
        if not points:
            break
        kept: list[Point] = []
        for i, current in enumerate(points):
            previous = points[i - 1]
            current_in = a * current[0] + b * current[1] <= c
            previous_in = a * previous[0] + b * previous[1] <= c
            if current_in != previous_in:
                da = a * previous[0] + b * previous[1] - c
                db = a * current[0] + b * current[1] - c
                t = da / (da - db)
                kept.append(
                    (
                        previous[0] + t * (current[0] - previous[0]),
                        previous[1] + t * (current[1] - previous[1]),
                    )
                )
            if current_in:
                kept.append(current)
        points = kept
    distinct: list[Point] = []
    for point in points:
        if not distinct or math.dist(point, distinct[-1]) > 1e-6:
            distinct.append(point)
    if len(distinct) > 1 and math.dist(distinct[0], distinct[-1]) <= 1e-6:
        distinct.pop()
    doubled_area = sum(
        distinct[i][0] * distinct[(i + 1) % len(distinct)][1]
        - distinct[(i + 1) % len(distinct)][0] * distinct[i][1]
        for i in range(len(distinct))
    )
    return distinct if len(distinct) >= 3 and abs(doubled_area) > 1e-6 else []


def reach(planes: Sequence[HalfPlane], point: Point, direction: Point) -> float:
    """How far from ``point`` along the unit ``direction`` the region extends (inf if open)."""

    limit = math.inf
    for a, b, c in planes:
        along = a * direction[0] + b * direction[1]
        if along > 1e-12:
            limit = min(limit, (c - a * point[0] - b * point[1]) / along)
    return limit
