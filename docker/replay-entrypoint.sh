#!/usr/bin/env bash
# M5-REP01 (#89): offline raw stereo/IMU replay inside the simulation image.
# Runs only experiments/replay/raw_replay.py: no Gazebo, PX4, XRCE agent, executor, backend,
# mission or dispatch is started. The compose service has no network (network_mode: none);
# ROS 2 traffic stays in this container's shared memory, in replay domain 89 by default.
set -euo pipefail
set +u
source /opt/ros/jazzy/setup.bash
set -u
exec python3 /workspace/experiments/replay/raw_replay.py "$@"
