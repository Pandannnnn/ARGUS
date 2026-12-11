#!/usr/bin/env bash
# M1-EXE01 (#19) real SITL scenario: backend-authorized flight through the ARGUS executor.
#
#   bash simulation/scripts/sitl_executor.sh happy|duplicate|restart|backend|abort|console
#
# Starts Micro-XRCE-DDS-Agent, PX4 v1.17.0 SITL (gz_x500, headless, Gazebo Harmonic), the
# Gazebo /clock bridge and a bag recorder, then hands over to executor_scenario.py, which
# runs a scratch backend (database, keys and logs inside the run directory), creates,
# approves and dispatches a demo-zone-a mission, runs the executor and applies the scenario
# (restart, outage or abort). Everything is recorded under data/runs/exe01-<scenario>-<UTC>/
# (git-ignored) and every started process is torn down.
#
# Prerequisites as for sitl_smoke.sh (see docs/evidence/m1-sim01.md), plus
# runtime/ros2_ws/install with argus_executor built, and `uv sync` for the backend.
# ARGUS_EXECUTOR_TIMEOUT_S (default 900) bounds the scenario in wall-clock seconds.
# PX4_GZ_WORLD picks the Gazebo world (default: PX4's empty `default`); a name with a file in
# simulation/worlds/ (e.g. argus_flood, the visual-only flood scene) loads that file.
# ARGUS_GZ_WORLDS_DIR points at another folder, e.g. a generated flood scene (M2-FLD01):
#   ARGUS_GZ_WORLDS_DIR=data/scenes/flood-dev-a/baseline PX4_GZ_WORLD=flood_dev_a_baseline
# M2-RES01 (#85): every run records machine.json, resources.jsonl (about 1 Hz) and
# resources-summary.{json,md}. ARGUS_RESOURCE_SAMPLER=0 turns the sampler off. Rendering uses the
# GPU from gpu_render_env.sh (ARGUS_RENDER_ADAPTER=NVIDIA by default; AMD or cpu).
# ARGUS_VEHICLE=x500_stereo (M2-CAM01) flies the stereo RGB + IMU rig from simulation/models/ on
# PX4's stock x500 airframe and bridges its topics to ROS 2; ARGUS_RECORD_STEREO=1 also bags them (zstd_fast).
# #73: in console mode px4_watchdog.py watches for PX4's interval-task stall (stale battery_status)
# and, once the UAV is landed, disarmed and idle, writes control/px4-restart; this script then
# restarts PX4 (and with it Gazebo) and asks executor_scenario.py to restart the executor.
# ARGUS_PX4_WATCHDOG=0 turns it off.
# In external mode, ARGUS_EXECUTOR_LAUNCH_ARGS adds name:=value executor launch arguments, e.g. #95's
# observation journal folders (M2-QA01, #101).
set -euo pipefail

SCENARIO="${1:?usage: sitl_executor.sh happy|duplicate|restart|backend|abort|console|external}"
case "$SCENARIO" in happy|duplicate|restart|backend|abort|console|external) ;; *) echo 'Unknown scenario' >&2; exit 2 ;; esac
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}"
PX4_DIR="$DEPS/PX4-Autopilot"
PX4_BUILD="$PX4_DIR/build/px4_sitl_default"
AGENT="$DEPS/xrce-install/bin/MicroXRCEAgent"
NAMESPACE="uav_1"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN="${ARGUS_RUN_DIR:-$ROOT/data/runs/exe01-$SCENARIO-$STAMP}"
TIMEOUT_S="${ARGUS_EXECUTOR_TIMEOUT_S:-900}"
WORLD="${PX4_GZ_WORLD:-default}"
VEHICLE="${ARGUS_VEHICLE:-x500}"
case "$VEHICLE" in x500|x500_stereo) ;; *) echo "Unknown ARGUS_VEHICLE: $VEHICLE" >&2; exit 2 ;; esac
WORLDS_DIR="$(cd "${ARGUS_GZ_WORLDS_DIR:-simulation/worlds}" 2>/dev/null && pwd || echo "$ROOT/simulation/worlds")"
[[ -n "${ARGUS_GZ_WORLDS_DIR:-}" && ! -f "$WORLDS_DIR/$WORLD.sdf" ]] && {
  echo "ARGUS_GZ_WORLDS_DIR has no $WORLD.sdf" >&2; exit 2; }
