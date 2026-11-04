# ARGUS — Approved architecture

Status: approved by the project owner on 2026-11-03. Repository setup and DAGDAG-style issue publication are authorized. See README.md for implemented versus planned capabilities.

Decision rationale is recorded in [ADRs 0001–0022](adr/README.md), with a [42-question interview map](decisions/grilling-record.md) and [project glossary](../GLOSSARY.md). These retrospective records preserve the approved direction and open evidence gates. **M1 alone is the initial implementation**; M2–M5 are later work and VLM integration and fine-tuning/evaluation are required in M2–M5.

ARGUS will be a local, human-supervised reconnaissance application in one monorepo: a feature-organized FastAPI backend, a React dashboard, OpenClaw integration, and a ROS 2 runtime for each simulated UAV. PX4 owns flight control and failsafes. The backend owns mission authorization. The spatial-memory module owns observation projection, revisions, and tentative person associations.

The [owner-approved Run setup supplement](decisions/run-setup-plan-revision.md), recorded in [ADR 0023](adr/0023-run-configuration-and-mission-authority.md), adds later M2–M5 configuration requirements. M1 development and its task contracts remain unchanged. These later controls are planned, not implemented.

The first implementation milestone is one complete supervised mission through real OpenClaw and one real Gazebo/PX4 SITL UAV. The eventual thesis system still requires three concurrent UAVs, approved-source monitoring, interruption recovery, person detection, spatial-memory revision, and initially two SLAM comparison candidates. Those capabilities remain in the roadmap.

**1. Architecture and scope**

Vertical Slice Architecture applies to application behavior. Each use case keeps its request validation, orchestration, persistence operations, and tests together. Five capability modules organize related slices: Reports, Missions, Fleet, Spatial Memory, and Runs. Within Missions, proposal, review, approval, and dispatch share one authoritative mission model and authorization policy.

This is one backend deployment. Feature modules call small explicit interfaces; they do not each become a network service. Shared contracts exist because the backend and UAV runtimes genuinely exchange data. Infrastructure contains concrete database, authentication, configuration, and scheduling support. Avoid a generic command bus, plugin framework, or generic repository hierarchy unless an implemented requirement warrants it.

OpenClaw, each UAV runtime, PX4 SITL instances, and Gazebo run in their appropriate processes. Their process separation supports their execution requirements and the modeled communication interruption. A separate runtime per UAV is logical vehicle-local execution, even when every process runs on the same development machine. This does not claim physical companion-computer deployment.

| Decision | Agreed direction |
|---|---|
| Repository | One ARGUS monorepo |
| Backend | Python 3.12 / FastAPI; one application process initially |
| Dashboard | React / TypeScript / Vite; local single operator |
| Persistence | Backend-owned SQLite; independent SQLite execution/buffer storage per UAV |
| Agent | OpenClaw with the documented Codex/ChatGPT provider authentication route initially |
| Simulation candidate | Ubuntu 24.04 / WSL2, ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0 SITL |
| PX4 connection | Micro-XRCE-DDS-Agent v2.4.3 and matching pinned PX4 message definitions |
| Gazebo connection | ros_gz_bridge for supported sensor messages and simulation clock |
| Flight localization | One fixed PX4 localization configuration across SLAM comparisons |
| SLAM sensing | Fixed stereo RGB + IMU configuration, identical across UAVs and comparisons |
| SLAM organization | Independent SLAM per UAV, connected to a shared mission frame |
| Initial SLAM candidates | RTAB-Map first; ORB-SLAM3 second, subject to adapter feasibility |
| Person perception | Pretrained RGB detector; one common stereo-depth/projection procedure |
| Initial environment | Static flooded outdoor scene; stationary persons on roofs/raised dry surfaces; daylight |
| Initial communications | REST and low-rate polling for application traffic; ROS 2 in UAV runtimes |
| Model training | None in M1; required VLM fine-tuning/evaluation in M3; final artifact selected by qualification |

