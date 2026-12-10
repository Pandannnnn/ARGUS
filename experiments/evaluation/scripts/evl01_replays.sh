#!/usr/bin/env bash
# M2-EVL01 (#100): the paired RQ1 pilot replays of one recording, then its scores.
#
#   experiments/evaluation/scripts/evl01_replays.sh <data>/replay/<recording> [replays per estimator]
#
# For each repetition (default 3) it replays the recording at 1x into ORB-SLAM3 stereo-inertial
# (#91's run_adapter.sh replay) and into VINS-Fusion stereo-inertial + loop_fusion as configured
# (#99's run_replay.sh: upstream multiple_thread 1, so every second frame is estimated), in that
# order. Each replay waits until no other heavy job is seen, then runs alone under the shared
# heavy-job lock, with the common resource sampler (slam_pilot.py sample) on its process tree.
#
# Run folders: <data>/slam/evl01/{orbslam3,vins}/<recording>-r<i> (a folder that exists is kept
# and skipped). After each run its replay delivery log is deleted (the counts stay in the replay
# attempt) and ORB-SLAM3's native batches are gzipped. Then every run of the recording is scored
# against its sealed true path into <data>/evaluation/evl01/<recording>/.
#
# Nothing here starts a simulator, PX4, the executor or a mission. The adapters come from
# evl01_build_adapters.sh (an install that differs from this checkout is refused).
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
ARCHIVE="$(cd "$1" && pwd)"; REPS="${2:-3}"
NAME="$(basename "$ARCHIVE")"
DATA="$(dirname "$(dirname "$ARCHIVE")")"
LOCK="${ARGUS_HEAVY_LOCK:-$HOME/.local/share/argus-watch/heavy.lock}"
OUT="$DATA/slam/evl01"
export ARGUS_ADAPTER_INSTALL="${ARGUS_ADAPTER_INSTALL:-${ARGUS_DEPS:-$HOME/argus-deps}/evl01/argus_install}"
export ARGUS_SLM01_OUT="$OUT/orbslam3" ARGUS_VIN01_OUT="$OUT/vins"
mkdir -p "$ARGUS_SLM01_OUT" "$ARGUS_VIN01_OUT" "$OUT/logs"

[ -n "$(git -C "$ROOT" status --porcelain)" ] && { echo "error: commit first (run.json records the commit)" >&2; exit 2; }
SITE="$(find "$ARGUS_ADAPTER_INSTALL" -path '*site-packages/argus_slam' -type d | head -1)"
[ -n "$SITE" ] && diff -rq --exclude=__pycache__ "$SITE" "$ROOT/runtime/ros2_ws/src/argus_slam/argus_slam" >/dev/null \
  || { echo "error: $ARGUS_ADAPTER_INSTALL differs from this checkout; run evl01_build_adapters.sh" >&2; exit 2; }

busy() {
  ps -eo pid,args | grep -E "bin/px4 |gz sim|colcon|cmake|cc1plus|vins|orbslam|argus-detect|argus-depth|argus-vlm" \
    | grep -v grep || true
}
wait_free() {
  while [ -n "$(busy)" ]; do echo "$(date -u +%T) waiting, busy:"; busy; sleep 30; done
}

# The recording's PX4 local-position references (run inputs) for the causal alignment of runs
# whose adapter has no online aligner. Needs ROS 2 and px4_msgs to deserialize.
REFS="$OUT/$NAME-init-refs.jsonl"
if [ ! -s "$REFS" ]; then
  set +u
  # shellcheck disable=SC1091
  source /opt/ros/jazzy/setup.bash
  # shellcheck disable=SC1091
  source "$HOME/argus-deps/ws_px4/install/setup.bash"
  set -u
  PYTHONNOUSERSITE=1 python3 "$ROOT/experiments/slam/vins_fusion/vin01.py" init-refs "$ARCHIVE" --out "$REFS"
fi

run_one() {
  local est=$1 run=$2 dir="$OUT/$1/$2" log="$OUT/logs/$1-$2.log" res="$OUT/logs/$1-$2.resources.jsonl"
  local cmd rc=0
  if [ -e "$dir" ]; then echo "kept: $dir"; return 0; fi
  if [ "$est" = orbslam3 ]; then
    cmd=("$ROOT/experiments/slam/orbslam3/scripts/run_adapter.sh" replay "$ARCHIVE" "$run")
  else
    cmd=("$ROOT/experiments/slam/vins_fusion/scripts/run_replay.sh" "$ARCHIVE" "$run")
  fi
  wait_free
  echo "$(date -u +%T) $est/$run"
  flock "$LOCK" "${cmd[@]}" > "$log" 2>&1 &
  local pid=$!
  python3 "$HERE/slam_pilot.py" sample --root-pid "$pid" --out "$res" &
  local spid=$!
  wait "$pid" || rc=$?
  wait "$spid" || true
  if [ -d "$dir" ]; then
    mv "$res" "$dir/pilot-resources.jsonl"
    rm -f "$dir/replay/deliveries.jsonl"
    [ -f "$dir/native/batches.jsonl" ] && gzip -f "$dir/native/batches.jsonl"
  fi
  echo "$(date -u +%T) $est/$run exit $rc: $(tail -1 "$log")"
}

for i in $(seq 1 "$REPS"); do
  run_one orbslam3 "$NAME-r$i"
  run_one vins "$NAME-r$i"
done

RUNS=()
for est in orbslam3 vins; do
  for i in $(seq 1 "$REPS"); do
    [ -f "$OUT/$est/$NAME-r$i/records.jsonl" ] && RUNS+=("$OUT/$est/$NAME-r$i")
  done
done
cd "$ROOT"
uv run --frozen python experiments/evaluation/slam_score.py score --archive "$ARCHIVE" \
  --init-refs "$REFS" --out "$DATA/evaluation/evl01/$NAME" "${RUNS[@]}"
