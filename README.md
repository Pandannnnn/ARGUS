# ARGUS

Research direction approved on 2026-12-13 in [#180](https://github.com/Pandannnnn/ARGUS/issues/180):
ARGUS will compare evidence-grounded reconnaissance decisions against ordinary
OpenClaw and rule-based coordination. Start with one UAV, named flood sites and
qualified existing models. SLAM comparison and mandatory fine-tuning are outside
the new study's required path. [ADR 0029](docs/adr/0029-evidence-grounded-reconnaissance.md),
the [approved contract](docs/decisions/evidence-research-contract.md) and
[current research plan](planning/evidence-revision.md) define the direction.
This is planning approval: the current app runs the existing M2 workflow, where SLAM
is optional and off by default since [#190]; sightings without SLAM are recorded
unplaced until [#194] (EVD-NAV). Local perception/full workflow on both Mac and Windows requires
future qualification and implementation; it is not provided by this documentation.

**Agentic Reconnaissance and Guided UAV System**

ARGUS is an undergraduate thesis project for human-supervised disaster reconnaissance. The current research design compares how explicit evidence checking affects decisions from public disaster reports and UAV visual observations, beginning with one UAV. Its earlier SLAM comparison and multi-UAV plan remain historical work.

Evidence record contracts and controlled fixtures are defined in [EVD-CON](docs/evidence-contracts.md) (#182). The separate [offline RQ1 development pilot](docs/rq1-development-pilot.md) (#183) adds guarded real-model checking and scoring over 30 synthetic structured cases; the [first actual run](docs/evidence/evd-rq1-development.md) is recorded with provisional labels and independent annotation pending. This does not establish visual perception reliability or formal RQ1 findings.

## Current status

**M1, the supervised single-UAV workflow, is accepted.** A synthetic report is ingested automatically, OpenClaw proposes a mission through ARGUS's narrow tools, the operator reviews, approves and dispatches it in the console, and one PX4/Gazebo SITL UAV flies it under the ROS 2 executor while every step is recorded in an exportable run. The owner's acceptance is recorded in [the M1-QA01 evidence](docs/evidence/m1-qa01.md).

**M2's tasks are merged, and its first perception and SLAM pipeline has been flown end to end once** ([#101], [the M2-QA01 evidence](docs/evidence/m2-qa01.md)). In one configured run started from Run setup, OpenClaw proposed a lawnmower survey of the generated `flood-dev-a` scene at 12 m. The operator approved and dispatched it, and one SITL UAV with the calibrated stereo/IMU rig flew it with no PX4 failsafe. The person detector, ORB-SLAM3, the observation journal and a non-admitted VLM stand-in ran alongside it, and every sighting reached the backend with its evidence; depth came from the recorded stereo bag after landing. A replay of the recording reproduced the same detections and depth.

The same run recorded the limits of the full stack on the 8 GB reference laptop (RTX 3050 4 GB, 8 GB WSL2):
- ORB-SLAM3 did not keep up live, and swap grew by 2.8 GB;
- ORB-SLAM3 started a new map about every 50 s, in the unloaded replay as well, so most sightings stayed unresolved;
- ORB-SLAM3's positions do not reproduce between runs;
- the simulator stalled briefly, and the recording failed its IMU-gap check, so its replay is diagnostic only.

No VLM is admitted, VINS-Fusion is not admitted as primary history, and neither SLAM pipeline closed a loop in these scenes. The M2 milestone index ([#79]) stays open until [#190] (M2-OPT: SLAM optional) and [#175] (the database-locked fix) close. One UAV only. The milestones after M2 follow the evidence-grounded study (see [Current research roadmap](#current-research-roadmap)); three-UAV operation, spatial-memory revisions and VLM fine-tuning moved to the Deferred milestone.

### Available since M1

| Capability |
|---|
| FastAPI health endpoint and OpenAPI |
| Separate operator, agent and executor credentials (hashed keys, scope checks, `whoami`) |
| Operator console: password sign-in, review with route sketch and evidence, approve/modify/defer/reject/dispatch, live flight supervision with abort, manual missions, runs and exports (light/dark, desktop/phone) |
| Versioned event metadata plus mission, execution and principal contracts |
| SQLite persistence with Alembic migrations; run recording (manifest, events, model exchanges, artifacts, export) |
| Mission proposals and manual missions with operator review (modify/defer/reopen/reject, immutable revisions, zone catalog caps), deterministic routes with live readiness |
| Operator approval bound to the revision and hash; dispatch that persists one execution; executor claim/events; expiry, explicit uncertainty and guarded reconciliation (tested with a controlled executor) |
| Real OpenClaw proposals from new reports: automatic batched analysis through narrow ARGUS tools, a locked-down OpenClaw agent, recorded model exchanges, non-executable failures |
| Automatic polling of a controlled synthetic report feed: allowlisted sources, watched zones, rolling time window, per-run deduplication, provenance and recorded rejections |
| UAV registry, executor telemetry summaries and a fleet board with explicit freshness, availability and one execution slot per UAV |
| ROS 2 executor flying authorized missions with one PX4 SITL UAV: local journal, approved-speed route following, local checks, operator abort, ground-link and restart recovery |
| Verified one-UAV PX4/Gazebo SITL smoke flight (developer tool, no mission authority), an optional flood scene for the demo zone, and a watchdog that restarts a stalled PX4 between flights ([#73]) |
| Docker development and one-UAV demo stack ([ADR 0024](docs/adr/0024-containerized-development-and-demo-stack.md)); container flight acceptance on Windows and Mac is still open ([#75]) |
| Python/frontend checks and lockfiles; architecture and dependency-ordered issue contracts |

### Added in M2 (one UAV)

| Capability | Issue | Evidence and limits |
|---|---|---|
| Calibrated stereo RGB + IMU rig on the x500 (`x500_stereo`: two 640 × 480 cameras at 20 Hz, 25 cm baseline, 200 Hz IMU), with vision cones on a GUI-only layer, 20 m long so they reach the ground at flight altitude | [#86], [#161] | Calibration passed on real renders and synchronization in a SITL flight ([M2-CAM01](docs/evidence/m2-cam01.md)); cone length in [SIM-CONE01](docs/evidence/sim-cone01.md). PX4 still flies on its own IMU. |
| Generated controlled flood scenes with people on roofs: two development layouts with paired variants (baseline, low texture, occluded, overcast) and one sealed evaluation layout, an evaluator-only answer key, and a per-scene minimum safe altitude that Missions enforces | [#83] | Static scenes; overcast replaces haze, which Gazebo Harmonic cannot render ([M2-FLD01](docs/evidence/m2-fld01.md)). People in the water are [#138]. |
| Resource sampler and machine inventory with every SITL run; GPU rendering in WSL2; the reference-laptop baseline | [#85] | A provisional baseline, not formal limits ([M2-RES01](docs/evidence/m2-res01.md)). |
| Observation and pose-history contracts with committed JSON Schemas | [#84] | The VLM contracts are provisional. |
| Pretrained RT-DETR person detection (`argus-detect`) on the left camera | [#87] | Development scenes only. At the owner's 0.10 threshold, recall 0.52 on owner-checked frames, weakest on people under 20 px; in the first live run, 67 of 68 boxes were not people ([M2-DET01](docs/evidence/m2-det01.md), [M2-OBS02](docs/evidence/m2-obs02.md)). |
| Common stereo depth (`argus-depth`), with matcher v2 (left-border padding, too-near ceiling guard) | [#88], [#147] | The live subscribers miss stereo pairs, so live runs take depth from the recorded stereo bag after landing ([M2-DPT01](docs/evidence/m2-dpt01.md), [M2-DPT02](docs/evidence/m2-dpt02.md)). |
| VLM screening harness and bounded asynchronous annotations: per-UAV queues, timeouts and late binding to sightings (`argus-vlm`); with the v2 settings, only first sightings with detector confidence ≥ 0.3 go to the VLM in flight, and after landing every first sighting without an in-flight description is described, highest confidence first, on its in-flight picture and labelled "after landing" in the API and in each mission page's Sightings list | [#93], [#94], [#162] | **No VLM is admitted**: every screened checkpoint failed. Gemma 4 E2B is a development sample for offline and replay use; live flights use a SmolVLM-256M stand-in. With #94's v1 settings most first sightings are skipped by the queue bound in flight; #162's catch-up is shown in controlled tests, a real-inference replay and the live run `combo-live-1`, where the catch-up did not finish (124 of 225 left as `run_ended`) and a PX4 failsafe ended the flight early, as limits of this laptop. "Never blocks SLAM and the simulator" is not met on this laptop ([M2-VLM01](docs/evidence/m2-vlm01.md), [M2-VLM02](docs/evidence/m2-vlm02.md), [M2-VLM03](docs/evidence/m2-vlm03.md)). The historical model-selection path ([#108]–[#110]) is Deferred; new-study qualification is [#196] (EVD-LOCAL) under ADR 0029. |
| ORB-SLAM3 stereo-inertial adapter: pinned headless build, corrected history, alignment versions, live pass marks, and recovery from camera/IMU input gaps | [#90], [#91], [#151] | The one SLAM configuration admitted for configured runs, and optional since [#190]: runs default to no SLAM. No loop closure in these scenes; positions differ between runs; in [#101] it did not keep up live and reset its map about every 50 s ([M3-ORB01](docs/evidence/m3-orb01.md), [M2-SLM01](docs/evidence/m2-slm01.md), [M2-SLM02](docs/evidence/m2-slm02.md)). |
| VINS-Fusion stereo-inertial + `loop_fusion` adapter on recorded inputs | [#99] | **Not admitted as primary history**: `loop_fusion` closed no loop, so no history was corrected on real data. It diverges after input gaps ([#156]). Evidence: [M2-VIN01](docs/evidence/m2-vin01.md). |
| SLAM comparison pilot: sealed true-path recordings and an estimator-neutral scorer; 24 replays of four recordings scored | [#100] | Developmental: no thresholds and no winner. Pipeline selection ([#111]) is Deferred, and the old formal scoring ([#122]) was superseded by the new study's [#202] (EVD-FORMAL) ([M2-EVL01](docs/evidence/m2-evl01.md)). |
| Raw stereo/IMU record, verify and replay | [#89] | Native live recordings and replays; in Docker, only the in-process replay consumer passed ([#136]). Evidence: [M5-REP01](docs/evidence/m5-rep01.md). |
| Immutable person observations with their image/depth evidence, calibration and capture-time pose, projected into the mission frame with alignment versions, explicit unresolved reasons and an airborne gate (`argus-admin observations`) | [#92] | Reprojection after history corrections and person association ([#102], [#103]) are Deferred. Evidence: [M2-OBS02](docs/evidence/m2-obs02.md). |
| Per-UAV observation journal with idempotent ground sync, depth joining later and link-cut recovery; the console's Sightings list (on each mission page since [#165]) | [#95] | The 60 s link cut was tested on a recording-based run; the 2 GB buffer limit by controlled checks only ([M2-SYN01](docs/evidence/m2-syn01.md)). |
| Run setup: reusable run profiles (save, import, export) with immutable run snapshots, prepared launch configuration, runtime verification that blocks mismatched starts, and the guided Run setup page | [#96], [#97], [#98] | ARGUS starts no process; the stack is launched by hand from the page's instructions. One UAV. The SLAM choice is No SLAM (the default since [#190]) or ORB-SLAM3 ([M2-CFG01](docs/evidence/m2-cfg01.md), [M2-CFG02](docs/evidence/m2-cfg02.md), [M2-UI01](docs/evidence/m2-ui01.md)). |
| Optional SLAM: "No SLAM" is a run profile choice and the default for new profiles. Such a run has no SLAM launch step or readiness line; its sightings are recorded and synchronized, live and after the flight, as unplaced with the reason `no_position_source`, and the executor's own PX4 local position decides only the airborne gate. The guide, preflight and launcher default to it | [#190] | Controlled checks; the live run by the guide is recorded in [M2-OPT01](docs/evidence/m2-opt01.md). No position is invented: PX4 capture poses for sightings are [#194]. |
| Survey patterns chosen by OpenClaw within the zone catalog's bounds: lawnmower, expanding square, perimeter sweep, sector search and corridor scan | [#126] | Five live OpenClaw-to-PX4 flights in `argus_flood` passed ([MIS-PAT01](docs/evidence/mis-pat01.md)). |
| Modify and manual missions choose any zone-permitted pattern and its settings; the backend recompiles the route as a new revision for approval, and refusals name the setting | [#163] | Controlled checks and one real dashboard session; a live flight of a modified mission is still open ([MIS-PAT02](docs/evidence/mis-pat02.md)). |
| An operator guide to run M2 in simulation: a preflight check that names the fix for each setup problem, and a launcher with one command per terminal (`simulation/scripts/m2_run.sh`) | [#164] | One live run by the guide flew with no PX4 failsafe and three of #91's four pass marks; the memory mark fails on this laptop ([DOC-M2RUN01](docs/evidence/doc-m2run01.md)). See [Run M2 in simulation](#run-m2-in-simulation). |
| Each mission's sightings on its mission page: those its drone captured between dispatch and landing (matched by UAV and capture time from the execution events), with picture, position, development-model description and the UAV's sync line; the home page keeps the run's sighting count and a link to the flying or latest mission | [#165] | Controlled checks and one real dashboard session on [#101]'s recorded run ([UI-SGT01](docs/evidence/ui-sgt01.md)). |
| Each mission page shows its drone's SLAM from dispatch to landing: tracking state and map session, a warning per map reset with the sightings it left unplaced, stale or no-SLAM-data states, placed versus unplaced sightings with reasons, and SLAM's aligned path on the route sketch (an unaligned session after a reset is a break) | [#167] | Online data from live sync only; display only. Controlled checks, one real dashboard session over [#101]'s recorded run, and the live run `combo-live-1` with the page open (10 resets, a real stale alert, placement equal to the sightings API). That flight ended in a PX4 failsafe and failed all four [#91] pass marks, which are limits of the reference laptop ([UI-SLM01](docs/evidence/ui-slm01.md)). |

### Planned through the issues

The milestones were re-planned for the evidence-grounded study on 2026-12-14 ([#206]). The [current research plan](planning/evidence-revision.md) lists every issue with its dependencies, and what happened to the previous plan's issues.

- **M2 (closing):** SLAM optional for configured runs and live sightings ([#190], M2-OPT) and the backend's "database is locked" fix ([#175]); M2 closes after both.
- **M3, evidence checking (offline RQ1–RQ2), index [#203]:** the enforced evidence checker ([#192], EVD-CHECK) and offline evaluation of ordinary OpenClaw, evidence-grounded ARGUS and a rule-based coordinator ([#193], EVD-OFF). The research contract ([#180]) and the evidence contracts ([#182], EVD-CON) are done; the RQ1 development pilot ([#183], EVD-RQ1) is merged, with its close-out pending.
- **M4, grounded interactive reconnaissance (one UAV, Mac and Windows), index [#204]:** capture positions from PX4 with no SLAM ([#194], EVD-NAV, first), the PX4 v1.18 upgrade against the lockstep stall failsafes ([#195]), local model qualification on Mac and Windows ([#196], EVD-LOCAL), the checkpointed interactive workflow for RQ3 ([#197], EVD-INT) and the no-SLAM pipeline in Docker ([#198], DEV-DOCKER03).
- **M5, pilot, freeze and formal evaluation, index [#205]:** one real approved report source ([#199], EVD-SRC), the development corpus, rubric and protocol with the owner's freeze ([#200], EVD-PILOT), then the formal RQ1–RQ3 evaluation and replication ([#202], EVD-FORMAL).
- **Milestone to be confirmed:** connecting saved VLM outputs to the evidence checker ([#201], EVD-VIS); real detector and VLM sightings in the dashboard without SLAM ([#207], EVD-DEMO).
- **Deferred (kept open, not scheduled):** the previous SLAM, multi-UAV and fine-tuning scope: spatial-memory revisions, association and one SLAM revision interface ([#102]–[#104]), VLM data, fine-tuning and selection ([#107]–[#110]), SLAM selection and conditional Kimera-VIO ([#111], [#112]), three UAVs, coordination, shared inference and recovery ([#113], [#114], [#116]–[#120]), the Docker long-replay loss ([#136]), people in the water ([#138]) and VINS-Fusion divergence after input gaps ([#156]).
- **Superseded and closed:** memory-driven proposals and observation display ([#105], [#106]) by [#197]; the real-source connector ([#115]) by [#199]; the protocol, scoring, profiles and trials ([#121]–[#124]) by [#200] and [#202]; the VLM worker beside the live stack ([#153]) by [#196]; the M2 pipeline in Docker ([#160]) by [#198]; the old M3–M5 indexes ([#80]–[#82]) by [#203]–[#205].
- **Outside the milestones:** container flight acceptance on Windows and Mac ([#75]); a console design pass ([#70]); chat-style AI mission revision (an idea after M1, not yet an issue).

The dashboard's backend connection status does not indicate UAV flight readiness. Dispatch only queues a command; nothing flies until the UAV's ROS 2 executor claims it and passes its own local checks.

## First implementation target — M1 (accepted)

Automatically ingest a synthetic disaster report → obtain a real OpenClaw mission proposal → obtain authenticated human approval → validate and dispatch → execute a route with one Gazebo/PX4 SITL UAV → display telemetry and preserve an inspectable run.

Acceptance includes landing, rejection preventing dispatch, and duplicate delivery not creating another execution. SLAM, person detection, spatial memory, three-UAV operation and study trials were planned for later milestones. VLM image reasoning and fine-tuning/evaluation were required by the historical M2–M5 plan; ADR 0029 supersedes mandatory training for the new study. M1 requires no image-training-dataset preprocessing or model training.

M2 then added calibrated stereo/IMU sensing, person detection and depth, two SLAM adapters, immutable observations, their synchronization and Run setup for one UAV (see [Current status](#current-status)). The evidence-grounded study continues in M3–M5 (see [Current research roadmap](#current-research-roadmap)); spatial-memory revisions, VLM fine-tuning and three UAVs moved to the Deferred milestone.

## Architecture

One monorepo contains a FastAPI application organized by vertical slices, a React dashboard and a ROS 2 runtime per UAV (one UAV so far: the executor with its observation journal, and the SLAM adapters). The backend capabilities are **Reports, Missions, Fleet, Spatial Memory and Runs**. Use cases stay with their request validation, orchestration, storage operations and tests.

OpenClaw proposes objectives through narrowly permitted tools. Missions owns authorization and dispatch. PX4 owns flight control/failsafes. In the existing M2 workflow, SLAM output supplies observation/memory poses when a run selects it, while PX4 owns flight localization; a run with no SLAM ([#190], the default) records its sightings unplaced. The no-SLAM capture/site path with PX4 capture poses ([#194], EVD-NAV) needs separate implementation and qualification.

Immutable person observations retain their image/depth evidence, calibration and capture-time pose references. Historical pose corrections create versioned revised locations and tentative associations. Evaluator ground truth remains outside online decisions. Since M2, observations are stored this way for one UAV ([#92]), SLAM history corrections reach the backend ([#91], [#95]), and estimates are superseded, never overwritten, when an alignment becomes available; reprojecting dependent observations after pose corrections ([#102]) and tentative associations ([#103]) are Deferred.

See [the approved architecture and full diagram](docs/architecture.md), [interfaces](docs/interfaces.md), [spatial-memory contract](docs/spatial-memory.md) and [SLAM interface](docs/slam-interface.md). The [ADRs](docs/adr/README.md) record the decisions and their tradeoffs; the [recovered interview](docs/decisions/grilling-record.md) maps all 42 questions and open validation gates. Project terms are defined in [GLOSSARY.md](GLOSSARY.md).

## Layout

```text
apps/backend/              FastAPI composition and feature/use-case slices
apps/dashboard/            React/TypeScript/Vite operator console
packages/contracts/        Small versioned shared Python/JSON contracts and their JSON Schemas
packages/detection/        Pretrained person detector (M2-DET01); model is an optional extra
packages/depth/            Common stereo-depth procedure (M2-DPT01/DPT02): camera-frame person points
packages/vlm/              VLM screening and bounded annotations (M2-VLM01/VLM02/VLM03); no admitted model
config/                    OpenClaw setup, report monitors, zones, pinned detection/depth/SLAM/VLM configs
runtime/ros2_ws/src/       Executor and observation journal, SLAM adapters and messages, bringup;
                           argus_perception and argus_slam_adapters are directory contracts only
simulation/                SITL scripts, worlds, the stereo rig and its model, generated flood scenes
experiments/               Raw record/replay, SLAM builds, pipeline checks and developmental scoring
docker/                    Container images and helpers (ADR 0024)
dependencies/              Simulator dependency pins
fixtures/                  Controlled report, zone and contract examples
planning/                  Original plan, approved ADR amendment and live issue links
docs/                      Architecture, ADRs, evidence, recovered interview and study scope
data/                      Ignored generated runs, recordings, scenes and databases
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
establish container behavior. The containers cover the M1 stack and the offline raw
replay; the M2 perception and SLAM pipeline in Docker is planned in [#160].

## Local setup

The following native setup remains supported as the verified WSL2 baseline.

Use Python **3.12**, [uv](https://docs.astral.sh/uv/), and Node **24** with npm. The dependency lockfiles are committed. Run from the repository root:

```bash
uv sync --frozen --all-packages
npm --prefix apps/dashboard ci
```

The person detector and the VLM need the optional model extra (torch and Transformers), which a plain sync removes again: `uv sync --frozen --all-packages --extra model`. Their weights stay outside Git; see [development commands](docs/development.md#person-detection-m2-det01-manual).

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

## Run M2 in simulation

This runs the M2 pipeline on one machine:
- a configured run set up and started in the dashboard: flood scene `flood-dev-a`, uav-1 with the stereo camera rig, and no SLAM (the default since [#190]);
- a synthetic report, then a real OpenClaw proposal over the scene's own zone (a lawnmower at 12 m, the zone's minimum safe altitude);
- operator approval and dispatch in the dashboard;
- the person detector, stereo depth and the VLM stand-in, feeding sightings through the executor's journal.

With no SLAM, every sighting is recorded and synchronized with its evidence but **unplaced**, with the reason `no_position_source`: no position is invented. The executor journals PX4's local position, which decides only which captures were taken airborne. ORB-SLAM3 is optional; see [With ORB-SLAM3 (optional)](#with-orb-slam3-optional).

It follows the configuration of the first M2 pipeline check ([M2-QA01](docs/evidence/m2-qa01.md)), without ORB-SLAM3. It needs everything the M1 demo needs, plus an NVIDIA GPU visible to WSL2. The reference machine is an 8 GB laptop with a 4 GB RTX 3050, so the run needs the machine to itself. Run every command from the repository root.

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

5. **ORB-SLAM3** (optional: only for a run with ORB-SLAM3) and the ARGUS adapter, under `~/argus-deps/orbslam3`. This takes about 8 minutes; one compile job needs up to 3.5 GB, so use `JOBS=2` on an 8 GB machine if memory runs short. Rebuild after every pull that changes `experiments/slam/orbslam3` or `runtime/ros2_ws/src/argus_slam`:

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
   - the installed executor against this checkout's source;
   - that the scene names the Harmonic render plugin and matches its config;
   - the model extra, the people models and both sets of weights;
   - with `--slam orbslam3` only, the ORB-SLAM3 build and adapter (without it the line reads `skip  orb-slam3`);
   - the simulator builds;
   - that the OpenClaw gateway answers;
   - that ports 8000 and 5173 are free;
   - that no other heavy job is running and the heavy-job lock is free;
   - that there is enough free disk space.

### Each session: one terminal per part

Give each session a new name (here `m2-1`). Everything is recorded under the git-ignored `data/runs/m2-1/`, and the raw recording under `data/replay/m2-1/`. Raw recordings are working data ([ADR 0027](docs/adr/0027-replay-first-controlled-experiments.md)): delete the recording's bag and the stack's bag once the run's numbers are recorded and no open work needs them.

| Terminal | Command | Wait for |
|---|---|---|
| 1. OpenClaw | `openclaw --profile argus gateway --port 18789` | `[gateway] ready` |
| 2. Backend + dashboard (the launcher) | `bash simulation/scripts/m2_run.sh up m2-1` | `M2 session m2-1 is up` and the next steps |
| 3. Simulator + executor | `bash simulation/scripts/m2_run.sh stack m2-1` | `stack ready: uav-1 fresh` (about a minute) |
| 4. ORB-SLAM3 (optional) | only in a session with ORB-SLAM3: see [below](#with-orb-slam3-optional) | |
| 5. Perception | `bash simulation/scripts/m2_run.sh perception m2-1` | `>>> NOW: review the proposal in the dashboard` |
| 6. Report | `bash simulation/scripts/m2_run.sh report m2-1` | `report emitted for flood-dev-a` |

**Terminal 2, the launcher.** It runs the preflight, then holds the machine's heavy-job lock (`~/.local/share/argus-watch/heavy.lock`) for the session. It then starts:
- a backend on port 8000 with its own database and keys under `data/runs/m2-1/backend/`, OpenClaw's agent and uav-1 registered;
- the scene's zone `flood-dev-a`, added to the reviewed zone catalog;
- a report monitor `m2-flood-dev-a` watching that zone, with its own feed;
- the operator login `operator` / `operator` (set `ARGUS_CONSOLE_PASSWORD` to change it);
- the dashboard on port 5173.

It prints the next steps and keeps running; Ctrl-C stops both. `--scene flood-dev-b/baseline` (or another generated development scene and variant) selects another scene.

**Terminal 3** runs the launch command the dashboard shows under **Launch by hand**. The script fills in `<R>` and the executor token, and keeps the token hidden. It also starts the executor's observation journal, which follows the detector, depth and VLM folders and journals PX4's local position for the airborne gate. It also writes the vehicle timeline that the recorder and the pass marks read.

**Terminal 5** waits for the configured run to start. Then it loads the VLM stand-in, starts the detector, and starts a raw recording with the evaluator-only true path. After landing it:
- stops the detector and the VLM;
- computes depth from the recording's stereo bag;
- waits until the journal is synchronized;
- reads the run back and prints [#91's pass marks](docs/evidence/m2-slm01.md) that do not concern ORB-SLAM3: the flight without a PX4 failsafe, the real-time factor and memory.

Terminal 6 appends a synthetic report to the monitor's feed. Pass another text as the last argument.

### In the dashboard (http://127.0.0.1:5173)

1. Sign in as `operator` / `operator` and open **Run setup**.
2. Click **New profile** and choose:
   - UAV `uav-1`;
   - flood scene `flood-dev-a`, variant `baseline`;
   - report source `m2-flood-dev-a`;
   - SLAM configuration **No SLAM** (already selected).

   Click **Save profile**, then **Prepare launch**.
3. Start terminal 3. The command it prints matches **Launch by hand**. Wait until **Readiness** shows **Ready to start** (there is no SLAM line), then click **Start run**.
4. Start terminal 5, wait for its `>>> NOW` line, then start terminal 6. The OpenClaw tile shows the analysis, which should end in a proposed mission about 30 s later.
5. Open the mission and check the route: zone `flood-dev-a`, a lawnmower at 12 m. Click **Approve** (and confirm), then **Dispatch**. The drone arms, flies the zone for about 7 minutes and lands.
6. When terminal 5 prints `>>> DONE`, look at **Sightings**: each says `Position unresolved: no position source`. Then click **End run**. Stop terminal 3, then terminal 2, with Ctrl-C.

**The Gazebo 3D view is optional and adds load.** On the 8 GB reference laptop, the owner's run with it open ended in a PX4 failsafe (`m2-demo-3`, 2026-12-11), and all four of #91's pass marks failed. Fly without it. To look anyway, `bash simulation/scripts/m2_run.sh view m2-1` prints this warning and asks before it opens the view. Close the view before **Dispatch**.

Even without the 3D view, the full M2 pipeline with ORB-SLAM3 is at the edge of the reference laptop. The guide's own live runs with ORB-SLAM3 are recorded in [DOC-M2RUN01](docs/evidence/doc-m2run01.md), and its run with no SLAM in [M2-OPT01](docs/evidence/m2-opt01.md):
- the first, `m2run01-live-1`, completed its flight but with a PX4 failsafe (offboard signal lost);
- the re-fly `m2run01-live-3` flew with no failsafe and passed three of #91's four pass marks. The memory mark failed (swap grew by 2.0 GB), and the recording failed its IMU-gap check on a 1.96 s simulator stall. 641 of 2,328 sightings were placed.

If OpenClaw's analysis fails with a tool-check timeout under this load, no mission is proposed and nothing flies. Run `uv run --frozen argus-admin openclaw check-tools` until it passes, then start a new session.

### With ORB-SLAM3 (optional)

ORB-SLAM3 places sightings in the mission frame, but it is optional and on the reference laptop it did not keep up live ([M2-QA01](docs/evidence/m2-qa01.md)). Build it first (one-time step 5), then:
- start the session with `bash simulation/scripts/m2_run.sh up m2-1 --slam orbslam3`, which also checks the ORB-SLAM3 build;
- in **Run setup**, choose SLAM configuration `orbslam3-stereo-inertial-v1`;
- after terminal 3, start **terminal 4**, `bash simulation/scripts/m2_run.sh slam m2-1`, and wait for `live: waiting for …`. The readiness checklist then has a `uav-1: SLAM adapter` line.

The journal then follows the ORB-SLAM3 folder too, terminal 5 stops ORB-SLAM3 after landing, and it prints all four of #91's pass marks. In a session without `--slam orbslam3`, `m2_run.sh slam` refuses to start.

## Checks

```bash
bash scripts/check
```

This runs Ruff formatting/lint, pytest, issue-plan validation and decision sync, then the dashboard's generated-API check, lint, TypeScript/format checks, tests and build. GitHub Actions runs the same foundation checks without model credentials, ROS or a GPU. No passing foundation check constitutes real flight, model, perception or SLAM acceptance; the evidence records under `docs/evidence/` say what was actually run.

See [development commands and verification limits](docs/development.md). The manual one-UAV SITL smoke test and its verified pins are in [the M1-SIM01 evidence](docs/evidence/m1-sim01.md).

## Simulation baseline

The accepted native baseline uses Ubuntu 24.04 in WSL2, ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0 SITL, Micro-XRCE-DDS-Agent v2.4.3 and matching pinned `px4_msgs`. `ros_gz_bridge` handles the stereo cameras, the rig's IMU and the clock. Container verification has separate platform evidence; neither baseline establishes fleet behavior.

The accepted M1 simulation evidence records one-UAV route execution and working dependency revisions. The stereo rig has its own calibration and synchronization evidence ([M2-CAM01](docs/evidence/m2-cam01.md)), the 8 GB reference laptop its resource baseline ([M2-RES01](docs/evidence/m2-res01.md)), and the ORB-SLAM3 and VINS-Fusion builds their own pins (`experiments/slam/*/pins.json`). Three-UAV resource use had a separate acceptance gate in the previous M4, now Deferred ([#120]). See [dependency pins and outstanding checks](dependencies/README.md).

## Active backlog

M1 has accepted integration evidence. Every M2 task ([#83]–[#101]) is merged and closed; the M2 index ([#79]) stays open until [#190] (M2-OPT) and [#175] close. The active work is M3–M5 of the evidence-grounded study, re-planned with the owner on 2026-12-14 ([#206]): see [Planned through the issues](#planned-through-the-issues) and the [current research plan](planning/evidence-revision.md). The earlier owner-approved [RRL-grounded revision](docs/decisions/slam-plan-revision.md) published the previous M2–M5 backlog, and [the historical index](planning/issue-index.md) records that publication. Each future runtime task still requires explicit issue-specific owner approval; publication starts no workers.

## Issue workflow

Use the milestone index issues and [published issue links](planning/README.md). Each task has a planning ID, scope/non-goals, acceptance criteria, verification, explicit blockers and an expandable `ticket-spec/v1` JSON contract. Priorities and areas are labels; native dependency/sub-issue links supplement the readable index where supported.

The [M1 supervised single-UAV index](https://github.com/Pandannnnn/ARGUS/issues/2) links accepted work, and the [M2 index][#79] links the merged sensing, perception, SLAM and Run setup tasks. The current indexes are [#203] (M3), [#204] (M4) and [#205] (M5); they superseded the previous plan's M3–M5 indexes ([#80]–[#82]). Use the [current research plan](planning/evidence-revision.md) and re-read the selected live contract before implementation; the [published implementation index](planning/issue-index.md) retains old issue identities.

A PR that changes something this README describes updates the README in the same PR, so the README is current when it merges (owner rule, 2026-12-11, [#169]). A PR that changes or adds an architecture-level decision (anything that changes or refines an ADR, `docs/architecture.md` or `docs/slam-interface.md`) updates or adds the ADR in the same PR, with the owner's approval recorded (owner rule, 2026-12-11; [#170] reconciles the existing ADRs with M2). Every PR gets a posted review before merge, a stacked PR is retargeted to `main` once its base merges, and after merge the issue gets an evidence comment and ticked acceptance boxes; [CONTRIBUTING.md](CONTRIBUTING.md) has the details (owner rule, 2026-12-14, [#187]).

The GitHub issue is the current work contract. `planning/issues.json` preserves the original publication specification; [decision-amendment.json](planning/decision-amendment.json) records the approved ADR supplement and scope clarifications. The current research layer is [evidence-revision.md](planning/evidence-revision.md); [slam-revision.json](planning/slam-revision.json) is the historical published SLAM plan; older snapshots never automatically overwrite later human edits. Select a bounded issue scope before implementation. Publishing issues or setting planning labels does not launch coding agents or authorize automatic merges.

## Current research roadmap

The owner approved this milestone layout on 2026-12-14 ([#206]); the [current research plan](planning/evidence-revision.md) has each milestone's issues and dependencies.

- **M0 (done):** repository foundation, documentation, tooling and issues.
- **M1 (accepted):** real OpenClaw → approval → one real SITL UAV workflow.
- **M2 (history; tasks merged; pipeline flown once in [#101]; index [#79] open):** calibrated stereo/IMU, early raw replay, ORB-SLAM3 stereo-inertial and VINS-Fusion with loop_fusion, paired localization (old RQ1) pilots, plus one-UAV pretrained perception/depth/storage/sync/setup. No VLM was admitted and VINS-Fusion was not admitted as primary history; see [Current status](#current-status). SLAM becomes optional with [#190] (M2-OPT); M2 closes after it and [#175].
- **M3, evidence checking (offline RQ1–RQ2), index [#203]:** evidence records, the enforced checker and offline comparison of ordinary OpenClaw, evidence-grounded ARGUS and a rule-based coordinator.
- **M4, grounded interactive reconnaissance (one UAV, Mac and Windows), index [#204]:** PX4-based capture positions with no SLAM, local model qualification on both platforms, the checkpointed interactive workflow (RQ3), reliable SITL flights and the no-SLAM container stack.
- **M5, pilot, freeze and formal evaluation, index [#205]:** the development pilot and corpus with a real report source, the owner's protocol freeze, then formal RQ1–RQ3 evaluation on the primary platform profile with a replication on the other.
- **Deferred:** the previous SLAM, multi-UAV and fine-tuning scope, kept open for possible future work and not scheduled.

Each issue needs its own grill and explicit owner approval before implementation; milestone placement starts no work.

### Historical milestone roadmap (before 2026-12-14)

The previous SLAM-study plan scheduled these; their issues are now in Deferred or closed as superseded (see [Planned through the issues](#planned-through-the-issues)).

- **Previous M3:** common spatial-memory/association revisions, cached-evidence RQ2 replay, memory-driven survey/revisits, VLM fine-tuning/qualification and conditional Kimera admission.
- **Previous M4:** measured shared-compute capacity, three-UAV frames/coordination, shared inference and interruption/restart recovery.
- **Previous M5:** frozen hardware/perception/memory/agent/operator policies, full scoring and repeated paired replay/interactive trials with traceable results.

M1 alone is the initial solo AI-assisted implementation target. Later dates and trial counts remain unset. Completing M5 requires actual comparison evidence; thesis writing, defense and physical UAV validation remain separate. See [the experiment plan](docs/experiment-plan.md).

The [approved Run setup revision](docs/decisions/run-setup-plan-revision.md) adds dashboard configuration starting in M2, with M1 unchanged. M2 built its single-UAV part ([#96], [#97], [#98]): operators select report filters, the SLAM (no SLAM by default since [#190], or ORB-SLAM3, the only admitted configuration), the UAV and the scenario; save, import and export profiles; prepare the launch configuration; launch the runtime by hand; and verify it before starting a recorded run. The previous plan's later steps changed on 2026-12-14: admitted-method selection ([#111]) and validated fleet/source choices ([#119]) are Deferred, and locked experiment profiles ([#123]) were superseded by [#200] (EVD-PILOT). Mission limits stay in mission proposal/review.

## License

ARGUS is licensed under the [MIT License](LICENSE), "Copyright (c) 2026 Pandannnnn", except three folders of SLAM-derived code, which are GPL-3.0 and hold the GPL-3.0 text in their own `LICENSE` ([ADR 0030](docs/adr/0030-repository-licensing.md), [#178]):

| Path | License | Why |
|---|---|---|
| `experiments/slam/orbslam3/patches/` | GPL-3.0-or-later | Patches to ORB-SLAM3 ([#90], [#91]) |
| `experiments/slam/orbslam3/ros2_ws/src/argus_orbslam3_probe/` | GPL-3.0-or-later | The ARGUS ORB-SLAM3 node: it includes ORB-SLAM3's headers and links `libORB_SLAM3.so` |
| `experiments/slam/vins_fusion/patches/` | GPL-3.0-only | Patches to the VINS-Fusion ROS 2 port ([#99]) |

[NOTICE](NOTICE) lists these paths with their reasons, and why the SLAM-related code outside them stays MIT. The SLAM adapters (`runtime/ros2_ws/src/argus_slam`) read the estimators' ROS 2 topics as separate processes and stay MIT. Contributions take the license of the path they change ([CONTRIBUTING](CONTRIBUTING.md)). No third-party datasets, model weights or simulation assets are included in this repository: detector and VLM weights, upstream SLAM sources and Gazebo Fuel scene assets are fetched locally from their pins, stay outside Git and keep their own licenses.

For historical context see [the approved SLAM revision](docs/decisions/slam-plan-revision.md), [adapter contract](docs/slam-interface.md) and [source assessment](docs/research/slam-selection.md). Data provenance and empirical model qualification remain required; mandatory fine-tuning is superseded for the new study by ADR 0029.

Before implementing an issue, follow [grill-first planning and owner approval](docs/workflows/grill.md). GitHub Actions checks code and contracts; it does not conduct an interview or establish human approval.

The historical SLAM comparison targeted two admitted pipelines; this is a starting scope, not a permanent limit. So far only ORB-SLAM3 is admitted for configured runs; VINS-Fusion is not admitted as primary history ([M2-VIN01](docs/evidence/m2-vin01.md)). Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. Kimera-VIO with LCD/RPGO is a conditional third task, now Deferred ([#112]); no required task depends on it and selection is not admission.

[#70]: https://github.com/Pandannnnn/ARGUS/issues/70
[#73]: https://github.com/Pandannnnn/ARGUS/issues/73
[#75]: https://github.com/Pandannnnn/ARGUS/issues/75
[#79]: https://github.com/Pandannnnn/ARGUS/issues/79
[#80]: https://github.com/Pandannnnn/ARGUS/issues/80
[#82]: https://github.com/Pandannnnn/ARGUS/issues/82
[#83]: https://github.com/Pandannnnn/ARGUS/issues/83
[#84]: https://github.com/Pandannnnn/ARGUS/issues/84
[#85]: https://github.com/Pandannnnn/ARGUS/issues/85
[#86]: https://github.com/Pandannnnn/ARGUS/issues/86
[#87]: https://github.com/Pandannnnn/ARGUS/issues/87
[#88]: https://github.com/Pandannnnn/ARGUS/issues/88
[#89]: https://github.com/Pandannnnn/ARGUS/issues/89
[#90]: https://github.com/Pandannnnn/ARGUS/issues/90
[#91]: https://github.com/Pandannnnn/ARGUS/issues/91
[#92]: https://github.com/Pandannnnn/ARGUS/issues/92
[#93]: https://github.com/Pandannnnn/ARGUS/issues/93
[#94]: https://github.com/Pandannnnn/ARGUS/issues/94
[#95]: https://github.com/Pandannnnn/ARGUS/issues/95
[#96]: https://github.com/Pandannnnn/ARGUS/issues/96
[#97]: https://github.com/Pandannnnn/ARGUS/issues/97
[#98]: https://github.com/Pandannnnn/ARGUS/issues/98
[#99]: https://github.com/Pandannnnn/ARGUS/issues/99
[#100]: https://github.com/Pandannnnn/ARGUS/issues/100
[#101]: https://github.com/Pandannnnn/ARGUS/issues/101
[#102]: https://github.com/Pandannnnn/ARGUS/issues/102
[#103]: https://github.com/Pandannnnn/ARGUS/issues/103
[#104]: https://github.com/Pandannnnn/ARGUS/issues/104
[#105]: https://github.com/Pandannnnn/ARGUS/issues/105
[#106]: https://github.com/Pandannnnn/ARGUS/issues/106
[#107]: https://github.com/Pandannnnn/ARGUS/issues/107
[#108]: https://github.com/Pandannnnn/ARGUS/issues/108
[#110]: https://github.com/Pandannnnn/ARGUS/issues/110
[#111]: https://github.com/Pandannnnn/ARGUS/issues/111
[#112]: https://github.com/Pandannnnn/ARGUS/issues/112
[#113]: https://github.com/Pandannnnn/ARGUS/issues/113
[#114]: https://github.com/Pandannnnn/ARGUS/issues/114
[#115]: https://github.com/Pandannnnn/ARGUS/issues/115
[#116]: https://github.com/Pandannnnn/ARGUS/issues/116
[#119]: https://github.com/Pandannnnn/ARGUS/issues/119
[#120]: https://github.com/Pandannnnn/ARGUS/issues/120
[#121]: https://github.com/Pandannnnn/ARGUS/issues/121
[#122]: https://github.com/Pandannnnn/ARGUS/issues/122
[#123]: https://github.com/Pandannnnn/ARGUS/issues/123
[#124]: https://github.com/Pandannnnn/ARGUS/issues/124
[#126]: https://github.com/Pandannnnn/ARGUS/issues/126
[#136]: https://github.com/Pandannnnn/ARGUS/issues/136
[#138]: https://github.com/Pandannnnn/ARGUS/issues/138
[#147]: https://github.com/Pandannnnn/ARGUS/issues/147
[#151]: https://github.com/Pandannnnn/ARGUS/issues/151
[#153]: https://github.com/Pandannnnn/ARGUS/issues/153
[#156]: https://github.com/Pandannnnn/ARGUS/issues/156
[#160]: https://github.com/Pandannnnn/ARGUS/issues/160
[#161]: https://github.com/Pandannnnn/ARGUS/issues/161
[#162]: https://github.com/Pandannnnn/ARGUS/issues/162
[#163]: https://github.com/Pandannnnn/ARGUS/issues/163
[#164]: https://github.com/Pandannnnn/ARGUS/issues/164
[#165]: https://github.com/Pandannnnn/ARGUS/issues/165
[#167]: https://github.com/Pandannnnn/ARGUS/issues/167
[#169]: https://github.com/Pandannnnn/ARGUS/issues/169
[#170]: https://github.com/Pandannnnn/ARGUS/issues/170
[#175]: https://github.com/Pandannnnn/ARGUS/issues/175
[#178]: https://github.com/Pandannnnn/ARGUS/issues/178
[#180]: https://github.com/Pandannnnn/ARGUS/issues/180
[#182]: https://github.com/Pandannnnn/ARGUS/issues/182
[#183]: https://github.com/Pandannnnn/ARGUS/issues/183
[#187]: https://github.com/Pandannnnn/ARGUS/issues/187
[#190]: https://github.com/Pandannnnn/ARGUS/issues/190
[#192]: https://github.com/Pandannnnn/ARGUS/issues/192
[#193]: https://github.com/Pandannnnn/ARGUS/issues/193
[#194]: https://github.com/Pandannnnn/ARGUS/issues/194
[#195]: https://github.com/Pandannnnn/ARGUS/issues/195
[#196]: https://github.com/Pandannnnn/ARGUS/issues/196
[#197]: https://github.com/Pandannnnn/ARGUS/issues/197
[#198]: https://github.com/Pandannnnn/ARGUS/issues/198
[#199]: https://github.com/Pandannnnn/ARGUS/issues/199
[#200]: https://github.com/Pandannnnn/ARGUS/issues/200
[#201]: https://github.com/Pandannnnn/ARGUS/issues/201
[#207]: https://github.com/Pandannnnn/ARGUS/issues/207
[#202]: https://github.com/Pandannnnn/ARGUS/issues/202
[#203]: https://github.com/Pandannnnn/ARGUS/issues/203
[#204]: https://github.com/Pandannnnn/ARGUS/issues/204
[#205]: https://github.com/Pandannnnn/ARGUS/issues/205
[#206]: https://github.com/Pandannnnn/ARGUS/issues/206
