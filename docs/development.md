# Development and verification

The main setup path is [Docker development and demo](docker.md). It supports
app-only development without ROS/Gazebo, and the optional `demo` profile adds the
single-container simulator and noVNC view. The native commands below remain
supported; container acceptance is tracked in [DEV-DOCKER01](evidence/dev-docker01.md).

Use Python 3.12 and Node 24 as recorded in the root version files. `uv sync --frozen --all-packages` installs the editable Python workspace and development tools; `npm --prefix apps/dashboard ci` installs the dashboard lockfile.

Run the backend and dashboard with the commands in README.md. Both bind to loopback by default. Vite proxies `/api` to port 8000; choose a free port and update the proxy deliberately if a local service already uses it.

## Check commands

```bash
uv run --frozen ruff format --check .
uv run --frozen ruff check .
uv run --frozen pytest
uv run --frozen python scripts/validate_plan.py
uv run --frozen python scripts/sync_decisions.py
npm --prefix apps/dashboard run gen:api:install
npm --prefix apps/dashboard run check:api
npm --prefix apps/dashboard run lint
npm --prefix apps/dashboard run check
npm --prefix apps/dashboard run build
```

`bash scripts/check` runs the complete list. Python is linted by Ruff; the dashboard is linted by [oxlint](https://oxc.rs/docs/guide/usage/linter) (`apps/dashboard/.oxlintrc.json`: correctness and suspicious rules as errors, React hooks, TypeScript, accessibility and import rules). oxlint is used instead of ESLint with typescript-eslint because the latter requires TypeScript < 6.1 and the dashboard uses TypeScript 7. To format changed source, use `uv run ruff format .`, `uv run ruff check --fix .`, and `npm --prefix apps/dashboard run format`.

## Database and migrations

The backend owns one SQLite database (`ARGUS_DATABASE_URL`, default git-ignored `data/argus.db`). Apply migrations explicitly; the application checks the revision at startup and refuses an uninitialized, older or unknown schema:

```bash
uv run --frozen alembic -c apps/backend/alembic.ini upgrade head
uv run --frozen alembic -c apps/backend/alembic.ini revision -m "<change>" --autogenerate  # new migration
```

Connections enable foreign keys, WAL, `synchronous=FULL` and a 5 s busy timeout. Use `Database.unit_of_work()` for one bounded transaction per use case; it commits on success and rolls back on any exception. Inside the backend process, write transactions take turns in arrival order (`WriteQueue`, #175): SQLite's busy handler only sleeps and retries, so without the queue a writer that starts its next transaction straight after committing (live sync) starved the others into "database is locked". The busy timeout still applies between processes (`argus-admin`). A read-only request uses `ReadSession`, which reads one snapshot; pysqlite otherwise lets each query of a read-only unit see the latest commit. Slices own their tables and explicit repository functions; there is no generic repository framework. Add tables only with the issue that defines their contract. `apps/backend/tests/test_persistence.py` keeps migrations and models in sync.

After changing a shared contract or backend route, regenerate the committed OpenAPI document and dashboard types, then commit both:

```bash
uv run --frozen python scripts/export_openapi.py
npm --prefix apps/dashboard run gen:api
```

A backend test fails when `apps/dashboard/src/shared/api/openapi.json` is stale, and `check:api` fails when `schema.d.ts` differs from it. Type generation uses an isolated tool package (`apps/dashboard/tools/openapi-types`, its own lockfile) because `openapi-typescript` 7 needs the TypeScript 5 compiler API, which the dashboard's TypeScript 7 does not provide.

Keep Python use-case tests beside the implemented features or in backend integration tests; shared metadata and contract tests belong to packages/contracts. Temporary SQLite databases and controlled executor/model adapters should exercise meaningful contracts. Keep real model credentials and simulator requirements out of ordinary CI.

Current controlled checks cover metadata/contracts, authorization/dispatch, persistence/restarts, reports/agent substitutions, console behavior and API drift. Actual OpenClaw/PX4/Gazebo acceptance is separate in [M1-QA01](evidence/m1-qa01.md). Planning validation does not establish SLAM, perception, model fit or flight integration. The [current revision](decisions/slam-plan-revision.md) and [planning workflow](../planning/README.md) define the next explicit gates.

## Credentials (operator, agent, executors)

Every API call except `/api/v1/health` needs a per-principal bearer token. Create them with the admin command; each token is printed **once** and only its SHA-256 is stored, in `ARGUS_PRINCIPALS_FILE` (default git-ignored `data/principals.json`, owner-only permissions):

```bash
uv run --frozen argus-admin principals add --kind operator
uv run --frozen argus-admin principals add --kind agent
uv run --frozen argus-admin principals add --kind executor --uav uav-1
uv run --frozen argus-admin principals list          # no secrets
uv run --frozen argus-admin principals revoke <principal-id>
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8000/api/v1/auth/whoami
```

Identity and scopes come only from the token; `actor`/role fields in bodies or headers grant nothing. Each kind is limited to its permitted scopes (`argus_contracts.PERMITTED_SCOPES`): only operators approve, abort or manage runs, and an executor acts only for its own UAV. Revocation applies without restarting the backend. Admin commands lock the store while they write, so concurrent `add`/`revoke` runs cannot undo each other. A relative `ARGUS_PRINCIPALS_FILE` is resolved from the repository root. The backend refuses to start if the store is malformed, grants a kind more than its permitted scopes, is not owned by the backend user, or could be replaced by another user (a group/world-writable file, or a directory writable by others; group write through the user's own private group, the Ubuntu/Debian umask-002 default, is accepted). An unsafe directory is refused before any token is issued. Keep tokens out of Git, client bundles, logs and model context; a lost token is replaced by adding a new principal and revoking the old one.

## Runs (recording a session)

Start a run before any mission activity; ARGUS records everything consequential under it and refuses mission actions while no run is active. Only the operator manages runs, and only one can be active:

```bash
curl -X POST -H "Authorization: Bearer $OPERATOR" -H "Content-Type: application/json" \
  -d '{"label": "first smoke"}' http://127.0.0.1:8000/api/v1/runs        # → run_id
curl -H "Authorization: Bearer $OPERATOR" http://127.0.0.1:8000/api/v1/runs/<run_id>/export > run.json
curl -X POST -H "Authorization: Bearer $OPERATOR" http://127.0.0.1:8000/api/v1/runs/<run_id>/end
```

Starting a run snapshots the git commit, package versions, schema revision, non-secret settings and simulation pins. The export contains that manifest, every event in order (simulation time, wall-clock receipt time and measured wall duration are separate fields), model requests/responses/errors, artifact references (path under `ARGUS_DATA_DIR`, SHA-256, size) and a per-mission index of proposal, revision, approval, execution and plan IDs. Credentials are redacted before anything is stored.

### Run profiles and configured runs (M2-CFG01)

A run profile saves the run's system choices: one registered UAV, a development flood scene and variant, a report monitor with optional narrower filters, and either no SLAM (the default for new profiles, #190) or an admitted SLAM configuration from [`config/slam`](../config/slam/README.md). Profiles persist in the backend database and export to a credential-free JSON document that another installation can import, where every reference must resolve again. Starting a run with `profile_id` stores the resolved snapshot with the run; Missions then refuses any UAV outside its participant set. Saving, importing or starting from a profile launches nothing and approves nothing.

```bash
curl -X POST -H "Authorization: Bearer $OPERATOR" -H "Content-Type: application/json" \
  -d '{"name": "Dev A", "settings": {"uav_ids": ["uav-1"],
       "scenario": {"scene_id": "flood-dev-a", "variant": "baseline"},
       "reports": {"monitor_id": "demo"},
       "slam": {"configuration_id": "orbslam3-stereo-inertial-v1"}}}' \
  http://127.0.0.1:8000/api/v1/run-profiles                         # → profile_id
curl -H "Authorization: Bearer $OPERATOR" http://127.0.0.1:8000/api/v1/run-profiles/<id>/export > dev-a.json
curl -X POST -H "Authorization: Bearer $OPERATOR" -H "Content-Type: application/json" \
  --data @dev-a.json http://127.0.0.1:8000/api/v1/run-profiles/import   # a separate profile
curl -X POST -H "Authorization: Bearer $OPERATOR" -H "Content-Type: application/json" \
  -d '{"label": "configured", "profile_id": "<id>"}' http://127.0.0.1:8000/api/v1/runs
```

Since #97 (launch configuration) the last call also needs `launch_sha256`. The flow is: prepare (`POST /api/v1/run-profiles/<id>/launch-configuration`), launch the runtime by hand from its `instructions`, verify (`.../launch-verification`), then start with `launch_sha256`. The start checks again and refuses missing, stale, unavailable or mismatched runtime evidence with the component and reason. The executor reports its runtime identity every 2 s; with ORB-SLAM3 selected, the adapter publishes its own on `/<uav>/slam/runtime`. `sitl_executor.sh external` with `ARGUS_EXTERNAL_BACKEND`, `ARGUS_EXECUTOR_KEY` and `ARGUS_EXECUTOR_DIR` runs PX4, Gazebo and the executor against a backend you started yourself. The record is [M2-CFG02](evidence/m2-cfg02.md).

The console's **Run setup** page (`#/setup`, #98) drives the same flow: choose, create, edit, rename, duplicate, import or export a profile with dropdowns filled from `GET /api/v1/run-profiles/catalog`, prepare, copy the launch commands, watch the readiness checklist (refreshed every 5 s, or **Check now**), then **Start run**, which is enabled only when the backend reports every component OK. It approves no mission and never takes off. The component tests are `apps/dashboard/src/features/runs/RunSetup.test.tsx`; `apps/dashboard/evidence/run-setup-browser.mjs` drives the flow by keyboard at a desktop and a phone size against a controlled backend (Playwright outside the repo, as below). The real session is [M2-UI01](evidence/m2-ui01.md).

The shipped ORB-SLAM3 configuration is `admitted` by #91 (ORB-SLAM3 SLAM integration, [M2-SLM01](evidence/m2-slm01.md)), so this example resolves once `uav-1` is registered.

**No SLAM (M2-OPT, #190).** Leave `slam` out (or send `"slam": null`) for a run with no SLAM, the default for new profiles and the dashboard's first SLAM choice. Resolution then skips the SLAM catalog, the snapshot records `"slam": null`, the launch instructions have no ORB-SLAM3 step, and the readiness checklist, the start recheck and drift have no `uav-1.slam` line: an adapter that runs anyway is not checked. The vehicle is `x500_stereo`, the rig the detector and depth stage use. The run's sightings have no position source: they are recorded and synchronized as unresolved `no_position_source`, and the executor journals PX4's local position (`<run_dir>/px4-local-position.jsonl`, at most 10 rows a second) for the airborne gate only. Existing profiles keep their SLAM selection ([ADR 0023](adr/0023-run-configuration-and-mission-authority.md), amended; the record is [M2-OPT01](evidence/m2-opt01.md)). `ARGUS_MONITORS_DIR`, `ARGUS_SCENES_DIR` and `ARGUS_SLAM_CONFIGS_DIR` select other catalogs. The endpoints and refusals are listed in [interfaces](interfaces.md#run-profiles-and-configured-runs-m2-cfg01); the controlled tests are `apps/backend/tests/test_run_profiles.py` and the record is [M2-CFG01](evidence/m2-cfg01.md).

## Reports (controlled feed)

The backend polls the controlled report feed when `ARGUS_REPORT_MONITOR` names a [monitor config](../config/monitors/README.md); unset, polling is off. The demo monitor watches `demo-zone-a` and reads `data/feeds/demo.jsonl` (git-ignored):

```bash
export ARGUS_REPORT_MONITOR=config/monitors/demo.json   # for the backend and argus-admin
uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000  # polls every 5 s during a run
uv run --frozen argus-admin reports emit demo-zone-a "People on rooftops near the school"
curl -H "Authorization: Bearer $AGENT" http://127.0.0.1:8000/api/v1/reports
curl -H "Authorization: Bearer $AGENT" http://127.0.0.1:8000/api/v1/reports/rejections
```

`emit` appends a line stamped with the current time, so the report still arrives through the poller. Use `--source` and `--item-id` to choose those fields; an unknown zone is accepted by `emit` and then rejected by the poller. Proposals must cite the `report_id`s listed here.

## OpenClaw agent (proposals)

The backend asks OpenClaw for mission proposals when `ARGUS_OPENCLAW_TOKEN`, `ARGUS_AGENT_PRINCIPAL_ID` and `ARGUS_OPENCLAW_MODEL` are set. Install and sign-in steps are in [config/openclaw](../config/openclaw/README.md). With the gateway running and the report monitor on, `argus-admin reports emit …` leads to an automatic analysis about 30 s after the last report. The outcome is listed at `GET /api/v1/agent/analyses`; a proposal appears as a `pending_review` mission. `POST /api/v1/agent/analyze` (operator) analyzes immediately.

| Variable | Default | Meaning |
|---|---|---|
| `ARGUS_OPENCLAW_URL` | `http://127.0.0.1:18789` | Gateway base URL |
| `ARGUS_OPENCLAW_TOKEN` | unset (agent off) | Gateway token, from `~/.openclaw-argus/argus-gateway.token` |
| `ARGUS_OPENCLAW_AGENT` | `argus` | The locked-down OpenClaw agent |
| `ARGUS_OPENCLAW_MODEL` | unset (agent off) | Pinned model (`openai/gpt-6-sol` in M1), recorded on every call; the same model must be pinned on the agent |
| `ARGUS_AGENT_PRINCIPAL_ID` | unset (agent off) | The agent principal proposals are attributed to |
| `ARGUS_AGENT_SETTLE_S` / `ARGUS_AGENT_TIMEOUT_S` / `ARGUS_AGENT_MAX_TURNS` | 30 / 120 / 8 | Batching and loop bounds |

`apps/backend/tests/test_agent.py` uses a scripted fake OpenClaw. The real-model evidence is in [the M1-AGT01 evidence](evidence/m1-agt01.md).

## Missions (proposals and review)

With a run active, the agent submits proposals and the operator creates manual missions and reviews them. Zones come from `config/zones/` (`ARGUS_ZONES_DIR`); M1 has `demo-zone-a`:

```bash
curl -X POST -H "Authorization: Bearer $OPERATOR" -H "Content-Type: application/json" \
  -d '{"objective": "Survey zone A", "zone_id": "demo-zone-a", "uav_ids": ["uav-1"],
       "task_classes": ["zone_survey"],
       "limits": {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}}' \
  http://127.0.0.1:8000/api/v1/missions/manual                      # → mission_id, current_revision 1
curl -X POST -H "Authorization: Bearer $OPERATOR" -H "Content-Type: application/json" \
  -d '{"action": "defer", "expected_revision": 1, "note": "weather"}' \
  http://127.0.0.1:8000/api/v1/missions/<mission_id>/review
```

Approval and dispatch are M1-MIS02; nothing here can start a flight.

A mission may fly a survey pattern from the zone's catalog instead of the lawnmower (MIS-PAT01): add `"survey": {"pattern": "sector_search", "landmark_id": "school-side"}` (or `expanding_square`, `perimeter_sweep`, `corridor_scan`; see [Survey patterns](interfaces.md#survey-patterns-mis-pat01)). Omitted settings take the catalog defaults. The controlled tests are `apps/backend/tests/test_patterns.py`; the live record is [the MIS-PAT01 evidence](evidence/mis-pat01.md). In the console, Modify and the manual mission form choose the pattern, its landmark or corridor and its bounded settings from the zone's catalog ([MIS-PAT02](evidence/mis-pat02.md)).

## Fleet (UAV registry and status)

```bash
uv run --frozen argus-admin uavs add uav-1 --model gz_x500 --namespace uav_1
curl -X POST -H "Authorization: Bearer $EXECUTOR_UAV1" -H "Content-Type: application/json" \
  -d '{"sequence": 1, "px4_timestamp_us": 12000000,
       "position": {"frame_id": "mission_enu", "east_m": 0, "north_m": 0, "up_m": 0},
       "speed_m_s": 0, "battery_pct": 98, "armed": false, "landed": true, "flight_mode": "POSCTL",
       "health_ok": true, "preflight_ok": true}' \
  http://127.0.0.1:8000/api/v1/executors/uav-1/telemetry
curl -H "Authorization: Bearer $OPERATOR" http://127.0.0.1:8000/api/v1/fleet
```

A UAV is stale after `ARGUS_TELEMETRY_STALE_S` (default 5 s) without a report and is then shown as unavailable with the reason.

Each mission revision carries its compiled route, and `GET /api/v1/missions/{id}` shows its live `readiness`. A route is not ready while its UAV reports less than `ARGUS_MIN_BATTERY_PCT` (default 50) battery, or its zone has no `scenario_verification`. To fly a zone's compiled route in SITL:

```bash
uv run --frozen argus-admin routes export-smoke demo-zone-a --output /tmp/demo-zone-a.route.yaml
ARGUS_SMOKE_ROUTE=/tmp/demo-zone-a.route.yaml bash simulation/scripts/sitl_smoke.sh
```

Approval and dispatch are operator actions. A controlled walk-through with HTTP standing in for the executor (tokens from `argus-admin principals add`):

```bash
H="Content-Type: application/json"
curl -X POST -H "$H" -H "Authorization: Bearer $OPERATOR" \
  -d '{"expected_revision": 1, "authorization_hash": "sha256:…"}' \
  http://127.0.0.1:8000/api/v1/missions/$MISSION/approve
curl -X POST -H "$H" -H "Authorization: Bearer $OPERATOR" -d '{"expected_revision": 1}' \
  http://127.0.0.1:8000/api/v1/missions/$MISSION/dispatch       # 409 not_ready lists problems
curl -X POST -H "Authorization: Bearer $EXECUTOR" \
  http://127.0.0.1:8000/api/v1/executors/uav-1/commands/claim  # the same command every time
```

Commands expire after `ARGUS_COMMAND_TTL_S` (default 600 s). A claimed command without a `received` event within `ARGUS_ACK_TIMEOUT_S` (default 30 s) becomes `uncertain`.

## Operator console (dashboard)

The dashboard is the operator console (M1-UI01). Give an operator a sign-in name and password once, then run it next to the backend:

```bash
uv run --frozen argus-admin principals add --kind operator          # prints principal_id (and a key)
uv run --frozen argus-admin principals set-password --name pandan --principal-id <principal_id>
npm --prefix apps/dashboard run dev                                   # http://127.0.0.1:5173, /api → :8000
ARGUS_API_URL=http://127.0.0.1:8019 npm --prefix apps/dashboard run dev   # another backend
```

The sign-in session lasts until "Sign out". The console only calls the backend API, and the backend decides every permission. It polls every 1 s during a flight, every 5 s otherwise and every 15 s in a background tab. It shows "updated N s ago" and an explicit "connection lost" with the time of the last data, sets a tab-title badge (`(n)` reviews, `⚠` uncertain) and can show browser notifications. Sound is off by default.

`npm --prefix apps/dashboard run test` runs the component tests (Vitest, Testing Library, jsdom) against a controlled in-memory API (`src/test/fakeApi.ts`). They don't test the real backend.

To drive the real first mission through the console in SITL and capture screenshots (manual, not CI):
1. `bash simulation/scripts/sitl_executor.sh console` (with the OpenClaw gateway running and `ARGUS_OPENCLAW_TOKEN`/`ARGUS_OPENCLAW_MODEL` set). Add `PX4_GZ_WORLD=argus_flood` for the visual flood scene that matches the demo report ([simulation/worlds](../simulation/worlds/README.md));
2. the dev server with `ARGUS_API_URL=http://127.0.0.1:8019`, and sign in as `operator` / `operator` (a fixed local dev login; set `ARGUS_CONSOLE_PASSWORD` to change it);
3. `apps/dashboard/evidence/real-run.mjs`, which needs Playwright 1.64.0 installed outside the repo (see the script header).

The recorded run is in [the M1-UI01 evidence](evidence/m1-ui01.md).

M1 acceptance (#21) used the same stack. Run `python3 simulation/scripts/qa_readback.py --run-dir data/runs/exe01-console-<UTC> --redeliver` against a still-active console run. It tries dispatch on rejected and completed missions (both must be refused), redelivers a report followed by a probe line the poller must reject (proving it read the redelivery), exports the run, and writes `<run>/qa/readback.md` with a correlation table and checks. `apps/dashboard/evidence/qa-run.mjs` drives the acceptance sequence with screenshots. The runs are in [the M1-QA01 evidence](evidence/m1-qa01.md).

## ROS 2 packages

ROS packages live in `runtime/ros2_ws/src`. Build and test them against ROS 2 Jazzy and the pinned `px4_msgs` workspace (see [the M1-SIM01 evidence](evidence/m1-sim01.md) for the one-time `px4_msgs` build):

```bash
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash
cd runtime/ros2_ws
colcon build --packages-select argus_bringup argus_executor
colcon test --packages-select argus_bringup argus_executor && colcon test-result --verbose
```

The CI `ros` job builds `px4_msgs` (pinned commit), `argus_bringup` and `argus_executor` in the `ros:jazzy-ros-base` container and runs their tests. The `argus_executor` tests use a controlled PX4 adapter and a fake backend; they do not test `px4_msgs` itself or run any simulator.

## Resource measurements (M2-RES01, manual)

Every `sitl_executor.sh` run records what it used, next to its other artifacts in the git-ignored run folder:

- **`machine.json`:**
  - the CPU, the processors and memory visible to Linux;
  - under WSL2, the limits from Windows' `.wslconfig`, the host's own processors, memory and GPUs, and the other heavy Windows apps open (over 300 MB);
  - the GPU driver and the rendering selection;
  - whether it ran inside a container (the Docker simulator shares the WSL2 kernel, so Windows is not probed there).
- **`resources.jsonl`:** about one sample per second:
  - CPU (100 % = one core) and memory per component: PX4, Gazebo server and GUI, the XRCE agent, bridges, executor, backend, OpenClaw, dashboard, browser, scenario and everything else as `other`;
  - system CPU, as the sum over all processes;
  - available memory and swap;
  - NVIDIA load and memory;
  - Gazebo's real-time factor;
  - the age of PX4's `battery_status`. A stale value is how the post-landing stall in #73 shows.
- **`resources-summary.{json,md}`:** means, 95th percentiles and peaks. An incomplete last line (a sampler stopped mid-write) is skipped and counted, so the summary is still written.

Set `ARGUS_RESOURCE_SAMPLER=0` to turn the sampler off. On WSL2, the tick-sampled system figure in `/proc/stat` undercounts PX4's lockstep load (about 4× in tests), so system CPU is taken from exact per-process scheduler time.

**PX4 stall watchdog (#73).** In `console` mode, `simulation/scripts/px4_watchdog.py` polls PX4 every 3 s. If `battery_status` is older than 5 s (or no longer published) on two polls in a row, and the UAV is landed, disarmed and the executor idle, it captures PX4's state into `<run>/px4-restarts/NN/`:
- `battery_status`, `system_power`, work queues and `perf`;
- the thread states of the px4 process.

It then has `sitl_executor.sh` restart PX4 and Gazebo, and `executor_scenario.py` restart the executor, because Gazebo's sim clock starts again. Decisions go to `<run>/px4-watchdog.jsonl`. A stall during a flight is only logged. If a restart does not bring `battery_status` back, the watchdog stops requesting restarts for the rest of the run (`restarts_disabled`) and leaves the stack for a person to inspect. `ARGUS_PX4_WATCHDOG=0` turns it off. A 3D-view window started before the restart may need to be reopened.

Gazebo renders on the NVIDIA GPU through `simulation/scripts/gpu_render_env.sh`: `ARGUS_RENDER_ADAPTER=NVIDIA` by default, `AMD` for the integrated GPU, `cpu` for software rendering. Without it, WSL2 uses `llvmpipe`, which is software rendering on the CPU. The owner-approved reference machine and limits are in [the M2-RES01 evidence](evidence/m2-res01.md).

## Executor in SITL (manual, not CI)

`bash simulation/scripts/sitl_executor.sh <scenario>` brings up the same pinned PX4/Gazebo stack as the smoke test. Then `simulation/scripts/executor_scenario.py`:
1. runs a scratch backend whose database and keys stay inside the run directory;
2. creates, approves and dispatches a `demo-zone-a` mission;
3. starts the executor through a TCP relay, so the ground link can be cut;
4. applies the scenario and checks the outcome.

The scenarios are `happy`, `duplicate` (the executor is killed after receipt, before takeoff), `restart` (killed mid-flight), `backend` (link cut, then backend restarted mid-flight) and `abort`. Artifacts go to `data/runs/exe01-<scenario>-<UTC>/`: `summary.json`, `timeline.jsonl`, `run-export.json`, the executor trace and logs, the bag and the PX4 ulog. The script exits 0 only when every check passes. The recorded runs are in [the M1-EXE01 evidence](evidence/m1-exe01.md).

To run the executor against your own backend:

```bash
export ARGUS_EXECUTOR_KEY=<uav-1 executor token>
ros2 launch argus_executor executor.launch.py bridge_config:=$PWD/simulation/configs/gz_bridge_clock.yaml \
  api_url:=http://127.0.0.1:8000 journal_path:=$PWD/data/executor/uav-1.sqlite run_dir:=$PWD/data/executor
```

## Flood scenes (M2-FLD01)

`python3 simulation/scripts/generate_flood_scene.py simulation/scenes/<scene>.json` generates the controlled flood scenes:
- worlds, zone entries with a minimum safe altitude, and manifests under `data/scenes/`;
- the evaluator-only answer key under `data/evaluation/scenes/`.

To view a scene, run `bash simulation/scripts/inspect_flood_scene.sh <config>` to render aerial images. To fly it, run `sitl_executor.sh` with `ARGUS_GZ_WORLDS_DIR` and `PX4_GZ_WORLD`.

The generator and the answer-key isolation rule are tested in `simulation/tests/test_flood_scene.py`. See [the scenes README](../simulation/scenes/README.md) and [the M2-FLD01 evidence](evidence/m2-fld01.md).

## Stereo RGB + IMU rig (M2-CAM01)

`ARGUS_VEHICLE=x500_stereo bash simulation/scripts/sitl_executor.sh <scenario>` flies PX4's stock x500 with the ARGUS stereo rig:
- two 640 × 480 cameras at 20 Hz, 25 cm apart and 45° down;
- a 200 Hz IMU on the same mount;
- vision cones in the 3D view only: each camera's view frustum, 20 m long so it reaches the ground from the 12 m search altitude (#161). The rig hash `rig_sha256` covers the cone length, so it changed with #161 while the optics did not. To view them, see [the SIM-CONE01 evidence](evidence/sim-cone01.md#visual-check-machine-tab).

It bridges `/uav_1/stereo/{left,right}/image_raw`, `…/camera_info` and `/uav_1/stereo/imu` to ROS 2 with simulation-time stamps, and copies `calibration.json` into the run folder. `ARGUS_RECORD_STEREO=1` also bags those topics, with lossless `zstd_fast` chunk compression (about 37 MB/s before compression; #92 uses it for post-flight depth). The stack uses shared-memory DDS, so ROS tools outside it need `FASTDDS_BUILTIN_TRANSPORTS=SHM`.

The rig comes from `simulation/rigs/stereo-v1.json`. `python3 simulation/scripts/generate_stereo_rig.py` regenerates the model, calibration and bridge config; a test fails if they drift. Two checks use the system Python with OpenCV, NumPy 1.x and Gazebo/ROS bindings, run with `PYTHONNOUSERSITE=1` so a user-site NumPy 2 cannot shadow them:

```bash
PYTHONNOUSERSITE=1 python3 simulation/scripts/check_stereo_calibration.py --out data/runs/<name>   # checkerboard stereo calibration vs the model
PYTHONNOUSERSITE=1 FASTDDS_BUILTIN_TRANSPORTS=SHM python3 simulation/scripts/check_stereo_stream.py --run data/runs/<run>   # live rates and sync
```

Source `gz_harmonic_env.sh` and `gpu_render_env.sh` first for the calibration check, and the ROS 2 setup first for the stream check. The calibration check also needs the `sdformat14` Python bindings.

Recording raw stereo during a flight (the stream check, or `ARGUS_RECORD_STEREO=1`) has triggered PX4 failsafes on the 8 GB reference machine. Causes seen so far: disk stalls, and a Gazebo clock freeze when the recorder disconnects. Treat a flight that carries a recording as a sensor run, not flight evidence. See [the M2-CAM01 evidence](evidence/m2-cam01.md).

## Person detection (M2-DET01, manual)

`argus-detect` (`packages/detection/`) runs the pinned pretrained detector `PekingU/rtdetr_r18vd` on the stereo rig's left camera. It writes image-local person regions; it adds no depth or pose. torch and Transformers are an optional extra, so ordinary checks never install them. The weights stay outside Git:

```bash
uv sync --frozen --all-packages --extra model   # a plain sync removes torch again
uv run --frozen argus-detect verify --image <image>        # pins, load, one inference
source /opt/ros/jazzy/setup.bash                            # for live and bag
uv run --frozen argus-detect live --out data/runs/det01-<name> --condition layout=flood-dev-a
uv run --frozen argus-detect annotate data/runs/det01-<name>
```

Images are selected by sensor time (the first frame of each 0.5 s bin), never by SLAM keyframes. The configuration is versioned in `config/detection/`. `replay` re-detects an earlier run's exact images under another configuration. `experiments/evaluation/detection_score.py` scores runs against hand-checked reference labels. Use development scenes only: the CLI refuses the sealed evaluation layout. The default configuration is `rtdetr-r18vd-pilot-v2` (candidate threshold 0.10, chosen from the reference sweep).

**Fixed-pose frame sets** come from `simulation/scripts/capture_detection_frames.py`. It holds the stereo rig at five poses in a generated development scene and writes a compressed stereo bag for `argus-detect bag`. Gazebo runs alone, with no PX4. **Reference labels** are checked on the page `experiments/evaluation/reference_review.py` builds from drafted boxes; its export is the scorer's `labels.jsonl`. See [the M2-DET01 evidence](evidence/m2-det01.md).

## Common stereo depth (M2-DPT01, manual)

`argus-depth` (`packages/depth/`) turns detector regions into image-local, left camera-frame person points with OpenCV's CPU `StereoSGBM` and a fixed sampling rule, or into explicit unresolved results. It reads no pose, map or simulator state; mission-frame projection belongs to Spatial Memory. The configuration is versioned in `config/depth/`. The default is `sgbm-pilot-v2` (#147): 48 px left-border padding and `supported-core-mode/v2`, whose search-ceiling guard makes a sample at 47 px or more `too_near`. Pass `--config config/depth/sgbm-pilot-v1.json` to reproduce #88's runs:

```bash
source /opt/ros/jazzy/setup.bash                            # for bag and live
uv run --frozen argus-depth bag --bag data/detection/frames/<set>/bag \
  --detections data/runs/det01v2-<set> --out data/runs/dpt01-<set>
uv run --frozen argus-depth live --out data/runs/dpt01-live-<name> --duration-s 100
uv run --frozen argus-depth regions --run data/runs/dpt01-live-<name> --detections data/runs/det01-live-<name>
uv run --frozen python experiments/evaluation/depth_score.py --out data/depth/score-<config_id> \
  --labels data/detection/reference/labels.jsonl data/runs/dpt01-flood-dev-*/
```

The scorer is evaluator-only: it reads the rendered world, the fixed poses and the answer key; the procedure never does. Use development scenes only. It scores `bag` runs of the fixed-pose frame sets only; a `live` run has no frame set and is refused.

The owner froze `sgbm-pilot-v1` (`sha256:475e6734…`) and `supported-core-mode/v1` on 2026-12-06, before any held-out evaluation: a change needs a new config id and an owner decision. See [the M2-DPT01 evidence](evidence/m2-dpt01.md). Its successor `sgbm-pilot-v2` was compared with it offline in [the M2-DPT02 evidence](evidence/m2-dpt02.md).

## VLM screening (M2-VLM01, manual)

`argus-vlm` (`packages/vlm/`) describes one candidate crop and its context image from the same capture with a pinned pretrained VLM, as a short structured record. Five checkpoints were screened: `HuggingFaceTB/SmolVLM-256M-Instruct`, `HuggingFaceTB/SmolVLM2-500M-Video-Instruct` and, by the owner's 2026-12-06 amendment, `openbmb/MiniCPM-V-4.6`; round 3 (2026-12-10) added `Qwen/Qwen3.5-2B` and `google/gemma-4-E2B-it`, quantized with bitsandbytes (also in the `model` extra) and passed with `--weights` because their weights live on the D: drive. All five use Transformers' own classes (no remote code), and none was admitted (see the evidence). torch, torchvision and Transformers come with the same optional `model` extra as the detector; the weights stay outside Git:

```bash
uv sync --frozen --all-packages --extra model
uv run --frozen argus-vlm verify --config config/vlm/<config>.json --frame <frame.png> --box x,y,w,h
uv run --frozen argus-vlm pairs --kind review --labels data/detection/reference/labels.jsonl --out data/vlm/pairs/<set> data/runs/det01v2-*/
uv run --frozen argus-vlm screen --config config/vlm/<config>.json --pairs data/vlm/pairs/<set> --out data/runs/vlm01-<name>
uv run --frozen argus-vlm live --config config/vlm/<config>.json --detector-run data/runs/<detector run> --out data/runs/<name>-vlm
```

Configurations are versioned in `config/vlm/`. The configs of a reply format differ only in the checkpoint. `screen` refuses a review set until the owner has checked every pair on the page that `experiments/evaluation/vlm_reference_review.py` builds. `experiments/evaluation/vlm_score.py` scores the checkpoints with the same criteria and decides which goes to the live test. `vlm_live_gate.py` checks the live run. Development scenes only. See [the M2-VLM01 evidence](evidence/m2-vlm01.md).

## Person observations (M2-OBS02)

Spatial Memory records each detector candidate as an immutable sighting (`apps/backend/src/argus_backend/features/spatial_memory/`). Until synchronization exists (#95), sightings come from the run folders of three stages:
- `argus-detect`;
- `argus-depth` (its `regions` pass);
- with SLAM, a SLAM adapter (`records.jsonl`; `alignments.jsonl`, whose alignment versions it reads, or a legacy single `alignment.json` as version 1). A run with no SLAM (#190) has no position source: leave `--slam` out, and every sighting is recorded unresolved `no_position_source`.

One ingest writes, in one transaction and as one memory revision:
- the sightings' images, disparity and calibration as checksummed artifacts under `ARGUS_DATA_DIR/observations/<run>/`;
- the capture-time pose samples, rebase links and alignment versions it used;
- each `Observation`, with its first `ObservationEstimate`.

Only airborne candidates become sightings. The window comes from PX4's local position, as the SLAM adapter logged it (`init-references.jsonl`) or, with `--local-position`, as the executor logged it (`<stack>/executor/px4-local-position.jsonl`, the source when there is no SLAM, #190). Candidates on the pad before takeoff or after landing are excluded, and counted with their reason in the memory revision. A run without those samples is refused unless `--no-airborne-gate` is given.

An estimate is either a mission-frame XYZ or an unresolved reason: `depth_unavailable`, `tracking_lost`, `session_reset`, `pose_not_yet_available`, `alignment_missing`, `depth_pending` (live, #95) or `no_position_source` (no SLAM, #190). It needs the active run, or `--run-id`. When the run was synchronized live, `--slam` must match it: ingest refuses a missing `--slam` for a run synced with SLAM, and a `--slam` for a run synced with no SLAM. The tables refuse UPDATE and DELETE.

For a live flight, depth is computed afterwards from the stack's own recording:
1. Fly with `ARGUS_RECORD_STEREO=1`.
2. After the flight, run `argus-depth bag --bag <run>/bag --detections <live detector run>`.
3. Delete the bag.

Live Python subscribers lose most stereo pairs beside ORB-SLAM3.

```bash
uv run --frozen argus-admin observations ingest --detections data/runs/<det> --depth data/runs/<dpt> \
  --slam data/slam/slm01/<run>             # again later: adds only new candidates
uv run --frozen argus-admin observations ingest --detections data/runs/<det> --depth data/runs/<dpt> \
  --local-position <stack>/executor/px4-local-position.jsonl   # no SLAM (#190): recorded unplaced
uv run --frozen argus-admin observations list      # each sighting's latest estimate
uv run --frozen argus-admin observations show <observation-id>   # image → depth → pose → alignment
uv run --frozen argus-admin observations verify    # contracts parse, files match their SHA-256
uv run --frozen python experiments/memory/obs02.py replay-check --detections … --depth … --slam … \
  --out data/runs/obs02-replay-<name>      # scratch database: ingest, late annotation, read-back
```

`crop` and `annotate --file` append provisional semantic annotations (`pending`, then one final state) without touching the evidence. The controlled tests are `apps/backend/tests/test_memory_projection.py` (analytical transforms) and `test_spatial_memory.py` (store, restart, failures, annotations). See [the M2-OBS02 evidence](evidence/m2-obs02.md).

## Bounded asynchronous annotations (M2-VLM02)

`argus-vlm annotate` is the one shared annotation worker (`packages/vlm/src/argus_vlm/annotation.py`). It follows live detector run folders and asks the model to describe:
- each frame's highest-confidence candidate (a first sighting);
- every 30 s of capture time, the newest frame's centre and whole view (a periodic frame, stored against the frame only).

Each UAV has a queue of at most 4 requests, served by priority (first sighting, re-inspection, periodic). Every request is written to the worker's run folder as `pending`, then once as `completed`, `failed` (`timeout` after 60 s, `model_unavailable`, `malformed_output`) or `skipped` (`queue_full`, `stale` after 30 s waiting, `run_ended`). The model loads before anything is followed; start the worker before mission approval. It is never restarted during a run. The settings are `config/vlm/annotation-dev-v1.json`: the Gemma 4 E2B development sample, **not admitted**, so every result is labelled "development model, not admitted" and is never evidence of VLM quality. Gemma does not fit beside the simulator on the 4 GB reference GPU, so the live check uses `--settings config/vlm/annotation-live-standin-v1.json` (SmolVLM-256M, "development stand-in, not admitted"). `--gpu-duty F` keeps the worker on the GPU at most that fraction of the time (it pauses between forward passes), so Gazebo's camera rendering keeps its share; `--cpu-threads N` and `--nice N` cap its CPU use (see the M2-VLM02 stall diagnosis).

```bash
uv run --frozen argus-vlm annotate --weights <gemma folder> --detector-run data/runs/<det> \
  --out data/runs/<name>-vlm                    # live: stops when <out>/stop appears or --duration-s
uv run --frozen argus-vlm annotate --weights <gemma folder> --detector-run data/runs/<det> \
  --out data/runs/<name>-vlm --replay-speed 1   # a finished detector run at its capture-time pace
uv run --frozen argus-vlm annotations --run data/runs/<name>-vlm   # states so far, while it runs
uv run --frozen argus-admin observations ingest --detections … --depth … --slam … \
  --annotations data/runs/<name>-vlm            # sightings, then their annotations (idempotent)
uv run --frozen argus-admin observations bind-annotations --annotations data/runs/<name>-vlm
uv run --frozen argus-admin observations annotations [--kind periodic] [--status skipped]
uv run --frozen python experiments/memory/vlm02.py replay-bind --detections … --depth … --slam … \
  --annotations data/runs/<name>-vlm --out data/runs/vlm02-bind-<name>   # scratch database
```

**In-flight filter and after-landing catch-up (M2-VLM03, #162).** The v2 settings (`annotation-dev-v2.json`, `annotation-live-standin-v2.json`) add an `after_landing` section. In flight, a first sighting with detector confidence below `in_flight_min_confidence` (0.3) creates no request: it is written to the worker's `deferred.jsonl`. Every detector candidate and sighting is still recorded as before. The flight has ended when PX4 reports landed and disarmed after being armed in the run's timeline (`--flight-timeline <stack>/timeline.jsonl`), or when every followed detector run has ended, or (a replay) when every record has been released; never from simulator truth. The worker then lets the in-flight queues finish and describes every first sighting without a completed in-flight description (deferred, `queue_full`, `stale`, `timeout`...), highest detector confidence first, one at a time, as new `after_landing` requests on the first sighting's own capture. In-flight records are never rewritten. Those not started when the run ends are `skipped: run_ended` (`run_ended: before the flight ended` if the flight never ended). With every one done, the worker exits by itself. The v1 settings keep #94's behaviour and hash.

```bash
uv run --frozen argus-vlm annotate --settings config/vlm/annotation-live-standin-v2.json \
  --weights <smolvlm folder> --gpu-duty 0.5 --detector-run <det> --flight-timeline <stack>/timeline.jsonl \
  --out data/runs/<name>-vlm --duration-s 3600
QA01_VLM_SETTINGS=config/vlm/annotation-live-standin-v2.json QA01_CATCH_UP_S=1800 \
  bash experiments/memory/qa01_flight.sh <name>   # the live run; see the M2-VLM03 evidence
```

Binding attaches each first-sighting result to its sighting as a crop capture with the worker's own capture ID, crop and capture time (late answers stay on the original image), and each periodic result to a frame capture (migration `0014_frame_annotations`); it never creates or changes a sighting or an estimate. An after-landing result binds to its first sighting's crop capture (the in-flight one when there was a request) and is stored with its request kind (migration `0016_annotation_request_kind`); the API's `kind` is `after_landing` and the dashboard shows "Described after landing". Live binding during the flight is #95. The backend serves `GET /api/v1/sightings`, `/api/v1/sightings/{id}/picture` and `/api/v1/annotations` to operators only, and the dashboard shows a read-only "Sightings" list on each mission page: `GET /api/v1/sightings?mission_id=` keeps the sightings its drone captured between dispatch and landing (UI-SGT01, #165; `apps/backend/tests/test_mission_sightings.py`). The home page keeps the run's count and a link to the flying or latest mission. The controlled tests are `packages/vlm/tests/test_vlm_annotation.py` (queues, scheduling, faults, the in-flight filter and the catch-up) and `apps/backend/tests/test_annotation_binding.py` (binding, API, CLI, after-landing binding). See [the M2-VLM02 evidence](evidence/m2-vlm02.md) and [the M2-VLM03 evidence](evidence/m2-vlm03.md).

### SLAM on the mission page (UI-SLM01)

Once a mission has flown, its page shows the drone's SLAM over each flight window (#165): the tracking state and map session, a warning per map reset with the sightings it left unplaced, "updated N s ago" or a stale / no-SLAM-data state, placed versus unplaced sightings with reasons, and SLAM's aligned path on the route sketch with breaks for unaligned sessions (`GET /api/v1/missions/{id}/slam`, polled every 2 s in flight). It reads only what live sync (#95) received and changes nothing. The controlled tests are `apps/backend/tests/test_slam_view.py` and `apps/dashboard/src/features/spatial-memory/SlamPanel.test.tsx`; the real session over M2-QA01's recorded run is [UI-SLM01](evidence/ui-slm01.md).

## Raw stereo/IMU record and replay (M5-REP01, manual)

`experiments/replay/raw_replay.py` records the rig's allowlisted raw inputs from a running `x500_stereo` stack, seals and checks them, and replays them at 1×. Commands and archive layout are in [its README](../experiments/replay/README.md); results are in [the M5-REP01 evidence](evidence/m5-rep01.md). Its controlled tests are part of `pytest`.

Recording uses the system Python with ROS 2 sourced and the stack's DDS settings. Start it only when no other PX4/Gazebo stack is running, and keep archives under the git-ignored `data/`.

**Network (WSL mirrored networking).** With `networkingMode=mirrored`, WSL uses the laptop's real Wi-Fi adapter. On 2026-12-05 a raw-stereo stack disconnected the reference laptop's Wi-Fi. Two protections:
- `sitl_executor.sh` pins Gazebo transport to `127.0.0.1` for every process (`GZ_IP`, [#134](https://github.com/Pandannnnn/ARGUS/issues/134)/[#135](https://github.com/Pandannnnn/ARGUS/pull/135)). ROS 2 already uses shared memory only, and MAVLink is localhost-only.
- For record/replay sessions, run the stack and the recorder in a private network namespace that has only loopback. Nothing inside can reach the Wi-Fi:
  ```bash
  unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
  ```
  `uv` installed as a snap refuses the namespace's mapped root. Inside it, call the snap's binary directly, for example via a `PATH` entry linking `uv` to `/snap/astral-uv/current/bin/uv`.

**Wall-clock steps.** The WSL2 clock drifts and `systemd-timesyncd` steps it, on the reference machine by about 1.25 s every 32 s. The recorder logs every step and check (b) removes them, so a step is not reported as a simulator freeze. `record-attempt.json` → `clock_steps` lists them.

**Storage (owner decision, 2026-12-05).** Recordings go to disk with lossless zstd chunk compression, the MCAP preset `zstd_fast`. Decompressed payloads, stamps and hashes are bit-identical to what was published. Two other approaches failed on the 8 GB reference machine:
- uncompressed raw stereo (~37 MB/s) to disk stalled WSL and froze the simulator;
- RAM capture in `/dev/shm` exhausted WSL's memory and crashed the VM.

Before recording, the tool refuses if the archive's drive, or the Windows drive (`/mnt/c`) holding the WSL disk image, would keep less than 5 GB free. Remember that the WSL disk image grows and never shrinks on its own. **Once a recording has been verified, replayed twice and compared, prune its bag** with `rr prune <archive>`. That deletes the MCAP files and keeps the evidence: manifest with every message's hash, index, attempt and replay results, plus `pruned.json`. Until then, `prune` refuses an accepted recording (`not_replayed`).

```bash
source /opt/ros/jazzy/setup.bash
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0
rr() { PYTHONNOUSERSITE=1 python3 experiments/replay/raw_replay.py "$@"; }
```

1. **Freeze investigation: a static stack, the raw recorder started and stopped, no flight.**
   - Terminal 1:
     ```bash
     ARGUS_RUN_DIR=$PWD/data/runs/rep01-static-1 ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood \
       bash simulation/scripts/sitl_executor.sh console
     ```
   - Terminal 2, once `data/runs/rep01-static-1/console.json` exists:
     ```bash
     rr record --px4-run data/runs/rep01-static-1 --out data/replay/rep01-static-1 \
       --flight none --kind freeze-repro --seconds 45 --wait-for-topics-s 120 --post-stop-observe-s 40
     touch data/runs/rep01-static-1/control/stop
     ```
   - `record-attempt.md` → *After the stop request* shows whether the clock froze when the raw recorder disconnected. Compare it with `battery_age_s` in the run's `resources.jsonl`.
2. **Calibration/low-motion recording: idle on the ground, no flight.**
   - Use a fresh `console` stack (`rep01-cal-1`) as in step 1.
   - Then run:
     ```bash
     rr record --px4-run data/runs/rep01-cal-1 --out data/replay/rep01-cal-1 --flight none --kind calibration \
       --label "idle on the ground, argus_flood" --seconds 30 --wait-for-topics-s 120
     ```
3. **Development recording: the demo-zone-a route, with translation and turns. The recorder stops after landing.**
   - Terminal 1:
     ```bash
     ARGUS_HOLD_AFTER_S=90 ARGUS_RUN_DIR=$PWD/data/runs/rep01-dev-1 ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood \
       bash simulation/scripts/sitl_executor.sh happy
     ```
   - Terminal 2, started right after terminal 1. It starts recording when the mission is approved, not when the stack comes up:
     ```bash
     until grep -q ' approved$' data/runs/rep01-dev-1/sitl_executor.log 2>/dev/null; do sleep 0.5; done
     rr record --px4-run data/runs/rep01-dev-1 --out data/replay/rep01-dev-1 --flight dispatched \
       --kind development --stop-after-landing --after-landing-s 3 --wait-for-topics-s 120 --post-stop-observe-s 40
     ```
   - `ARGUS_HOLD_AFTER_S` keeps the stack up after landing, so the recorder stops and observes it before teardown.
   - (a) reads the flight's ulog from `px4-rootfs/log` and the scenario's `summary.json`. If `summary.json` appeared late, re-run `rr assess data/replay/rep01-dev-1 --px4-run data/runs/rep01-dev-1`.
4. **Replay each accepted recording twice through the controlled consumers, then compare.** Do this with no stack running:
   ```bash
   A=data/replay/rep01-dev-1
   rr replay $A --sink inprocess --out $A/replays/inproc-1
   rr replay $A --sink inprocess --out $A/replays/inproc-2
   rr compare $A $A/replays/inproc-1 $A/replays/inproc-2
   rr replay $A --sink ros-bag-consumer --out $A/replays/ros-1     # ROS domain 89
   rr replay $A --sink ros-bag-consumer --out $A/replays/ros-2
   rr compare $A $A/replays/ros-1 $A/replays/ros-2
   ```
   - Refusals and overflow on real data:
     ```bash
     rr derive-fault $A data/replay/rep01-dev-1-truncated --fault truncate-bag
     rr derive-fault $A data/replay/rep01-dev-1-nocal --fault drop-calibration
     rr derive-fault $A data/replay/rep01-dev-1-noimu --fault drop-stream:imu
     rr replay data/replay/rep01-dev-1-noimu                         # exit 2, refused
     rr replay $A --queue-depth 4 --consumer-delay-ms 50 --out $A/replays/overflow-1   # exit 1, buffer_overflow
     ```
   - Repeat the replay and compare steps for `rep01-cal-1`.
   - Then prune each checked recording: `rr prune $A`.
5. **Freeze check on a deliberately paused world. It must fail (b); the unpaused control must pass.**
   - On a static `console` stack (`rep01-pause-1`), from terminal 2:
     ```bash
     rr record --px4-run data/runs/rep01-pause-1 --out data/replay/rep01-paused-1 --flight none \
       --kind paused-negative --seconds 40 --wait-for-topics-s 120 &
     ```
   - In terminal 3, without ROS sourced:
     ```bash
     source simulation/scripts/gz_harmonic_env.sh
     sleep 15; GZ_IP=127.0.0.1 gz service -s /world/argus_flood/control --reqtype gz.msgs.WorldControl \
       --reptype gz.msgs.Boolean --timeout 3000 --req 'pause: true'
     sleep 5;  GZ_IP=127.0.0.1 gz service -s /world/argus_flood/control --reqtype gz.msgs.WorldControl \
       --reptype gz.msgs.Boolean --timeout 3000 --req 'pause: false'
     ```
   - Back in terminal 2:
     ```bash
     wait   # exit 1: (b) failed, retained and marked
     rr record --px4-run data/runs/rep01-pause-1 --out data/replay/rep01-unpaused-1 --flight none \
       --kind unpaused-control --seconds 40     # exit 0
     ```
6. **Docker offline replay** is in [docker.md](docker.md#offline-raw-replay-m5-rep01).

`check-ulog` runs check (a) on its own, e.g. `python3 experiments/replay/raw_replay.py check-ulog data/runs/cam01-flight5/ulog/*.ulg`. Exit 0 means a flight without a PX4 failsafe.

## ORB-SLAM3 feasibility probe (M3-ORB01, manual)

`experiments/slam/orbslam3/scripts/build.sh` fetches the pinned ORB-SLAM3 into `~/argus-deps/orbslam3`, applies the ARGUS patches and builds it headless with the ROS 2 history probe (about 8 minutes at `JOBS=3`; one compile job needs up to 3.5 GB). `scripts/run_replay.sh <archive> <run>` replays a #89 recording into the probe in domain 89, and `orb01.py analyze` checks the run against the common pose contract. See [its README](../experiments/slam/orbslam3/README.md) and [the M3-ORB01 evidence](evidence/m3-orb01.md). Its controlled tests are part of `pytest`.

## ORB-SLAM3 adapter (M2-SLM01, manual)

[M2-SLM01](evidence/m2-slm01.md) runs the pinned ORB-SLAM3 node and the `argus_slam.orbslam3` adapter on a #89 recording (replay domain 89), or live beside a running SITL stack. `scripts/run_adapter.sh` never starts a simulator or PX4. Only one heavy job at a time on the 8 GB reference machine: check that no simulator, estimator or build is running first.

```bash
experiments/slam/orbslam3/scripts/build.sh            # once: ORB-SLAM3 + node (M3-ORB01) and the adapter, under ~/argus-deps/orbslam3
A=data/replay/rep05-dev-1
experiments/slam/orbslam3/scripts/run_adapter.sh replay $A nominal-1          # → data/slam/slm01/nominal-1/
python3 experiments/replay/raw_replay.py derive-fault $A data/replay/slm01-blackout-40s4 --fault camera-blackout:40:4
experiments/slam/orbslam3/scripts/run_adapter.sh replay data/replay/slm01-blackout-40s4 blackout-1 --diagnostic
uv run --frozen python experiments/slam/orbslam3/slm01.py analyze data/slam/slm01/nominal-1 --archive $A \
  --ulog data/runs/rep05-dev-1/ulog/<flight>.ulg   # the ulog part is an OFFLINE comparison only
```

A recording made with `--with-init-refs` gives the startup alignment its PX4 references (10 s from the later of the estimator's IMU initialization and takeoff, if it initialized within 30 s of takeoff). `ORB_NODE_ARGS="-p reset_after_s:=29.0"` adds an induced `ResetActiveMap` (a labelled diagnostic).

Input gaps ([M2-SLM02](evidence/m2-slm02.md), #151): an `input-gap` FAULT TEST copy stops the camera and the IMU together. Its replay needs the node to wait out the gap (`ORB_IDLE_S`); `ARGUS_ORB_NODE` and `ARGUS_SLAM_INSTALL` select a separately built node and adapter.

```bash
python3 experiments/replay/raw_replay.py derive-fault data/replay/evl01-perim5-1 data/replay/slm02-perim5-gap50s5 --fault input-gap:50:5
ORB_IDLE_S=20 experiments/slam/orbslam3/scripts/run_adapter.sh replay data/replay/slm02-perim5-gap50s5 gap-5 --diagnostic
``` The live flight steps and pass marks are in the evidence. The adapter's tests run in `bash scripts/check` without ROS.

## VINS-Fusion on recorded inputs (M2-VIN01, manual)

[M2-VIN01](evidence/m2-vin01.md) runs the pinned VINS-Fusion stereo-inertial + `loop_fusion` port and the ARGUS adapter on a #89 recording. Nothing starts a simulator or PX4, and the estimator reads only the replayed stereo/IMU/clock topics in ROS domain 89. Only one heavy job at a time on the 8 GB reference machine: check that no simulator, estimator or build is running first.

Take the shared heavy-job lock for builds and replays (`flock ~/.local/share/argus-watch/heavy.lock <command>`).

```bash
experiments/slam/vins_fusion/scripts/build.sh            # once: Ceres 2.1.0 + port + patches + adapter, under ~/argus-deps/vins-fusion
export ARGUS_VIN01_OUT=$PWD/data/slam/vin01              # default: data/slam/vin01 of this checkout
A=data/replay/rep05-dev-1
experiments/slam/vins_fusion/scripts/run_replay.sh $A nominal-1                  # → data/slam/vin01/nominal-1/
experiments/slam/vins_fusion/scripts/run_replay.sh $A odom-only-1 --odometry-only
python3 experiments/replay/raw_replay.py derive-fault $A data/replay/rep05-blackout-40s4 --fault camera-blackout:40:4
experiments/slam/vins_fusion/scripts/run_replay.sh data/replay/rep05-blackout-40s4 blackout-1 --diagnostic
uv run --frozen python experiments/slam/vins_fusion/vin01.py analyze data/slam/vin01/nominal-1 --archive $A \
  --ulog data/runs/rep05-dev-1/ulog/<flight>.ulg   # the ulog part is an OFFLINE comparison only
# A recording made with --with-init-refs: the run's own alignment (needs ROS and px4_msgs sourced)
P=data/replay/slm01-perim-1
experiments/slam/vins_fusion/scripts/run_replay.sh $P perim-1
python3 experiments/slam/vins_fusion/vin01.py init-refs $P --out data/slam/vin01/perim-refs.jsonl
uv run --frozen python experiments/slam/vins_fusion/vin01.py analyze data/slam/vin01/perim-1 --archive $P \
  --init-refs data/slam/vin01/perim-refs.jsonl
```

Each run folder holds `records.jsonl` (the normalized records; the same records go out on `/uav_1/slam/records` as `argus_slam_msgs/SlamRecord`), `native-history.jsonl`, `native-vio.jsonl` and `native-status.jsonl` (VINS's raw exports, for audit), the generated `config/`, `logs/`, `resources.jsonl`, `run.json` and the replay attempt. The `argus_slam` package's tests run in `bash scripts/check` without ROS; CI only builds and imports the two ROS packages.

## Paired localization pilots (M2-EVL01, manual)

[M2-EVL01](evidence/m2-evl01.md) scores ORB-SLAM3 and VINS-Fusion on identical #89 recordings against each recording's sealed, evaluator-only true path (`raw_replay.py record --with-truth`). Every step is a heavy job: run it alone, after the `ps` check, under `flock ~/.local/share/argus-watch/heavy.lock`.

```bash
# A recording flight (one stack, loopback-only namespace; lawn5 | perim5 | loop5 | perim8):
flock ~/.local/share/argus-watch/heavy.lock \
  ~/.local/share/argus-watch/isolated.sh experiments/evaluation/scripts/evl01_flight.sh perim5
# The adapters from this checkout, once (into ~/argus-deps/evl01/argus_install):
flock ~/.local/share/argus-watch/heavy.lock experiments/evaluation/scripts/evl01_build_adapters.sh
# Three replays per estimator, the common resource sampler, then the scores:
experiments/evaluation/scripts/evl01_replays.sh /home/pandan/ARGUS/data/replay/evl01-perim5-1
uv run --frozen python experiments/evaluation/slam_score.py summarize \
  /home/pandan/ARGUS/data/evaluation/evl01/evl01-* --out /home/pandan/ARGUS/data/evaluation/evl01/summary
```

The scorer, its known-error fixtures and the truth-isolation guards run in `bash scripts/check` without ROS.

## The M2 pipeline check (M2-QA01, manual)

[M2-QA01](evidence/m2-qa01.md) is one live configured run with everything:
- Run setup in the dashboard;
- an OpenClaw proposal reviewed and approved by the operator;
- the lawnmower over `flood-dev-a`'s own zone at 12 m (baseline), selected through a flight-only report monitor;
- the detector, ORB-SLAM3, #95's live journal, the SmolVLM stand-in, a raw recording with its sealed true path, and depth from the recording's bag.

It runs outside the loopback-only namespace, because OpenClaw needs the internet; Gazebo stays on loopback. The run holds the heavy-job lock throughout:

```bash
openclaw --profile argus gateway --port 18789          # another terminal, kept running
flock ~/.local/share/argus-watch/heavy.lock bash experiments/memory/qa01_flight.sh qa01-live-1
```

Afterwards, `experiments/memory/qa01.py replay|match|hashes` reproduce the run from its recording and match the sightings by image fingerprint. `experiments/evaluation/qa01_truth.py` compares them with the evaluator-only answer key and the sealed true path, as a report only. `sitl_executor.sh external` passes `ARGUS_EXECUTOR_LAUNCH_ARGS` (`name:=value` pairs) to the executor's launch, which is how the run starts the observation journal.

## Running M2 in simulation (DOC-M2RUN01, manual)

For an operator run of the same pipeline, follow README's [Run M2 in simulation](../README.md#run-m2-in-simulation) (#164). There the operator does Run setup, the start, the review, approval and dispatch in the dashboard. `simulation/scripts/m2_run.sh` has one subcommand per terminal:
- `up`: the launcher (backend and dashboard);
- `stack`, `perception` and `report`;
- `slam`, only in a session started with `up <name> --slam orbslam3`: a session has no SLAM by default (#190), and its perception terminal then needs no SLAM folder, waits for no SLAM stage and prints the three of #91's pass marks that do not concern ORB-SLAM3;
- `view`: the optional 3D view, with a load warning.

`simulation/scripts/m2_preflight.py` (`m2_run.sh preflight`) checks the machine first and names the fix for each problem:
- an installed executor that differs from the checkout's source;
- with `--slam orbslam3` only, an ORB-SLAM3 adapter that differs from the checkout's source or a node older than its source;
- a scene that does not name the Harmonic render plugin or is out of date;
- a missing model extra, people models, build, weights or gateway;
- busy ports, another heavy job or the heavy-job lock, and low disk space.

Its controlled tests are `simulation/tests/test_m2_preflight.py`; the record is [DOC-M2RUN01](evidence/doc-m2run01.md).

## Simulation smoke test (manual, not CI)

The one-UAV PX4/Gazebo/ROS 2 SITL stack and its exact pins are recorded in [the M1-SIM01 evidence](evidence/m1-sim01.md). After the one-time host setup and builds described there, `bash simulation/scripts/sitl_smoke.sh` runs a clean-state takeoff/box/landing and retains its artifacts under the ignored `data/runs/`. It exits 0 only when the route summary passes. It refuses to start while another PX4/Gazebo/agent stack is running or when PX4, the XRCE Agent or `px4_msgs` differ from the pinned commits, and only stops the processes it started. `ARGUS_SMOKE_TIMEOUT_S` (default 600) bounds the flight in wall-clock seconds, and `ARGUS_SMOKE_ROUTE` selects another route file (copied into the run directory). The smoke node has no ARGUS mission authority. CI builds `px4_msgs`, `argus_bringup` and `argus_executor` and runs their tests, but never runs the simulator.

## Dependency handling

Commit uv.lock and apps/dashboard/package-lock.json. Use matching system/Python versions for future ROS packages. Keep upstream PX4/SLAM checkouts and ROS build/install/log output out of tracked source. Verified one-UAV simulation pins are in `dependencies/simulation-candidate.json`.

## Completion evidence

Before implementation, read the selected live issue, [project glossary](../GLOSSARY.md) and referenced [ADRs](adr/README.md). M1 alone is the initial implementation. The [planning workflow](../planning/README.md) explains the immutable original plan, the approved ADR supplement and read-before-write issue synchronization.

For an implemented issue, record the final commit, exact checks, CI URL and acceptance evidence in the PR. Distinguish controlled-adapter results from actual OpenClaw/PX4/Gazebo results. Preserve failures and unmet criteria explicitly. Issue creation and scaffold CI do not authorize implementation of the whole backlog.