PROCESS_PATTERN='^([^ ]*/)?(MicroXRCEAgent|px4|parameter_bridge) |^(ruby [^ ]*/)?gz sim |^[^ ]*python3 [^ ]*/(sitl_smoke_route|executor|ros2 (bag record|launch argus_))'

mkdir -p "$RUN/px4-rootfs"
exec 3>&1 4>&2
exec > >(tee -a "$RUN/sitl_executor.log") 2>&1
LOG_TEE_PID=$!
echo "[exe01] scenario $SCENARIO, run directory: $RUN"

STARTED_GROUPS=()
BAG_PID=""
CONSOLE_PID=""

start_group() { # start_group <log file> <command...>
  local log="$1"
  shift
  setsid "$@" > "$log" 2>&1 &
  STARTED_GROUPS+=("$!")
  LAST_GROUP=$!
  # setsid may not have run yet when ps looks; give it a moment before refusing.
  for _ in $(seq 1 20); do
    [[ "$(ps -o pgid= -p "$LAST_GROUP" 2>/dev/null | tr -d ' ')" == "$LAST_GROUP" ]] && break
    sleep 0.05
  done
  if [[ "$(ps -o pgid= -p "$LAST_GROUP" 2>/dev/null | tr -d ' ')" != "$LAST_GROUP" ]]; then
    echo "[exe01] $1 did not start in its own process group; run this script with bash" >&2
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
    group_alive "$group" && kill -KILL -- "-$group" 2>/dev/null || true
  done
}

stop_bag() {
  [[ -n "$BAG_PID" ]] && kill -0 "$BAG_PID" 2>/dev/null || return 0
  kill -TERM "$BAG_PID" 2>/dev/null || true
  for _ in $(seq 1 60); do
    kill -0 "$BAG_PID" 2>/dev/null || return 0
    sleep 0.5
  done
  echo "[exe01] WARNING: bag recorder did not stop within 30 s" >&2
}

finish() {
  local status=$?
  echo "[exe01] tearing down (exit $status)"
  # A background wait lets Bash handle TERM immediately. Forward it to the console
  # before stopping the recorder/PX4 so ros2 launch can shut down its executor.
  if [[ -n "$CONSOLE_PID" ]] && kill -0 "$CONSOLE_PID" 2>/dev/null; then
    kill -TERM "$CONSOLE_PID" 2>/dev/null || true
    wait "$CONSOLE_PID" || true
  fi
  stop_bag
  stop_stack
  if [[ -s "$RUN/resources.jsonl" ]]; then
    python3 "$ROOT/simulation/scripts/resource_sampler.py" --summarize "$RUN" \
      > "$RUN/resources-summary.md" 2>&1 || true
  fi
  mkdir -p "$RUN/ulog"
  find "$RUN/px4-rootfs/log" -name '*.ulg' -exec cp {} "$RUN/ulog/" \; 2>/dev/null || true
  echo "[exe01] artifacts: $RUN"
  exec >&3 2>&4
  for _ in $(seq 1 50); do
    kill -0 "$LOG_TEE_PID" 2>/dev/null || break
    sleep 0.1
  done
  (cd "$RUN" && find . -type f ! -name SHA256SUMS ! -name '*.sqlite*' ! -name '*.db*' -print0 \
    | sort -z | xargs -0 sha256sum > SHA256SUMS) || true
  exit "$status"
}

if pgrep -fa "$PROCESS_PATTERN"; then
  echo "[exe01] refusing to start: the simulator processes listed above are already running." >&2
  exit 1
fi
trap finish EXIT
trap 'echo "[exe01] interrupted"; exit 130' INT
trap 'echo "[exe01] terminated"; exit 143' TERM

