# ORB-SLAM3 stereo-inertial feasibility spike (M3-ORB01, #90)

This folder is the M3-ORB01 spike: a pinned, headless ORB-SLAM3 build for ROS 2 Jazzy and a history probe. The probe runs the estimator on a replayed #89 recording and exports its live pose history in the terms of the [common SLAM interface](../../../docs/slam-interface.md). It is not the normalized ARGUS adapter; that is #91 (M2-SLM01). Evidence: [M3-ORB01](../../../docs/evidence/m3-orb01.md).

| Path | What it is |
|---|---|
| [`pins.json`](pins.json) | Upstream URL, commit and licence, vocabulary checksums, patch checksums, the patched tree hash and the platform versions |
| [`patches/`](patches) | The ARGUS patches to ORB-SLAM3, applied in order with `git am` (see below) |
| [`scripts/build.sh`](scripts/build.sh) | Clones the pinned commit under `~/argus-deps/orbslam3`, applies the patches, checks the tree hash, builds DBoW2, g2o and ORB-SLAM3 headless, then the probe |
| [`ros2_ws/src/argus_orbslam3_probe`](ros2_ws/src/argus_orbslam3_probe) | The ROS 2 node `history_probe` (C++17) |
| [`scripts/run_replay.sh`](scripts/run_replay.sh) | Starts the probe in replay domain 89, then `raw_replay.py replay --sink ros` at 1x |
| [`orb01.py`](orb01.py), [`argus_orb01/`](argus_orb01) | `settings` writes the ORB-SLAM3 YAML from the rig's `calibration.json`; `analyze` checks a probe run |

Third-party sources, builds, the vocabulary and run outputs stay outside Git: `~/argus-deps/orbslam3/` and `data/slam/orb01/`.

## Licence

ORB-SLAM3 is GPLv3. The patches here are changes to it, so they are GPLv3. The probe links `libORB_SLAM3.so`, so a distributed probe binary is GPLv3 too. The bundled DBoW2 and g2o are BSD and Sophus is MIT. Using ORB-SLAM3 in a distributed ARGUS runtime is a licence decision for the owner (#91).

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
