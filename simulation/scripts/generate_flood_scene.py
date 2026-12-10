#!/usr/bin/env python3
"""M2-FLD01 (#83): generate a controlled static flood scene from a versioned config.

    python3 simulation/scripts/generate_flood_scene.py simulation/scenes/flood-dev-a.json \
        [--variant baseline|low_texture|overcast|occluded|all] [--out data/scenes] \
        [--truth-out data/evaluation/scenes] [--inspect]

For each variant it writes, under <out>/<scene>/<variant>/:
  <world>.sdf   the Gazebo world (the file name is the world name, as PX4 requires);
  zones/<zone>.json   a zone-catalog entry with the scene's minimum safe altitude;
  manifest.json   config, asset pins and output hashes, and **no** target poses;
and the evaluator-only answer key to <truth-out>/<scene>/<variant>/targets.json, never next to
the world. Online code must not read the answer key (a CI test enforces this).

The layout is a pure function of the config and its seed, so the same config always produces
the same files. Variants: baseline, low_texture (plain surfaces), overcast (low light and low
contrast; Gazebo Harmonic's OGRE2 has no fog, so this replaces haze) and occluded (awnings).

Buildings, trees and people are solid (collision); the flood water is a visual surface only.
--inspect VIEW adds one aerial camera (oblique_south or steep_north) that saves PNGs, for rendering and inspecting
aerial viewpoints with `gz sim -s --headless-rendering`.
"""

import argparse
import hashlib
import json
import math
import os
import random
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GENERATOR_VERSION = 2
"""2: the zone entry carries survey patterns (MIS-PAT01, #126)."""
ROOF_THICKNESS_M = 0.2
"""Roof slabs sit on top of the walls; people stand on the slab's top surface."""
VARIANTS = ("baseline", "low_texture", "overcast", "occluded")

# PX4 v1.17.0 server.config systems. A world that lists any plugin replaces the server config,
# so every generated world lists them all, and only the camera render engine is added explicitly.
SYSTEMS = [
    ("gz-sim-physics-system", "gz::sim::systems::Physics"),
    ("gz-sim-user-commands-system", "gz::sim::systems::UserCommands"),
    ("gz-sim-scene-broadcaster-system", "gz::sim::systems::SceneBroadcaster"),
    ("gz-sim-contact-system", "gz::sim::systems::Contact"),
    ("gz-sim-imu-system", "gz::sim::systems::Imu"),
    ("gz-sim-air-pressure-system", "gz::sim::systems::AirPressure"),
    ("gz-sim-air-speed-system", "gz::sim::systems::AirSpeed"),
    ("gz-sim-apply-link-wrench-system", "gz::sim::systems::ApplyLinkWrench"),
    ("gz-sim-navsat-system", "gz::sim::systems::NavSat"),
    ("gz-sim-magnetometer-system", "gz::sim::systems::Magnetometer"),
    ("libOpticalFlowSystem.so", "custom::OpticalFlowSystem"),
    ("libGstCameraSystem.so", "custom::GstCameraSystem"),
]

WATER = (0.22, 0.34, 0.42, 1.0)
PAD = (0.55, 0.55, 0.52, 1.0)
WALLS = [
    (0.74, 0.70, 0.62),
    (0.80, 0.76, 0.66),
    (0.62, 0.66, 0.70),
    (0.70, 0.58, 0.52),
    (0.85, 0.82, 0.72),
]
ROOFS = [(0.42, 0.40, 0.38), (0.55, 0.16, 0.12), (0.30, 0.34, 0.40), (0.48, 0.44, 0.30)]
FLAT = (0.62, 0.62, 0.62)
GLASS = (0.15, 0.20, 0.28)
TREE = (0.18, 0.40, 0.15)
TRUNK = (0.35, 0.22, 0.10)


@dataclass
class Box:
    name: str
    x: float
    y: float
    sx: float
    sy: float
    height: float
    yaw: float = 0.0
    kind: str = "house"
    color: tuple = (0.7, 0.7, 0.7)
    roof_color: tuple = (0.4, 0.4, 0.4)

    def footprint_radius(self) -> float:
        return math.hypot(self.sx, self.sy) / 2


@dataclass
class Tree:
    name: str
    x: float
    y: float
    height: float
    canopy_r: float


@dataclass
class Person:
    target_id: str
    model_name: str
    """Neutral Gazebo model name: the world must not carry answer-key labels."""
    asset: str
    x: float
    y: float
    z: float
    yaw: float
    on: str
    occluded: bool = False


