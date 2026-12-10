# M2-EVL01 evidence: early paired raw-stream localization pilots (RQ1, developmental)

Issue: [#100](https://github.com/Pandannnnn/ARGUS/issues/100). The contract is the owner-approved grill outcome of 2026-12-10 ([comment](https://github.com/Pandannnnn/ARGUS/issues/100#issuecomment-7583631373)). It builds on #89 (raw record/replay), #91 (ORB-SLAM3 adapter) and #99 (VINS-Fusion adapter). Recordings, true paths, run folders and scores stay in the git-ignored `data/`.

**Every result here is DEVELOPMENTAL.** There are no pass/fail thresholds and no winner; pipeline selection is #111, and full RQ1–RQ3 scoring with a frozen protocol is M5 work.

**Status (2026-12-10):**
- **Done:** the truth sidecar option on #89's recorder, the guard tests, the estimator-neutral scorer with its known-error fixtures, the common resource sampler, and the scripts for the flights and the replays.
- **Prepared, not flown:** the four recording flights (*Recording flights*).
- **Pending:** the 24 replays, their scores and the results.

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

## Recording flights (prepared for the machine tab; not flown yet)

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

**Pending:** the four recordings, the 24 replays and their scores.

## Acceptance (current)

| Criterion | Status |
|---|---|
| Both configured primary pipelines process the identical checked recording; ATE/RPE conventions, tracking coverage/recovery and failure periods are explicit | Conventions, coverage, recovery and failure periods: **implemented and checked by fixtures**. Identical recording: the summary checks every replay's manifest hash. Real replays **pending**. |
| Latency, correction delay, CPU/RAM/GPU, pacing and initialization/alignment evidence traceable to source versions and clocks | **Implemented** (scores and the common sampler). Real numbers **pending**. |
| Evaluator truth/IDs inaccessible to operational replay/SLAM inputs; known-error analytical fixtures verify the metric calculations | **Met (controlled):** sealed sidecar outside the archive, hash-only manifest, guard tests and the online guard extended; fixtures above. |
| No detector/depth/person-storage/memory/VLM/training/fleet/full-M2-QA/final-protocol prerequisite | **Met by construction:** the scorer's import closure is checked by a test; the inputs are raw recordings and the SLAM records. |
| Pilot thresholds/results labelled developmental; full scoring and the formal protocol remain M5 | **Met:** every score and summary carries the developmental label; there are no thresholds and no winner. |

## Clean-up (owner decision)

The old recordings without a true path (`data/replay/rep05-dev-1`, `slm01-perim-1`, `slm01-loop-1`) and their SITL run folders (`data/runs/rep05-dev-1`, `slm01-perim-rec-1`, `slm01-loop-rec-1`) are deleted once the four new recordings are accepted. #147 (stereo matcher v2) has finished its runs on `slm01-perim-1` and `rep05-dev-1` (coordinator, 2026-12-10), so acceptance is the only remaining condition.

## Limits

- Recordings only, one UAV, one scene; no live estimator runs.
- The true path comes from PX4's flight log, which covers arm to disarm. The evaluated interval is the flight, so the time on the ground before arming has no truth and is not scored.
- PX4's estimate is GNSS-aided and is a reference, not a candidate.
- Three replays per estimator show replay-to-replay spread on the same input, not flight-to-flight variation.
