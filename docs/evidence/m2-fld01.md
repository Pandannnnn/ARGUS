# M2-FLD01 evidence: the controlled static flood scenes

Issue: [#83](https://github.com/Pandannnnn/ARGUS/issues/83). The contract was grilled and approved in the owner session on 2026-11-25 ([comment](https://github.com/Pandannnnn/ARGUS/issues/83#issuecomment-7166808326)). Recorded on 2026-11-26 on the M2 reference machine ([M2-RES01](m2-res01.md)). Generated worlds, answer keys and rendered images stay in the git-ignored `data/`.

## What was built

- **`simulation/scenes/`**:
  - `assets.json`: pinned Gazebo Fuel people;
  - two development layouts (`flood-dev-a`, `flood-dev-b`) and one sealed evaluation layout (`flood-eval-a`), each with its own seed.
- **`simulation/scripts/generate_flood_scene.py`** writes, per variant:
  - the world;
  - a zone-catalog entry with `min_safe_altitude_m`;
  - a manifest with hashes;
  - and, **separately**, the evaluator-only `targets.json`.
- **`simulation/scripts/inspect_flood_scene.sh`** renders aerial views of every variant on the GPU.
- **Missions:** `CatalogZone.min_safe_altitude_m` refuses a zone whose route flies below the scene's minimum safe altitude. It is part of the route's flight digest.
- **`sitl_executor.sh`:** `ARGUS_GZ_WORLDS_DIR` loads a generated world.
- **`simulation/tests/test_flood_scene.py`:**
  - the same config reproduces byte-identical worlds and answer keys;
  - the answer key is never next to the world;
  - paired variants keep the layout and change only their factor;
  - every generated zone flies above the tallest object and is accepted by the backend;
  - development and evaluation layouts differ;
  - online code never references the answer key.

## Settled decisions, and one change

| Decision (grill) | As built |
|---|---|
| A new generator; `argus_flood` stays the M1 demo world | ✅ |
| Solid structures, visual-only water | ✅ Buildings, trees, awnings and people have collision. The water is opaque and visual only. |
| A minimum safe altitude per scene, enforced by Missions | ✅ See below. Survey height and spacing come in #86. |
| Pinned, licensed Fuel people, not committed | ✅ OpenRobotics *Standing person* v3, *Male visitor* v2, *Casual female* v4 and *Rescue Randy Sitting* v8 (CC0); *VisitorKidSit* v2 (CC BY 4.0, attribution recorded) |
| 2 development layouts with paired variants, plus 1 sealed evaluation layout | ✅ Variants: `baseline`, `low_texture`, `occluded`, and `overcast` instead of haze (below) |
| Answer key in an evaluator-only folder, CI-guarded, never given to runs | ✅ `data/evaluation/scenes/…/targets.json` |
| About 50 × 50 m search areas | ✅ |

**The visibility variant changed from haze to overcast (owner decision, 2026-11-26).** Gazebo Harmonic's OGRE2 renderer has no fog. Three attempts failed:
1. The Fuel *Fog Generator* particle model drew each particle with a dark square background.
2. A custom particle emitter using its texture showed the same artifact.
3. Faint see-through layers did not render at all, and also broke the then semi-transparent water.

The owner chose **overcast / low light**: a dim (0.45), grey sun, higher ambient light and no hard shadows. It lowers contrast evenly and is fully deterministic. The limitation is that real haze thickens with distance and this does not. From a drone at about 10–12 m that difference is small, and a true haze variant can be added through the same generator if a later Gazebo gains fog.

## Scenes

| Scene | Split | Minimum safe altitude | Driven by |
|---|---|---|---|
| `flood-dev-a` | development | **12.0 m**, the same for every variant | the tallest object of any variant: an `occluded` awning at 8.96 m (a person on the school roof reaches 8.5 m), plus 3 m |
| `flood-dev-b` | development | 9.7 m | the school roof (6.7 m) plus 3 m |
| `flood-eval-a` | evaluation (sealed) | 9.8 m | an `occluded` awning (6.78 m) plus 3 m; generated and checked by tests only, not rendered or inspected |

**Safe route assumptions:**
- A route in a generated scene must use that scene's generated zone, which starts with the route at the minimum safe altitude.
- The M1 demo zone (5 m, ±8 m) is **not** safe here: people on house roofs reach about 6.5 m.
- The minimum safe altitude is computed once per layout, as the maximum over its variants, so every paired variant gets the identical zone and flies at the same altitude.
- Takeoff and landing use the dry 6 m pad at the origin. The generator keeps every object at least 5.5 m from its centre.
- #86 picks the survey height within the zone's caps (minimum safe altitude up to +12 m) and the track spacing.

**Target visibility assumptions:**
- People stand or sit on roofs above the water. Every target's `z` is the top surface of its roof slab.
- In the world, people are named neutrally (`person_00`…). Only the evaluator-only answer key maps those names to target IDs.
- In `occluded`, half of them sit under an awning 2.2 m above the roof, which covers about half of the person from above.
- With #86's starting camera (640 px, 90° horizontal field of view, tilted 45° down), a 1.8 m person about 15 m away is roughly 35–40 px tall. This is an estimate for #86 and #87 to check, not a measurement.
- Which physical point of a person counts as their location stays a pilot decision (`experiment-plan.md`).

## Verification

**Build-time asset fetching (owner-confirmed review decision, 2026-11-26):**
- `docker/simulation.Dockerfile` runs `docker/cache-scene-assets.py` against the versioned asset list and preserves the cache outside source/data mounts. A failed download or a missing pinned model fails the build.
- Controlled regression checks cover failed downloads, missing model files, unpinned versions, undeclared nested dependencies, geometry preservation and preparation provenance.
- The first offline load exposed an upstream, unpinned SubT `Artifact Proximity Detector` include in Rescue Randy Sitting v8. Cache preparation removes only that include, as declared in `assets.json`, and records the source URI, original/prepared SDF hashes and removed include in `argus-source.json`. Person visual/collision geometry stays intact. Unknown nested model dependencies fail preparation.
- Native verification: downloaded all five pinned people into an initially empty isolated cache with Fuel 9.1.1, then prepared it. Gazebo Harmonic loaded `flood-dev-a` baseline and completed two server iterations in a fresh network namespace with only loopback enabled (`unshare -Urn`); it had no access to Fuel. This is a development-world load, not a render or flight. The host Fuel CLI logged duplicate protobuf-descriptor warnings but returned success; the prepared offline world initialized successfully.
- Docker verification after the owner enabled Docker Desktop (29.6.2, Linux/amd64): the same asset `ENV`/`COPY`/`RUN` steps from the simulator Dockerfile built successfully on the existing verified simulator image `sha256:8ace2c2c381199d1b23d8ec8768be3a80ace51729f92be26fb05195a9038ee9f`. The resulting asset-check image was `sha256:3978ca195e2ec164c43c258d634c69dcd9919128e1fe1e1b0318e7aaf563b27d`.
- A fresh container from that image, with `--network none`, empty read-only mounts over `/workspace` and `/data`, and only the development world mounted separately, initialized `flood-dev-a` baseline and completed two Gazebo server iterations. There were no Gazebo errors or model downloads. The baked `/opt/argus-fuel` cache remained usable despite both mounts. This verifies the new container asset layer and offline model resolution; it is not a flight or new rendering acceptance.
- The first full cold rebuild of the complete simulator Dockerfile failed earlier, in the unchanged toolchain installation: Ubuntu returned HTTP 404 for the `1.2.11-1ubuntu0.5` ALSA packages. Its result is separate from the successful asset-layer build. Subsequent full-build results are recorded in [PR #129](https://github.com/Pandannnnn/ARGUS/pull/129).


**Rendered aerial views** (`inspect_flood_scene.sh`, `flood-dev-a`, NVIDIA RTX 3050 through D3D12, two views per variant):
- `baseline`: varied walls and roofs with windows and doors, trees, the red school, the dry pad, and people visible on several roofs;
- `low_texture`: uniform grey buildings and trees, no windows or doors;
- `overcast`: dim and flat, with no shadows; people still present at lower contrast;
- `occluded`: tan awnings partly covering half of the people.

Two Gazebo quirks found while rendering:
- Only the first saving camera in a world starts, so the script renders one view per world.
- The water was made opaque, because its transparency also hid the ground behind other transparent objects.

**PX4 in a generated world** (`ARGUS_GZ_WORLDS_DIR=data/scenes/flood-dev-a/baseline PX4_GZ_WORLD=flood_dev_a_baseline sitl_executor.sh console`, run `fld01-spawn`):
- Gazebo loaded the generated world.
- The x500 spawned on the pad at (0.00, 0.01, 0.01) m, PX4 reported *Ready for takeoff*, and ARGUS showed uav-1 available with fresh telemetry.

No flight was flown in a generated scene. Flights need #86's survey height and the generated zone wired into the stack (#97).

**Checks:** `bash scripts/check`:
- Ruff;
- backend tests including the new minimum-safe-altitude test;
- the 15 new flood-scene tests;
- API drift;
- dashboard checks.

These tests are controlled checks; the renders and the PX4 start above are the real evidence.

## Limits

- Synthetic rendering does not reproduce real flood reflections, people or aerial detector behaviour.
- `overcast` is not haze.
- The simulator image fetches the five pinned Fuel models at build time into `/opt/argus-fuel`; `GZ_FUEL_CACHE_PATH` selects that cache in every fresh container. Source and data mounts cannot hide it. Native runs should prefetch with `docker/cache-scene-assets.py` and export its project-specific `GZ_FUEL_CACHE_PATH` before going offline.
- `flood-eval-a` must stay unrendered and uninspected until the formal trials.
