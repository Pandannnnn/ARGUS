# M2-VIN01 evidence: VINS-Fusion stereo-inertial + loop_fusion on recorded inputs

Issue: [#99](https://github.com/Pandannnnn/ARGUS/issues/99). The contract is the issue plus the owner-approved grill comment of 2026-12-06, which shares #91's rules (same #89 recordings, startup alignment window, transport and camera-blackout fault replay), and the owner's alignment amendment of 2026-12-06 ([comment](https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7458697433)). The runs use recordings only; nothing was flown. Run folders stay in the git-ignored `data/slam/vin01/`.

**Status: IN PROGRESS (2026-12-06).** The port is built. Four replays on `rep05-dev-1` are done: the nominal run, the two camera-fault runs, and a first nominal run kept as a finding. Still to do:
- the perimeter-sweep run, which is the loop-closure and alignment case (its first attempt failed before any data, see *Runs*);
- the odometry-only rerun on real data (its first attempt failed on replay pacing);
- the final `bash scripts/check`.

## Pins and build

| Item | Pin |
|---|---|
| Port | [zinuok/VINS-Fusion-ROS2](https://github.com/zinuok/VINS-Fusion-ROS2) `72023bc5d2abb14faa4c02a5c040d84f996b587a` (2026-04-15, carries the ROS 2 Jazzy fixes), GPL-3.0; upstream HKUST VINS-Fusion, GPL-3.0 |
| Packages built | `camera_models`, `vins`, `loop_fusion`. `global_fusion` (GPS) is not built (COLCON_IGNORE). |
| Ceres | 2.1.0 `f68321e7de89`, BSD-3. Built from source: miniglog, Eigen sparse, no SuiteSparse, shared libraries. Ubuntu ships none for this user, and there is no sudo. |
| loop_fusion vocabulary | `brief_k10L6.bin` `sha256:753e7e12…b035`, `brief_pattern.yml` `sha256:cb9e20bf…cafd` |
| System | ROS 2 Jazzy, OpenCV 4.6.0, Eigen 3.4.0, Boost 1.83 headers, gcc 13.3.0, cmake 3.28.3 |
| Config | Generated from the rig `calibration.json` (`config_sha256:6e661388…79ad`). Upstream EuRoC stereo-inertial tuning, unchanged, including `multiple_thread: 1`, which estimates every second 20 Hz frame (owner default, 2026-12-06). Known extrinsics and time offset, gravity 9.8. |

`experiments/slam/vins_fusion/pins.json` records all of this. `scripts/build.sh` rebuilds everything under `~/argus-deps/vins-fusion`, with nice and at most 4 jobs, under the shared heavy-job lock.

The **ARGUS patches** (`experiments/slam/vins_fusion/patches/`) are all small. None changes the estimator:
1. Per-frame estimator status as JSON on `/vins_estimator/argus_status`: solver state, tracked features, processing time, queue, stereo-sync drops.
2. The loop_fusion history on `/argus_history`:
   - keyframes, with native index, sequence, stamp, and corrected and VIO pose;
   - loop detections;
   - sequence starts and merges;
   - after every 4-DoF optimization, one complete snapshot taken under the keyframe-list lock, with a revision counter.
3. camera_models is built without its calibration tool, which needs Boost filesystem/program_options that the machine lacks. global_fusion is ignored.
4. `cv_bridge/cv_bridge.hpp`: Jazzy ships no `cv_bridge.h`.
5. Reliable image and IMU subscriptions, as ROS 1 VINS-Fusion has (TCP, queues 100 and 2000). The port's best-effort, depth-5 subscriptions lost about 45 % of stereo pairs on this machine (*Runs*, `nominal-1`).

**Build on the reference machine (8 GB WSL2, 8 CPUs):**
- First build: Ceres and camera_models built, then loop_fusion failed on the missing `cv_bridge.h`. 3 min 53 s, 314 % CPU, peak process RSS 2.49 GB.
- With patch 4: 3 min 19 s, peak RSS 1.84 GB.
- With patch 5: rebuilt incrementally.
- Footprint: 371 MB under `~/argus-deps/vins-fusion`.
- The port needed only these small build patches, so the ROS 1 Docker fallback was not needed.

## Shared transport (built here; #91 reuses it)

See [the SLAM interface](../slam-interface.md#transport-m2-vin01-99-shared-with-91):
- `argus_slam_msgs/SlamRecord` carries one contract record as JSON on `/<uav>/slam/records`, with the declaration latched;
- the run folder's append-only `records.jsonl` holds the same records;
- `argus_slam.common` holds the record builders, run log, reconstruction rule, startup alignment and admission check, and names no estimator (a test checks this).

`alignment.py` and its tests are identical to #91's (amendment of 2026-12-06).

## Runs on `rep05-dev-1`

`rep05-dev-1` is the accepted #89 recording: lawnmower over demo-zone-a, 82.6 s, 1,618 stereo pairs, no initialization references. Every run replays at 1× in ROS domain 89 under the shared lock.

| Run | What | Replay | Result |
|---|---|---|---|
| `nominal-1` | First nominal run, port's best-effort subscriptions | completed | The stereo sync threw away 720 unpaired images, so only 360 frames were estimated. This finding led to patch 5. |
| `nominal-2` | Nominal, patches 1–5 | completed, 1.0×, max lateness < 5 ms | See below |
| `odom-only-1` | VINS without loop_fusion | **failed explicitly** (`pacing_lag`, 0.78 s late after 7.8 s) | 31 pose samples. The declaration and admission refusal are real, but the run is too short to count. Rerun pending. |
| `blackout-1` | Derived copy, black frames 61.05–65.05 s (`camera-blackout:40:4`, 160 images) | completed (labelled diagnostic) | See below |
| `dropout-1` | Derived copy, both cameras silent 61.05–65.05 s (`camera-dropout:40:4`) | completed (labelled diagnostic) | See below |
| `perim-1` | `slm01-perim-1` (perimeter, with references) | **failed before any data**: the replay could not import `px4_msgs` for the reference topics | Fixed in `run_replay.sh` (sources the px4_msgs workspace). Rerun pending. |

### `nominal-2`

- **Records:** 1,563, all valid against `argus_contracts` with strictly increasing sequences: 1 declaration, 693 pose samples, 774 revision batches, 16 session events, 79 measurements.
- **Frames:** all 809 frames that VINS estimates (every second image) are accounted for:
  - 693 tracking or degraded, giving pose samples;
  - 106 lost;
  - 10 initializing.
  - One unpaired image was dropped by the stereo sync.
- **Initialization:** the solver goes non-linear at 22.12 s, before PX4's takeoff at 24.95 s, which is from the ulog and offline only.
- **Lost frames:** both stretches are on the ground. Before takeoff (22.1–25.5 s) and after landing (from 94.3 s), the downward-pitched camera sees ground at close range, and VINS tracks 0 features from frame to frame even though it detects 50–130.
- **Keyframes:** each of loop_fusion's 774 keyframes is an incremental native revision: the VIO window's refined pose of an earlier capture, delivered with its availability time.
- **No loop closure:** loop_fusion detected no loop on this 20 × 20 m lawnmower, so there was no optimization. Primary admission is **not demonstrated on this recording**. It is not faked; the perimeter run is the loop case.
- **Latency:** capture to pose median 28 ms, p95 36 ms, max 464 ms. VINS `processImage` mean 9.7 ms.
- **Resources (`/proc`, 1 s):**
  - mean CPU: VINS 44 %, loop_fusion 7 %, adapter 16 %;
  - peak RSS: VINS 416 MB, loop_fusion 465 MB, adapter 78 MB;
  - machine MemAvailable never below 4.9 GB, and swap unchanged.
- **Reconstruction:** `anchor_relative_odometry/v1`, leave-one-out over 773 consecutive keyframe pairs, 0.1 s apart.
  - Translation: median 2.5 mm, p95 11.7 mm. The max is 0.31 m, in the lost start.
  - Rotation: p95 0.18°.
  - Induced location error at 20 m: p95 3.1 cm.
  - The analysis recomputes every reconstructed pose independently.
- **Covariance:** unavailable. 0 of VINS's odometry messages populate the covariance, and every pose sample says `unavailable`.
- **Alignment (operational): missing.** The recording has no PX4 references (recorded without `--with-init-refs`), so positions stay unresolved in mission ENU.
- **Offline comparison only:** PX4's EKF from the ulog, not ground truth and never a run input. With the shared window (22.12–32.12 s):
  - the fit used 72 pairs, residual 0.23 m RMS, yaw residual 2.3°;
  - online pose samples against PX4's estimate over the flight: mean 0.67 m, p95 1.32 m.

### Camera faults (shared fault replay)

- **Blackout (`blackout-1`):**
  - VINS reports lost from 61.12 to 65.22 s, then tracking again in the **same session**. There is no reset: the IMU bridges the gap.
  - VINS's own failure detection is disabled upstream (`failureDetection()` returns false first), so the estimator never resets itself.
  - After recovery, its positions differ from `nominal-2` by 0.54 m on average. Before the blackout the two runs are identical, because replay is deterministic.
  - This matches #91's accepted blackout behaviour.
- **Dropout (`dropout-1`):**
  - loop_fusion's own rule (an image gap over 1 s) starts sequence 2 at 65.05 s.
  - The adapter reports `reset` to a new map session, with the previous session linked: 361 pose samples before, 291 in the new session.
  - No loop reconnected the sessions, so new-session positions stay unresolved.
  - This is the native reset/disconnect case. A merge would be reported as `merge`; the controlled tests cover it, but it has not been observed on real data.
- **Clean-up:** both derived copies were deleted after these numbers were recorded. Their manifests and attempt results are kept beside the runs.

## Acceptance (current)

| Criterion | Status |
|---|---|
| Actual recorded input and a native optimization expose corrected historical capture references with availability times | **Partly.** Real keyframe refinements of earlier captures are delivered with availability times (774 batches). A native loop optimization has **not** occurred yet; the perimeter run is pending. |
| VIO and loop_fusion versions, configuration and build pinned; an odometry-only path fails primary history admission | Pins **met**. The refusal is **met** on the controlled fixtures and on the declaration of `odom-only-1`; a complete odometry-only replay is pending. |
| Keyframe ancestry, reconstruction accuracy, initialization-only alignment, loss/reset/rebase and unavailable covariance are explicit | Ancestry (native index → capture), reconstruction accuracy, loss, reset and unavailable covariance are **met** on real runs. Alignment is computed with the shared rule but **missing** on `rep05-dev-1` (no references); the perimeter recording has them, pending. Rebase: VINS declares none (no native change of basis); controlled contract only. |
| Changing ARGUS projection/association, or using truth, to make the pipeline pass is refused | **Met** (controlled). The adapter, scripts and config read no truth or flight topics, which a static test checks. Alignment refuses truth sources. The ulog comparison is offline and labelled as such. |

## Limits

- Recordings only, one UAV. No loop closure has been seen yet. A merge has not been observed on real data.
- The odometry-only and perimeter runs are pending.
- Every second frame has no estimator pose (upstream `multiple_thread` default). Those frames are counted as dropped inputs.
- The PX4 ulog timestamp is taken as simulation time (lockstep), unverified.
