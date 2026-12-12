#!/usr/bin/env bash
# M2-QA01 (#101): the one live configured run with everything, for the machine tab.
#
#   flock /home/pandan/.local/share/argus-watch/heavy.lock \
#     bash experiments/memory/qa01_flight.sh qa01-live-1
#
# Outside the loopback-only namespace: OpenClaw needs the internet. Gazebo stays on loopback
# (sitl_executor.sh sets GZ_IP=127.0.0.1, #135) and ROS 2 uses shared memory only. Prerequisites
# (docs/evidence/m2-qa01.md, "Live steps" 1): the builds, the scene and its Fuel cache, the
# model extra, the dashboard's node_modules, and the OpenClaw gateway running in another
# terminal (`openclaw --profile argus gateway --port 18789`).
#
# The run, in order (each piece is an existing tool; this script only combines them):
#  1. a backend started by hand (#96/#97) with the OpenClaw agent (#126), the generated
#     flood-dev-a zone (lawnmower at its 12 m minimum safe altitude, owner decision of
#     2026-12-11) and a flight-only report monitor watching that zone; the dashboard on Vite;
#  2. M2 Run setup driven in the dashboard by run-setup-real.mjs (#98): profile "qa01 dev A"
#     (flood-dev-a/baseline, monitor qa01-flood-dev-a, ORB-SLAM3, uav-1) created, saved and
#     prepared;
#  3. the native stack launched by hand from the dashboard's instructions
#     (sitl_executor.sh external, x500_stereo in flood_dev_a_baseline) with the executor's
#     observation journal (#95) following the detector, depth, SLAM and annotation folders;
#     ORB-SLAM3 live with #151's guard (run_adapter.sh live); the checklist turns green and
#     the dashboard starts the configured run;
#  4. a report emitted to the monitor's feed; OpenClaw proposes; the proposal is shown and its
#     route checked (flood-dev-a, lawnmower, every waypoint at 12 m);
#  5. the SmolVLM-256M stand-in (#94, annotation-live-standin-v1, --gpu-duty 0.5) loads, then
#     the detector (#87) subscribes, then the raw recorder (#89/#100, --with-init-refs
#     --with-truth) starts;
#  6. the operator approves exactly the reviewed revision and hash, then dispatches
#     (QA01_APPROVE_CHECKED_ROUTE=1: the route check stands in for the y/N prompt, as #100);
#  7. after landing: the recorder stops by itself, ORB-SLAM3, the detector and the worker stop;
#     depth from the recording's stereo bag (#92/#147) while the executor still journals, so
#     depth joins the live sightings as updates; the journal synchronizes;
#     with QA01_VLM_SETTINGS=config/vlm/annotation-live-standin-v2.json (#162), the worker
#     follows the timeline, describes in flight only first sightings of confidence >= 0.3 and,
#     once PX4 reports landed and disarmed, every first sighting without an in-flight
#     description; the script waits up to QA01_CATCH_UP_S (default 1800) for it to finish;
#  8. read-back, #91's pass marks, the run ended and exported, everything stopped.
#
# Outputs (git-ignored): /home/pandan/ARGUS/data/runs/<name>/ (backend, stack, det, dpt, vlm,
# slam, ui, review, readback, sightings.json) and the recording /home/pandan/ARGUS/data/replay/<name>.
# Secrets: the gateway and principal tokens stay in variables and are never printed.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${1:?usage: qa01_flight.sh <name, e.g. qa01-live-1>}"
D="${ARGUS_DATA:-/home/pandan/ARGUS/data}"
E="$D/runs/$NAME"
R="$E/stack"
A="$D/replay/$NAME"
SCENE="data/scenes/flood-dev-a/baseline"
G="${QA01_VLM_WEIGHTS:-/mnt/d/argus-models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d4b9311b617e8ffec1d06c8464364aeb3}"
ORB_NODE="${QA01_ORB_NODE:-$HOME/argus-deps/orbslam3/node_ws_151/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe}"
SLAM_INSTALL="${QA01_SLAM_INSTALL:-$HOME/argus-deps/orbslam3/argus_install_151}"
PW_DIR="${PLAYWRIGHT_DIR:-$HOME/folio}"
API=http://127.0.0.1:8000
REPORT="Flooding everywhere in the zone; families could be anywhere."
VLM_SETTINGS="${QA01_VLM_SETTINGS:-config/vlm/annotation-live-standin-v1.json}"
CATCH_UP_S="${QA01_CATCH_UP_S:-1800}"
PY="$ROOT/.venv/bin/python"
BIN="$ROOT/.venv/bin"
cd "$ROOT" || exit 2
stamp() { date -u +%T; }
say() { echo "[qa01 $(stamp)] $*"; }
fail() { say "STOP: $*"; exit 1; }

