# ARGUS

**Agentic Reconnaissance and Guided UAV System**

ARGUS is an undergraduate thesis project for human-supervised multi-UAV disaster reconnaissance. The study will compare how two SLAM pipelines affect spatial-memory accuracy and reconnaissance, with the agent, detector, common projection and memory-revision procedure held fixed.

## Current status

This repository contains the **approved architecture, runnable application foundation and implementation backlog**. It does not yet execute missions or connect to OpenClaw, ROS 2, PX4, Gazebo, cameras or SLAM.

| Available now | Planned through the issues |
|---|---|
| FastAPI health endpoint and OpenAPI | Report monitoring and real OpenClaw proposals |
| React/TypeScript dashboard shell | Operator approval, validation and durable dispatch |
| Versioned event-metadata foundation | ROS 2/PX4 executor and real SITL flight |
| Python/frontend checks and lockfiles | Stereo/IMU perception, SLAM and spatial-memory revisions |
| Architecture and dependency-ordered issue contracts | Three-UAV coordination, interruption recovery and experiments |

The dashboard's backend connection status does not indicate UAV flight readiness. Operational routes and flight controls are intentionally absent from this scaffold.

## First implementation target

Automatically ingest a synthetic disaster report → obtain a real OpenClaw mission proposal → obtain authenticated human approval → validate and dispatch → execute a route with one Gazebo/PX4 SITL UAV → display telemetry and preserve an inspectable run.

Acceptance includes landing, rejection preventing dispatch, and duplicate delivery not creating another execution. SLAM, person detection, VLM image reasoning, training-data preprocessing and study conclusions are later work.

## Architecture

One monorepo contains a FastAPI application organized by vertical slices, a React dashboard and future per-UAV ROS 2 runtimes. The backend capabilities are **Reports, Missions, Fleet, Spatial Memory and Runs**. Use cases stay with their request validation, orchestration, storage operations and tests.

OpenClaw proposes objectives through narrowly permitted tools. Missions owns authorization and dispatch. PX4 owns flight control/failsafes. The compared SLAM output supplies observation/memory/planning poses while PX4 flight localization remains fixed across comparisons.

Immutable person observations retain their image/depth evidence, calibration and capture-time pose references. Historical pose corrections create versioned revised locations and tentative associations. Evaluator ground truth remains outside online decisions.

See [the approved architecture and full diagram](docs/architecture.md), [interfaces](docs/interfaces.md), and [spatial-memory contract](docs/spatial-memory.md).

## Layout

```text
apps/backend/              FastAPI composition and feature/use-case slices
apps/dashboard/            React/TypeScript/Vite shell
packages/contracts/        Small versioned shared Python/JSON contracts
runtime/ros2_ws/src/        Planned executor, perception, SLAM and bringup packages
simulation/                Planned worlds, vehicle/sensor models and scenarios
experiments/               Planned replay/evaluation support
fixtures/                  Controlled report, zone and contract examples
planning/                  Original issue publication specifications and live links
docs/                      Architecture, development, decisions and study scope
data/                      Ignored generated run artifacts and databases
```

Planned feature/runtime directories contain README contracts rather than pretend implementations. Upstream PX4/SLAM source and model weights are not vendored into Git.

## Local setup

Use Python **3.12**, [uv](https://docs.astral.sh/uv/), and Node **24** with npm. The dependency lockfiles are committed. Run from the repository root:

```bash
uv sync --frozen --all-packages
npm --prefix apps/dashboard ci
```

Start the backend in one terminal:

```bash
uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000
```

Start the dashboard in another:

```bash
npm --prefix apps/dashboard run dev
```

Open the URL printed by Vite. `/api` requests proxy to the local backend. Backend docs are at `http://127.0.0.1:8000/docs`; health is at `/api/v1/health`. The starter health response reports `mode: scaffold`.

`.env.example` documents planned configuration. The current health-only app does not load these settings or enable monitoring/dispatch. Copy it to `.env` only when implementing the configuration issues; never commit real credentials.

## Checks

```bash
bash scripts/check
```

This runs Ruff formatting/lint, pytest, issue-plan validation, TypeScript/format checks and a dashboard build. GitHub Actions runs the same foundation checks without model credentials, ROS or a GPU. No passing foundation check constitutes real flight, model or perception acceptance.

See [development commands and verification limits](docs/development.md). Formal ROS/SITL smoke commands will be documented when the relevant integration is actually implemented.

## Simulation candidate

The approved starting candidate is Ubuntu 24.04 in WSL2, ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0 SITL, Micro-XRCE-DDS-Agent v2.4.3 and matching pinned `px4_msgs`. `ros_gz_bridge` handles Gazebo sensors/clock. This repository has **not** installed or verified that complete stack.

The first simulation issue must establish one-UAV route execution and record working dependency revisions. Stereo/IMU calibration and three-UAV resource use have separate acceptance gates. See [dependency pins and outstanding checks](dependencies/README.md).

## Issue workflow

Use the milestone index issues and [published issue links](planning/README.md). Each task has a planning ID, scope/non-goals, acceptance criteria, verification, explicit blockers and an expandable `ticket-spec/v1` JSON contract. Priorities and areas are labels; native dependency/sub-issue links supplement the readable index where supported.

Start with the [M1 supervised single-UAV index](https://github.com/Pandannnnn/ARGUS/issues/2). The first critical integration gate is [M1-SIM01: prove and pin one-UAV execution](https://github.com/Pandannnnn/ARGUS/issues/8). The [complete implementation index](planning/issue-index.md) separates this target from later sensing, memory, multi-UAV and study work.

The GitHub issue is the current work contract. `planning/issues.json` preserves the original publication specification; it does not automatically overwrite later issue amendments. Select a bounded issue scope before implementation. Publishing issues or setting planning labels does not launch coding agents or authorize automatic merges.

## Roadmap

- **M0:** repository foundation, documentation, tooling and issues.
- **M1:** real OpenClaw → approval → one real SITL UAV workflow.
- **M2:** static flood scene, calibrated stereo/IMU, pretrained person detection and RTAB-Map.
- **M3:** pose-linked memory revisions, tentative person associations and ORB-SLAM3 feasibility.
- **M4:** three-UAV coordination, real-source adapter, interruption/restart recovery.
- **M5:** reproducible replay, evaluation protocol and repeated study runs.

M1 is the near-term solo AI-assisted implementation target. Later dates and trial counts remain unset. See [the experiment plan](docs/experiment-plan.md).

## License

A license has not been selected. No third-party datasets, model weights or simulation assets are included in this scaffold.
