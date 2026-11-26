#!/usr/bin/env bash
# M2-FLD01 (#83): render aerial inspection images of every variant of a generated flood scene.
#
#   bash simulation/scripts/inspect_flood_scene.sh simulation/scenes/flood-dev-a.json
#
# Generates inspection worlds (one saving camera each) under data/scenes-inspect/ and renders them
# headless on the GPU selected by gpu_render_env.sh when present (NVIDIA by default on WSL2).
# The last frame of each view is copied to data/scenes-inspect/<scene>/<variant>-<view>.png.
# Inspection answer keys go to a throwaway folder; the real ones come from a normal generation.
set -euo pipefail
CONFIG="${1:?usage: inspect_flood_scene.sh <scene config>}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEPS="${ARGUS_DEPS:-$HOME/argus-deps}"
# shellcheck source=simulation/scripts/gz_harmonic_env.sh
source "$ROOT/simulation/scripts/gz_harmonic_env.sh"
if [[ -f "$ROOT/simulation/scripts/gpu_render_env.sh" ]]; then
  # shellcheck source=/dev/null
  source "$ROOT/simulation/scripts/gpu_render_env.sh"
fi
: "${ARGUS_GZ_RENDER_PLUGIN:=$(ls /usr/lib/*/gz-rendering-8/engine-plugins/libgz-rendering8-ogre2.so | head -1)}"
export ARGUS_GZ_RENDER_PLUGIN
set +u  # PX4's gz_env.sh appends to variables that may be unset
# shellcheck source=/dev/null
source "$DEPS/PX4-Autopilot/build/px4_sitl_default/rootfs/gz_env.sh"
set -u
SCENE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["scene_id"])' "$CONFIG")"
OUT="$ROOT/data/scenes-inspect"
for VIEW in oblique_south steep_north; do
  python3 "$ROOT/simulation/scripts/generate_flood_scene.py" "$CONFIG" --inspect "$VIEW" \
    --out "$OUT/$VIEW" --truth-out "$OUT/$VIEW/_answer-key-unused" > /dev/null
  for DIR in "$OUT/$VIEW/$SCENE"/*/; do
    VARIANT="$(basename "$DIR")"
    WORLD="$(ls "$DIR"/*.sdf)"
    rm -rf "$DIR/inspect"
    (cd "$ROOT" && GZ_PARTITION="argus_inspect_$$" GZ_IP=127.0.0.1 timeout 180 gz sim -s -r --headless-rendering \
      --iterations 3000 --render-engine-server "$ARGUS_GZ_RENDER_PLUGIN" "$WORLD" > "$DIR/inspect.log" 2>&1) || true
    LAST="$(ls -v "$DIR/inspect/$VIEW"/*.png 2>/dev/null | tail -1 || true)"
    mkdir -p "$OUT/$SCENE"
    if [[ -n "$LAST" ]]; then
      cp "$LAST" "$OUT/$SCENE/$VARIANT-$VIEW.png"
      echo "$SCENE/$VARIANT $VIEW: $OUT/$SCENE/$VARIANT-$VIEW.png"
    else
      echo "$SCENE/$VARIANT $VIEW: no image (see $DIR/inspect.log)" >&2
    fi
  done
done
