"""Reviewed zone catalog: known search zones with allowed UAVs, hard limit caps, route
settings and, once checked against a simulated scene, its verification evidence."""

import hashlib
from pathlib import Path
from typing import Annotated, Literal, Self

from argus_backend.features.missions.geometry import is_convex
from argus_contracts import OperatingLimits, RoutePattern, UavId, Zone
from argus_contracts.common import sha256_digest
from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    """How the route generator flies this zone. Reviewed with the zone; never requested."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pattern: RoutePattern
    altitude_m: Annotated[float, Field(gt=0, le=120)]
    cruise_speed_m_s: Annotated[float, Field(gt=0, le=20)]
    track_spacing_m: Annotated[float, Field(gt=0, le=100)]
    """Distance between neighbouring passes."""
    edge_margin_m: Annotated[float, Field(ge=0, le=100)]
    """Minimum distance from every waypoint and leg to the zone boundary."""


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
    min_safe_altitude_m: Annotated[float, Field(gt=0, le=120)] | None = None
    """Tallest object in the search area plus a margin, from a generated scene (M2-FLD01).

    When set, the route must fly at or above it; the catalog refuses a zone that does not.
    """
    note: str | None = None

    @model_validator(mode="after")
    def _route_fits(self) -> Self:
        if self.route.pattern is RoutePattern.LAWNMOWER and not is_convex(self.zone.polygon_m):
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
        return self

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
