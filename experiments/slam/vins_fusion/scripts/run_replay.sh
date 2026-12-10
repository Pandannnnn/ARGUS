#!/usr/bin/env bash
# M2-VIN01 (#99): run VINS-Fusion stereo-inertial (+ loop_fusion) and the ARGUS adapter on a
# #89 recording replayed at 1x in ROS domain 89.
#
#   experiments/slam/vins_fusion/scripts/run_replay.sh <archive> <run-name> [options]
#     --odometry-only   VINS without loop_fusion (the history-admission refusal case)
#     --diagnostic      replay a labelled non-accepted copy (the derived camera-fault tests)
#
# Nothing here starts a simulator, PX4 or a mission component: raw_replay.py publishes the
# recorded bytes and VINS consumes only the allowlisted stereo/IMU/clock inputs. Output goes to
# data/slam/vin01/<run-name>/ (git-ignored): records.jsonl, the native exports, logs, the config
# that was used, resource samples and the replay attempt. Check first that no other heavy job
# runs on the machine.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
ARCHIVE="$(cd "$1" && pwd)"; RUN="$2"; shift 2
LOOP=1; DIAG=()
for a in "$@"; do
  case "$a" in
    --odometry-only) LOOP=0 ;;
    --diagnostic) DIAG=(--diagnostic) ;;
    *) echo "error: unknown option $a" >&2; exit 2 ;;
  esac
done
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}/vins-fusion"
# The ARGUS adapter install (colcon of argus_slam_msgs + argus_slam); #100 builds its own.
ADAPTER_INSTALL="${ARGUS_ADAPTER_INSTALL:-$DEPS/argus_install}"
OUT="${ARGUS_VIN01_OUT:-$ROOT/data/slam/vin01}/$RUN"
[ -e "$OUT" ] && { echo "error: $OUT exists" >&2; exit 2; }
mkdir -p "$OUT/config" "$OUT/native/pose_graph" "$OUT/logs"

export PYTHONNOUSERSITE=1 FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=89
VIN01=(python3 "$HERE/vin01.py")
"${VIN01[@]}" config --calibration "$ARCHIVE/calibration.json" --out "$OUT/config" \
  --native "$OUT/native" > "$OUT/logs/config.log"
CONFIG_SHA="$(python3 -c "import json;print(json.load(open('$OUT/config/config.json'))['config_sha256'])")"
WRAPPER_SHA="$("${VIN01[@]}" wrapper-hash)"
PIN="$(python3 -c "import json;print(json.load(open('$HERE/pins.json'))['vins_fusion_ros2']['commit'])")"
NPATCH="$(ls "$HERE"/patches/*.patch | wc -l)"
UPSTREAM="zinuok/VINS-Fusion-ROS2@${PIN:0:12}+${NPATCH} ARGUS patches; ceres 2.1.0"

# shellcheck disable=SC1091
set +u
source /opt/ros/jazzy/setup.bash
source "$DEPS/install/setup.bash"
source "$ADAPTER_INSTALL/setup.bash"
# Recordings made with --with-init-refs carry px4_msgs types that the replay must publish.
PX4_WS="${ARGUS_PX4_MSGS_WS:-$HOME/argus-deps/ws_px4/install}"
[ -f "$PX4_WS/setup.bash" ] && source "$PX4_WS/setup.bash"
set -u
export LD_LIBRARY_PATH="$DEPS/ceres-install/lib:${LD_LIBRARY_PATH:-}"
{
  echo "{\"run\": \"$RUN\", \"archive\": \"$ARCHIVE\", \"loop_fusion\": $LOOP,"
  echo " \"argus_commit\": \"$(git -C "$ROOT" rev-parse HEAD)\", \"argus_dirty\": $([ -z "$(git -C "$ROOT" status --porcelain)" ] && echo false || echo true),"
  echo " \"vins_source_head\": \"$(git -C "$DEPS/src/VINS-Fusion-ROS2" rev-parse HEAD)\", \"upstream_ref\": \"$UPSTREAM\","
  echo " \"config_sha256\": \"$CONFIG_SHA\", \"wrapper_sha256\": \"$WRAPPER_SHA\", \"adapter_install\": \"$ADAPTER_INSTALL\","
  echo " \"started_utc\": \"$(date -u +%FT%TZ)\", \"ros_domain_id\": 89, \"host\": \"$(uname -r) cpus=$(nproc)\"}"
} > "$OUT/run.json"

PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill -INT "$p" 2>/dev/null || true; done; }
trap cleanup INT TERM

"$DEPS/install/vins/lib/vins/vins_node" "$OUT/config/vins.yaml" \
  --ros-args -r __ns:=/vins_estimator -p use_sim_time:=true \
  < /dev/null > "$OUT/logs/vins.log" 2>&1 &
VINS=$!; PIDS+=("$VINS")
WATCH="$VINS"
if [ "$LOOP" = 1 ]; then
  # loop_fusion takes exactly one argument (no --ros-args): it subscribes to the absolute
  # /vins_estimator/* topics and publishes in the root namespace.
  "$DEPS/install/loop_fusion/lib/loop_fusion/loop_fusion_node" "$OUT/config/vins.yaml" \
    < /dev/null > "$OUT/logs/loop_fusion.log" 2>&1 &
  LOOPPID=$!; PIDS+=("$LOOPPID"); WATCH="$VINS,$LOOPPID"
fi
"$ADAPTER_INSTALL/argus_slam/lib/argus_slam/vins_adapter" --ros-args \
  -p use_sim_time:=true -p output_dir:="$OUT" -p loop_fusion:="$([ "$LOOP" = 1 ] && echo true || echo false)" \
  -p upstream_ref:="$UPSTREAM" -p config_sha256:="$CONFIG_SHA" -p wrapper_sha256:="$WRAPPER_SHA" \
  -p "watch_pids:=[${WATCH}]" \
  > "$OUT/logs/adapter.log" 2>&1 &
ADAPTER=$!; PIDS+=("$ADAPTER")
"${VIN01[@]}" sample-resources --pids "$WATCH,$ADAPTER" --out "$OUT/resources.jsonl" &
SAMPLER=$!

until grep -q "ARGUS VINS adapter ready" "$OUT/logs/adapter.log"; do
  kill -0 "$ADAPTER" 2>/dev/null || { echo "error: adapter exited; see $OUT/logs" >&2; cleanup; exit 1; }
  kill -0 "$VINS" 2>/dev/null || { echo "error: vins exited; see $OUT/logs" >&2; cleanup; exit 1; }
  sleep 1
done
set +e
python3 "$ROOT/experiments/replay/raw_replay.py" replay "$ARCHIVE" --sink ros \
  --ros-domain-id 89 --wait-subscribers-s 10 --out "$OUT/replay" "${DIAG[@]}" \
  > "$OUT/logs/replay.log" 2>&1
REPLAY=$?
set -e
# loop_fusion optimizes on a 2 s cycle: let the last frames and corrections arrive.
sleep 8
# Stop the adapter first (it flushes records.jsonl), then the VINS nodes. Upstream's nodes
# abort with a core dump on SIGINT (their worker threads are never joined), so they get SIGKILL
# once the adapter has consumed everything; their own files are written line by line.
kill -INT "$ADAPTER" 2>/dev/null || true
for _ in $(seq 1 20); do kill -0 "$ADAPTER" 2>/dev/null || break; sleep 0.5; done
for p in "${PIDS[@]}"; do kill -KILL "$p" 2>/dev/null || true; done
wait "$SAMPLER" 2>/dev/null || true
echo "{\"replay_exit\": $REPLAY, \"finished_utc\": \"$(date -u +%FT%TZ)\"}" > "$OUT/run-end.json"
echo "replay exit $REPLAY; records in $OUT"
