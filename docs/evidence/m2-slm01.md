# M2-SLM01 evidence: ORB-SLAM3 stereo-inertial adapter and corrected history

Issue: [#91](https://github.com/Pandannnnn/ARGUS/issues/91). The contract is the owner-approved grill outcome of 2026-12-06 ([comment](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7456374896)). It builds on #90 (ORB-SLAM3 feasibility, [M3-ORB01](m3-orb01.md)) and shares the estimator-neutral pieces of #99 (VINS-Fusion integration). Run outputs stay in the git-ignored `data/slam/slm01/`.

**Status:**
- **Done:** the adapter is built and checked by controlled tests, and replayed on the accepted #89 recording `rep05-dev-1`: one nominal run, two labelled camera-blackout fault copies (4 s and 5 s) and one induced active-map reset.
- **Prepared, not run:** the perimeter-sweep recording (`--with-init-refs`) and the live SITL flight with ORB-SLAM3 online. #126 (search patterns) is now merged, so both are unblocked; they run in the machine tab. Their exact steps and pass marks are under *Live steps*.

Machine: the owner's reference laptop (8 GB WSL2, 8 logical CPUs), shared with other agents. Every heavy job ran alone under the shared lock. No simulator ran for the replays.

## What exists

- **`argus_slam.orbslam3`** (`runtime/ros2_ws/src/argus_slam`, entry point `orbslam3_adapter`), beside `argus_slam.vins_fusion` on the shared `argus_slam.common`:
  - it normalizes ORB-SLAM3's native history into the common records (`EstimatorDeclaration`, `PoseSample`, `PoseRevisionBatch`, `SessionEvent`, `EstimatorMeasurement`);
  - it publishes them on `/uav_1/slam/records` (`argus_slam_msgs/SlamRecord`; declaration latched) and writes them to `records.jsonl` in the run folder.
- **The ORB-SLAM3 node** is #90's `argus_orbslam3_probe` with the #91 changes:
  - it publishes its pose, batch, event and resources lines on one ordered topic (`/orbslam3/argus_native`, each with a counter `n`), and the JSONL files stay as the native audit copy;
  - a pose line is written under the same lock as the history reads, so a capture's sample always precedes any batch that contains it;
  - it counts received, dropped and unpaired images;
  - SIGINT/SIGTERM keep its ROS context alive until the final histories are out;
  - `System::Reset()` is refused (it segfaults in stereo-inertial mode, M3-ORB01) unless `diagnostic_full_reset:=true`.
- **Shared, estimator-neutral additions** (in `argus_slam.common`; #99's PR touches the same package):
  - `records.py`: an optional `parent_frame` per pose, and `RecordFactory.basis_frame()` for estimators whose map changes basis;
  - `admission.py`: poses are compared through declared rebases, so a pure change of basis is not counted as a correction;
  - **`aligner.py` (new):** the online startup alignment. It applies #99's window rule (`alignment.py`) to PX4 local-position run inputs and freezes the result in `alignment.json`.
- **Tools:**
  - `experiments/slam/orbslam3/scripts/run_adapter.sh` (`replay` in domain 89 at 1×, or `live` beside SITL);
  - `slm01.py` (`wrapper-hash`, `upstream-ref`, `analyze`, `pass-marks`) and `slm01_analysis.py`;
  - `build.sh` also builds the node into `~/argus-deps/orbslam3/node_ws` and the adapter into `~/argus-deps/orbslam3/argus_install`.

**Versions** (each run's `run.json` and the declaration record):
- upstream `UZ-SLAMLab/ORB_SLAM3@4452a3c4ab75` + 5 ARGUS patches (tree `f83934d12f3c`), GPLv3;
- vocabulary and platform as pinned in [`pins.json`](../../experiments/slam/orbslam3/pins.json);
- settings `sha256:b68bc06f…4966` (rep05 calibration, `IMU.fastInit: 1`);
- wrapper `sha256:d5305c0a…9700` (patches, node source, adapter and common sources, message);
- `nominal-1`, `blackout-1` and `blackout-2` ran at ARGUS commit `598b530` (clean tree), `reset-1` at `f2d504e`. The node binary and adapter are the same build.

## Acceptance (issue criteria)

| Criterion | Status | Evidence |
|---|---|---|
| The adapter runs on actual recorded/live sensor inputs with documented versions | **Met for recorded inputs**; live pending | Four replays of `rep05-dev-1` at 1× (achieved rate 1.0, max lateness ≤ 12 ms). Versions above. The live flight is prepared (*Live steps*). |
| A demonstrated optimization updates the correct historical capture references | **Met** | *Online corrections*: VIBA 2 (the full inertial BA) moved all 302 earlier captures, up to 2.40 m, available 12.1 s after the oldest of them. The resulting memory state equals ORB-SLAM3's history within 1 mm / 0.05°, and its final history matches ORB-SLAM3's own trajectory export within 5.8 µm. |
| Node IDs, timestamps, culled/missing references and map resets are handled explicitly | **Met** | ARGUS capture sequences with native frame and keyframe IDs kept in the native export. 774 culled keyframes were resolved through retained ancestry (1,180 captures), with 0 lost anchors. A new map is a `reset` linked to its predecessor. A capture that loses its anchor forces a complete batch (controlled test). Clocks are kept separate. |
| No latest-map-to-odom-only shortcut stands in for optimized history | **Met** | Every batch is a coherent read of the whole session under ORB-SLAM3's map lock (328 reads, 0 with a concurrent pose write), and each capture's own corrected pose is used. Admission passes on native optimizations that moved earlier captures (3 batches, all nonuniform). |
| Actual online historical corrections, validated capture-pose reconstruction, stable removed-anchor handling and explicit tracking/reset/rebase cases pass the common contract | **Met** on recorded inputs | Every record of all four runs validates against `argus_contracts` (0 invalid, 0 order errors). Rebases: exact `rebase` events per session. Resets: three in `reset-1`, one natural reset per run; see *Tracking loss and reset*. |
| Freeze external alignment after the fixed startup window; a disconnected new session remains unresolved until native recovery reconnects it | **Unresolved new sessions: met** (`reset-1`). **Alignment: implemented and controlled-tested; missing in the rep05 runs, which have no references** | The window is the owner's amended rule of 2026-12-06 (*Startup alignment*). `rep05-dev-1` was recorded without `--with-init-refs`, so every run reports `alignment_missing`; nothing was fitted from the ulog. In `reset-1` the two new sessions (854 pose samples) are `session_reset`, and no earlier capture leaks into them. The OFFLINE ulog comparison applies the same rule: session 0 aligns and resolves, and the new sessions stay unresolved. The online aligner on real references comes with the perimeter recording. |

**Verification:** contract fixtures for the history/revision semantics are the controlled tests below. The real correction example is the VIBA 2 batch. Old observation poses changed online: capture 190 is traced under *Online corrections*.

## Runs (replayed `rep05-dev-1`, demo-zone-a lawnmower at 5 m, 82.6 s, 1,618 stereo pairs)

| Run | Input | Result |
|---|---|---|
| **`nominal-1`** | accepted recording | 1,835 records (1,421 pose samples, 325 batches: 4 complete and 321 incremental; 8 session events, 80 measurements); 0 invalid; admitted |
| **`blackout-1`** | `slm01-blackout-40s4`: **FAULT TEST** copy with both cameras black for 4 s from 61.05 s (160 images zeroed), replayed `--diagnostic` | loss reported, recovered in the same map; see *Tracking loss and reset* |
| **`blackout-2`** | `slm01-blackout-40s5`: **FAULT TEST** copy, black for 5 s from 61.05 s (200 images zeroed), `--diagnostic` | loss reported, recovered in the same map at the first image after the window |
| **`reset-1`** | accepted recording; the node's `ResetActiveMap()` requested at 50.05 s (`ORB_NODE_ARGS="-p reset_after_s:=29.0"`, as M3-ORB01's `reset-active-1`), a labelled diagnostic | 1,698 records (1,303 pose samples, 294 batches, 20 session events), 0 invalid; 3 resets with disconnected new sessions; admitted. Run at merge commit `f2d504e` with only this evidence file uncommitted |

## Online corrections (`nominal-1`)

The adapter emits a **complete** batch when the causes include an inertial-initialization stage, a global or inertial BA, a loop correction or a map merge. A local-BA or culling batch is **incremental**: it lists only the captures that moved more than 1 mm or 0.05° since the adapter's last emitted pose for them. That bound keeps the log at 22 MB instead of about 190 MB of complete batches. `memory_vs_native` checks the bound: replaying the records as a memory worker would leaves every capture within **0.999 mm / 0.032°** of ORB-SLAM3's final history, with 0 missing.

| Revision | Available | Cause (native events) | Captures moved > 1 cm | Largest move | Nonuniform spread |
|---|---|---|---|---|---|
| 8 | 30.34 s | `global_optimization` (`imu_init`, with the 131° rebase) | 55 of 55 | 0.22 m / 1.41° | 0.21 m |
| 20 | 32.75 s | `global_optimization` (`inertial_ba1`) | 26 of 103 | 0.02 m | 0.02 m |
| **70** | **42.70 s** | `global_optimization` (`inertial_ba2`, the full inertial BA) | **302 of 302** | **2.40 m / 5.5°** | 0.92 m |
| 29 (largest local BA) | 34.57 s | `other` (`local_inertial_ba`, `kf_culled`) | 53 | 0.20 m | — |

**Traced capture.** Capture 190 (camera stamp 30.552 s):
- published at 30.572 s in frame `uav_1/orbslam3_a/map_s0_b1`, at (3.231, −3.068, 0.924);
- revised in revision 42 (frame `…_b2`);
- corrected by revision 70 at 42.696 s, in frame `…_b3`, to (2.091, −1.594, −0.653). That is a `reconstructed` pose anchored on capture 131, the first keyframe.

Compared through the exact rebase links, it moved **2.40 m** from revision 42, and 2.61 m from its online sample. The run did not repeat #90's numbers exactly: ORB-SLAM3 runs are not deterministic. `blackout-1`'s VIBA 2 moved at most 0.62 m, and #90 saw 1.63 m and 0.48 m.

**Rebases.** Three `Map::ApplyScaledRotation`s (30.32 s, 32.72 s, 42.64 s), each with scale 1, are `rebase` events with the exact transform between `map_s0_b<n>` frames. Admission and the memory replay compare through them, so a rebase alone moves nothing. A controlled test checks this with a 131.4° rotation.

**Loop closure: none.** `rep05-dev-1` is a lawnmower that never revisits its start, and no `loop_*`, `essential_graph`, `global_ba` or merge event occurred. Loop-correction batches map to `loop_closure`, but that mapping is controlled-test only. The perimeter-sweep recording is the planned loop opportunity. If it gives no loop, that is recorded as a finding; none is faked.

## Reconstruction

- **ORB-SLAM3's own rule** (`orbslam3_reference_keyframe/v1`): the reference keyframe's corrected pose and the relative transform stored at tracking time, through culled keyframes' frozen parent transforms.
  - The final history matches `SaveTrajectoryEuRoC` for all **1,421** captures: max **5.8e-6 m / 2.6e-5°**, float32 rounding.
  - **1,180** of those are reconstructed through culled ancestry (774 culled keyframes in the run).
- **The common rule** (`anchor_relative_odometry/v1`) on the same data, informative only. Leave-one-out over the 82 native keyframe anchors of the final state, with the tracking-time samples as odometry:
  - translation median **0.026 m**, 95th percentile 0.26 m, max 1.37 m;
  - induced location error at 20 m: median 0.025 m, 95th percentile 0.26 m.

  The adapter uses ORB-SLAM3's own rule, so these numbers do not gate it.

## Tracking loss and reset

**Natural loss (every run):** at landing, the ground has no texture.
- Tracking went `degraded` (`RECENTLY_LOST`) at 93.6 s. ORB-SLAM3 started map 1 at 98.66 s, a `reset` event linked to session 0.
- Session 0 keeps its last revision (325 batches, 1,419 captures) as final.
- No session-0 capture appears in a session-1 batch. Session 1 never re-initialized on the ground, so it has no resolved pose.

**`blackout-1` (4 s, FAULT TEST):**
- `degraded` at 61.05 s: `RECENTLY_LOST`, with 80 IMU-only pose samples reported as `degraded`.
- `tracking` again at **65.10 s, in the same map**. There was no reset: ORB-SLAM3 keeps an inertial map through up to 5 s of visual loss before it gives up.
- The only reset is the landing one. 0 new-session samples came from the fault.
- All 1,618 frames are accounted for: 1,615 processed, 3 dropped as reported pairs at 32.1 s (during VIBA 1, before the fault).

**`blackout-2` (5 s, FAULT TEST):**
- `degraded` at 61.05 s (100 IMU-only pose samples). `tracking` again at **66.05 s**, the first image after the window, in the same map.
- The only reset is again the landing one. All 1,618 frames were processed, 0 dropped.

**Finding:** no blackout in the agreed 3–5 s range makes ORB-SLAM3 reset. Its stereo-inertial tracking predicts from the IMU for up to 5 s (`RECENTLY_LOST`) before it declares the map lost. The adapter reports that loss explicitly (`degraded`, with a native reason), and those IMU-only samples are marked `degraded`, not `tracking`. `derive-fault` refuses longer blackouts, so I did not change the fault rule. The reset path is therefore shown by the induced reset below and by the natural landing reset.

**`reset-1` (induced `ResetActiveMap`, a labelled diagnostic):**

| Time | Event | Session | Pose samples | Resolution |
|---|---|---|---|---|
| 27.6 s | tracking; IMU initialization and three rebases follow | 0 | 449 | `alignment_missing` (no references) |
| 50.08 s | `reset` (native `map_cleared`, the same native map ID 0) → linked to session 0 | 1 | 208 | **`session_reset`** |
| 62.85 / 62.92 s | `degraded`, then a natural second `ResetActiveMap` (lost before VIBA 2, as in M3-ORB01) | 2 | 646 | **`session_reset`** |
| 98.61 s | `reset` (new map 1, the landing) | 3 | 0 | — |

- Native keyframe IDs continued across the resets (305 → 306, 414 → 415). Only the session UUIDs tell sessions on native map 0 apart.
- **0** earlier-session captures appear in a later session's batches.
- Each session ran its own inertial initialization, with its own rebases in its own frames (`map_s1_b*`, `map_s2_b*`). The VIBA 2 of session 2 moved 303 captures, up to 1.04 m, at 81.36 s.
- ORB-SLAM3 neither relocalized nor merged, so no session was reconnected. The new sessions stay unresolved, as the contract requires.
- Memory against native history: within 0.99 mm / 0.045° for every session. Session 0's memory holds 449 captures against 446 in its last batch; the three captures between that batch and the reset are known only by their pose samples.

## Measurements (`nominal-1`)

| Item | Value |
|---|---|
| Capture → pose availability | median 20.0 ms, 95th percentile 24 ms, max 204 ms; growth over the run −0.26 ms (no backlog) |
| ORB-SLAM3 tracking per pair | median 8.2 ms, 95th percentile 11.1 ms (per-second means) |
| Correction delay (first native event → history read) | median 163 ms, max 198 ms (wall) |
| Node CPU / RSS | mean 95 %, max 146 % of one core; RSS max 780 MB |
| Queue | max depth 0, 0 dropped pairs, 1 late IMU; all 1,618 received images accounted for |
| History reads | 328, median 1.47 ms, 0 rejected for a concurrent pose write |

## Controlled tests (no ROS, no estimator)

They run in `bash scripts/check`:
- `runtime/ros2_ws/src/argus_slam/test/test_orbslam3_normalizer.py` (10 tests), on synthetic native lines:
  - tracking-state mapping and pose samples;
  - an exact 131° rebase that moves nothing;
  - complete and incremental batches, native/reconstructed origins and causes;
  - loop and merge;
  - a reset into a disconnected session;
  - a lost anchor forcing a complete batch;
  - a non-rigid rotation that is not a rebase;
  - drops, line gaps and measurements;
  - memory within the 1 mm bound over many small moves.
- `test_slam_aligner.py` (8 tests):
  - the window freezes across a rebase inside it and is never refit;
  - a later frame maps through the declared link;
  - missing references, late initialization and no initialization give `alignment_missing`;
  - other sessions are ignored;
  - truth and non-navigation topics are refused.
- `experiments/slam/orbslam3/tests/test_slm01_tools.py` (5 tests):
  - the wrapper hash and upstream reference;
  - no truth inputs in the script or the adapter, and `/fmu/out/` only as the live alignment reference;
  - the node refuses the full reset;
  - the analysis of a synthetic run;
  - the pass marks.

`bash scripts/check` passed at `4991c75`: ruff clean, **918 Python tests**, plan and decision checks OK, and the dashboard's 19 tests and build.

These check the deterministic mapping. What ORB-SLAM3 does is the replay evidence above. Before any heavy run, the normalizer was also exercised offline on #90's real `nominal-1` export (native files merged by wall time). It gave 0 invalid records and was admitted, with the same VIBA 2 headline.

## Live steps (prepared, not run)

**Status:** unblocked: #126 (search patterns, PR #142) and #90 are merged to `main`, and this branch has merged `main`. Nothing below has run yet. Run it on the reference laptop with nothing else heavy running.

Each flight is one stack ([#73](https://github.com/Pandannnnn/ARGUS/issues/73)). There are two flights, both of #126's **perimeter sweep** of `demo-zone-a`. At the catalog default inset (2 m, the edge margin), it flies at 5 m from the origin to (−8, −8), (8, −8), (8, 8), (−8, 8), back over (−8, −8) and home; `apps/backend/tests/test_patterns.py` checks those waypoints:
1. **Recording flight:** recorded with `--with-init-refs`, without ORB-SLAM3. It is replayed into ORB-SLAM3 afterwards, so the startup alignment can be computed from run inputs, and the route returns over its start (the loop-closure opportunity).
2. **Live flight:** ORB-SLAM3 and the adapter run online beside the stack, without the recorder. It is judged on the four pass marks.

Two flights (owner decision, 2026-12-06) keep the recorder's load out of the live pass marks: the recorder took about 31 % of a core during `rep05-dev-1`, and that run's whole-run mean RTF was 0.893.

**Setup, once per flight.** The stack runs from the `main` checkout with #126 merged. The adapter is this branch's build (`experiments/slam/orbslam3/scripts/build.sh` from the #91 worktree, already done). All commands run in one loopback-only namespace shell (Wi-Fi protection, M5-REP01):

```bash
cd /home/pandan/ARGUS                       # main, with #126 merged
unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
source /opt/ros/jazzy/setup.bash
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1
export ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood ARGUS_HOLD_AFTER_S=90
SLM=/home/pandan/ARGUS-worktrees/91-orbslam3-integration   # the #91 branch (adapter scripts)
export ARGUS_SLM01_OUT=/home/pandan/ARGUS/data/slam/slm01   # adapter run folders
rr() { python3 experiments/replay/raw_replay.py "$@"; }
# The perimeter-sweep mission, approved by the operator through the API (no OpenClaw: the
# namespace has no network). $1 = run dir. Prints the mission ID once dispatched.
perimeter() {
  local R=$1 API TOK H MID HASH
  API=$(python3 -c "import json;print(json.load(open('$R/console.json'))['api_url'])")
  TOK=$(curl -s -X POST -H 'Content-Type: application/json' \
    -d '{"username":"operator","password":"operator"}' "$API/api/v1/auth/login" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
  H="Authorization: Bearer $TOK"
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"label":"m2-slm01"}' "$API/api/v1/runs" >/dev/null
  read -r MID HASH < <(curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{
      "objective": "M2-SLM01 perimeter sweep of demo zone A", "zone_id": "demo-zone-a",
      "uav_ids": ["uav-1"], "task_classes": ["zone_survey"],
      "limits": {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300},
      "interruption_policy": "complete_approved_route", "survey": {"pattern": "perimeter_sweep"}}' \
    "$API/api/v1/missions/manual" \
    | tee "$R/slm01-mission.json" \
    | python3 -c 'import json,sys;d=json.load(sys.stdin);r=d["revisions"][-1];print(d["mission_id"],r["authorization_hash"])')
  python3 -c "import json;r=json.load(open('$R/slm01-mission.json'))['revisions'][-1]['route'];print('route', r['generator_version'], r['pattern'], r.get('survey'));[print(' ', w) for w in r.get('waypoints', [])]"
  read -r -p "mission $MID: perimeter_sweep route above. Approve and dispatch? [y/N] " ok
  [ "$ok" = y ] || return 1
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' \
    -d "{\"expected_revision\": 1, \"authorization_hash\": \"$HASH\"}" "$API/api/v1/missions/$MID/approve" >/dev/null
  until curl -s -H "$H" "$API/api/v1/missions/$MID" | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["readiness"]["ready"] else 1)'; do sleep 1; done
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"expected_revision": 1}' \
    "$API/api/v1/missions/$MID/dispatch" >/dev/null && echo "dispatched $MID"
}
```

### Flight 1: perimeter-sweep recording with initialization references

```bash
R=$PWD/data/runs/slm01-perim-rec-1
ARGUS_RUN_DIR=$R bash simulation/scripts/sitl_executor.sh console > $R.out 2>&1 &
until [ -e $R/console.json ]; do sleep 2; done
rr record --px4-run $R --out data/replay/slm01-perim-1 --flight dispatched --kind development \
  --label "perimeter sweep, demo-zone-a, for #91 (keep the bag)" --with-init-refs \
  --stop-after-landing --after-landing-s 3 --wait-for-topics-s 120 --post-stop-observe-s 40 \
  > data/replay/slm01-perim-1.log 2>&1 &
sleep 20; perimeter $R            # review the compiled perimeter route, approve, dispatch
wait %2; echo "recorder exit $?"  # stops after landing; exit 0 = accepted
touch $R/control/stop; wait %1
```

**Accept the recording only if** `record-attempt.md` says ACCEPTED (checks (a)–(c)) and `manifest.json` lists `init_local_position`. Then, with no stack running, replay it into ORB-SLAM3:

```bash
cd $SLM
A=/home/pandan/ARGUS/data/replay/slm01-perim-1
flock /home/pandan/.local/share/argus-watch/heavy.lock \
  experiments/slam/orbslam3/scripts/run_adapter.sh replay $A perim-1
uv run --frozen python experiments/slam/orbslam3/slm01.py analyze /home/pandan/ARGUS/data/slam/slm01/perim-1 \
  --archive $A --ulog /home/pandan/ARGUS/data/runs/slm01-perim-rec-1/ulog/<flight>.ulg
```

**What to read in `analysis.json` (no pass/fail beyond the contract):**
- `contract.invalid` = 0, `revisions.order_errors` = 0, `memory_vs_native` within 1 mm / 0.05°;
- `alignment`: `aligned` (frozen, residuals), or `alignment_missing` with its reason. That is a finding, not a failure to hide; see *Owner decisions*;
- `native.loop_merge_global_events` and `revisions.native_optimizations`: a `loop_closure` batch, if ORB-SLAM3 closed the loop over the start. If none occurred, record it as a finding (the #91 contract allows that; no loop is faked);
- `resolution`: the aligned session resolved; any later session `session_reset`.

### Flight 2: live flight with ORB-SLAM3 online

```bash
R=$PWD/data/runs/slm01-live-1
ARGUS_RUN_DIR=$R bash simulation/scripts/sitl_executor.sh console > $R.out 2>&1 &
until [ -e $R/console.json ]; do sleep 2; done
$SLM/experiments/slam/orbslam3/scripts/run_adapter.sh live live-1 --px4-run $R \
  > /home/pandan/ARGUS/data/slam/slm01-live-1.log 2>&1 &
until grep -q "waiting for" /home/pandan/ARGUS/data/slam/slm01-live-1.log; do sleep 2; done
perimeter $R                      # approve and dispatch; wait for the landing
# after landed and disarmed (timeline.jsonl or the console):
touch /home/pandan/ARGUS/data/slam/slm01/live-1/stop; wait %2   # ORB-SLAM3 writes its final histories
touch $R/control/stop; wait %1
cd $SLM
uv run --frozen python experiments/slam/orbslam3/slm01.py pass-marks /home/pandan/ARGUS/data/slam/slm01/live-1 --px4-run $R
uv run --frozen python experiments/slam/orbslam3/slm01.py analyze /home/pandan/ARGUS/data/slam/slm01/live-1 \
  --px4-run $R --ulog $R/ulog/<flight>.ulg   # the ulog part is OFFLINE only
```

**The pass marks** (the #91 grill, 2026-12-06; limits confirmed by the owner's amendment), as `slm01.py pass-marks` checks them:

| Pass mark | Check |
|---|---|
| The flight completes with no PX4 failsafe | the execution reaches `completed`, landed and disarmed (`timeline.jsonl`), and every flight ulog has no failsafe or flight termination (`assess_ulog`, as #89's check (a)) |
| Mean Gazebo RTF ≥ 0.9 | mean of the resource sampler's `real_time_factor` over the armed span |
| ORB-SLAM3 keeps up | (1) its processing delay does not grow: the least-squares growth of capture→pose latency over the flight stays below 50 ms (one 20 Hz frame period); (2) every received left image is processed, dropped as a reported pair, unpaired, or pending at the end (`left_in` = processed + dropped + unpaired + pending) |
| No memory crisis | the ORB-SLAM3 node and the adapter exit 0 (no OOM kill); swap growth below 1 GB and MemAvailable at least 256 MB throughout |

Latencies are recorded with no fixed limit (#100/#104 set limits later).

## Startup alignment (owner amendment, 2026-12-06)

The owner's amendment ([comment](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7458696865)) replaces grill decision 3. It is shared with #99, and both branches use the same names and values in `argus_slam/common/alignment.py`:
- `WINDOW_S = 10.0`: the window is the first 10 s after the estimator's IMU initialization;
- `INIT_DEADLINE_S = 30.0`: if the estimator has not initialized within 30 s of takeoff, there is no alignment and positions stay unresolved;
- `TAKEOFF_CLIMB_M = 0.5`: takeoff is the first reference at least 0.5 m above the first one.

It still uses only run inputs (PX4 local position), fits yaw and translation with no scale, and is frozen once the window closes. `aligner.py` freezes it online as soon as the references pass the window's end, or pass the deadline without an initialization. The window spans rebases exactly: the poses are expressed in the last basis of the window.

**Why it changed.** The old rule ran from IMU initialization to the end of the takeoff climb, with "route altitude reached" meaning within 0.5 m. On `rep05-dev-1` PX4 reached 4.5 m at 28.4 s, but ORB-SLAM3 initialized its IMU at 30.3 s, so the window was empty. An OFFLINE comparison with PX4's ulog estimate (not a run input, not truth) gave no alignment at 0.5 m. A tighter 0.1 m or 0.05 m tolerance would have given only 14 or 47 pairs.

**The new rule on the same flight**, as the OFFLINE comparison (`analysis.json` → `offline_px4_comparison`):

| Run | Takeoff | Initialization | Window | Pairs | Residual RMS / max | Yaw residual RMS |
|---|---|---|---|---|---|---|
| `nominal-1` | 24.95 s | 30.30 s (5.35 s later) | 30.30–40.30 s | 201 | 0.35 / 0.47 m | 0.61° |
| `reset-1` | 24.95 s | 30.30 s | 30.30–40.30 s | 201 | 0.42 / 0.75 m | 0.86° |

- In `reset-1` it resolves session 0 (449 pose samples). The two sessions after the resets (854 samples) stay `session_reset`.
- With that alignment, `nominal-1`'s online samples differ from PX4's EKF by a median of 2.5 m over the flight, and its final history by 2.5 m. That is context, not an accuracy result; PX4's estimate is not truth.

## Owner decisions (2026-12-06, recorded in the amendment)

1. **Startup alignment:** the 10 s window after initialization, with the 30 s deadline from takeoff (above). Implemented.
2. **Camera blackout:** a 3–5 s blackout is reported as a loss and bridged by the IMU, with recovery in the same map; it does not force a reset. **Accepted.** The reset handling is shown by the induced map-reset replay (`reset-1`).
3. **Live pass-mark limits** confirmed: capture-to-pose growth < 50 ms, every received image accounted for, swap growth < 1 GB, available memory ≥ 256 MB, clean exits.
4. **Live evidence:** two separate flights (recording, then live).

Still open: **Licence.** ORB-SLAM3, the patches and the node are GPLv3 (unchanged from M3-ORB01). The adapter (Python) only reads the node's JSON stream.

## Limits

- **Not demonstrated live:**
  - loop closure, map merge and native reconnection of a new session (none occurred);
  - the online aligner on real references (no references in `rep05-dev-1`);
  - the live pass marks.
- **Covariance** is `unavailable` (ORB-SLAM3 exposes none).
- **Incremental batches** carry each capture's latest pose within the 1 mm / 0.05° bound. They do not refresh provenance (`origin`, anchor) for captures whose pose did not move; the next complete batch does.
- **ORB-SLAM3 is not deterministic** across replays of the same recording (VIBA 2 moves of 2.40 m, 0.62 m and, in #90, 1.63 m and 0.48 m).
- **Disk (owner rule of 2026-12-06):**
  - deleted the two derived fault copies `data/replay/slm01-blackout-40s4` and `-40s5` (101 MB and 100 MB; their `derive.log` is kept);
  - deleted the four replays' `deliveries.jsonl` (9.3 MB each);
  - gzipped the native history batches (`native/batches.jsonl.gz`; the analysis reads them);
  - kept `records.jsonl`, `analysis.json`, `alignment.json`, the native poses/events/snapshots/resources, the logs and `run.json` (116 MB in all under `data/slam/slm01`);
  - kept `data/replay/rep05-dev-1` and `data/runs/rep05-dev-1` (#99 uses them).

