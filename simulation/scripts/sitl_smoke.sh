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
# The source checkouts must match the commits pinned in dependencies/simulation-candidate.json.
# ARGUS_SMOKE_TIMEOUT_S (default 600) bounds the route flight in wall-clock seconds, so a run
# whose simulation clock never starts or stalls still ends with a recorded failure.
# ARGUS_SMOKE_ROUTE (default simulation/configs/sitl_smoke_route.yaml) selects the route file,
# e.g. one written by `argus-admin routes export-smoke`; it is copied into the run directory.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}"
PX4_DIR="$DEPS/PX4-Autopilot"
PX4_BUILD="$PX4_DIR/build/px4_sitl_default"
AGENT="$DEPS/xrce-install/bin/MicroXRCEAgent"
NAMESPACE="uav_1"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN="${ARGUS_RUN_DIR:-$ROOT/data/runs/sim01-$STAMP}"
ROUTE_TIMEOUT_S="${ARGUS_SMOKE_TIMEOUT_S:-600}"
ROUTE_FILE="$(realpath "${ARGUS_SMOKE_ROUTE:-$ROOT/simulation/configs/sitl_smoke_route.yaml}")"
# Used only to detect a conflicting simulator stack before starting; this script never kills
# processes it did not start. Anchored so a shell merely mentioning these names never matches.
PROCESS_PATTERN='^([^ ]*/)?(MicroXRCEAgent|px4|parameter_bridge) |^(ruby [^ ]*/)?gz sim |^[^ ]*python3 [^ ]*/(sitl_smoke_route|ros2 (bag record|launch argus_bringup))'

mkdir -p "$RUN/px4-rootfs"
cp "$ROUTE_FILE" "$RUN/route.yaml"
exec 3>&1 4>&2 # the terminal, restored at teardown so the log can be closed before checksums
exec > >(tee -a "$RUN/sitl_smoke.log") 2>&1
LOG_TEE_PID=$!
echo "[smoke] run directory: $RUN"

# Every component starts in its own process group (setsid), so teardown signals exactly the
# processes this run started, including children such as the Gazebo server spawned by PX4.
STARTED_GROUPS=()
BAG_PID=""

start_group() { # start_group <log file> <command...>
  local log="$1"
  shift
  setsid "$@" > "$log" 2>&1 &
  STARTED_GROUPS+=("$!")
  LAST_GROUP=$!
  # Without job control (normal script execution) setsid execs in place, so $! leads its
  # own process group. Refuse to continue if that assumption ever fails.
  if [[ "$(ps -o pgid= -p "$LAST_GROUP" 2>/dev/null | tr -d ' ')" != "$LAST_GROUP" ]]; then
    echo "[smoke] $1 did not start in its own process group; run this script with bash" >&2
    exit 1
  fi
}

group_alive() { kill -0 -- "-$1" 2>/dev/null; }

stop_stack() {
  local group
  for group in "${STARTED_GROUPS[@]}"; do
    kill -TERM -- "-$group" 2>/dev/null || true
  done
  for _ in $(seq 1 20); do
    local alive=0
    for group in "${STARTED_GROUPS[@]}"; do
      group_alive "$group" && alive=1
    done
    [[ $alive -eq 0 ]] && return 0
    sleep 0.5
  done
  for group in "${STARTED_GROUPS[@]}"; do
    if group_alive "$group"; then
      echo "[smoke] WARNING: process group $group ignored SIGTERM; sending SIGKILL" >&2
      kill -KILL -- "-$group" 2>/dev/null || true
    fi
  done
}

stop_bag() {
  # Stop the recorder first and let it write the MCAP footer and metadata.yaml.
  # SIGTERM, not SIGINT: background jobs of a non-interactive shell ignore SIGINT.
  [[ -n "$BAG_PID" ]] && kill -0 "$BAG_PID" 2>/dev/null || return 0
  kill -TERM "$BAG_PID" 2>/dev/null || true
  for _ in $(seq 1 60); do
    kill -0 "$BAG_PID" 2>/dev/null || return 0
    sleep 0.5
  done
  echo "[smoke] WARNING: bag recorder did not stop within 30 s" >&2
}

finish() {
  local status=$?
  echo "[smoke] tearing down (exit $status)"
  stop_bag
  stop_stack
  echo "[smoke] artifacts: $RUN"
  # Close the log pipe and let tee drain it, so sitl_smoke.log is final when checksummed.
  exec >&3 2>&4
  for _ in $(seq 1 50); do
    kill -0 "$LOG_TEE_PID" 2>/dev/null || break
    sleep 0.1
  done
  (cd "$RUN" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS) || true
  exit "$status"
}

