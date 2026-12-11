# M2-EVL01 evidence: early paired raw-stream localization pilots (RQ1, developmental)

Issue: [#100](https://github.com/Pandannnnn/ARGUS/issues/100). The contract is the owner-approved grill outcome of 2026-12-10 ([comment](https://github.com/Pandannnnn/ARGUS/issues/100#issuecomment-7583631373)). It builds on #89 (raw record/replay), #91 (ORB-SLAM3 adapter) and #99 (VINS-Fusion adapter). Recordings, true paths, run folders and scores stay in the git-ignored `data/`.

**Every result here is DEVELOPMENTAL.** There are no pass/fail thresholds and no winner; pipeline selection is #111, and full RQ1–RQ3 scoring with a frozen protocol is M5 work.

**Status (2026-12-11): complete. All 24 replays are done and scored, with the failures kept.**
- **Built:** the truth sidecar option on #89's recorder, the guard tests, the estimator-neutral scorer with its known-error fixtures, the common resource sampler, and the scripts for the flights and the replays.
- **Recorded (machine tab):** four accepted recordings, each with its sealed true path: `evl01-lawn5-1`, `evl01-perim5-1`, `evl01-loop5-1` and `evl01-perim8-1`. Two further attempts, `evl01-lawn5-1-rejected-imu-gap` and `evl01-perim8-1-rejected-imu-gap`, failed check (b) on IMU gaps and are kept as rejected; they are not scored.
- **Replayed:** 3 replays per estimator per recording, 24 in all. 14 ran on 2026-12-10; the other 10 (`loop5` r2–r3, `perim8` r1–r3) ran on 2026-12-11 after a WSL restart, from the same commit and adapter install.
- **Two real failures, kept:** ORB-SLAM3 crashed (SIGSEGV) in one `perim8` replay, and VINS-Fusion diverged on all three `perim8` replays (*Findings*).

## What exists

| Piece | What it does |
|---|---|
| `raw_replay.py record --with-truth` (`experiments/replay/argus_replay/truth_sidecar.py`) | After the capture, seals the simulator's true path **beside** the recording in `<data>/evaluation/truth/<recording>/`, never inside it. The archive manifest keeps only its hash. See *The sealed true path*. |
| `experiments/evaluation/slam_score.py` + `slam_metrics.py` | `score`: one recording, any number of estimator run folders, one JSON per run plus `px4-reference.json`. `summarize`: per-recording tables with the spread over the replays. |
| `experiments/evaluation/slam_pilot.py sample` | One CPU/RAM/GPU sampling method for every estimator (below). |
| `experiments/evaluation/scripts/evl01_flight.sh` | One recording flight: stack, recorder with `--with-init-refs --with-truth`, mission, route check and operator approval, acceptance printout. |
| `experiments/evaluation/scripts/evl01_build_adapters.sh` | Builds the ARGUS adapters (`argus_slam_msgs`, `argus_slam`) from this checkout into `~/argus-deps/evl01/argus_install`. The estimators are #91's and #99's builds, unchanged. |
| `experiments/evaluation/scripts/evl01_replays.sh` | For one recording: 3 replays per estimator (ORB-SLAM3, then VINS-Fusion, repeated), each alone under the heavy-job lock with the sampler; deletes delivery logs; then scores. |

**Reused, with one small option:** #91's `run_adapter.sh replay` already takes `ARGUS_SLAM_INSTALL` (#97); #99's `run_replay.sh` now takes it too (default unchanged), and both record it in `run.json`. The installs in `~/argus-deps/{orbslam3,vins-fusion}/argus_install` predate main's adapter sources (they differ in `alignment.py`, `records.py` and the VINS node), so the pilot builds its own install from this checkout instead of changing the shared ones. `evl01_replays.sh` refuses an install that differs from the checkout, so each run's `wrapper_sha256` describes the code that ran.

## The sealed true path

- **Source.** PX4 v1.17's Gazebo bridge subscribes to the world's pose topic only to republish the vehicle model's pose for logging: `vehicle_local_position_groundtruth` (world position, NED) and `vehicle_attitude_groundtruth` (FRD body in NED). The SITL logger records both at about 50 Hz. The recorder reads them from the run's flight log after landing, so the flight carries no extra subscriber or load, and the truth never reaches ROS, DDS or the bag.
- **Clock.** Both topics are stamped with PX4's clock. In lockstep, PX4 sets its clock from Gazebo's simulation clock, so `t_us × 1000` is the recording's simulation time. On `slm01-perim-1`, the recorded references' PX4 stamps equal the simulation clock at their receipt: median 0 ms, max 40 ms of receipt delay over 4,219 samples. The bridge stamps a pose when it receives it, at most one 4 ms physics step late.
- **Frame.** The true positions are Gazebo world coordinates. The mission frame is PX4's local frame. The scorer places PX4's local origin in the world from the two geodetic references the log holds: the bridge's first NavSat fix of the vehicle and PX4's own origin. On `slm01-perim-1` they are 1.8 cm apart.
- **Files** (read-only): `true-path.jsonl`, `px4-reference.jsonl` (PX4's EKF estimate, labelled **reference**, not truth) and `true-path.json` (sources with their hashes, frames, both geodetic references, file hashes).
- **Seal.** `manifest.json` → `evaluator_truth.sidecar_sha256` is the SHA-256 of `true-path.json`. The scorer refuses a sidecar whose hash, recording ID or file hashes do not match. The recording attempt keeps the sidecar's status, hash and sample counts, never its path. A requested true path that cannot be written fails the recording, with the reason.

**Isolation (static and functional guards, in `bash scripts/check`):**
- `experiments/evaluation/tests/test_slam_truth_isolation.py`:
  - no SLAM, replay or runtime code names the sidecar's location (`evaluation/truth`), its files (`true-path`), PX4's logged truth topics (`_groundtruth`) or the writer module, except the writer itself and the recorder's call of it;
  - across `apps`, `packages`, `runtime`, `experiments`, `simulation`, `scripts` and `docker`, only the writer, the recorder, the scorer and the flight script's acceptance listing name them;
  - the startup alignment refuses a sidecar path as a reference;
  - the scorer's import closure holds no detector, depth, memory, VLM, fleet, backend or contracts module; statically it imports only the standard library, NumPy, `argus_slam.common` and the writer's layout constants.
- The online answer-key guard (`simulation/tests/test_flood_scene.py`) was **extended**: `evaluation/truth` and `true-path` are now forbidden in every online path, beside the existing simulator truth topics.
- `experiments/replay/tests/test_truth_sidecar.py`: with the sidecar directory made unreadable (`chmod 0`), `verify` and an in-process replay of the archive still succeed. The archive's manifest, attempt and index name no sidecar file, path or truth topic.

## Scoring conventions

| Item | Convention |
|---|---|
| Frame | Mission frame: ENU, PX4's local origin; the body is FLU `base_link`. Each estimator's poses are of a rig frame (`left_camera_optical` for ORB-SLAM3, `stereo_imu` for VINS-Fusion); the scorer takes that frame from the records and the extrinsic from the recording's `calibration.json`. |
| Time | Simulation time. An estimate is compared with the true pose at its capture time, interpolated between true samples at most 100 ms apart; elsewhere the truth is missing, which is counted separately and is not an estimator failure. |
| Evaluated interval | The flight: from the first to the last true height at least 0.5 m above the first second's ground level (the alignment's takeoff rule). |
| **Causal (as available)** | Every pose sample as published in flight, placed in the mission frame with the alignment version available at its availability time, against the truth at its capture time. Before an alignment exists, a position is unresolved. |
| **Final** | Every capture's last corrected pose, applying all records as a memory worker would, in the aligned session. Reported with a best-fit rotation and translation (Kabsch, **never scale**), and also in the mission frame under the latest alignment version. |
| ATE | Per-position 3D error: RMSE, mean, median, p95 and max, plus its horizontal and vertical parts. The causal ATE is also split by tracking status (`tracking`, `degraded`). |
| RPE | Over 1 m and 5 m of **true** travel: from each estimate to the first estimate at least that far along the true path. A pair is skipped and counted if the true path between them exceeds 1.5 × the distance, so it never spans a gap. Error: the translation (m) and rotation (deg) difference of the relative motions in the earlier body frame; drift = translation error per metre. Computed on the final history and on the samples as published. |
| Coverage | Two consecutive positions at most 0.5 s apart cover the time between them; the interval's ends count when a position lies within 0.5 s of them. This is a reporting convention, not a pass mark. VINS-Fusion estimates every second frame (10 Hz), which the convention covers. |
| Failures | Every uncovered stretch is a failure period with its start, end, duration, recovery and reason, built from the alignment state and the estimator's own status events. They are **never dropped**. The startup period before the first alignment is marked as startup and still counts as failure time. |
| Alignment | The run's own `alignments.jsonl` (ORB-SLAM3 aligns online). The VINS-Fusion adapter has no online aligner, so its versions are **recomputed causally** from the run's inputs: the recording's PX4 references and the records in production order, through the same shared aligner, with initialization at the first status that leaves `initializing` (#99's offline rule). They are labelled as recomputed. |
| Initialization error | Each run's v1 against a fit of the same window's estimates to the true path (yaw and translation, no scale): yaw error and translation difference. Plus v1's residual against PX4's references, as the aligner measured it. |
| Latency | Capture to pose availability (simulation time) and its growth over the run; the adapters' declared processing time and correction delay; revision batches by kind and cause; the optimizations with their availability times. |
| Resources | `slam_pilot.py sample`, 1 s period, on the run script's process tree: CPU % of one core and RSS of the estimator's processes (nodes and adapter), the replay publisher separately, machine MemAvailable and swap, and the GPU's utilization and used memory through `nvidia-smi` (machine-wide; neither estimator uses the GPU). |
| Pacing | The #89 replay attempt: status, achieved rate, maximum lateness, queue depth, messages, and the manifest hash it replayed. |
| Traceability | Each score holds the run's `run.json`/`run-end.json`, the estimator declaration (pipeline, upstream reference, config and wrapper hashes, clock), the records' hash, the recording manifest's and the true path's hashes, and the scorer's commit and file hashes. The summary checks that every replay read the same sealed manifest. |

