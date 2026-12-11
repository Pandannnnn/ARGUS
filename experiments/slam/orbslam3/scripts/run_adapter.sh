#!/usr/bin/env bash
# M2-SLM01 (#91): ORB-SLAM3 stereo-inertial with the ARGUS adapter, on a replayed #89 recording
# or live beside a running SITL stack.
#
#   run_adapter.sh replay <archive> <run-name> [--diagnostic]
#       Replays the archive at 1x in ROS domain 89 (raw_replay.py --sink ros). --diagnostic
#       replays a labelled non-accepted copy (the derived camera-fault tests). If the archive
#       was recorded --with-init-refs, its replayed PX4 local position feeds the startup
#       alignment; otherwise the run reports the alignment missing.
#   run_adapter.sh live <run-name> --px4-run <sitl run dir>
#       Runs beside the live stack (domain 0, use_sim_time), with PX4's live local position as
#       the alignment reference. It stops when <out>/stop is touched (a console run: after
#       landing), or when <px4-run>/summary.json appears (a scripted scenario finished). It
#       never starts or stops the simulator, PX4 or a mission component.
#
# #97: the adapter publishes its runtime identity on /uav_1/slam/runtime: the hashes of the
# pins, settings and calibration files it was given, the native source tree and liveness.
# ARGUS_SLAM_INSTALL selects the adapter install (default $ARGUS_DEPS/orbslam3/argus_install).
# ORB01_SET="KEY=VALUE ..." overrides tuning values of the settings, as in run_replay.sh: a
# labelled deviation (recorded in run.json) that changes the settings hash, e.g. to show a
# mismatched loaded configuration being refused at configured run start.
# #151: ARGUS_ORB_NODE selects another ORB-SLAM3 node binary (default the shared node_ws build);
# ORB_IDLE_S sets how long a replay's node waits without input before it finishes (default
# 5 s; a replay of an input-gap fault copy needs more than the gap); ORB_NODE_PREFIX runs the
# node under a diagnostic wrapper, e.g. "gdb -batch -ex run -ex bt --args". All three are
# recorded in run.json.
#
# Output: data/slam/slm01/<run-name>/ (git-ignored): records.jsonl (the normalized records,
# also published on /uav_1/slam/records), alignment.json, adapter-stats.json, native/ (the
# ORB-SLAM3 node's raw export), logs/, run.json and, for a replay, the replay attempt.
# Check first that no other heavy job runs on the machine.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
MODE="$1"; shift
ARCHIVE=""; PX4_RUN=""; DIAG=()
case "$MODE" in
  replay) ARCHIVE="$(cd "$1" && pwd)"; RUN="$2"; shift 2 ;;
  live) RUN="$1"; shift ;;
  *) echo "usage: run_adapter.sh replay <archive> <run> [--diagnostic] | live <run> --px4-run R" >&2; exit 2 ;;
esac
while [ $# -gt 0 ]; do
  case "$1" in
    --diagnostic) DIAG=(--diagnostic); shift ;;
    --px4-run) PX4_RUN="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "error: unknown option $1" >&2; exit 2 ;;
  esac
done
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}/orbslam3"
INSTALL="${ARGUS_SLAM_INSTALL:-$DEPS/argus_install}"
NODE="${ARGUS_ORB_NODE:-$DEPS/node_ws/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe}"
VOC="$DEPS/ORB_SLAM3/Vocabulary/ORBvoc.txt"
OUT="${ARGUS_SLM01_OUT:-$ROOT/data/slam/slm01}/$RUN"
[ -e "$OUT" ] && { echo "error: $OUT exists" >&2; exit 2; }

if [ "$MODE" = replay ]; then
  export ROS_DOMAIN_ID=89
  CAL="$ARCHIVE/calibration.json"
  INIT_TOPIC=""
  if grep -q '"init_local_position"' "$ARCHIVE/manifest.json"; then
    INIT_TOPIC=/uav_1/replay/init_reference/vehicle_local_position
  fi
else
  [ -n "$PX4_RUN" ] || { echo "error: live needs --px4-run" >&2; exit 2; }
  export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-0}"
  CAL="$PX4_RUN/calibration.json"
  INIT_TOPIC=/uav_1/fmu/out/vehicle_local_position_v1   # PX4 sensor-derived output (ADR 0026)
fi
mkdir -p "$OUT/native" "$OUT/logs"
export PYTHONNOUSERSITE=1 FASTDDS_BUILTIN_TRANSPORTS=SHM

SLM01=(python3 "$HERE/slm01.py")
SETS=()
for kv in ${ORB01_SET:-}; do SETS+=(--set "$kv"); done
python3 "$HERE/orb01.py" settings --calibration "$CAL" --out "$OUT/settings.yaml" "${SETS[@]}" \
  > "$OUT/logs/settings.log"
NATIVE_TREE="$(git -C "$DEPS/ORB_SLAM3" rev-parse 'HEAD^{tree}')"
CONFIG_SHA="$(python3 -c "import json;print(json.load(open('$OUT/settings.json'))['settings_sha256'])")"
WRAPPER_SHA="$("${SLM01[@]}" wrapper-hash)"
UPSTREAM="$("${SLM01[@]}" upstream-ref)"

