# M2-SLM02 evidence: ORB-SLAM3 survives camera/IMU input gaps (#151)

**Status (2026-12-11):** implemented and replayed (PR #155).
- **Root cause found:** a frame with fewer than two IMU samples since the previous frame makes ORB-SLAM3 dereference null pointers.
- **The fix** is an input guard in the ARGUS ORB-SLAM3 node. There is no new ORB-SLAM3 patch.
- **Every crash copy** crashes the current build and does not crash the fixed one. That makes 3 of 3 approved IMU-lead copies, plus one simultaneous copy that crashed for the same reason before its gap.
- **Gaps are reported through valid common records:** loss, then recovery in the same map or a new session.
- **The nominal replays are unchanged** within #91's tolerances.
- **VINS-Fusion** does not crash on the same copies, but its new session diverges (report only; follow-up #156).

Issue: [#151](https://github.com/Pandannnnn/ARGUS/issues/151). Contract:
- [the owner-approved grill outcome](https://github.com/Pandannnnn/ARGUS/issues/151#issuecomment-7588887607) (2026-12-10);
- [the owner's amendment](https://github.com/Pandannnnn/ARGUS/issues/151#issuecomment-7611211070) (2026-12-11), which approves the IMU-lead gap variant as the crash reproduction. Both variants stay in this evidence.

The final build is at `2754368`: `a2f5cb1` with `main` merged in, which changes no SLAM or replay file.

## Root cause

ORB-SLAM3's stereo-inertial tracking integrates the IMU samples from 1 ms before the previous frame on (`Tracking::mImuPer`), and it needs at least two of them.

With fewer, `Tracking::PreintegrateIMU()` returns early, printing "Empty IMU measurements vector" or "Not IMU data". The frame's `mpImuPreintegratedFrame`, `mpImuPreintegrated` and `mpLastKeyFrame` stay null, and tracking then dereferences them:
- **with no map update since the last frame:** `Tracking::PredictStateIMU()` reads the null per-frame preintegration. That is `vlm02-live-1`'s crash (resolved with `addr2line`) and #91's `loop-1` crash.
- **after a map update:** `Tracking::TrackLocalMap()` → `Optimizer::PoseInertialOptimizationLastKeyFrame()` → `VertexPose(nullptr)` → `KeyFrame::GetImuPosition()` locks `mMutexPose` of a null keyframe.
  - The kernel logs `segfault at 1110 … error 4 in libc.so.6[9fdc4,…]` (`pthread_mutex_lock`+4). `KeyFrame::mMutexPose` is at offset 0x1100 in the pinned headers, and the lock reads its field at +0x10.
  - This is exactly `vlm02-live-2`'s signature.
  - Evidence: the gdb backtrace of `before-lead-gap2-gdb`, the offsets compiled from the pinned headers (`data/slam/slm02/orbslam3-mutex-offsets.txt`), and every kernel line of the crashing runs below.

**What triggers it** is a frame that arrives while its IMU is missing: the IMU stopped before the camera, resumed after it, or arrived more than 200 ms late. The node waits only 200 ms for the IMU and then tracks the frame anyway.

A gap that stops the camera and the IMU in the same instant does **not** crash. ORB-SLAM3's own timestamp-jump rule (more than 1 s) starts a new map, but no loss is reported during the gap. One simultaneous run (`before-gap10`) did crash, at 58.7 s, before its gap: a late IMU in that replay, the same mechanism under machine load.

## Fault copies: derive-fault `input-gap`

`raw_replay.py derive-fault <archive> <out> --fault input-gap:<start_s>:<duration_s>[:<imu_lead_s>]` drops the left and right images, their `camera_info` and the IMU in the window. The optional `imu_lead_s` (0–1 s) stops the IMU that much before the camera.
- The clock and the initialization references keep running.
- Each copy gets a new recording ID, a FAULT TEST label and verdict `failed`, so it replays only with `--diagnostic`.
- Controlled tests: `experiments/replay/tests/test_raw_replay_cli.py`.

Every copy comes from #100's accepted `evl01-perim5-1`, with the gap starting 50 s after the first image (74.2 s, mid-flight, after the second inertial BA):
- **simultaneous** (the grill's wording): `gap50s{2,5,10}`, plus `gap50s0.4` and `gap50s0.7` for the 0.5 s rule;
- **IMU lead** (the owner's amendment, the crash reproduction): `gap50s{2,5,10}-lead0.2`. The IMU stops 0.2 s before the camera, and both are missing for the whole window.

## The fix: an input guard in the ARGUS node

The guard is in `experiments/slam/orbslam3/ros2_ws/src/argus_orbslam3_probe/src/history_probe.cpp` (see the README's *Input-gap guard*). Before giving a frame to ORB-SLAM3, the node:
- **withholds a frame** that would bring fewer than two usable IMU samples, or whose IMU has not arrived after a long hole. The frame becomes a dropped capture with a `withheld` reason, and its IMU stays queued.
- **passes an IMU hole of at most 0.5 s** (`max_imu_gap_s`) through, in the **same map**.
- **starts a new session** before the frame after a longer hole, by ORB-SLAM3's own timestamp-jump rule: `Tracking::CreateMapInAtlas()` once the map has its second inertial BA, else `System::ResetActiveMap()`. Only the IMU after the hole is passed on. `System::Reset()` is never used.
- **reports LOST once per gap**, as a status line with its reason:
  - after 0.5 s of wall time without a stereo pair;
  - when a frame is withheld for an open hole;
  - at the latest, before a new session.

  The adapter maps it to `lost` with the reason `ARGUS node: <reason>`.

The node records every gap it handled as an `input_gap` line, and `probe_end` counts them. `slm01.py analyze` reports both.

Other changes:
- `run_adapter.sh` takes `ARGUS_ORB_NODE`, `ORB_IDLE_S` (a replay must outlast its gap) and `ORB_NODE_PREFIX` (for example gdb). It records all three in `run.json`.
- Controlled tests cover the adapter's mapping (`test_orbslam3_normalizer.py`) and the fault copies. The guard itself is checked on replays only.

**History of the guard:**
- The first guard (`5e08a66`) withheld only frames with **no** new sample. It still crashed on a 0.4 s gap, because the first frame after the gap had one sample.
- `3323dc4` requires two samples.
- `53047b1` adds the LOST report before a new session. On `3323dc4` a 0.7 s gap was not reported, because the node ran behind by its IMU waits.

The runs of earlier guards are kept under `data/slam/slm02/superseded-guard1/` and `superseded-guard2/`. Some of them failed pacing because other processes ran `pytest` outside the heavy lock.

## Before and after

**Builds:**
- **Before:** `main`'s shared node build (`node_ws`, built from #91's source), run from a worktree at `86be7d5` with the adapter at `main`.
- **After:** the guarded node and adapter, built at `2754368` into separate installs (`node_ws_151`, `argus_install_151`).

All replays run at 1× under the shared heavy lock, with `ORB_IDLE_S=20`. Every after-run below completed its replay without a pacing failure. Every record is valid (0 invalid), the run is admitted and every received image is accounted for. The memory differs from the native history by at most 1 mm / 0.05° in every session, and the startup alignment is `aligned`.

### IMU-lead copies: the approved crash reproduction

| Gap | Before | After |
|---|---|---|
| 2 s | **exit 139** at 74.05 s, the first frame without IMU; libc `pthread_mutex_lock` at 0x1110; gdb: the backtrace above | exit 0; 3 frames withheld (`too_few_imu`); `lost` 74.15 s (no stereo pair for 0.50 s) → new map with a `reset` event (`lost`) at 76.22 s (IMU hole 2.204 s) → `tracking` 76.95 s. Session 1: 456 samples, resolved. Session 2: 583 samples, unresolved |
| 5 s | **exit 139** at 74.05 s | exit 0; 3 withheld; `lost` 74.15 s → `reset` (`lost`) 79.22 s → `tracking` 79.30 s. Session 2: 536 samples, unresolved |
| 10 s | **exit 139** at 74.05 s | exit 0; 3 withheld; `lost` 74.15 s → `reset` (`lost`) 84.21 s → `tracking` 84.70 s. Session 2: 430 samples, unresolved |

### Simultaneous copies: the grill's wording

| Gap | Before | After (records from 74 s on) |
|---|---|---|
| 2 s | exit 0; ORB-SLAM3's native new map at 76.22 s; **`tracking` throughout the gap**, no loss reported | `lost` 74.20 s (no stereo pair for 0.53 s) → new map with a `reset` event (`lost`) at 76.22 s → `tracking` 76.95 s. Session 1: 459 samples, resolved. Session 2: 584 samples, unresolved (`session_reset`) |
| 5 s | exit 0; native new map at 79.22 s; no loss reported | `lost` 74.20 s → `reset` (`lost`) 79.21 s → `tracking` 79.30 s. Session 2: 538 samples, unresolved |
| 10 s | **exit 139 at 58.7 s, before the gap** (late replay IMU, the same mechanism) | `lost` 74.20 s → `reset` (`lost`) 84.22 s → `tracking` 84.70 s. Session 2: 432 samples, unresolved |
| 0.4 s (IMU hole 0.404 s) | not run | `same_map`: no new session; all 1,091 samples resolved in one session. The 0.45 s pause stays under the 0.5 s report threshold, so no `lost` is reported. |
| 0.7 s (IMU hole 0.704 s) | not run | `lost` 74.20 s → new map, `reset` (`lost`) 74.92 s → `tracking` 75.45 s. Session 2: 612 samples, unresolved |

**The common contract (#91, docs/slam-interface.md):**
- the first session stays resolved and keeps its evidence;
- no first-session capture appears in a later session;
- new sessions stay unresolved, because ORB-SLAM3 neither relocalized nor merged them;
- loss and reset are explicit `SessionEvent`s.

Kernel log for the after-runs: no segfault.

## Nominal replays (accepted recordings, no fault)

The comparison is with #100's three ORB-SLAM3 runs of each recording, which ran on `main`'s build. They were re-analyzed with `slm01.py analyze --out data/slam/slm02/evl01-compare/`, outside #100's folders.

| Recording / run | Records | Pose samples | Session events (not rebases) | Native optimizations | Alignment RMS | Capture → pose median / p95 | Memory against native history |
|---|---|---|---|---|---|---|---|
| `perim5` **after** | 1,427 | 1,094 (all resolved) | tracking 51.25 s, degraded 100.96 s, landing new map 106.01 s, **lost 109.48 s** (input ended) | IMU init / inertial BA 1 at 54.03 / 56.38 s; inertial BA 2 at 66.32 s (300 captures, max 2.17 m) | 0.30 m | 16 / 20 ms | ≤ 1.0 mm / 0.034° |
| `perim5` #100 r1–r3 | 1,424–1,433 | 1,092–1,097 (all resolved) | tracking 51.25 s, degraded 101.0–101.05 s, new map 106.11–106.16 s | IMU init 54.04 s; inertial BA 2 at 66.35–66.36 s (301–302, max 1.53–2.41 m) | 0.24–0.32 m | 20 / 20–28 ms | ≤ 1.0 mm / 0.031° |
| `lawn5` **after** | 1,854 | 1,420 (all resolved) | tracking 53.80 s, degraded 119.75 s, new map 124.81 s, **lost 127.56 s** (input ended) | 56.53 / 58.94 s; inertial BA 2 at 68.88 s (302, max 3.76 m) | 0.27 m | 16 / 20 ms | ≤ 1.0 mm / 0.029° |
| `lawn5` #100 r1–r3 | 1,853–1,857 | 1,417–1,419 (all resolved) | tracking 53.80 s, degraded 119.61–119.70 s, new map 124.66–124.77 s; also a 0.1 s degraded flicker at 89.15 s | 56.53–58.96 s; inertial BA 2 at 68.88–69.0 s (302–304, max 1.90–7.03 m) | 0.29–0.36 m | 20 / 24–28 ms | ≤ 1.0 mm / 0.049° |

**Unchanged within #91's tolerances:**
- every record is valid and the run is admitted;
- every image is accounted for;
- the same session sequence and native optimization stages, with counts and magnitudes inside #100's own run-to-run spread (ORB-SLAM3 is not deterministic);
- the memory bound of 1 mm / 0.05° holds;
- the guard withheld 0 frames and started 0 sessions.

**The one intended change:** a `lost` status 0.5 s after the replay's input ends ("input gap: no stereo pair for 0.52 s"), before the node's own end record.

## VINS-Fusion on the IMU-lead copies (report only)

These ran on #99's shared install, unchanged, before the final build. VINS does not depend on this change.

| Copy | Crash | Records | After the gap |
|---|---|---|---|
| `gap50s2-lead0.2` | no | 1,408, 0 invalid | `reset` 76.21 s, then the new session tracks; its positions **diverge to 4.0 km** within 26 s, labelled `tracking` |
| `gap50s5-lead0.2` | no | 1,349, 0 invalid | `reset` 79.22 s; **diverges to 4.1 km** |
| `gap50s10-lead0.2` | no | 1,241, 0 invalid | `reset` 84.21 s; **diverges to 251 km** |

On the same recording, #100's nominal VINS run stays within 12.9 m of the origin.

**Finding for the owner:** VINS-Fusion has no crash, but after an input gap its restarted session diverges while the adapter labels it `tracking`. The new session is unresolved, so the divergence cannot reach mission positions, but its status is wrong. It is not in #151's scope; the follow-up is #156 (VINS-Fusion adapter reports divergence after input gaps).

## Commands

```bash
python3 experiments/replay/raw_replay.py derive-fault data/replay/evl01-perim5-1 data/replay/slm02-perim5-gap50s2-lead0.2 --fault input-gap:50:2:0.2
# the guarded node and adapter in their own installs (see docs/development.md for the colcon lines)
ARGUS_ORB_NODE=~/argus-deps/orbslam3/node_ws_151/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe \
ARGUS_SLAM_INSTALL=~/argus-deps/orbslam3/argus_install_151 ORB_IDLE_S=20 ARGUS_SLM01_OUT=$PWD/data/slam/slm02 \
  flock ~/.local/share/argus-watch/heavy.lock experiments/slam/orbslam3/scripts/run_adapter.sh \
  replay data/replay/slm02-perim5-gap50s2-lead0.2 after-lead-gap2 --diagnostic
uv run --frozen python experiments/slam/orbslam3/slm01.py analyze data/slam/slm02/after-lead-gap2 \
  --archive data/replay/slm02-perim5-gap50s2-lead0.2
```

## Checks

`bash scripts/check` at `2754368` plus this file, under the heavy lock, passed:
- Ruff format and lint are clean.
- pytest: **1,187 passed**.
- The plan and decision checks pass.
- The dashboard API types match `openapi.json`.
- Dashboard lint, type check, 42 tests and build pass.

The first attempt failed only because this worktree had no dashboard `node_modules` (`prettier: not found`). After `npm --prefix apps/dashboard ci`, it passed.

## Data (outside Git)

- `data/slam/slm02/`: the runs (`before-*`, `after-*`, `vins-lead-gap*`, `superseded-guard{1,2}/`), their `*.analyze.txt`, `evl01-compare/`, `orbslam3-mutex-offsets.txt` and the kernel segfault lines.
- **Disk:** the ten fault copies `data/replay/slm02-perim5-gap50s*` (85–99 MB each) are deleted. They are reproducible with `derive-fault`; their `derive.log` and `record-attempt.json` are kept.
  - The replays' `deliveries.jsonl` and the superseded runs' native batches are deleted, and the final runs' native batches are gzipped.
  - `data/slam/slm02` is 486 MB, and `/mnt/c` has 31 GB free.
  - #100's `evl01` recordings are untouched.