## Controlled checks (fixtures; not estimator evidence)

`experiments/evaluation/tests/test_slam_score.py`: every expected number is derived by hand from the fixture's construction.
- PX4 attitude to the FLU body in ENU (level east is the identity; nose up 10° heading north), and the mission origin from two geodetic references.
- ATE of a constant offset. The rigid fit recovers a rotation and translation exactly. A 10 % scale error on a 10 m circle leaves exactly 1 m at every point, so fitting scale would hide it, and the fit does not.
- RPE: a 2 % scale drift gives 2 cm over 1 m and 10 cm over 5 m; a rigid transform of the whole path gives zero; a heading drift of 1° per metre gives 5° over 5 m; pairs never span a gap.
- Coverage and failures: a 2.05 s loss is one recovered failure period; a loss until the end never recovers; the startup counts.
- One synthetic run end to end, with a sealed true path from a synthetic flight log and PX4's origin 0.58 m from the world origin. Its map is turned by 0.7 rad and shifted; it is lost for 1 s; online v1 is 0.3 m off and v2, 9 s later, exact. The scorer gives 346 resolved and 200 unresolved samples, a causal RMSE of 0.3 × √(160/346) m, two failure periods (startup, then the recovered loss), zero final error with the map's yaw recovered by the fit, a v1 translation error of 0.3 m and the sampler's CPU/GPU means.
- Without an online log, the alignment is recomputed causally from the references; without references, every position stays unresolved and the final accuracy is still scored. PX4's estimate 0.1 m off is scored as 0.1 m, labelled reference. A sidecar that does not match the recording's seal is refused.

