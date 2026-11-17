#!/usr/bin/env bash
set -euo pipefail
JOBS="${1:-2}"
cmake -S "$ARGUS_DEPS/Micro-XRCE-DDS-Agent" -B "$ARGUS_DEPS/Micro-XRCE-DDS-Agent/build" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$ARGUS_DEPS/xrce-install"
# The first build is a superbuild which reconfigures itself into the main project;
# its install target does not exist until that first build has completed.
cmake --build "$ARGUS_DEPS/Micro-XRCE-DDS-Agent/build" -j"$JOBS"
cmake --install "$ARGUS_DEPS/Micro-XRCE-DDS-Agent/build"
test -x "$ARGUS_DEPS/xrce-install/bin/MicroXRCEAgent"
set +u
source /opt/ros/jazzy/setup.bash
set -u
cd "$ARGUS_DEPS/ws_px4"
MAKEFLAGS="-j$JOBS" colcon build --packages-select px4_msgs --parallel-workers 1
