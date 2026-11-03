# Development and verification

Use Python 3.12 and Node 24 as recorded in the root version files. `uv sync --frozen --all-packages` installs the editable Python workspace and development tools; `npm --prefix apps/dashboard ci` installs the dashboard lockfile.

Run the backend and dashboard with the commands in README.md. Both bind to loopback by default. Vite proxies `/api` to port 8000; choose a free port and update the proxy deliberately if a local service already uses it.

## Check commands

```bash
uv run --frozen ruff format --check .
uv run --frozen ruff check .
uv run --frozen pytest
uv run --frozen python scripts/validate_plan.py
uv run --frozen python scripts/sync_decisions.py
npm --prefix apps/dashboard run check
npm --prefix apps/dashboard run build
```

`bash scripts/check` runs the complete list. To format changed source, use `uv run ruff format .`, `uv run ruff check --fix .`, and `npm --prefix apps/dashboard run format`.

Keep Python use-case tests beside the implemented features or in backend integration tests; shared metadata tests belong to packages/contracts. Temporary SQLite databases and controlled executor/model adapters should exercise meaningful contracts. Keep real model credentials and simulator requirements out of ordinary CI.

The current tests verify metadata validation and the health-only API surface. They do not prove any mission authorization or flight behavior. The planned issues define the next tests and actual integration gates.

## ROS 2 packages

ROS packages live in `runtime/ros2_ws/src`. Build and test them against ROS 2 Jazzy and the pinned `px4_msgs` workspace (see [the M1-SIM01 evidence](evidence/m1-sim01.md) for the one-time `px4_msgs` build):

```bash
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash
cd runtime/ros2_ws
colcon build --packages-select argus_bringup
colcon test --packages-select argus_bringup && colcon test-result --verbose
```

The CI `ros` job builds `px4_msgs` (pinned commit) and `argus_bringup` in the `ros:jazzy-ros-base` container and runs the `argus_bringup` tests. It does not test `px4_msgs` itself or run any simulator.

## Simulation smoke test (manual, not CI)

The one-UAV PX4/Gazebo/ROS 2 SITL stack and its exact pins are recorded in [the M1-SIM01 evidence](evidence/m1-sim01.md). After the one-time host setup and builds described there, `bash simulation/scripts/sitl_smoke.sh` runs a clean-state takeoff/box/landing and retains its artifacts under the ignored `data/runs/`. It exits 0 only when the route summary passes. It refuses to start while another PX4/Gazebo/agent stack is running and only stops the processes it started. The smoke node has no ARGUS mission authority. CI builds `px4_msgs` and `argus_bringup` but never runs the simulator.

## Dependency handling

Commit uv.lock and apps/dashboard/package-lock.json. Use matching system/Python versions for future ROS packages. Keep upstream PX4/SLAM checkouts and ROS build/install/log output out of tracked source. Verified one-UAV simulation pins are in `dependencies/simulation-candidate.json`.

## Completion evidence

Before implementation, read the selected live issue, [project glossary](../GLOSSARY.md) and referenced [ADRs](adr/README.md). M1 alone is the initial implementation. The [planning workflow](../planning/README.md) explains the immutable original plan, the approved ADR supplement and read-before-write issue synchronization.

For an implemented issue, record the final commit, exact checks, CI URL and acceptance evidence in the PR. Distinguish controlled-adapter results from actual OpenClaw/PX4/Gazebo results. Preserve failures and unmet criteria explicitly. Issue creation and scaffold CI do not authorize implementation of the whole backlog.