@dataclass
class Layout:
    buildings: list[Box] = field(default_factory=list)
    trees: list[Tree] = field(default_factory=list)
    people: list[Person] = field(default_factory=list)
    awnings: list[Box] = field(default_factory=list)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def overlaps(x: float, y: float, r: float, placed: list[tuple[float, float, float]]) -> bool:
    return any(math.hypot(x - px, y - py) < r + pr + 1.5 for px, py, pr in placed)


def layout(config: dict, assets: dict) -> Layout:
    """The variant-independent layout: a pure function of the config and its seed."""

    rng = random.Random(config["seed"])
    half = config["search_area_m"] / 2
    pad = config["origin_pad_m"]
    out = Layout()
    placed: list[tuple[float, float, float]] = [(0.0, 0.0, pad / 2 + 1.0)]
    school = config["school"]
    side = rng.choice((-1, 1))
    sx, sy = school["footprint_m"]
    out.buildings.append(
        Box(
            "school",
            side * (half - sx / 2 - 3),
            rng.uniform(-half / 3, half / 3),
            sx,
            sy,
            school["height_m"],
            yaw=math.pi / 2,
            kind="school",
        )
    )
    placed.append((out.buildings[0].x, out.buildings[0].y, out.buildings[0].footprint_radius()))
    houses = config["houses"]
    attempts = 0
    while len(out.buildings) < houses["count"] + 1 and attempts < 2000:
        attempts += 1
        w = rng.uniform(*houses["footprint_m"])
        d = rng.uniform(*houses["footprint_m"])
        r = math.hypot(w, d) / 2
        x = rng.uniform(-half + r + 1, half - r - 1)
        y = rng.uniform(-half + r + 1, half - r - 1)
        if overlaps(x, y, r, placed):
            continue
        out.buildings.append(
            Box(
                f"house_{len(out.buildings):02d}",
                x,
                y,
                w,
                d,
                rng.uniform(*houses["roof_m"]),
                yaw=rng.choice((0.0, math.pi / 2)) + rng.uniform(-0.15, 0.15),
                color=rng.choice(WALLS),
                roof_color=rng.choice(ROOFS),
            )
        )
        placed.append((x, y, r))
    trees = config["trees"]
    attempts = 0
    while len(out.trees) < trees["count"] and attempts < 2000:
        attempts += 1
        h = rng.uniform(*trees["height_m"])
        cr = h * 0.3
        x = rng.uniform(-half + cr, half - cr)
        y = rng.uniform(-half + cr, half - cr)
        if overlaps(x, y, cr, placed):
            continue
        out.trees.append(Tree(f"tree_{len(out.trees):02d}", x, y, h, cr))
        placed.append((x, y, cr))
    roofs = [b for b in out.buildings]
    rng.shuffle(roofs)
    names = config["people"]["assets"]
    for i in range(config["people"]["count"]):
        building = roofs[i % len(roofs)]
        inset = 1.0
        lx = rng.uniform(-building.sx / 2 + inset, building.sx / 2 - inset)
        ly = rng.uniform(-building.sy / 2 + inset, building.sy / 2 - inset)
        c, s = math.cos(building.yaw), math.sin(building.yaw)
        out.people.append(
            Person(
                f"target_{i:02d}",
                f"person_{i:02d}",
                names[i % len(names)],
                building.x + c * lx - s * ly,
                building.y + s * lx + c * ly,
                building.height + ROOF_THICKNESS_M,  # on the roof's top surface
                rng.uniform(-math.pi, math.pi),
                on=building.name,
                occluded=(i % 2 == 0),
            )
        )
    for person in out.people:
        if person.occluded:
            # An awning 2.2 m above the roof covering about half of the person from above.
            out.awnings.append(
                Box(
                    f"awning_{person.model_name}",
                    person.x + 0.35,
                    person.y,
                    1.2,
                    1.6,
                    0.06,
                    kind="awning",
                    color=(0.55, 0.45, 0.30),
                )
            )
    return out


def mat(rgb: tuple, alpha: float = 1.0) -> str:
    r, g, b = rgb[:3]
    t = "" if alpha >= 1 else f"<transparency>{1 - alpha:.2f}</transparency>"
    return (
        f"<material><ambient>{r} {g} {b} {alpha}</ambient><diffuse>{r} {g} {b} {alpha}</diffuse>"
        f"<specular>0.1 0.1 0.1 1</specular></material>{t}"
    )


