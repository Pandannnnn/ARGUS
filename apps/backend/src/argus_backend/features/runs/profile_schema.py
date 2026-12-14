"""Run profile settings and their portable JSON document (``argus-run-profile`` version 1).

A profile holds supported system choices only: the run mode, participating UAV identities,
a flood scenario, the controlled report source and filters, and either an admitted SLAM
configuration or no SLAM (#190), each by stable identity. Mission limits, approval and anything else are not
fields, so a document that carries them is refused (``extra="forbid"``), as is any value that
looks like a credential. A profile grants no flight authority and starts nothing.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from argus_backend.features.reports.selection import ReportSelection
from argus_backend.features.runs.redaction import redact
from argus_backend.features.runs.scenarios import ScenarioSelection
from argus_backend.features.runs.slam_catalog import ConfigurationId
from argus_contracts import Sha256Digest, UavId
from argus_contracts.common import sha256_digest
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

DOCUMENT_FORMAT = "argus-run-profile"
SCHEMA_VERSION = 1
MAX_UAV_IDS = 3
"""The largest fleet a profile document can name (M4's three UAVs); a milestone may allow fewer."""
ProfileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunMode(StrEnum):
    INTERACTIVE = "interactive"
    """Live simulation: decisions affect what the UAVs observe."""
    REPLAY = "replay"
    """Controlled replay of recorded evidence (M5; not selectable yet)."""


class SlamSelection(_Model):
    configuration_id: ConfigurationId
    """A configuration in the SLAM catalog; its files and hashes come from the catalog."""


class ProfileSettings(_Model):
    """The supported system choices of one profile (no mission limits, no approval)."""

    mode: RunMode = RunMode.INTERACTIVE
    uav_ids: Annotated[tuple[UavId, ...], Field(min_length=1, max_length=MAX_UAV_IDS)]
    """Participating UAV identities; the count follows from them (M2: exactly one)."""
    scenario: ScenarioSelection
    reports: ReportSelection
    slam: SlamSelection | None = None
    """The admitted SLAM configuration, or ``None`` for no SLAM (#190, ADR 0023 amended): the
    default for new profiles. A run without SLAM records its sightings unplaced
    (``no_position_source``); PX4 still flies with its own localization."""

    @field_validator("uav_ids")
    @classmethod
    def _unique(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("UAV identities must be unique")
        return tuple(sorted(values))

    def digest(self) -> str:
        return sha256_digest(self)


class ProfileOrigin(StrEnum):
    CREATED = "created"
    DUPLICATED = "duplicated"
    IMPORTED = "imported"


class ExportProvenance(_Model):
    """Where an exported document came from (informative; an import never reuses the ID)."""

    profile_id: UUID
    revision: Annotated[int, Field(ge=1)]
    settings_sha256: Sha256Digest
    exported_at: datetime


class ProfileDocument(_Model):
    """The versioned, credential-free JSON export of one profile."""

    format: Literal["argus-run-profile"]
    schema_version: Literal[1]
    name: ProfileName
    settings: ProfileSettings
    exported_from: ExportProvenance | None = None


def credential_paths(value: Any, path: str = "") -> list[str]:
    """Paths of values the run redaction would remove: a profile never carries credentials."""

    if isinstance(value, dict):
        found: list[str] = []
        for key, item in value.items():
            where = f"{path}.{key}" if path else str(key)
            if redact({key: ""}) != {key: ""}:  # a credential-named field
                found.append(where)
            else:
                found.extend(credential_paths(item, where))
        return found
    if isinstance(value, list | tuple):
        return [
            found
            for i, item in enumerate(value)
            for found in credential_paths(item, f"{path}[{i}]")
        ]
    return [path] if redact(value) != value else []
