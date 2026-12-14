"""The run profile choices this installation offers, with the reason for each unavailable one.

The Run setup dashboard (M2-UI01, #98) fills its dropdowns from this catalog only. Each
choice is judged by the same resolution a save, an import or a run start uses (Fleet's
registry, the scene configs, the report monitors, the SLAM catalog), so the catalog and the
validation cannot disagree. "No SLAM" (#190) is always offered, first: it is the default for
new profiles. Unavailable choices are listed with their reason and are never
selectable; listing them grants nothing, and a profile naming one is still refused.
"""

import json
from pathlib import Path
from typing import Annotated, Any

from argus_backend.features.fleet.registry import list_uavs
from argus_backend.features.reports.monitor import Monitor
from argus_backend.features.runs.profile_schema import MAX_UAV_IDS, RunMode
from argus_backend.features.runs.resolution import MAX_PARTICIPANTS, SUPPORTED_MODES
from argus_backend.features.runs.scenarios import VARIANTS, ScenarioSelection, resolve_scenario
from argus_backend.features.runs.slam_catalog import (
    PIPELINE_LABELS,
    UNOFFERED_PIPELINES,
    SlamConfiguration,
    resolve_slam,
)
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession
from argus_backend.infrastructure.rejections import ReferenceProblem
from argus_contracts import Principal, RejectionResult, Scope
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError

router = APIRouter(prefix="/api/v1/run-profiles", tags=["run profiles"])
ProfileManager = Annotated[Principal, Depends(require_scope(Scope.RUN_MANAGE))]
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403)
}

