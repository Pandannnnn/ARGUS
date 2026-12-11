#!/usr/bin/env bash
# M2-EVL01 (#100): build the ARGUS SLAM adapters (argus_slam_msgs + argus_slam, which holds both
# the ORB-SLAM3 and the VINS-Fusion adapter) from this checkout into their own install, so the
# pilot's replays run the adapter source their run.json hashes. The estimators themselves are
# #91's and #99's builds, unchanged. Run it under the shared heavy-job lock:
#
#   flock ~/.local/share/argus-watch/heavy.lock experiments/evaluation/scripts/evl01_build_adapters.sh
#
# Output: ${ARGUS_DEPS:-~/argus-deps}/evl01/argus_install (and argus_build), plus a stamp with
# the commit. evl01_replays.sh refuses an install that differs from the checkout.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}/evl01"
mkdir -p "$DEPS"
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
set -u
cd "$DEPS"
rm -rf "$DEPS/argus_build" "$DEPS/argus_install"
PYTHONNOUSERSITE=1 nice -n 10 colcon build \
  --base-paths "$ROOT/runtime/ros2_ws/src/argus_slam_msgs" "$ROOT/runtime/ros2_ws/src/argus_slam" \
  --build-base "$DEPS/argus_build" --install-base "$DEPS/argus_install" \
  --parallel-workers 1 --event-handlers console_direct+
echo "{\"argus_commit\": \"$(git -C "$ROOT" rev-parse HEAD)\", \"built_utc\": \"$(date -u +%FT%TZ)\"}" \
  > "$DEPS/argus_install/evl01-build.json"
echo "adapters: $DEPS/argus_install"
