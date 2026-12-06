# M3-ORB01 evidence: ORB-SLAM3 stereo-inertial build and online history feasibility

Issue: [#90](https://github.com/Pandannnnn/ARGUS/issues/90). The contract is the owner-confirmed grilling record of 2026-12-05 in the issue body. The owner gave the start instruction on 2026-12-05 and repeated it on 2026-12-06. Tools and patches: [`experiments/slam/orbslam3/`](../../experiments/slam/orbslam3/README.md). Run outputs stay in the git-ignored `data/slam/orb01/`.

**Status:** feasible on the agreed platform, with the bounded adjustments listed below.
- ROS 2 Jazzy runs a pinned, headless ORB-SLAM3 build in stereo-inertial mode on the accepted #89 recording `rep05-dev-1`. The input is the rig's calibrated stereo and IMU, replayed at 1× in domain 89.
- While it runs, the estimator's own optimizations change capture-time poses that were already published, and they arrive as coherent, complete history batches.
- The reset, culled-anchor and coherent-snapshot cases behave as the common contract requires.
- These records validate against the shared `argus_contracts` models.

This is a feasibility spike. The normalized adapter and its admission are #91.

Machine: the owner's reference laptop, 8 GB WSL2, 8 logical CPUs, shared with other agents. No simulator ran during this work.

## Acceptance

| Criterion | Status | Evidence |
|---|---|---|
| The selected wrapper builds and runs on the agreed platform, or with a documented bounded adjustment | **Met, with bounded adjustments** | ROS 2 Jazzy, a headless build without Pangolin, an ARGUS-owned ROS 2 probe, five small patches and one tuning value (`IMU.fastInit`). See *Build* and *Bounded adjustments*. |
| Actual optimized history resolves stored capture-time references after correction | **Met** | *Online correction*: the inertial full BA moved published captures by up to 1.63 m in one revision, while running. *Reconstruction*: all 1,420 captures match ORB-SLAM3's own trajectory export within 5.2 µm and 2.1e-5°, including 1,179 reconstructed through culled keyframes. |
| Reset, culling and snapshot consistency satisfy the common contract | **Met** (live) | *Resets*, *Culled anchors* and *Coherent snapshots* below |
| An unsuccessful spike records the blocker and a replacement decision | **Not applicable** | The spike succeeded. The open items for #91 and the owner are under *Limits and open items*. |
| Verification: common adapter fixtures and a real recorded correction example | **Met** | Controlled tests: `experiments/slam/orbslam3/tests` (10 tests). Real example: `nominal-1`. Every record was mapped onto `argus_contracts` and validated: 0 rejections. |
| Verification: version, build and resource evidence, and remaining unsupported cases | **Met** | *Build*, *Resources*, *Limits and open items* |

## Build

**Pins** ([`pins.json`](../../experiments/slam/orbslam3/pins.json)):
- ORB-SLAM3 is pinned to `UZ-SLAMLab/ORB_SLAM3@4452a3c4ab75b1cde34e5505a36ec3f9edcdc4c4`. That is v1.0, the master head, dated 2022-02-10, under GPLv3.
- It bundles DBoW2 (BSD), g2o (BSD) and Sophus (MIT).
- The five ARGUS patches apply in order with `git am` and give tree `f83934d12f3c9c269540a53e0779b22f8e66b723`. Applying them to a fresh clone reproduced this tree, and `scripts/build.sh` checks it.
- Vocabulary `ORBvoc.txt`: `sha256:f8dd027f…3570` (the archive is `sha256:ff2d0e82…693b`).
- Platform: Ubuntu 24.04 with ROS 2 Jazzy and `rmw_fastrtps_cpp`, gcc 13.3.0 and cmake 3.28.3. The libraries are OpenCV 4.6.0 (the system package that `cv_bridge` also uses), Eigen 3.4.0, Boost 1.83 and OpenSSL 3.0.13.
- No `-march=native`.

**ROS 2 wrapper:** `argus_orbslam3_probe` in this repository.
- Its input handling is ported from upstream's `Examples_old/ROS/ORB_SLAM3/src/ros_stereo_inertial.cc`:
  - stereo pairs matched by identical stamps;
  - IMU up to each image stamp;
  - at most 4 pending pairs, with drops recorded.
- Third-party wrapper surveyed: `zang09/ORB_SLAM3_ROS2` (main `00c54335`, humble `ce6a4e42`). It targets Foxy/Humble and exports no history, so it was not used. The history export needs ORB-SLAM3 internals either way.

**Build cost (all under `nice`):**

| Step | Wall time | Memory |
|---|---|---|
| DBoW2 + g2o (`-j4`) | 21 s | 0.93 GB peak per process |
| ORB-SLAM3 library (`-j3`) | 7 min 6 s | 3.5 GB peak for one compile job; machine-wide free memory fell to about 600 MB, so `-j3` is the ceiling on this machine |
| Probe (colcon) | 1 min | 1.5 GB |

`~/argus-deps/orbslam3` takes 1.8 GB, mostly the upstream Git history and the vocabulary.

**Upstream defects found and patched:**
- **Rectified stereo:** `Settings` left Camera 2 unset (garbage pointers), and printing the settings crashed (patch 3).
- **Featureless frames:** the first frames of the recording are blank ground, with 0 ORB features. A frame without features returned from its constructor before creating its IMU mutex, and stereo-inertial tracking aborted on the very first frame (`std::system_error`) (patch 4).
- **`IMU.fastInit`:** the 1.0 settings format could not set it (patch 5).
- **The probe crashed at the end:** `SaveTrajectoryEuRoC` indexes the first keyframe of an empty map. The probe now calls it only when some map has keyframes.

## Bounded adjustments (decided here, conservative; none changes the sensor inputs, the ROS distribution or the pose contract)

1. **Headless build:** an ARGUS patch removes Pangolin and the viewer. There is no fourth dependency to pin and no display.
2. **`IMU.fastInit: 1`** (tuning). Without it, ORB-SLAM3 stayed `NOT_INITIALIZED` from 21.05 s to 87.15 s of the 101.9 s recording. That covers the whole flight: it waits for a 0.5 m/s² change of mean acceleration between two consecutive frames, and the smooth simulated flight gave none until landing (runs `smoke-2`, `tune-f10-3`: 690 gate messages).
   - Lowering the FAST thresholds (10/3) raised the feature counts but did not help.
   - With `fastInit`, tracking starts at 27.6 s (takeoff) with the default ORB settings.
   - Every camera and IMU value still comes from the rig's `calibration.json` unchanged. The bias random walks that ORB-SLAM3 needs (the rig models none) are small positive tuning values.
3. **History export** through a ledger patch (*What the probe exports* in the README). This is a feasibility export; the normalized adapter is #91.
4. **Culled anchors** are reconstructed through the ancestry ORB-SLAM3 retains. This is ORB-SLAM3's own rule: the reference keyframe, then each culled keyframe's frozen `mTcp` to its parent. The contract also allows marking them unresolved, and both mappings were validated.
5. **Whole-map rotations become `rebase` events.** These are `Map::ApplyScaledRotation`: gravity alignment at IMU initialization, then gravity refinements. Each basis gets its own frame name (`orbslam3_a/s<session>_b<basis>`). The geometry-changing BA that follows is a separate revision batch. Every rotation had scale 1 (stereo).
6. **Map sessions:**
   - a new ARGUS session (UUID) starts when the native map is cleared (`ResetActiveMap` keeps the same native map ID) or when ORB-SLAM3 creates a new map;
   - capture identity is an ARGUS sequence over all stereo pairs;
   - native frame and keyframe IDs are kept as supplementary fields.
7. **Availability time** is the newest input stamp the probe had received when it emitted the record (simulation time). Wall and steady times are recorded separately.

## Runs

All runs replay `rep05-dev-1` at 1× through `raw_replay.py replay --sink ros`, domain 89:
- demo-zone-a lawnmower, 5 m altitude, 82.6 s, 1,618 stereo pairs, 16,182 IMU samples;
- every replay completed with achieved rate 1.0 and a maximum lateness of 4–5 ms.

| Run | Purpose | Result |
|---|---|---|
| `smoke-1` | first attempt | crash on the first (featureless) frame; led to patch 4 |
| `smoke-2`, `tune-f10-3` | default settings; lower FAST thresholds | never initialized in flight (acceleration gate); led to `IMU.fastInit` |
| `fastinit-1` | first full run | tracking through the flight; the inertial stage labels were off by one (fixed in patch 2) |
| **`nominal-1`**, **`nominal-2`** | final configuration, repeated | the evidence below |
| **`reset-active-1`** | `ResetActiveMap()` requested at 50.05 s | *Resets* |
| `reset-full-1` | `System::Reset()` at 50.05 s | **upstream crash** after the reset (*Limits*) |
| `nolock-1` | snapshots without the map lock, every 5 ms | no overlap seen; reads too short |
| **`stretch-lock-1`**, **`stretch-nolock-1`** | each history read held open 20 ms, with and without the lock | *Coherent snapshots* |

## Tracking and keyframes (`nominal-1`; `nominal-2` in brackets)

| Item | Value |
|---|---|
| Captures | 1,618; 1,420 [1,423] with a pose, 0 dropped |
| States | 197 `NOT_INITIALIZED`, 1,319 `OK`, 101 `RECENTLY_LOST`, 1 `NO_IMAGES_YET` |
| Tracking | starts at 27.6 s (takeoff). Lost at 93.55 s, landing on featureless ground (0–2 features); after IMU-only prediction, ORB-SLAM3 started a new map at 98.6 s |
| ORB features per frame | median 300, 95th percentile 614. The scene has little texture: FAST at threshold 20 finds 0–130 corners per image (offline count) |
| Tracked map points | median 174 [174] |
| Keyframes | native keyframe IDs up to 874, **803 culled**, 72 left in the final map (inertial ORB-SLAM3 culls aggressively) |
| Inertial stages (native ledger) | `imu_init` at 30.3 s; `inertial_ba1` (VIBA 1) at 32.8 s; `inertial_ba2` (VIBA 2) at 42.75 s. Each comes with a whole-map rotation of 131.4°, 1.27° and 2.34° |
| Loop closure or map merge | **none occurred** in this recording |
| Offline sanity (evaluator only) | Final path length 120.3 m against 122.1 m from the run's `timeline.jsonl` (0.5 s samples). Vertical extent 5.3 m against 5.05 m. Coarse, and not an accuracy result |

## Online correction of already published capture poses

Batches are emitted while the estimator runs:
- 329 [326] online history revisions in `nominal-1`, 328 of which changed at least one capture pose published earlier (more than 1 mm or 0.05°);
- each published pose is first expressed in the batch's basis with the exact recorded rotations, so a pure rebase counts as no change.

**Headline, `nominal-1` revision 73.** Its only cause is the native `inertial_ba2` event: VIBA 2, the full inertial BA, recorded under the map lock at ledger sequence 387.
- Capture 185 (camera stamp 30.30 s):
  - **published** at 30.32 s in history revision 8, basis 1, with reference keyframe 9: `T_map_cam` translation (2.911, −2.891, 0.864);
  - **corrected** in revision 73, **available at 42.752 s** simulation time. Its translation is (1.336, −1.404, 0.449) in basis 3. It is reconstructed from native anchor keyframe 0 (capture 131) through 2 culled keyframes.
- The change against the published pose is **2.21 m and 9.66°**. Against revision 72, taken just before VIBA 2, it moved by 1.33 m.
- Over the 302 published captures VIBA 2 changed, the largest move from revision 72 was **1.63 m / 7.50°**. The best rigid fit of old onto new leaves a **0.43 m RMS residual**: a nonuniform change of geometry, not a rigid shift.
- The correction became available 12.45 s after the capture, while the flight was still running. Input ran to 101.9 s, and the batch was written 65.6 s of wall time before the probe ended.

| Run | IMU initialization: largest change since the previous revision | VIBA 1 | VIBA 2 | Rigid-fit residual (VIBA 2) |
|---|---|---|---|---|
| `nominal-1` | 0.90 m / 3.42° | 0.04 m | 1.63 m / 7.50° | 0.43 m |
| `nominal-2` | 1.30 m / 2.89° | 0.007 m | 0.48 m / 1.52° | 0.40 m |
| `reset-active-1` (first session) | 0.25 m / 2.06° | 0.0 | 1.51 m / 9.41° | 0.57 m |

Local inertial BA, after every keyframe, also keeps revising recent captures between these stages. VIBA 1 changed little or nothing in these runs.

## Reconstruction against ORB-SLAM3's own export

After `Shutdown()`, the probe read the final history of every map. ORB-SLAM3 wrote `SaveTrajectoryEuRoC` for its largest map. Its output is the IMU body relative to the first keyframe's body; the probe's camera poses were converted with the calibration's `T_imu_left`.

| Run | Frames (native / probe / matched) | Through culled ancestry | Max translation error | Max rotation error |
|---|---|---|---|---|
| `nominal-1` | 1,420 / 1,420 / 1,420 | 1,179 | 5.2e-6 m | 2.1e-5° |
| `nominal-2` | 1,423 / 1,423 / 1,423 | 1,168 | 5.3e-6 m | 2.1e-5° |
| `reset-active-1` (session 2) | 649 / 649 / 649 | 462 | 5.0e-6 m | 1.8e-5° |

The errors are float32 rounding. The probe's reconstruction is ORB-SLAM3's native rule, applied online to the history as it stood at each revision. That rule takes the corrected reference keyframe, the retained relative transform and the culled-keyframe ancestry. The common contract would call these "native" and "reconstructed" poses. `nominal-1`'s final online revision has 72 native anchors and 1,179 captures reconstructed through culled ancestry, with chains of up to 6 culled keyframes.

## Culled anchors

803 `kf_culled` events in `nominal-1`. ORB-SLAM3 keeps a culled keyframe's parent and `mTcp`, so no capture became unresolved through culling. The only unresolved captures are the 131 before initialization (`no_pose`). Both contract mappings were validated:
- **Retained ancestry (default):** each dependent capture is a reconstructed pose anchored on the surviving ancestor (`anchor_sequence`). A culled keyframe's own capture is reconstructed the same way.
- **Unresolved:** the culled keyframes' captures go to `culled_anchors`, and every capture whose chain passes a culled keyframe is left out, so it is unresolved.

`PoseRevisionBatch` accepted both, including its rules that no capture is both corrected and culled, and that no reconstructed pose uses a culled anchor.

## Resets

**Natural new map** (every run): tracking was lost at landing after VIBA 2, and ORB-SLAM3 created map 1.
- The probe started session 1 with a `reset` event linked to session 0.
- Session 0's last online revision (328, with 1,417 captures) stays its final memory state.
- No session-0 capture appears in a session-1 batch.
- Session 1 has no resolved pose: it never re-initialized on the ground.

**Induced active-map reset** (`reset-active-1`, `ResetActiveMap()` requested at capture 580, 50.05 s):
- Native `map_cleared`: ORB-SLAM3 reused the **same native map ID 0**. The probe started a new session; native IDs alone would not have told the sessions apart.
- Keyframe IDs continued (318 → 320).
- Session 0 keeps its last revision (107, 446 captures). Its keyframes are detached by the reset, so nothing in it can be resolved again, and no session-0 capture appears in later batches.
- The new session initialized at 52.5 s and ran its own IMU initialization, with rebases in its own bases.
- Then, at 62.2 s, a **natural** `ResetActiveMap` followed: tracking was lost before VIBA 2 ("IMU is not or recently initialized"). That started session 2, again on native map 0. Session 2 initialized at 66.2 s, went through VIBA 1 and VIBA 2 (VIBA 2 moved captures by up to 2.25 m from the previous revision), and ended in the landing new map (session 3).
- ORB-SLAM3 did no relocalization or merge, so the sessions stayed disconnected, as the contract requires.
- 3 `SessionEvent(kind="reset")` records validated, each with `previous_session_id`.

## Coherent snapshots

Every history read takes the probe's tracking lock (no `TrackStereo`, so no resets or new maps meanwhile) and the map's `mMutexMapUpdate`. The ledger cut is taken under the same lock. The `KeyFrame::SetPose` counter is compared before and after the read.

| Run | Reads | Lock | Read time (median) | Reads with a pose written during them |
|---|---|---|---|---|
| `nominal-1` / `nominal-2` | 331 / 328 | yes | 1.4 ms | **0 / 0** |
| `reset-active-1` | 293 | yes | 0.6 ms | **0** |
| `stretch-lock-1` (each read held 20 ms) | 743 (16 s locked in total) | yes | 21.7 ms | **0** |
| `stretch-nolock-1` (each read held 20 ms) | 1,040 | **no** | 21.6 ms | **80**, all discarded |
| `nolock-1` (unstretched, every 5 ms) | 1,214 | no | 1.5 ms | 0 (too short to overlap) |

The stretched pair is the live proof:
- With the map lock held for 16 s in total during the active optimizations, no keyframe pose was written. So in this run every pose write-back took that lock.
- Without the lock, 80 of 1,040 reads overlapped a write, and the counter caught them.

Other checks:
- In every run, revisions are consecutive per session.
- Cuts never go backwards, and no batch lists a cause event after its cut.
- Every complete batch lists every capture of its session, as a pose or as unresolved (0 missing).

Code audit, from patch 2:
- Every multi-keyframe pose write in the optimizers, merges and inertial initialization holds `mMutexMapUpdate`.
- One exception was fixed: `LoopClosing::CorrectLoop` set the current keyframe's corrected pose before taking the lock. A loop closure never happened in this recording, so that path is **fixed but not exercised live**.
- Keyframe culling is not under `mMutexMapUpdate`: `LocalMapping::KeyFrameCulling` calls `KeyFrame::SetBadFlag` with only the keyframe's own mutexes. A batch's `culled` list can therefore include a keyframe whose `kf_culled` event comes after the batch's cut. Culling writes no pose, so the reconstructed poses and the pose-write check are unaffected. #91 should either record culling under the map lock or treat the cut as covering geometry only.

## Contract records (`argus_contracts`)

`orb01.py analyze` maps each run onto the shared models and validates every record.

In `nominal-1` the following records validated:
- 1 `EstimatorDeclaration`:
  - historical corrections, keyframes and loop closure `native`; covariance `unavailable`; `complete` batches;
  - the upstream reference with the patch digest, and the settings and probe-source hashes.
- 1,420 `PoseSample`s and 5 status `SessionEvent`s.
- 3 rebase `SessionEvent`s (`orbslam3_a/s0_b0 → b1 → b2 → b3`) and 1 reset `SessionEvent`.
- All **329** `PoseRevisionBatch`es (`analysis-all-batches.json`).

There were **0 rejections**. With culled anchors unresolved, every 10th batch was checked, also with 0 rejections. The other runs were checked on every 5th batch, also with 0 rejections. One empty batch per new session (no pose, no culled anchor) is not a valid `PoseRevisionBatch`, so it is skipped and counted (`batch_without_poses`).

## Resources (`nominal-1`, probe process, 1 s samples)

| Item | Value |
|---|---|
| CPU | mean 88 %, median 95 %, 95th percentile 141 %, max 150 % of one core |
| Memory | RSS max 764 MB; 25 threads |
| Tracking time per stereo pair | median 7.4 ms, 95th percentile 10.6 ms, max 14.4 ms. 0 dropped pairs and 0 late IMU in the nominal runs; 4 dropped in `reset-active-1` |
| History read | median 1.4 ms, max 3.3 ms; lock wait max 0.27 ms |
| Start-up | vocabulary and settings load 3.7 s |

## Tests and checks

- `experiments/slam/orbslam3/tests` has 10 controlled tests, without ORB-SLAM3 (see the list below). They run in `bash scripts/check` through `pyproject.toml`.
  - settings come from the calibration; only tuning values can be overridden;
  - unrectified or distorted rigs are refused;
  - on a synthetic run: exact rebases, a genuine correction, a reset, both culled-anchor mappings with contract validation, the snapshot checks and the rigid-fit separation.
- `bash scripts/check` passes on the final commit.
- Fakes and synthetic records check the analysis only. The estimator evidence is the real runs above.

## Limits and open items

- **No loop closure or map merge** happened in `rep05-dev-1`. Loop and merge history, and the `CorrectLoop` lock fix, are untested live. The issue's correction criterion is met by the inertial optimizations, so no extra recording was used. A revisit route would be needed to exercise loop closure (#91).
- **`System::Reset()` (full Atlas reset) crashes upstream** in stereo-inertial mode: a segfault in `Tracking::UpdateLastFrame` on a stale reference keyframe, a few frames after the reset (`reset-full-1`). ORB-SLAM3 itself only uses `ResetActiveMap` or a new map in inertial mode. #91 must not call `Reset()`, or must patch it. Before the crash, the run showed native keyframe and frame IDs restarting at 0 in the new session, which the session UUID keeps apart.
- **Scene texture:** the flat-shaded scene gives few ORB features (median 300 per frame). Tracking held through the flight with `fastInit`, but the first frames on the ground, and the landing, have none. Tracking is lost at every landing, and the post-landing map never initializes.
- **The sessions were not reconnected:** ORB-SLAM3 neither relocalized nor merged. Reconnect and merge events are implemented in the probe but not observed.
- **No covariance:** ORB-SLAM3 exposes none, so it is declared `unavailable`.
- **Not done here (#91 and later):**
  - external alignment to the mission frame (ADR 0026), and conversion into it;
  - a real ROS message schema, durable sequencing and redelivery;
  - incremental batches and the memory worker;
  - reconstruction-error tolerances.

  The probe's JSON lines and frame names are feasibility formats, not contracts.
- **The ledger cut covers geometry, not culling:** see *Coherent snapshots*. A batch's `culled` list may run ahead of its `cut_seq`.
- **Licence:** ORB-SLAM3 and the patches are GPLv3, and a distributed probe or adapter binary would be too. This is an owner decision before ARGUS distributes it.
- **Disk (owner rule of 2026-12-06):**
  - deleted the replay `deliveries.jsonl` copies (8.9 MB each) of all 11 runs;
  - deleted the history batches of the diagnostic runs (`smoke-2`, `tune-f10-3`, `fastinit-1`, `nolock-1`, `stretch-*`, `reset-full-1`), after their numbers were in their `analysis.json`;
  - kept the batches of `nominal-1`, `nominal-2` and `reset-active-1` gzipped;
  - kept `rep05-dev-1` (recording and PX4 run) for #91 and #99.
