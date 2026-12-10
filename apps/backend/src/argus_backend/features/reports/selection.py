"""Report source, location and window choices of a run profile (Reports owns their validation).

A selection names a reviewed monitor config (``config/monitors/<monitor_id>.json``) and may
narrow it: a subset of its sources, a subset of its watched zones and a shorter look-back.
It can never widen what the monitor allows. Resolution pins the monitor file by SHA-256.
"""

from pathlib import Path
from typing import Annotated, Any

from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.reports.monitor import Monitor, SourceId
from argus_backend.infrastructure.rejections import ReferenceProblem
from argus_backend.infrastructure.settings import repository_relative as _relative
from argus_contracts.common import ZoneId
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MonitorId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]


class ReportSelection(BaseModel):
    """The controlled report source and its filters, as saved in a run profile."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    monitor_id: MonitorId
    """A monitor config in the monitors directory, by file stem (e.g. ``demo``)."""
    sources: Annotated[tuple[SourceId, ...], Field(min_length=1)] | None = None
    """Accepted sources; a subset of the monitor's. Omitted: all of them."""
    zone_ids: Annotated[tuple[ZoneId, ...], Field(min_length=1)] | None = None
    """Watched locations; a subset of the monitor's zones. Omitted: all of them."""
    max_age_s: Annotated[float, Field(gt=0, le=7 * 24 * 3600)] | None = None
    """Look-back window; at most the monitor's. Omitted: the monitor's."""

    @field_validator("sources", "zone_ids")
    @classmethod
    def _unique(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if values is not None and len(set(values)) != len(values):
            raise ValueError("entries must be unique")
        return tuple(sorted(values)) if values is not None else None


def resolve_report_selection(
    selection: ReportSelection, monitors_dir: Path, zones: ZoneCatalog, *, prefix: str = "reports"
) -> tuple[dict[str, Any] | None, list[ReferenceProblem]]:
    """The effective, pinned report settings, or every reason they do not resolve."""

    path = monitors_dir / f"{selection.monitor_id}.json"
    if not path.is_file():
        return None, [
            ReferenceProblem(
                f"{prefix}.monitor_id",
                "missing",
                f"no report monitor {selection.monitor_id!r} in {_relative(monitors_dir)}",
            )
        ]
    try:
        monitor = Monitor.load(path, zones)
    except (OSError, ValueError, ValidationError) as error:
        first = str(error).splitlines()[0][:200]
        return None, [
            ReferenceProblem(
                f"{prefix}.monitor_id", "invalid", f"monitor {selection.monitor_id}: {first}"
            )
        ]
    config = monitor.config
    problems = []
    for source in sorted(set(selection.sources or ()) - set(config.sources)):
        problems.append(
            ReferenceProblem(
                f"{prefix}.sources",
                "unsupported",
                f"source {source!r} is not allowed by monitor {selection.monitor_id} "
                f"({', '.join(config.sources)})",
            )
        )
    for zone_id in sorted(set(selection.zone_ids or ()) - set(config.zone_ids)):
        problems.append(
            ReferenceProblem(
                f"{prefix}.zone_ids",
                "unsupported" if zone_id in zones.zones else "missing",
                f"zone {zone_id!r} is not watched by monitor {selection.monitor_id} "
                f"({', '.join(config.zone_ids)})"
                if zone_id in zones.zones
                else f"zone {zone_id!r} is not in the zone catalog",
            )
        )
    if selection.max_age_s is not None and selection.max_age_s > config.max_age_s:
        problems.append(
            ReferenceProblem(
                f"{prefix}.max_age_s",
                "unsupported",
                f"{selection.max_age_s:g} s exceeds monitor {selection.monitor_id}'s "
                f"{config.max_age_s:g} s window",
            )
        )
    if problems:
        return None, problems
    return {
        "monitor_id": selection.monitor_id,
        "monitor_path": _relative(path),
        "monitor_sha256": monitor.digest,
        "feed_path": _relative(config.resolved_feed()),
        "poll_interval_s": config.poll_interval_s,
        "future_tolerance_s": config.future_tolerance_s,
        "sources": list(selection.sources or config.sources),
        "zone_ids": list(selection.zone_ids or config.zone_ids),
        "max_age_s": selection.max_age_s or config.max_age_s,
    }, []