# ---------------------------------------------------------------- preflight
for p in "$E" "$A"; do
  [ -e "$p" ] && { echo "error: $p exists; use a new name (a run is never overwritten)" >&2; exit 2; }
done
BUSY="$(ps -eo pid,args | grep -E "bin/px4 |gz sim|colcon|cmake|cc1plus|vins|orbslam|argus-detect|argus-depth|argus-vlm" | grep -v grep)"
[ -n "$BUSY" ] && { echo "error: another heavy job runs:"; echo "$BUSY"; exit 2; }
ip -o link | grep -qv " lo:" || { echo "error: OpenClaw needs the network: run outside the loopback-only namespace" >&2; exit 2; }
for f in "$SCENE/flood_dev_a_baseline.sdf" "$SCENE/zones/flood-dev-a.json" "data/fuel/fuel.gazebosim.org" "$ORB_NODE" \
  "$SLAM_INSTALL/setup.bash" "$G/config.json" "runtime/ros2_ws/install/setup.bash" \
  "$HOME/.openclaw-argus/argus-gateway.token" "$PW_DIR/node_modules/playwright" \
  "apps/dashboard/node_modules/.bin/vite"; do
  [ -e "$f" ] || { echo "error: missing $f (see the evidence's live steps 1)" >&2; exit 2; }
done
"$PY" -c "import torch, transformers" 2>/dev/null \
  || { echo "error: no model extra: uv sync --frozen --all-packages --extra model" >&2; exit 2; }
curl -s -o /dev/null --max-time 5 http://127.0.0.1:18789/ \
  || { echo "error: start the gateway first: openclaw --profile argus gateway --port 18789" >&2; exit 2; }
for port in 8000 5173; do
  curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$port/" && { echo "error: port $port is in use" >&2; exit 2; }
done
FREE_GB="$(df --output=avail -BG /mnt/c | tail -1 | tr -dc 0-9)"
[ "$FREE_GB" -ge 6 ] || { echo "error: /mnt/c has ${FREE_GB} GB free; keep more than 5 GB" >&2; exit 2; }
df -h /mnt/c | tail -1
nvidia-smi --query-gpu=memory.used --format=csv,noheader
say "M2-QA01 $NAME at $(git rev-parse --short HEAD)$(git diff HEAD --quiet || echo ' (DIRTY)')"
git status --porcelain | head -3

set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source "$HOME/argus-deps/ws_px4/install/setup.bash"
set -u
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1
export GZ_FUEL_CACHE_PATH="$ROOT/data/fuel"
mkdir -p "$E/backend/data" "$R/control" "$E/review" "$D/replay"
QA() { "$PY" experiments/memory/qa01.py "$@"; }

