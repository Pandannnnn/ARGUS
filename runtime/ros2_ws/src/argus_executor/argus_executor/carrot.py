"""The moving setpoint ("carrot"): a point paced along a polyline at a fixed speed.

PX4 chases a setpoint that advances ``speed × dt`` per tick, so the vehicle cannot fly the
route faster than the approved cruise speed (it would otherwise race to each waypoint). Holds
pause the carrot at a waypoint. Pure: no ROS, clock or I/O.
"""

import math
from dataclasses import dataclass

Point = tuple[float, float, float]
"""``mission_enu`` east, north, up in metres."""


@dataclass(frozen=True)
class Leg:
    start: Point
    end: Point
    speed_m_s: float
    hold_s: float = 0.0
    """Pause at ``end`` (simulated seconds) before the next leg."""

    @property
    def length_m(self) -> float:
        return math.dist(self.start, self.end)


def interpolate(a: Point, b: Point, fraction: float) -> Point:
    return (
        a[0] + (b[0] - a[0]) * fraction,
        a[1] + (b[1] - a[1]) * fraction,
        a[2] + (b[2] - a[2]) * fraction,
    )


class Carrot:
    """Advance with ``step(dt)``; ``position`` is the setpoint to stream."""

    def __init__(self, legs: list[Leg]) -> None:
        if not legs:
            raise ValueError("a carrot path needs at least one leg")
        for leg in legs:
            if not (leg.speed_m_s > 0 and math.isfinite(leg.speed_m_s)):
                raise ValueError("leg speed must be positive")
        self.legs = legs
        self.index = 0
        self.travelled_m = 0.0
        self.held_s = 0.0

    @property
    def position(self) -> Point:
        leg = self.legs[self.index]
        if leg.length_m == 0:
            return leg.end
        return interpolate(leg.start, leg.end, min(1.0, self.travelled_m / leg.length_m))

    @property
    def done(self) -> bool:
        last = self.legs[-1]
        return (
            self.index == len(self.legs) - 1
            and self.travelled_m >= last.length_m
            and self.held_s >= last.hold_s
        )

    @property
    def leg_index(self) -> int:
        return self.index

    def step(self, dt_s: float) -> Point:
        remaining = max(0.0, dt_s)
        while remaining > 0 and not self.done:
            leg = self.legs[self.index]
            to_end = leg.length_m - self.travelled_m
            if to_end > 0:
                move = min(to_end, leg.speed_m_s * remaining)
                self.travelled_m += move
                remaining -= move / leg.speed_m_s
                continue
            to_hold = leg.hold_s - self.held_s
            if to_hold > 0:
                wait = min(to_hold, remaining)
                self.held_s += wait
                remaining -= wait
                continue
            if self.index < len(self.legs) - 1:
                self.index += 1
                self.travelled_m = self.held_s = 0.0
            else:
                break
        return self.position


def route_legs(
    start: Point,
    waypoints: list[tuple[Point, float]],
    cruise_speed_m_s: float,
    vertical_speed_m_s: float,
) -> list[Leg]:
    """Climb vertically from ``start`` to the first waypoint's altitude, then fly the waypoints.

    ``waypoints`` are (position, hold seconds). Vertical-only legs use ``vertical_speed_m_s``;
    every other leg uses the cruise speed.
    """

    if not waypoints:
        raise ValueError("a route needs at least one waypoint")
    legs: list[Leg] = []
    climb_top = (start[0], start[1], waypoints[0][0][2])
    legs.append(Leg(start, climb_top, vertical_speed_m_s))
    previous = climb_top
    for position, hold in waypoints:
        horizontal = math.dist(previous[:2], position[:2])
        speed = cruise_speed_m_s if horizontal > 1e-9 else vertical_speed_m_s
        legs.append(Leg(previous, position, speed, hold))
        previous = position
    return legs


def home_legs(here: Point, home: Point, cruise_speed_m_s: float) -> list[Leg]:
    """Straight back to ``home`` at the current altitude (both inside the convex zone)."""

    target = (home[0], home[1], here[2])
    return [Leg(here, target, cruise_speed_m_s)]
