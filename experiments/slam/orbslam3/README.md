# ORB-SLAM3 stereo-inertial feasibility spike (M3-ORB01, #90)

This folder is the M3-ORB01 spike: a pinned, headless ORB-SLAM3 build for ROS 2 Jazzy and a history probe. The probe runs the estimator on a replayed #89 recording and exports its live pose history in the terms of the [common SLAM interface](../../../docs/slam-interface.md). Since #91 (M2-SLM01) the probe is also the native side of the ARGUS adapter: it publishes the same export, in order, and `argus_slam.orbslam3` normalizes it (see *M2-SLM01 adapter* below). Evidence: [M3-ORB01](../../../docs/evidence/m3-orb01.md).

| Path | What it is |
|---|---|
| [`pins.json`](pins.json) | Upstream URL, commit and licence, vocabulary checksums, patch checksums, the patched tree hash and the platform versions |
| [`patches/`](patches) | The ARGUS patches to ORB-SLAM3, applied in order with `git am` (see below) |
| [`scripts/build.sh`](scripts/build.sh) | Clones the pinned commit under `~/argus-deps/orbslam3`, applies the patches, checks the tree hash, builds DBoW2, g2o and ORB-SLAM3 headless, then the probe |
| [`ros2_ws/src/argus_orbslam3_probe`](ros2_ws/src/argus_orbslam3_probe) | The ROS 2 node `history_probe` (C++17) |
| [`scripts/run_replay.sh`](scripts/run_replay.sh) | Starts the probe in replay domain 89, then `raw_replay.py replay --sink ros` at 1x |
| [`orb01.py`](orb01.py), [`argus_orb01/`](argus_orb01) | `settings` writes the ORB-SLAM3 YAML from the rig's `calibration.json`; `analyze` checks a probe run |
| [`scripts/run_adapter.sh`](scripts/run_adapter.sh) | #91: ORB-SLAM3 and the ARGUS adapter on a replayed recording (domain 89) or live beside SITL |
| [`slm01.py`](slm01.py), [`slm01_analysis.py`](slm01_analysis.py) | #91: wrapper hash, run analysis and the live pass marks |

Third-party sources, builds, the vocabulary and run outputs stay outside Git: `~/argus-deps/orbslam3/` and `data/slam/orb01/`.

## Licence

ORB-SLAM3 is GPL-3.0-or-later. The patches here are changes to it, and the probe includes its headers and links `libORB_SLAM3.so`, so [`patches/`](patches) and [`ros2_ws/src/argus_orbslam3_probe`](ros2_ws/src/argus_orbslam3_probe) are GPL-3.0-or-later, each with the GPL-3.0 text in its own `LICENSE`. The rest of this folder (the Python tools, scripts, tests, `pins.json` and this README) is MIT, as is the adapter `argus_slam.orbslam3`, which only reads the probe's ROS 2 stream. The bundled DBoW2 and g2o are BSD and Sophus is MIT. The owner decided this in #178 (license the repository): see [ADR 0029](../../../docs/adr/0029-repository-licensing.md) and [NOTICE](../../../NOTICE).

## Build and run

```bash
experiments/slam/orbslam3/scripts/build.sh                 # JOBS=3 by default, under nice
ARGUS_ORB01_OUT=$PWD/data/slam/orb01 \
  experiments/slam/orbslam3/scripts/run_replay.sh data/replay/rep05-dev-1 nominal-1
uv run --frozen python experiments/slam/orbslam3/orb01.py analyze \
  data/slam/orb01/nominal-1 --calibration data/replay/rep05-dev-1/calibration.json --sample-every 5
```

The probe's ROS parameters are passed after the run name, for example `-p reset_after_s:=29.0 -p reset_kind:=active_map` (an induced reset), or `-p snapshot_lock:=false -p export_period_ms:=5` (the diagnostic without the map lock). `ORB01_SET="KEY=VALUE ..."` overrides a tuning value of the settings. A calibration value cannot be overridden.

## Settings

`orb01.py settings` takes every camera and IMU value from the rig calibration unchanged:
- `Rectified` pinhole intrinsics and the 0.25 m baseline;
- `IMU.T_b_c1` = `T_imu_left`;
- the IMU noise densities and rates.

