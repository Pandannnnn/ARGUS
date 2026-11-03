#!/usr/bin/env bash
# M1-SIM01 (#8) one-UAV SITL smoke run from a clean process state.
#
#   bash simulation/scripts/sitl_smoke.sh            # one run
#
# Starts Micro-XRCE-DDS-Agent, PX4 v1.17.0 SITL (gz_x500, headless, Gazebo Harmonic), the
# Gazebo /clock bridge and the developer smoke-route node, records everything under
# data/runs/sim01-<UTC timestamp>/ (git-ignored), then tears every process down.
# The smoke route is a developer tool without ARGUS mission authority.
#
# Prerequisites (outside Git, see docs/evidence/m1-sim01.md):
#   $ARGUS_DEPS/PX4-Autopilot (v1.17.0, built with GZ_DISTRO=harmonic make px4_sitl)
#   $ARGUS_DEPS/xrce-install/bin/MicroXRCEAgent (v2.4.3)
#   $ARGUS_DEPS/ws_px4/install (px4_msgs, pinned commit)
#   runtime/ros2_ws/install (argus_bringup)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}"
PX4_DIR="$DEPS/PX4-Autopilot"
PX4_BUILD="$PX4_DIR/build/px4_sitl_default"
AGENT="$DEPS/xrce-install/bin/MicroXRCEAgent"
NAMESPACE="uav_1"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN="${ARGUS_RUN_DIR:-$ROOT/data/runs/sim01-$STAMP}"
PROCESS_PATTERN='MicroXRCEAgent|bin/px4|gz sim|parameter_bridge|sitl_smoke_route|ros2 bag record'

mkdir -p "$RUN/px4-rootfs"
exec > >(tee -a "$RUN/sitl_smoke.log") 2>&1
echo "[smoke] run directory: $RUN"

stop_stack() {
  pkill -INT -f "$PROCESS_PATTERN" 2>/dev/null || true
  for _ in $(seq 1 20); do
    pgrep -f "$PROCESS_PATTERN" >/dev/null || return 0
    sleep 0.5
  done
  pkill -KILL -f "$PROCESS_PATTERN" 2>/dev/null || true
}

finish() {
  local status=$?
  echo "[smoke] tearing down (exit $status)"
  stop_stack
  (cd "$RUN" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS) || true
  echo "[smoke] artifacts: $RUN"
  exit "$status"
}

# --- clean process state ------------------------------------------------------------------
if pgrep -fa "$PROCESS_PATTERN"; then
  echo "[smoke] stopping stale simulator processes listed above"
fi
stop_stack
if pgrep -f "$PROCESS_PATTERN" >/dev/null; then
  echo "[smoke] stale processes survived; refusing to start" >&2
  exit 1
fi
trap finish EXIT

# --- environment --------------------------------------------------------------------------
set +u
source /opt/ros/jazzy/setup.bash
source "$DEPS/ws_px4/install/setup.bash"
source "$ROOT/runtime/ros2_ws/install/setup.bash"
set -u
# shellcheck source=simulation/scripts/gz_harmonic_env.sh
source "$ROOT/simulation/scripts/gz_harmonic_env.sh"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-0}"

{
  echo "recorded_utc=$STAMP"
  echo "argus_commit=$(git -C "$ROOT" rev-parse HEAD)$(git -C "$ROOT" diff --quiet || echo '-dirty')"
  echo "px4=$(git -C "$PX4_DIR" describe --tags --exact-match) $(git -C "$PX4_DIR" rev-parse HEAD)"
  echo "xrce_agent=$(git -C "$DEPS/Micro-XRCE-DDS-Agent" describe --tags --exact-match) $(git -C "$DEPS/Micro-XRCE-DDS-Agent" rev-parse HEAD)"
  echo "px4_msgs=$(git -C "$DEPS/ws_px4/src/px4_msgs" rev-parse HEAD)"
  echo "gz_sim_versions=$(gz sim --versions | tr '\n' ' ')"
  echo "GZ_CONFIG_PATH=$GZ_CONFIG_PATH"
  dpkg-query -W -f='${Package}=${Version}\n' ros-jazzy-ros-base ros-jazzy-ros-gz-bridge \
    ros-jazzy-rosbag2-storage-mcap gz-harmonic gz-sim8-cli gz-jetty 2>/dev/null || true
  echo "kernel=$(uname -r)"
  echo "cpus=$(nproc)"
  free -m | awk '/Mem:/ {print "mem_total_mb=" $2 " mem_available_mb=" $7}'
  nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null | sed 's/^/gpu=/' || true
} > "$RUN/env.txt"
cat "$RUN/env.txt"

# --- bring up -----------------------------------------------------------------------------
"$AGENT" udp4 -p 8888 > "$RUN/agent.log" 2>&1 &
echo "[smoke] agent pid $!"

(
  cd "$RUN/px4-rootfs"
  env PX4_SIM_MODEL=gz_x500 GZ_IP=127.0.0.1 HEADLESS=1 \
    PX4_UXRCE_DDS_NS="$NAMESPACE" PX4_PARAM_UXRCE_DDS_SYNCT=0 \
    "$PX4_BUILD/bin/px4" -d -w "$RUN/px4-rootfs" "$PX4_BUILD/etc"
) > "$RUN/px4.log" 2>&1 &
echo "[smoke] px4 pid $!"

echo "[smoke] waiting for PX4 telemetry on /$NAMESPACE/fmu/out/vehicle_status_v1"
for _ in $(seq 1 120); do
  ros2 topic list 2>/dev/null | grep -qx "/$NAMESPACE/fmu/out/vehicle_status_v1" && break
  sleep 1
done
ros2 topic list | grep -qx "/$NAMESPACE/fmu/out/vehicle_status_v1" || {
  echo "[smoke] PX4 DDS topics never appeared; see px4.log and agent.log" >&2
  exit 1
}

ros2 bag record -s mcap -o "$RUN/bag" \
  /clock \
  "/$NAMESPACE/fmu/out/vehicle_status_v1" \
  "/$NAMESPACE/fmu/out/vehicle_local_position_v1" \
  "/$NAMESPACE/fmu/out/vehicle_land_detected" \
  "/$NAMESPACE/fmu/out/timesync_status" \
  "/$NAMESPACE/fmu/in/offboard_control_mode" \
  "/$NAMESPACE/fmu/in/trajectory_setpoint" \
  "/$NAMESPACE/fmu/in/vehicle_command" > "$RUN/bag.log" 2>&1 &
echo "[smoke] bag pid $!"

set +e
ros2 launch argus_bringup sitl_smoke.launch.py \
  route_file:="$ROOT/simulation/configs/sitl_smoke_route.yaml" \
  bridge_config:="$ROOT/simulation/configs/gz_bridge_clock.yaml" \
  run_dir:="$RUN/route" \
  px4_namespace:="/$NAMESPACE"
route_status=$?
set -e

sleep 2 # let the bag flush the final landed/disarmed samples
mkdir -p "$RUN/ulog"
find "$RUN/px4-rootfs/log" -name '*.ulg' -exec cp {} "$RUN/ulog/" \; 2>/dev/null || true
echo "[smoke] route exit status: $route_status"
[[ -f "$RUN/route/summary.json" ]] && cat "$RUN/route/summary.json"
exit "$route_status"
