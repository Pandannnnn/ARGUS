# M2-SLM02 evidence: ORB-SLAM3 survives camera/IMU input gaps (#151)

**Status (2026-12-10): IN PROGRESS.** The work stopped here because the session was wrapped up.
- **Done:** the root cause, the fix (an input guard in the ARGUS node, with no ORB-SLAM3 patch), the `input-gap` fault copies, and the before/after replays on the guard at `3323dc4`. That guard is the same as the final code except for one added LOST report.
- **Not done:**
  - the replays on the final build `53047b1`;
  - clean reruns of three replays that failed pacing under other processes' load;
  - the nominal comparison against #100's runs;
  - `bash scripts/check`.

  See *Next steps*.

Issue: [#151](https://github.com/Pandannnnn/ARGUS/issues/151). Contract: [the owner-approved grill outcome](https://github.com/Pandannnnn/ARGUS/issues/151#issuecomment-7588887607) (2026-12-10).

## Root cause

ORB-SLAM3's stereo-inertial tracking needs at least two IMU samples from the previous frame's time on (`Tracking::mImuPer`, 1 ms, before it).

With fewer, `Tracking::PreintegrateIMU()` returns early: "Empty IMU measurements vector" or "Not IMU data". The frame's `mpImuPreintegratedFrame`, `mpImuPreintegrated` and `mpLastKeyFrame` stay null, and tracking then dereferences them:
- **with no map update since the last frame:** `Tracking::PredictStateIMU()` reads the null per-frame preintegration. That is `vlm02-live-1`'s crash and #91's `loop-1` crash.
- **after a map update:** `Tracking::TrackLocalMap()` → `Optimizer::PoseInertialOptimizationLastKeyFrame()` → `VertexPose(nullptr)` → `KeyFrame::GetImuPosition()` locks `mMutexPose` of a null keyframe.
  - The kernel reports this as `segfault at 1110 … in libc.so.6` (`pthread_mutex_lock`+4). `mMutexPose` is at offset 0x1100 of `KeyFrame`, and the lock reads its field at +0x10.
  - This is exactly `vlm02-live-2`'s signature.
  - Evidence: the gdb backtrace of `before-lead-gap2-gdb`, and the offsets printed from the pinned headers (`data/slam/slm02/orbslam3-mutex-offsets.txt`).

**What triggers it.** A frame arrives while its IMU is missing: the IMU stopped before the camera, resumed after it, or arrived more than 200 ms late. The node waits only 200 ms for the IMU before it tracks a frame anyway.
- A gap that stops the camera and the IMU in the same instant does **not** crash. ORB-SLAM3's own timestamp-jump rule (> 1 s) starts a new map (`before-gap2`, `before-gap5`).
- `before-gap10` crashed at 58.7 s, before its gap. The replay's IMU was late there: the frame at 58.70 s waited 200.5 ms, and the next frame had too few samples. This is the same mechanism under machine load.

## Fault copies (derive-fault `input-gap`)

`raw_replay.py derive-fault <archive> <out> --fault input-gap:<start_s>:<duration_s>[:<imu_lead_s>]` drops the left and right images, their `camera_info` and the IMU in the window. With `imu_lead_s`, the IMU stops that much earlier. The clock and the initialization references keep running. Each copy gets a new recording ID, a FAULT TEST label and verdict `failed`, so it replays only with `--diagnostic`. Controlled tests are in `experiments/replay/tests/test_raw_replay_cli.py`.

**Decision taken without the owner** (AFK rule: take the recommended option and record it): the contract asked for camera and IMU stopped together. A simultaneous stop does not crash the current build, so the crash copies stop the **IMU 0.2 s before the camera**. Both inputs are still missing for the whole 2, 5 or 10 s window. The simultaneous copies are kept as their own cases.

All copies come from #100's accepted `evl01-perim5-1`, 50 s after the first image (74.2 s, mid-flight after the second inertial BA).

## Before the fix: the current build (`main`'s node, worktree at `86be7d5`)

| Copy | ORB-SLAM3 | What happened |
|---|---|---|
| `gap50s2` (simultaneous) | exit 0 | native new map at 76.2 s; **no loss reported during the gap** (tracking until the reset) |
| `gap50s5` (simultaneous) | exit 0 | native new map at 79.2 s; no loss reported during the gap |
| `gap50s10` (simultaneous) | **139** at 58.7 s | before the gap: a late IMU in the replay (see *Root cause*) |
| `gap50s2-lead0.2` | **139** | at 74.05 s, the first frame without IMU; libc `pthread_mutex_lock` at 0x1110 |
| `gap50s5-lead0.2` | **139** | at 74.05 s (the replay then failed pacing, after the crash) |
| `gap50s10-lead0.2` | **139** | at 74.05 s (rerun; the first attempt failed pacing at 64 s and was deleted) |
| `gap50s2-lead0.2` under gdb | SIGSEGV | backtrace: `KeyFrame::GetImuPosition` ← `ImuCamPose` ← `VertexPose` ← `Optimizer::PoseInertialOptimizationLastKeyFrame` ← `Tracking::TrackLocalMap` ← `Tracking::Track` |

Every record written before a crash is valid (`slm01.py analyze`: 0 invalid). The adapter then reports `unavailable`.

## The fix: an input guard in the ARGUS node (no ORB-SLAM3 patch)

`history_probe.cpp` (see the README *Input-gap guard*):
- A frame whose IMU has not arrived after a long hole, or that would bring fewer than two usable IMU samples, is **withheld**. It becomes a dropped capture with a `withheld` reason, and its IMU stays queued.
- An IMU hole of **≤ 0.5 s** (`max_imu_gap_s`) passes through, in the **same map**.
- A longer hole starts a **new session** before the frame, by ORB-SLAM3's own timestamp-jump rule:
  - `Tracking::CreateMapInAtlas()` once the map has its second inertial BA;
  - `System::ResetActiveMap()` otherwise.

  Only the IMU after the hole is passed on. `System::Reset()` is never used.
- **LOST** (a status line with its reason) is reported once per gap:
  - after 0.5 s of wall time without a stereo pair;
  - when a frame is withheld for an open hole;
  - and, since `53047b1`, at the latest before a new session.

  The adapter maps it to `lost` with `ARGUS node: <reason>`.
- `input_gap` lines and the `probe_end` counters record what the guard did. `slm01.py analyze` reports them.

The first guard (`5e08a66`) withheld only frames with **no** new sample, and it still crashed on a 0.4 s gap: the first frame after the gap had one sample. `3323dc4` requires two. The runs from the first guard are kept under `data/slam/slm02/superseded-guard1/`.

## After the fix: guard at `3323dc4` (node `node_ws_151`, adapter `argus_install_151`)

Every run below: ORB-SLAM3 exit 0, every record valid (0 invalid), admitted, every image accounted for, memory against native history within 1 mm / 0.05°, and alignment `aligned`.

| Copy | Replay | Guard | Records (from the window) | New session |
|---|---|---|---|---|
| `gap50s0.3-lead0.1` (IMU hole 0.40 s) | ok | 2 withheld; `same_map` | `degraded` 74.55 s, then `tracking` 74.60 s; **one session, all 1,088 samples resolved** | none |
| `gap50s0.6-lead0.1` (IMU hole 0.70 s) | ok | 1 withheld; `new_map` | `reset` 74.82 s (`initializing`), `tracking` 75.45 s; **no LOST before it at `3323dc4`**: the node ran behind by the IMU waits, so the wall silence stayed < 0.5 s. `53047b1` adds the report (not yet replayed). | 613 samples, `session_reset` (unresolved) |
| `gap50s2-lead0.2` | ok | 3 withheld; `new_map` | `lost` 74.15 s, `reset` (lost) 76.22 s, `tracking` 76.95 s | 584 samples, unresolved |
| `gap50s5-lead0.2` | **pacing failed** (load from other processes) | – | rerun needed; guard-1's run behaved like the 2 s one (`reset` at 79.21 s) | – |
| `gap50s10-lead0.2` | ok | 3 withheld; `new_map` | `lost` 74.15 s, `reset` (lost) 84.22 s, `tracking` 84.74 s | 425 samples, unresolved |
| `gap50s2` (simultaneous) | ok | 1 withheld; `new_map` | `lost` 74.20 s, `reset` (lost) 76.22 s, `tracking` 76.95 s | 583 samples, unresolved |
| `gap50s5` (simultaneous) | **pacing failed** | – | rerun needed | – |
| `gap50s10` (simultaneous) | ok | `new_map` | `lost` 74.20 s, `reset` (lost) 84.22 s, `tracking` 84.70 s | 430 samples, unresolved |

The first session stays resolved and keeps its evidence, and no first-session capture appears in a later session. The new sessions stay unresolved: ORB-SLAM3 neither relocalized nor merged them. That is #91's contract.

**Crash before, none after:** the three lead copies (2, 5 and 10 s) crash `main`'s node (exit 139) and not the guarded node: 0 crashes in the 9 guarded runs at `3323dc4` (two of them failed pacing after their gap). Guard 1 (`5e08a66`) crashed once, on the 0.4 s gap, which is why `3323dc4` exists.

## Nominal replays (not finished)

- The guarded nominal `evl01-perim5-1` replay at `3323dc4` failed pacing (`after-nominal-perim5`, moved to `superseded-guard2` once rerun).
- Guard-1's nominal run (`superseded-guard1/after-nominal-perim5`, clean replay): 1,440 records, 0 invalid, admitted, 1,099 samples all resolved, memory within 0.996 mm / 0.045°, 0 withheld.
  - The same session sequence as #100's `evl01-perim5-1-r1`: tracking at 51.25 s, `degraded` near landing at 101 s, new map at 106.2 s.
  - **One expected change:** a `lost` status at 109.48 s, when the replay's input ends (0.5 s without a stereo pair).
- **Still to do:** compare it with #100's `evl01-perim5-1-r1..r3` (and `lawn5`) within #91's tolerances (`slm01.py analyze … --out`), on the final build.

## VINS-Fusion on the same lead copies (report only)

These used #99's shared install, unchanged.

| Copy | Crash | Records | After the gap |
|---|---|---|---|
| `gap50s2-lead0.2` | no | 1,408, 0 invalid | `reset` at 76.21 s, new session tracking; its positions **diverge to 4.0 km** within 26 s, reported as `tracking` |
| `gap50s5-lead0.2` | no | 1,349, 0 invalid | `reset` at 79.22 s; **diverges to 4.1 km** |
| `gap50s10-lead0.2` | no | 1,241, 0 invalid | `reset` at 84.21 s; **diverges to 251 km** |

On the same recording, #100's nominal VINS run stays within 12.9 m of the origin. **Finding for the owner:** VINS-Fusion does not crash on these gaps. It restarts, but its new session diverges and the adapter still labels it `tracking`. This is a possible follow-up issue, not this issue's scope.

## Next steps

1. Rebuild the node and adapter at the final commit into `~/argus-deps/orbslam3/node_ws_151` and `argus_install_151`.
2. Rerun, under the lock, while no other job or `pytest` runs: `after-short-gap0.4`, `after-short-gap0.7`, `after-lead-gap{2,5,10}`, `after-gap{2,5,10}`, `after-nominal-perim5`, `after-nominal-lawn5`. This is the scratch `slot6.sh` recipe: `ORB_IDLE_S=20`, `ARGUS_ORB_NODE`, `ARGUS_SLAM_INSTALL`, `--diagnostic` for the copies. Move the `3323dc4` runs to `superseded-guard2/` first.
3. Run `slm01.py analyze` on each, and compare the nominal runs with #100's (`--out` outside #100's folders).
4. Update this file and run `bash scripts/check`.
5. Then delete the fault copies `data/replay/slm02-perim5-gap50s*` (about 1.3 GB) and the bulky native batches.

The `evl01` recordings stay.

## Data (outside Git)

- `data/replay/slm02-perim5-gap50s{2,5,10}[-lead0.2]`, `gap50s0.3-lead0.1`, `gap50s0.6-lead0.1` (FAULT TEST copies; delete when finished).
- `data/slam/slm02/`: the runs (`before-*`, `after-*`, `vins-*`, `superseded-guard1/`), their `*.analyze.txt`, `orbslam3-mutex-offsets.txt` and the kernel segfault lines.
