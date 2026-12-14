# M2-OPT01 evidence: SLAM optional for configured runs and live sightings

Issue: [#190](https://github.com/Pandannnnn/ARGUS/issues/190) (M2-OPT, make SLAM optional for configured runs and live sightings). The contract is the issue's "Settled requirements", grilled and approved by the owner in session on 2026-12-14. The architecture decision is [ADR 0023](../adr/0023-run-configuration-and-mission-authority.md), amended in the same PR; its text needs the owner's approval on the PR.

**Status:** built and checked in controlled tests. **The live run by the guide with no SLAM is pending** (*Live run*, below); this record says nothing about real flight behaviour until it is filled in.

## What changed

| Piece | With no SLAM (the default for new profiles) | With ORB-SLAM3 selected |
|---|---|---|
| Run profile (`profile_schema.py`) | `slam` is `null` or absent. The catalog offers "No SLAM" first (`pipeline: none`, `configuration_id: null`) | `{configuration_id}` as before; an existing profile keeps its selection and its settings hash |
| Resolution and snapshot | the SLAM catalog is not read; the snapshot records `"slam": null` | unchanged |
| Launch configuration (`launch.py`) | no `uav-1.slam` readiness line, no ORB-SLAM3 instruction, no `init_reference_topic`; the vehicle is `x500_stereo` (`NO_SLAM_VEHICLE`); drift and `GET /runs/{id}/runtime` check no adapter, and one that runs anyway is neither a problem nor drift | unchanged; the vehicle and the initialization reference still come from the SLAM configuration |
| Executor (`argus_executor`) | logs PX4's `VehicleLocalPosition` to `<run_dir>/px4-local-position.jsonl` (at most 10 rows a second, the row format of `init-references.jsonl`) and journals it as `local_position` entries, before the detector's lines | unchanged: no executor log; the SLAM adapter's references are journaled as before |
| Live sync (`live_sync.py`) | a sighting waits only for the calibration and the airborne gate, then is recorded unresolved `no_position_source` (depth pending after it); the gate reads the executor's samples, and its source ends with the detector stage, so nothing waits forever | unchanged: waits for the estimator declaration and its pose |
| After-flight ingest (`ingest.py`, `argus-admin observations ingest`) | `--slam` may be left out; `--local-position <stack>/executor/px4-local-position.jsonl` (a file or its folder) decides the gate | `--slam` as before (the gate reads `init-references.jsonl` unless `--local-position` is given) |
| Contract | `UnresolvedReason.no_position_source` (schema and a valid fixture) | — |
| Dashboard Run setup | "No SLAM" selected for a new profile; the resolved settings say "No SLAM: sightings are recorded unplaced"; "needs an admitted SLAM configuration" is gone | ORB-SLAM3 selectable as before |
| Guide (`m2_run.sh`, `m2_preflight.py`, README) | the default: no orb-slam3 check (`skip  orb-slam3`), no `slam` terminal (it refuses), perception needs no SLAM folder, `wait-sync --no-slam`, read-back without history, the three pass marks that do not concern ORB-SLAM3 | `up <name> --slam orbslam3` runs the guide as before #190 |

The executor's PX4 samples decide the airborne gate only. No capture pose, alignment or position comes from them (PX4 capture poses are [#194](https://github.com/Pandannnnn/ARGUS/issues/194), EVD-NAV).

## Controlled checks

| Acceptance item | Tests |
|---|---|
| 1. "No SLAM" is a profile choice and the default; the checklist turns green and Start run works without ORB-SLAM3; ORB-SLAM3 profiles still work | `apps/backend/tests/test_run_profiles.py`: `test_no_slam_is_a_profile_choice_and_the_default_for_new_profiles`, `test_an_orbslam3_profile_keeps_its_selection_and_hash` (the settings hash main computed before #190). `test_run_setup.py`: `test_the_catalog_offers_no_slam_first_and_a_profile_saves_it_as_null`, `test_without_slam_the_checklist_has_no_slam_line_and_turns_green`. `test_launch_configuration.py`: `test_without_slam_the_launch_has_no_orbslam3_step_and_expects_no_adapter`, `test_without_slam_a_run_starts_with_no_adapter_and_ignores_one_that_runs`. The ORB-SLAM3 path: every earlier test in these files, unchanged. Dashboard: `RunSetup.test.tsx`, "no SLAM (#190)" and the updated create test |
| 2. With no SLAM, live and after-flight sightings are recorded unplaced with `no_position_source`; none waits forever | `apps/backend/tests/test_observation_sync.py`: `test_without_slam_sightings_are_recorded_unplaced_and_none_waits_forever` (the executor's own journal, follower and uploader against the real application), `test_without_slam_a_flight_that_never_left_the_pad_records_nothing`; the SLAM path still waits for its estimator (`test_a_sighting_waits_for_its_estimator_and_calibration_then_is_recorded`). `test_spatial_memory.py`: `test_without_slam_every_airborne_sighting_is_recorded_unplaced`, `test_without_slam_the_gate_needs_the_executors_log_unless_turned_off`, `test_the_cli_ingests_without_slam`. `packages/contracts`: the `observation_estimate__no_position_source` fixture and the committed schema |
| 3. The airborne gate works from journaled PX4 local position without SLAM | the live-sync and ingest tests above (before takeoff, after landing, never airborne; the gate's recorded source). `runtime/ros2_ws/src/argus_executor/test/test_observations.py`: `test_the_px4_local_position_log_keeps_ten_rows_a_second_in_the_references_format`, `test_with_no_slam_the_follower_journals_the_executors_px4_local_position` |
| 4. Guide, preflight, `m2_run.sh` and dashboard support the no-SLAM path | `simulation/tests/test_m2_preflight.py`: `test_with_no_slam_the_orbslam3_build_is_not_checked`, `test_the_command_line_defaults_to_no_slam_and_writes_the_choice`. `simulation/tests/test_m2_run.py`: `test_a_session_has_no_slam_by_default_and_skips_the_orbslam3_check`, `test_the_slam_choice_is_none_or_orbslam3`, `test_a_session_with_no_slam_has_no_orbslam3_terminal`, `test_without_slam_the_parts_need_no_slam_folder`. `experiments/memory/tests/test_qa01.py`: `test_without_slam_synchronized_needs_no_slam_stage_nor_the_px4_samples`. `experiments/slam/orbslam3/tests/test_slm01_tools.py`: `test_pass_marks_of_a_flight_with_no_slam` |
| 5. One live run by the guide with no SLAM | pending: *Live run* below |

These are controlled checks: temporary databases, controlled stage folders and a controlled ground link. They do not show that a real flight behaves this way.

## Live run (machine tab)

One run by the README guide with no SLAM, `ARGUS_VEHICLE=x500_stereo` (the launcher's stack sets it), flown without the 3D view. Session name `m2opt01-live-1`. Run from the PR's checkout; it needs the machine to itself.

**Before the session** (in `/home/pandan/ARGUS-worktrees/190-slam-optional`, at the PR head):

```bash
cd /home/pandan/ARGUS-worktrees/190-slam-optional
git log --oneline -1                                   # record the commit
export ARGUS_DATA=/home/pandan/ARGUS/data              # the generated scenes and the Fuel cache
# The executor changed (#190): build it from this checkout (a heavy job).
flock /home/pandan/.local/share/argus-watch/heavy.lock bash -c \
  'cd runtime/ros2_ws && source /opt/ros/jazzy/setup.bash && source ~/argus-deps/ws_px4/install/setup.bash \
   && colcon build --packages-select argus_bringup argus_executor'
bash simulation/scripts/m2_run.sh preflight            # expect "SLAM none", "skip  orb-slam3", "preflight: ok"
```

**The session** (every terminal: `cd` to the worktree and `export ARGUS_DATA=/home/pandan/ARGUS/data` first):

| Terminal | Command | Wait for |
|---|---|---|
| 1 | `openclaw --profile argus gateway --port 18789` | `[gateway] ready` |
| 2 | `flock -n /home/pandan/.local/share/argus-watch/heavy.lock bash simulation/scripts/m2_run.sh up m2opt01-live-1` | `M2 session m2opt01-live-1 is up`; the next steps say "No SLAM: there is no terminal 4" |
| 3 | `bash simulation/scripts/m2_run.sh stack m2opt01-live-1` | `executor journal following …/{det,dpt,vlm}` and `stack ready: uav-1 fresh` |
| 5 | `bash simulation/scripts/m2_run.sh perception m2opt01-live-1` | `>>> NOW: review the proposal in the dashboard` |
| 6 | `bash simulation/scripts/m2_run.sh report m2opt01-live-1` | `report emitted for flood-dev-a` |

Terminal 2 holds the heavy-job lock for the whole session; the other terminals run inside it, without `flock`. Do not start terminal 4.

**In the dashboard** (http://127.0.0.1:5173, `operator` / `operator`):
1. Run setup, **New profile**: UAV `uav-1`, scene `flood-dev-a` / `baseline`, report source `m2-flood-dev-a`. Check that **SLAM configuration** already shows **No SLAM**. Save, then **Prepare launch**.
2. Check **Launch by hand**: scenario, report monitor, `uav-1: PX4 SITL, Gazebo and executor` (with `ARGUS_VEHICLE=x500_stereo`), verification; **no** SLAM adapter step. **Resolved run settings** shows "No SLAM: sightings are recorded unplaced".
3. After terminal 3 is ready: **Readiness** lists six lines (no `uav-1: SLAM adapter`) and shows **Ready to start**. Screenshot it. Click **Start run**.
4. Start terminal 5, wait for `>>> NOW`, start terminal 6. Open the proposed mission, check the route (zone `flood-dev-a`, lawnmower at 12 m), **Approve** (confirm), **Dispatch**.
5. When terminal 5 prints `>>> DONE`: open **Sightings** on the mission page (each says `Position unresolved: no position source`), screenshot, then **End run**. Ctrl-C terminal 3, then terminal 2.

**Record the pass marks** (after `>>> DONE`, before deleting anything):

```bash
E=$ARGUS_DATA/runs/m2opt01-live-1
R=$(cat $E/current-stack)
cat $E/pass-marks.txt                                  # the three marks that do not concern ORB-SLAM3
grep -E "synchronized|NOT synchronized" $E/perception.log
grep -E "^sightings:|recording verdict" $E/perception.log
wc -l $R/executor/px4-local-position.jsonl
python3 - "$E" <<'PY'
import collections, json, sqlite3, sys
from pathlib import Path
e = Path(sys.argv[1])
config = json.loads((e / "readback/run-configuration.json").read_text())
print("snapshot slam:", config["configuration"]["slam"])
export = json.loads((e / "readback/run-export.json").read_text())
verified = [v for v in export["events"] if v["event_type"] == "RuntimeVerified"]
print("RuntimeVerified:", len(verified), "slam in report:",
      verified[0]["payload"]["observed"]["uavs"]["uav-1"]["runtime"]["report"]["slam"] if verified else None)
print("RuntimeChanged:", sum(v["event_type"] == "RuntimeChanged" for v in export["events"]))
sightings = json.loads((e / "sightings.json").read_text())
print("sightings:", len(sightings), collections.Counter((s["status"], s["unresolved_reason"]) for s in sightings))
(stream,) = json.loads((e / "readback/sync.json").read_text())
print("sync waiting:", stream["waiting"], "excluded:", stream["excluded"], "entries:", stream["entries"])
print("journal kinds:", stream["kinds"])
db = sqlite3.connect(f"file:{e / 'backend/argus.db'}?mode=ro", uri=True)
gates = collections.Counter()
for (evidence,) in db.execute("SELECT evidence_json FROM observations"):
    gate = json.loads(evidence).get("airborne_window") or {}
    gates[(gate.get("status"), gate.get("source"), gate.get("start_ns"))] += 1
print("airborne gate of the recorded sightings:", dict(gates))
print("capture poses:", db.execute("SELECT COUNT(*) FROM memory_capture_poses").fetchone()[0],
      "alignments:", db.execute("SELECT COUNT(*) FROM memory_alignments").fetchone()[0])
PY
```

**Pass criteria** (the issue's live acceptance):
- **Checklist green without ORB-SLAM3:** the readiness screenshot (six lines, Ready to start); `snapshot slam: None`; one `RuntimeVerified` with `slam in report: None`.
- **Sightings synced as unplaced:** every sighting `('unresolved', 'no_position_source')`; `sync waiting: {}`; terminal 5 printed `synchronized`; `journal kinds` has `local_position` and no `slam_record`.
- **Airborne gate works:** every recorded sighting's gate is `('window', 'px4/vehicle_local_position via the executor, live', <takeoff time>)`; pad captures, if any, are counted under `excluded` as `before_takeoff` or `after_landing`; `capture poses: 0 alignments: 0`.
- **Pass marks recorded:** `pass-marks.txt` with its three marks (flight without PX4 failsafe, mean real-time factor ≥ 0.9, no memory crisis), each PASS or FAIL with its evidence, copied here.

**After recording:** delete the raw bags no open work needs (`$ARGUS_DATA/replay/m2opt01-live-1/bag`, and `$R/bag` if the stack recorded one).

## Live run results

Pending.