The values the calibration does not give are tuning values, listed with their reasons in `argus_orb01/settings.py` (`TUNING`):
- the bias random walks, which the rig does not model (zero bias) but ORB-SLAM3 needs as positive values;
- the ORB extractor defaults;
- `Stereo.ThDepth`;
- `IMU.fastInit: 1`. Without it, ORB-SLAM3 waits for a 0.5 m/s² change of mean acceleration between two consecutive frames before it starts. The smooth simulated flight gave none until landing.

## Patches (applied in order)

1. **Headless, portable build.** CMake options `ORBSLAM3_HEADLESS` (no Pangolin; the viewer is replaced by a stub that cannot be constructed), `ORBSLAM3_BUILD_EXAMPLES` and `ORBSLAM3_MARCH_NATIVE`. `-march=native` is off everywhere, including DBoW2 and g2o, because Eigen's alignment must match across the libraries and the probe.
2. **History-export ledger and the loop-correction lock.** `ArgusHistory.{h,cc}` is a process-wide, append-only ledger of native events. Each is recorded where ORB-SLAM3 finishes a change, while it still holds the lock that guards it:
   - local and inertial bundle adjustments, the IMU initialization stages and their full inertial BA;
   - map rotations (`scaled_rotation`) and keyframe culling;
   - loop correction, essential graph and global BA;
   - map merges, map creation, map clearing and map changes.

   One exception: keyframe culling (`KeyFrame::SetBadFlag`, called from `LocalMapping::KeyFrameCulling`) holds only the keyframe's own connection and feature mutexes, not `mMutexMapUpdate`. A history read under the map lock can therefore traverse, and list as culled, a keyframe whose `kf_culled` event comes after the batch's cut. Culling changes ancestry, not poses, so the reconstructed poses are unaffected; only the `culled` list can run ahead of the cut.

   `KeyFrame::SetPose` increments a pose-write counter. `System::GetAtlas()` and `GetTracker()` give read access. Tracking records the ledger position its stored frame pose reflects.

   One coherence fix: `LoopClosing::CorrectLoop` wrote the current keyframe's corrected pose *before* taking `mMutexMapUpdate`. A reader holding that lock could then see it corrected and its neighbours not. The write now happens under the lock.
3. **Rectified stereo:** `Settings` left the Camera 2 pointers uninitialized for a `Rectified` pair, and printing the settings dereferenced them (upstream crash).
4. **Featureless frames:** a `Frame` without ORB features returned from its constructor before creating its IMU mutex. Stereo-inertial tracking then locked a null mutex and aborted on the first (blank) image of the recording (upstream crash).
5. **`IMU.fastInit`:** the option existed only in the pre-1.0 settings reader. This patch reads it in the 1.0 format.

## What the probe exports

All records are JSON lines written (and flushed) while the estimator runs:
- **`poses.jsonl`:** each stereo capture as published, with:
  - an ARGUS capture sequence, the native frame and reference-keyframe IDs and the map session and basis;
  - the camera pose `T_map_cam`, the tracking state, the ORB feature and tracked-point counts;
  - the availability times (simulation, wall and steady) and the tracking time.
- **`batches.jsonl`:** complete corrected histories of the current map session. Each is read while holding the map's `mMutexMapUpdate` and the probe's tracking lock. It contains:
  - every capture pose, reconstructed by ORB-SLAM3's own rule: the reference keyframe's corrected pose and the stored relative transform, and the parent chain `mTcp` for culled keyframes;
  - the surviving native anchors, the culled keyframes traversed and the unresolved captures;
  - the ledger cut and the cause events since the previous batch.

  A batch is emitted after geometry changes, at most every 200 ms for local BA and immediately for the other changes. After shutdown, the probe takes one more history of every remaining map.
- **`events.jsonl`:** the native ledger and the derived session events:
  - `start`, `reset` (map cleared), `new_map` (ORB-SLAM3 started another map) and `rebase` (a whole-map rotation);
  - `merge` and the tracking-status changes.
- **`snapshots.jsonl`:** every history read, with the lock wait, the read time and the pose-write counter before and after. A changed counter means a pose was written during the read; that read is discarded.
- **`resources.jsonl`:** CPU, RSS, threads and queue counters once per second.
- **`native_*_euroc.txt`:** ORB-SLAM3's own `SaveTrajectoryEuRoC` and `SaveKeyFrameTrajectoryEuRoC` output after shutdown, for the reconstruction comparison.