set +u
source /opt/ros/jazzy/setup.bash
source "$DEPS/ws_px4/install/setup.bash"
source "${ARGUS_ROS_INSTALL:-$ROOT/runtime/ros2_ws/install}/setup.bash"
set -u
# shellcheck source=simulation/scripts/gz_harmonic_env.sh
source "$ROOT/simulation/scripts/gz_harmonic_env.sh"
# shellcheck source=simulation/scripts/gpu_render_env.sh
source "$ROOT/simulation/scripts/gpu_render_env.sh"
# Keep Gazebo discovery on loopback for PX4, Gazebo, and the ROS bridges.
# WSL mirrored networking can carry discovery from other interfaces onto Wi-Fi.
export GZ_IP=127.0.0.1
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-0}"
# Everything runs on this host. Shared-memory-only Fast DDS transport (for the XRCE agent and
# every ROS 2 process) keeps discovery working when the host network drops multicast, e.g.
# WSL mirrored networking on some Wi-Fi networks, where UDP discovery finds no PX4 topics.
export FASTDDS_BUILTIN_TRANSPORTS="${FASTDDS_BUILTIN_TRANSPORTS:-SHM}"
timeout 20 ros2 daemon stop > /dev/null 2>&1 || true

read -r PIN_PX4 PIN_AGENT PIN_PX4_MSGS < <(python3 -c '
import json, sys
pins = json.load(open(sys.argv[1]))
print(pins["px4"]["commit"], pins["micro_xrce_dds_agent"]["commit"], pins["px4_msgs"]["commit"])
' "$ROOT/dependencies/simulation-candidate.json")
require_pin() {
  local actual
  actual="$(git -C "$2" rev-parse HEAD)"
  if [[ "$actual" != "$3" ]]; then
    echo "[exe01] $1 is at $actual; dependencies/simulation-candidate.json pins $3" >&2
    exit 1
  fi
}
require_pin PX4-Autopilot "$PX4_DIR" "$PIN_PX4"
require_pin Micro-XRCE-DDS-Agent "$DEPS/Micro-XRCE-DDS-Agent" "$PIN_AGENT"
require_pin px4_msgs "$DEPS/ws_px4/src/px4_msgs" "$PIN_PX4_MSGS"
{
  echo "recorded_utc=$STAMP"
  echo "scenario=$SCENARIO"
  echo "gz_world=$WORLD gz_worlds_dir=$WORLDS_DIR vehicle=$VEHICLE"
  echo "argus_commit=$(git -C "$ROOT" rev-parse HEAD)$(git -C "$ROOT" diff HEAD --quiet || echo '-dirty')"
  echo "px4=$(git -C "$PX4_DIR" describe --tags --exact-match) $(git -C "$PX4_DIR" rev-parse HEAD)"
  echo "xrce_agent=$(git -C "$DEPS/Micro-XRCE-DDS-Agent" rev-parse HEAD)"
  echo "px4_msgs=$(git -C "$DEPS/ws_px4/src/px4_msgs" rev-parse HEAD)"
  echo "gz_sim_versions=$(gz sim --versions | tr '\n' ' ')"
  echo "kernel=$(uname -r) cpus=$(nproc)"
  echo "ROS_DOMAIN_ID=$ROS_DOMAIN_ID FASTDDS_BUILTIN_TRANSPORTS=$FASTDDS_BUILTIN_TRANSPORTS"
  echo "render_adapter=$ARGUS_RENDER_ADAPTER GALLIUM_DRIVER=${GALLIUM_DRIVER:-} LIBGL_ALWAYS_SOFTWARE=${LIBGL_ALWAYS_SOFTWARE:-}"
} > "$RUN/env.txt"
cat "$RUN/env.txt"
python3 "$ROOT/simulation/scripts/machine_inventory.py" --out "$RUN/machine.json" > /dev/null 2>&1 \
  || echo "[exe01] WARNING: machine inventory failed; see machine_inventory.py" >&2

start_group "$RUN/agent.log" env \
  LD_LIBRARY_PATH="$DEPS/xrce-install/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  "$AGENT" udp4 -p 8888
# Same parameter deviations as M1-SIM01: UXRCE_DDS_SYNCT=0 (simulation-clock timestamps) and
# NAV_DLL_ACT=0 (no MAVLink GCS). PX4 failsafes, including offboard loss, keep their defaults.
cp "$PX4_BUILD/rootfs/gz_env.sh" "$RUN/px4-rootfs/gz_env.sh"
if [ -f "$WORLDS_DIR/$WORLD.sdf" ]; then
  # px4-rc.gzsim sources gz_env.sh and loads $PX4_GZ_WORLDS/$PX4_GZ_WORLD.sdf.
  echo "export PX4_GZ_WORLDS=$WORLDS_DIR" >> "$RUN/px4-rootfs/gz_env.sh"
fi
# Camera sensors render inside the Gazebo server. PX4's server.config names the engine `ogre2`,
# which resolves to Gazebo Jetty's plugin when Jetty is also installed and crashes the sensors;
# this run's copy names the Harmonic plugin explicitly. PX4's own file stays unchanged.
if [[ -n "${ARGUS_GZ_RENDER_PLUGIN:-}" ]]; then
  sed "s|<render_engine>ogre2</render_engine>|<render_engine>$ARGUS_GZ_RENDER_PLUGIN</render_engine>|" \
    "$PX4_DIR/src/modules/simulation/gz_bridge/server.config" > "$RUN/px4-rootfs/server.config"
  echo "export GZ_SIM_SERVER_CONFIG_PATH=$RUN/px4-rootfs/server.config" >> "$RUN/px4-rootfs/gz_env.sh"
fi
PX4_VEHICLE_ENV=(PX4_SIM_MODEL=gz_x500)
if [[ "$VEHICLE" == x500_stereo ]]; then
  # PX4 spawns $PX4_GZ_MODELS/<model>/model.sdf; the model includes the stock x500 by name, which
  # Gazebo still finds on its resource path. The x500 airframe (4001) keeps PX4's parameters.
  {
    echo "export PX4_GZ_MODELS=$ROOT/simulation/models"
    echo "export GZ_SIM_RESOURCE_PATH=\$GZ_SIM_RESOURCE_PATH:$ROOT/simulation/models"
  } >> "$RUN/px4-rootfs/gz_env.sh"
  PX4_VEHICLE_ENV=(PX4_SIM_MODEL=gz_x500_stereo PX4_SYS_AUTOSTART=4001)
  cp "$ROOT/simulation/models/x500_stereo/calibration.json" "$RUN/calibration.json"
fi
# ROS's ros_gz packages may bundle their own Gazebo libraries (/opt/ros/<distro>/opt/gz_*_vendor)
# and put them first on LD_LIBRARY_PATH. PX4 starts the system Gazebo Harmonic build (the pinned
# 8.15.0, transport 13.7.0) and queries it with `gz service`; with a differing bundled copy first
# (e.g. transport 13.6.0 in the amd64 simulation image) those binaries fail on undefined symbols
# and PX4 times out waiting for the world. PX4 therefore runs without the bundled copies; on a
# native host without them this changes nothing. The ROS processes keep their environment.
PX4_LD_LIBRARY_PATH="$(tr ':' '\n' <<<"${LD_LIBRARY_PATH:-}" | grep -v '^/opt/ros/[^/]*/opt/gz_' | paste -sd: -)"
start_px4() { # start_px4 <log file>: PX4 SITL (which starts Gazebo), then the ARGUS parameters
  start_group "$1" env -C "$RUN/px4-rootfs" \
    LD_LIBRARY_PATH="$PX4_LD_LIBRARY_PATH" \
    "${PX4_VEHICLE_ENV[@]}" PX4_GZ_WORLD="$WORLD" HEADLESS=1 \
    PX4_UXRCE_DDS_NS="$NAMESPACE" PX4_PARAM_UXRCE_DDS_SYNCT=0 \
    "$PX4_BUILD/bin/px4" -d -w "$RUN/px4-rootfs" "$PX4_BUILD/etc"
  PX4_GROUP=$LAST_GROUP

  # Bounded and daemon-free: a stale ROS 2 CLI daemon (e.g. after a network change) can make
  # `ros2 topic list` hang forever.
  topics() { timeout 20 ros2 topic list --no-daemon --spin-time 5 2>/dev/null; }
  echo "[exe01] waiting for PX4 telemetry on /$NAMESPACE/fmu/out/vehicle_status_v1"
  for _ in $(seq 1 60); do
    topics | grep -qx "/$NAMESPACE/fmu/out/vehicle_status_v1" && break
    sleep 1
  done
  topics | grep -qx "/$NAMESPACE/fmu/out/vehicle_status_v1" || {
    echo "[exe01] PX4 DDS topics never appeared; see $1 and agent.log" >&2
    exit 1
  }
  for _ in $(seq 1 60); do
    grep -q 'Startup script returned successfully' "$1" && break
    sleep 1
  done
  (
    cd "$RUN/px4-rootfs"
    "$PX4_BUILD/bin/px4-param" set NAV_DLL_ACT 0
    # Log from arming to disarming only, so ulogs stay per-flight (SITL's SDLOG_MODE 1 logs from
    # boot: an idle stack closed a ~300 MB ulog at the first disarm). Tried against the stall of
    # PX4's timer-driven tasks after a landing (#73); it does not prevent it. The logger reads its
    # mode only when it starts (rc.logging), hence the restart without -e.
    "$PX4_BUILD/bin/px4-param" set SDLOG_MODE 0
    "$PX4_BUILD/bin/px4-logger" stop
    "$PX4_BUILD/bin/px4-logger" start -b 1000 -t -p ekf2_timestamps
    for name in NAV_DLL_ACT COM_OBL_RC_ACT COM_OF_LOSS_T UXRCE_DDS_SYNCT COM_DISARM_LAND SDLOG_MODE; do
      "$PX4_BUILD/bin/px4-param" show -q "$name" | sed "s/^/$name=/"
    done
  ) > "$RUN/px4-params.txt" 2>&1
  cat "$RUN/px4-params.txt"
  grep -qx 'NAV_DLL_ACT=0' "$RUN/px4-params.txt" || {
    echo "[exe01] could not apply NAV_DLL_ACT=0" >&2
    exit 1
  }
  grep -qx 'SDLOG_MODE=0' "$RUN/px4-params.txt" || {
    echo "[exe01] could not apply SDLOG_MODE=0" >&2
    exit 1
  }
}

# #73: PX4 SITL's interval-scheduled work can stall after a landing (Battery unhealthy, no further
# arming). In console mode px4_watchdog.py asks for a restart only while the vehicle is landed,
# disarmed and idle; this restarts PX4 and Gazebo, then the console restarts the executor, which
# resumes from its journal. The backend, dashboard and recorded run stay up.
PX4_RESTARTS=0
restart_px4() {
  PX4_RESTARTS=$((PX4_RESTARTS + 1))
  local log="$RUN/px4-restarts/restarts.log"
  mkdir -p "$RUN/px4-restarts"
  echo "$(date -u +%FT%TZ) restart $PX4_RESTARTS requested: $(cat "$RUN/control/px4-restart" 2>/dev/null)" >> "$log"
  kill -TERM -- "-$PX4_GROUP" 2>/dev/null || true
  for _ in $(seq 1 40); do group_alive "$PX4_GROUP" || break; sleep 0.5; done
  group_alive "$PX4_GROUP" && kill -KILL -- "-$PX4_GROUP" 2>/dev/null || true
  start_px4 "$RUN/px4-restart-$PX4_RESTARTS.log"
  : > "$RUN/control/restart-executor"
  # Longer than executor_scenario.py's 180 s wait for the restarted executor's telemetry.
  for _ in $(seq 1 420); do [[ -e "$RUN/control/restart-executor" ]] || break; sleep 0.5; done
  rm -f "$RUN/control/px4-restart"
  echo "$(date -u +%FT%TZ) restart $PX4_RESTARTS done (px4 group $PX4_GROUP; executor $([[ -e "$RUN/control/restart-executor" ]] && echo 'not confirmed' || echo restarted))" >> "$log"
}

start_px4 "$RUN/px4.log"

if [[ "${ARGUS_RESOURCE_SAMPLER:-1}" != 0 ]]; then
  # Its `gz topic` call needs the system Gazebo libraries, as PX4 does (see above).
  start_group "$RUN/resource-sampler.log" env LD_LIBRARY_PATH="$PX4_LD_LIBRARY_PATH" \
    python3 "$ROOT/simulation/scripts/resource_sampler.py" --run "$RUN" \
    --px4-rootfs "$RUN/px4-rootfs" --px4-bin "$PX4_BUILD/bin"
fi
if [[ "$SCENARIO" == console && "${ARGUS_PX4_WATCHDOG:-1}" != 0 ]]; then
  start_group "$RUN/px4-watchdog.log" env LD_LIBRARY_PATH="$PX4_LD_LIBRARY_PATH" python3 "$ROOT/simulation/scripts/px4_watchdog.py" --run "$RUN" \
    --px4-rootfs "$RUN/px4-rootfs" --px4-bin "$PX4_BUILD/bin"
fi
start_group "$RUN/clock-bridge.log" ros2 run ros_gz_bridge parameter_bridge \
  --ros-args -p config_file:="$ROOT/simulation/configs/gz_bridge_clock.yaml"
STEREO_TOPICS=()
if [[ "$VEHICLE" == x500_stereo ]]; then
  start_group "$RUN/stereo-bridge.log" ros2 run ros_gz_bridge parameter_bridge \
    --ros-args -p config_file:="$ROOT/simulation/configs/gz_bridge_stereo.yaml"
  if [[ "${ARGUS_RECORD_STEREO:-0}" == 1 ]]; then
    mapfile -t STEREO_TOPICS < <(python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1]))["topics"].values()))' \
      "$ROOT/simulation/models/x500_stereo/calibration.json")
  fi
