#!/usr/bin/env bash
# M3-ORB01 (#90): run the ORB-SLAM3 history probe on an accepted #89 recording.
#
#   experiments/slam/orbslam3/scripts/run_replay.sh <archive> <run-name> [probe ros-args...]
#   e.g. ... data/replay/rep05-dev-1 nominal-1
#        ... data/replay/rep05-dev-1 reset-1 -p reset_after_s:=40.0
#   ORB01_SET="ORBextractor.iniThFAST=10 ORBextractor.minThFAST=3" ... (tuning overrides)
#
# The probe subscribes in replay domain 89; raw_replay.py publishes the recorded bytes there at
# 1x (--sink ros). Nothing here starts a simulator, PX4 or any mission component. Output goes
# to data/slam/orb01/<run-name>/ (git-ignored): the probe's JSONL records, its log and exit status, the
# settings it used and the replay attempt.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
ARCHIVE="$(cd "$1" && pwd)"; RUN="$2"; shift 2
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}/orbslam3"
PROBE="$DEPS/probe_ws/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe"
VOC="$DEPS/ORB_SLAM3/Vocabulary/ORBvoc.txt"
OUT="${ARGUS_ORB01_OUT:-$ROOT/data/slam/orb01}/$RUN"
[ -e "$OUT" ] && { echo "error: $OUT exists" >&2; exit 2; }
mkdir -p "$OUT"

export PYTHONNOUSERSITE=1 FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=89
SETS=()
for kv in ${ORB01_SET:-}; do SETS+=(--set "$kv"); done
python3 "$HERE/orb01.py" settings --calibration "$ARCHIVE/calibration.json" --out "$OUT/settings.yaml" "${SETS[@]}"
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
set -u

"$PROBE" --ros-args -p vocabulary:="$VOC" -p settings:="$OUT/settings.yaml" \
  -p output_dir:="$OUT" "$@" > "$OUT/probe.log" 2>&1 &
PID=$!
echo "$PID" > "$OUT/probe.pid"
trap 'kill -INT "$PID" 2>/dev/null || true' INT TERM
until grep -q "ORB-SLAM3 ready" "$OUT/probe.log"; do
  kill -0 "$PID" 2>/dev/null || { echo "error: probe exited; see $OUT/probe.log" >&2; exit 1; }
  sleep 1
done
python3 "$ROOT/experiments/replay/raw_replay.py" replay "$ARCHIVE" --sink ros \
  --ros-domain-id 89 --wait-subscribers-s 15 --out "$OUT/replay" | tee "$OUT/replay.log"
RC=0
wait "$PID" || RC=$?  # under set -e a crashed probe would otherwise end the script silently
echo "$RC" > "$OUT/probe.exit"
echo "probe exit: $RC; records in $OUT"
exit "$RC"