WINDOW_STEPS_S = (300.0, 900.0, 1800.0, 3600.0, 3 * 3600.0, 6 * 3600.0, 12 * 3600.0, 86400.0)
"""Shorter report look-back windows offered beside a monitor's own (a profile may narrow it)."""
MODE_REASONS = {RunMode.REPLAY: "replay runs are not available yet; they are M5 (ADR 0023)"}
NO_SLAM_PIPELINE = "none"
"""The SLAM choice that selects no SLAM (#190): a profile saves it as ``"slam": null``."""
NO_SLAM_LABEL = "No SLAM"
FLEET_CAPACITY_REASON = (
    "configured runs support {max} UAV in this milestone (M2); validated UAV subsets are M4 (#119)"
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Choice(_Model):
    available: bool
    reason: str | None = None
    """Why the choice cannot be selected; null when it can."""


class ModeChoice(Choice):
    mode: str


class FleetSizeChoice(Choice):
    count: int


class UavChoice(Choice):
    uav_id: str
    model: str
    namespace: str


class VariantChoice(Choice):
    variant: str


class SceneChoice(Choice):
    scene_id: str
    split: str | None
    variants: list[VariantChoice]


class MonitorChoice(Choice):
    monitor_id: str
    sources: list[str]
    """The monitor's sources; a profile may select a subset."""
    zone_ids: list[str]
    """The monitor's watched zones; a profile may select a subset."""
    max_age_s: float | None
    """The monitor's look-back window; a profile may only shorten it."""
    window_options_s: list[float]
    """Shorter windows a profile may select instead of the monitor's own."""


class SlamChoice(Choice):
    configuration_id: str | None
    """Null for "No SLAM" (pipeline ``none``, saved as ``"slam": null``) and for a pipeline
    that has no selectable configuration at all."""
    pipeline: str
    label: str
    admission: str | None


class RunProfileCatalog(_Model):
    max_participants: int
    modes: list[ModeChoice]
    fleet_sizes: list[FleetSizeChoice]
    """How many UAVs a run may have; sizes beyond this milestone's are listed unavailable."""
    uavs: list[UavChoice]
    """Registered UAVs in service. Live readiness is checked at launch verification."""
    scenes: list[SceneChoice]
    monitors: list[MonitorChoice]
    slam: list[SlamChoice]


def _reason(problems: list[ReferenceProblem]) -> str:
    return "; ".join(problem.detail for problem in problems)


def _stems(directory: Path) -> list[str]:
    return sorted(path.stem for path in directory.glob("*.json")) if directory.is_dir() else []


def _scenes(scenes_dir: Path) -> list[SceneChoice]:
    choices = []
    for stem in _stems(scenes_dir):
        try:
            selection = ScenarioSelection(scene_id=stem)
        except ValidationError:
            continue  # not a scene ID: never a choice
        if not _is_scene_config(scenes_dir / f"{stem}.json"):
            continue  # a sibling file (e.g. the shared assets list), not a scene
        resolved, problems = resolve_scenario(selection, scenes_dir)
        split = resolved["split"] if resolved else _split(scenes_dir / f"{stem}.json")
        choices.append(
            SceneChoice(
                scene_id=stem,
                split=split,
                available=resolved is not None,
                reason=_reason(problems) or None,
                variants=[
                    VariantChoice(
                        variant=variant,
                        available=resolved is not None,
                        reason=None if resolved is not None else "the scene is not available",
                    )
                    for variant in VARIANTS
                ],
            )
        )
    return choices


def _is_scene_config(path: Path) -> bool:
    """Whether the file claims to be a scene config; a broken one is listed with its reason."""

    try:
        content = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return True
    return not isinstance(content, dict) or "scene_id" in content


def _split(path: Path) -> str | None:
    """The split a scene config declares, for the record beside its reason."""

    try:
        split = json.loads(path.read_bytes()).get("split")
    except (OSError, ValueError, AttributeError):
        return None
    return split if isinstance(split, str) else None


def _monitors(monitors_dir: Path, zones: Any) -> list[MonitorChoice]:
    choices = []
    for stem in _stems(monitors_dir):
        try:
            monitor = Monitor.load(monitors_dir / f"{stem}.json", zones)
        except (OSError, ValueError, ValidationError) as error:
            choices.append(
                MonitorChoice(
                    monitor_id=stem,
                    available=False,
                    reason=f"monitor {stem}: {str(error).splitlines()[0][:200]}",
                    sources=[],
                    zone_ids=[],
                    max_age_s=None,
                    window_options_s=[],
                )
            )
            continue
        config = monitor.config
        choices.append(
            MonitorChoice(
                monitor_id=stem,
                available=True,
                sources=list(config.sources),
                zone_ids=list(config.zone_ids),
                max_age_s=config.max_age_s,
                window_options_s=[step for step in WINDOW_STEPS_S if step < config.max_age_s],
            )
        )
    return choices


def _slam(catalog_dir: Path) -> list[SlamChoice]:
    choices = [
        SlamChoice(
            configuration_id=None,
            pipeline=NO_SLAM_PIPELINE,
            label=NO_SLAM_LABEL,
            admission=None,
            available=True,
        )
    ]
    for stem in _stems(catalog_dir):
        try:
            entry = SlamConfiguration.model_validate_json(
                (catalog_dir / f"{stem}.json").read_bytes()
            )
            pipeline, admission = entry.pipeline, entry.admission.status
        except (OSError, ValidationError):
            pipeline, admission = "unknown", None
        _, problems = resolve_slam(stem, catalog_dir)
        choices.append(
            SlamChoice(
                configuration_id=stem,
                pipeline=pipeline,
                label=PIPELINE_LABELS.get(pipeline, pipeline),
                admission=admission,
                available=not problems,
                reason=_reason(problems) or None,
            )
        )
    offered = {choice.pipeline for choice in choices}
    for pipeline, reason in UNOFFERED_PIPELINES.items():
        if pipeline not in offered:
            choices.append(
                SlamChoice(
                    configuration_id=None,
                    pipeline=pipeline,
                    label=PIPELINE_LABELS.get(pipeline, pipeline),
                    admission=None,
                    available=False,
                    reason=reason,
                )
            )
    return choices


@router.get("/catalog", response_model=RunProfileCatalog, responses=REFUSALS)
def read_catalog(request: Request, session: DbSession, _: ProfileManager) -> RunProfileCatalog:
    """Every choice a run profile may name here, and why each unavailable one is unavailable."""

    state = request.app.state
    config = state.settings
    return RunProfileCatalog(
        max_participants=MAX_PARTICIPANTS,
        modes=[
            ModeChoice(
                mode=mode.value,
                available=mode in SUPPORTED_MODES,
                reason=None
                if mode in SUPPORTED_MODES
                else MODE_REASONS.get(mode, f"{mode.value} runs are not available"),
            )
            for mode in RunMode
        ],
        fleet_sizes=[
            FleetSizeChoice(
                count=count,
                available=count <= MAX_PARTICIPANTS,
                reason=None
                if count <= MAX_PARTICIPANTS
                else FLEET_CAPACITY_REASON.format(max=MAX_PARTICIPANTS),
            )
            for count in range(1, MAX_UAV_IDS + 1)
        ],
        uavs=[
            UavChoice(uav_id=uav.uav_id, model=uav.model, namespace=uav.namespace, available=True)
            for uav in list_uavs(session)
        ],
        scenes=_scenes(config.scenes_dir),
        monitors=_monitors(config.monitors_dir, state.zones),
        slam=_slam(config.slam_configs_dir),
    )