fi
# Raw stereo goes to disk losslessly zstd-compressed (M5-REP01 owner decision): uncompressed it
# is about 37 MB/s and has stalled WSL. Without stereo the bag stays as before.
BAG_STORAGE=()
if ((${#STEREO_TOPICS[@]})); then BAG_STORAGE=(--storage-preset-profile zstd_fast); fi
start_group "$RUN/bag.log" ros2 bag record -s mcap "${BAG_STORAGE[@]}" -o "$RUN/bag" \
  "${STEREO_TOPICS[@]}" \
  /clock \
  "/$NAMESPACE/fmu/out/vehicle_status_v1" \
  "/$NAMESPACE/fmu/out/vehicle_local_position_v1" \
  "/$NAMESPACE/fmu/out/vehicle_land_detected" \
  "/$NAMESPACE/fmu/out/battery_status_v1" \
  "/$NAMESPACE/fmu/in/offboard_control_mode" \
  "/$NAMESPACE/fmu/in/trajectory_setpoint" \
  "/$NAMESPACE/fmu/in/vehicle_command"
BAG_PID=$LAST_GROUP

set +e
if [[ "$SCENARIO" == external ]]; then
  # Compose owns the backend. No scratch backend, mission creation or approval here.
  export ARGUS_SIMULATION_PIDS="${STARTED_GROUPS[*]}"
  python3 "$ROOT/docker/simulation-console.py" --run "$RUN" &
  CONSOLE_PID=$!
  wait "$CONSOLE_PID"
  status=$?
else
  timeout --signal=TERM "$TIMEOUT_S" python3 "$ROOT/simulation/scripts/executor_scenario.py" \
    --scenario "$SCENARIO" --run "$RUN" --namespace "/$NAMESPACE" &
  CONSOLE_PID=$!
  while kill -0 "$CONSOLE_PID" 2>/dev/null; do
    [[ -e "$RUN/control/px4-restart" ]] && restart_px4
    sleep 1
  done
  wait "$CONSOLE_PID"
  status=$?
fi
set -e
# ARGUS_HOLD_AFTER_S (default 2) keeps the stack up after the scenario, e.g. so an external raw
# recorder (M5-REP01, #89) can stop after landing and observe the simulator before teardown.
sleep "${ARGUS_HOLD_AFTER_S:-2}"
stop_bag
[[ -f "$RUN/bag/metadata.yaml" ]] && ros2 bag info "$RUN/bag" > "$RUN/bag-info.txt"
[[ -f "$RUN/summary.json" ]] && cat "$RUN/summary.json"
echo "[exe01] RESULT: $([[ $status -eq 0 ]] && echo passed || echo "failed ($status)")"
exit "$status"