`orb01.py analyze` maps the records onto `argus_contracts` and validates them:
- `EstimatorDeclaration`, `PoseSample`, `PoseRevisionBatch` (`complete`);
- `SessionEvent` for status, reset and rebase.

It validates them twice: with culled anchors reconstructed through retained ancestry, and with them listed as culled and their dependent captures unresolved.

## M2-SLM01 adapter (#91)

The adapter is `runtime/ros2_ws/src/argus_slam/argus_slam/orbslam3` (`orbslam3_adapter`), beside the VINS-Fusion one and on the shared `argus_slam.common`. Evidence: [M2-SLM01](../../../docs/evidence/m2-slm01.md).

- **Native side.** The probe publishes every pose, batch, event and resources line on `/orbslam3/argus_native` (`std_msgs/String`, reliable, transient-local), each with a counter `n`. It writes a pose line under the same lock as the history reads, so a capture's pose sample always precedes any batch containing it. It counts received, paired, dropped and unpaired images, so every received frame is accounted for. SIGINT/SIGTERM keep the ROS context alive until the final histories are published. `reset_kind:=full` (`System::Reset()`, which crashes) is refused unless `diagnostic_full_reset:=true`.
- **Adapter.** It normalizes the stream into the common records: declaration, pose samples, revision batches, session events and measurements, on `/uav_1/slam/records` and in `records.jsonl`. Its docstring has the mapping: sessions, per-basis map frames with exact `rebase` events, complete batches for native optimizations, incremental local-BA batches bounded at 1 mm / 0.05°, ORB-SLAM3's own reconstruction rule and the measurement method.
- **Runtime identity (#97).** Every second the adapter publishes `/uav_1/slam/runtime` (`std_msgs/String`, JSON, latched): the hashes of the `pins`, `settings` and `calibration` files it was given, the native source tree, the declared capabilities, the initialization reference and whether native output is arriving. The executor forwards it, and the backend checks it before a configured run starts. `run_adapter.sh` passes those files; `ARGUS_SLAM_INSTALL` picks another adapter install, and `ORB01_SET` applies labelled tuning overrides (recorded in `run.json`).
- **Input-gap guard (#151).** ORB-SLAM3's stereo-inertial tracking crashed (exit 139) when its IMU stopped before, or resumed after, its camera: a frame with fewer than two IMU samples since the previous frame leaves its preintegration and last-keyframe links null (`Tracking::PreintegrateIMU()` returns early), and tracking dereferences them (`Tracking::PredictStateIMU()`, or `KeyFrame::GetImuPosition()` on a null keyframe: the `pthread_mutex_lock` segfault). Before giving a frame to ORB-SLAM3, the node now:
  - withholds a frame whose IMU has not arrived after a long hole, or that would bring fewer than two IMU samples (a dropped capture with a `withheld` reason; its IMU stays queued);
  - passes an IMU hole of at most `max_imu_gap_s` (0.5 s, owner decision) through: same map;
  - starts a new session before the first frame after a longer hole, by ORB-SLAM3's own rule for a timestamp jump (a new map once the map has its second inertial BA, else `ResetActiveMap()`), and passes only the IMU after the hole;
  - reports `LOST` (a status line with its reason), once per gap: when no stereo pair has arrived for `gap_report_s` (0.5 s, wall time), when a frame is withheld for an open IMU hole, or at the latest before a new session.

  Each gap it saw is an `input_gap` line in `events.jsonl`, and `probe_end` counts them. Evidence: [M2-SLM02](../../../docs/evidence/m2-slm02.md).
- **Startup alignment.** When the run has PX4's local position (live, or replayed from a recording made with `--with-init-refs`), `argus_slam.common.aligner` applies the shared window rule online: v1 when the window closes, then a re-fit after each history correction of the window's captures. Every version is appended to `alignments.jsonl`, and `alignment.json` holds the latest. Otherwise `alignment.json` says why it is missing.

```bash
experiments/slam/orbslam3/scripts/build.sh                     # also builds argus_slam(_msgs) into ~/argus-deps/orbslam3/argus_install
experiments/slam/orbslam3/scripts/run_adapter.sh replay data/replay/rep05-dev-1 nominal-1
uv run --frozen python experiments/slam/orbslam3/slm01.py analyze data/slam/slm01/nominal-1 --archive data/replay/rep05-dev-1
```