The ROS/Gazebo pairing is supported by the [Gazebo compatibility table](https://gazebosim.org/docs/latest/ros_installation/). The [versioned PX4 DDS guide](https://docs.px4.io/v1.17/en/middleware/uxrce_dds) lists Jazzy with Agent v2.4.3. PX4's stable and development ROS guides differ in their recommended OS/ROS defaults, so the complete combination is an integration candidate until the one-UAV smoke test passes. Record actual working tags/commits and package versions rather than tracking moving branches. See the [PX4 release](https://github.com/PX4/PX4-Autopilot/releases/tag/v1.17.0) and [WSL2 guidance](https://docs.px4.io/main/en/dev_setup/dev_env_windows_wsl).

Run directly inside the Linux filesystem in WSL2 initially. Three-UAV performance, graphical rendering, and camera throughput remain unbenchmarked. The stereo-equipped UAV model will require its own sensor configuration and calibration work; do not assume the base vehicle already supplies the agreed stereo rig.

For the first milestone, implement automatic polling of a synthetic report feed, a known search zone, structured mission proposals, operator review, validation, persistent dispatch, one UAV executor, telemetry, a minimal dashboard, and run recording. No SLAM, person detector, VLM image reasoning, image annotation, training-dataset preprocessing, or formal study conclusions are required for that milestone.

**2. Proposed monorepo structure**

The tree describes the target organization. Future modules should initially contain their contracts/README or a clear planned status; their presence must not imply implementation.

```text
ARGUS/
├── README.md
├── .gitignore
├── .env.example
├── .github/
│   ├── workflows/ci.yml
│   └── ISSUE_TEMPLATE/
├── docs/
│   ├── architecture.md
│   ├── development.md
│   ├── interfaces.md
│   ├── spatial-memory.md
│   ├── experiment-plan.md
│   ├── adr/                        # decision rationale and validation caveats
│   └── decisions/                  # recovered interview and historical summary
├── apps/
│   ├── backend/
│   │   ├── pyproject.toml
│   │   ├── migrations/
│   │   ├── src/argus_backend/
│   │   │   ├── app.py                 # composition and lifecycle
│   │   │   ├── features/
│   │   │   │   ├── reports/
│   │   │   │   │   ├── monitor.py
│   │   │   │   │   ├── ingest.py
│   │   │   │   │   ├── query.py
│   │   │   │   │   ├── models.py
│   │   │   │   │   └── tests/
│   │   │   │   ├── missions/
│   │   │   │   │   ├── propose.py
│   │   │   │   │   ├── create_manual.py
│   │   │   │   │   ├── review.py
│   │   │   │   │   ├── approve.py
│   │   │   │   │   ├── dispatch.py
│   │   │   │   │   ├── domain.py       # versions, authorization, lifecycle
│   │   │   │   │   ├── repository.py
│   │   │   │   │   └── tests/
│   │   │   │   ├── fleet/
│   │   │   │   │   ├── register.py
│   │   │   │   │   ├── telemetry.py
│   │   │   │   │   ├── execution_status.py
│   │   │   │   │   └── tests/
│   │   │   │   ├── spatial_memory/    # later milestone
│   │   │   │   │   ├── ingest.py
│   │   │   │   │   ├── project.py
│   │   │   │   │   ├── revise.py
│   │   │   │   │   ├── associate.py
│   │   │   │   │   ├── query.py
│   │   │   │   │   └── tests/
│   │   │   │   └── runs/
│   │   │   │       ├── start.py
│   │   │   │       ├── record.py
│   │   │   │       ├── export.py
│   │   │   │       └── tests/
│   │   │   ├── integrations/openclaw.py
│   │   │   └── infrastructure/
│   │   │       ├── database.py
│   │   │       ├── authentication.py
│   │   │       ├── configuration.py
│   │   │       └── scheduling.py
│   │   └── tests/integration/
│   └── dashboard/
│       ├── package.json
│       └── src/
│           ├── app/
│           ├── features/
│           │   ├── reports/
│           │   ├── missions/
│           │   ├── fleet/
│           │   ├── spatial-memory/   # later map/observation views
│           │   └── runs/
│           └── shared/
│               ├── api/              # types/client from backend OpenAPI
│               └── ui/
├── packages/
│   └── contracts/                    # versioned Python/JSON transport contracts
├── runtime/
│   └── ros2_ws/src/
│       ├── argus_executor/           # task execution, PX4 adapter, journal, HTTP sync
│       ├── argus_perception/         # later detector/stereo-depth integration
│       ├── argus_slam_adapters/      # later native SLAM history normalization
│       └── argus_bringup/            # launch files, per-UAV config and namespaces
├── simulation/
│   ├── worlds/
│   ├── models/
│   ├── scenarios/
│   └── configs/
├── experiments/
│   ├── replay/
│   ├── evaluation/
│   └── configs/
├── fixtures/
│   ├── reports/
│   ├── zones/
│   └── contracts/
├── scripts/                          # explicit setup, checks, launch, smoke commands
├── dependencies/                    # version manifest; external-source references
└── data/                            # generated databases/media/bags; ignored by Git
```

Small use cases may live in one file with their request types and orchestration. Split them only as complexity grows. Keep meaningful tests beside slices; cross-module tests belong under integration tests. Keep upstream PX4 and SLAM repositories outside tracked application source, referencing pinned revisions and documenting any patches.

**3. System diagram**

```mermaid
flowchart TD
    subgraph Backend[One FastAPI application]
        API[Authenticated HTTP and agent-tool handlers]
        Reports[Reports]
        Missions[Mission authorization, validation and command ledger]
        Fleet[Fleet state]
        Memory[Spatial memory]
        Runs[Run recording and export]
        API --> Reports
        API --> Missions
        API --> Fleet
        API --> Memory
        API --> Runs
    end
    Feed[Approved report feed / synthetic feed] --> Reports
    UI[Rescuer dashboard] -->|operator actions| API
    API -->|reports and structured context| Agent[OpenClaw / Codex]
    Agent -->|proposals and permitted tool requests| API
    Missions --> DB[(Backend SQLite)]
    Memory --> DB
    Runs --> DB
    Missions -->|executor polls authorized tasks| Executor[Per-UAV ROS 2 executor x1, later x3]
    Executor -->|status and synchronization via HTTP| API
    Executor <--> Buffer[(Per-UAV journal and observation buffer)]
    Executor -->|uXRCE-DDS / ROS 2| PX4[PX4 SITL x1, later x3]
    PX4 <--> Gazebo[Gazebo simulation]
    Gazebo -->|ros_gz_bridge: sensors and clock| Sensors[Per-UAV sensor streams]
    Sensors --> SLAM[Selected per-UAV SLAM adapter]
    Sensors --> Detection[RGB detection and common stereo-depth procedure]
    SLAM -->|capture poses and historical revisions| Executor
    Detection -->|observation evidence| Executor
    Gazebo -. evaluation-only ground truth .-> Eval[Offline evaluation]
    Runs --> Eval
```

SLAM and detection are later additions to the same executor/recording interfaces. The compared SLAM output does not feed PX4's flight-localization estimator in this study scope. OpenClaw has no flight-control interface. Evaluator-only ground truth does not enter proposals, memory estimates, target association, or route decisions. Fixed navigation sensors may supply PX4 localization and a documented initialization reference, consistently across comparisons.

**4. Slice responsibilities and ownership**

| Module | Owns | Small interface to other modules |
|---|---|---|
| Reports | Source allowlist, monitoring window/location, normalized reports, deduplication and provenance | Ingest/list relevant reports |
| Missions | Mission revisions, deterministic route generation, review, authorization, validation, task planning and dispatch ledger | Propose/review/authorize mission; request adaptation; claim authorized execution |
| Fleet | UAV registry, latest telemetry, availability and reported execution state | Read resource snapshot; ingest status |
| Spatial Memory | Immutable observation evidence, versioned projections, associations, uncertainty/conflict state | Ingest evidence/pose revisions; query memory snapshot |
| Runs | Run manifests, events, agent call records, artifacts and exports | Record event/artifact; export run |

The OpenClaw adapter handles provider communication and translates tool calls. Mission policy stays in Missions. The executor owns local task progress, command duplicate suppression and configured continuation limits. PX4 owns control and its failsafes. SLAM adapters translate native tracking/history outputs into a common pose interface; they do not implement different person-memory revision policies for each algorithm.

**5. Mission interfaces, events and communication**

The first agent proposes a known zone, an objective, eligible UAVs and requested limits, with source report IDs and rationale. Deterministic code produces an initial executable route before review. The first route follows a configured safe zone/corridor. Arbitrary obstacle planning and generalized swarm navigation are outside the initial scope.

A mission revision contains its objective, zone/geometry, UAV set, permitted task classes, altitude/speed/time limits, revisit limits, interruption policy and initial plan. Operator approval binds the exact authorization revision and its content hash. Editing that authorization creates a new revision requiring approval. Subsequent task plans may vary within the explicitly approved envelope; they receive their own version, validation result and audit record. An adaptation outside the envelope returns to operator review.

Manual missions use the same model and authorization flow. Reject/defer actions create no executable command. Operator abort/return requests have a separate authenticated path independent of OpenClaw.

Before command issuance, recheck current authorization, mission revision, relevant plan/memory version, UAV availability, telemetry freshness, coordinate-frame validity, operating limits and configured resource conditions. The executor also checks command identity, expiry and its local conditions before starting. A task contains enough validated route information to execute without contacting the agent.

The HTTP contract should expose approximately these operations; exact request schemas are versioned in the contract package/OpenAPI during implementation:

| Operation | Authorized caller | Result |
|---|---|---|
| `POST /api/v1/reports` | Configured ingestion path | Validated, deduplicated report |
| `GET /api/v1/reports`, `GET /api/v1/fleet` | Operator or scoped context reader | Relevant reports/resource snapshot |
| `POST /api/v1/missions/proposals` | Backend agent-tool handler | Structured proposal; never dispatch |
| `POST /api/v1/missions/manual` | Operator | Manual mission entering the same review flow |
| `GET /api/v1/missions/{id}` | Operator/context reader | Revision, plan, validation, approval and execution summary |
| `POST /api/v1/missions/{id}/review` | Operator | Modify, reject or defer; optimistic revision check |
| `POST /api/v1/missions/{id}/approve` | Operator | Approval for expected revision/hash |
| `POST /api/v1/missions/{id}/adaptations` | Permitted agent-tool handler or operator | Validated bounded task request or review-required result |
| `POST /api/v1/executors/{id}/commands/claim` | That executor | Pending authorized execution or no work |
| `POST /api/v1/executions/{id}/events` | Assigned executor | Durable receipt/progress/terminal status |
| `POST /api/v1/executions/{id}/abort` | Operator | Authenticated abort request |
| `POST /api/v1/executors/{id}/telemetry` | That executor | Current telemetry/health snapshot |
| `POST /api/v1/executors/{id}/sync` | That executor | Durable observation/revision batch receipt and contiguous acknowledgement |
| `GET /api/v1/spatial-memory` | Operator/scoped context reader | Latest valid snapshot, uncertainty and conflicts |
| `POST /api/v1/runs`, `GET /api/v1/runs/{id}/export` | Operator | Run lifecycle/export |

Use low-rate polling initially. PX4 heartbeat/setpoint loops run in the UAV executor's ROS runtime and must not block on HTTP or model calls. Backend model jobs and monitor polling are supervised tasks with persistent job/command state. A backend restart must not turn in-memory background work into silently lost authorization or dispatch.

Consequential events include `ReportIngested`, `MissionProposed`, `MissionRevised`, `MissionApproved`, `ExecutionQueued`, `ExecutionAccepted`, `ExecutionStarted`, `ExecutionCompleted`, `ExecutionFailed`, `ObservationRecorded`, `PoseRevisionAvailable`, and `MemoryRevisionPublished`. They are versioned records/internal notifications, not a requirement for a message broker. Persist consequential state transitions and pending commands transactionally.

Common message metadata includes schema version, run ID, producer/UAV ID, event ID, correlation/execution ID where applicable, producer sequence, simulation timestamp and wall-clock receipt time. Observation/pose events also carry map-session and revision references. Keep simulated mission duration separate from wall-clock inference, processing and communication duration. Simulation reset creates a new run/clock identity; no cross-run timestamp ambiguity is permitted.

Persist a unique execution ID before delivery. Receipt acknowledgement means the executor durably accepted the command; execution-start/completion are separate statuses grounded in runtime state. Retries reuse the same ID. Lost acknowledgement produces an explicit uncertain status and reconciliation, not blind redispatch with a new ID. Use one designated executor and one active execution per UAV initially. This is duplicate suppression and reconciliation; it is not an exactly-once physical-execution guarantee across arbitrary failures.

The prototype uses a local operator session/token and separately scoped executor/context permissions. The agent cannot authenticate as the operator. Claims such as `actor=human` in a payload confer no authority. Keep credentials outside run logs and Git. Provide explicit narrow agent tools and deny unnecessary built-in execution/file/network capabilities in the dedicated OpenClaw configuration.

OpenClaw's [OpenResponses interface](https://docs.openclaw.ai/gateway/openresponses-http-api) supports client-provided functions and client-executed results. ARGUS validates and executes only its permitted tools. Native tool availability still requires explicit configuration; client functions alone do not establish that restriction. See [OpenClaw tool policies](https://docs.openclaw.ai/gateway/sandbox-vs-tool-policy-vs-elevated). Existing CLI sign-in does not prove the complete OpenClaw provider path; authenticate and test that path explicitly.

**6. Database, spatial memory and synchronization**

Use SQLAlchemy with migrations for backend SQLite. One backend process owns central writes initially; UAV processes never open that database directly. Each executor owns its independent local journal/buffer. Store images and ROS recordings as managed artifacts with IDs, checksums and metadata. SQLite is a pragmatic initial choice with [documented concurrency tradeoffs](https://www.sqlite.org/whentouse.html); evaluate PostgreSQL only if measured contention or deployment requirements warrant migration.

| Record group | Essential contents |
|---|---|
| Sources/monitors/reports | Approved source, monitoring location/window, report timestamp/text, normalized zone, provenance and deduplication key |
| Missions/revisions/approvals | Stable mission ID, immutable revision, envelope and plan, hashes, operator identity, decision and validation record |
| Executions/pending commands | Stable execution ID, UAV, authorization revision, task-plan version, delivery/progress state, acknowledgements and uncertainty |
| UAV state | Latest telemetry, telemetry timestamp, health, availability and current execution |
| Runs/events/agent calls | Configuration/version manifest, time identities, seed/world references, requests/responses, actions and durations |
| Observations | Observation ID, run/UAV/map session, capture time, RGB artifact, bounding box/pixel evidence, detector configuration/confidence, stereo depth evidence, calibration ID and stable pose reference |
| Pose revisions | Stable pose reference, source anchor/node references, revision, capture-time transform, alignment version and tracking/quality status |
| Observation estimates | Observation ID + pose/projection revision, estimated x/y/z, validity/quality, supporting references and superseded estimate |
| Hypotheses/memberships | Tentative person ID, observation associations, membership revision and unresolved conflicts |
| Synchronization/artifacts | Producer sequence/event IDs, durable acknowledgement, artifact identity, checksum and availability |

Enforce uniqueness on report deduplication keys, execution IDs, producer event IDs/sequences, and observation-estimate revision keys. Apply corrections transactionally, or publish an updated memory snapshot only after its derived estimates are complete. Agent context and dashboard queries identify the memory revision they read.

The observation evidence remains immutable. A new pose estimate creates a new location estimate; it does not erase the original evidence or prior result. Detector confidence, depth quality and localization validity are distinct fields. Do not manufacture calibrated pose covariance when a method does not provide it. Select and freeze common projection/rejection rules during development, before formal comparisons.

For a valid calibrated stereo measurement, the common projection is conceptually:

```text
p_camera = common_stereo_projection(pixel/depth evidence, calibration)
p_mission(revision) = T_mission_map(alignment)
                    × T_map_camera(capture_time, pose_revision)
                    × p_camera
```

Retain 3D estimates and height information; use horizontal position for search/revisit planning. The selected person region, depth sampling rule and evaluation reference must be documented together. Invalid/ambiguous depth yields an unresolved observation. Roofs must not be projected onto one assumed water/ground plane.

The SLAM interface must provide current tracking status, stable map-session IDs, capture-time pose references and consistent historical pose revisions. Each adapter must resolve observation references after graph optimization and handle culled anchors/map changes explicitly. Unsupported history or missing alignment makes a location unavailable until resolved.

A latest `map → odom` transform does not generally reconstruct a nonuniformly optimized pose history. RTAB-Map exposes optimized historical graph poses separately from that transform; ORB-SLAM3 adapter feasibility includes exporting/reconstructing its optimized history. See [RTAB-Map graph interfaces](https://github.com/introlab/rtabmap_ros/blob/ros2/rtabmap_slam/doc/rtabmap.md) and [ORB-SLAM3 trajectory reconstruction](https://github.com/UZ-SLAMLab/ORB_SLAM3/blob/master/src/System.cc). Adapter differences must remain history translation; the memory-revision procedure stays common.

Use a metric mission frame with per-UAV map/odom/body/camera frames and calibrated extrinsics. Initialize each map-to-mission relationship using one documented procedure and the same permitted initialization information across methods. Measure initial alignment error. Never continuously align online estimates with evaluator ground truth. Explicitly test ROS/PX4 ENU/NED, body-axis, camera-axis and origin conversions. Give every UAV unique namespaces and PX4/DDS identities. Follow [ROS frame conventions](https://reps.openrobotics.org/rep-0105/).

SLAM tracking loss preserves detections with invalid/uncertain position. A reset starts a new map session, requiring explicit alignment before global projection. Never attach new observations to the previous session's coordinates or silently substitute the last good pose. Preserve failure periods in evaluation records.

Tentative person hypotheses use fixed spatial/time and quality rules. Recompute affected associations after pose revisions; preserve membership history and unresolved splits/merges. Do not use Gazebo person IDs for online association. The evaluator may use those IDs separately for scoring.

For interruptions, isolate ground-coordinator ↔ UAV-executor communication while preserving executor ↔ PX4 communication. The executor continues only approved work within configured limits, journals observations and pose history, and refuses unauthorized new work. Control-link or executor failure is a separate PX4 failsafe case; [Offboard mode requires a continuing heartbeat](https://docs.px4.io/main/en/flight_modes/offboard).

Synchronization uses durable per-producer event sequences and idempotent batches. Acknowledge the highest contiguous sequence durably received, including required artifact availability. Stage observations whose pose dependencies have not arrived. Repeated or delayed batches do not duplicate evidence or overwrite newer projections with older revisions. Reconnection synchronizes data and reconciles execution state; it does not itself launch another mission. Bound disk use and define a full-buffer fallback that preserves unacknowledged evidence and stops accepting work that cannot be recorded.

**7. Implementation, testing and reproducibility**

Build one behavior at a time behind the real caller interface. Use controlled OpenClaw and executor adapters during development, then demonstrate the actual integrations. Keep simulation/control dependencies out of backend unit tests. Use temporary SQLite databases for transactions, migrations, authorization and restart/recovery integration tests. Frontend types should follow backend OpenAPI rather than manually maintaining duplicate request definitions.

| Check | Evidence it provides |
|---|---|
| Mission/interface tests | Unapproved, expired, stale-version, out-of-envelope and wrong-principal requests cannot issue authorized execution |
| SQLite integration tests | Approval/command persistence, restart recovery, duplicate delivery and uncertain acknowledgements behave consistently |
| Executor tests with a controlled PX4 adapter | Task progression, local continuation limits, command journaling and reconnect reconciliation |
| Geometry/memory tests, later | Known transforms/extrinsics, two historical poses corrected differently, tracking loss/reset, stale revisions and repeatable projection |
| Synchronization tests, later | Restart/disconnection, repeated/out-of-order batches, dependency gaps, artifact acknowledgement and buffer limits |
| Dashboard checks | Type checking, lint/build and critical review/approval behavior against a controlled backend |
| Real single-UAV smoke test | Working ROS/Gazebo/PX4 connection, route execution, telemetry and landing |
| Real supervised workflow | Real report polling, OpenClaw proposal, operator approval, validated dispatch, real SITL execution and inspectable run |

Ordinary GitHub Actions should run formatting/lint, Python tests, contract checks and frontend checks/build with controlled dependencies. It should not silently require personal model credentials, a GPU, or a simulator. Document separate manual simulation/agent smoke commands and retain their run artifacts. Add ROS package build checks when those packages contain implemented code. Keep any deployment/release automation outside the initial local milestone.

The first dashboard shows report provenance, proposed objective/zone, assigned UAV, route details, limits, validation status, approval controls and execution telemetry. Predefined named zones and route details support initial review while the interactive map is deferred. Surface uncertain execution, unlocalized observations and memory revision status explicitly when those features arrive.

No training dataset is needed for the first milestone. Later, test pretrained detection on rendered aerial persons before assuming adequacy. Develop any image preparation, thresholds or fine-tuning on separate development scenes, then freeze the detector and common depth/projection/memory policies before formal runs. Keep raw/model-derived observations separate from simulator-only evaluation labels. VLM image interpretation and reproducible fine-tuning/evaluation are required later work; see the approved VLM revision.

The later study supports two modes. Recorded sensor replay measures localization and memory on identical sensor sequences; interactive simulation measures discovery, revisits, repeated searches and mission time when decisions affect observations. Do not infer adaptive mission performance from sensor replay alone. A constant agent implementation can still respond differently to different memory inputs; record those decisions as part of the observed system behavior. This scope evaluates SLAM effects on memory and high-level reconnaissance; it does not establish SLAM-dependent flight or GNSS-denied autonomy.

Record world/scenario/target placement, sensor calibration and noise, seeds, simulator/PX4/ROS versions, selected SLAM settings, detector weights/configuration, common projection/revision rules, agent model/configuration/context, actual model responses, operator actions, CPU/GPU conditions and simulation speed. Keep per-run context isolated. Provider fallback or context changes must be controlled or explicitly recorded. Do not claim model determinism from temperature alone.

Before formal trials, specify the person-location reference, revisit tolerance, discovery criteria, tracking-loss handling, mission completion criteria, timeout policy, operator approval policy and trial repetitions. Keep failed runs and tracking-loss intervals visible. Both methods use identical available sensor streams and fixed external settings; describe differences in their internal IMU processing as part of the configured pipeline comparison. RTAB-Map's documented IMU use differs from ORB-SLAM3's stereo-inertial estimation, so avoid claiming identical inertial fusion. Pin its odometry strategy and any IMU orientation preprocessing as part of the selected pipeline. See [RTAB-Map IMU behavior](https://github.com/introlab/rtabmap_ros/blob/ros2/rtabmap_odom/README.md#imu) and [ORB-SLAM3 supported modes](https://github.com/UZ-SLAMLab/ORB_SLAM3).

**8. Roadmap and acceptance gates**

| Phase | Scope | Exit gate |
|---|---|---|
| Repository setup, after approval | Starter VSA structure, README/docs, examples, development tooling, CI, issue templates, labels, milestones and dependency-ordered issues | Repository/scaffold/check configuration and issue URLs verified; implemented vs planned status explicit |
| Initial implementation, this week | Synthetic monitoring → real OpenClaw proposal → operator approval → validation → one real SITL UAV → dashboard and run recording | One complete mission including landing; rejected mission never dispatched; duplicate delivery safe; run inspectable |
| Sensing and first SLAM | Static flood scene, stereo/IMU rig, timestamps/calibration, pretrained detector, common depth projection, RTAB-Map pose/history integration | Usable rendered detections and metric observations; capture-time pose references; demonstrated historical correction |
| Spatial memory and second candidate | Revision/association procedure, tracking/reset behavior, ORB-SLAM3 feasibility, common adapter contracts | Both candidates provide reliable historical revisions; the same memory procedure reprojects both |
| Three-UAV operation and recovery | Unique namespaces/frames, fixed sector coordination, bounded adaptations, persistent buffers and synchronization | Three concurrent UAVs; controlled interruption/restart recovery; no duplicate execution or observation ingestion |
| M5: reproducible experiments and SLAM comparison | Replay, interactive scenarios, controlled policies, frozen settings, pilot-derived criteria, repeated trials | Actual comparison runs, reproducible exports and appropriately qualified results; thesis writing/defense remain separate |

For the remaining-week implementation, work in this order:

1. Establish the real one-UAV takeoff/route/landing and telemetry path. Pin working dependencies. This is the first critical integration gate.
2. Implement mission contracts, SQLite persistence, operator authority and validation with a controlled executor. Make rejection and duplicate-request tests pass.
3. Connect synthetic-feed monitoring and the real OpenClaw tool loop. Validate malformed/refused/timeout responses without issuing flight commands.
4. Replace the controlled executor with the ROS/PX4 runtime, including persistent execution IDs, status polling and reconciliation.
5. Complete the minimal dashboard, run the real supervised scenario, exercise rejection/duplicate cases and document exact results.

This is an ordered target for a solo AI-assisted sprint, not a verified effort estimate. Do not spend the week on visual polish, VLM training, complete experiment tooling or three-UAV expansion while the critical integration path is unfinished. Full-thesis dates remain unspecified; later phases should therefore be scheduled by exit gates until actual deadlines and capacity are known.

The highest remaining feasibility checks are the native simulation stack, OpenClaw provider/tool integration, rendered-person detection, historical-pose export for both candidates, valid stereo geometry over elevated targets, and three-UAV resource use. Resolve these through bounded implementation milestones. Precise stereo calibration, projection gates, study thresholds and complete dependency lockfiles require measured inputs and remain explicit tasks before their respective acceptance gates.

Architecture approval will authorize Phase 3: create ARGUS, add the agreed starter scaffold/documentation/tooling, and create prioritized issues with dependencies, acceptance criteria, labels and milestones. It will not represent completion of the runtime or the study. The repository foundation is implemented separately; operational capabilities remain governed by their issues.

See [the approved VLM revision](decisions/vlm-plan-revision.md) for current later-milestone gates, model/data admission and the eight additional tasks.

**Approved later perception flow**

```mermaid
flowchart TD
    G[Gazebo cameras and IMU] --> U[Per-UAV SLAM and person detection]
    U --> P[Fixed depth and pose projection]
    U --> Q[Isolated per-UAV crop/context queues]
    Q --> V[Shared local VLM inference]
    P --> L[Per-UAV durable observation store]
    V --> L
    L --> S[Idempotent ground synchronization]
    S --> M[Ground spatial memory and semantic context]
    M --> O[Ground OpenClaw proposals]
    O --> A[Operator approval and backend validation]
```

The shared VLM worker belongs to simulated vehicle-local compute and remains available during the modeled ground-link outage. Descriptions are asynchronous image claims; pose corrections revise geometry without regenerating text. Resource contention and skipped/failed outputs remain visible. See the approved VLM revision for exact milestone gates.

The initial SLAM comparison targets two admitted pipelines; this is a starting scope, not a permanent limit. Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. No additional method is committed by this revision.
