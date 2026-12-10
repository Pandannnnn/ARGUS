# M2-SLM01 evidence: ORB-SLAM3 stereo-inertial adapter and corrected history

Issue: [#91](https://github.com/Pandannnnn/ARGUS/issues/91). The contract is the owner-approved grill outcome of 2026-12-06 ([comment](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7456374896)). It builds on #90 (ORB-SLAM3 feasibility, [M3-ORB01](m3-orb01.md)) and shares the estimator-neutral pieces of #99 (VINS-Fusion integration). Run outputs stay in the git-ignored `data/slam/slm01/`.

**Status:**
- **Done:** the adapter is built and checked by controlled tests, and replayed on the accepted #89 recording `rep05-dev-1`: one nominal run, two labelled camera-blackout fault copies (4 s and 5 s) and one induced active-map reset.
- **Live, 2026-12-06** (machine tab, *Live results*):
  - the perimeter-sweep recording `slm01-perim-1` (`--with-init-refs`) was ACCEPTED and replayed into ORB-SLAM3 (`perim-1`);
  - the live SITL flight with ORB-SLAM3 online (`live-1`) ran.
  - Both runs aligned online in the 10 s window and resolved every pose. The live flight meets all four pass marks, and `pass-marks` reports all four PASS. The checker now reads a console run's execution state from its backend (*Live results*).
  - No loop closure occurred in either run (a finding).
- **2026-12-10** (*Loop-closure recording: result*, *Alignment re-fit after history corrections*):
  - the two-lap loop recording `slm01-loop-1` was ACCEPTED and replayed (`loop-2`): 4,137 records, 0 invalid, admitted on ORB-SLAM3's inertial optimizations, and **no loop closure** (the agreed finding);
  - the startup alignment is re-fitted after corrections inside its window (owner decision of 2026-12-10): 43 versions on `loop-2`, and the recomputed versions bring `perim-1`'s median height from 7.10 m to 4.64 m and `live-1`'s from 4.59 m to 5.08 m (PX4: 5.0 m).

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
  - **`aligner.py` (new):** the online startup alignment. It applies #99's window rule (`alignment.py`) to PX4 local-position run inputs. It fits v1 when the window closes, then re-fits a new version after each history correction of the window's captures. Every version is appended to `alignments.jsonl`, and `alignment.json` holds the latest.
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
| The adapter runs on actual recorded/live sensor inputs with documented versions | **Met** | Four replays of `rep05-dev-1` at 1× (achieved rate 1.0, max lateness ≤ 12 ms), the replay of `slm01-perim-1`, and the live flight `live-1` beside SITL (*Live results*). Versions above. |
| A demonstrated optimization updates the correct historical capture references | **Met** | *Online corrections*: VIBA 2 (the full inertial BA) moved all 302 earlier captures, up to 2.40 m, available 12.1 s after the oldest of them. The resulting memory state equals ORB-SLAM3's history within 1 mm / 0.05°, and its final history matches ORB-SLAM3's own trajectory export within 5.8 µm. |
| Node IDs, timestamps, culled/missing references and map resets are handled explicitly | **Met** | ARGUS capture sequences with native frame and keyframe IDs kept in the native export. 774 culled keyframes were resolved through retained ancestry (1,180 captures), with 0 lost anchors. A new map is a `reset` linked to its predecessor. A capture that loses its anchor forces a complete batch (controlled test). Clocks are kept separate. |
| No latest-map-to-odom-only shortcut stands in for optimized history | **Met** | Every batch is a coherent read of the whole session under ORB-SLAM3's map lock (328 reads, 0 with a concurrent pose write), and each capture's own corrected pose is used. Admission passes on native optimizations that moved earlier captures (3 batches, all nonuniform). |
| Actual online historical corrections, validated capture-pose reconstruction, stable removed-anchor handling and explicit tracking/reset/rebase cases pass the common contract | **Met** on recorded inputs | Every record of all four runs validates against `argus_contracts` (0 invalid, 0 order errors). Rebases: exact `rebase` events per session. Resets: three in `reset-1`, one natural reset per run; see *Tracking loss and reset*. |
| Freeze external alignment after the fixed startup window; a disconnected new session remains unresolved until native recovery reconnects it | **Met** | **Unresolved new sessions:** `reset-1` (three resets, 854 pose samples left unresolved, nothing leaks across sessions) and the natural post-landing resets. **Alignment:** computed online from PX4 local-position run inputs in the owner's window (10 s from the later of IMU initialization and takeoff, 30 s deadline) and frozen per version; a correction of a window capture produces a new linked version (owner decision of 2026-12-10). Aligned online on `perim-1`, `live-1` and `loop-2`. `loop-2` wrote 43 versions online (median height 5.10 m); `perim-1` and `live-1` predate the re-fit, and their versions recomputed from their own inputs give 15 (4.64 m after BA 2) and 16 (5.08 m), against PX4's 5.0 m (*Alignment re-fit after history corrections*, *Loop-closure recording: result*). Explicitly `alignment_missing` on the `rep05-dev-1` runs, which have no references; nothing is fitted from the ulog. |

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

`bash scripts/check` passed at `da8eaac` (after the alignment amendment): ruff clean, **918 Python tests**, plan and decision checks OK, and the dashboard's 19 tests and build. The installed adapter (`~/argus-deps/orbslam3/argus_install`) was rebuilt from that commit for the live flights.

These check the deterministic mapping. What ORB-SLAM3 does is the replay evidence above. Before any heavy run, the normalizer was also exercised offline on #90's real `nominal-1` export (native files merged by wall time). It gave 0 invalid records and was admitted, with the same VIBA 2 headline.

## Live steps

**Status:** run on 2026-12-06 at `da8eaac`; the results are under *Live results*. Run it on the reference laptop with nothing else heavy running.

Each flight is one stack ([#73](https://github.com/Pandannnnn/ARGUS/issues/73)). There are two flights, both of #126's **perimeter sweep** of `demo-zone-a`. At the catalog default inset (2 m, the edge margin), it flies at 5 m from the origin to (−8, −8), (8, −8), (8, 8), (−8, 8), back over (−8, −8) and home; `apps/backend/tests/test_patterns.py` checks those waypoints:
1. **Recording flight:** recorded with `--with-init-refs`, without ORB-SLAM3. It is replayed into ORB-SLAM3 afterwards, so the startup alignment can be computed from run inputs, and the route returns over its start (the loop-closure opportunity).
2. **Live flight:** ORB-SLAM3 and the adapter run online beside the stack, without the recorder. It is judged on the four pass marks.

Two flights (owner decision, 2026-12-06) keep the recorder's load out of the live pass marks: the recorder took about 31 % of a core during `rep05-dev-1`, and that run's whole-run mean RTF was 0.893.

**Setup, once per flight.** The stack runs from the `main` checkout with #126 merged. The adapter is this branch's build (`experiments/slam/orbslam3/scripts/build.sh` from the #91 worktree, already done). All commands run in one loopback-only namespace shell (Wi-Fi protection, M5-REP01):

```bash
cd /home/pandan/ARGUS                       # main, with #126 merged
unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash   # px4_msgs: without it the recorder silently drops the PX4 references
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

**Accept the recording only if** `record-attempt.md` says ACCEPTED (checks (a)–(c)), `manifest.json` lists `init_local_position`, **and** `bag/metadata.yaml` counts messages on `/uav_1/fmu/out/vehicle_local_position_v1`. The manifest lists the stream even when rosbag2 recorded none of it (*Live results*). Then, with no stack running, replay it into ORB-SLAM3:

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

## Loop-closure recording: plan (flown 2026-12-10; result below)

Owner decision of 2026-12-10 ([comment](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7577919839)): one loop-friendly recording. It flies **two full laps** of the perimeter sweep at the same 5 m height, slower, recorded with `--with-init-refs`. Both estimators replay it. If neither closes a loop on it, that is recorded as a finding.

**How two slow laps are flown.**
- **Speed (no code change).** The cruise speed is the zone catalog's `route.cruise_speed_m_s` (2 m/s in `demo-zone-a`). The executor flies the speed in the approved plan. A **recording-only copy of the zone catalog**, selected with `ARGUS_ZONES_DIR` (the backend reads it from the environment), sets it to **1 m/s**.
- **Laps (one small code addition on this branch).** #126's `perimeter_sweep` flies its loop once, and nothing lets a mission repeat it without landing in between. `PerimeterSweepBounds` gains an optional catalog value, `laps` (1–4, unset meaning once), and `patterns.py` repeats the ring that many times before returning home.
  - It is a reviewed catalog value, not a proposal setting, so OpenClaw cannot choose it. It is not in the mission contract, the API or the dashboard.
  - When unset it is left out of the serialization, so every existing zone digest and route hash is unchanged (`demo-zone-a` is still `sha256:4ceedc22…`).
  - When set, it is part of the zone's flight digest, so approval binds it, and the compiled waypoints show both laps.
  - Only the recording's zone copy sets `laps: 2`. Test: `apps/backend/tests/test_patterns.py::test_a_catalog_can_fly_the_perimeter_twice_without_changing_other_digests`.
- **Compiled route** (checked from such a copy): 11 waypoints. It runs origin → (−8, −8) → (8, −8) → (8, 8) → (−8, 8), the same four corners again, (−8, −8) → origin, at 5 m. That is 150.6 m, an estimated **193 s** of flight (1 m/s horizontal, 1 m/s climb and descent, plus the backend's 20 % margin). The mission's duration limit is set to 400 s; the zone cap is 600 s.

**Expected duration and size.**
- **Duration:** a capture window of about **3.5 min** (about 20–30 s from recorder start to dispatch, the flight, and 3 s after landing). The stack's start-up and teardown add a few minutes of wall time.
- **Size:** `slm01-perim-1` stored 113 MB for an 85.5 s window, about 1.3 MB/s with zstd. So expect a recording of about **250–300 MB**, plus about 25–40 MB for the SITL run folder (ulog, executor bag, logs).
- **C: is the constraint.** `rr record` refuses to start when less than **5 GB** would stay free on `/mnt/c`; it had 4.8 GB on 2026-12-10. Free space first (`diskpart` compact of the WSL disk, owner rule), or the recorder refuses. Each replay adds only about 20–60 MB of run outputs.

**Run it from the #91 worktree.** The `laps` code is on this branch only, so the stack (backend) must come from it, not from `main`. The worktree has `main` merged, its `.venv` synced, and uses the shared ROS install. One loopback-only namespace shell, as in *Live steps*:

```bash
SLM=/home/pandan/ARGUS-worktrees/91-orbslam3-integration
D=/home/pandan/ARGUS/data
cd $SLM
unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash   # px4_msgs: the recorder needs it for the PX4 references
export ARGUS_ROS_INSTALL=/home/pandan/ARGUS/runtime/ros2_ws/install
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1
export ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood ARGUS_HOLD_AFTER_S=90
rr() { python3 experiments/replay/raw_replay.py "$@"; }

# The recording-only zone catalog: demo-zone-a with the perimeter flown twice at 1 m/s.
Z=$D/zones-slm01-loop
rm -rf $Z && mkdir -p $Z && cp config/zones/*.json $Z/
python3 - $Z/demo-zone-a.json <<'PY'
import json, sys
p = sys.argv[1]; z = json.load(open(p))
z["route"]["cruise_speed_m_s"] = 1.0
z["survey_patterns"]["perimeter_sweep"]["laps"] = 2
z["note"] = "M2-SLM01 (#91) loop-closure recording only: the perimeter flown twice at 1 m/s."
json.dump(z, open(p, "w"), indent=2)
PY
export ARGUS_ZONES_DIR=$Z

# The two-lap mission, approved by the operator through the API (no network in the namespace).
loop_mission() {
  local R=$1 API TOK H MID HASH ok
  API=$(python3 -c "import json;print(json.load(open('$R/console.json'))['api_url'])")
  TOK=$(curl -s -X POST -H 'Content-Type: application/json' \
    -d '{"username":"operator","password":"operator"}' "$API/api/v1/auth/login" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
  H="Authorization: Bearer $TOK"
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"label":"m2-slm01-loop"}' "$API/api/v1/runs" >/dev/null
  read -r MID HASH < <(curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{
      "objective": "M2-SLM01 loop-closure recording: two perimeter laps of demo zone A",
      "zone_id": "demo-zone-a", "uav_ids": ["uav-1"], "task_classes": ["zone_survey"],
      "limits": {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 400},
      "interruption_policy": "complete_approved_route", "survey": {"pattern": "perimeter_sweep"}}' \
    "$API/api/v1/missions/manual" | tee "$R/slm01-mission.json" \
    | python3 -c 'import json,sys;d=json.load(sys.stdin);r=d["revisions"][-1];print(d["mission_id"],r["authorization_hash"])')
  python3 -c "import json;r=json.load(open('$R/slm01-mission.json'))['revisions'][-1]['route'];print('route', r['generator_version'], r['pattern'], r['cruise_speed_m_s'], 'm/s', r['length_m'], 'm', r['estimated_duration_sim_s'], 's');[print(' ', w['position']['east_m'], w['position']['north_m'], w['position']['up_m']) for w in r['waypoints']]"
  read -r -p "mission $MID: expect 11 waypoints, 1.0 m/s, 150.6 m, ~193 s. Approve and dispatch? [y/N] " ok
  [ "$ok" = y ] || return 1
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' \
    -d "{\"expected_revision\": 1, \"authorization_hash\": \"$HASH\"}" "$API/api/v1/missions/$MID/approve" >/dev/null
  until curl -s -H "$H" "$API/api/v1/missions/$MID" | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["readiness"]["ready"] else 1)'; do sleep 1; done
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"expected_revision": 1}' \
    "$API/api/v1/missions/$MID/dispatch" >/dev/null && echo "dispatched $MID"
}

df -h /mnt/c | tail -1            # needs > 5 GB free plus ~0.35 GB, or rr record refuses
R=$D/runs/slm01-loop-rec-1
ARGUS_RUN_DIR=$R bash simulation/scripts/sitl_executor.sh console > $R.out 2>&1 &
until [ -e $R/console.json ]; do sleep 2; done
rr record --px4-run $R --out $D/replay/slm01-loop-1 --flight dispatched --kind development \
  --label "two perimeter laps at 1 m/s, demo-zone-a, loop-closure recording for #91/#99 (keep the bag)" \
  --with-init-refs --stop-after-landing --after-landing-s 3 --wait-for-topics-s 120 --post-stop-observe-s 40 \
  > $D/replay/slm01-loop-1.log 2>&1 &
sleep 20; loop_mission $R         # review: 11 waypoints, 1.0 m/s; approve and dispatch
wait %2; echo "recorder exit $?"  # stops after landing; exit 0 = accepted
touch $R/control/stop; wait %1
```

**Accept the recording only if** all of these hold:
- `record-attempt.md` says ACCEPTED (checks (a)–(c));
- `manifest.json` lists `init_local_position`, and `bag/metadata.yaml` counts messages on `/uav_1/fmu/out/vehicle_local_position_v1`;
- the run's `slm01-mission.json` route shows `cruise_speed_m_s` 1.0 and 11 waypoints;
- the executor trace flew both laps.

**Replays** (no stack running, each under the lock):

```bash
cd $SLM; A=$D/replay/slm01-loop-1
flock /home/pandan/.local/share/argus-watch/heavy.lock \
  env ARGUS_SLM01_OUT=$D/slam/slm01 experiments/slam/orbslam3/scripts/run_adapter.sh replay $A loop-1
uv run --frozen python experiments/slam/orbslam3/slm01.py analyze $D/slam/slm01/loop-1 \
  --archive $A --ulog $D/runs/slm01-loop-rec-1/ulog/<flight>.ulg   # the ulog part is OFFLINE only
# VINS-Fusion (#99): from the #99 worktree, its run_replay.sh on the same archive.
```

Read `native.loop_merge_global_events` and `revisions.native_optimizations` for a `loop_closure` batch: which captures moved, by how much, and when. Read `alignment` and `resolution` as before. If neither estimator closes a loop, record that as the finding.

**Disk afterwards:** delete the recording's bag once both estimators have replayed it and their numbers are written (`rr prune` needs two compared replays; otherwise delete it as the earlier recordings were). Also delete the run folder's bag and ulog, and `$D/zones-slm01-loop`.

## Loop-closure recording: result (2026-12-10)

The machine tab flew the two-lap recording `slm01-loop-1`, which was ACCEPTED:
- capture window 208.1 s, 307.9 MB, with initialization references;
- SITL run `data/runs/slm01-loop-rec-1`;
- 3,864 stereo pairs, from 26.0 s to 219.2 s.

The PX4 references place the passes over the start corner (−8, −8) at **65.6 s, 129.6 s and 193.6 s**. Takeoff was at 49.8 s.

**`loop-1`: an invalid replay (kept as a diagnostic).**
- The 1× replay **failed** with `pacing_lag`: a clock message was released 0.405 s late at about 159 s of source time, and the replay stopped after 97,132 of 141,048 messages.
- At the same moment the ORB-SLAM3 node died with **SIGSEGV** (exit 139) in upstream `Tracking::PredictStateIMU()` (`libORB_SLAM3.so` + 0x184a9d, a null read). It had already processed 2,644 pairs. The likely trigger is a last pair whose IMU stopped with the replay ("Empty IMU measurements vector").
- My free-machine check was missing for this run (it ran only under the shared lock), so another process's load may have caused the lag.
- Everything up to the crash was streamed and validated: 2,686 records, 0 invalid. But the run is not used as evidence.
- **Fix that came out of it:** the adapter now reports the estimator explicitly when its native stream stops without the node's end record. It emits a status `SessionEvent` with tracking `unavailable` (with a controlled test). Before, the records simply stopped.

**`loop-2`: the evidence run** (same archive, run alone under the lock with the free-machine check, at `e46e359`):

| Item | Value |
|---|---|
| Replay | completed, achieved rate 1.0, max lateness 9.8 ms, 141,048 messages delivered |
| ORB-SLAM3 / adapter | exit 0 / 0. All 3,864 received images accounted for: 3,860 processed, 4 dropped pairs (reported). |
| Records | 4,137 (3,220 pose samples, 716 batches: 4 complete and 712 incremental); 0 invalid, 0 order errors; admitted |
| **Loop closure** | **none.** No `loop_*`, `essential_graph`, `global_ba` or merge event over the three passes of the start corner (`loop_events` 0, `merges` 0) |
| Native optimizations | IMU initialization at 56.73 s (54 captures moved, up to 1.07 m); inertial BA 2 at 69.58 s (311 captures, up to 0.30 m) |
| Sessions | tracking from 54.0 s, `degraded` at 210.1 s (landing), and a new-map `reset` at 215.2 s, which stays unresolved |
| Reconstruction | the final history matches ORB-SLAM3's own export for all 3,220 captures (2,883 through culled ancestry), max 5.3 µm / 2.6e-5° |
| Memory against native history | within 1.0 mm / 0.042°, 0 missing |
| Latency | capture → pose median 20 ms, p95 28 ms; growth over the run +7.3 ms |
| Node | CPU mean 94 % / p95 154 % of one core; RSS max 1,052 MB; 724 history reads, 0 rejected |

**Alignment versions (`alignments.jsonl`, 43 lines):**
- Window: 56.7–66.7 s, `start_reason` `initialization` (6.9 s after takeoff). v1 had 0.17 m RMS.
- BA 2 gave v17 (revision 74 at 69.58 s, all 201 window captures, 0.14 m RMS).
- The latest is v43 (revision 101 at 75.0 s).
- The recomputation from the run's own inputs gives the same 43 versions.

**Heights in the mission frame** (the final history's 3,018 captures at route altitude, against PX4's local position at the same times, a run input):

| Version | Body height median / p95 | PX4 height | Distance to PX4, median / p95 |
|---|---|---|---|
| v1 | 4.97 / 5.50 m | 5.0 m | 0.50 / 0.81 m |
| v43 (latest) | 5.10 / 5.63 m | 5.0 m | 0.57 / 0.98 m |

**ORB-SLAM3's error at each pass of the start corner** (final history under the latest version, against PX4): **0.18 m, 0.28 m and 0.30 m**. On this slow, low-texture loop ORB-SLAM3's inertial tracking drifted only about 0.1 m between laps. Its place recognition (DBoW2 with a covisibility consistency check) never proposed a loop, so there was no correction to make. **No loop closure is the agreed finding** (owner decision of 2026-12-10). The `loop_closure` mapping and the `CorrectLoop` lock fix therefore remain checked only by controlled tests.

**Disk:**
- deleted `loop-1`'s native batches (66.8 MB) and both replays' `deliveries.jsonl` (21.8 MB and 31.7 MB);
- gzipped `loop-2`'s native batches;
- **kept the recording `data/replay/slm01-loop-1` for #99** (VINS-Fusion).

## Live results (2026-12-06)

Machine tab, at `da8eaac` (clean tree), on the reference laptop. Each step ran alone under the shared heavy lock, in a loopback-only network namespace. The stack ran from `main` at `bcfdfee` (#126 merged). The adapter install was rebuilt from this commit first: the install present before then still held the climb-end window.

### Recording `slm01-perim-1` and its replay `perim-1`

**A first recording was rejected by hand** (`slm01-perim-1-noinit`, kept for the record, not used).
- The steps' setup sourced only ROS, so rosbag2 refused the PX4 topics: "unknown type `px4_msgs/msg/VehicleLocalPosition` … package `px4_msgs` not found".
- `record-attempt.md` still said ACCEPTED and the manifest listed `init_local_position`, because the reference streams are optional. The bag held 0 of them.
- Its replay reported `alignment_missing: no initialization references in the run inputs`.
- The setup now sources `px4_msgs`, and the acceptance check counts the bag's messages.

**Accepted recording** (`data/replay/slm01-perim-1`, kept for #99):
- the perimeter sweep (`perimeter_sweep/1`, route `e2172acb…`), dispatched 22:21:44, execution completed;
- Verdict ACCEPTED: (a) no PX4 failsafe; (b) no freeze, max IMU gap 0.018 s, mean RTF 0.9998; (c) stopped after landing;
- **4,219** `vehicle_local_position_v1` messages in the bag;
- 1,688 stereo pairs at 20 Hz, all with identical stamps, IMU at 200 Hz;
- stack system CPU mean 28.9 %; Gazebo RTF mean 1.0, min 0.987.

**Replay `perim-1`** (`run_adapter.sh replay`, achieved rate 1.0; `slm01.py analyze`):

| | Value |
|---|---|
| Records | 1,436, 0 invalid, 0 order errors; admission ADMITTED |
| Images | 1,688 received = 1,688 processed + 0 dropped + 0 unpaired + 0 pending |
| Capture → pose | median 20 ms, p95 20 ms, max 28 ms; growth −0.07 ms over the run |
| **Startup alignment** | **aligned**: window 52.3–62.3 s (IMU initialization 5.3 s after takeoff), 201 pairs from 1,925 reference samples, yaw −90.2°, position residual RMS 0.55 m / max 0.96 m, yaw residual RMS 0.68° |
| Resolution | session `b6c511c4`: 1,099 pose samples, **all resolved** |
| Memory vs native history | max 0.98 mm / 0.029° (bound 1 mm / 0.05°), 0 missing |
| Native optimizations | r9 at 52.3 s (IMU init, max 0.07 m); **r71 at 64.7 s: inertial BA 2 moved all 301 earlier captures, up to 3.57 m and 13.0°** |
| **Loop closure** | **none**: `loop_merge_global_events` is empty |
| Sessions | tracking from 49.6 s, degraded 99.5 s, a natural new-map reset at 104.6 s after landing (unresolved, as the contract requires) |
| ORB-SLAM3 node | CPU mean 69 % / p95 131 % of one core, RSS max 698 MB |

### Live flight `live-1` (ORB-SLAM3 online, no recorder)

The perimeter sweep was dispatched at 22:34:01 and completed: 62 claims, route `e2172acb…`.

| Pass mark | Result | Evidence |
|---|---|---|
| The flight completes with no PX4 failsafe | **Met** | Backend execution `completed`. The timeline ends landed and disarmed at (0.50, 0.62) m. 1 flight ulog: no failsafe, termination or error (`pass-marks`' own ulog assessment, kept in `ulog-assessment.json`; see below). |
| Mean Gazebo RTF ≥ 0.9 | **Met** | 0.995 over 60 armed samples (whole run 0.998, min 0.60 in one sample) |
| ORB-SLAM3 keeps up | **Met** | capture → pose growth +0.13 ms over the run (limit 50 ms). 1,462 received = 1,462 processed + 0 + 0 + 0. |
| No memory crisis | **Met** | swap growth 6 MB (limit 1,024), min MemAvailable 4,728 MB (limit 256), node and adapter exit 0 |

`slm01.py pass-marks` reports all four marks **PASS** (`data/slam/slm01/live-1/pass-marks.json`, exit 0). Its output for the first mark is: `scenario console run; backend executions ['completed']: completed True; timeline ends landed and disarmed True; 1 flight ulog(s), failsafe/termination/error False (saved assessment ulog-assessment.json (ulogs since deleted))`.

**The checker was fixed after the flight.** Its first run on `live-1` printed FAIL for the first mark, although the flight met it.
- **Cause:** it looked for `completed` in `timeline.jsonl`'s `state` field, which `sitl_executor.sh` never fills in console mode (all 170 rows are null here).
- **Fix:** for a console run it now reads the execution state from the run's own backend database, read-only (`backend/argus.db`, `executions`), and the landed/disarmed end from `timeline.jsonl`. A controlled test covers both a completed and a failed console execution.
- **The ulog problem:** the flight ulog had been deleted (disk rule) after that first run assessed it. Its result survives in that run's output (`data/slam/slm01-live-1-passmarks.log`: "1 flight ulog(s), failsafe/termination/error False").
  - `pass-marks` now keeps its ulog assessment beside the run (`ulog-assessment.json`) and uses it, labelled, once the ulogs are gone.
  - For `live-1` that file was written after the fact from the surviving output. It is marked as reconstructed and corroborated by `px4.log`: one flight log, `14_33_32.ulg`, and no failsafe or termination message.
- The rerun with the fixed tool (`data/slam/slm01-live-1-passmarks-2.log`) gives the four PASS lines above.

**Live measurements** (`slm01.py analyze`):

| | Value |
|---|---|
| Records | 1,419, 0 invalid, 0 order errors; admission ADMITTED |
| Capture → pose | median 44 ms, p95 56 ms, max 76 ms; ORB-SLAM3 processing median 7.4 ms, p95 12.3 ms |
| Correction delay | median 140 ms, p95 184 ms (54 batches) |
| **Startup alignment** | **aligned**: window 43.4–53.4 s (initialization 5.3 s after takeoff), 201 pairs from 1,437 live reference samples, yaw −87.7°, position residual RMS 0.27 m / max 0.46 m, yaw residual RMS 0.98° |
| Resolution | session `739c56c9`: 1,093 pose samples, **all resolved**; the post-landing new-map session stays unresolved |
| Memory vs native history | max 1.0 mm / 0.037°, 0 missing |
| Native optimizations | r9 at 43.5 s (max 0.06 m); r73 at 55.9 s: inertial BA 2 moved 303 captures, up to 1.55 m |
| **Loop closure** | **none** |
| ORB-SLAM3 node | CPU mean 81 % / p95 130 % of one core, RSS max 716 MB, initialization 4.8 s |
| Stack | system CPU mean 28.5 %, p95 44.5 %; min memory available 4,728 MB |

### Findings

- **No loop closure** on the perimeter sweep, recorded or live. The route returns over (−8, −8), but ORB-SLAM3 merged no maps and closed no loop. The contract allows this; nothing is faked. A longer or repeated route would be needed to show one.
- **Inertial BA 2 runs after the alignment is frozen** (addressed by the re-fit, *Alignment re-fit after history corrections*). In both runs it came 2.3–2.5 s after the 10 s window closed and moved every earlier capture by up to 3.6 m (replay) and 1.6 m (live). The frozen alignment was fitted to the map before that correction. OFFLINE only, the online samples differ from PX4's EKF by a median of 3.5 m (replay) and 1.3 m (live). That is context from the ulog, not an accuracy result.
- **Live latency is higher than in replay** (44 ms against 20 ms median capture → pose) but flat over the flight.
- **The steps' setup missed `px4_msgs`.** This is now fixed above, with a stronger acceptance check.

**Raw data deleted** after these numbers were taken (owner rule):
- the three stacks' MCAP bags and PX4 ulogs (`ulog/`, `px4-rootfs/log`);
- the rejected recording's bag and index.

**Kept for #99** (VINS-Fusion), to be deleted once it has used them:
- the recording `data/replay/slm01-perim-1`;
- its one flight ulog `data/runs/slm01-perim-rec-1/ulog/14_21_46.ulg`, for #99's OFFLINE comparison.

The ORB-SLAM3 run folders, analyses, pass marks and logs stay in `data/slam/slm01/`.

## Startup alignment (owner amendments, 2026-12-06 and 2026-12-10)

The owner's amendment ([comment](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7458696865)) replaces grill decision 3. It is shared with #99, and both branches use the same names and values in `argus_slam/common/alignment.py`:
- `WINDOW_S = 10.0`: the window is 10 s long. Since the owner's decision of 2026-12-10 ([comment](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7577919839)) it starts at the **later of the estimator's IMU initialization and takeoff**, and the result reports `start_reason`. An estimator that initializes on the ground is thus aligned in flight, not on the pad;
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

**The 2026-12-10 change, taken verbatim from #99.** `alignment.py` and `test_slam_common.py` are #99's commit `d15c845`, checked out unchanged. `aligner.py` needed no change: it uses the window's start and end, not their reason. A new aligner test covers an estimator that initializes on the pad: its window starts at takeoff, with `start_reason` `takeoff`. ORB-SLAM3 initializes after takeoff, so nothing changes for it.
- Recomputed from each run's own inputs under the new rule (`init-references.jsonl` and the records), the windows match the frozen `alignment.json` exactly. Both runs give the same 201 pairs, yaw and residuals:
  - `perim-1`: 52.3–62.3 s, `start_reason` `initialization`, 0.55 m RMS;
  - `live-1`: 43.4–53.4 s, 0.27 m RMS.
- The OFFLINE ulog comparison of `perim-1` gives the same window.
- `slm01.py analyze` was rerun on both: 0 invalid records, admitted, every pose of the first session resolved.

## Alignment re-fit after history corrections (owner decision, 2026-12-10)

**What failed.** #92 (person observations) replayed `slm01-perim-1`. After ORB-SLAM3's inertial BA 2, camera heights in the mission frame read about 7.7–8.4 m against the 5 m route. The alignment had been frozen from the window's poses before BA 2, and BA 2 corrected those poses afterwards ([decision](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7578228022)).

**The rule.** Whenever a revision batch corrects poses of captures inside the startup window, the alignment is re-fitted from the same window and the same PX4 references against the corrected poses. Each re-fit is a new version linked to its revision. The window does not move, and earlier versions stay as they were. Reprojecting observations that used an earlier version is #102.

**Implementation.**
- `alignment.py` and `test_slam_common.py` are #99's commit `2706ca4`, taken verbatim (`AlignmentVersions`).
- `aligner.py` fits v1 from the **latest** pose of each window capture when the window closes (online samples, already updated by any earlier corrections). Each revision batch then goes through `on_correction`.
- Corrected poses published in a later map basis (BA 2 comes with a rebase) are expressed in v1's map frame through the exact rebase links before the re-fit.
- `feed()` is the one place that turns records into aligner inputs; the node and the offline analysis both use it.
- **Files** in the run folder:
  - `alignments.jsonl`: every version, appended once, in order. Each line has `schema` `argus-slam-alignment/v1`, `sequence`, `alignment_version`, `cause` (`startup window` or `revision`), `revision`, `batch_id`, `available_ns`, `corrected_in_window`, the window, `map_frame`, `map_session_id`, `yaw_rad`, `translation_m`, `pairs` and residuals. #92 reads this file.
  - `alignment.json` always holds the latest version, with its number.
- **Tests:**
  - a BA-style correction published after a rebase gives v2 with the exact alignment, the same window, and v1 kept;
  - corrections outside the window, or in another session, give no version;
  - corrections before the window closes feed v1;
  - the log appends, continues after reopening, and keeps the latest.

**Re-analysis.** `slm01.py analyze` → `alignment_versions` recomputes the versions from each run's own inputs: `init-references.jsonl` fed in time order with `records.jsonl`, through the same shared aligner. It then compares the final history's body heights at route altitude with PX4's local position at the same times.

| Run | Versions | v1 | Version after BA 2 | Latest | Body height at route altitude, v1 → latest (median / p95) | PX4 height | Distance to PX4, v1 → latest (median) |
|---|---|---|---|---|---|---|---|
| `perim-1` | 15 | 0.51 m RMS | v13: revision 71 at 64.66 s, all 201 window captures, 0.30 m RMS | v15 | **7.10 / 7.62 m → 4.64 / 5.15 m** | 5.0 m | 2.67 → **0.49 m** |
| `live-1` | 16 | 0.27 m RMS | v14: revision 73 at 55.88 s, 201 captures, 0.29 m RMS | v16 | 4.59 / 4.86 m → **5.08 / 5.35 m** | 5.0 m | 1.46 → **0.39 m** |

- Versions 2–12 come from the local BA that keeps refining the window's last captures just after it closes; they move the fit by millimetres.
- The large change is BA 2. In `perim-1` it shifts the translation by (1.5, 0.6, −2.5) m and the yaw by 8.5°.
- This v1 is fitted from the latest poses at the window's close, so it differs slightly from the frozen `alignment.json` those runs wrote online (`perim-1` 0.51 m RMS here against 0.55 m). The online runs predate the re-fit and wrote only that one version.

## Owner decisions (2026-12-06, recorded in the amendment)

1. **Startup alignment:** the 10 s window after initialization, with the 30 s deadline from takeoff (above). Implemented.
2. **Camera blackout:** a 3–5 s blackout is reported as a loss and bridged by the IMU, with recovery in the same map; it does not force a reset. **Accepted.** The reset handling is shown by the induced map-reset replay (`reset-1`).
3. **Live pass-mark limits** confirmed: capture-to-pose growth < 50 ms, every received image accounted for, swap growth < 1 GB, available memory ≥ 256 MB, clean exits.
4. **Live evidence:** two separate flights (recording, then live).

Still open: **Licence.** ORB-SLAM3, the patches and the node are GPLv3 (unchanged from M3-ORB01). The adapter (Python) only reads the node's JSON stream.

## Limits

- **Not demonstrated live:**
  - loop closure, map merge and native reconnection of a new session (none occurred, including on the two-lap loop recording `loop-2`);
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

