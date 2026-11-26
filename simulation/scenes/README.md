# Generated flood scenes (M2-FLD01)

Versioned configurations for the controlled static flood scenes of [#83](https://github.com/Pandannnnn/ARGUS/issues/83). `simulation/scripts/generate_flood_scene.py` turns each into Gazebo worlds. The layout is a pure function of the config and its seed: the same config always produces byte-identical files.

| File | Purpose |
|---|---|
| `assets.json` | Pinned Gazebo Fuel people (OpenRobotics, CC0, plus one CC-BY 4.0 with attribution). Gazebo downloads them into its own cache (`~/.gz/fuel`) on first use; they are never committed. |
| `flood-dev-a.json`, `flood-dev-b.json` | development layouts, each about 50 × 50 m |
| `flood-eval-a.json` | the **sealed** evaluation layout. Do not render, inspect or tune against it before the formal trials. |

Each scene has a school, about 12 houses with flat roofs, 14 trees and 6 people standing or sitting on roofs. A dry launch pad sits at the origin, with flood water around it.
- **Solid:** buildings, trees and people have collision.
- **Visual only:** the water.
- **Paired variants:** one factor changes at a time, and the layout and people stay identical:
  - `baseline`;
  - `low_texture`: plain grey surfaces, no windows or doors;
  - `overcast`: low light and low contrast, with no hard shadows;
  - `occluded`: awnings 2.2 m above half of the people.

  `overcast` replaces the planned haze, because Gazebo Harmonic's OGRE2 renderer has no fog (owner decision; see the evidence).

## Generate

```bash
python3 simulation/scripts/generate_flood_scene.py simulation/scenes/flood-dev-a.json   # all variants
```

| Output (git-ignored) | Contents |
|---|---|
| `data/scenes/<scene>/<variant>/<world>.sdf` | the world; the file name is the world name, as PX4 requires |
| `data/scenes/<scene>/<variant>/zones/<scene>.json` | a zone-catalog entry whose `min_safe_altitude_m` is the tallest object in the search area of **any** variant of the layout (people on roofs included) plus 3 m, so all paired variants get the identical zone. Missions refuses any route below it. |
| `data/scenes/<scene>/<variant>/manifest.json` | config, asset and output hashes; no target poses |
| `data/evaluation/scenes/<scene>/<variant>/targets.json` | the **answer key**, for the evaluator only. It is never written next to the world, and the world names people neutrally (`person_00`…), so only the answer key maps them to target IDs. A CI test fails if online code (backend, dashboard, ROS runtime, contracts, OpenClaw config, the `ros_gz_bridge` configs and Docker launchers) references it or bridges Gazebo's ground-truth pose topics. |

## Inspect and fly

```bash
bash simulation/scripts/inspect_flood_scene.sh simulation/scenes/flood-dev-a.json   # renders aerial views on the GPU
ARGUS_GZ_WORLDS_DIR=data/scenes/flood-dev-a/baseline PX4_GZ_WORLD=flood_dev_a_baseline \
  bash simulation/scripts/sitl_executor.sh console
```

The inspection script writes `data/scenes-inspect/<scene>/<variant>-<view>.png` for two views: `oblique_south` and `steep_north`.

The demo zone's route (5 m, ±8 m) is **not** safe in these scenes, because people on house roofs reach about 6.5 m. Missions in a generated scene must use its generated zone. Survey height and track spacing are set in M2-CAM01 (#86).
