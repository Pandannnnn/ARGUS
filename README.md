# ARGUS

**Agentic Reconnaissance and Guided UAV System**

ARGUS is an undergraduate thesis project for human-supervised multi-UAV disaster reconnaissance. The study will compare how different SLAM pipelines affect spatial-memory accuracy and reconnaissance performance, while keeping the agent, detector, VLM, projection procedure and memory-revision method unchanged across comparisons.

## Current status

**M1, the supervised single-UAV workflow, runs end to end in simulation.** A synthetic report is ingested automatically, OpenClaw proposes a mission through ARGUS's narrow tools, the operator reviews, approves and dispatches it in the console, and one PX4/Gazebo SITL UAV flies it under the ROS 2 executor while every step is recorded in an exportable run. The owner's acceptance of that workflow is recorded in [the M1-QA01 evidence](docs/evidence/m1-qa01.md). ARGUS does not yet connect to cameras, perception or SLAM; those start in M2.

| Available now | Planned through the issues |
|---|---|
| FastAPI health endpoint and OpenAPI | Chat-style AI mission revision (idea, after M1) |
| Separate operator, agent and executor credentials (hashed keys, scope checks, `whoami`) | |
| Operator console: password sign-in, review with route sketch and evidence, approve/modify/defer/reject/dispatch, live flight supervision with abort, manual missions, runs and exports (light/dark, desktop/phone) | Visual design pass (#70) |
| Versioned event metadata plus mission, execution and principal contracts | Three-UAV operation |
| SQLite persistence with Alembic migrations; run recording (manifest, events, model exchanges, artifacts, export) | Spatial-memory tables |
| Mission proposals and manual missions with operator review (modify/defer/reopen/reject, immutable revisions, zone catalog caps), deterministic routes with live readiness | |
| Operator approval bound to the revision and hash; dispatch that persists one execution; executor claim/events; expiry, explicit uncertainty and guarded reconciliation (tested with a controlled executor) | |
| Real OpenClaw proposals from new reports: automatic batched analysis through narrow ARGUS tools, a locked-down OpenClaw agent, recorded model exchanges, non-executable failures | |
| Automatic polling of a controlled synthetic report feed: allowlisted sources, watched zones, rolling time window, per-run deduplication, provenance and recorded rejections | Approved real disaster-information source (M4) |
| UAV registry, executor telemetry summaries and a fleet board with explicit freshness, availability and one execution slot per UAV | |
| ROS 2 executor flying authorized missions with one PX4 SITL UAV: local journal, approved-speed route following, local checks, operator abort, ground-link and restart recovery | |
| Verified one-UAV PX4/Gazebo SITL smoke flight (developer tool, no mission authority) and an optional flood scene for the demo zone | |
| Python/frontend checks and lockfiles | Stereo/IMU perception, SLAM and spatial-memory revisions |
| Architecture and dependency-ordered issue contracts | Three-UAV coordination, interruption recovery and experiments |

The dashboard's backend connection status does not indicate UAV flight readiness. Dispatch only queues a command; nothing flies until the UAV's ROS 2 executor claims it and passes its own local checks.

## First implementation target — M1 only

Automatically ingest a synthetic disaster report → obtain a real OpenClaw mission proposal → obtain authenticated human approval → validate and dispatch → execute a route with one Gazebo/PX4 SITL UAV → display telemetry and preserve an inspectable run.

Acceptance includes landing, rejection preventing dispatch, and duplicate delivery not creating another execution. SLAM, person detection, spatial memory, three-UAV operation and study trials belong to M2–M5. VLM image reasoning and fine-tuning/evaluation are required in M2–M5. M1 requires no image-training-dataset preprocessing or model training.

## Architecture

One monorepo contains a FastAPI application organized by vertical slices, a React dashboard and future per-UAV ROS 2 runtimes. The backend capabilities are **Reports, Missions, Fleet, Spatial Memory and Runs**. Use cases stay with their request validation, orchestration, storage operations and tests.

OpenClaw proposes objectives through narrowly permitted tools. Missions owns authorization and dispatch. PX4 owns flight control/failsafes. The compared SLAM output supplies observation/memory/planning poses while PX4 flight localization remains fixed across comparisons.

Immutable person observations retain their image/depth evidence, calibration and capture-time pose references. Historical pose corrections create versioned revised locations and tentative associations. Evaluator ground truth remains outside online decisions.

See [the approved architecture and full diagram](docs/architecture.md), [interfaces](docs/interfaces.md), and [spatial-memory contract](docs/spatial-memory.md). The [ADRs](docs/adr/README.md) record the decisions and their tradeoffs; the [recovered interview](docs/decisions/grilling-record.md) maps all 42 questions and open validation gates. Project terms are defined in [GLOSSARY.md](GLOSSARY.md).

## Layout

```text
apps/backend/              FastAPI composition and feature/use-case slices
apps/dashboard/            React/TypeScript/Vite shell
packages/contracts/        Small versioned shared Python/JSON contracts
packages/depth/            Common stereo-depth procedure (M2-DPT01): camera-frame person points
packages/detection/        Pretrained person detector pilot (M2-DET01); model is an optional extra
runtime/ros2_ws/src/        Planned executor, perception, SLAM and bringup packages
simulation/                SITL scripts, the argus_flood world, planned models and scenarios
experiments/               Raw stereo/IMU record/replay tool (M5-REP01); planned evaluation
fixtures/                  Controlled report, zone and contract examples
planning/                  Original plan, approved ADR amendment and live issue links
docs/                      Architecture, ADRs, recovered interview and study scope
data/                      Ignored generated run artifacts and databases
```

Planned feature/runtime directories contain README contracts rather than pretend implementations. Upstream PX4/SLAM source and model weights are not vendored into Git.

## Run with Docker

Docker is the main setup path from [ADR 0024](docs/adr/0024-containerized-development-and-demo-stack.md).
The app can run without the simulator:

```bash
docker compose build backend
docker compose run --rm setup
docker compose up -d --wait backend dashboard
```

Open <http://127.0.0.1:5173> and sign in as `operator` / `operator` (local demo
credentials; set `ARGUS_CONSOLE_PASSWORD` before first setup to choose another).
Data persists under the ignored `data/runs/docker-default/`. See the
[Docker guide](docs/docker.md) for host OpenClaw, the full simulation/demo with a
browser Gazebo view, fresh environments, development reload and acceptance checks.
Container flight acceptance on Windows and Mac is tracked separately in
[DEV-DOCKER01 evidence](docs/evidence/dev-docker01.md); native acceptance does not
establish container behavior.

