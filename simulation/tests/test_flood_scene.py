"""M2-FLD01 (#83): the flood-scene generator and evaluator isolation."""

import importlib.util
import json
from pathlib import Path

import pytest
from argus_backend.features.missions.zones import CatalogZone

ROOT = Path(__file__).resolve().parents[2]
SCENES = ROOT / "simulation" / "scenes"


def load_generator():
    spec = importlib.util.spec_from_file_location(
        "generate_flood_scene", ROOT / "simulation" / "scripts" / "generate_flood_scene.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = load_generator()
CONFIGS = sorted(p for p in SCENES.glob("*.json") if p.name != "assets.json")


def generate(tmp_path: Path, config: Path, variant: str, run: str = "a") -> tuple[Path, Path, dict]:
    out, truth = tmp_path / run / "scenes", tmp_path / run / "evaluation"
    manifest = gen.generate(config, variant, out, truth, None)
    return out / manifest["scene_id"] / variant, truth / manifest["scene_id"] / variant, manifest


def files(directory: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(directory)): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def test_configs_are_versioned_and_split():
    splits = {json.loads(p.read_text())["split"] for p in CONFIGS}
    assert splits == {"development", "evaluation"}
    assets = json.loads((SCENES / "assets.json").read_text())
    for asset in assets["people"].values():
        assert asset["uri"].rsplit("/", 1)[1].isdigit(), "Fuel assets are pinned by version"
        assert asset["license"] in {"CC0-1.0", "CC-BY-4.0"}
        assert asset["license"] == "CC0-1.0" or asset.get("attribution")


@pytest.mark.parametrize("variant", gen.VARIANTS)
def test_the_same_config_reproduces_the_same_scene(tmp_path, variant):
    world_a, truth_a, _ = generate(tmp_path, CONFIGS[0], variant, "a")
    world_b, truth_b, _ = generate(tmp_path, CONFIGS[0], variant, "b")
    assert files(world_a) == files(world_b)
    assert files(truth_a) == files(truth_b)


def test_the_answer_key_lives_apart_from_the_world(tmp_path):
    world, truth, manifest = generate(tmp_path, CONFIGS[0], "baseline")
    assert (truth / "targets.json").is_file()
    assert not list(world.rglob("targets.json"))
    targets = json.loads((truth / "targets.json").read_text())
    assert targets["evaluator_only"] and len(targets["targets"]) == manifest["people"]
    assert "targets" not in manifest  # the manifest carries hashes, not poses


def test_variants_change_only_what_they_name(tmp_path):
    base = generate(tmp_path, CONFIGS[0], "baseline")[0]
    world = lambda d: next(d.glob("*.sdf")).read_text()  # noqa: E731
    low = world(generate(tmp_path, CONFIGS[0], "low_texture")[0])
    overcast = world(generate(tmp_path, CONFIGS[0], "overcast")[0])
    occluded = world(generate(tmp_path, CONFIGS[0], "occluded")[0])
    assert "window_0" in world(base) and "window_0" not in low
    assert "<intensity>0.45</intensity>" in overcast and "<shadows>false</shadows>" in overcast
    assert "<intensity>1.0</intensity>" in world(base) and "<shadows>true</shadows>" in world(base)
    assert "awning_person_00" in occluded and "awning_" not in world(base)
    truths = {
        v: json.loads(
            (tmp_path / "a" / "evaluation" / CONFIGS[0].stem / v / "targets.json").read_text()
        )
        for v in gen.VARIANTS
    }
    positions = {v: [t["position_m"] for t in truths[v]["targets"]] for v in gen.VARIANTS}
    assert all(p == positions["baseline"] for p in positions.values()), (
        "paired variants keep the layout"
    )


@pytest.mark.parametrize("config", CONFIGS, ids=lambda p: p.stem)
def test_the_zone_flies_above_every_object_and_the_backend_accepts_it(tmp_path, config):
    world, _, manifest = generate(tmp_path, config, "occluded")
    zone = CatalogZone.model_validate_json(
        (world / "zones" / f"{manifest['scene_id']}.json").read_text()
    )
    scene = json.loads(config.read_text())
    assets = json.loads((SCENES / "assets.json").read_text())
    layout = gen.layout(scene, assets)
    tallest = gen.heights_in_area(scene, assets, layout, "occluded")
    assert zone.min_safe_altitude_m == pytest.approx(
        tallest + scene["safe_altitude_margin_m"], abs=0.05
    )
    assert zone.route.altitude_m >= zone.min_safe_altitude_m
    assert all(person.z > 0 for person in layout.people), "people stand on roofs above the water"


def test_development_and_evaluation_layouts_differ():
    assets = json.loads((SCENES / "assets.json").read_text())
    layouts = {p.stem: gen.layout(json.loads(p.read_text()), assets) for p in CONFIGS}
    signatures = {
        name: tuple((round(p.x, 2), round(p.y, 2)) for p in lay.people)
        for name, lay in layouts.items()
    }
    assert len(set(signatures.values())) == len(signatures)


ONLINE = [
    "apps/backend/src",
    "apps/dashboard/src",
    "runtime/ros2_ws/src",
    "packages/contracts/src",
    # The person detector (#87) and its config: online perception never reads the answer key.
    "packages/detection/src",
    "config/detection",
    # The common stereo-depth procedure (#88) and its config: depth never reads it either.
    "packages/depth/src",
    "config/depth",
    # The VLM screening/live worker (#93) and its configs and prompts.
    "packages/vlm/src",
    "config/vlm",
    "config/openclaw",
    # The ros_gz_bridge configs are the only path from Gazebo state into ROS, and the Docker
    # launchers start the online stack: neither may bridge or read ground truth.
    "simulation/configs",
    "docker",
    "compose.yaml",
]
FORBIDDEN = (
    "evaluation/scenes",
    "targets.json",
    "evaluator_only",
    # The sealed true path of a recording (M2-EVL01, #100): only its scorer reads it.
    "evaluation/truth",
    "true-path",
    # Gazebo's ground-truth entity pose topics would hand online code every person's pose.
    "/pose/info",
    "dynamic_pose",
    "pose_static",
)
SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".json",
    ".json5",
    ".md",
    ".yaml",
    ".yml",
    ".cpp",
    ".hpp",
    ".sh",
    ".xml",
    ".Dockerfile",
}


