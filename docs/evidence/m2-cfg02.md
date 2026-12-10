# M2-CFG02 evidence: launch configuration and runtime matching

Issue: [#97](https://github.com/Pandannnnn/ARGUS/issues/97). The contract is the owner-confirmed grilling record in the issue body (2026-12-05). The owner approved implementation on 2026-12-10 ([comment on #97](https://github.com/Pandannnnn/ARGUS/issues/97)). It follows [ADR 0023](../adr/0023-run-configuration-and-mission-authority.md), the [run setup plan revision](../decisions/run-setup-plan-revision.md) and #96's decision 2 (the profile's report filters are enforced against the running monitor at run start; [M2-CFG01](m2-cfg01.md)).

**Status: controlled checks pass, and the real launch session passed** (2026-12-10, *Real results*). The matching manual launch verified and started (201, `RuntimeVerified`). Drift during that run was recorded (`RuntimeChanged`). A deliberately mismatched ORB-SLAM3 configuration blocked the next start (409 `not_ready`, `uav-1.slam: mismatch: settings_sha256`). No flight was flown. The dashboard is #98 (run-setup dashboard).

## What was built

The flow is choose a profile → prepare → launch by hand → verify → start the configured run. ARGUS starts, stops and supervises no process.

- **Runs** (`apps/backend/src/argus_backend/features/runs/launch.py`):
  - **Prepare** (`POST /api/v1/run-profiles/{id}/launch-configuration`) resolves the profile exactly as a run start would. It returns four things:
    - `launch_sha256`: the identity of the resolved configuration, without its resolution time;
    - the resolved configuration;
    - `expected_runtime`: what the running components must report;
    - manual `instructions`: the scene to generate, the report monitor filters, the PX4/Gazebo/executor command and the ORB-SLAM3 adapter command.

    It stores and starts nothing.
  - **Verify** (`POST /api/v1/run-profiles/{id}/launch-verification`) compares what is running with the prepared configuration and returns `{verified, problems, observed}`. Each problem names a component, a code (`missing`, `stale`, `unavailable` or `mismatch`) and what to correct.
  - **Start** (`POST /api/v1/runs` with `profile_id` and `launch_sha256`) repeats the whole check while holding the database write lock. It refuses with 409 in three cases:
    - no `launch_sha256`: `not_ready`;
    - a profile or pinned file that no longer resolves to `launch_sha256`: `hash_mismatch`;
    - any runtime problem: `not_ready`, with the problems in the detail.

    A successful start records `RuntimeVerified` with everything each component reported.
  - **Drift** during a configured run: a participant's runtime report that changes how it compares is appended once as `RuntimeChanged`. That covers a restart, another loaded configuration and lost liveness. `GET /api/v1/runs/{id}/runtime` shows the current comparison. The snapshot is never rewritten, and dispatch keeps its own readiness checks.
- **What is checked**, per component:

  | Component | Reported by | Must match |
  |---|---|---|
  | `report_monitor` | the backend's running monitor | the profile's `sources`, `zone_ids`, `max_age_s`, `future_tolerance_s` |
  | `<uav>.fleet` | Fleet (executor telemetry) | registered, fresh (`ARGUS_TELEMETRY_STALE_S`), `available` |
  | `<uav>.runtime` | the executor's runtime report | received within `ARGUS_TELEMETRY_STALE_S` |
  | `<uav>.executor` | the executor | the participant's PX4 namespace |
  | `<uav>.scenario` | the executor, from Gazebo transport (`gz topic -l`) | exactly the scenario's world, read within 30 s |
  | `<uav>.slam` | the ORB-SLAM3 adapter (`/<uav>/slam/runtime`), forwarded by the executor within 5 s | the items below |

  For `<uav>.slam`, the adapter must report:
  - the declared pipeline;
  - the patched native tree;
  - the SHA-256 of the `pins.json` and the calibration it loaded;
  - the SHA-256 of the settings file the native node loaded, equal to what the pinned generator renders from the pinned calibration;
  - `historical_corrections: native`;
  - the initialization reference `/<ns>/fmu/out/vehicle_local_position_v1`;
  - native output within 5 s.
- **Fleet** (`features/fleet/runtime.py`, migration **`0013_runtime_reports`**):
  - `POST /api/v1/executors/{uav_id}/runtime` (the executor bound to that UAV) stores the latest report per UAV.
  - `GET /api/v1/fleet/{uav_id}/runtime` reads it back.
- **SLAM catalog** (`config/slam/orbslam3-stereo-inertial-v1.json`):
  - It now also pins the vehicle calibration (`simulation/models/x500_stereo/calibration.json`).
  - It has a `runtime` block: the declared pipeline, native tree, expected settings hash, history capability, initialization reference and vehicle.
  - A test recomputes the block from the pinned files: the patched tree from `pins.json`, the settings hash from the pinned generator and calibration, the rig hash, the pipeline name and the topic in `run_adapter.sh`.
  - #91 admitted the entry (`docs/evidence/m2-slm01.md`); the launch tests use the shipped entry itself.
- **ORB-SLAM3 adapter** (`argus_slam.orbslam3.node`): every second it publishes its runtime identity (`std_msgs/String`, JSON, latched) on `/uav_1/slam/runtime`.
  - It hashes the files it was given: `pins`, `settings` (the file the native node loads) and `calibration`.
  - It also reports the native tree, the declared capabilities (now one constant shared with its declaration), the initialization reference and native liveness.
  - `run_adapter.sh` passes those files and the built tree. It takes `ARGUS_SLAM_INSTALL` (another adapter install) and `ORB01_SET` (labelled tuning overrides, recorded in `run.json`).
- **Executor** (`argus_executor/runtime.py`, `sync.py`, `executor_node.py`):
  - It forwards the adapter identity and the Gazebo world names every 2 s.
  - It reads the world with `gz topic -l` every 10 s, on its own thread, without ROS's bundled Gazebo libraries.
  - Flight logic is unchanged.
- **Native external stack:** `docker/simulation-console.py` takes `ARGUS_EXECUTOR_DIR`, so `sitl_executor.sh external` runs PX4, Gazebo and the executor natively against a backend started separately. This is the "launch by hand" stack.
- **Not in a profile:** the detector and depth. `ProfileSettings` has no such choice yet, so nothing is checked for them.

## Acceptance criteria

| Criterion | As built | Controlled check (`apps/backend/tests/test_launch_configuration.py`) | Real evidence |
|---|---|---|---|
| Flow: choose/load profile, prepare, launch by hand, verify, start; nothing launched or supervised | Prepare/verify/start endpoints. The instructions are text; ARGUS spawns no process | `test_prepare_resolves_and_instructs_but_starts_nothing` (no `Popen`), `test_prepare_launch_verify_start` | **Met**: *Real results*, matching launch (201) |
| Missing, stale, unavailable or mismatched UAV/scenario/SLAM/configuration evidence prevents the start, with an actionable reason | Each problem names the component, code and correction; the start refuses with them | 18 parametrized cases in `test_each_missing_stale_unavailable_or_mismatched_input_blocks_the_start`, plus `test_stale_telemetry_and_runtime_block_the_start`, `test_the_running_report_monitor_must_have_the_profile_filters`, `test_a_configured_run_needs_the_prepared_configuration` | **Met**: *Real results*, mismatched configuration (409 `not_ready`) |
| Actual ORB-SLAM3 and advanced-file versions/hashes match the snapshot; simulated responses alone do not establish this | The adapter hashes the files it loaded; the backend compares them with the catalog pins | `test_the_adapter_identity_from_the_real_files_matches`: the adapter's own identity code on the real pinned files verifies, and one tuning override does not. Still controlled | **Met**: `RuntimeVerified` on the real pinned node, settings `b68bc06f…` equal the catalog's |
| Settings stay fixed; drift stays visible and never rewrites evidence; dispatch keeps its validation and PX4 failsafes | The snapshot is immutable (#96). `RuntimeChanged` and the run runtime view; dispatch and executor flight logic unchanged | `test_drift_during_a_run_is_recorded_and_never_rewrites_the_snapshot`, `test_unconfigured_runs_ignore_runtime_reports` | **Met**: three `RuntimeChanged` (stale, then mismatch) in the run; one `RunConfigured`, never rewritten |
| Verify the actual pinned runtime, history capability, calibration, initialization provenance and configuration; selection alone is insufficient | `<uav>.slam` checks the tree, pins, calibration, settings, `historical_corrections`, initialization reference and liveness | `odometry only`, `no init reference`, `calibration`, `native tree`, `pins`, `settings`, `no native output` cases | **Met**: the real read-back carries tree, pins, calibration, settings, `historical_corrections: native`, the PX4 reference topic and liveness. The `settings` mismatch and `no native output` were seen live. |
| Verification-to-start race | The start rechecks under the write lock that runtime reports also take | `test_a_restart_with_other_settings_after_verification_blocks_the_start`, `test_telemetry_going_stale_after_verification_blocks_the_start`, `test_a_report_landing_before_the_check_is_checked`, `test_a_report_racing_the_start_is_either_checked_or_recorded` (a report sent during the check waits for the lock, then lands in the run as `RuntimeChanged`) | — |

Other controlled checks:
- the executor: `test_runtime.py` and two new `test_sync.py` cases (44 executor tests pass with ROS sourced);
- the adapter identity: `runtime/ros2_ws/src/argus_slam/test/test_orbslam3_runtime.py`;
- the updated #96 tests, whose configured runs now prepare and launch in a controlled way (`apps/backend/tests/launch_support.py`).

## Real evidence

One stack session in the machine herdr tab, from this worktree. It records three things:
1. a **matching manual launch** that verifies and starts a configured run;
2. drift during that run;
3. a **deliberately mismatched loaded configuration** (ORB-SLAM3 relaunched with `ORB01_SET="ORBextractor.nFeatures=1500"`) that blocks the next run start.

No flight is flown; the UAV stays on the pad.

**Why a generated flood scene, not `argus_flood`.** A run profile can only select a development scene from `simulation/scenes` (#96). `argus_flood` is the visual demo world and has no scene config, so no profile can name it. The stack is otherwise the ORB-SLAM3 stack of the M2-SLM01 live flight: `x500_stereo`, single UAV, ORB-SLAM3 live beside SITL. It runs in `flood-dev-a`/`baseline` (world `flood_dev_a_baseline`).

**Admission.** The session ran before #91 merged, while the shipped entry was still `pending`, so it used an admitted copy of the same entry (the same pinned files) from `ARGUS_SLAM_CONFIGS_DIR`. `main` now carries the entry admitted by #91: a rerun skips that step and leaves `ARGUS_SLAM_CONFIGS_DIR` unset.

### 1. Builds, once (outside the namespace, holding the heavy lock)

```bash
W=/home/pandan/ARGUS-worktrees/97-launch-config
cd $W
flock /home/pandan/.local/share/argus-watch/heavy.lock bash -c '
  set -e
  source /opt/ros/jazzy/setup.bash
  source ~/argus-deps/ws_px4/install/setup.bash
  # The executor of this branch, into the worktree (sitl_executor.sh sources it):
  (cd runtime/ros2_ws && nice -n 10 colcon build --packages-select argus_bringup argus_executor)
  # The adapter of this branch, into its own install. The shared argus_install stays as is
  # for the other agents replaying SLAM.
  cd ~/argus-deps/orbslam3
  PYTHONNOUSERSITE=1 nice -n 10 colcon build --parallel-workers 1 \
    --base-paths '"$W"'/runtime/ros2_ws/src/argus_slam_msgs '"$W"'/runtime/ros2_ws/src/argus_slam \
    --build-base argus_build_cfg02 --install-base argus_install_cfg02'
# The flood scene (from the profile's prepared instructions) and its people models, while
# the network is still available. The generator writes ARGUS_GZ_RENDER_PLUGIN into the world's
# Sensors plugin; without the Harmonic plugin it writes `ogre2`, which resolves to Gazebo Jetty's
# plugin and crashes the camera sensors (seen on 2026-12-10). Source the render setup first:
(source simulation/scripts/gz_harmonic_env.sh && source simulation/scripts/gpu_render_env.sh \
  && python3 simulation/scripts/generate_flood_scene.py simulation/scenes/flood-dev-a.json)
python3 docker/cache-scene-assets.py --assets simulation/scenes/assets.json --cache-dir $W/data/fuel
df -h /mnt/c | tail -1      # keep more than 5 GB free
```

### 2. The session shell (loopback only; holds the heavy lock until `exit`)

```bash
export W=/home/pandan/ARGUS-worktrees/97-launch-config   # exported: the namespace shell keeps it
cd $W
flock /home/pandan/.local/share/argus-watch/heavy.lock \
  unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1
export GZ_FUEL_CACHE_PATH=$W/data/fuel
E=$W/data/cfg02; mkdir -p $E/backend $E/slam
J() { python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }

# A backend started by hand, persistent for the session. Its report monitor is the
# profile's (config/monitors/demo.json, unnarrowed).
export ARGUS_DATABASE_URL=sqlite:///$E/backend/argus.db ARGUS_PRINCIPALS_FILE=$E/backend/principals.json
export ARGUS_DATA_DIR=$E/backend/data ARGUS_REPORT_MONITOR=$W/config/monitors/demo.json
mkdir -p data/feeds && touch data/feeds/demo.jsonl
# Admitted copy of the then-pending entry (same pinned files). Skip on main, where #91 admitted it.
python3 - <<'PY'
import json
e = json.load(open("config/slam/orbslam3-stereo-inertial-v1.json"))
e["admission"] = {"status": "admitted", "issue": 91, "evidence": "docs/evidence/m2-slm01.md"}
json.dump(e, open("data/cfg02/slam/orbslam3-stereo-inertial-v1.json", "w"), indent=2)
PY
export ARGUS_SLAM_CONFIGS_DIR=$E/slam
uv run --frozen alembic -c apps/backend/alembic.ini upgrade head
OP=$(uv run --frozen argus-admin principals add --kind operator | awk '/^token:/{print $2}')
EX=$(uv run --frozen argus-admin principals add --kind executor --uav uav-1 | awk '/^token:/{print $2}')
uv run --frozen argus-admin uavs add uav-1 --model gz_x500_stereo --namespace uav_1
uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000 \
  > $E/backend/backend.log 2>&1 &
BACKEND=$!
API=http://127.0.0.1:8000; H="Authorization: Bearer $OP"; C='Content-Type: application/json'
until curl -sf $API/api/v1/health >/dev/null; do sleep 1; done
```

### 3. Choose the profile, prepare

```bash
curl -s -X POST -H "$H" -H "$C" $API/api/v1/run-profiles -d '{"name": "cfg02 dev A",
  "settings": {"uav_ids": ["uav-1"], "scenario": {"scene_id": "flood-dev-a", "variant": "baseline"},
  "reports": {"monitor_id": "demo"}, "slam": {"configuration_id": "orbslam3-stereo-inertial-v1"}}}' \
  > $E/profile.json
PID=$(J $E/profile.json 'd["profile_id"]')
curl -s -X POST -H "$H" -H "$C" -d '{"expected_revision": 1}' \
  $API/api/v1/run-profiles/$PID/launch-configuration > $E/prepared.json
LSHA=$(J $E/prepared.json 'd["launch_sha256"]'); echo "launch $LSHA"
python3 - $E/prepared.json <<'PY'
import json, sys
for step in json.load(open(sys.argv[1]))["instructions"]:
    print(f"- {step['component']}: {step['action']}\n    {step.get('command') or step.get('config')}")
PY
verify() {  # $1 = output file; prints verified and the problems
  curl -s -X POST -H "$H" -H "$C" -d "{\"launch_sha256\": \"$LSHA\"}" \
    $API/api/v1/run-profiles/$PID/launch-verification > $1
  J $1 '(d["verified"], [p["component"] + ": " + p["code"] + ": " + p["detail"] for p in d["problems"]])'
}
verify $E/verify-0-before-launch.json   # expect False: runtime missing (nothing launched yet)
```

### 4. Launch by hand, from the prepared instructions

```bash
R=$E/stack; mkdir -p $R
ARGUS_VEHICLE=x500_stereo ARGUS_GZ_WORLDS_DIR=data/scenes/flood-dev-a/baseline \
PX4_GZ_WORLD=flood_dev_a_baseline ARGUS_EXTERNAL_BACKEND=$API ARGUS_EXECUTOR_KEY=$EX \
ARGUS_EXECUTOR_DIR=$R/executor ARGUS_RUN_DIR=$R ARGUS_ROS_INSTALL=$W/runtime/ros2_ws/install \
  bash simulation/scripts/sitl_executor.sh external > $E/stack.out 2>&1 &
STACK=$!
until curl -s -H "$H" $API/api/v1/fleet/uav-1 | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["fresh"] else 1)'; do sleep 3; done
export ARGUS_SLM01_OUT=$E/slam-runs ARGUS_SLAM_INSTALL=$HOME/argus-deps/orbslam3/argus_install_cfg02
experiments/slam/orbslam3/scripts/run_adapter.sh live match-1 --px4-run $R > $E/match-1.log 2>&1 &
MATCH=$!
until grep -q "waiting for" $E/match-1.log; do sleep 2; done
```

### 5. Verify and start: the matching launch

```bash
for i in $(seq 1 40); do verify $E/verify-1-match.json | tee /dev/stderr | grep -q '^(True' && break; sleep 3; done
curl -s -H "$H" $API/api/v1/fleet/uav-1/runtime > $E/runtime-readback-match.json   # identity readback
curl -s -o $E/start-1-match.json -w 'start: HTTP %{http_code}\n' -X POST -H "$H" -H "$C" \
  -d "{\"label\": \"m2-cfg02 matching launch\", \"profile_id\": \"$PID\", \"profile_revision\": 1, \"launch_sha256\": \"$LSHA\"}" \
  $API/api/v1/runs                                    # expect 201
RUN=$(J $E/start-1-match.json 'd["run_id"]')
```

**Accept the matching launch only if:**
- the start returned **201**;
- `verify-1-match.json` has `verified: true`;
- `runtime-readback-match.json` shows these values:
  - `world.names == ["flood_dev_a_baseline"]`;
  - `slam.native_tree == f83934d12f3c9c269540a53e0779b22f8e66b723`;
  - `slam.settings_sha256 == sha256:b68bc06f…4966` (the catalog's);
  - `slam.calibration_sha256 == sha256:e84f402e…3aa4`;
  - `slam.capabilities.historical_corrections == "native"`;
  - `slam.init_reference_topic == /uav_1/fmu/out/vehicle_local_position_v1`;
  - a small `slam.native_age_s`.

### 6. Drift during the run, then the mismatched configuration blocks the next start

```bash
touch $E/slam-runs/match-1/stop; wait $MATCH          # the matching adapter stops
ORB01_SET="ORBextractor.nFeatures=1500" \
  experiments/slam/orbslam3/scripts/run_adapter.sh live mismatch-1 --px4-run $R > $E/mismatch-1.log 2>&1 &
MISMATCH=$!
until grep -q "waiting for" $E/mismatch-1.log; do sleep 2; done
sleep 10
curl -s -H "$H" $API/api/v1/runs/$RUN/runtime > $E/run-runtime-drift.json   # matches: false
curl -s -X POST -H "$H" $API/api/v1/runs/$RUN/end > /dev/null
curl -s -H "$H" $API/api/v1/runs/$RUN/export > $E/run-export-match.json
J $E/run-export-match.json '[(e["event_type"], e["payload"].get("matches")) for e in d["events"] if e["event_type"].startswith("Runtime")]'
verify $E/verify-2-mismatch.json                      # expect False: uav-1.slam: mismatch: settings_sha256
curl -s -o $E/start-2-mismatch.json -w 'start: HTTP %{http_code}\n' -X POST -H "$H" -H "$C" \
  -d "{\"label\": \"m2-cfg02 mismatched\", \"profile_id\": \"$PID\", \"profile_revision\": 1, \"launch_sha256\": \"$LSHA\"}" \
  $API/api/v1/runs                                    # expect 409
J $E/start-2-mismatch.json 'd["reason"] + ": " + d["detail"]'
```

**Accept the mismatch only if:**
- the second start returned **409 `not_ready`**, and its detail names `uav-1.slam: mismatch: settings_sha256` with the catalog's hash as the requirement;
- `data/cfg02/slam-runs/mismatch-1/run.json` records `orb01_set`;
- the run export has `RuntimeVerified` then `RuntimeChanged` entries:
  - the adapter stopping (stale, `matches: false`);
  - the mismatched adapter (`matches: false`, `settings_sha256`).
- The run's `configuration` is unchanged.

### 7. Teardown and what to keep

```bash
touch $E/slam-runs/mismatch-1/stop; wait $MISMATCH
kill -TERM $STACK; wait $STACK
kill $BACKEND; wait $BACKEND
exit                                                  # leaves the namespace and frees the heavy lock
du -sh $W/data/cfg02; rm -rf $W/data/cfg02/stack/bag  # the PX4 bag is not needed for this record
```

Keep the JSON files in `data/cfg02/`, `stack.out`, `stack/env.txt`, `stack/executor/` and the two `slam-runs/*/run.json`. Record the results here, then delete the rest (`data/cfg02/slam-runs/*/native`, the ulogs).

## Real results (2026-12-10)

Machine tab, at `5222915` (clean tree), on the reference laptop. It ran under the shared heavy lock, in a loopback-only namespace, with the steps above run as one script.
- The executor was built into the worktree.
- The adapter went into its own `argus_install_cfg02`, checked equal to this commit's sources; the shared `argus_install` was untouched.
- Scene `flood-dev-a`/`baseline`; `x500_stereo` on the pad.

**First attempt not used** (`data/cfg02-attempt1-ogre2-crash`). PX4 exited at startup with return value 15: Gazebo's Sensors system segfaulted in `RenderUtil::Init`, because "Found no render engine plugins in [gz-rendering-ogre2]". The scene had been generated without the render setup, so its world named `ogre2`. That resolves to Gazebo Jetty's plugin, and the world's own setting overrides the stack's `server.config` fix. The scene was regenerated with the Harmonic plugin (step 1 now says so), and the session ran again.

**Matching launch:**

| Check | Result |
|---|---|
| Before launch | `verify-0`: False, `uav-1.fleet: missing` and `uav-1.runtime: missing` (nothing launched) |
| Verification | `verify-1`: False on the first try (`uav-1.slam: unavailable: no output yet`), **True** 3 s later |
| Start | **HTTP 201**, run `f43c52c6` |
| Runtime read-back | `world.names` `["flood_dev_a_baseline"]`; `slam.native_tree` `f83934d12f3c9c269540a53e0779b22f8e66b723`; `settings_sha256` `sha256:b68bc06f…4966` (the catalog's); `calibration_sha256` `sha256:e84f402e…3aa4`; `historical_corrections` `native`; `init_reference_topic` `/uav_1/fmu/out/vehicle_local_position_v1`; `native_age_s` 0.004 |
| Launch hash | prepared `sha256:ee8579aa…` = the one in `RuntimeVerified` |

**Drift, then the mismatched configuration** (`ORB01_SET="ORBextractor.nFeatures=1500"`):

| Check | Result |
|---|---|
| Run events | `RunStarted`, `RunConfigured` (once), `RuntimeVerified`, then three `RuntimeChanged`:<br>- the matching adapter stopping (`stale`: no output for 2 s);<br>- the mismatched adapter starting (`mismatch: settings_sha256` and `unavailable`);<br>- the mismatched adapter running (`mismatch: settings_sha256`).<br>Then `RunEnded`. |
| Run runtime view during drift | `matches: false`, `uav-1.slam: mismatch` |
| The run's configuration | unchanged: one `RunConfigured`, nothing rewritten |
| `mismatch-1/run.json` | `orb01_set: ORBextractor.nFeatures=1500` |
| `verify-2` | False: `uav-1.slam: mismatch: settings_sha256 is 'sha256:9240f283…', the prepared configuration requires 'sha256:b68bc06f…'` |
| Second start | **HTTP 409 `not_ready`**: "the running components do not match the prepared configuration: uav-1.slam: mismatch: settings_sha256 …" |

**Kept:** the JSON files in `data/cfg02/`, `stack.out`, `stack/env.txt`, `stack/executor/` and both `slam-runs/*/run.json`. **Deleted** (owner rule): the stack's bag, the ulogs, `slam-runs/*/native`, and the failed attempt's bag and ulogs.

## Owner decisions

- **The evidence runs in a generated scene.** It uses `flood-dev-a`/`baseline`, not `argus_flood`, because only generated development scenes are profile choices (#96). Recommended; it needs no new scene config.
- **The catalog entry's admission came from #91.** Under #96's rule, #91 (merged last) flipped it to `admitted`. This branch adds only the `calibration` pin and the `runtime` block beside that flip. The real session ran before the flip and used an admitted copy of the same entry; the launch tests now use the shipped entry.
- **The adapter and executor change** (the executor part accepted by the owner on 2026-12-10 despite the "no M1 code" non-goal, [decision](https://github.com/Pandannnnn/ARGUS/issues/97#issuecomment-7586636731)). The adapter publishes a runtime identity, and the executor forwards it with the Gazebo world. Without them the backend has no actual reading of the running SLAM configuration, calibration or scenario. These are additive and leave flight logic and the estimator declaration contract unchanged, but they change #91's adapter files. That changes the wrapper hash, which nothing pins.
- **Migration `0013_runtime_reports`.** #92 (person observations) merged first with `0012_spatial_memory`, so this migration was renumbered to `0013`, after it. The session database `data/cfg02/backend/argus.db` was written before the renumber, at revision `0012_runtime_reports`, so the merged code refuses to open it ("unknown revision"). It is kept as written; the JSON files beside it (`prepared.json`, `verify-*.json`, `start-*.json`, `run-export-match.json`, `run-runtime-drift.json`) are the readable record.

## Checks

After merging `main` (#91 and #92) at `5bd7717`, `bash scripts/check` passed (exit 0) on 2026-12-10: ruff, **1123 Python tests passed**, plan and decision validation, API drift, and the dashboard's 19 tests and build. The executor tests with ROS sourced: **44 passed**.

Before the merge:
`bash scripts/check` passed (exit 0) on 2026-12-10 at `4a53873` (the code is unchanged in this record's commit):
- Ruff format and lint;
- the Python suite: **992 passed**, including the 33 launch-configuration tests (16 functions, 18 parametrized cases), the updated #96 tests and the 4 adapter-identity tests;
- plan and decision validation;
- API drift (`openapi.json` and `schema.d.ts` regenerated);
- dashboard lint, type check, tests (19) and build.

The executor tests are outside that suite (CI runs them with `colcon test`). With ROS Jazzy and `px4_msgs` sourced, `python3 -m pytest test` in `runtime/ros2_ws/src/argus_executor` gives **44 passed**, including the 3 new `test_runtime.py` and 2 new `test_sync.py` cases.

## Limits

- One real session, no flight. The drone stayed on the pad, so the check covers the launch identity, not flight behaviour.
- The Gazebo check reads the world name from Gazebo transport, not the world file's hash. The scene's config hash is pinned at preparation, and the generator is deterministic.
- The executor forwards what the adapter reports about its own files. The adapter hashes the files it was given; it does not read the native node's memory.
- The ORB-SLAM3 native node is the #91 build (`node_ws`), identified by the patched tree it was built from.
- Single UAV (M2). Replay-mode readiness (ADR 0023) is M5.