set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source "$HOME/argus-deps/ws_px4/install/setup.bash"   # px4_msgs: the alignment reference type
# shellcheck disable=SC1091
source "$INSTALL/setup.bash"
set -u
{
  echo "{\"run\": \"$RUN\", \"mode\": \"$MODE\", \"archive\": \"$ARCHIVE\", \"px4_run\": \"$PX4_RUN\","
  echo " \"argus_commit\": \"$(git -C "$ROOT" rev-parse HEAD)\", \"argus_dirty\": $([ -z "$(git -C "$ROOT" status --porcelain)" ] && echo false || echo true),"
  echo " \"orbslam3_tree\": \"$NATIVE_TREE\", \"upstream_ref\": \"$UPSTREAM\", \"adapter_install\": \"$INSTALL\","
  echo " \"config_sha256\": \"$CONFIG_SHA\", \"wrapper_sha256\": \"$WRAPPER_SHA\", \"init_reference_topic\": \"$INIT_TOPIC\","
  echo " \"diagnostic\": $([ ${#DIAG[@]} -gt 0 ] && echo true || echo false), \"node_args\": \"${ORB_NODE_ARGS:-}\", \"orb01_set\": \"${ORB01_SET:-}\","
  echo " \"node\": \"$NODE\", \"node_prefix\": \"${ORB_NODE_PREFIX:-}\", \"idle_stop_s\": \"${ORB_IDLE_S:-}\","
  echo " \"started_utc\": \"$(date -u +%FT%TZ)\", \"ros_domain_id\": $ROS_DOMAIN_ID, \"host\": \"$(uname -r) cpus=$(nproc)\"}"
} > "$OUT/run.json"

PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill -INT "$p" 2>/dev/null || true; done; }
trap cleanup INT TERM

ADAPTER_ARGS=(-p use_sim_time:=true -p output_dir:="$OUT" -p upstream_ref:="$UPSTREAM"
  -p config_sha256:="$CONFIG_SHA" -p wrapper_sha256:="$WRAPPER_SHA" -p calibration:="$CAL"
  -p settings:="$OUT/settings.yaml" -p pins:="$HERE/pins.json" -p native_tree:="$NATIVE_TREE")
if [ -n "$INIT_TOPIC" ]; then
  ADAPTER_ARGS+=(-p init_reference_topic:="$INIT_TOPIC")
fi
"$INSTALL/argus_slam/lib/argus_slam/orbslam3_adapter" --ros-args "${ADAPTER_ARGS[@]}" \
  < /dev/null > "$OUT/logs/adapter.log" 2>&1 &
ADAPTER=$!; PIDS+=("$ADAPTER")
until grep -q "ARGUS ORB-SLAM3 adapter ready" "$OUT/logs/adapter.log"; do
  kill -0 "$ADAPTER" 2>/dev/null || { echo "error: adapter exited; see $OUT/logs" >&2; exit 1; }
  sleep 0.5
done
# In a replay the node finishes 5 s (ORB_IDLE_S) after the input stops; live, it runs until
# stopped.
IDLE="${ORB_IDLE_S:-5.0}"; [ "$MODE" = live ] && IDLE=1000000.0
case "$IDLE" in *.*) ;; *) IDLE="$IDLE.0" ;; esac   # a ROS double parameter refuses "20"
# ORB_NODE_ARGS: extra node parameters, e.g. "-p reset_after_s:=50.0" (an induced
# ResetActiveMap, a labelled diagnostic); recorded in run.json.
# shellcheck disable=SC2086
${ORB_NODE_PREFIX:-} "$NODE" --ros-args -p vocabulary:="$VOC" -p settings:="$OUT/settings.yaml" \
  -p output_dir:="$OUT/native" -p idle_stop_s:="$IDLE" ${ORB_NODE_ARGS:-} \
  < /dev/null > "$OUT/logs/orbslam3.log" 2>&1 &
ORB=$!; PIDS+=("$ORB")
until grep -q "ORB-SLAM3 ready" "$OUT/logs/orbslam3.log"; do
  kill -0 "$ORB" 2>/dev/null || { echo "error: ORB-SLAM3 node exited; see $OUT/logs" >&2; cleanup; exit 1; }
  sleep 1
done

RESULT=0
if [ "$MODE" = replay ]; then
  set +e
  python3 "$ROOT/experiments/replay/raw_replay.py" replay "$ARCHIVE" --sink ros \
    --ros-domain-id 89 --wait-subscribers-s 15 --out "$OUT/replay" "${DIAG[@]}" \
    > "$OUT/logs/replay.log" 2>&1
  RESULT=$?
  set -e
  for _ in $(seq 1 120); do kill -0 "$ORB" 2>/dev/null || break; sleep 1; done
else
  echo "live: waiting for $PX4_RUN/summary.json or $OUT/stop"
  until [ -e "$PX4_RUN/summary.json" ] || [ -e "$OUT/stop" ]; do
    kill -0 "$ORB" 2>/dev/null || { echo "error: ORB-SLAM3 node exited during the flight" >&2; RESULT=1; break; }
    sleep 1
  done
fi
# Stop ORB-SLAM3 first (its final history reads go out on the stream), then the adapter.
kill -INT "$ORB" 2>/dev/null || true
for _ in $(seq 1 120); do kill -0 "$ORB" 2>/dev/null || break; sleep 0.5; done
kill -0 "$ORB" 2>/dev/null && { echo "warning: ORB-SLAM3 node did not stop; killing" >&2; kill -KILL "$ORB" || true; }
ORB_EXIT=0; wait "$ORB" 2>/dev/null || ORB_EXIT=$?
sleep 2
kill -INT "$ADAPTER" 2>/dev/null || true
for _ in $(seq 1 40); do kill -0 "$ADAPTER" 2>/dev/null || break; sleep 0.5; done
ADAPTER_EXIT=0; wait "$ADAPTER" 2>/dev/null || ADAPTER_EXIT=$?
echo "{\"result\": $RESULT, \"orbslam3_exit\": $ORB_EXIT, \"adapter_exit\": $ADAPTER_EXIT, \"finished_utc\": \"$(date -u +%FT%TZ)\"}" > "$OUT/run-end.json"
echo "result $RESULT (ORB-SLAM3 exit $ORB_EXIT, adapter exit $ADAPTER_EXIT); records in $OUT"
