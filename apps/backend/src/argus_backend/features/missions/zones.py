"""Reviewed zone catalog: known search zones with allowed UAVs, hard limit caps, route
settings and, once checked against a simulated scene, its verification evidence."""

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal, Self

from argus_backend.features.missions.geometry import (
    ROUNDING_M,
    clip,
    inset_half_planes,
    inside,
    is_convex,
)
from argus_contracts import Corridor, Landmark, OperatingLimits, RoutePattern, UavId, Zone
from argus_contracts.common import sha256_digest
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    model_serializer,
    model_validator,
)


class ZoneCaps(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_altitude_m: Annotated[float, Field(gt=0, le=120)]
    max_altitude_m: Annotated[float, Field(gt=0, le=120)]
    max_speed_m_s: Annotated[float, Field(gt=0, le=20)]
    max_duration_sim_s: Annotated[float, Field(gt=0, le=7200)]

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min_altitude_m > self.max_altitude_m:
            raise ValueError("min_altitude_m must not exceed max_altitude_m")
        return self

    def violations(self, limits: OperatingLimits) -> list[str]:
        problems = []
        if limits.min_altitude_m < self.min_altitude_m:
            problems.append(f"min_altitude_m below {self.min_altitude_m}")
        if limits.max_altitude_m > self.max_altitude_m:
            problems.append(f"max_altitude_m above {self.max_altitude_m}")
        if limits.max_speed_m_s > self.max_speed_m_s:
            problems.append(f"max_speed_m_s above {self.max_speed_m_s}")
        if limits.max_duration_sim_s > self.max_duration_sim_s:
            problems.append(f"max_duration_sim_s above {self.max_duration_sim_s}")
        return problems


class RouteSettings(BaseModel):
    """How the route generator flies this zone. Reviewed with the zone; never requested.

    ``pattern`` is the zone's default survey, the lawnmower. Altitude, speed and edge margin
    apply to every pattern; ``track_spacing_m`` also spaces the lanes of a corridor scan.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pattern: Literal[RoutePattern.LAWNMOWER]
    altitude_m: Annotated[float, Field(gt=0, le=120)]
    cruise_speed_m_s: Annotated[float, Field(gt=0, le=20)]
    track_spacing_m: Annotated[float, Field(gt=0, le=100)]
    """Distance between neighbouring passes."""
    edge_margin_m: Annotated[float, Field(ge=0, le=100)]
    """Minimum distance from every waypoint and leg to the zone boundary."""


class Bound(BaseModel):
    """A setting a proposal may choose: its default when omitted and its inclusive range."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    default: Annotated[float, Field(gt=0, le=500)]
    min: Annotated[float, Field(gt=0, le=500)]
    max: Annotated[float, Field(gt=0, le=500)]

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.min <= self.default <= self.max:
            raise ValueError("a bound needs min <= default <= max")
        return self


class LegBound(Bound):
    default: Annotated[int, Field(ge=1, le=64)]
    min: Annotated[int, Field(ge=1, le=64)]
    max: Annotated[int, Field(ge=1, le=64)]


def _at_most(bound: Bound, limit: float) -> Bound:
    """Keep a catalog bound inside the contract's own limit for the setting."""

    if bound.max > limit:
        raise ValueError(f"max must not exceed {limit:g}")
    return bound


class ExpandingSquareBounds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    track_spacing_m: Annotated[Bound, AfterValidator(lambda b: _at_most(b, 100))]
    max_legs: LegBound


class PerimeterSweepBounds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    inset_m: Annotated[Bound, AfterValidator(lambda b: _at_most(b, 100))]
    laps: Annotated[int, Field(ge=1, le=4)] | None = None
    """How many times the loop is flown (unset: once). A reviewed catalog value, not a
    proposal setting (M2-SLM01 #91: a loop-closure recording flies the perimeter twice). When
    set it is part of the zone's flight digest; unset, it is left out, so existing digests
    and route hashes are unchanged. The compiled waypoints show every lap."""

    @model_serializer(mode="wrap")
    def _omit_unset_laps(self, handler):
        data = handler(self)
        if self.laps is None:
            data.pop("laps", None)
        return data


class SectorSearchBounds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    radius_m: Annotated[Bound, AfterValidator(lambda b: _at_most(b, 500))]


class CorridorScanBounds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    width_m: Annotated[Bound, AfterValidator(lambda b: _at_most(b, 200))]


MAX_CORRIDOR_TURN_DEG = 90.0
"""Sharper corridor turns would stretch offset lanes far beyond the requested width."""


class SurveyPatterns(BaseModel):
    """The survey patterns a proposal may choose for this zone besides the lawnmower.

    A pattern is permitted only when its block is present. Landmarks and corridors are the
    only places a pattern may refer to; they come from reviewed scene structure, never from
    evaluator truth. Every choice gets the zone's route altitude, speed and edge margin.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    landmarks: tuple[Landmark, ...] = ()
    corridors: tuple[Corridor, ...] = ()
    expanding_square: ExpandingSquareBounds | None = None
    perimeter_sweep: PerimeterSweepBounds | None = None
    sector_search: SectorSearchBounds | None = None
    corridor_scan: CorridorScanBounds | None = None

    @model_validator(mode="after")
    def _references(self) -> Self:
        for kind, ids in (
            ("landmark", [landmark.landmark_id for landmark in self.landmarks]),
            ("corridor", [corridor.corridor_id for corridor in self.corridors]),
        ):
            if len(set(ids)) != len(ids):
                raise ValueError(f"{kind} IDs must be unique")
        if (self.expanding_square or self.sector_search) and not self.landmarks:
            raise ValueError("expanding_square and sector_search need at least one landmark")
        if self.corridor_scan and not self.corridors:
            raise ValueError("corridor_scan needs at least one corridor")
        for corridor in self.corridors:
            path = corridor.path_m
            if any(a == b for a, b in zip(path, path[1:], strict=False)):
                raise ValueError(f"corridor {corridor.corridor_id} repeats a vertex")
            for a, b, c in zip(path, path[1:], path[2:], strict=False):
                turn = abs(
                    math.degrees(
                        math.atan2(b[1] - a[1], b[0] - a[0]) - math.atan2(c[1] - b[1], c[0] - b[0])
                    )
                )
                turn = min(turn, 360 - turn)
                if turn > MAX_CORRIDOR_TURN_DEG + 1e-9:
                    raise ValueError(
                        f"corridor {corridor.corridor_id} turns {turn:.0f}° at {b}; at most "
                        f"{MAX_CORRIDOR_TURN_DEG:g}°"
                    )
        return self

    def permitted(self) -> list[RoutePattern]:
        """The patterns this zone permits, the lawnmower first."""

        blocks = {
            RoutePattern.EXPANDING_SQUARE: self.expanding_square,
            RoutePattern.PERIMETER_SWEEP: self.perimeter_sweep,
            RoutePattern.SECTOR_SEARCH: self.sector_search,
            RoutePattern.CORRIDOR_SCAN: self.corridor_scan,
        }
        return [RoutePattern.LAWNMOWER] + [p for p, block in blocks.items() if block is not None]

    def landmark(self, landmark_id: str) -> Landmark | None:
        return next((m for m in self.landmarks if m.landmark_id == landmark_id), None)

    def corridor(self, corridor_id: str) -> Corridor | None:
        return next((c for c in self.corridors if c.corridor_id == corridor_id), None)


class ScenarioVerification(BaseModel):
    """Evidence that the zone was checked against the simulated scene it is flown in.

    The polygon alone says nothing about obstacles; a zone without this cannot be ready.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    scene: Annotated[str, Field(min_length=1, max_length=200)]
    evidence: Annotated[str, Field(min_length=1, max_length=300)]
    """Repository path of the recorded check."""


class CatalogZone(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    zone: Zone
    uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1)]
    caps: ZoneCaps
    route: RouteSettings
    scenario_verification: ScenarioVerification | None = None
    survey_patterns: SurveyPatterns | None = None
    """Patterns a proposal may choose besides the lawnmower (MIS-PAT01); none when absent."""
    min_safe_altitude_m: Annotated[float, Field(gt=0, le=120)] | None = None
    """Tallest object in the search area plus a margin, from a generated scene (M2-FLD01).

    When set, the route must fly at or above it; the catalog refuses a zone that does not.
    """
    note: str | None = None

    @model_validator(mode="after")
    def _route_fits(self) -> Self:
        if not is_convex(self.zone.polygon_m):
            raise ValueError("the lawnmower pattern needs a convex zone polygon")
        caps = self.caps
        if not caps.min_altitude_m <= self.route.altitude_m <= caps.max_altitude_m:
            raise ValueError("route altitude_m must lie within the altitude caps")
        if self.route.cruise_speed_m_s > caps.max_speed_m_s:
            raise ValueError("route cruise_speed_m_s must not exceed max_speed_m_s")
        if (
            self.min_safe_altitude_m is not None
            and self.route.altitude_m < self.min_safe_altitude_m
        ):
            raise ValueError(
                f"route altitude_m {self.route.altitude_m:g} is below the scene's minimum safe "
                f"altitude {self.min_safe_altitude_m:g} m"
            )
        if self.survey_patterns is not None:
            self._patterns_fit(self.survey_patterns)
        return self

    def _patterns_fit(self, patterns: SurveyPatterns) -> None:
        """Every reference lies inside the edge margin, and every perimeter inset fits."""

        margin = self.route.edge_margin_m
        planes = inset_half_planes(self.zone.polygon_m, margin)
        for landmark in patterns.landmarks:
            if not inside(planes, landmark.position_m):
                raise ValueError(
                    f"landmark {landmark.landmark_id} must lie at least {margin:g} m inside the zone"
                )
        for corridor in patterns.corridors:
            if not all(inside(planes, vertex) for vertex in corridor.path_m):
                raise ValueError(
                    f"corridor {corridor.corridor_id} must lie at least {margin:g} m inside the zone"
                )
        sweep = patterns.perimeter_sweep
        if sweep is not None:
            if sweep.inset_m.min < margin:
                raise ValueError(
                    f"perimeter_sweep inset_m.min must not be below the edge margin {margin:g} m"
                )
            deepest = inset_half_planes(self.zone.polygon_m, sweep.inset_m.max + ROUNDING_M)
            if len(clip(self.zone.polygon_m, deepest)) < 3:
                raise ValueError(
                    f"perimeter_sweep inset_m.max {sweep.inset_m.max:g} m leaves no perimeter"
                )

    def flight_digest(self) -> str:
        """Hash of what shapes a route: polygon, UAVs, caps and route settings.

        Notes and scene verification are excluded, so recording a check does not make
        already compiled routes stale.
        """

        return sha256_digest(self.model_copy(update={"note": None, "scenario_verification": None}))


class ZoneCatalog:
    def __init__(self, zones: dict[str, CatalogZone], digest: str) -> None:
        self.zones = zones
        self.digest = digest
        """SHA-256 over the catalog files, recorded in run manifests."""

    @classmethod
    def load(cls, directory: Path) -> "ZoneCatalog":
        zones: dict[str, CatalogZone] = {}
        digest = hashlib.sha256()
        for path in sorted(directory.glob("*.json")):
            content = path.read_bytes()
            digest.update(path.name.encode() + b"\0" + content)
            entry = CatalogZone.model_validate_json(content)
            zone_id = entry.zone.zone_id
            if path.stem != zone_id:
                raise ValueError(f"{path.name}: file name must be {zone_id}.json")
            zones[zone_id] = entry
        if not zones:
            raise ValueError(f"no zones in {directory}")
        return cls(zones, "sha256:" + digest.hexdigest())
