# M2-OBS02 evidence: immutable person observations and their first estimates

**Status (2026-12-10):**
- Done:
  - the store, the projection and the controlled tests;
  - the end-to-end replays on real recorded data (*Replays on recorded data*);
  - the live single-UAV run `obs02-live-1` (machine tab, 2026-12-10, at `4868480`; *Live results*).
  - its post-flight steps re-run offline on the same flight's outputs: first at `c6b3b9d`, then with the airborne gate at `f9e6a87` (*Airborne gate and the depth-gap investigation*). Every #92 check and every #91 pass mark holds.
- **Findings (depth-gap investigation, owner decisions of 2026-12-10):**
  - 67 of the flight's 68 detector boxes were not people; the 7 live "resolved" sightings were all false positives (detector threshold 0.10, which the owner keeps).
  - 25 boxes were the UAV's own shadow on the pad; the airborne gate now excludes them.
  - 31 regions lacked a right image because the live Python subscribers received about 8 of 20 Hz. Live steps now take depth from the stack's recorded bag after the flight.

Issue: [#92](https://github.com/Pandannnnn/ARGUS/issues/92). The branch starts from #91 (ORB-SLAM3 integration, `124583d`), which contains #99's shared SLAM packages and `main` with #87 (detector) and #88 (stereo depth). Neither #91 nor #99 is merged yet.

## What exists

- **Spatial Memory slice** (`apps/backend/src/argus_backend/features/spatial_memory/`, see its README):
  - `sources.py`: reads the run folders of `argus-detect`, `argus-depth` and a SLAM adapter (`records.jsonl`, `alignments.jsonl`), validating the shared parts with the contracts;
  - `projection.py`: `common-stereo-projection/v1` (below);
  - `ingest.py`: one transaction per ingest;
  - `artifacts.py`: content-addressed managed copies;
  - `annotations.py`: append-only annotation states;
  - `queries.py`: list, trace and verify;
  - migration `0012_spatial_memory`: eight tables, each with triggers that abort UPDATE and DELETE.
- **CLI:** `argus-admin observations ingest|list|show|verify|crop|annotate`.
- **Evidence helper:** `experiments/memory/obs02.py`:
  - `replay-check`: a scratch database, ingest, the controlled late annotation, then the read-back in new processes;
  - `annotate-late` and `readback`, for the live run.
- **Contract amendment:** `Observation.right_image` may be `None` (*Owner decisions*, 1).

**The projection** (`common-stereo-projection/v1`):

```text
camera_point  = back_project(u, v, disparity; calibration)      # left optical frame
mission_point = T_mission_map(frozen startup alignment, #91)
                · T_aligned-map_pose-map(declared rebases, exact)
                · T_pose-map_child(the pose sample of this capture)
                · T_child_camera(calibration extrinsics)
                · camera_point
```

- It uses only the pose sample whose capture time equals the image's, so it never substitutes a neighbouring pose, the last good pose, a keyframe or a ground plane.
- The depth stage's camera point must equal the back-projection of its own pixel and disparity under the stored calibration (1 µm), or the ingest is refused.
- Its availability is the latest of: the pose's availability, the alignment's freeze, and the rebase links it used.

**Unresolved reasons:**
- `depth_unavailable`: no supported depth, a missing stereo pair, or no depth record;
- `tracking_lost`: no pose, and the estimator says lost;
- `session_reset`: a session not connected to the aligned one;
- `pose_not_yet_available`: no pose sample for this capture, or the estimator was still initializing;
- `alignment_missing`.

All failing inputs are kept in the estimate's provenance. The contract's single reason is the first, in the order depth, pose/tracking/session, alignment.

**Per sighting, the store keeps:**
- the `Observation` contract: image, box, confidence, detector identity, depth evidence, calibration hash, and the capture pose reference (UAV, estimator, map session, capture sequence and time);
- the detector's selection (`sensor-time-bins/v1`), rank and run/config identities;
- the depth rule's full sample (pixel, disparity, statistics);
- managed copies of the left and right images, the disparity and the calibration;
- the pose sample used;
- every native-anchor association the estimator's revision batches gave that capture, each with its availability time;
- the estimate, with `T_mission_camera`, the camera point and the links used.

## Acceptance (issue criteria)

| Criterion | Status | Evidence |
|---|---|---|
| Each estimate traces back to image/depth/calibration and capture pose references | **Met (controlled, recorded and live)** | `show` returns the trace. `test_each_estimate_traces_…` checks every link. Recorded data: *Trace of one sighting*. |
| Valid observations retain x/y/z; tracking/depth/alignment failures remain unresolved | **Met (controlled; real data for depth, no-pose, alignment and reset cases)** | *Controlled tests*; *Replays on recorded data* |
| Image artifacts and database records remain consistent after restart | **Met (controlled, recorded and live)** | `test_restart_…`, `test_an_interrupted_ingest_…`, `test_verify_reports_…`. `replay-check` verifies in new processes: consistent, no orphans. |
| Online projection uses no evaluator-only person/pose labels | **Met** | Inputs under `evaluation/`, or named as ground truth or an answer key, are refused. An alignment from any source other than PX4's local position is refused. The slice's code names no simulator or evaluation source (tested). |
| VLM annotations append-only with independent status; evidence captured without waiting | **Met (controlled annotator)** | A sighting is stored with no annotation. A later `pending` then `completed` state attaches to its capture. Evidence and estimates are unchanged afterwards, also after a restart. A further state is refused once final. Real inference is #94. |
| Evidence retains image/bbox/confidence, local depth/calibration, capture-pose/anchor/session references, availability and versioned estimates; no SLAM-selected subset | **Met** | Every detector candidate becomes a sighting, whether or not SLAM had a pose (tested; real data: 77 of 77 and 107 of 107). The estimate carries its memory revision, and the anchors are kept per capture. |
| One live single-UAV run in the development flood scene | **Met** | `obs02-live-1` (*Live results*): the flight passed, all four pass marks pass. With the airborne gate (`f9e6a87`): 43 of 68 candidates became sightings and 25 were excluded as on the pad, with the count and reason recorded; 7 resolved and traced; consistent after restart. The 7 resolved sightings are not people (*Airborne gate and the depth-gap investigation*): the chain is demonstrated, detection quality is not. |

## Controlled tests

`apps/backend/tests/test_memory_projection.py` (23 tests). These are analytical fixtures, with expected points worked out by hand from the rig calibration (fx 320 px, baseline 0.25 m, so depth = 80/d) and a chosen pose:
- **Straight down:** the centre pixel at d = 8 (10 m) gives map (1, 2, 0). Under yaw +90° and offset (5, 0, 1), that is mission (3, 1, 1).
- **Off-centre pixel:** gives (2, 2, 1).
- **Height:** at d = 16 the point is 5 m below the camera, and its height is kept, not projected onto a plane.
- **Pure rebase:** a pose expressed in a rebased basis gives the identical point, whichever basis the alignment was frozen on.
- **Other rig frames:** a pose of the IMU frame (as VINS-Fusion reports it) goes through the calibrated extrinsics to the same point.
- **The real rig extrinsic:** a level body heading east at 5 m puts a point 10 m along the optical axis 7.07 m ahead and 7.07 m lower (45° down).
- **Availability:** the latest input wins.
- **Each unresolved reason,** including all reasons kept in order, and a reset session named even when nothing is aligned. Degraded tracking resolves, with its quality kept apart.
- **Refusals:** a pose of another capture time; a depth point that is not its own pixel's back-projection.

`apps/backend/tests/test_spatial_memory.py` (25 tests). A controlled flight drives the store:
- start, tracking, a rebase, a loss, a reset and a merge;
- eight candidates plus one below the threshold;
- a missing stereo pair, a region with no depth record, and a skipped frame.

It checks:
- the outcomes: 2 resolved through the rebase, 3 depth, 1 tracking lost, 1 reset session, 1 without a pose;
- the full trace and the anchor references;
- the missing-pair sighting;
- that without an alignment nothing resolves;
- the restart: dispose, then reopen, verify and compare every trace;
- idempotent re-ingest, and a later capture publishing memory revision 2;
- UPDATE and DELETE refused by the triggers;
- a tampered or missing artifact reported;
- an interrupted ingest leaving only unreferenced files, which a re-ingest then adopts;
- a source file changed since its stage hashed it, refused;
- truth inputs and non-PX4 alignment, refused; and no truth names in the code;
- a calibration other than the depth stage's, refused;
- the airborne gate: pad candidates excluded and listed, missing references refused unless the gate is off, a flight that never leaves the pad;
- the late annotation and the annotation refusals;
- alignment versions: a re-fit (version 2) used only by a later capture, earlier estimates unchanged, a recorded version never replaced, versions ordered and `alignment.json` agreeing with the latest, a legacy single file as version 1.

Contract fixtures: `observation__missing_right_image` (valid) and `observation__depth_without_right_image` (invalid).

## Replays on recorded data

Real detector, depth and ORB-SLAM3 outputs of the same captures. No simulator ran. The detector and depth passes ran under the shared heavy lock. `replay-check` writes a scratch backend database and its data folder under `data/runs/obs02-replay-*`.

### `slm01-perim-1`: the perimeter sweep in `argus_flood`, aligned

```bash
source /opt/ros/jazzy/setup.bash; D=/home/pandan/ARGUS/data
.venv/bin/argus-detect bag --device cuda --bag $D/replay/slm01-perim-1/bag --out $D/runs/obs02-det-perim-1 \
  --condition world=argus_flood --condition route=perimeter_sweep --condition source=slm01-perim-1
.venv/bin/argus-depth bag --bag $D/replay/slm01-perim-1/bag --detections $D/runs/obs02-det-perim-1 \
  --out $D/runs/obs02-dpt-perim-1
uv run --frozen python experiments/memory/obs02.py replay-check --detections $D/runs/obs02-det-perim-1 \
  --depth $D/runs/obs02-dpt-perim-1 --slam $D/slam/slm01/perim-1 --out $D/runs/obs02-replay-perim-1
```

- **Detector** (`rtdetr-r18vd-pilot-v2`, CUDA): 170 frames processed (0.5 s bins, 0 missed), 77 candidates in 39 images.
- **Depth** (`sgbm-pilot-v1`): 20 resolved. Of the 57 unresolved, 43 had no valid disparity, 8 insufficient disparity, 3 ambiguous surfaces and 3 a nearer surface. No missing pairs: the bag's pairs are complete.
- **SLAM:** #91's replay `perim-1`. Alignment `aligned`, frozen at 62.316 s on `map_s0_b2`.
- **Ingest:** 77 sightings, memory revision 1, **20 resolved**. The 57 unresolved have `depth_unavailable` first. 21 of them also lack a pose: their captures are from 45–49.5 s, before ORB-SLAM3 started tracking at 49.6 s.
- **Re-ingest:** 0 added, 77 already recorded.
- **Late annotation:** `pending`, then `completed`, on the first resolved sighting.
- **Read-back in new processes:** consistent; 77 observations, 77 estimates, 118 artifacts checked; memory revisions [1]; 0 problems; 0 orphans.
- **Disk:** 6.4 MB.

**Trace of one sighting** (`trace-first-resolved.json`; capture 55.5 s, confidence 0.121). Its box (0, 80.9, 486.7 × 397.9 px) covers most of the image, so it is probably not a person: the trace shows the chain, not detection quality.
- the left, right and disparity artifacts with their SHA-256, and the calibration `sha256:e84f402e…`;
- the depth pixel (242, 285) at disparity 29.81 px (2.68 m); camera point (−0.654, 0.377, 2.683) m;
- the capture pose: session `b6c511c4…`, capture sequence 633, frame `map_s0_b2`, pose revision 25;
- 26 anchor associations, the first native at revision 26;
- the alignment (revision 1, PX4 local position, frozen at 62.316 s);
- mission point (−5.93, −6.47, 2.16) m, available at 62.316 s (the alignment's freeze).

**Finding: an online height offset after inertial BA 2.** This is context from the route plan, not truth.
- 10 resolved sightings at 55.5–62.5 s (before the 64.66 s rebase): the camera is at 4.4–5.6 m in mission up, against the route's 5 m.
- The 10 after it: the camera is at 7.7–8.4 m.
- This is #91's recorded finding: inertial BA 2 corrected the map 2.3 s after the alignment froze, so later online poses sit about 3 m higher in the mission frame. The projection applies the frozen alignment exactly, as ADR 0026 requires.
- Reprojection after corrections is #102.
- **Owner decision (2026-12-10, #91 amendment):** #99 and #91 will re-fit the alignment whenever a revision batch corrects the startup window. Each re-fit is a new alignment version, linked to the revision that caused it.
- #92 handles the versions as follows:
  - It reads the versions from the adapters' append-only `alignments.jsonl` (#99's `AlignmentVersions`, `2706ca4`): `alignment_version`, `cause`, the causing `revision` and `batch_id`, `available_ns`, yaw, translation and residuals. `alignment.json` must then hold the latest version.
  - A re-fit record that leaves out the session, frame or reference source takes them from the version before it, and lists them as inherited.
  - A run from before re-fits has only `alignment.json`: that is version 1. Versions out of order, or `alignment.json` naming a re-fit without `alignments.jsonl`, are refused.
  - Each estimate uses the version in effect when it could first exist: the latest version frozen by its pose's availability, else version 1.
  - It records that version in `alignment_revision` and in the provenance (version, `caused_by_revision`, `caused_by_batch_id`, content hash).
  - A recorded version is never replaced. A later version only affects later estimates (`test_a_refitted_alignment_is_a_new_version_…`).

### `rep05-dev-1`: the lawnmower in `argus_flood`, no alignment; #91's induced-reset replay

This recording has no initialization references, so #91's replays report `alignment_missing`. The detector and depth passes ran once, on the recording itself. Each SLAM run was ingested into its own scratch database.

```bash
.venv/bin/argus-detect bag --device cuda --bag $D/replay/rep05-dev-1/bag --out $D/runs/obs02-det-rep05-1 \
  --condition world=argus_flood --condition route=lawnmower --condition source=rep05-dev-1
.venv/bin/argus-depth bag --bag $D/replay/rep05-dev-1/bag --detections $D/runs/obs02-det-rep05-1 \
  --out $D/runs/obs02-dpt-rep05-1
for r in nominal-1 reset-1; do
  uv run --frozen python experiments/memory/obs02.py replay-check --detections $D/runs/obs02-det-rep05-1 \
    --depth $D/runs/obs02-dpt-rep05-1 --slam $D/slam/slm01/$r --out $D/runs/obs02-replay-rep05-$r
done
```

- **Detector:** 162 frames (0 missed bins), 107 candidates in 50 images.
- **Depth:** 36 resolved. Of the 71 unresolved, 24 had no valid disparity, 20 insufficient disparity, 21 a nearer surface and 6 ambiguous surfaces.

| SLAM run | Sightings | Primary outcome | Every failing input | Read-back |
|---|---|---|---|---|
| `nominal-1` | 107 | 71 `depth_unavailable`, 36 `alignment_missing` | `alignment_missing` 107; `depth_unavailable` 71; `pose_not_yet_available` 12 (23.0–24.5 s, before tracking at 27.6 s) | consistent: 151 artifacts, revision [1], 0 problems, 0 orphans; re-ingest added 0; annotation `pending` → `completed` |
| `reset-1` (an induced `ResetActiveMap` at 50.08 s, then resets at 62.92 s and 98.61 s) | 107 | 71 `depth_unavailable`, 30 `session_reset`, 6 `alignment_missing` | `alignment_missing` 107; `session_reset` 75; `depth_unavailable` 71; `pose_not_yet_available` 12 | the same |

In `reset-1`:
- Every sighting after the first reset (50.08 s) is `session_reset`, with or without a pose in the new session.
- None takes a pose from the earlier session.
- The 6 depth-resolved sightings before 50.08 s have their own poses and lack only the alignment.

On real data, nothing resolves without an alignment.

**Not on real data:** a `lost` tracking state. ORB-SLAM3 reported only `degraded` (IMU-only prediction) in these runs. `tracking_lost` is controlled-test only.

## Checks (at `80774f1`)

`bash scripts/check`:
- Ruff format and lint: clean.
- pytest: 950 passed, 11 failed. All 11 failures are `experiments/replay/tests/test_raw_replay_record.py`, refused by the recorder's own disk guard. `/mnt/c` had 5.07 GB free against its 5 GB host reserve (`insufficient_space`). They exercise no #92 code and passed on #91.
- Plan and decision checks, dashboard lint, type check, 19 tests and build: pass. They were run separately, because the script stops at the pytest failure.
- `gen:api:install` and `check:api` were skipped to save disk. No route changed, and the backend's OpenAPI drift test passed.

## Live steps

**Status:** first run on 2026-12-10 at `4868480` (*Live results*), with depth computed live. These steps were revised after the depth-gap investigation (owner decision of 2026-12-10, below); a future flight uses them. They run in the machine tab on the reference laptop, with nothing else heavy running, in one loopback-only namespace shell (M5-REP01).

It is one flight: #126's perimeter sweep of `demo-zone-a` in `argus_flood`, as #91's `live-1`. Running online beside the stack:
- ORB-SLAM3 and its adapter (with the startup alignment from PX4's live local position);
- `argus-detect live` (CUDA).

**Depth is not live.** The stack records both stereo image topics and their `camera_info` in its bag (`ARGUS_RECORD_STEREO=1`, lossless `zstd_fast`, about 0.3 GB per flight). After the flight, `argus-depth bag --detections <live detector run>` judges exactly the detector's captures from that recording. Live Python subscribers lost about 12 of 20 Hz per camera beside ORB-SLAM3, so 59 % of pairs lacked a right image. #88's contract is unchanged.

After landing:
1. the stack stops, which closes the bag (the backend exits);
2. depth from the bag; the bag is then deleted;
3. the ingest into the flight's own database and data folder (`--run-id`);
4. the controlled late annotation;
5. two read-backs in fresh processes, compared.

Only airborne candidates become sightings. The window comes from PX4's local position as the adapter logged it; candidates on the pad before takeoff or after landing are counted and listed as excluded.

**Setup (once, before entering the namespace).** The worktree's `.venv` needs the model extra; a plain `uv sync` removes it again:

```bash
cd /home/pandan/ARGUS-worktrees/92-person-observations
uv sync --frozen --all-packages --extra model
ps -eo pid,args | grep -E "bin/px4 |gz sim|colcon|cmake|cc1plus|vins|orbslam|argus-detect|argus-depth|argus-vlm" | grep -v grep   # must be empty
df -h /mnt/c | tail -1                        # at least 5.8 GB free (the bag adds about 0.3 GB until deleted)
```

**In the namespace shell.** The stack, the adapter scripts and the backend all come from this branch, so the console database is migrated to `0012_spatial_memory`:

```bash
cd /home/pandan/ARGUS-worktrees/92-person-observations
unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1
export PYTHONUNBUFFERED=1   # else the detector's "subscribed" line reaches its log only at exit
export ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood ARGUS_HOLD_AFTER_S=90
export ARGUS_RECORD_STEREO=1   # the stack's bag records both stereo images and camera_info (zstd_fast)
export ARGUS_SLM01_OUT=/home/pandan/ARGUS/data/slam/slm01
N=obs02-live-2      # a new name each attempt: run_adapter.sh refuses an existing folder
D=/home/pandan/ARGUS/data/runs; R=$D/$N; S=$ARGUS_SLM01_OUT/$N
PY=$PWD/.venv/bin/python
# The perimeter-sweep mission, approved by the operator through the API (as in M2-SLM01).
perimeter() {
  local R=$1 API TOK H MID HASH
  API=$(python3 -c "import json;print(json.load(open('$R/console.json'))['api_url'])")
  TOK=$(curl -s -X POST -H 'Content-Type: application/json' \
    -d '{"username":"operator","password":"operator"}' "$API/api/v1/auth/login" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
  H="Authorization: Bearer $TOK"
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"label":"m2-obs02"}' "$API/api/v1/runs" >/dev/null
  read -r MID HASH < <(curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{
      "objective": "M2-OBS02 perimeter sweep of demo zone A", "zone_id": "demo-zone-a",
      "uav_ids": ["uav-1"], "task_classes": ["zone_survey"],
      "limits": {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300},
      "interruption_policy": "complete_approved_route", "survey": {"pattern": "perimeter_sweep"}}' \
    "$API/api/v1/missions/manual" \
    | tee "$R/obs02-mission.json" \
    | python3 -c 'import json,sys;d=json.load(sys.stdin);r=d["revisions"][-1];print(d["mission_id"],r["authorization_hash"])')
  python3 -c "import json;r=json.load(open('$R/obs02-mission.json'))['revisions'][-1]['route'];print('route', r['generator_version'], r['pattern'], r.get('survey'));[print(' ', w) for w in r.get('waypoints', [])]"
  read -r -p "mission $MID: perimeter_sweep route above. Approve and dispatch? [y/N] " ok
  [ "$ok" = y ] || return 1
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' \
    -d "{\"expected_revision\": 1, \"authorization_hash\": \"$HASH\"}" "$API/api/v1/missions/$MID/approve" >/dev/null
  until curl -s -H "$H" "$API/api/v1/missions/$MID" | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["readiness"]["ready"] else 1)'; do sleep 1; done
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"expected_revision": 1}' \
    "$API/api/v1/missions/$MID/dispatch" >/dev/null && echo "dispatched $MID"
}

# 1. Stack, then ORB-SLAM3 and its adapter (job 2).
ARGUS_RUN_DIR=$R bash simulation/scripts/sitl_executor.sh console > $R.out 2>&1 &
until [ -e $R/console.json ]; do sleep 2; done
experiments/slam/orbslam3/scripts/run_adapter.sh live $N --px4-run $R > $S.log 2>&1 &
until grep -q "waiting for" $S.log; do sleep 2; done
# 2. Detector (job 3), 240 s of wall time; wait for it to subscribe.
.venv/bin/argus-detect live --device cuda --duration-s 240 --out $D/$N-det \
  --condition world=argus_flood --condition route=perimeter_sweep > $D/$N-det.log 2>&1 &
until grep -q "subscribed" $D/$N-det.log; do sleep 2; done
# 3. Review, approve and dispatch the perimeter sweep; then wait for takeoff and for landed and disarmed.
perimeter $R
last() { tail -1 $R/timeline.jsonl | python3 -c "import json,sys;r=json.loads(sys.stdin.read());sys.exit(0 if $1 else 1)"; }
until last 'r["armed"]'; do sleep 2; done; echo armed
until last 'r["landed"] and r["armed"] is False'; do sleep 2; done; echo "landed and disarmed"
touch $S/stop; wait %2                        # ORB-SLAM3: final histories; alignments.jsonl and alignment.json
wait %3                                       # the detector stops after its 240 s
# 4. Stop the stack: the backend exits and the bag is closed.
touch $R/control/stop; wait %1
# 5. Depth from the recorded stereo pairs, for exactly the detector's captures; then delete the bag.
.venv/bin/argus-depth bag --bag $R/bag --detections $D/$N-det --out $D/$N-dpt > $D/$N-dpt.log 2>&1
$PY experiments/slam/orbslam3/slm01.py pass-marks $S --px4-run $R   # flight and ORB-SLAM3 pass marks (#91)
du -sh $R/bag; rm -rf $R/bag                   # about 0.3 GB; bag-info.txt stays
# 6. Ingest into the flight's database (airborne candidates only), late annotation, two read-backs.
export ARGUS_DATABASE_URL=sqlite:///$R/backend/argus.db ARGUS_DATA_DIR=$R/backend/data
RID=$($PY -c "import sqlite3;print(sqlite3.connect('$R/backend/argus.db').execute('select run_id from runs order by created_at desc limit 1').fetchone()[0])")
.venv/bin/argus-admin observations ingest --run-id $RID --detections $D/$N-det --depth $D/$N-dpt \
  --slam $S | tee $R/obs02-ingest.json
$PY experiments/memory/obs02.py annotate-late | tee $R/obs02-annotation.json
$PY experiments/memory/obs02.py readback --run-id $RID --out $R/obs02-readback-1
$PY experiments/memory/obs02.py readback --run-id $RID --out $R/obs02-readback-2
cmp $R/obs02-readback-1/list.json $R/obs02-readback-2/list.json && echo "list identical"
cmp $R/obs02-readback-1/trace-first-resolved.json $R/obs02-readback-2/trace-first-resolved.json && echo "trace identical"
```

If CUDA is unavailable inside the namespace, use `--device cpu` for the detector, and record the change.

**What to read** (the pass marks for #92):

| Check | Where |
|---|---|
| The flight completes without a PX4 failsafe, and ORB-SLAM3 keeps up | `slm01.py pass-marks` (the #91 marks) |
| The alignment froze `aligned`, and its re-fits are versions | `$S/alignments.jsonl` (every version; `alignment.json` is the latest). Each estimate's `alignment_revision` names the version it used. If there is no alignment, every estimate is `alignment_missing`: a finding, not a failure to hide (the ingest stores them; fixed after `obs02-attempt2`). |
| Every airborne detector candidate is a sighting | `obs02-ingest.json`: `observations_added` plus `excluded_not_airborne` equals the candidates in `$D/$N-det/summary.json`. The memory revision's `airborne_window` lists the excluded ones and why. |
| At least one resolved sighting traces image → box → depth pixel/disparity → calibration → the same capture's pose → alignment | `obs02-before-restart/trace-first-resolved.json` |
| Failures are unresolved with a reason | `report.md`: the reason column. With depth from the bag, `missing_stereo_pair` should be rare (the bag kept the full 20 Hz). |
| The annotation was appended after the sighting | `obs02-annotation.json`; the run's events order `ObservationRecorded` before `SemanticAnnotationAppended` |
| Consistent after restart | `obs02-readback-2/verify.json`: `consistent`, 0 orphans; `cmp` identical. Both read-backs run in fresh processes after the backend and the ingest exited. |

Afterwards, keep the small results: the ingest summary, annotation, read-backs, `alignments.jsonl`, `alignment.json` and `records.jsonl`. The stereo bag is already deleted (step 5). Once the numbers are recorded, delete the other bulky files: the detector frames, the depth run's right images and disparities, and the flight ulog. The sightings' managed copies under `$R/backend/data/observations/` stay.

## Live results

`obs02-live-1`, machine tab, 2026-12-10, at `4868480`: this branch with #91's alignment window and re-fit (`290379f`) merged; clean tree. It ran on the reference laptop under the shared heavy lock, in a loopback-only namespace.
- The shared ORB-SLAM3 adapter install was rebuilt from this commit, from a clean Python build, inside the lock, and checked equal to the sources.
- The detector ran on CUDA.
- The perimeter sweep was dispatched at 16:55:30, completed, and landed and disarmed.

| Check | Result |
|---|---|
| Flight without PX4 failsafe; ORB-SLAM3 keeps up (#91 pass marks) | **All four pass:**<br>- backend execution `completed`, landed and disarmed, 1 flight ulog with no failsafe;<br>- mean RTF 0.999 over 61 armed samples (min 0.951);<br>- capture → pose growth +1.06 ms; 4,991 images received = 4,990 processed + 1 dropped + 0 + 0;<br>- swap growth 18 MB, min MemAvailable 3,614 MB, node and adapter exit 0. |
| The alignment froze `aligned` | **aligned**: version 1 from the startup window, 201 pairs, residual RMS 0.41 m. Then 15 re-fits after history corrections (versions 2–16, `cause: revision`), the last at RMS 0.30 m. |
| Every detector candidate is a sighting | **68 of 68** (`observations_added` 68 = the detector's 68 candidates) |
| At least one resolved sighting traces image → box → depth → calibration → pose → alignment | **Yes**: `trace-first-resolved.json`, capture 48.50 s, depth 13.76 m, at (11.79, −10.08, 2.80) m |
| Failures are unresolved with a reason | **7 resolved, 61 `depth_unavailable`**. Every failing input: `depth_unavailable` 61, `pose_not_yet_available` 7 (captures before ORB-SLAM3 initialized). |
| The annotation was appended after the sighting | **Yes**: `06c56f26`, states `pending` → `completed` |
| Consistent after restart | **Yes**: `verify.json` `consistent`, 68 observations and 68 estimates, 66 artifacts checked, 0 problems, 0 orphans. `list.json` and `trace-first-resolved.json` are identical before and after the stack stopped. |

**Finding: the receive rate with everything live.**
- With ORB-SLAM3, the detector and depth all subscribed to the raw cameras, the Python subscribers received about **8 of the 20 Hz**:
  - depth: 1,967 left and 2,070 right frames over 258 s;
  - detector: 8.2 messages per simulated second, 6 of 474 selection bins missed.
- ORB-SLAM3 (C++) received every frame.
- Depth: 474 selected pairs, **279 (59 %) without a right image**, 195 processed, 0 skipped for a busy matcher. #88 lost 16 % with only the detector beside it.
- Of the 68 regions:
  - 31 had no stereo pair;
  - 14 `no_valid_disparity`;
  - 10 `insufficient_valid_disparity`;
  - 4 `nearer_surface_in_region`;
  - 2 `ambiguous_surfaces`;
  - **7 resolved**.
- The low resolved share is therefore mostly receive loss, then SGBM's usual unresolved cases. It is the #88 finding made worse by the extra subscriber. The remedy (a C++ receiver, pairing from a recording, or complete-pair selection) is the owner's decision.

**Resources:**
- system CPU mean 35.1 %, p95 49.5 %;
- gz-server 79 % of a core; person-detector 22 % (1.6 GB RSS); stereo-depth 7 % (130 MB);
- GPU load mean 25 %, memory max 560 of 4,096 MB.

**Two earlier attempts were not used** (`obs02-attempt2-*`, kept as logs only).
1. **The detector's "subscribed" line is buffered.** With stdout going to a file, `argus-detect` prints it only at exit. The steps' `until grep -q subscribed …` therefore waited out the whole 240 s window, and the flight was dispatched after detector and depth had stopped. Their windows covered only pre-flight time, and the adapter was then stopped mid-climb.
   - The rerun set `PYTHONUNBUFFERED=1`: both subscribed within 8 s.
   - It also waits for landed and disarmed before stopping ORB-SLAM3.
   - The steps above now export `PYTHONUNBUFFERED=1`, and wait for landed and disarmed before stopping ORB-SLAM3.
2. **That attempt exposed an ingest bug.** Its alignment was `alignment_missing` (estimator never initialized). The ingest then failed with "alignment.json is not the latest version in alignments.jsonl" instead of storing unresolved estimates.
   - `sources.py` `_alignment_versions` compares `single.get("alignment_version", 1)` with `versions[-1].get("alignment_version")`. When neither record has a version (alignment missing), that is 1 against `None`.
   - Any run without an alignment failed the ingest. **Fixed after this attempt:** the adapter's unnumbered `alignment_missing` line is version 1. Its real `alignments.jsonl` now reads as `alignment_missing` v1, and `test_the_adapters_unnumbered_missing_alignment_is_version_1` covers it.

**Raw data deleted** after these numbers were taken (owner rule):
- the detector's frames;
- the depth run's stored pairs and disparities;
- the flight ulogs and the stack's bag (all attempts).

The ingest summary, annotation, both read-backs, `alignment.json`, `alignments.jsonl`, `records.jsonl` and the sightings' managed copies under `obs02-live-1/backend/data/observations/` stay.

### Re-run of the post-flight steps at `c6b3b9d`

The flight ran at `4868480`. Since then, #92's ingest code changed: the merges of #91 and `main`, the migration renumbered to `0012`, and the fix for a run without an alignment. So the post-flight steps were re-run offline at `c6b3b9d` (clean tree) on the same flight's outputs. Nothing flew again.

**The flight's own database is not readable by the merged code.** `data/runs/obs02-live-1/backend/argus.db` was written at `4868480` under the pre-renumber revision `0011_spatial_memory`. It is kept as written, but this code refuses to open it ("unknown revision"). The readable copy of the same sightings is the re-run's `data/runs/obs02-live-1-rerun/scratch-gated/argus.db` (`0012_spatial_memory`). Any local database created on this branch before the renumber must be recreated.

**From the original flight** (not re-run; they don't depend on #92's code):
- the flight itself;
- the detector run `obs02-det-live-1` and the depth run `obs02-dpt-live-1`, including the depth `regions` pass;
- the ORB-SLAM3 adapter run `slam/slm01/obs02-live-1`: `records.jsonl`, 16 alignment versions in `alignments.jsonl`;
- the flight ulog assessment (`ulog-assessment.json`; the ulog has since been deleted).

**Re-run at `c6b3b9d`,** in `data/runs/obs02-live-1-rerun/` (8 MB):
1. **Inputs:** the detector frames and depth pairs had been deleted. All 65 files the sightings reference (35 candidate left images, right images and disparities) were restored from the flight database's content-addressed copies. Each was checked against the SHA-256 the detector and depth stages recorded, and the ingest checks them again. The JSON-lines records are the originals.
2. **Ingest, annotation and first read-back:** `obs02.py replay-check` into a fresh scratch database, not the flight's.
   - Ingest: 68 sightings, memory revision 1, **7 resolved, 61 `depth_unavailable`**. Every failing input: `depth_unavailable` 61, `pose_not_yet_available` 7.
   - Re-ingest added 0.
   - Annotation: `pending` → `completed`.
   - Read-back: `verify` consistent; 66 artifacts checked; revisions [1]; 0 problems; 0 orphans.
3. **Second read-back** in fresh processes (`readback-after-restart`): `cmp` finds `list.json` and `trace-first-resolved.json` identical.
4. **Against the flight's own ingest** (`obs02-live-1/obs02-after-restart/list.json`), matched by capture time and confidence: the same 68 sightings, with **0 differences** in status, reasons or position.
5. **Alignment versions used:**
   - the 3 resolved sightings captured before 57.38 s used **v1**, available from its freeze at 57.38 s;
   - the 4 after it used **v16**, the re-fit caused by pose revision 74;
   - camera heights at those 7 captures were 5.0–6.8 m (route altitude 5 m).
6. **`slm01.py pass-marks`:** all four **PASS**, the same as the flight's. The only difference is the source of the ulog verdict: the saved assessment, because the ulog is deleted. The flight's `pass-marks.json` is kept as `pass-marks-flight.json` beside the new one.

### Airborne gate and the depth-gap investigation (2026-12-10)

**Investigation** (by the coordinator; findings in the git-ignored `data/investigations/depth-gap/findings.md`, owner decisions in [the comment on #92](https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7582644342)). In `argus_flood` the only people are the 4 figures on the family-house roof.
- **Live, 68 boxes:**
  - 1 is the family;
  - 25 are the UAV's own shadow on the pad, at takeoff and landing;
  - 42 are trees, shadows, roofs or debris.
- **The 7 live "resolved" sightings are all false positives.** The detector threshold is 0.10 (#87); the owner keeps it, and false positives are for #103 (the VLM) to filter.
- **Replays:** 12 of 77 boxes on `slm01-perim-1` and 27 of 107 on `rep05-dev-1` are the family.
- **Causes of unresolved depth:**
  - live missing right images (31 of 68): the Python subscribers received about 8 of 20 Hz per camera beside ORB-SLAM3, while rosbag2 kept the full rate;
  - the pad shadow, closer than SGBM's 1.67 m reach;
  - SGBM's invalid left 48 px band;
  - heads too close to the camera at 5 m over a 3 m roof.
- **Matcher remedies** (left-border padding, a search-ceiling guard) would change #88's frozen `sgbm-pilot-v1`. They go to [#147](https://github.com/Pandannnnn/ARGUS/issues/147) (matcher v2).
- **Person-search flights will fly at 8 m** (decision on #94 and #101). SLAM evidence stays at 5 m.

**Applied in #92:**
1. **Post-flight depth from the stack's recording** (*Live steps*):
   - the stack bags both stereo image topics and their `camera_info` (`ARGUS_RECORD_STEREO=1`, now lossless `zstd_fast`);
   - `argus-depth bag --detections <live run>` judges exactly the detector's captures after the flight;
   - the bag is deleted after use;
   - #88's contract is unchanged.
2. **Only airborne candidates become sightings** (`f9e6a87`):
   - The window comes from PX4's sensor-derived local position, as the SLAM adapter logged it (`init-references.jsonl`; takeoff is 0.5 m above the first sample, as #91's rule; landing is the last sample above it). No simulator truth is used.
   - Excluded candidates are not recorded as sightings. Their count, reasons (`before_takeoff`, `after_landing`, `never_airborne`) and candidate IDs are kept in the memory revision's `airborne_window`, and the ingest summary prints them.
   - Without references the ingest refuses, unless `--no-airborne-gate` is given; that choice is then recorded as `not_applied`.
   - Tests: the pad captures before takeoff and after landing are excluded and listed, and stay excluded on re-ingest; missing references are refused, then accepted with the gate off; a flight that never leaves the pad records nothing.

**Gated re-runs at `f9e6a87`** (offline, fresh scratch databases, no re-flight). The inputs are the same as in the `c6b3b9d` re-run.

| Run | Candidates | Excluded (before takeoff / after landing) | Sightings | Resolved | Unresolved | Read-back |
|---|---|---|---|---|---|---|
| `obs02-live-1` (window 42.18–95.07 s, 12,794 PX4 samples) | 68 | 25 (7 / 18) | 43 | 7 (all false positives) | 36 `depth_unavailable` | consistent, 54 artifacts, 0 orphans; both read-backs identical |
| `slm01-perim-1` replay | 77 | 27 (20 / 7) | 50 | 20 | 30 `depth_unavailable` | consistent, 103 artifacts, 0 orphans |

- The 25 live exclusions match the investigation's 25 pad-shadow boxes in number. All are captures before 42.18 s or after 95.07 s.
- Of the 21 perimeter sightings without a pose in the ungated run, 20 were pad captures before takeoff. One airborne sighting there still lacks a pose: it was captured before ORB-SLAM3 started tracking.
- Live flight results still to come, for a future flight with the revised steps: depth from the bag, and the gate.

## Owner decisions

The owner approved implementation and accepted decisions 1–4 below on 2026-12-10 ([comment on #92](https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7578228603)). Decisions 6–9 come from the depth-gap investigation ([comment on #92](https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7582644342)).


1. **Contract amendment (implemented, approved):** `Observation.right_image` is now optional.
   - #88's live receive rate leaves 16 % of selected pairs without a right image (`missing_stereo_pair`).
   - The issue requires keeping such sightings, which the contract could not represent.
   - `None` is allowed only with unavailable depth. Existing records are unchanged.
2. **Which scene for the live run.** The live steps use `argus_flood`, the scene #91's live flight and #88's live cost were measured in. The generated development layouts (`flood-dev-a/b`, M2-FLD01) cannot be flown until #97 wires their zones and survey height. Approved: `argus_flood`.
3. **Ingest is post-hoc from run folders,** run while the console run is still active. Streaming transport is #95. The live run therefore shows the stored evidence and estimates, not real-time ingestion latency.
4. **Reason precedence:** the contract keeps one reason, chosen as depth, then pose/tracking/session, then alignment. Every failing input stays in the provenance.
5. **Initializing poses** are unresolved (`pose_not_yet_available`). **Degraded** (IMU-only) poses resolve, with `localization: degraded` kept.
6. **Depth for live runs comes from the stack's recording after the flight** (owner, 2026-12-10). The recording (about 0.3 GB) is deleted after use. #88's contract is unchanged.
7. **Only airborne candidates become sightings** (owner, 2026-12-10). The window comes from PX4's local position.
8. **The detector threshold stays at 0.10** (#87). False positives are filtered later (#103).
9. **Person-search flights fly at 8 m** (#94, #101). Left-band padding and the search-ceiling guard go to #147 (matcher v2).

## Limits

- Controlled-adapter checks are not live integration. The live flight used live depth (59 % of pairs lost); the revised steps (bag depth, airborne gate) have been checked offline on its outputs, not yet flown.
- **The first estimate uses the capture's online pose sample.** Revision batches are read for anchor associations only. Reprojection after corrections, merges reconnecting reset sessions, and hypotheses are #102 and later.
- **The annotation is a controlled fixture** (`controlled-annotator`), not model output. Until #94 stores model crops, a crop capture names the sighting's own left image as both crop and context.
- **No accuracy is claimed.** At the detector's 0.10 threshold, most candidates are not people: live, 67 of 68, and all 7 resolved sightings. No evaluator scoring was run.
