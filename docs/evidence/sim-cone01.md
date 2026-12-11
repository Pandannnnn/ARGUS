# SIM-CONE01 evidence: vision cones that reach the ground at flight altitude

Issue: [#161](https://github.com/Pandannnnn/ARGUS/issues/161). Requested directly by the owner on 2026-12-11 ("make the vision cones longer").

**Status: controlled checks pass; the owner's visual check in the Gazebo view is pending** (*Visual check*).

## What changed

- `simulation/rigs/stereo-v1.json`: `vision_cones.length_m` 3.0 → 20.0. The generator rewrote `simulation/models/x500_stereo/meshes/frustum.obj`; the shape, colour and GUI-only visibility layer are unchanged ([M2-CAM01](m2-cam01.md#vision-cones)).
- **The rig hash changed:** `calibration.json`'s `rig_sha256` is the hash of the whole rig file, cone length included, so it changed too. The cameras, IMU, calibration values and bridge config did not. The owner accepted this.
- **The ORB-SLAM3 configuration was re-pinned, as version 2.** `config/slam/orbslam3-stereo-inertial-v1.json` pins the rig and calibration files by hash, so run setup refused it until they were updated (the full check failed 37 backend tests).
  - The rendered ORB-SLAM3 settings differ only in their header comment, which names the calibration hash, so `runtime.settings_sha256` changed too: `b68bc06f…4966` → `dd19ee80…f5c1`. Every ORB-SLAM3 value is the same.
  - The configuration keeps its ID and its #91 admission, because no SLAM input changed. Its `version` is now **2** (review, AFK decision on #161): `config/slam/README.md` asks for a new version when a pinned file changes, and run snapshots record the version with the hashes, so earlier version-1 runs (3 m cone files) stay distinguishable. A running adapter now has to report the new calibration and settings hashes, which it does when started from this tree.
  - The config README says a changed pinned file usually means a new version or ID. That was skipped here because no SLAM value changed; it was the recommended option, taken while the owner was away.
  - Earlier evidence records that quote the old hashes (M2-CFG02, M2-OBS02, M2-UI01) stay as recorded.
- **Geometry.** The cameras look 45° down. Each frustum's rays run from 8.1° below the horizon (top centre) to 81.9° below (bottom centre).
  - **At 12 m**, the M2 person-search altitude, the centre ray meets the ground about 17 m from the camera (12 m ahead). Everything below the centre ray reaches the ground. The top of the frustum ends in mid-air, about 8.5 m up.
  - **At 5 m**, the scripted route's altitude, the centre ray meets the ground about 7 m from the camera. Only the top edge stays above the ground, ending about 25 m ahead and 1.5 m up.
  - Gazebo hides the part of a cone below the ground.

## Checks

- `uv run --frozen pytest -q simulation/tests/test_stereo_rig.py`: 12 passed. The committed model, calibration, mesh and bridge config match the rig file, and the cones stay on the layer the cameras exclude.
- Regenerating with `python3 simulation/scripts/generate_stereo_rig.py` leaves the tree clean.
- `bash scripts/check` at `22add2b`: passed (Ruff, 1,245 Python tests, dashboard lint, tests and build). The first run, before the ORB-SLAM3 re-pin, failed 37 backend tests and errored in 8.

These are controlled checks. Only the visual check below shows the cones in a live run.

## Visual check (machine tab)

A scripted flight (`happy`) of the stereo drone over PX4's empty world, at 5 m, viewed in the Gazebo GUI. It needs no OpenClaw or dashboard. Run it from the branch's worktree until #161 merges, then from the repository root.

> **Load warning.** The Gazebo GUI is the largest single load on this laptop: about one core and 2 GB ([M2-RES01](m2-res01.md)). A GUI view during a live flight once caused a PX4 failsafe. Run nothing else heavy at the same time: no other SITL stack, VLM, ORB-SLAM3 or second GUI. A failsafe in this run does not invalidate the cone check, but record it. This flight is not flight evidence for anything else.

**Pane 1: the stack**, under the heavy lock. It starts PX4, Gazebo and the executor, flies the demo route and tears everything down. It refuses to start while any `gz sim` process runs, an old Gazebo window included, so close those first.

```bash
cd /home/pandan/ARGUS-worktrees/161-longer-vision-cones   # after the merge: cd /home/pandan/ARGUS
flock /home/pandan/.local/share/argus-watch/heavy.lock env ARGUS_VEHICLE=x500_stereo \
  ARGUS_ROS_INSTALL=/home/pandan/ARGUS/runtime/ros2_ws/install ARGUS_EXECUTOR_TIMEOUT_S=900 \
  bash simulation/scripts/sitl_executor.sh happy
```

**Pane 2: the 3D view.** Start it as soon as pane 1 prints `[exe01] waiting for PX4 telemetry`, so it is open before takeoff. The run's `gz_env.sh` puts `simulation/models` on the resource path, so the GUI finds the cone mesh.

```bash
cd /home/pandan/ARGUS-worktrees/161-longer-vision-cones   # the same folder as pane 1
R=$(ls -td data/runs/exe01-happy-* | head -1)
source simulation/scripts/gz_harmonic_env.sh && source simulation/scripts/gpu_render_env.sh \
  && source "$R/px4-rootfs/gz_env.sh" \
  && GZ_IP=127.0.0.1 gz sim -g --render-engine-gui "$ARGUS_GZ_RENDER_PLUGIN"
```

**Pane 3: keep the camera on the drone, from the side**, once the Gazebo window shows the drone. The model is `x500_stereo_0`, not `x500_0`.

```bash
source simulation/scripts/gz_harmonic_env.sh >/dev/null 2>&1; for i in 1 2 3 4; do GZ_IP=127.0.0.1 gz topic -t /gui/track -m gz.msgs.CameraTrack -p 'track_mode: FOLLOW_LOOK_AT, follow_target: {name: "x500_stereo_0"}, track_target: {name: "x500_stereo_0"}, follow_offset: {x: -6, y: -14, z: 6}, follow_pgain: 0.2, track_pgain: 0.2' >/dev/null 2>&1; sleep 0.7; done
```

**What to look for:**
- **Before takeoff:** two translucent cyan frustums, almost on top of each other (the cameras are 25 cm apart), from the front of the drone, forward and 45° down. Landed, they go straight into the ground.
- **In flight at 5 m:**
  - each cone runs into the ground a few metres ahead of the drone, and the ground cuts it off;
  - its top edge stretches about 25 m forward and ends just above the ground;
  - no cone ends in mid-air close to the drone, as the 3 m cones did.
- **Not visible in the camera images.** The rig test covers this; nothing to check by eye.

**Afterwards:**
- Close the Gazebo window once pane 1 prints `[exe01] RESULT`.
- Tell the implementation tab whether the cones looked right and whether pane 1 reported a failsafe.
- Delete the run folder; nothing needs it: `rm -rf "$R"`.

## Owner result

Pending.