**Development check on real data (not evidence).** Before any new recording, the scorer ran on two existing replays of `slm01-perim-1`: #91's `perim-1` (ORB-SLAM3, before the alignment re-fit) and #99's `perim-2` (VINS-Fusion). The true path for this check was extracted from that recording's kept flight log into scratch, not sealed beside it. Results: ORB-SLAM3 causal RMSE 3.58 m (its only alignment version predates inertial BA 2, as #91 found), final best-fit RMSE 0.23 m; VINS-Fusion causal 0.96 m, final 0.23 m; PX4's estimate 0.21 m. These only show that the pipeline runs end to end on real records. They are not pilot results.

## Recording flights (flown by the machine tab; all four accepted)

Four flights over demo-zone-a in `argus_flood`, one SITL stack each, all with PX4 references (`--with-init-refs`) and the sealed true path (`--with-truth`):

| Flight | Recording | Pattern | Height | Speed | Waypoints | Zone catalog |
|---|---|---|---|---|---|---|
| `lawn5` | `evl01-lawn5-1` | the zone's lawnmower | 5 m | 2 m/s | 12 | as committed |
| `perim5` | `evl01-perim5-1` | perimeter sweep, one lap | 5 m | 2 m/s | 7 | as committed |
| `loop5` | `evl01-loop5-1` | perimeter sweep, two laps | 5 m | 1 m/s | 11 | recording-only copy: `cruise_speed_m_s` 1.0, `laps` 2 (#91's approach) |
| `perim8` | `evl01-perim8-1` | perimeter sweep, one lap | 8 m (person-search height) | 2 m/s | 7 | recording-only copy: `route.altitude_m` 8.0 |

**Run each flight** from this worktree (the recorder's `--with-truth` is on this branch), on the reference laptop, alone:

```bash
cd /home/pandan/ARGUS-worktrees/100-slam-comparison
git pull --ff-only                    # the pushed branch head
ps -eo pid,args | grep -E "bin/px4 |gz sim|colcon|cmake|cc1plus|vins|orbslam|argus-detect|argus-depth|argus-vlm" | grep -v grep
                                      # must print nothing
df -h /mnt/c | tail -1                # needs more than 5.5 GB free
flock /home/pandan/.local/share/argus-watch/heavy.lock \
  ~/.local/share/argus-watch/isolated.sh experiments/evaluation/scripts/evl01_flight.sh lawn5
# then, one at a time, the same for perim5, loop5 and perim8
```

- `flock` holds the shared heavy-job lock for the whole flight. `isolated.sh` runs the stack and the recorder in the loopback-only network namespace, with `uv` called directly.
- The script refuses if another heavy job runs, if it is not isolated, or if any of its outputs exists.
- It prints the compiled route and checks it against the table above, then asks **"approve and dispatch the route above? [y/N]"**. That is the operator's approval. With `EVL01_APPROVE_CHECKED_ROUTE=1` the explicit route check replaces the prompt, as #91's loop-closure flight did.
- The recorder stops 3 s after landing and disarming; the script then stops the stack and prints the acceptance checks.
- Expected duration: about 4–6 minutes of wall time per flight (stack start-up, about 1.5 min of flight, or 3.5 min for `loop5`, and teardown). Expected size: about 110–310 MB per recording.

**Accept a recording only if** the printout shows all of these:
- `verdict: accepted` (checks (a)–(c));
- `init_local_position listed: True` and a non-zero `message_count` for `vehicle_local_position_v1` in the bag;
- `true path: written` with a sample count, and the manifest hash present (not `MISSING`);
- the three sidecar files.

Also check, from `runs/evl01-<flight>-rec-1/evl01-mission.json` and the executor trace, that the route flown was the one checked (for `loop5`, both laps).

## Replays and scoring (after the recordings)

```bash
cd /home/pandan/ARGUS-worktrees/100-slam-comparison
flock /home/pandan/.local/share/argus-watch/heavy.lock experiments/evaluation/scripts/evl01_build_adapters.sh
for r in lawn5 perim5 loop5 perim8; do
  experiments/evaluation/scripts/evl01_replays.sh /home/pandan/ARGUS/data/replay/evl01-$r-1
done
uv run --frozen python experiments/evaluation/slam_score.py summarize \
  /home/pandan/ARGUS/data/evaluation/evl01/evl01-* --out /home/pandan/ARGUS/data/evaluation/evl01/summary
```

VINS-Fusion runs as configured: upstream `multiple_thread: 1`, so every second 20 Hz frame is estimated, with `loop_fusion` on.

## Results

Replays at `3f663c9` (this branch with main merged, clean tree), adapters built from that commit into `~/argus-deps/evl01/argus_install`. Each replay ran alone under the shared heavy-job lock after the `ps` check; several waited for other agents' jobs (#94's VLM, #95's detector and #151's ORB-SLAM3 runs). Scores: `data/evaluation/evl01/<recording>/`; summary: `data/evaluation/evl01/summary/`.

_DEVELOPMENTAL pilot (M2-EVL01, #100): reported without pass/fail thresholds and without a winner; pipeline selection is #111, and formal RQ1-RQ3 scoring is M5 work._

#### evl01-lawn5-1

6 replays of recording `0350ba28-3057-465d-b124-bf104ffcd6c3`; every replay read the same sealed manifest: yes.

| Measure | orbslam3-a (n=3) | vins-fusion-a (n=3) | px4-reference (n=1) |
|---|---|---|---|
| causal ATE RMSE (m) | 1.28 [0.917–1.49] | 0.851 [0.842–0.856] | 0.217 |
| causal ATE p95 (m) | 2.09 [1.45–2.47] | 1.34 [1.31–1.36] | 0.302 |
| causal coverage | 0.78 [0.78–0.78] | 0.855 [0.854–0.855] | 1 |
| causal coverage after v1 | 1 [1–1] | 1 [1–1] | — |
| failure periods after startup | 0 [0–0] | 0 [0–0] | 0 |
| longest failure after startup (s) | 0 [0–0] | 0 [0–0] | 0 |
| final ATE RMSE, best fit (m) | 0.112 [0.0786–0.141] | 0.183 [0.178–0.193] | 0.217 |
| final ATE RMSE, latest alignment (m) | 1.08 [0.805–1.22] | 0.792 [0.784–0.796] | — |
| final coverage | 0.964 [0.964–0.964] | 1 [1–1] | 1 |
| RPE 1 m, final (m) | 0.0632 [0.0503–0.0737] | 0.0322 [0.0318–0.033] | — |
| RPE 5 m, final (m) | 0.103 [0.083–0.117] | 0.0794 [0.0793–0.0794] | — |
| RPE 5 m, final (deg) | 0.133 [0.0828–0.16] | 0.952 [0.951–0.953] | — |
| RPE 1 m, as published (m) | 0.274 [0.148–0.387] | 0.0338 [0.0334–0.0348] | 0.0749 |
| RPE 5 m, as published (m) | 0.802 [0.361–1.22] | 0.0816 [0.0816–0.0817] | 0.288 |
| alignment v1 residual vs PX4 (m) | 1.19 [0.502–1.91] | 0.283 [0.282–0.283] | — |
| alignment v1 yaw error vs truth (deg) | -0.952 [-1.04–-0.85] | -3.08 [-3.1–-3.08] | — |
| alignment versions | 43 [37–46] | 2 [2–2] | — |
| capture to pose median (ms) | 20 [20–20] | 30.7 [28–32] | — |
| capture to pose p95 (ms) | 26.7 [24–28] | 44 [40–48] | — |
| correction delay median (ms) | 147 [141–151] | — | — |
| estimator CPU mean (% of a core) | 98.6 [96.9–99.9] | 82.5 [80.9–83.8] | — |
| estimator RSS peak (MB) | 910 [899–918] | 960 [959–961] | — |
| GPU memory used max (MB) | 556 [0–885] | 261 [0–782] | — |
| replay achieved rate | 1 [1–1] | 1 [1–1] | — |
| replay max lateness (s) | 0.0719 [0.0618–0.0784] | 0.0637 [0.0605–0.0654] | — |

#### evl01-perim5-1

6 replays of recording `fa7eada9-6da7-487a-a47d-2d0fe5ae5160`; every replay read the same sealed manifest: yes.

| Measure | orbslam3-a (n=3) | vins-fusion-a (n=3) | px4-reference (n=1) |
|---|---|---|---|
| causal ATE RMSE (m) | 1.01 [0.824–1.22] | 1.01 [1.01–1.01] | 0.214 |
| causal ATE p95 (m) | 1.43 [1.13–1.78] | 1.25 [1.25–1.25] | 0.308 |
| causal coverage | 0.711 [0.709–0.711] | 0.811 [0.811–0.811] | 1 |
| causal coverage after v1 | 1 [1–1] | 1 [1–1] | — |
| failure periods after startup | 0 [0–0] | 0 [0–0] | 0 |
| longest failure after startup (s) | 0 [0–0] | 0 [0–0] | 0 |
| final ATE RMSE, best fit (m) | 0.299 [0.21–0.354] | 0.333 [0.333–0.333] | 0.159 |
| final ATE RMSE, latest alignment (m) | 0.961 [0.807–1.11] | 0.921 [0.921–0.922] | — |
| final coverage | 0.95 [0.95–0.95] | 1 [1–1] | 1 |
| RPE 1 m, final (m) | 0.0627 [0.0536–0.0713] | 0.0428 [0.0427–0.0428] | — |
| RPE 5 m, final (m) | 0.139 [0.129–0.145] | 0.138 [0.138–0.138] | — |
| RPE 5 m, final (deg) | 0.117 [0.107–0.127] | 2.08 [2.08–2.08] | — |
| RPE 1 m, as published (m) | 0.16 [0.145–0.175] | 0.0456 [0.0456–0.0457] | 0.0743 |
| RPE 5 m, as published (m) | 0.386 [0.339–0.421] | 0.141 [0.141–0.141] | 0.265 |
| alignment v1 residual vs PX4 (m) | 0.348 [0.311–0.384] | 0.397 [0.397–0.397] | — |
| alignment v1 yaw error vs truth (deg) | -0.674 [-0.799–-0.564] | -2.35 [-2.35–-2.35] | — |
| alignment versions | 16 [15–18] | 2 [2–2] | — |
| capture to pose median (ms) | 20 [20–20] | 28 [28–28] | — |
| capture to pose p95 (ms) | 24 [20–28] | 36 [36–36] | — |
| correction delay median (ms) | 139 [133–147] | — | — |
| estimator CPU mean (% of a core) | 83 [77.7–89.7] | 62.7 [61.8–64.1] | — |
| estimator RSS peak (MB) | 813 [807–818] | 894 [893–895] | — |
| GPU memory used max (MB) | 0 [0–0] | 621 [0–1.34e+03] | — |
| replay achieved rate | 1 [1–1] | 1 [1–1] | — |
| replay max lateness (s) | 0.0119 [0.00831–0.0169] | 0.00583 [0.00398–0.00878] | — |

#### evl01-loop5-1

6 replays of recording `e7bd7932-06a7-4d0d-8738-3b80cef9a9f2`; every replay read the same sealed manifest: yes.

| Measure | orbslam3-a (n=3) | vins-fusion-a (n=3) | px4-reference (n=1) |
|---|---|---|---|
| causal ATE RMSE (m) | 0.5 [0.442–0.551] | 1.18 [1.15–1.19] | 0.112 |
| causal ATE p95 (m) | 0.748 [0.69–0.822] | 1.84 [1.79–1.88] | 0.151 |
| causal coverage | 0.892 [0.892–0.892] | 0.938 [0.938–0.938] | 1 |
| causal coverage after v1 | 1 [1–1] | 1 [1–1] | — |
| failure periods after startup | 0 [0–0] | 0 [0–0] | 0 |
| longest failure after startup (s) | 0 [0–0] | 0 [0–0] | 0 |
| final ATE RMSE, best fit (m) | 0.0844 [0.0528–0.113] | 0.417 [0.397–0.429] | 0.0752 |
| final ATE RMSE, latest alignment (m) | 0.48 [0.432–0.526] | 1.14 [1.11–1.16] | — |
| final coverage | 0.971 [0.971–0.971] | 1 [1–1] | 1 |
| RPE 1 m, final (m) | 0.0227 [0.0183–0.0287] | 0.0265 [0.0261–0.0269] | — |
| RPE 5 m, final (m) | 0.0608 [0.0431–0.0724] | 0.0797 [0.0793–0.0802] | — |
| RPE 5 m, final (deg) | 0.101 [0.0623–0.135] | 0.877 [0.863–0.901] | — |
| RPE 1 m, as published (m) | 0.0615 [0.0432–0.0945] | 0.0277 [0.0274–0.028] | 0.0476 |
| RPE 5 m, as published (m) | 0.111 [0.0828–0.145] | 0.0807 [0.0803–0.0813] | 0.151 |
| alignment v1 residual vs PX4 (m) | 0.117 [0.107–0.125] | 0.207 [0.206–0.208] | — |
| alignment v1 yaw error vs truth (deg) | -1.88 [-1.9–-1.87] | -4.35 [-4.37–-4.35] | — |
| alignment versions | 40 [39–41] | 2 [2–2] | — |
| capture to pose median (ms) | 20 [20–20] | 29.3 [28–32] | — |
| capture to pose p95 (ms) | 24 [20–28] | 50.7 [36–80] | — |
| correction delay median (ms) | 142 [140–143] | — | — |
| estimator CPU mean (% of a core) | 110 [108–111] | 81.8 [80.2–84.4] | — |
| estimator RSS peak (MB) | 1.21e+03 [1.21e+03–1.21e+03] | 1.38e+03 [1.37e+03–1.38e+03] | — |
| GPU memory used max (MB) | 0 [0–0] | 0 [0–0] | — |
| replay achieved rate | 1 [1–1] | 1 [1–1] | — |
| replay max lateness (s) | 0.0751 [0.00702–0.192] | 0.0495 [0.00467–0.134] | — |

#### evl01-perim8-1

6 replays of recording `1388ed18-98cb-416b-8d69-2f82914e0188`; every replay read the same sealed manifest: yes.

| Measure | orbslam3-a (n=3) | vins-fusion-a (n=3) | px4-reference (n=1) |
|---|---|---|---|
| causal ATE RMSE (m) | 1.01 [0.937–1.09] | 9.47e+05 [9.17e+05–9.8e+05] | 0.197 |
| causal ATE p95 (m) | 1.7 [1.52–1.88] | 1.52e+06 [1.46e+06–1.59e+06] | 0.304 |
| causal coverage | 0.485 [0–0.727] | 0.822 [0.79–0.845] | 1 |
| causal coverage after v1 | 0.667 [0–1] | 0.983 [0.949–1] | — |
| failure periods after startup | 0 [0–0] | 0.333 [0–1] | 0 |
| longest failure after startup (s) | 0 [0–0] | 0.833 [0–2.5] | 0 |
| final ATE RMSE, best fit (m) | 0.0539 [0.0424–0.072] | 5.13e+05 [4.98e+05–5.35e+05] | 0.153 |
| final ATE RMSE, latest alignment (m) | 0.725 [0.34–0.956] | 8.73e+05 [8.52e+05–9.04e+05] | — |
| final coverage | 0.689 [0.185–0.941] | 1 [1–1] | 1 |
| RPE 1 m, final (m) | 0.0392 [0.0322–0.0508] | 3.24e+04 [2.94e+04–3.76e+04] | — |
| RPE 5 m, final (m) | 0.0794 [0.0547–0.124] | 9.51e+04 [8.85e+04–1.02e+05] | — |
| RPE 5 m, final (deg) | 0.141 [0.0732–0.243] | 131 [130–131] | — |
| RPE 1 m, as published (m) | 0.199 [0.0874–0.418] | 3.42e+04 [3.11e+04–3.99e+04] | 0.0691 |
| RPE 5 m, as published (m) | 0.48 [0.21–0.97] | 9.62e+04 [8.99e+04–1.04e+05] | 0.255 |
| alignment v1 residual vs PX4 (m) | 0.309 [0.291–0.319] | 4.13e+04 [3.91e+04–4.24e+04] | — |
| alignment v1 yaw error vs truth (deg) | -1.7 [-1.79–-1.56] | 1.98 [-42.4–90.7] | — |
| alignment versions | 10.7 [1–16] | 6.33 [2–15] | — |
| capture to pose median (ms) | 20 [20–20] | 24 [24–24] | — |
| capture to pose p95 (ms) | 41.3 [24–72] | 131 [28–200] | — |
| correction delay median (ms) | 117 [112–124] | — | — |
| estimator CPU mean (% of a core) | 72.8 [43.6–88.6] | 71.8 [70.1–73.5] | — |
| estimator RSS peak (MB) | 803 [707–851] | 656 [652–661] | — |
| GPU memory used max (MB) | 746 [0–1.12e+03] | 373 [0–1.12e+03] | — |
| replay achieved rate | 1 [1–1] | 1 [1–1] | — |
| replay max lateness (s) | 0.0097 [0.0055–0.0173] | 0.00934 [0.00503–0.0149] | — |

Cells: mean [min–max] over the replays; — not applicable or not available.

### Findings (developmental, no winner)

- **Identical input.** Every replay of a recording read the same sealed manifest (checked by the summary).
- **Pacing.** All 24 replays completed at an achieved rate of 1.0. The largest lateness was 0.19 s (ORB-SLAM3 on `loop5` r1), below #89's 0.25 s failure limit. No replay failed on pacing.
- **ORB-SLAM3 crashed in `perim8` r3.** The node exited with SIGSEGV (139) at 66.7 s of simulation time, just after its first inertial BA and before its alignment window closed; the replay itself completed. The adapter reported the estimator `unavailable` ("node stopped without its end record"). These replays used adapters built from `3f663c9`, before #151's input-gap guard merged (PR #155); whether #151 covers this crash is not established. Scored as it happened: causal coverage 0, final coverage 0.185, and one failure period from takeoff to landing, not recovered. Its causal ATE has no samples, so the `perim8` ORB-SLAM3 causal ATE cell averages r1 and r2 only. #91's `loop-1` also saw a SIGSEGV (in `Tracking::PredictStateIMU`); whether this is the same fault is not measured.
- **VINS-Fusion diverged on all three `perim8` replays.** Its first pose after takeoff (50.9 s) is already about 75 km from the origin, and its positions reach about 1,650–1,830 km by landing, while it reports `tracking`/`degraded` with 11–17 tracked features. Upstream VINS-Fusion's failure detection is disabled, so it never resets. The errors (about 10⁶ m) are real and kept; nothing is dropped. The cause is not measured: its ground phase (initialized at 28.2 s, lost until takeoff at 52.0 s) is like that of the three 5 m recordings, where it did not diverge. The three replays diverge the same way (VINS-Fusion is nearly deterministic on replay). Related follow-up: #156 (VINS-Fusion adapter reports divergence after input gaps).
- **Causal against final.** Where both run, their final histories fit the true path to 0.04–0.43 m with a rigid fit, but their positions as available in flight are 0.4–1.5 m off in the mission frame. The gap is the startup alignment: it fits yaw and translation only (ADR 0026), and its v1 yaw is 0.6–1.9° (ORB-SLAM3) and 2.3–4.4° (VINS-Fusion, 5 m recordings) off the truth. ORB-SLAM3's final map is also tilted 1.8–3.6° from gravity on `lawn5`, which shows up as vertical error under the yaw-only alignment.
- **Coverage.** Apart from the two failures above, no failure period after startup in any replay. The startup period (until the first alignment version) is 11–29 % of the flight for ORB-SLAM3 and 6–19 % for VINS-Fusion; ORB-SLAM3 has no position for the first 2–3 s of each flight, so its final coverage is 0.94–0.97 when it runs through.
- **Spread.** ORB-SLAM3 varies between replays of the same input (causal RMSE 0.92–1.49 m on `lawn5`); VINS-Fusion is nearly deterministic.
- **RPE.** As published, ORB-SLAM3's RPE includes its corrections (inertial BAs move earlier samples), so it is larger than its final RPE. VINS-Fusion's final history mixes refined keyframes with raw samples, which shows as about 1–2° of rotation RPE on the 5 m recordings.
- **Loop closure: none** in any of the 24 replays, including the three `loop5` replays per estimator. ORB-SLAM3's global corrections were its inertial initialization stages; VINS-Fusion made only incremental keyframe revisions. The same finding as #91 and #99.
- **Latency and resources.** Capture to pose: ORB-SLAM3 20 ms median, VINS-Fusion 24–32 ms. ORB-SLAM3 about 73–111 % of one core and 0.8–1.2 GB peak RSS; VINS-Fusion 62–84 % and 0.65–1.4 GB. The GPU numbers are machine-wide and come from other agents' jobs; neither estimator uses the GPU.
- **PX4's estimate** (reference, not truth): 0.11–0.22 m on every recording.

**Recording notes (machine tab, for the record):** 2 of the 6 recording attempts were rejected by check (b) for IMU gaps (machine stalls of about 2 s) with no VLM running. #94's live flights on the same machine also saw near-total simulator stalls (minimum RTF about 0). The four accepted recordings had no freeze in their capture windows (mean RTF 1.0).

## Acceptance (current)

| Criterion | Status |
|---|---|
| Both configured primary pipelines process the identical checked recording; ATE/RPE conventions, tracking coverage/recovery and failure periods are explicit | **Met:** both pipelines replayed each of the four sealed recordings 3 times (24 replays), checked by manifest hash. Conventions above; coverage, recovery and every failure period are in each score, including ORB-SLAM3's crash and VINS-Fusion's divergence on `perim8`. |
| Latency, correction delay, CPU/RAM/GPU, pacing and initialization/alignment evidence traceable to source versions and clocks | **Met:** each score holds them with the run's commit, adapter install, upstream/config/wrapper hashes and clocks. VINS-Fusion's adapter declares no correction delay (unavailable). |
| Evaluator truth/IDs inaccessible to operational replay/SLAM inputs; known-error analytical fixtures verify the metric calculations | **Met (controlled):** sealed sidecar outside the archive, hash-only manifest, guard tests and the online guard extended; fixtures above. |
| No detector/depth/person-storage/memory/VLM/training/fleet/full-M2-QA/final-protocol prerequisite | **Met by construction:** the scorer's import closure is checked by a test; the inputs are raw recordings and the SLAM records. |
| Pilot thresholds/results labelled developmental; full scoring and the formal protocol remain M5 | **Met:** every score and summary carries the developmental label; there are no thresholds and no winner. |

## Clean-up (owner decision)

**Done on 2026-12-11**, after the four new recordings were accepted and #147 (stereo matcher v2) had finished its runs. Deleted the old recordings without a true path and their SITL run folders:
- `data/replay/rep05-dev-1` (146 MB), `slm01-perim-1` (135 MB) and `slm01-loop-1` (354 MB);
- `data/runs/rep05-dev-1` (55 MB), `slm01-perim-rec-1` (23 MB) and `slm01-loop-rec-1` (5.7 MB).

Their logs (`*.log`, `*.out`) and the #91/#99 run folders and analyses stay. The four new recordings and their true paths are kept for now. After each replay, its delivery log was deleted and ORB-SLAM3's native batches were gzipped.

## Limits

- Recordings only, one UAV, one scene; no live estimator runs.
- The true path comes from PX4's flight log, which covers arm to disarm. The evaluated interval is the flight, so the time on the ground before arming has no truth and is not scored.
- PX4's estimate is GNSS-aided and is a reference, not a candidate.
- Three replays per estimator show replay-to-replay spread on the same input, not flight-to-flight variation.