def box_link(
    name: str,
    x: float,
    y: float,
    z: float,
    sx: float,
    sy: float,
    sz: float,
    rgb: tuple,
    collide: bool = True,
    alpha: float = 1.0,
) -> str:
    pose = f"<pose>{x:.3f} {y:.3f} {z:.3f} 0 0 0</pose>"
    geom = f"<geometry><box><size>{sx:.3f} {sy:.3f} {sz:.3f}</size></box></geometry>"
    visual = f'<visual name="{name}">{pose}{geom}{mat(rgb, alpha)}</visual>'
    return visual + (f'<collision name="{name}_col">{pose}{geom}</collision>' if collide else "")


def model(name: str, x: float, y: float, yaw: float, inner: str) -> str:
    return (
        f'<model name="{name}"><static>true</static><pose>{x:.3f} {y:.3f} 0 0 0 {yaw:.4f}</pose>'
        f'<link name="link">{inner}</link></model>'
    )


def building_sdf(b: Box, low_texture: bool) -> str:
    wall = FLAT if low_texture else b.color
    roof = FLAT if low_texture else (b.roof_color if b.kind != "school" else (0.55, 0.16, 0.12))
    parts = [
        box_link("walls", 0, 0, b.height / 2, b.sx, b.sy, b.height, wall),
        box_link(
            "roof",
            0,
            0,
            b.height + ROOF_THICKNESS_M / 2,
            b.sx + 0.3,
            b.sy + 0.3,
            ROOF_THICKNESS_M,
            roof,
        ),
    ]
    if not low_texture:  # windows and doors give corners and texture for visual tracking
        for i, wx in enumerate((-b.sx / 4, b.sx / 4)):
            parts.append(
                box_link(
                    f"window_{i}",
                    wx,
                    -b.sy / 2 - 0.02,
                    b.height * 0.6,
                    0.9,
                    0.04,
                    0.8,
                    GLASS,
                    collide=False,
                )
            )
        parts.append(
            box_link(
                "door", 0, -b.sy / 2 - 0.02, 1.0, 0.9, 0.04, 2.0, (0.35, 0.2, 0.1), collide=False
            )
        )
    return model(b.name, b.x, b.y, b.yaw, "".join(parts))


def tree_sdf(t: Tree, low_texture: bool) -> str:
    trunk_h = t.height - t.canopy_r
    color = FLAT if low_texture else TREE
    inner = (
        f'<visual name="trunk"><pose>0 0 {trunk_h / 2:.3f} 0 0 0</pose><geometry><cylinder><radius>0.18</radius>'
        f"<length>{trunk_h:.3f}</length></cylinder></geometry>{mat(TRUNK)}</visual>"
        f'<collision name="trunk_col"><pose>0 0 {trunk_h / 2:.3f} 0 0 0</pose><geometry><cylinder><radius>0.18</radius>'
        f"<length>{trunk_h:.3f}</length></cylinder></geometry></collision>"
        f'<visual name="canopy"><pose>0 0 {trunk_h:.3f} 0 0 0</pose><geometry><sphere><radius>{t.canopy_r:.3f}</radius>'
        f"</sphere></geometry>{mat(color)}</visual>"
        f'<collision name="canopy_col"><pose>0 0 {trunk_h:.3f} 0 0 0</pose><geometry><sphere><radius>{t.canopy_r:.3f}'
        f"</radius></sphere></geometry></collision>"
    )
    return model(t.name, t.x, t.y, 0.0, inner)


def water_sdf(level: float, pad: float) -> str:
    h = level
    far = 60.0
    parts = [
        box_link(
            "north",
            0,
            (far + pad / 2) / 2,
            h / 2,
            2 * far,
            far - pad / 2,
            h,
            WATER,
            collide=False,
            alpha=WATER[3],
        ),
        box_link(
            "south",
            0,
            -(far + pad / 2) / 2,
            h / 2,
            2 * far,
            far - pad / 2,
            h,
            WATER,
            collide=False,
            alpha=WATER[3],
        ),
        box_link(
            "east",
            (far + pad / 2) / 2,
            0,
            h / 2,
            far - pad / 2,
            pad,
            h,
            WATER,
            collide=False,
            alpha=WATER[3],
        ),
        box_link(
            "west",
            -(far + pad / 2) / 2,
            0,
            h / 2,
            far - pad / 2,
            pad,
            h,
            WATER,
            collide=False,
            alpha=WATER[3],
        ),
    ]
    pad_slab = box_link("slab", 0, 0, 0.02, pad - 0.4, pad - 0.4, 0.04, PAD, collide=False)
    return model("flood_water", 0, 0, 0, "".join(parts)) + model("staging_pad", 0, 0, 0, pad_slab)


