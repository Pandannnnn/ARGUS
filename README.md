# ARGUS

**Agentic Reconnaissance and Guided UAV System**

ARGUS is an undergraduate thesis project for human-supervised multi-UAV disaster reconnaissance. The study will compare how different SLAM pipelines affect spatial-memory accuracy and reconnaissance performance, while keeping the agent, detector, VLM, projection procedure and memory-revision method unchanged across comparisons.

## Current status

This repository contains the **approved architecture, runnable application foundation and implementation backlog**. It does not yet execute missions or connect to cameras or SLAM. A developer smoke test flies one simulated PX4/Gazebo UAV over ROS 2, without ARGUS mission authority.

| Available now | Planned through the issues |
|---|---|
| FastAPI health endpoint and OpenAPI | Chat-style AI mission revision (idea, after M1) |
| Separate operator, agent and executor credentials (hashed keys, scope checks, `whoami`) | Dashboard abort control |
| Operator console: password sign-in, review with route sketch and evidence, approve/modify/defer/reject/dispatch, live flight supervision with abort, manual missions, runs and exports (light/dark, desktop/phone) | Visual design pass (#70) |
| Versioned event metadata plus mission, execution and principal contracts | Three-UAV operation |
| SQLite persistence with Alembic migrations; run recording (manifest, events, model exchanges, artifacts, export) | Spatial-memory tables |
| Mission proposals and manual missions with operator review (modify/defer/reopen/reject, immutable revisions, zone catalog caps), deterministic routes with live readiness | |
| Operator approval bound to the revision and hash; dispatch that persists one execution; executor claim/events; expiry, explicit uncertainty and guarded reconciliation (tested with a controlled executor) | |
| Real OpenClaw proposals from new reports: automatic batched analysis through narrow ARGUS tools, a locked-down OpenClaw agent, recorded model exchanges, non-executable failures | |
| Automatic polling of a controlled synthetic report feed: allowlisted sources, watched zones, rolling time window, per-run deduplication, provenance and recorded rejections | Approved real disaster-information source (M4) |
| UAV registry, executor telemetry summaries and a fleet board with explicit freshness, availability and one execution slot per UAV | |
| ROS 2 executor flying authorized missions with one PX4 SITL UAV: local journal, approved-speed route following, local checks, operator abort, ground-link and restart recovery | |
| Verified one-UAV PX4/Gazebo SITL smoke flight (developer tool, no mission authority) | |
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

See [the approved architecture and full diagram](docs/architecture.md), [interfaces](docs/interfaces.md), and [spatial-memory contract](docs/spatial-memory.md). The [23 ADRs](docs/adr/README.md) record the decisions and their tradeoffs; the [recovered interview](docs/decisions/grilling-record.md) maps all 42 questions and open validation gates. Project terms are defined in [GLOSSARY.md](GLOSSARY.md).

## Layout

```text
apps/backend/              FastAPI composition and feature/use-case slices
apps/dashboard/            React/TypeScript/Vite shell
packages/contracts/        Small versioned shared Python/JSON contracts
runtime/ros2_ws/src/        Planned executor, perception, SLAM and bringup packages
simulation/                Planned worlds, vehicle/sensor models and scenarios
experiments/               Planned replay/evaluation support
fixtures/                  Controlled report, zone and contract examples
planning/                  Original plan, approved ADR amendment and live issue links
docs/                      Architecture, ADRs, recovered interview and study scope
data/                      Ignored generated run artifacts and databases
```

Planned feature/runtime directories contain README contracts rather than pretend implementations. Upstream PX4/SLAM source and model weights are not vendored into Git.

## Local setup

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

`.env.example` documents planned configuration. The backend currently reads only `ARGUS_DATABASE_URL` from the process environment (it does not load `.env` files) and does not enable monitoring/dispatch. Copy it to `.env` only when implementing the configuration issues; never commit real credentials.

## Checks

```bash
bash scripts/check
```

This runs Ruff formatting/lint, pytest, issue-plan validation, TypeScript/format checks and a dashboard build. GitHub Actions runs the same foundation checks without model credentials, ROS or a GPU. No passing foundation check constitutes real flight, model or perception acceptance.

See [development commands and verification limits](docs/development.md). The manual one-UAV SITL smoke test and its verified pins are in [the M1-SIM01 evidence](docs/evidence/m1-sim01.md).

## Simulation candidate

The approved starting candidate is Ubuntu 24.04 in WSL2, ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0 SITL, Micro-XRCE-DDS-Agent v2.4.3 and matching pinned `px4_msgs`. `ros_gz_bridge` handles Gazebo sensors/clock. This repository has **not** installed or verified that complete stack.

The first simulation issue must establish one-UAV route execution and record working dependency revisions. Stereo/IMU calibration and three-UAV resource use have separate acceptance gates. See [dependency pins and outstanding checks](dependencies/README.md).

## Active backlog

Only **M1** issues are open for now. At the owner’s request, M2–M5 GitHub issues were permanently deleted. Their future task specifications and ADRs remain in the repository; publishing them again requires an explicit request. M0 remains completed.

## Issue workflow

Use the milestone index issues and [published issue links](planning/README.md). Each task has a planning ID, scope/non-goals, acceptance criteria, verification, explicit blockers and an expandable `ticket-spec/v1` JSON contract. Priorities and areas are labels; native dependency/sub-issue links supplement the readable index where supported.

Start with the [M1 supervised single-UAV index](https://github.com/Pandannnnn/ARGUS/issues/2). The first critical integration gate is [M1-SIM01: prove and pin one-UAV execution](https://github.com/Pandannnnn/ARGUS/issues/8). The [complete implementation index](planning/issue-index.md) separates this target from later sensing, memory, multi-UAV and study work.

The GitHub issue is the current work contract. `planning/issues.json` preserves the original publication specification; [decision-amendment.json](planning/decision-amendment.json) records the approved ADR supplement and scope clarifications. Neither automatically overwrites later human edits. Select a bounded issue scope before implementation. Publishing issues or setting planning labels does not launch coding agents or authorize automatic merges.

## Roadmap

- **M0:** repository foundation, documentation, tooling and issues.
- **M1:** real OpenClaw → approval → one real SITL UAV workflow.
- **M2:** calibrated sensing, pretrained detector/VLM, RTAB-Map, local observations and single-UAV synchronization.
- **M3:** spatial-memory revisions, second SLAM admission, reviewed data, VLM fine-tuning and qualification.
- **M4:** three-UAV semantic perception, shared inference, coordination and interruption/restart recovery.
- **M5:** reproducible experiments and SLAM comparison, including replay, a frozen evaluation protocol, repeated trials and traceable results.

M1 alone is the initial solo AI-assisted implementation target. Later dates and trial counts remain unset. Completing M5 requires actual comparison evidence; thesis writing, defense and physical UAV validation remain separate. See [the experiment plan](docs/experiment-plan.md).

The [approved Run setup revision](docs/decisions/run-setup-plan-revision.md) adds future dashboard configuration starting in M2, with M1 unchanged. Operators will select supported report filters, admitted SLAM, participating UAVs and scenarios; save/import/export profiles; prepare launch configuration; manually launch the runtime; and verify its configuration before starting a recorded run. M3 adds admitted-method selection, M4 validated fleet/source choices, and M5 locked experiment profiles. Mission limits stay in mission proposal/review. These are unpublished later task contracts, not available dashboard controls or authorization to implement them.

## License

A license has not been selected. No third-party datasets, model weights or simulation assets are included in this scaffold.

See [the approved VLM revision](docs/decisions/vlm-plan-revision.md) for current later-milestone gates, model/data admission and the eight additional tasks.

Before implementing an issue, follow [grill-first planning and owner approval](docs/workflows/grill.md). GitHub Actions checks code and contracts; it does not conduct an interview or establish human approval.

The initial SLAM comparison targets two admitted pipelines; this is a starting scope, not a permanent limit. Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. No additional method is committed by this revision.