# --- clean process state ------------------------------------------------------------------
if pgrep -fa "$PROCESS_PATTERN"; then
  echo "[smoke] refusing to start: the simulator processes listed above are already running." >&2
  echo "[smoke] Stop them yourself (they may belong to another session) and retry." >&2
  exit 1
fi
trap finish EXIT
trap 'echo "[smoke] interrupted"; exit 130' INT
trap 'echo "[smoke] terminated"; exit 143' TERM

# --- environment --------------------------------------------------------------------------
set +u
source /opt/ros/jazzy/setup.bash
source "$DEPS/ws_px4/install/setup.bash"
source "$ROOT/runtime/ros2_ws/install/setup.bash"
set -u
# shellcheck source=simulation/scripts/gz_harmonic_env.sh
source "$ROOT/simulation/scripts/gz_harmonic_env.sh"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-0}"

# --- pinned sources -----------------------------------------------------------------------
read -r PIN_PX4 PIN_AGENT PIN_PX4_MSGS < <(python3 -c '
import json, sys
pins = json.load(open(sys.argv[1]))
print(pins["px4"]["commit"], pins["micro_xrce_dds_agent"]["commit"], pins["px4_msgs"]["commit"])
' "$ROOT/dependencies/simulation-candidate.json")
require_pin() { # require_pin <name> <checkout> <pinned commit>
  local actual
  actual="$(git -C "$2" rev-parse HEAD)"
  if [[ "$actual" != "$3" ]]; then
    echo "[smoke] $1 is at $actual; dependencies/simulation-candidate.json pins $3" >&2
    exit 1
  fi
}
require_pin PX4-Autopilot "$PX4_DIR" "$PIN_PX4"
require_pin Micro-XRCE-DDS-Agent "$DEPS/Micro-XRCE-DDS-Agent" "$PIN_AGENT"
require_pin px4_msgs "$DEPS/ws_px4/src/px4_msgs" "$PIN_PX4_MSGS"

{
  echo "recorded_utc=$STAMP"
  echo "argus_commit=$(git -C "$ROOT" rev-parse HEAD)$(git -C "$ROOT" diff HEAD --quiet || echo '-dirty')"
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
start_group "$RUN/agent.log" env \
  LD_LIBRARY_PATH="$DEPS/xrce-install/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  "$AGENT" udp4 -p 8888
echo "[smoke] agent process group $LAST_GROUP"

# Parameter deviations from the gz_x500 airframe defaults (recorded in the evidence):
#   UXRCE_DDS_SYNCT=0  keep PX4 message timestamps on the simulation clock.
#   NAV_DLL_ACT=0      ARGUS has no MAVLink ground-control station; the airframe's 2 (RTL on
#                      GCS link loss) blocks arming. The offboard-loss failsafe
#                      (COM_OBL_RC_ACT) and all other PX4 failsafes keep their defaults.
#                      Set at runtime below: an environment override equal to the built-in
#                      default (0) is not stored, so the airframe's set-default 2 would win.
# A fresh working directory per run gives clean parameters; PX4 sources gz_env.sh from it
# for the Gazebo world, model and plugin paths of this build.
cp "$PX4_BUILD/rootfs/gz_env.sh" "$RUN/px4-rootfs/gz_env.sh"
start_group "$RUN/px4.log" env -C "$RUN/px4-rootfs" \
  PX4_SIM_MODEL=gz_x500 GZ_IP=127.0.0.1 HEADLESS=1 \
  PX4_UXRCE_DDS_NS="$NAMESPACE" PX4_PARAM_UXRCE_DDS_SYNCT=0 \
  "$PX4_BUILD/bin/px4" -d -w "$RUN/px4-rootfs" "$PX4_BUILD/etc"
echo "[smoke] px4 process group $LAST_GROUP (includes the Gazebo server it spawns)"

echo "[smoke] waiting for PX4 telemetry on /$NAMESPACE/fmu/out/vehicle_status_v1"
for _ in $(seq 1 120); do
  ros2 topic list 2>/dev/null | grep -qx "/$NAMESPACE/fmu/out/vehicle_status_v1" && break
  sleep 1
done
ros2 topic list | grep -qx "/$NAMESPACE/fmu/out/vehicle_status_v1" || {
  echo "[smoke] PX4 DDS topics never appeared; see px4.log and agent.log" >&2
  exit 1
}

# DDS topics can appear before rcS has applied the airframe defaults; set runtime overrides
# only after PX4 reports that its startup script finished, or the airframe value wins.
for _ in $(seq 1 60); do
  grep -q 'Startup script returned successfully' "$RUN/px4.log" && break
  sleep 1
done
grep -q 'Startup script returned successfully' "$RUN/px4.log" || {
  echo "[smoke] PX4 startup script did not complete; see px4.log" >&2
  exit 1
}
(
  cd "$RUN/px4-rootfs"
  "$PX4_BUILD/bin/px4-param" set NAV_DLL_ACT 0
  for name in NAV_DLL_ACT COM_OBL_RC_ACT UXRCE_DDS_SYNCT COM_DISARM_LAND; do
    "$PX4_BUILD/bin/px4-param" show -q "$name" | sed "s/^/$name=/"
  done
) > "$RUN/px4-params.txt" 2>&1
cat "$RUN/px4-params.txt"
grep -qx 'NAV_DLL_ACT=0' "$RUN/px4-params.txt" || {
  echo "[smoke] could not apply NAV_DLL_ACT=0" >&2
  exit 1
}

start_group "$RUN/bag.log" ros2 bag record -s mcap -o "$RUN/bag" \
  /clock \
  "/$NAMESPACE/fmu/out/vehicle_status_v1" \
  "/$NAMESPACE/fmu/out/vehicle_local_position_v1" \
  "/$NAMESPACE/fmu/out/vehicle_land_detected" \
  "/$NAMESPACE/fmu/in/offboard_control_mode" \
  "/$NAMESPACE/fmu/in/trajectory_setpoint" \
  "/$NAMESPACE/fmu/in/vehicle_command"
BAG_PID=$LAST_GROUP
echo "[smoke] bag process group $BAG_PID"

start_group "$RUN/launch.log" ros2 launch argus_bringup sitl_smoke.launch.py \
  route_file:="$RUN/route.yaml" \
  bridge_config:="$ROOT/simulation/configs/gz_bridge_clock.yaml" \
  run_dir:="$RUN/route" \
  px4_namespace:="/$NAMESPACE"
LAUNCH_GROUP=$LAST_GROUP
echo "[smoke] route launch process group $LAUNCH_GROUP (log: launch.log, limit ${ROUTE_TIMEOUT_S} s)"
# Phase timeouts in the node use simulation time; this wall-clock bound covers a simulation
# clock that never starts or stalls. SIGTERM makes the node write an interrupted summary.
deadline=$((SECONDS + ROUTE_TIMEOUT_S))
timed_out=0
while kill -0 "$LAUNCH_GROUP" 2>/dev/null; do
  if ((SECONDS >= deadline)); then
    timed_out=1
    echo "[smoke] wall-clock limit of ${ROUTE_TIMEOUT_S} s reached; stopping the route launch" >&2
    echo "wall-clock limit of ${ROUTE_TIMEOUT_S} s reached" > "$RUN/WALL_CLOCK_TIMEOUT.txt"
    kill -TERM -- "-$LAUNCH_GROUP" 2>/dev/null || true
    for _ in $(seq 1 40); do
      kill -0 "$LAUNCH_GROUP" 2>/dev/null || break
      sleep 0.5
    done
    kill -KILL -- "-$LAUNCH_GROUP" 2>/dev/null || true
    break
  fi
  sleep 1
done
set +e
wait "$LAUNCH_GROUP"
route_status=$?
set -e
grep -E 'phase=|result=' "$RUN/launch.log" | sed 's/^.*\]: /[route] /' || true

sleep 2 # let the bag receive the final landed/disarmed samples
stop_bag
if [[ ! -f "$RUN/bag/metadata.yaml" ]]; then
  echo "[smoke] bag metadata missing; recording is incomplete" >&2
  exit 1
fi
ros2 bag info "$RUN/bag" > "$RUN/bag-info.txt"
mkdir -p "$RUN/ulog"
find "$RUN/px4-rootfs/log" -name '*.ulg' -exec cp {} "$RUN/ulog/" \; 2>/dev/null || true
echo "[smoke] route launch exit status: $route_status"
# ros2 launch can exit 0 after a failed node, so the route summary decides the result.
if [[ -f "$RUN/route/summary.json" ]]; then
  cat "$RUN/route/summary.json"
  result="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["result"])' "$RUN/route/summary.json")"
else
  result="missing_summary"
fi
((timed_out)) && result="$result (wall-clock timeout)"
echo "[smoke] RESULT: $result"
[[ "$result" == "passed" ]]
