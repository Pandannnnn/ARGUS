#!/usr/bin/env bash
set -euo pipefail
cd /workspace
set +u
source /opt/ros/jazzy/setup.bash
source "$ARGUS_DEPS/ws_px4/install/setup.bash"
set -u
# Build outside the source mount, using the container ABI; never reuse host ROS outputs.
mkdir -p /opt/argus-runtime
cd /opt/argus-runtime
MAKEFLAGS="-j${ARGUS_BUILD_JOBS:-2}" colcon build \
  --base-paths /workspace/runtime/ros2_ws/src/argus_bringup /workspace/runtime/ros2_ws/src/argus_executor \
  --packages-select argus_bringup argus_executor --parallel-workers 1
cd /workspace
if [[ "${1:-external}" == external ]]; then
  test -s /data/backend/executor.token || { echo 'Initialize with docker compose run --rm setup.' >&2; exit 1; }
  export ARGUS_EXECUTOR_KEY ARGUS_RUN_DIR
  ARGUS_EXECUTOR_KEY="$(cat /data/backend/executor.token)"
  ARGUS_RUN_DIR="/data/simulation/$(date -u +%Y%m%dT%H%M%SZ)"
fi
exec bash simulation/scripts/sitl_executor.sh "${1:-external}"