def person_sdf(p: Person, assets: dict) -> str:
    uri = assets["people"][p.asset]["uri"]
    return (
        f"<include><name>{p.model_name}</name><uri>{uri}</uri><static>true</static>"
        f"<pose>{p.x:.3f} {p.y:.3f} {p.z:.3f} 0 0 {p.yaw:.4f}</pose></include>"
    )


LIGHTING = {
    # (ambient, sun intensity, sun diffuse, sun specular, background, shadows)
    "clear": (0.40, 1.0, 0.904, 0.271, (0.62, 0.66, 0.70), True),
    # Overcast / low light (owner decision, #83): no fog exists in Gazebo Harmonic's OGRE2, so the
    # visibility variant lowers contrast evenly with a dim, grey sun, more ambient light and no
    # hard shadows. Unlike haze, it does not thicken with distance.
    "overcast": (0.55, 0.45, 0.50, 0.05, (0.50, 0.52, 0.55), False),
}


INSPECTION_VIEWS = ("oblique_south", "steep_north")


def inspection_camera(config: dict, out_dir: Path, view: str) -> str:
    """One saving camera per world: Gazebo Harmonic only started the first of two."""

    half = config["search_area_m"] / 2
    views = {
        "oblique_south": (0, -half - 20, 30, 0, 0.6, math.pi / 2),
        "steep_north": (0, half + 12, 50, 0, 1.0, -math.pi / 2),
    }
    sdf = []
    for name, (x, y, z, r, p, yaw) in ((view, views[view]),):
        sdf.append(
            f'<model name="inspect_{name}"><static>true</static><pose>{x} {y} {z} {r} {p:.4f} {yaw:.4f}</pose>'
            f'<link name="link"><sensor name="cam_{name}" type="camera"><update_rate>1</update_rate><camera>'
            f"<horizontal_fov>1.2</horizontal_fov><image><width>1280</width><height>960</height></image>"
            f'<clip><near>0.5</near><far>400</far></clip><save enabled="true"><path>{out_dir / "inspect" / name}</path></save>'
            f"</camera><always_on>1</always_on></sensor></link></model>"
        )
    return "".join(sdf)


