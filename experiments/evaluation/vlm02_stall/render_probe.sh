#!/usr/bin/env bash
# #94 render probe: Gazebo headless with two 20 Hz cameras for SECS seconds; a light Python
# subscriber keeps them rendering and reports the simulated/wall rate per 1 s window.
#   render_probe.sh WORLD_DIR OUT.json SECS      (WORLD_DIR from make_render_world.py)
set -u
DIR=$1; OUT=$2; SECS=$3; HERE=$(dirname "$0")
export GZ_SIM_SERVER_CONFIG_PATH=$DIR/server.config
gz sim -s -r --headless-rendering "$DIR/probe_world.sdf" > "$OUT.gz.log" 2>&1 &
GZ=$!
sleep 8
/usr/bin/python3 "$HERE/render_probe_sub.py" "$SECS" "$OUT" 2> "$OUT.sub.log"
kill $GZ; wait $GZ 2>/dev/null