# Everything started here is stopped by its own PID on any exit (no pattern kills).
BACKEND="" VITE="" UI="" STACK="" TIMELINE="" ADAPTER="" VLM="" DET="" REC="" EXEC_LAUNCH=""
alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }
descendants() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do echo "$p"; descendants "$p"; done; }
teardown() {
  say "teardown"
  alive "$REC" && kill -TERM "$REC" && wait "$REC"
  alive "$ADAPTER" && { touch "$E/slam/stop"; wait "$ADAPTER"; }
  alive "$DET" && { kill -INT "$DET"; wait "$DET"; }
  alive "$VLM" && { touch "$E/vlm/stop"; wait "$VLM"; }
  alive "$TIMELINE" && { touch "$R/control/timeline-stop"; wait "$TIMELINE"; }
  local left=""
  [ -n "$EXEC_LAUNCH" ] && left="$EXEC_LAUNCH $(descendants "$EXEC_LAUNCH")"
  alive "$STACK" && { kill -TERM "$STACK"; wait "$STACK"; }
  # sitl_executor.sh external can leave the executor running (M2-UI01): stop it by PID.
  for p in $left; do alive "$p" && { say "stopping leftover executor process $p"; kill -TERM "$p"; }; done
  alive "$UI" && kill -TERM "$UI"
  alive "$VITE" && { kill -TERM "$VITE"; wait "$VITE"; }
  alive "$BACKEND" && { kill -TERM "$BACKEND"; wait "$BACKEND"; }
  say "stopped"
}
trap teardown EXIT
trap 'exit 130' INT TERM
last() { tail -1 "$R/timeline.jsonl" 2>/dev/null | python3 -c "import json,sys;r=json.loads(sys.stdin.read());sys.exit(0 if $1 else 1)" 2>/dev/null; }
until_log() { # until_log <file> <regex> <timeout s> <pid>
  local deadline=$((SECONDS + $3))
  until grep -qE "$2" "$1" 2>/dev/null; do
    [ $SECONDS -ge $deadline ] && fail "no '$2' in $1 within $3 s"
    [ -n "${4:-}" ] && ! alive "$4" && fail "$1: the process exited before '$2'"
    sleep 2
  done
}