def world_sdf(
    world: str,
    config: dict,
    assets: dict,
    lay: Layout,
    variant: str,
    inspect: tuple[Path, str] | None,
) -> str:
    low = variant == "low_texture"
    render = os.environ.get("ARGUS_GZ_RENDER_PLUGIN", "ogre2")
    systems = "".join(f'<plugin filename="{f}" name="{n}"></plugin>' for f, n in SYSTEMS)
    # Camera rendering needs the Harmonic OGRE2 plugin named explicitly (see gpu_render_env.sh).
    systems += (
        '<plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors">'
        f"<render_engine>{render}</render_engine></plugin>"
    )
    body = [water_sdf(config["water_level_m"], config["origin_pad_m"])]
    body += [building_sdf(b, low) for b in lay.buildings]
    body += [tree_sdf(t, low) for t in lay.trees]
    body += [person_sdf(p, assets) for p in lay.people]
    if variant == "occluded":
        body += [
            model(
                a.name,
                a.x,
                a.y,
                0.0,
                box_link("slab", 0, 0, a_z(lay, a), a.sx, a.sy, a.height, a.color),
            )
            for a in lay.awnings
        ]
    if inspect is not None:
        body.append(inspection_camera(config, *inspect))
    ambient, intensity, diffuse, specular, background, shadows = LIGHTING[
        "overcast" if variant == "overcast" else "clear"
    ]
    bg = " ".join(f"{c}" for c in background)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Generated by simulation/scripts/generate_flood_scene.py (M2-FLD01, #83). Do not edit. -->
<sdf version="1.9">
  <world name="{world}">
    <physics type="ode"><max_step_size>0.004</max_step_size><real_time_factor>1.0</real_time_factor><real_time_update_rate>250</real_time_update_rate></physics>
    {systems}
    <gravity>0 0 -9.8</gravity>
    <magnetic_field>6e-06 2.3e-05 -4.2e-05</magnetic_field>
    <atmosphere type="adiabatic"/>
    <scene><grid>false</grid><ambient>{ambient} {ambient} {ambient} 1</ambient><background>{bg} 1</background><shadows>{str(shadows).lower()}</shadows></scene>
    <model name="ground_plane"><static>true</static><link name="link">
      <collision name="collision"><geometry><plane><normal>0 0 1</normal><size>1 1</size></plane></geometry></collision>
      <visual name="visual"><geometry><plane><normal>0 0 1</normal><size>500 500</size></plane></geometry>{mat((0.36, 0.31, 0.24))}</visual>
    </link></model>
    <light name="sunUTC" type="directional"><pose>0 0 500 0 0 0</pose><cast_shadows>{str(shadows).lower()}</cast_shadows><intensity>{intensity}</intensity>
      <direction>0.001 0.625 -0.78</direction><diffuse>{diffuse} {diffuse} {diffuse} 1</diffuse><specular>{specular} {specular} {specular} 1</specular>
      <attenuation><range>2000</range><linear>0</linear><constant>1</constant><quadratic>0</quadratic></attenuation></light>
    <spherical_coordinates><surface_model>EARTH_WGS84</surface_model><world_frame_orientation>ENU</world_frame_orientation>
      <latitude_deg>47.397971057728974</latitude_deg><longitude_deg>8.546163739800146</longitude_deg><elevation>0</elevation></spherical_coordinates>
    {"".join(body)}
  </world>
</sdf>
"""


def a_z(lay: Layout, awning: Box) -> float:
    person = next(p for p in lay.people if f"awning_{p.model_name}" == awning.name)
    return person.z + 2.2


def heights_in_area(config: dict, assets: dict, lay: Layout, variant: str) -> float:
    """Tallest object top inside the search area (people stand on roofs)."""

    half = config["search_area_m"] / 2
    inside = lambda x, y, r: abs(x) - r < half and abs(y) - r < half  # noqa: E731
    tops = [
        b.height + ROOF_THICKNESS_M for b in lay.buildings if inside(b.x, b.y, b.footprint_radius())
    ]
    tops += [t.height for t in lay.trees if inside(t.x, t.y, t.canopy_r)]
    tops += [
        p.z + assets["people"][p.asset]["height_m"] for p in lay.people if inside(p.x, p.y, 0.5)
    ]
    if variant == "occluded":
        tops += [a_z(lay, a) + a.height for a in lay.awnings]
    return max(tops)


def layout_min_safe_altitude(config: dict, assets: dict, lay: Layout) -> float:
    """One minimum safe altitude per layout: the tallest object of any variant plus the margin.

    Every variant gets the same zone, so paired variants differ only in their named factor
    (not also in flight altitude, which would change image scale and SLAM geometry).
    """

    tallest = max(heights_in_area(config, assets, lay, variant) for variant in VARIANTS)
    return round(tallest + config["safe_altitude_margin_m"], 1)


def survey_patterns(lay: Layout) -> dict:
    """Landmarks, a corridor and bounds for the survey patterns of MIS-PAT01 (#126).

    Only structure a report could name is used: the launch pad and the school. People (the
    answer key) never place a landmark, so a pattern's start point cannot leak them.
    """

    school = next(b for b in lay.buildings if b.kind == "school")
    centre = [round(school.x, 3), round(school.y, 3)]
    return {
        "landmarks": [
            {"landmark_id": "launch-pad", "label": "Dry launch pad", "position_m": [0, 0]},
            {"landmark_id": "school", "label": "The school", "position_m": centre},
        ],
        "corridors": [
            {
                "corridor_id": "pad-to-school",
                "label": "Straight line from the launch pad to the school",
                "path_m": [[0, 0], centre],
            }
        ],
        "expanding_square": {
            "track_spacing_m": {"default": 4, "min": 2, "max": 8},
            "max_legs": {"default": 8, "min": 4, "max": 16},
        },
        "perimeter_sweep": {"inset_m": {"default": 4, "min": 2, "max": 15}},
        "sector_search": {"radius_m": {"default": 8, "min": 4, "max": 20}},
        "corridor_scan": {"width_m": {"default": 8, "min": 4, "max": 16}},
    }


def zone_entry(config: dict, min_safe: float, lay: Layout) -> dict:
    half = config["search_area_m"] / 2
    caps_max = round(min(min_safe + 12, 120), 1)
    return {
        "schema_version": 1,
        "zone": {
            "zone_id": config["scene_id"],
            "frame_id": "mission_enu",
            "polygon_m": [[-half, -half], [half, -half], [half, half], [-half, half]],
        },
        "uav_ids": ["uav-1"],
        "caps": {
            "min_altitude_m": min_safe,
            "max_altitude_m": caps_max,
            "max_speed_m_s": 3,
            "max_duration_sim_s": 900,
        },
        "route": {
            "pattern": "lawnmower",
            "altitude_m": min_safe,
            "cruise_speed_m_s": 2,
            "track_spacing_m": 4,
            "edge_margin_m": 2,
        },
        "survey_patterns": survey_patterns(lay),
        "min_safe_altitude_m": min_safe,
        "scenario_verification": {
            "scene": f"generated flood scene {config['scene_id']} (M2-FLD01)",
            "evidence": "docs/evidence/m2-fld01.md",
        },
        "note": (
            "Generated by generate_flood_scene.py. Route altitude is the scene's minimum safe "
            "altitude until M2-CAM01 (#86) sets the survey height; track spacing likewise."
        ),
    }


def targets(config: dict, assets: dict, lay: Layout, variant: str) -> dict:
    return {
        "schema_version": 1,
        "scene_id": config["scene_id"],
        "variant": variant,
        "evaluator_only": True,
        "note": "Answer key: online modules must never read this file (M2-FLD01, ADR 0008/0012).",
        "targets": [
            {
                "target_id": p.target_id,
                "model_name": p.model_name,
                "asset": p.asset,
                "on": p.on,
                "position_m": {
                    "frame_id": "mission_enu",
                    "east_m": round(p.x, 3),
                    "north_m": round(p.y, 3),
                    "up_m": round(p.z, 3),
                },
                "yaw_rad": round(p.yaw, 4),
                "height_m": assets["people"][p.asset]["height_m"],
                "occluded_from_above": variant == "occluded" and p.occluded,
            }
            for p in lay.people
        ],
    }


def generate(
    config_path: Path, variant: str, out_root: Path, truth_root: Path, inspect: str | None
) -> dict:
    config = load_json(config_path)
    assets = load_json(ROOT / "simulation" / "scenes" / "assets.json")
    lay = layout(config, assets)
    scene = config["scene_id"]
    world = f"{scene}_{variant}".replace("-", "_")
    out = out_root / scene / variant
    (out / "zones").mkdir(parents=True, exist_ok=True)
    min_safe = layout_min_safe_altitude(config, assets, lay)
    sdf = world_sdf(world, config, assets, lay, variant, (out, inspect) if inspect else None)
    (out / f"{world}.sdf").write_text(sdf, encoding="utf-8")
    zone = json.dumps(zone_entry(config, min_safe, lay), indent=2) + "\n"
    (out / "zones" / f"{scene}.json").write_text(zone, encoding="utf-8")
    truth_dir = truth_root / scene / variant
    truth_dir.mkdir(parents=True, exist_ok=True)
    truth = json.dumps(targets(config, assets, lay, variant), indent=2) + "\n"
    (truth_dir / "targets.json").write_text(truth, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "generator_version": GENERATOR_VERSION,
        "scene_id": scene,
        "split": config["split"],
        "variant": variant,
        "world_name": world,
        "config_sha256": sha256_text(config_path.read_text(encoding="utf-8")),
        "assets_sha256": sha256_text(
            (ROOT / "simulation" / "scenes" / "assets.json").read_text(encoding="utf-8")
        ),
        "world_sha256": None if inspect else sha256_text(sdf),
        "zone_sha256": sha256_text(zone),
        "targets_sha256": sha256_text(truth),
        "min_safe_altitude_m": min_safe,
        "people": len(lay.people),
        "inspection_view": inspect,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("--variant", default="all", choices=(*VARIANTS, "all"))
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "scenes")
    parser.add_argument("--truth-out", type=Path, default=ROOT / "data" / "evaluation" / "scenes")
    parser.add_argument("--inspect", choices=INSPECTION_VIEWS, help="add one saving aerial camera")
    args = parser.parse_args()
    for variant in VARIANTS if args.variant == "all" else (args.variant,):
        manifest = generate(args.config, variant, args.out, args.truth_out, args.inspect)
        print(
            f"{manifest['scene_id']}/{variant}: world {manifest['world_name']}, "
            f"min safe altitude {manifest['min_safe_altitude_m']} m, {manifest['people']} people"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
