"""Reviewed zone catalog: known search zones with allowed UAVs and hard limit caps."""

import hashlib
from pathlib import Path
from typing import Annotated, Literal, Self

from argus_contracts import OperatingLimits, UavId, Zone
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


class CatalogZone(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    zone: Zone
    uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1)]
    caps: ZoneCaps
    note: str | None = None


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
