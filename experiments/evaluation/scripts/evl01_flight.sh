#!/usr/bin/env bash
# M2-EVL01 (#100): one recording flight of the RQ1 localization pilot, with the evaluator-only
# true path sealed beside the recording. One SITL stack per flight, from this checkout (the
# recorder's --with-truth is on this branch). Run it on the reference laptop, with nothing else
# heavy running, under the shared heavy-job lock and inside the loopback-only namespace:
#
#   flock ~/.local/share/argus-watch/heavy.lock \
#     ~/.local/share/argus-watch/isolated.sh experiments/evaluation/scripts/evl01_flight.sh <flight>
#
# <flight> (all over demo-zone-a in argus_flood, x500_stereo):
#   lawn5   the zone's lawnmower at 5 m, 2 m/s          (12 waypoints)
#   perim5  one perimeter_sweep lap at 5 m, 2 m/s        (7 waypoints)
#   loop5   two perimeter_sweep laps at 5 m, 1 m/s      (11 waypoints; #91's recording-only zone copy)
#   perim8  one perimeter_sweep lap at 8 m, 2 m/s        (7 waypoints; zone copy at 8 m, the
#           person-search height)
#
# It starts the stack (sitl_executor.sh console), starts the recorder with --with-init-refs and
# --with-truth, creates the mission through the API, prints the compiled route and checks it
# against the expected one, then asks the operator to approve and dispatch (y/N). With
# EVL01_APPROVE_CHECKED_ROUTE=1 the explicit route check replaces the prompt (as #91's
# loop-closure flight did). The recorder stops 3 s after landing; then the stack is stopped and
# the acceptance checks are printed. Outputs (git-ignored, under ARGUS_DATA, default
# /home/pandan/ARGUS/data):
#   replay/evl01-<flight>-1/              the sealed recording (manifest keeps the true path's hash)
#   evaluation/truth/evl01-<flight>-1/    the sealed true path (evaluator only)
#   runs/evl01-<flight>-rec-1/            the SITL run (ulog, mission, logs)
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
FLIGHT="${1:?usage: evl01_flight.sh lawn5|perim5|loop5|perim8}"
D="${ARGUS_DATA:-/home/pandan/ARGUS/data}"
NAME="evl01-$FLIGHT-1"
R="$D/runs/evl01-$FLIGHT-rec-1"
SURVEY=',"survey": {"pattern": "perimeter_sweep"}'
SPEED=2.0 ALT=5.0 MAXALT=6 DUR=300
case "$FLIGHT" in
  lawn5) SURVEY="" PATTERN=lawnmower WPTS=12 ;;
  perim5) PATTERN=perimeter_sweep WPTS=7 ;;
  loop5) PATTERN=perimeter_sweep WPTS=11 SPEED=1.0 DUR=400 ;;
  perim8) PATTERN=perimeter_sweep WPTS=7 ALT=8.0 MAXALT=9 ;;
  *) echo "unknown flight $FLIGHT" >&2; exit 2 ;;
esac
cd "$ROOT" || exit 2
for p in "$D/replay/$NAME" "$D/evaluation/truth/$NAME" "$R"; do
  [ -e "$p" ] && { echo "error: $p exists; a recording is never overwritten" >&2; exit 2; }
done
BUSY="$(ps -eo pid,args | grep -E "bin/px4 |gz sim|colcon|cmake|cc1plus|vins|orbslam|argus-detect|argus-depth|argus-vlm" | grep -v grep)"
[ -n "$BUSY" ] && { echo "error: another heavy job runs:"; echo "$BUSY"; exit 2; }
ip -o link | grep -qv " lo:" && { echo "error: not in the loopback-only namespace (isolated.sh)" >&2; exit 2; }
df -h /mnt/c | tail -1   # rr record refuses below 5 GB free (+ ~0.3 GB for the recording)

set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source "$HOME/argus-deps/ws_px4/install/setup.bash"   # px4_msgs: the recorder needs it for the PX4 references
set -u
export ARGUS_ROS_INSTALL="${ARGUS_ROS_INSTALL:-/home/pandan/ARGUS/runtime/ros2_ws/install}"
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1
export ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood ARGUS_HOLD_AFTER_S=90
rr() { python3 experiments/replay/raw_replay.py "$@"; }
echo "evl01 $FLIGHT at $(git rev-parse --short HEAD) $(date -u +%T)"; git status --porcelain | head -3