def test_online_code_never_references_the_answer_key():
    """ADR 0008/0012: only the evaluator may read target ground truth."""

    offenders = []
    for root in ONLINE:
        start = ROOT / root
        for path in [start] if start.is_file() else start.rglob("*"):
            if not path.is_file() or path.suffix not in SUFFIXES:
                continue
            text = path.read_text(errors="ignore")
            offenders += [f"{path.relative_to(ROOT)}: {word}" for word in FORBIDDEN if word in text]
    assert not offenders, offenders


def test_every_variant_of_a_layout_flies_the_same_zone(tmp_path):
    """Paired variants differ only in their named factor, never in flight altitude."""

    for config in CONFIGS:
        zones = {
            v: (generate(tmp_path, config, v)[0] / "zones" / f"{config.stem}.json").read_bytes()
            for v in gen.VARIANTS
        }
        assert len(set(zones.values())) == 1, f"{config.stem}: zones differ across variants"


def test_people_stand_on_the_roof_top(tmp_path):
    scene = json.loads(CONFIGS[0].read_text())
    assets = json.loads((SCENES / "assets.json").read_text())
    layout = gen.layout(scene, assets)
    roofs = {b.name: b.height + gen.ROOF_THICKNESS_M for b in layout.buildings}
    _, truth, _ = generate(tmp_path, CONFIGS[0], "baseline")
    for target in json.loads((truth / "targets.json").read_text())["targets"]:
        assert target["position_m"]["up_m"] == pytest.approx(roofs[target["on"]], abs=1e-3)


def test_the_world_carries_no_answer_key_labels(tmp_path):
    for variant in gen.VARIANTS:
        world, truth, _ = generate(tmp_path, CONFIGS[0], variant)
        sdf = next(world.glob("*.sdf")).read_text()
        assert "target_" not in sdf, f"{variant}: target IDs leak into the world"
        targets = json.loads((truth / "targets.json").read_text())["targets"]
        assert all(f"<name>{t['model_name']}</name>" in sdf for t in targets)


@pytest.mark.parametrize("config", CONFIGS, ids=lambda p: p.stem)
def test_every_generated_survey_pattern_compiles_with_its_defaults(tmp_path, config):
    """MIS-PAT01 (#126): each pattern fits the generated zone above its minimum safe altitude."""

    from argus_backend.features.missions.lifecycle import build_envelope
    from argus_backend.features.missions.routes import compile_route
    from argus_backend.features.missions.schemas import MissionSpec
    from argus_backend.features.missions.zones import ZoneCatalog

    world, _, manifest = generate(tmp_path, config, "baseline")
    catalog = ZoneCatalog.load(world / "zones")
    zone = catalog.zones[manifest["scene_id"]]
    caps = zone.caps.model_dump()
    surveys = [None, {"pattern": "perimeter_sweep"}]
    surveys += [
        {"pattern": pattern, "landmark_id": landmark.landmark_id}
        for landmark in zone.survey_patterns.landmarks
        for pattern in ("expanding_square", "sector_search")
    ]
    surveys += [
        {"pattern": "corridor_scan", "corridor_id": c.corridor_id}
        for c in zone.survey_patterns.corridors
    ]
    for survey in surveys:
        spec = MissionSpec(
            objective="check",
            zone_id=zone.zone.zone_id,
            uav_ids=zone.uav_ids,
            task_classes=("zone_survey",),
            limits=caps,
            survey=survey,
        )
        route = compile_route(build_envelope(spec, catalog), zone)
        assert all(w.position.up_m >= zone.min_safe_altitude_m for w in route.waypoints)


def test_survey_landmarks_come_from_structure_never_from_people():
    """A pattern's start point must not leak the answer key (MIS-PAT01 risk)."""

    assets = json.loads((SCENES / "assets.json").read_text())
    for config in CONFIGS:
        scene = json.loads(config.read_text())
        layout = gen.layout(scene, assets)
        patterns = gen.survey_patterns(layout)
        for person in layout.people:  # moving every person changes nothing
            person.x, person.y = person.x + 3.0, person.y - 2.0
        assert gen.survey_patterns(layout) == patterns
        school = next(b for b in layout.buildings if b.kind == "school")
        assert [m["position_m"] for m in patterns["landmarks"]] == [
            [0, 0],
            [round(school.x, 3), round(school.y, 3)],
        ]
