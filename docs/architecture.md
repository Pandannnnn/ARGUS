# ARGUS — Approved architecture

Current research direction: [ADR 0029](adr/0029-evidence-grounded-reconnaissance.md),
owner-approved on 2026-12-13 for [#180](https://github.com/Pandannnnn/ARGUS/issues/180).
The [full contract](decisions/evidence-research-contract.md),
[checking procedure](research/evidence-checking.md), [experiment plan](experiment-plan.md)
and [current plan](../planning/evidence-revision.md) govern new-study planning.
They authorize documentation only. Since #190 (M2-OPT) a configured run may select
no SLAM, the default for new profiles: its sightings are recorded unplaced
(`no_position_source`), and PX4's local position decides only the airborne gate
([ADR 0023](adr/0023-run-configuration-and-mission-authority.md), amended). The
no-SLAM capture/site path with PX4 capture poses (#194) and model/platform admission
are not implemented. README.md and evidence records describe actual behavior.

## Current research architecture

Compare ordinary OpenClaw, evidence-grounded ARGUS and rules with equivalent
public reports, shared extraction, fixed qualified visual perception and bounded
reconnaissance actions. Add an offline structure-only ablation. ARGUS explicitly
checks claim/evidence comparability, permitted use, semantics, conflict, uncertainty
and provenance before recommending actions. Shared action validation and human
approval precede dispatch; PX4 owns flight control/failsafes.

Start with one UAV, named outdoor flood sites, stationary people and daylight.
Presence, minimum count and total count are separate claims. Retain site-inspection
records even when no person is detected or processing fails. Keep original reports,
images, stable capture references, source/capture lineage and assessment versions.
Missing detections are not evidence of absence. Evaluator truth remains isolated.

SLAM and precise individual-person coordinates are not prerequisites for this
study. Fixed estimated PX4 navigation, synchronized capture-time pose, calibration
and a predefined site catalog are the candidate operational basis, pending actual
validation and an explicit capture-pose contract (#194). Runs no longer require SLAM
(#190); without it, sightings are kept unplaced rather than given a position.
Retain unresolved site/coverage results and causal availability; do not substitute
simulator truth. Existing flight telemetry does not establish this integration.

```mermaid
flowchart TD
    Reports[Public reports and shared claim extraction] --> Inputs[Shared available evidence]
    Capture[Actual UAV images and qualified perception] --> Inspection[Site inspections and immutable evidence]
    Inspection --> Inputs
    Inputs --> Ordinary[Ordinary OpenClaw]
    Inputs --> ARGUS[ARGUS: enforced checks and semantic assessment]
    Inputs --> Rules[Rule-based coordinator]
    Ordinary --> Recommendation[Original bounded recommendation and audit]
    ARGUS --> Recommendation
    Rules --> Recommendation
    Recommendation --> Missions[Backend validation and operator approval]
    Missions --> Executor[Executor and PX4 flight safeguards]
    Executor --> Capture
    Recommendation --> Evaluation[Isolated evaluator]
    Truth[Evaluator-only truth] -.-> Evaluation
```

Keep the existing monorepo and capability/use-case ownership: Reports owns report
provenance/extraction; Spatial Memory owns immutable inspection/observation evidence
and derived revisions; Missions owns authorization/lifecycle/routes; Fleet owns
telemetry; Runs owns manifests/audit. Backend-owned checking tools enforce ARGUS's
claim-specific evidence-use constraints; semantic judgments cannot override them.
Exact schemas and slice placement require a bounded implementation issue.

Qualified existing models are fixed during comparisons; training from scratch and
mandatory fine-tuning are outside this study. Existing forced-answer stand-ins
remain non-admitted. Both Mac and Windows need local perception and the functional
workflow, allowing native workers and qualified CPU fallback. Qualification must
measure actual artifact/backend compatibility and coexistence; current CUDA/CPU
flags do not establish Mac or MPS support. Choose one primary formal platform
profile and a smaller second-platform replication after the pilot, reporting
unlike profiles separately. See the experiment plan for freeze and human-rubric gates.

### Current milestones

The owner approved this layout on 2026-12-14
([#206](https://github.com/Pandannnnn/ARGUS/issues/206)); the
[current plan](../planning/evidence-revision.md) lists each milestone's issues,
dependencies and the dispositions of earlier work.

| Milestone | Scope |
|---|---|
| M0/M1 | Completed foundation and the accepted supervised single-UAV workflow (history). |
| M2 | Sensing and early VI-SLAM benchmarking (history). SLAM becomes optional with #190 (M2-OPT); M2 closes after it and #175 (SQLite lock fix). |
| M3 | Evidence checking (offline RQ1–RQ2): evidence records, the enforced checker and offline comparison of ordinary OpenClaw, evidence-grounded ARGUS and a rule-based coordinator. |
| M4 | Grounded interactive reconnaissance with one UAV on Mac and Windows: PX4-based capture positions, local model qualification, the checkpointed interactive workflow (RQ3) and the no-SLAM container stack. |
| M5 | Pilot, freeze and formal evaluation: development pilot and corpus, the owner's protocol freeze, then formal RQ1–RQ3 evaluation on the primary profile with a replication on the other platform. |
| Deferred | The previous SLAM, multi-UAV and fine-tuning scope, kept open for possible future work and not scheduled. |

## Preserved historical design

The following former M1–M5 design is retained for rationale and old implementation
contracts. Its SLAM comparison, multi-UAV research prerequisites, required training,
old RQ numbering and hardware constraints **do not govern the new study** where
ADR 0029 supersedes them. Mission authority, persistence, immutable evidence,
versioning, synchronization and evaluator isolation remain applicable. Do not use
historical planned capabilities as evidence that they were implemented.

### Former architecture scope (through 2026-12-11)

Status: initial architecture approved on 2026-11-03; RRL-grounded SLAM revision and Phase 3 planning migration approved on 2026-11-25. M1 has accepted real-integration evidence; sensing, SLAM and memory remain planned. See README.md for actual status.

Decision rationale is recorded in [ADRs 0001–0028](adr/README.md), with a [42-question interview map](decisions/grilling-record.md) and [project glossary](../GLOSSARY.md). These retrospective records preserve the approved direction and open evidence gates. **M1 alone is the initial implementation**; M2–M5 are later work and VLM integration and fine-tuning/evaluation are required in M2–M5.

ARGUS will be a local, human-supervised reconnaissance application in one monorepo: a feature-organized FastAPI backend, a React dashboard, OpenClaw integration, and a ROS 2 runtime for each simulated UAV. PX4 owns flight control and failsafes. The backend owns mission authorization. The spatial-memory module owns observation projection, revisions, and tentative person associations.

The [owner-approved Run setup supplement](decisions/run-setup-plan-revision.md), recorded in [ADR 0023](adr/0023-run-configuration-and-mission-authority.md), adds later M2–M5 configuration requirements. M1 development and its task contracts remain unchanged. M2 implemented its single-UAV part; the later controls are planned, not implemented. Since #190 the SLAM choice may be "none" (ADR 0023, amended): such a run has no SLAM component to launch or verify, and its sightings are recorded unplaced.

The first implementation milestone demonstrated one complete supervised mission through real OpenClaw and one real Gazebo/PX4 SITL UAV; [M1 acceptance](evidence/m1-qa01.md) records its evidence. The eventual thesis system still requires three concurrent UAVs, approved-source monitoring, interruption recovery, person detection, spatial-memory revision, and initially two SLAM comparison candidates. Those capabilities remain in the roadmap.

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
| Primary SLAM targets | ORB-SLAM3 stereo-inertial, then VINS-Fusion stereo-inertial with loop_fusion; actual admission required. M2: ORB-SLAM3 admitted; VINS-Fusion not admitted as primary history in this scene (ADR 0025, amended) |
| Conditional third | Kimera-VIO with enabled LCD/RPGO, localization only |
| Current plan | planning/slam-revision.json; 57 stable task IDs, including one conditional task |
| Person perception | Pretrained RGB detector; one common stereo-depth/projection procedure |
| Initial environment | Static flooded outdoor scene; stationary persons on roofs/raised dry surfaces; daylight |
| Initial communications | REST and low-rate polling for application traffic; ROS 2 in UAV runtimes |
| Model training | None in M1; required VLM fine-tuning/evaluation in M3; final artifact selected by qualification |

The pinned ROS/Gazebo/PX4 stack and one-UAV workflow have [native M1 evidence](evidence/m1-qa01.md) and separate [container evidence](evidence/dev-docker01.md). Docker is the main development/demo route under ADR 0024; the native WSL2 path remains supported. Existing flight acceptance does not establish cameras, SLAM, perception or three-UAV capacity. The stereo rig needs its own synchronization, calibration and resource evidence.

The [2026-11-25 revision](decisions/slam-plan-revision.md), [ADRs 0025–0027](adr/README.md), [common SLAM interface](slam-interface.md) and [source assessment](research/slam-selection.md) supersede the earlier candidate order and late-only replay schedule. M1 contracts and working behavior remain unchanged. One shared workstation/GPU models fleet compute; target hardware can change during development, then formal profiles freeze actual CPU/RAM/GPU/rendering and scheduling.

The accepted first milestone implemented automatic polling of a synthetic report feed, a known search zone, structured mission proposals, operator review, validation, persistent dispatch, one UAV executor, telemetry, a minimal dashboard, and run recording. No SLAM, person detector, VLM image reasoning, image annotation, training-dataset preprocessing, or formal study conclusions are required for that milestone.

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

Retain 3D estimates and height information; use horizontal position for search/revisit planning. The selected person region, depth sampling rule and evaluation reference must be documented together. Invalid/ambiguous depth yields an unresolved observation. Roofs must not be projected onto one assumed water/ground plane. In live runs depth is computed after landing from the flight's stereo recording: the sighting is stored and synchronized first as depth pending, and its depth joins as a new estimate version. Only candidates captured while airborne become sightings (ADR 0010, amended 2026-12-10).

The SLAM interface must provide current tracking status, stable map-session IDs, capture-time pose references and consistent historical pose revisions. Each adapter must resolve observation references after graph optimization and handle culled anchors/map changes explicitly. Unsupported history or missing alignment makes a location unavailable until resolved.

A latest `map → odom` transform does not reconstruct arbitrary optimized history. ORB-SLAM3 and VINS-Fusion require explicit coherent historical capture-pose adaptation, including validated reconstruction and removed-anchor/session handling. The [SLAM interface](slam-interface.md) specifies required history and optional native loop/covariance capabilities. One unchanged memory worker consumes both. Keep observation selection independent of native keyframes, retain availability times and use native covariance diagnostically.

Use a metric mission frame with per-UAV map/odom/body/camera frames and calibrated extrinsics. Initialize each map-to-mission relationship in one fixed startup motion/window using audited sensor-derived PX4 navigation and explicit common-reference conversion; use yaw/translation for gravity-aligned maps without scale fitting. The window is the 10 s from the later of the estimator's IMU initialization and takeoff, with a 30 s deadline. Measure and retain initial error. The window and its references are then fixed; when a revision batch corrects poses inside the window, the alignment is re-fitted from them as a new version linked to that revision, and earlier versions stay (ADR 0026, amended 2026-12-10). Direct simulator poses, spawn coordinates and evaluator truth are excluded. Unconnected resets remain unresolved until native recovery; exact mathematical native rebasing is distinct from new external alignment. Never align online estimates with PX4 or evaluator truth outside the startup window. Explicitly test ROS/PX4 ENU/NED, body-axis, camera-axis and origin conversions. Give every UAV unique namespaces and PX4/DDS identities. Follow [ROS frame conventions](https://reps.openrobotics.org/rep-0105/).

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

Before formal trials, specify the person-location reference, revisit tolerance, discovery criteria, tracking-loss handling, mission completion criteria, timeout policy, operator approval policy and trial repetitions. Keep failed runs and tracking-loss intervals visible. Both primary pipelines use identical available stereo/IMU streams and fixed external settings; their native estimation, optimization and recovery differences are the configured pipeline treatment. Pin actual upstream/wrapper versions and settings. A common-back-end front-end study or method-specific semantics/depth would answer a different question.

**8. Roadmap and acceptance gates**

This is the former roadmap. On 2026-12-14 its M3–M5 were re-planned for the new
study (see [Current milestones](#current-milestones)); their issues moved to
Deferred or were closed as superseded.

| Milestone | Scope and actual exit evidence |
|---|---|
| M0/M1 | Preserve completed foundation and accepted report → real OpenClaw → approval → real SITL route/landing → inspectable export. |
| M2 | Shared-resource inventory, calibrated stereo/IMU, raw replay, actual ORB/VINS corrected-history integrations and early paired RQ1 scoring; preserve one-UAV pretrained detector/VLM/depth/storage/sync/setup acceptance. |
| M3 | Common versioned memory/association and cached image-local RQ2 replay, bounded survey/revisit proposals, VLM data/tuning/qualification and conditional Kimera decision. |
| M4 | Measured three-UAV capacity/common frames, shared inference, sector/revisit coordination, approved source monitoring and durable interruption/restart recovery. |
| M5 | Full frozen protocol/hardware/profiles, qualified RQ1–RQ3 scoring, repeated paired replay and interactive trials, failures and traceable analysis. |

`M3-ORB01` and `M5-REP01` move to M2 while keeping stable IDs. The new M2-RES01/VIN01/EVL01 tasks establish resources, VINS integration and early localization scoring. Early RQ1 has no detector/depth/memory/VLM/fleet/full-M2-QA prerequisite. M3-CON01 later proves the same worker/association with fixed image-local evidence for both methods; full M5-EVL01 remains after the final protocol. No required task depends on conditional M3-KIM01.

Interactive tasks begin with survey and then memory-dependent person-hypothesis revisits. Use standardized approval/intervention rules and retain source memory revisions, model responses, actual delays, missing outputs and failures. Paired static daylight scene challenges retain stationary targets. Causal online accuracy is distinct from final optimized accuracy. [The experiment plan](experiment-plan.md) defines scoring and pilot gates.

Dates and exact physical person references, reconstruction tolerances, queue limits, trial counts and thresholds remain measured development gates before formal freezing. VLM integration and reproducible fine-tuning/evaluation remain required; a qualified pretrained artifact may win. Model selection can proceed alongside early localization work. Hardware changes after freezing require new profiles and matching comparisons.

The [current approved plan](../planning/slam-revision.json) and [migration record](decisions/slam-plan-revision.md) authorize planning/GitHub updates only. Each runtime task still needs its own current contract and owner implementation approval. [Historical VLM requirements](decisions/vlm-plan-revision.md) remain in force where not superseded.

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

The shared VLM worker belongs to simulated vehicle-local compute and remains available during the modeled ground-link outage. Descriptions are asynchronous image claims; pose corrections revise geometry without regenerating text. Resource contention and skipped/failed outputs remain visible. See the approved VLM revision for exact milestone gates. M2 admitted no pretrained VLM: it runs labelled, non-admitted development models, a sample offline and a stand-in live with a GPU duty cycle, until M3's admitted model replaces them ([ADR 0028](adr/0028-non-admitted-development-vlms.md)).

The initial SLAM comparison targets two admitted pipelines; this is a starting scope, not a permanent limit. Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. Kimera-VIO with LCD/RPGO is a conditional third candidate with no mandatory downstream prerequisite.