if [ "$FLIGHT" = loop5 ] || [ "$FLIGHT" = perim8 ]; then
  # A recording-only copy of the zone catalog (the backend reads ARGUS_ZONES_DIR).
  Z="$D/zones-evl01-$FLIGHT"
  rm -rf "$Z" && mkdir -p "$Z" && cp config/zones/*.json "$Z/"
  python3 - "$Z/demo-zone-a.json" "$FLIGHT" <<'PY'
import json, sys
p, flight = sys.argv[1], sys.argv[2]
z = json.load(open(p))
if flight == "loop5":
    z["route"]["cruise_speed_m_s"] = 1.0
    z["survey_patterns"]["perimeter_sweep"]["laps"] = 2
    z["note"] = "M2-EVL01 (#100) recording only: the perimeter flown twice at 1 m/s."
else:
    z["route"]["altitude_m"] = 8.0
    z["note"] = "M2-EVL01 (#100) recording only: the perimeter at 8 m, the person-search height."
json.dump(z, open(p, "w"), indent=2)
PY
  export ARGUS_ZONES_DIR="$Z"
fi

mission() {
  local API TOK H MID HASH ok
  API=$(python3 -c "import json;print(json.load(open('$R/console.json'))['api_url'])")
  TOK=$(curl -s -X POST -H 'Content-Type: application/json' \
    -d '{"username":"operator","password":"operator"}' "$API/api/v1/auth/login" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
  H="Authorization: Bearer $TOK"
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d "{\"label\":\"m2-evl01-$FLIGHT\"}" \
    "$API/api/v1/runs" >/dev/null
  read -r MID HASH < <(curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d "{
      \"objective\": \"M2-EVL01 RQ1 pilot recording $FLIGHT over demo zone A\",
      \"zone_id\": \"demo-zone-a\", \"uav_ids\": [\"uav-1\"], \"task_classes\": [\"zone_survey\"],
      \"limits\": {\"min_altitude_m\": 3, \"max_altitude_m\": $MAXALT, \"max_speed_m_s\": 2, \"max_duration_sim_s\": $DUR},
      \"interruption_policy\": \"complete_approved_route\"$SURVEY}" \
    "$API/api/v1/missions/manual" | tee "$R/evl01-mission.json" \
    | python3 -c 'import json,sys;d=json.load(sys.stdin);r=d["revisions"][-1];print(d["mission_id"],r["authorization_hash"])')
  [ -n "${HASH:-}" ] || { echo "mission refused:"; cat "$R/evl01-mission.json"; return 1; }
  python3 - "$R/evl01-mission.json" "$PATTERN" "$WPTS" "$SPEED" "$ALT" <<'PY' || return 1
import json, sys
path, pattern, wpts, speed, alt = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
r = json.load(open(path))["revisions"][-1]["route"]
print("route", r["generator_version"], r["pattern"], r["cruise_speed_m_s"], "m/s", r["altitude_m"], "m",
      r["length_m"], "m", r["estimated_duration_sim_s"], "s")
for w in r["waypoints"]:
    p = w["position"]
    print("  ", p["east_m"], p["north_m"], p["up_m"])
ok = (r["pattern"] == pattern and len(r["waypoints"]) == wpts
      and abs(r["cruise_speed_m_s"] - speed) < 1e-9 and abs(r["altitude_m"] - alt) < 1e-9)
print("route check:", "as expected" if ok else f"NOT the expected {pattern}, {wpts} waypoints, {speed} m/s, {alt} m")
sys.exit(0 if ok else 1)
PY
  if [ "${EVL01_APPROVE_CHECKED_ROUTE:-0}" != 1 ]; then
    read -r -p "mission $MID: approve and dispatch the route above? [y/N] " ok
    [ "$ok" = y ] || return 1
  fi
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' \
    -d "{\"expected_revision\": 1, \"authorization_hash\": \"$HASH\"}" "$API/api/v1/missions/$MID/approve" >/dev/null
  until curl -s -H "$H" "$API/api/v1/missions/$MID" | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["readiness"]["ready"] else 1)'; do sleep 1; done
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"expected_revision": 1}' \
    "$API/api/v1/missions/$MID/dispatch" >/dev/null && echo "dispatched $MID $(date -u +%T)"
}

mkdir -p "$D/runs" "$D/replay"
ARGUS_RUN_DIR="$R" bash simulation/scripts/sitl_executor.sh console > "$R.out" 2>&1 &
STACK=$!
until [ -e "$R/console.json" ]; do kill -0 $STACK 2>/dev/null || { echo "stack died: $R.out"; exit 1; }; sleep 2; done
echo "console ready $(date -u +%T)"
rr record --px4-run "$R" --out "$D/replay/$NAME" --flight dispatched --kind development \
  --label "M2-EVL01 (#100) RQ1 pilot: $FLIGHT over demo-zone-a, with init refs and the sealed true path" \
  --with-init-refs --with-truth --stop-after-landing --after-landing-s 3 --wait-for-topics-s 120 \
  --post-stop-observe-s 40 > "$D/replay/$NAME.log" 2>&1 &
REC=$!
sleep 20
if ! mission; then
  echo "not dispatched: stopping the recorder and the stack"
  kill -TERM $REC; wait $REC; touch "$R/control/stop"; wait $STACK; exit 1
fi
wait $REC; echo "recorder exit $? $(date -u +%T)"
touch "$R/control/stop"; wait $STACK; echo "stack exit $? $(date -u +%T)"

# Acceptance checks (see docs/evidence/m2-evl01.md).
A="$D/replay/$NAME"
python3 - "$A" "$D/evaluation/truth/$NAME" <<'PY'
import json, sys
from pathlib import Path
a, side = Path(sys.argv[1]), Path(sys.argv[2])
att = json.loads((a / "record-attempt.json").read_text())
m = json.loads((a / "manifest.json").read_text())
lines = (a / "bag" / "metadata.yaml").read_text().splitlines()
start = next((i for i, l in enumerate(lines) if "name:" in l and "vehicle_local_position_v1" in l), None)
refs = "none" if start is None else next(
    (l.strip() for l in lines[start:] if l.strip().startswith("message_count:")), "none"
)
print("verdict:", att["verdict"], att.get("reasons"))
print("init_local_position listed:", "init_local_position" in m["streams"], "| bag:", refs)
print("true path:", att.get("truth_sidecar", {}).get("status"), att.get("truth_sidecar", {}).get("samples"),
      "samples | manifest hash:", m["evaluator_truth"].get("sidecar_sha256", "MISSING"))
print("sidecar files:", sorted(p.name for p in side.iterdir()) if side.exists() else "MISSING")
PY
echo "EVL01 $FLIGHT DONE"
