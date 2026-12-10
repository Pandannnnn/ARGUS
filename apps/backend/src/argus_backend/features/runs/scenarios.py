"""Flood scenario choices of a run profile, resolved against the versioned scene configs.

A scenario is a generated flood scene (``simulation/scenes/<scene_id>.json``, M2-FLD01) and
one of its paired variants. Only development scenes are run-profile choices: the sealed
evaluation layout belongs to the locked experiment profiles of M5 and is never offered here.
Resolution reads only the scene config, pinned by SHA-256; it never reads generated worlds.
"""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any

from argus_backend.infrastructure.rejections import ReferenceProblem
from argus_backend.infrastructure.settings import repository_relative as _relative
from pydantic import BaseModel, ConfigDict, Field

VARIANTS = ("baseline", "low_texture", "overcast", "occluded")
"""The paired variants ``simulation/scripts/generate_flood_scene.py`` generates (a test keeps
the two lists equal)."""
SUPPORTED_SPLITS = ("development",)


class ScenarioSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scene_id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
    variant: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,32}$")] = "baseline"


def world_name(scene_id: str, variant: str) -> str:
    """The Gazebo world name the generator gives this scene and variant."""

    return f"{scene_id}_{variant}".replace("-", "_")


def resolve_scenario(
    selection: ScenarioSelection, scenes_dir: Path, *, prefix: str = "scenario"
) -> tuple[dict[str, Any] | None, list[ReferenceProblem]]:
    path = scenes_dir / f"{selection.scene_id}.json"
    if not path.is_file():
        return None, [
            ReferenceProblem(
                f"{prefix}.scene_id",
                "missing",
                f"no flood scene {selection.scene_id!r} in {_relative(scenes_dir)}",
            )
        ]
    content = path.read_bytes()
    try:
        config = json.loads(content)
    except ValueError:
        config = None
    if (
        not isinstance(config, dict)
        or config.get("schema_version") != 1
        or config.get("scene_id") != selection.scene_id
        or not isinstance(config.get("people"), dict)
    ):
        return None, [
            ReferenceProblem(
                f"{prefix}.scene_id",
                "invalid",
                f"{_relative(path)} is not a version-1 flood scene config for {selection.scene_id}",
            )
        ]
    problems = []
    if config.get("split") not in SUPPORTED_SPLITS:
        problems.append(
            ReferenceProblem(
                f"{prefix}.scene_id",
                "unsupported",
                f"{selection.scene_id} is in the {config.get('split')} split; run profiles offer "
                "development scenes only (sealed evaluation scenes are for M5 locked profiles)",
            )
        )
    if selection.variant not in VARIANTS:
        problems.append(
            ReferenceProblem(
                f"{prefix}.variant",
                "unsupported",
                f"variant {selection.variant!r} is not one of {', '.join(VARIANTS)}",
            )
        )
    if problems:
        return None, problems
    return {
        "kind": "flood_scene",
        "scene_id": selection.scene_id,
        "variant": selection.variant,
        "split": config["split"],
        "seed": config.get("seed"),
        "world_name": world_name(selection.scene_id, selection.variant),
        "config_path": _relative(path),
        "config_sha256": "sha256:" + hashlib.sha256(content).hexdigest(),
    }, []