## Local setup

The following native setup remains supported as the verified WSL2 baseline.

Use Python **3.12**, [uv](https://docs.astral.sh/uv/), and Node **24** with npm. The dependency lockfiles are committed. Run from the repository root:

```bash
uv sync --frozen --all-packages
npm --prefix apps/dashboard ci
```

Create or upgrade the local SQLite database (git-ignored `data/argus.db`; override with `ARGUS_DATABASE_URL`), then start the backend in one terminal. The backend refuses to start unless the database is at the current migration head; it never migrates automatically.

```bash
uv run --frozen alembic -c apps/backend/alembic.ini upgrade head
uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000
```

Start the dashboard in another:

```bash
npm --prefix apps/dashboard run dev
```

Open the URL printed by Vite. `/api` requests proxy to the local backend. Backend docs are at `http://127.0.0.1:8000/docs`; health is at `/api/v1/health`. The starter health response reports `mode: scaffold`.

The backend reads configuration from its process environment and does not load
`.env` files itself. See [development configuration](docs/development.md) for
credentials, monitoring and OpenClaw. Docker Compose reads its own shell/`.env`
configuration; never commit credentials.

## Run the M1 demo in simulation (manual)

For the container path, follow [Full demo with the browser viewer](docs/docker.md#full-demo-with-the-browser-viewer).
The instructions below retain the native WSL2 workflow and its accepted evidence.

This runs the full M1 workflow on one machine: a synthetic report → a real OpenClaw proposal → operator approval and dispatch → one PX4 SITL drone flying the route in Gazebo. It needs Ubuntu 24.04 (WSL2 works), Node 24.16+ and a ChatGPT/Codex subscription for the model. Run every command from the repository root unless it says otherwise.

### One-time setup

1. **App dependencies:** `uv sync --frozen --all-packages` and `npm --prefix apps/dashboard ci` (see [Local setup](#local-setup)).

2. **Simulator stack:** pinned PX4 v1.17.0, Micro-XRCE-DDS-Agent v2.4.3 and `px4_msgs`, all under `~/argus-deps`. The SITL scripts refuse other revisions. See [the M1-SIM01 evidence](docs/evidence/m1-sim01.md) and [dependency pins](dependencies/README.md).

   ```bash
   mkdir -p ~/argus-deps
   git -C ~/argus-deps clone --recursive --branch v1.17.0 https://github.com/PX4/PX4-Autopilot.git
   git -C ~/argus-deps clone --branch v2.4.3 https://github.com/eProsima/Micro-XRCE-DDS-Agent.git
   git -C ~/argus-deps clone --branch release/1.17 https://github.com/PX4/px4_msgs.git ws_px4/src/px4_msgs
   git -C ~/argus-deps/ws_px4/src/px4_msgs checkout 86d8239e962f6939e05c3737784f60c02fa884db

   bash simulation/scripts/setup_sitl_host.sh                 # ROS 2 Jazzy + Gazebo Harmonic + PX4 toolchain (sudo prompts)
   source simulation/scripts/gz_harmonic_env.sh
   make -C ~/argus-deps/PX4-Autopilot px4_sitl                 # a few minutes
   cmake -S ~/argus-deps/Micro-XRCE-DDS-Agent -B ~/argus-deps/Micro-XRCE-DDS-Agent/build \
     -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$HOME/argus-deps/xrce-install"
   cmake --build ~/argus-deps/Micro-XRCE-DDS-Agent/build --target install -j3
   (cd ~/argus-deps/ws_px4 && source /opt/ros/jazzy/setup.bash && colcon build --packages-select px4_msgs)   # about 7 min
   (cd runtime/ros2_ws && source /opt/ros/jazzy/setup.bash && source ~/argus-deps/ws_px4/install/setup.bash \
     && colcon build --packages-select argus_bringup argus_executor)
   ```

3. **OpenClaw agent gateway**, on an isolated profile with the model pinned (see [config/openclaw](config/openclaw/README.md)):

   ```bash
   npm install -g openclaw@2026.11.1
   bash config/openclaw/setup.sh
   openclaw --profile argus models auth login --provider openai --method oauth --agent argus   # interactive sign-in
   bash config/openclaw/setup.sh --model openai/gpt-6-sol
   ```

### Each session: one terminal per part

| Terminal | Command | Wait for |
|---|---|---|
| 1. OpenClaw | `openclaw --profile argus gateway --port 18789` | `[gateway] ready` |
| 2. Simulator + backend | see below | `console stack ready` |
| 3. Dashboard | `ARGUS_API_URL=http://127.0.0.1:8019 npm --prefix apps/dashboard run dev` | `Local: http://127.0.0.1:5173/` |
| 4. 3D view | see below, after terminal 2 is ready | the Gazebo window |
| 5. Reports | see below | |

Terminal 2 starts PX4/Gazebo, the XRCE agent, a scratch backend on port 8019 with the OpenClaw agent and report monitor, and the ROS 2 executor. `PX4_GZ_WORLD=argus_flood` loads the [flood scene that matches the demo report](simulation/worlds/README.md); leave it out for PX4's empty world.

```bash
export PX4_GZ_WORLD=argus_flood
export ARGUS_OPENCLAW_TOKEN="$(cat ~/.openclaw-argus/argus-gateway.token)" ARGUS_OPENCLAW_MODEL=openai/gpt-6-sol ARGUS_EXECUTOR_TIMEOUT_S=7200
uv run --frozen argus-admin openclaw check-tools   # optional: "ok: OpenClaw forwards ARGUS tools"
bash simulation/scripts/sitl_executor.sh console
```

Terminal 4, the 3D view. `gpu_render_env.sh` makes Gazebo draw on the NVIDIA GPU; without it, WSL2 falls back to software rendering on the CPU, which competes with PX4. Use `ARGUS_RENDER_ADAPTER=AMD` for the integrated GPU or `cpu` for software rendering. The explicit Harmonic render plugin avoids a crash when Gazebo Jetty is also installed:

```bash
source simulation/scripts/gz_harmonic_env.sh && source simulation/scripts/gpu_render_env.sh \
  && source ~/argus-deps/PX4-Autopilot/build/px4_sitl_default/rootfs/gz_env.sh \
  && GZ_IP=127.0.0.1 gz sim -g --render-engine-gui "$ARGUS_GZ_RENDER_PLUGIN"
```

To keep the camera on the drone, run this instead of clicking "Follow" (Gazebo's own Follow lags far behind):

```bash
source simulation/scripts/gz_harmonic_env.sh >/dev/null 2>&1; for i in 1 2 3 4; do GZ_IP=127.0.0.1 gz topic -t /gui/track -m gz.msgs.CameraTrack -p 'track_mode: FOLLOW_LOOK_AT, follow_target: {name: "x500_0"}, track_target: {name: "x500_0"}, follow_offset: {x: -7, y: 0, z: 5}, follow_pgain: 0.2, track_pgain: 0.2' >/dev/null 2>&1; sleep 0.7; done
```

Terminal 5, after you start a run in the dashboard (step 2 below). It loads the run's backend settings from `console.json` and emits a synthetic report:

```bash
R=$(ls -td data/runs/exe01-console-* | head -1)
eval "$(python3 -c "import json, shlex; d=json.load(open('$R/console.json'))['env']; print('\n'.join(f'export {k}={shlex.quote(str(v))}' for k,v in d.items()))")"
uv run --frozen argus-admin reports emit demo-zone-a "Family of four stranded on a rooftop near the school; water still rising."
```

### In the console (http://127.0.0.1:5173)

1. Sign in as `operator` / `operator`. This is a fixed local dev login; `ARGUS_CONSOLE_PASSWORD` changes the password.
2. Click **Quick run (unconfigured)** in the run bar. Reports are only ingested and analysed during an active run.
3. Emit the report (terminal 5). The OpenClaw tile shows the analysis, which should end in a proposed mission. If ARGUS tools are not reaching the model, the tile says so.
4. Open the mission, check the route, then click **Approve** (and confirm) and **Dispatch**. The drone arms, flies the route at 5 m and lands; watch it in terminal 4.
5. Click **End run** when done, then stop the stack:

```bash
touch "$(ls -td data/runs/exe01-console-* | head -1)/control/stop"
```

Everything from the session is recorded under the git-ignored `data/runs/exe01-console-<UTC>/`. Stop the gateway and dashboard with Ctrl-C.

Each console session reads reports from a feed of its own (`<run>/feed.jsonl`), so a new session starts with no reports from earlier ones.

**A stalled PX4 is restarted automatically between flights.** Under the full console load, PX4's timer-driven tasks can stall inside SITL ([#73](https://github.com/Pandannnnn/ARGUS/issues/73)): `battery_status` stops and PX4 refuses to arm (`Preflight Fail: Battery unhealthy`). The console stack runs a watchdog (`simulation/scripts/px4_watchdog.py`). Once the UAV is landed and disarmed and the executor is idle, it restarts PX4 and Gazebo, then the executor, in about 15 s. The backend, the run and the dashboard stay up. During that time the console briefly shows uav-1 as unavailable. A stall in flight is left to PX4's own failsafe and is restarted after landing. Each restart is recorded under `<run>/px4-restarts/`. `ARGUS_PX4_WATCHDOG=0` turns the watchdog off. The cause is a lost wake-up in PX4 v1.17's lockstep scheduler, fixed upstream in v1.18.0 ([evidence](docs/evidence/px4-stall-73.md)).

## Run M2 in simulation (manual)

This runs the M2 pipeline on one machine:
- a configured run set up and started in the dashboard: flood scene `flood-dev-a`, uav-1 with the stereo camera rig, ORB-SLAM3;
- a synthetic report, then a real OpenClaw proposal over the scene's own zone (a lawnmower at 12 m, the zone's minimum safe altitude);
- operator approval and dispatch in the dashboard;
- the person detector, stereo depth, ORB-SLAM3 and the VLM stand-in, feeding sightings through the executor's journal.

It follows the configuration of the first M2 pipeline check ([M2-QA01](docs/evidence/m2-qa01.md)). It needs everything the M1 demo needs, plus an NVIDIA GPU visible to WSL2. The reference machine is an 8 GB laptop with a 4 GB RTX 3050, so the run needs the machine to itself. Run every command from the repository root.

### One-time setup

Do the [M1 one-time setup](#one-time-setup) first. Then:

1. **Model extra** (torch and Transformers, for the detector and the VLM). A plain `uv sync` removes it again, so repeat this after every plain sync:

   ```bash
   uv sync --frozen --all-packages --extra model
   ```

2. **Executor build.** Rebuild it after every pull that changes `runtime/ros2_ws/src`. An older build cannot report its runtime, and the readiness checklist then stays at `uav-1.runtime=missing`:

   ```bash
   (cd runtime/ros2_ws && source /opt/ros/jazzy/setup.bash && source ~/argus-deps/ws_px4/install/setup.bash \
     && colcon build --packages-select argus_bringup argus_executor)
   ```

3. **The flood scene**, generated with the Harmonic environment. Without it the world names Gazebo Jetty's render plugin, and the camera sensors crash with `Found no render engine plugins`:

   ```bash
   (source simulation/scripts/gz_harmonic_env.sh && source simulation/scripts/gpu_render_env.sh \
     && python3 simulation/scripts/generate_flood_scene.py simulation/scenes/flood-dev-a.json)
   ```

4. **The people models' Fuel cache** (`data/fuel`, pinned in `simulation/scenes/assets.json`):

   ```bash
   (source simulation/scripts/gz_harmonic_env.sh \
     && python3 docker/cache-scene-assets.py --assets simulation/scenes/assets.json --cache-dir data/fuel)
   ```

5. **ORB-SLAM3** and the ARGUS adapter, under `~/argus-deps/orbslam3`. This takes about 8 minutes; one compile job needs up to 3.5 GB, so use `JOBS=2` on an 8 GB machine if memory runs short. Rebuild after every pull that changes `experiments/slam/orbslam3` or `runtime/ros2_ws/src/argus_slam`:

   ```bash
   experiments/slam/orbslam3/scripts/build.sh
   ```

6. **Model weights:**
   - the pinned person detector;
   - the VLM stand-in (SmolVLM-256M, not admitted; the Gemma development sample does not fit beside the simulator on 4 GB).

   They go under `~/argus-deps/models/`. Point `ARGUS_DETECTOR_WEIGHTS` or `ARGUS_VLM_WEIGHTS` at another folder if they live elsewhere.

   ```bash
   get() { repo=$1 rev=$2; shift 2; d=~/argus-deps/models/${repo/\//--}/$rev; mkdir -p "$d"
     for f in "$@"; do curl -sSfL -o "$d/$f" "https://huggingface.co/$repo/resolve/$rev/$f"; done; }
   get PekingU/rtdetr_r18vd ac77a11ff0170a41b771c03264987f8ce2b0d753 \
     config.json preprocessor_config.json model.safetensors
   get HuggingFaceTB/SmolVLM-256M-Instruct d039ab0d4b9311b617e8ffec1d06c8464364aeb3 \
     added_tokens.json chat_template.json config.json generation_config.json merges.txt model.safetensors \
     preprocessor_config.json processor_config.json special_tokens_map.json tokenizer.json tokenizer_config.json vocab.json
   uv run --frozen argus-detect verify --no-load
   uv run --frozen argus-vlm verify --no-load --config config/vlm/smolvlm-256m-forced-v3.json
   ```

7. **Check the machine:**

   ```bash
   bash simulation/scripts/m2_run.sh preflight
   ```

   It ends with `preflight: ok`, or lists each problem and the command that fixes it. The launcher runs the same check and refuses to start until it passes. It checks:
   - the installed executor and ORB-SLAM3 adapter against this checkout's source;
   - that the scene names the Harmonic render plugin and matches its config;
   - the model extra, the people models, the ORB-SLAM3 build and both sets of weights;
   - the simulator builds;
   - that the OpenClaw gateway answers;
   - that ports 8000 and 5173 are free;
   - that no other heavy job is running and the heavy-job lock is free;
   - that there is enough free disk space.

### Each session: one terminal per part

Give each session a new name (here `m2-1`). Everything is recorded under the git-ignored `data/runs/m2-1/`, and the raw recording under `data/replay/m2-1/`.

| Terminal | Command | Wait for |
|---|---|---|
| 1. OpenClaw | `openclaw --profile argus gateway --port 18789` | `[gateway] ready` |
| 2. Backend + dashboard (the launcher) | `bash simulation/scripts/m2_run.sh up m2-1` | `M2 session m2-1 is up` and the next steps |
| 3. Simulator + executor | `bash simulation/scripts/m2_run.sh stack m2-1` | `stack ready: uav-1 fresh` (about a minute) |
| 4. ORB-SLAM3 | `bash simulation/scripts/m2_run.sh slam m2-1` | `live: waiting for …` |
| 5. Perception | `bash simulation/scripts/m2_run.sh perception m2-1` | `>>> NOW: review the proposal in the dashboard` |
| 6. Report | `bash simulation/scripts/m2_run.sh report m2-1` | `report emitted for flood-dev-a` |

**Terminal 2, the launcher.** It runs the preflight, then holds the machine's heavy-job lock (`~/.local/share/argus-watch/heavy.lock`) for the session. It then starts:
- a backend on port 8000 with its own database and keys under `data/runs/m2-1/backend/`, OpenClaw's agent and uav-1 registered;
- the scene's zone `flood-dev-a`, added to the reviewed zone catalog;
- a report monitor `m2-flood-dev-a` watching that zone, with its own feed;
- the operator login `operator` / `operator` (set `ARGUS_CONSOLE_PASSWORD` to change it);
- the dashboard on port 5173.

It prints the next steps and keeps running; Ctrl-C stops both. `--scene flood-dev-b/baseline` (or another generated development scene and variant) selects another scene.

**Terminals 3 and 4** run the two launch commands the dashboard shows under **Launch by hand**. The script fills in `<R>`, `<name>` and the executor token, and keeps the token hidden. Terminal 3 also starts the executor's observation journal, which follows the detector, depth, ORB-SLAM3 and VLM folders. It also writes the vehicle timeline that the recorder and the pass marks read.

**Terminal 5** waits for the configured run to start. Then it loads the VLM stand-in, starts the detector, and starts a raw recording with the evaluator-only true path. After landing it:
- stops ORB-SLAM3, the detector and the VLM;
- computes depth from the recording's stereo bag;
- waits until the journal is synchronized;
- reads the run back and prints [#91's pass marks](docs/evidence/m2-slm01.md).

Terminal 6 appends a synthetic report to the monitor's feed. Pass another text as the last argument.

### In the dashboard (http://127.0.0.1:5173)

1. Sign in as `operator` / `operator` and open **Run setup**.
2. Click **New profile** and choose:
   - UAV `uav-1`;
   - flood scene `flood-dev-a`, variant `baseline`;
   - report source `m2-flood-dev-a`;
   - SLAM configuration `orbslam3-stereo-inertial-v1`.

   Click **Save profile**, then **Prepare launch**.
3. Start terminals 3 and 4. The commands they print match **Launch by hand**. Wait until **Readiness** shows **Ready to start**, then click **Start run**.
4. Start terminal 5, wait for its `>>> NOW` line, then start terminal 6. The OpenClaw tile shows the analysis, which should end in a proposed mission about 30 s later.
5. Open the mission and check the route: zone `flood-dev-a`, a lawnmower at 12 m. Click **Approve** (and confirm), then **Dispatch**. The drone arms, flies the zone for about 7 minutes and lands.
6. When terminal 5 prints `>>> DONE`, look at **Sightings**, then click **End run**. Stop terminal 3, then terminal 2, with Ctrl-C.

**The Gazebo 3D view is optional and adds load.** On the 8 GB reference laptop, the owner's run with it open ended in a PX4 failsafe (`m2-demo-3`, 2026-12-11), and all four of #91's pass marks failed. Fly without it. To look anyway, `bash simulation/scripts/m2_run.sh view m2-1` prints this warning and asks before it opens the view. Close the view before **Dispatch**.

Even without the 3D view, the full M2 pipeline is at the edge of the reference laptop. [M2-QA01](docs/evidence/m2-qa01.md#findings-and-limits) records an IMU gap and ORB-SLAM3 falling behind; the PX4 flight itself completed without a failsafe. The live run of this guide is recorded in [DOC-M2RUN01](docs/evidence/doc-m2run01.md).

## Checks

```bash
bash scripts/check
```

This runs Ruff formatting/lint, pytest, issue-plan validation, TypeScript/format checks and a dashboard build. GitHub Actions runs the same foundation checks without model credentials, ROS or a GPU. No passing foundation check constitutes real flight, model or perception acceptance.

See [development commands and verification limits](docs/development.md). The manual one-UAV SITL smoke test and its verified pins are in [the M1-SIM01 evidence](docs/evidence/m1-sim01.md).

## Simulation baseline

The accepted native baseline uses Ubuntu 24.04 in WSL2, ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0 SITL, Micro-XRCE-DDS-Agent v2.4.3 and matching pinned `px4_msgs`. `ros_gz_bridge` handles supported sensors/clock. Container verification has separate platform evidence; neither baseline establishes the planned stereo/SLAM/perception or fleet behavior.

The accepted M1 simulation evidence records one-UAV route execution and working dependency revisions. Stereo/IMU calibration and three-UAV resource use have separate acceptance gates. See [dependency pins and outstanding checks](dependencies/README.md).

## Active backlog

M1 has accepted integration evidence. The owner-approved [RRL-grounded revision](docs/decisions/slam-plan-revision.md) authorizes republishing the revised M2–M5 planning backlog with new issue numbers. [The current index](planning/issue-index.md) records publication status. Each future runtime task still requires explicit issue-specific owner approval; publication starts no workers.

## Issue workflow

Use the milestone index issues and [published issue links](planning/README.md). Each task has a planning ID, scope/non-goals, acceptance criteria, verification, explicit blockers and an expandable `ticket-spec/v1` JSON contract. Priorities and areas are labels; native dependency/sub-issue links supplement the readable index where supported.

The [M1 supervised single-UAV index](https://github.com/Pandannnnn/ARGUS/issues/2) links accepted work. Next planned work begins with shared-resource inventory, calibrated sensing, raw replay and actual SLAM feasibility; select a bounded approved issue from the [complete implementation index](planning/issue-index.md).

The GitHub issue is the current work contract. `planning/issues.json` preserves the original publication specification; [decision-amendment.json](planning/decision-amendment.json) records the approved ADR supplement and scope clarifications. The current approved plan is [slam-revision.json](planning/slam-revision.json); older snapshots never automatically overwrite later human edits. Select a bounded issue scope before implementation. Publishing issues or setting planning labels does not launch coding agents or authorize automatic merges.

## Roadmap

- **M0:** repository foundation, documentation, tooling and issues.
- **M1:** real OpenClaw → approval → one real SITL UAV workflow.
- **M2:** calibrated stereo/IMU, early raw replay, ORB-SLAM3 stereo-inertial and VINS-Fusion with loop_fusion, paired RQ1 pilots, plus one-UAV pretrained perception/depth/storage/sync/setup.
- **M3:** common spatial-memory/association revisions, cached-evidence RQ2 replay, memory-driven survey/revisits, VLM fine-tuning/qualification and conditional Kimera admission.
- **M4:** measured shared-compute capacity, three-UAV frames/coordination, shared inference and interruption/restart recovery.
- **M5:** frozen hardware/perception/memory/agent/operator policies, full scoring and repeated paired replay/interactive trials with traceable results.

M1 alone is the initial solo AI-assisted implementation target. Later dates and trial counts remain unset. Completing M5 requires actual comparison evidence; thesis writing, defense and physical UAV validation remain separate. See [the experiment plan](docs/experiment-plan.md).

The [approved Run setup revision](docs/decisions/run-setup-plan-revision.md) adds future dashboard configuration starting in M2, with M1 unchanged. Operators will select supported report filters, admitted SLAM, participating UAVs and scenarios; save/import/export profiles; prepare launch configuration; manually launch the runtime; and verify its configuration before starting a recorded run. M3 adds admitted-method selection, M4 validated fleet/source choices, and M5 locked experiment profiles. Mission limits stay in mission proposal/review. These remain planned dashboard capabilities, governed by the revised task contracts and actual admission gates.

## License

A license has not been selected. No third-party datasets, model weights or simulation assets are included in this scaffold.

See [the current approved SLAM revision](docs/decisions/slam-plan-revision.md), [planned adapter contract](docs/slam-interface.md) and [source assessment](docs/research/slam-selection.md). VLM/data qualification requirements from the earlier revision remain in force.

Before implementing an issue, follow [grill-first planning and owner approval](docs/workflows/grill.md). GitHub Actions checks code and contracts; it does not conduct an interview or establish human approval.

The initial SLAM comparison targets two admitted pipelines; this is a starting scope, not a permanent limit. Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. Kimera-VIO with LCD/RPGO is a conditional third task; no required task depends on it and selection is not admission.
