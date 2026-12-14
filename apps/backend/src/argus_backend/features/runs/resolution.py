"""Resolve a profile's choices against this installation's resources.

Each capability validates its own choice: Fleet's registry the UAV identities, Reports the
source/location/window, the scene configs the scenario and the SLAM catalog the pipeline.
Every unresolvable reference is reported by its settings path; nothing is substituted. A
profile with no SLAM (#190) skips the SLAM catalog: its resolved ``slam`` is ``None``.

Resolution is the same at save/import time and at configured run start. A registered UAV may
be offline: live readiness of the selected resources is checked at configured run start by
the launch-configuration slice (#97), not here.
"""

from dataclasses import dataclass
from typing import Any

from argus_backend.features.fleet.registry import list_uavs
from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.reports.selection import resolve_report_selection
from argus_backend.features.runs.profile_schema import ProfileSettings, RunMode
from argus_backend.features.runs.scenarios import resolve_scenario
from argus_backend.features.runs.slam_catalog import resolve_slam
from argus_backend.infrastructure.rejections import ReferenceProblem, RejectionError
from argus_backend.infrastructure.settings import Settings
from argus_contracts import RejectionReason
from sqlalchemy.orm import Session

MAX_PARTICIPANTS = 1
"""M2–M3 configured runs are single-UAV; M4 raises this after its subsets are validated."""
SUPPORTED_MODES = (RunMode.INTERACTIVE,)


@dataclass(frozen=True)
class Resolution:
    resolved: dict[str, Any] | None
    """The resolved system settings when every reference resolved; else ``None``."""
    problems: list[ReferenceProblem]


def resolve_settings(
    session: Session, settings: ProfileSettings, config: Settings, zones: ZoneCatalog
) -> Resolution:
    problems: list[ReferenceProblem] = []
    if settings.mode not in SUPPORTED_MODES:
        problems.append(
            ReferenceProblem(
                "mode", "unsupported", f"{settings.mode.value} runs are not available yet (M5)"
            )
        )

    if len(settings.uav_ids) > MAX_PARTICIPANTS:
        problems.append(
            ReferenceProblem(
                "uav_ids",
                "unsupported",
                f"{len(settings.uav_ids)} UAVs selected; configured runs support "
                f"{MAX_PARTICIPANTS} in this milestone",
            )
        )
    registered = {uav.uav_id: uav for uav in list_uavs(session)}
    participants = []
    for index, uav_id in enumerate(settings.uav_ids):
        uav = registered.get(uav_id)
        if uav is None:
            problems.append(
                ReferenceProblem(
                    f"uav_ids[{index}]", "missing", f"{uav_id} is not a registered UAV"
                )
            )
        else:
            participants.append(
                {"uav_id": uav.uav_id, "model": uav.model, "namespace": uav.namespace}
            )

    scenario, found = resolve_scenario(settings.scenario, config.scenes_dir)
    problems += found
    reports, found = resolve_report_selection(settings.reports, config.monitors_dir, zones)
    problems += found
    slam = None
    if settings.slam is not None:
        slam, found = resolve_slam(settings.slam.configuration_id, config.slam_configs_dir)
        problems += found

    if problems:
        return Resolution(None, problems)
    return Resolution(
        {
            "mode": settings.mode.value,
            "participants": participants,
            "scenario": scenario,
            "reports": reports,
            "slam": slam,
            "zone_catalog_sha256": zones.digest,
        },
        [],
    )


def refuse(problems: list[ReferenceProblem], what: str) -> RejectionError:
    """One refusal naming every unresolved reference (the detail is capped at 500 chars)."""

    detail = f"{what}: " + "; ".join(problem.describe() for problem in problems)
    if len(detail) > 500:
        detail = detail[:497] + "..."
    return RejectionError(422, RejectionReason.UNRESOLVED_REFERENCE, detail)
