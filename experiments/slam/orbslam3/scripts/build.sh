#!/usr/bin/env bash
# M3-ORB01 (#90): fetch the pinned ORB-SLAM3, apply the ARGUS patches, build it headless and
# build the history probe (the ARGUS ORB-SLAM3 node). M2-SLM01 (#91): then build the ARGUS
# adapter (argus_slam_msgs, argus_slam) into $ARGUS_DEPS/orbslam3/argus_install. Everything is
# built outside Git, under ARGUS_DEPS (~/argus-deps).
#
#   experiments/slam/orbslam3/scripts/build.sh            # fetch (if needed), patch, build
#   JOBS=2 experiments/slam/orbslam3/scripts/build.sh     # fewer parallel compile jobs
#
# Memory: one ORB-SLAM3 translation unit peaked at 3.5 GB RSS; JOBS=3 left ~600 MB free on the
# 8 GB reference machine. The build runs under nice.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PINS="$HERE/pins.json"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}/orbslam3"
SRC="$DEPS/ORB_SLAM3"
JOBS="${JOBS:-3}"
pin() { python3 -c "import json; print(json.load(open('$PINS'))$1)"; }
URL="$(pin "['orbslam3']['url']")"
COMMIT="$(pin "['orbslam3']['commit']")"
TREE="$(pin "['orbslam3']['patched_tree']")"

mkdir -p "$DEPS"
[ -d "$SRC/.git" ] || git clone "$URL" "$SRC"
if [ "$(git -C "$SRC" rev-parse 'HEAD^{tree}')" != "$TREE" ]; then
  if [ -n "$(git -C "$SRC" status --porcelain --untracked-files=no)" ]; then
    echo "error: $SRC has uncommitted changes; move them away first" >&2
    exit 2
  fi
  git -C "$SRC" checkout --quiet --detach "$COMMIT"
  git -C "$SRC" -c user.name=argus -c user.email=argus@localhost am --quiet "$HERE"/patches/*.patch
fi
if [ "$(git -C "$SRC" rev-parse 'HEAD^{tree}')" != "$TREE" ]; then
  echo "error: patched tree differs from pins.json patched_tree" >&2
  exit 2
fi
echo "ORB-SLAM3 $COMMIT + ARGUS patches: tree $TREE"

for d in DBoW2 g2o; do
  cmake -S "$SRC/Thirdparty/$d" -B "$SRC/Thirdparty/$d/build" -DCMAKE_BUILD_TYPE=Release
  nice -n 10 make -C "$SRC/Thirdparty/$d/build" -j"$JOBS"
done
cmake -S "$SRC" -B "$SRC/build" -DCMAKE_BUILD_TYPE=Release \
  -DORBSLAM3_HEADLESS=ON -DORBSLAM3_BUILD_EXAMPLES=OFF -DORBSLAM3_MARCH_NATIVE=OFF
nice -n 10 make -C "$SRC/build" -j"$JOBS"

VOC="$SRC/Vocabulary/ORBvoc.txt"
[ -f "$VOC" ] || tar -xf "$SRC/Vocabulary/ORBvoc.txt.tar.gz" -C "$SRC/Vocabulary"
echo "$(pin "['orbslam3']['vocabulary_sha256']" | sed 's/^sha256://')  $VOC" | sha256sum -c -

# The ORB-SLAM3 node (the probe, with the #91 native stream): colcon with build/install trees
# outside the repository. node_ws (#91) is separate from M3-ORB01's probe_ws, so each keeps
# the binary of its own source.
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
set -u
cd "$DEPS"
MAKEFLAGS="-j$JOBS" PYTHONNOUSERSITE=1 nice -n 10 colcon build --parallel-workers 1 \
  --base-paths "$HERE/ros2_ws/src" \
  --build-base "$DEPS/node_ws/build" --install-base "$DEPS/node_ws/install" \
  --cmake-args -DCMAKE_BUILD_TYPE=Release -DORB_SLAM3_ROOT="$SRC"
echo "node: $DEPS/node_ws/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe"

# The adapter and its message package (M2-SLM01, #91), from this checkout.
MAKEFLAGS="-j$JOBS" PYTHONNOUSERSITE=1 nice -n 10 colcon build --parallel-workers 1 \
  --base-paths "$ROOT/runtime/ros2_ws/src/argus_slam_msgs" "$ROOT/runtime/ros2_ws/src/argus_slam" \
  --build-base "$DEPS/argus_build" --install-base "$DEPS/argus_install"
echo "adapter: $DEPS/argus_install/argus_slam/lib/argus_slam/orbslam3_adapter"