# ---------------------------------------------------------------- 1. backend and dashboard
# Owner decision (#101, 2026-12-11): the lawnmower over flood-dev-a's OWN zone at 12 m, its
# minimum safe altitude (a person on the school roof reaches about 8.5 m). The zone catalog is
# the reviewed one plus the generator's flood-dev-a entry (route: lawnmower at 12 m). The
# demo monitor watches only demo-zone-a, so a flight-only monitor with the demo monitor's
# sources and limits watches flood-dev-a instead, with its own feed; Run setup selects it.
Z="$E/zones" M="$E/monitors"
mkdir -p "$Z" "$M" && cp config/zones/*.json "$Z/" && cp "$SCENE/zones/flood-dev-a.json" "$Z/"
python3 - "$M/qa01-flood-dev-a.json" "$E/feed.jsonl" <<'PY'
import json, sys
path, feed = sys.argv[1], sys.argv[2]
m = json.load(open("config/monitors/demo.json"))
m |= {"feed_path": feed, "zone_ids": ["flood-dev-a"],
      "note": "M2-QA01 (#101) live run only: the demo monitor's sources and window, watching "
              "the flood-dev-a zone (owner decision of 2026-12-11)."}
json.dump(m, open(path, "w"), indent=2)
PY
touch "$E/feed.jsonl"
export ARGUS_ZONES_DIR="$Z" ARGUS_MONITORS_DIR="$M"
export ARGUS_DATABASE_URL="sqlite:///$E/backend/argus.db" ARGUS_PRINCIPALS_FILE="$E/backend/principals.json"
export ARGUS_DATA_DIR="$E/backend/data" ARGUS_REPORT_MONITOR="$M/qa01-flood-dev-a.json"
"$BIN/alembic" -c apps/backend/alembic.ini upgrade head > "$E/backend/migrate.log" 2>&1 || fail "migration"
read -r OPID OP < <("$BIN/argus-admin" principals add --kind operator \
  | awk '/^principal_id:/{id=$2} /^token:/{t=$2} END{print id, t}')
PW="$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')"
echo "$PW" | "$BIN/argus-admin" principals set-password --name qa01 --principal-id "$OPID" --password-stdin > /dev/null
AGENT_ID="$("$BIN/argus-admin" principals add --kind agent | awk '/^principal_id:/{print $2}')"
EX="$("$BIN/argus-admin" principals add --kind executor --uav uav-1 | awk '/^token:/{print $2}')"
"$BIN/argus-admin" uavs add uav-1 --model gz_x500_stereo --namespace uav_1 > /dev/null
export QA01_TOKEN="$OP"
ARGUS_OPENCLAW_TOKEN="$(cat "$HOME/.openclaw-argus/argus-gateway.token")"
export ARGUS_OPENCLAW_TOKEN ARGUS_OPENCLAW_MODEL=openai/gpt-6-sol ARGUS_AGENT_PRINCIPAL_ID="$AGENT_ID"
"$BIN/argus-admin" openclaw check-tools || fail "OpenClaw does not forward the ARGUS tools"
"$BIN/uvicorn" argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000 \
  > "$E/backend/backend.log" 2>&1 &
BACKEND=$!
until curl -sf "$API/api/v1/health" > /dev/null; do alive "$BACKEND" || fail "backend: $E/backend/backend.log"; sleep 1; done
unset ARGUS_OPENCLAW_TOKEN  # only the backend needs the gateway token
(cd apps/dashboard && exec node_modules/.bin/vite --host 127.0.0.1 --port 5173 --strictPort) \
  > "$E/vite.log" 2>&1 &
VITE=$!
until curl -sf http://127.0.0.1:5173 > /dev/null; do alive "$VITE" || fail "vite: $E/vite.log"; sleep 1; done
say "backend and dashboard up"

# ---------------------------------------------------------------- 2. Run setup in the dashboard
PLAYWRIGHT_DIR="$PW_DIR" CONSOLE_URL=http://127.0.0.1:5173 USERNAME=qa01 PASSWORD="$PW" \
  PROFILE_NAME="qa01 dev A" RUN_LABEL="m2-qa01 live configured run" MONITOR_ID=qa01-flood-dev-a \
  OUT="$E/ui" READY_TIMEOUT_S=1200 \
  node apps/dashboard/evidence/run-setup-real.mjs > "$E/ui.log" 2>&1 &
UI=$!
until [ -f "$E/ui/prepared" ]; do alive "$UI" || fail "dashboard script: $E/ui.log"; sleep 1; done
say "profile created and prepared in the dashboard; its launch instructions:"
cat "$E/ui/dashboard-instructions.txt"

# ---------------------------------------------------------------- 3. launch by hand, as instructed
# The dashboard's stack command with <R>, <name> and the executor token filled in, plus the
# observation journal (#95) following this run's stage folders.
JOURNAL="detector_run:=$E/det depth_run:=$E/dpt slam_run:=$E/slam annotation_run:=$E/vlm"
JOURNAL+=" calibration:=$R/calibration.json observation_journal_path:=$R/executor/observation-journal.sqlite"
ARGUS_VEHICLE=x500_stereo ARGUS_GZ_WORLDS_DIR="$SCENE" PX4_GZ_WORLD=flood_dev_a_baseline \
  ARGUS_EXTERNAL_BACKEND="$API" ARGUS_EXECUTOR_KEY="$EX" ARGUS_EXECUTOR_DIR="$R/executor" \
  ARGUS_RUN_DIR="$R" ARGUS_ROS_INSTALL="$ROOT/runtime/ros2_ws/install" \
  ARGUS_EXECUTOR_LAUNCH_ARGS="$JOURNAL" \
  bash simulation/scripts/sitl_executor.sh external > "$E/stack.out" 2>&1 &
STACK=$!
until [ -s "$R/env.txt" ]; do alive "$STACK" || fail "stack: $E/stack.out"; sleep 2; done
QA timeline --api "$API" --run-dir "$R" > "$E/timeline.log" 2>&1 &
TIMELINE=$!
until curl -s -H "Authorization: Bearer $OP" "$API/api/v1/fleet/uav-1" \
  | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin).get("fresh") else 1)' 2> /dev/null; do
  alive "$STACK" || fail "stack: $E/stack.out"; sleep 3
done
EXEC_LAUNCH="$(python3 -c 'import json;print(json.load(open("/tmp/argus/processes.json"))["executor"])' 2> /dev/null)"
say "stack up, uav-1 fresh (executor launch pid $EXEC_LAUNCH)"
grep -q "observation journal" "$R/executor.log" 2> /dev/null && say "executor journal following" \
  || say "executor log has no journal line yet: $R/executor.log"
ARGUS_SLM01_OUT="$E" ARGUS_ORB_NODE="$ORB_NODE" ARGUS_SLAM_INSTALL="$SLAM_INSTALL" \
  experiments/slam/orbslam3/scripts/run_adapter.sh live slam --px4-run "$R" > "$E/slam.log" 2>&1 &
ADAPTER=$!
wait "$UI"; UI_RC=$?; UI=""
[ "$UI_RC" = 0 ] || fail "dashboard script exit $UI_RC: $E/ui.log (checklist not green, or start refused)"
RUN_ID="$(python3 -c "import json;print(json.load(open('$E/ui/start.json'))['run_id'])")"
say "configured run $RUN_ID started from the dashboard"
grep -q "observation journal" "$R/executor.log" || fail "the executor's observation journal is not running: $R/executor.log"

# ---------------------------------------------------------------- 4. the report and OpenClaw's proposal
"$BIN/argus-admin" reports emit flood-dev-a "$REPORT"
say "report emitted; waiting for OpenClaw's proposal"
QA await-proposal --api "$API" --out "$E/review/proposal.json" --expect-zone flood-dev-a \
  --expect-pattern lawnmower --expect-altitude-m 12 --wait-s 600
REVIEW_RC=$?
[ "$REVIEW_RC" = 0 ] || fail "no reviewable lawnmower proposal (exit $REVIEW_RC): $E/review/proposal.json"

# ---------------------------------------------------------------- 5. worker, detector, recorder
# With #162's v2 settings the worker's own limit also covers the after-landing catch-up.
CATCHING_UP=0 VLM_LIMIT_S=1800
grep -q '"after_landing"' "$VLM_SETTINGS" && { CATCHING_UP=1; VLM_LIMIT_S=$((1800 + CATCH_UP_S)); }
"$BIN/argus-vlm" annotate --settings "$VLM_SETTINGS" --weights "$G" \
  --detector-run "$E/det" --out "$E/vlm" --gpu-duty 0.5 --duration-s "$VLM_LIMIT_S" \
  --flight-timeline "$R/timeline.jsonl" > "$E/vlm.log" 2>&1 &
VLM=$!
until_log "$E/vlm.log" "model ready|model unavailable" 600 "$VLM"
grep -E "model (ready|unavailable)" "$E/vlm.log"
grep -q "model unavailable" "$E/vlm.log" && fail "the stand-in did not load (not the contract's evidence)"
# SIGINT stops the detector cleanly; a background job would otherwise ignore it.
env --default-signal=INT "$BIN/argus-detect" live --device cuda --duration-s 1500 --out "$E/det" \
  --condition scene=flood-dev-a/baseline --condition route=lawnmower --condition altitude=12m \
  --condition m2-qa01=live > "$E/det.log" 2>&1 &
DET=$!
until_log "$E/det.log" "subscribed" 400 "$DET"
until_log "$E/vlm.log" "following" 300 "$VLM"
say "worker following the detector"
python3 experiments/replay/raw_replay.py record --px4-run "$R" --out "$A" --flight dispatched \
  --kind development \
  --label "M2-QA01 (#101) live configured run: OpenClaw's lawnmower at 12 m over the flood-dev-a zone (baseline), with init refs and the sealed true path" \
  --with-init-refs --with-truth --stop-after-landing --after-landing-s 3 --wait-for-topics-s 120 \
  --post-stop-observe-s 40 --max-seconds 1500 > "$D/replay/$NAME.log" 2>&1 &
REC=$!
sleep 20
alive "$REC" || fail "the recorder exited: $D/replay/$NAME.log"

# ---------------------------------------------------------------- 6. approval and flight
APPROVE=()
[ "${QA01_APPROVE_CHECKED_ROUTE:-0}" = 1 ] && APPROVE=(--checked)
QA approve --api "$API" --mission "$E/review/proposal.json" "${APPROVE[@]}" \
  || fail "not approved or not dispatched"
DEADLINE=$((SECONDS + 300))
until last 'r.get("armed")'; do [ $SECONDS -ge $DEADLINE ] && fail "not armed within 300 s"; sleep 2; done
say "armed"
DEADLINE=$((SECONDS + 1200))  # the route's estimate is about 425 s
until last 'r.get("landed") and r.get("armed") is False and r.get("state") in ("completed","failed","aborted")'; do
  [ $SECONDS -ge $DEADLINE ] && fail "not landed within 1200 s"; sleep 2
done
say "landed and disarmed: $(tail -1 "$R/timeline.jsonl")"

# ---------------------------------------------------------------- 7. stop the stages; depth; sync
wait "$REC"; say "recorder exit $?"; REC=""
touch "$E/slam/stop"; wait "$ADAPTER"; say "ORB-SLAM3 adapter exit $?"; ADAPTER=""
kill -INT "$DET"; wait "$DET"; say "detector exit $?"; DET=""
if [ "$CATCHING_UP" = 0 ]; then
  touch "$E/vlm/stop"; wait "$VLM"; say "worker exit $?"; VLM=""
else
  grep -E "flight ended|after landing" "$E/vlm.log"
  say "the worker describes after landing (#162) while depth runs; up to $CATCH_UP_S s"
fi
"$BIN/argus-depth" bag --bag "$A/bag" --detections "$E/det" --out "$E/dpt" \
  --calibration "$A/calibration.json" > "$E/dpt.log" 2>&1
say "depth from the recording's stereo bag: exit $?"
if [ "$CATCHING_UP" = 1 ]; then
  DEADLINE=$((SECONDS + CATCH_UP_S))
  while alive "$VLM" && [ $SECONDS -lt $DEADLINE ]; do sleep 5; done
  alive "$VLM" && { say "catch-up limit reached: stopping the worker (the rest: run_ended)"; touch "$E/vlm/stop"; }
  wait "$VLM"; say "worker exit $?"; VLM=""
  grep -E "flight ended|after landing" "$E/vlm.log"
fi
QA wait-sync --api "$API" --run-id "$RUN_ID" --journal "$R/executor/observation-journal.sqlite" \
  || say "WARNING: the journal did not fully synchronize; see GET /api/v1/sync"

# ---------------------------------------------------------------- 8. read-back and end
QA readback --api "$API" --run-id "$RUN_ID" --db "$E/backend/argus.db" \
  --data-dir "$E/backend/data" --slam "$E/slam" --out "$E/readback" --sightings "$E/sightings.json"
"$PY" experiments/slam/orbslam3/slm01.py pass-marks "$E/slam" --px4-run "$R" > "$E/pass-marks.txt" 2>&1
cat "$E/pass-marks.txt"
curl -s -X POST -H "Authorization: Bearer $OP" "$API/api/v1/runs/$RUN_ID/end" > "$E/readback/run-ended.json"
curl -s -H "Authorization: Bearer $OP" "$API/api/v1/runs/$RUN_ID/export" > "$E/readback/run-export-ended.json"
touch "$R/control/timeline-stop"; wait "$TIMELINE"; TIMELINE=""
teardown
trap - EXIT

python3 - "$A" "$E" <<'PY'
import json, sys
from pathlib import Path
a, e = Path(sys.argv[1]), Path(sys.argv[2])
att = json.loads((a / "record-attempt.json").read_text())
m = json.loads((a / "manifest.json").read_text())
print("recording verdict:", att["verdict"], att.get("reasons"))
print("init references listed:", "init_local_position" in m["streams"])
print("sealed reference hash in the manifest:", bool(m["evaluator_truth"].get("sidecar_sha256")))
ui = json.loads((e / "ui" / "summary.json").read_text())
print("dashboard session ok:", ui.get("ok"))
s = json.loads((e / "sightings.json").read_text())
print("sightings:", len(s), "resolved:", sum(x["status"] == "resolved" for x in s))
v = json.loads((e / "vlm" / "summary.json").read_text())
print("annotation requests by kind and state:", v["by_kind"], "reasons:", v["reasons"])
print("deferred in flight (#162):", v.get("deferred_in_flight"), "after landing:", v["run"].get("after_landing"))
PY
du -sh "$E" "$A"
df -h /mnt/c | tail -1
echo "QA01 $NAME DONE $(stamp)"
