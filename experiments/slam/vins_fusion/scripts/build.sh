#!/usr/bin/env bash
# M2-VIN01 (#99): fetch the pinned VINS-Fusion ROS 2 port and Ceres, apply the ARGUS patches and
# build everything outside Git, under ARGUS_DEPS (~/argus-deps/vins-fusion).
#
#   experiments/slam/vins_fusion/scripts/build.sh        # fetch (if needed), patch, build
#   JOBS=2 experiments/slam/vins_fusion/scripts/build.sh # fewer parallel compile jobs
#
# Everything builds under nice with at most JOBS (default 4) parallel jobs. Check that no other
# heavy job (simulator, estimator, build) runs first: the reference machine has 8 GB.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PINS="$HERE/pins.json"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}/vins-fusion"
SRC="$DEPS/src/VINS-Fusion-ROS2"
JOBS="${JOBS:-4}"
pin() { python3 -c "import json,sys; print(json.load(open('$PINS'))$1)"; }
mkdir -p "$DEPS/src" "$DEPS/logs"

# --- Ceres -------------------------------------------------------------------------------
CERES_COMMIT="$(pin "['ceres']['commit']")"
if [ ! -f "$DEPS/ceres-install/lib/cmake/Ceres/CeresConfig.cmake" ]; then
  [ -d "$DEPS/ceres-src/.git" ] || git clone --branch "$(pin "['ceres']['tag']")" --depth 1 \
    "$(pin "['ceres']['url']")" "$DEPS/ceres-src"
  [ "$(git -C "$DEPS/ceres-src" rev-parse HEAD)" = "$CERES_COMMIT" ] || {
    echo "error: ceres-src is not at $CERES_COMMIT" >&2; exit 2; }
  cmake -S "$DEPS/ceres-src" -B "$DEPS/ceres-build" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$DEPS/ceres-install" -DMINIGLOG=ON -DGFLAGS=OFF -DSUITESPARSE=OFF \
    -DCXSPARSE=OFF -DACCELERATESPARSE=OFF -DEIGENSPARSE=ON -DLAPACK=ON -DBUILD_TESTING=OFF \
    -DBUILD_EXAMPLES=OFF -DBUILD_BENCHMARKS=OFF -DBUILD_DOCUMENTATION=OFF -DBUILD_SHARED_LIBS=ON
  nice -n 10 make -C "$DEPS/ceres-build" -j"$JOBS"
  make -C "$DEPS/ceres-build" install
fi

# --- the port, at its pin, plus the ARGUS patches ------------------------------------------
COMMIT="$(pin "['vins_fusion_ros2']['commit']")"
[ -d "$SRC/.git" ] || git clone "$(pin "['vins_fusion_ros2']['url']")" "$SRC"
if [ -n "$(git -C "$SRC" status --porcelain)" ]; then
  echo "error: $SRC has uncommitted changes; move them away first" >&2
  exit 2
fi
git -C "$SRC" checkout --quiet --detach "$COMMIT"
for p in "$HERE"/patches/*.patch; do
  git -C "$SRC" -c user.name=argus -c user.email=argus@localhost am --quiet "$p"
done
echo "VINS-Fusion-ROS2 at $COMMIT + $(ls "$HERE"/patches/*.patch | wc -l) ARGUS patches: $(git -C "$SRC" rev-parse HEAD)"
for f in loop_fusion_vocabulary brief_pattern; do
  echo "$(pin "['vins_fusion_ros2']['$f']['sha256']")  $SRC/$(pin "['vins_fusion_ros2']['$f']['file']")" \
    | sed 's/^sha256://' | sha256sum -c -
done

# --- colcon: the port's packages, then the ARGUS adapter packages ---------------------------
# shellcheck disable=SC1091
set +u; source /opt/ros/jazzy/setup.bash; set -u
export CMAKE_PREFIX_PATH="$DEPS/ceres-install:${CMAKE_PREFIX_PATH:-}"
cd "$DEPS"
PYTHONNOUSERSITE=1 MAKEFLAGS="-j$JOBS" nice -n 10 colcon build \
  --base-paths "$SRC" --build-base "$DEPS/build" --install-base "$DEPS/install" \
  --packages-select camera_models vins loop_fusion \
  --cmake-args -DCMAKE_BUILD_TYPE=Release --parallel-workers 1 --event-handlers console_direct+
# loop_fusion reads <share>/../support_files (vocabulary and BRIEF pattern).
mkdir -p "$DEPS/install/loop_fusion/share/support_files"
cp "$SRC/support_files/brief_k10L6.bin" "$SRC/support_files/brief_pattern.yml" \
  "$DEPS/install/loop_fusion/share/support_files/"
PYTHONNOUSERSITE=1 nice -n 10 colcon build \
  --base-paths "$ROOT/runtime/ros2_ws/src/argus_slam_msgs" "$ROOT/runtime/ros2_ws/src/argus_slam" \
  --build-base "$DEPS/argus_build" --install-base "$DEPS/argus_install" \
  --parallel-workers 1 --event-handlers console_direct+
echo "built: $DEPS/install (VINS) and $DEPS/argus_install (ARGUS adapter)"
