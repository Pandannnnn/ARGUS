"""Monitor configuration: which feed to poll, how often, and which reports are eligible.

M1 loads it from a reviewed JSON file (``ARGUS_REPORT_MONITOR``). M2 Run setup (ADR 0023)
fills the same model from the operator's choices; the poller does not change.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.infrastructure.settings import REPOSITORY_ROOT
from argus_contracts.common import ZoneId
from pydantic import BaseModel, ConfigDict, Field, field_validator

SourceId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]


class MonitorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    feed_path: Path
    """JSON-lines feed; a relative path is anchored at the repository root."""
    poll_interval_s: Annotated[float, Field(gt=0, le=3600)] = 5.0
    sources: Annotated[tuple[SourceId, ...], Field(min_length=1)]
    """Allowed source IDs; anything else is rejected as ``source_not_allowed``."""
    zone_ids: Annotated[tuple[ZoneId, ...], Field(min_length=1)]
    """Watched catalog zones; another catalog zone is ``zone_not_monitored``."""
    max_age_s: Annotated[float, Field(gt=0, le=7 * 24 * 3600)] = 6 * 3600.0
    """Rolling look-back: older reports are ``outside_window``."""
    future_tolerance_s: Annotated[float, Field(ge=0, le=3600)] = 60.0
    """Reports further ahead than this are not yet eligible and are re-checked later."""
    note: Annotated[str, Field(max_length=500)] | None = None

    @field_validator("sources", "zone_ids")
    @classmethod
    def _unique(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("entries must be unique")
        return tuple(sorted(values))

    def resolved_feed(self) -> Path:
        return self.feed_path if self.feed_path.is_absolute() else REPOSITORY_ROOT / self.feed_path


@dataclass(frozen=True)
class Monitor:
    config: MonitorConfig
    path: Path
    digest: str
    """SHA-256 of the monitor file, recorded in the run manifest."""

    @classmethod
    def load(cls, path: Path, zones: ZoneCatalog) -> "Monitor":
        """Load and validate; an unknown watched zone stops startup."""

        content = path.read_bytes()
        config = MonitorConfig.model_validate_json(content)
        unknown = sorted(set(config.zone_ids) - set(zones.zones))
        if unknown:
            raise ValueError(f"{path.name}: watched zones not in the catalog: {', '.join(unknown)}")
        return cls(config, path, "sha256:" + hashlib.sha256(content).hexdigest())

    def manifest(self) -> dict[str, str]:
        return {
            "path": str(self.path),
            "sha256": self.digest,
            "feed_path": str(self.config.resolved_feed()),
        }
