#!/usr/bin/env bash
# DOC-M2RUN01 (#164): run M2 in simulation, one terminal per part (README, "Run M2 in simulation").
#
#   bash simulation/scripts/m2_run.sh preflight [--scene flood-dev-a/baseline] [--slam orbslam3]
#   bash simulation/scripts/m2_run.sh up <name> [--scene flood-dev-a/baseline] [--slam orbslam3]
#   bash simulation/scripts/m2_run.sh stack <name>          # PX4, Gazebo, executor (+ journal)
#   bash simulation/scripts/m2_run.sh slam <name>           # only --slam orbslam3: ORB-SLAM3 live
#   bash simulation/scripts/m2_run.sh perception <name>     # VLM worker, detector, recorder; after landing: depth, sync, pass marks
#   bash simulation/scripts/m2_run.sh report <name> [text]  # a synthetic report for the scene's zone
#   bash simulation/scripts/m2_run.sh view <name>           # OPTIONAL Gazebo 3D view (load warning)
#
# A session has no SLAM by default (#190): no ORB-SLAM3 check, no `slam` terminal, and its
# sightings are recorded unplaced (`no_position_source`); the executor journals PX4's local
# position for the airborne gate. `up <name> --slam orbslam3` runs ORB-SLAM3 as before #190.
#
# `up` runs the preflight (m2_preflight.py) and refuses to go on if anything is wrong. It then
# holds the machine's heavy-job lock (ARGUS_HEAVY_LOCK, default
# ~/.local/share/argus-watch/heavy.lock; already held when started under `flock` on it) and
# starts, in data/runs/<name>/:
#   - a backend on :8000 with its own database and keys, the scene's zone added to the reviewed
#     zone catalog, a report monitor `m2-<zone>` watching that zone (the demo monitor's sources
#     and window, its own feed), an operator login, OpenClaw's agent, and uav-1 registered;
#   - the dashboard (Vite) on :5173;
# then prints the next steps and waits; Ctrl-C stops both by PID.
#
# The other parts follow #101's proven configuration (experiments/memory/qa01_flight.sh): the
# stack with the executor's observation journal (#95) following the detector, depth, (with
# ORB-SLAM3) SLAM and annotation folders; ORB-SLAM3 live with #151's guard; the SmolVLM-256M stand-in
# (annotation-live-standin-v1, --gpu-duty 0.5) loaded before the detector; a raw recording
# (--with-init-refs --with-truth); after landing, depth from the recording's stereo bag while the
# executor still journals. The operator does Run setup, the start, the review, approval and
# dispatch in the dashboard; nothing here approves or dispatches.
#
# Each terminal mints its own credentials with argus-admin and keeps them in variables: no token
# is printed or written. The OpenClaw gateway token is read only into the backend's environment.
# Every process a part starts is stopped by its own PID (no pattern kills).
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BIN="$ROOT/.venv/bin"
PY="$BIN/python"
API=http://127.0.0.1:8000
DASHBOARD=http://127.0.0.1:5173
REPORT_TEXT="Flooding everywhere in the zone; families could be anywhere."
cd "$ROOT" || exit 2

usage() { sed -n '4,10p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
say() { echo "[m2 $(date -u +%T)] $*"; }
die() { say "STOP: $*"; exit 1; }
alive() { [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; }
descendants() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do echo "$p"; descendants "$p"; done; }

CMD="${1:-}"; [ -n "$CMD" ] || usage; shift
SCENE=flood-dev-a/baseline
SLAM=none
NAME=""
if [ "$CMD" != preflight ]; then NAME="${1:-}"; [ -n "$NAME" ] || usage; shift; fi
while [ $# -gt 0 ]; do
  case "$1" in
    --scene) SCENE="${2:?--scene <scene_id>/<variant>}"; shift 2 ;;
    --slam) SLAM="${2:?--slam none|orbslam3}"; shift 2 ;;
    *) [ "$CMD" = report ] && break; echo "unknown option: $1" >&2; usage ;;
  esac
done
case "$NAME" in *[!A-Za-z0-9._-]*) die "a session name uses letters, digits, '.', '_' or '-'" ;; esac
case "$SLAM" in none|orbslam3) ;; *) die "--slam is none (the default) or orbslam3" ;; esac
D="${ARGUS_DATA:-$ROOT/data}"
E="$D/runs/$NAME"

# A session's shared, non-secret settings; written by `up`, read by every other part.
# `load_session slam`: the ORB-SLAM3 terminal, refused in a session with no SLAM.
load_session() {
  [ -f "$E/session.env" ] || die "no session $E: start it first with: bash simulation/scripts/m2_run.sh up $NAME"
  set -a
  # shellcheck disable=SC1091
  source "$E/session.env"
  set +a
  M2_SLAM="${M2_SLAM:-orbslam3}"  # a session from before #190 ran ORB-SLAM3
  if [ "${1:-}" = slam ] && [ "$M2_SLAM" != orbslam3 ]; then
    die "session $NAME has no SLAM (#190): there is no ORB-SLAM3 terminal. For ORB-SLAM3, start a new session with: m2_run.sh up <name> --slam orbslam3"
  fi
  curl -sf "$API/api/v1/health" > /dev/null || die "the backend is not up: is terminal 2 (m2_run.sh up $NAME) running?"
}

# mint <kind> [--uav uav-1]: a new principal's token on stdout (captured, never shown).
mint() { "$BIN/argus-admin" principals add --kind "$@" 2> /dev/null | awk '/^token:/{print $2}'; }

ros_env() {
  set +u
  # shellcheck disable=SC1091
  source /opt/ros/jazzy/setup.bash
  # shellcheck disable=SC1091
  source "$ARGUS_DEPS/ws_px4/install/setup.bash"
  set -u
  export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1
}

current_stack() {
  R="$(cat "$E/current-stack" 2>/dev/null)"
  [ -n "$R" ] && [ -d "$R" ] || die "no stack yet: start terminal 3 (m2_run.sh stack $NAME) first"
}

# api <token> <path>: GET the backend API as that principal.
api() { curl -sf -H "Authorization: Bearer $1" "$API/api/v1$2"; }

# ======================================================================== preflight
if [ "$CMD" = preflight ]; then
  exec python3 simulation/scripts/m2_preflight.py --scene "$SCENE" --slam "$SLAM"
fi

# ======================================================================== up (the launcher)
if [ "$CMD" = up ]; then
  [ -e "$E" ] && die "$E exists; use a new session name (a run is never overwritten)"
  LOCK="${ARGUS_HEAVY_LOCK:-$HOME/.local/share/argus-watch/heavy.lock}"
  mkdir -p "$D/runs" "$(dirname "$LOCK")"
  RESOLVED="$(mktemp)"
  python3 simulation/scripts/m2_preflight.py --scene "$SCENE" --slam "$SLAM" --env-out "$RESOLVED"
  STATUS=$?
  if [ $STATUS -ne 0 ]; then rm -f "$RESOLVED"; say "refusing to start: fix the problems above"; exit 2; fi
  # Hold the heavy-job lock for the session, unless it is already ours (started under flock).
  HELD=0
  for fd in /proc/$$/fd/*; do [ "$(readlink "$fd")" = "$LOCK" ] && HELD=1; done
  if [ $HELD = 0 ]; then
    exec 9>> "$LOCK"
    flock -n 9 || { rm -f "$RESOLVED"; die "another heavy job took $LOCK"; }
  fi

  mkdir -p "$E/backend/data" "$E/zones" "$E/monitors"
  # shellcheck disable=SC1090
  source "$RESOLVED"
  ZONE_FILE="$(ls "$M2_SCENE_DIR"/zones/*.json | head -1)"
  ZONE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["zone"]["zone_id"])' "$ZONE_FILE")"
  WORLD="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["world_name"])' "$M2_SCENE_DIR/manifest.json")"
  MONITOR_ID="m2-$ZONE"
  # The reviewed zone catalog plus the generated scene's own zone; a monitor watching that zone
  # with the demo monitor's sources and window and this session's own feed (as #101).
  cp config/zones/*.json "$E/zones/" && cp "$ZONE_FILE" "$E/zones/"
  python3 - "$E/monitors/$MONITOR_ID.json" "$E/feed.jsonl" "$ZONE" "$NAME" <<'PY'
import json, sys
path, feed, zone, name = sys.argv[1:]
m = json.load(open("config/monitors/demo.json"))
m |= {"feed_path": feed, "zone_ids": [zone],
      "note": f"M2 session {name} (#164): the demo monitor's sources and window, watching {zone}."}
json.dump(m, open(path, "w"), indent=2)
PY
  touch "$E/feed.jsonl"
  {
    for kv in "NAME=$NAME" "E=$E" "M2_ZONE=$ZONE" "M2_WORLD=$WORLD" "M2_MONITOR_ID=$MONITOR_ID" \
      "ARGUS_ZONES_DIR=$E/zones" "ARGUS_MONITORS_DIR=$E/monitors" \
      "ARGUS_REPORT_MONITOR=$E/monitors/$MONITOR_ID.json" \
      "ARGUS_DATABASE_URL=sqlite:///$E/backend/argus.db" \
      "ARGUS_PRINCIPALS_FILE=$E/backend/principals.json" "ARGUS_DATA_DIR=$E/backend/data"; do
      printf '%s=%q\n' "${kv%%=*}" "${kv#*=}"
    done
    cat "$RESOLVED"
  } > "$E/session.env"
  rm -f "$RESOLVED"
  set -a
  # shellcheck disable=SC1091
  source "$E/session.env"
  set +a

  say "session $NAME: $E (scene $M2_SCENE_ID/$M2_VARIANT, zone $ZONE, monitor $MONITOR_ID, SLAM $M2_SLAM)"
  "$BIN/alembic" -c apps/backend/alembic.ini upgrade head > "$E/backend/migrate.log" 2>&1 \
    || die "database migration failed: $E/backend/migrate.log"
  OPID="$("$BIN/argus-admin" principals add --kind operator 2> /dev/null | awk '/^principal_id:/{print $2}')"
  PASSWORD="${ARGUS_CONSOLE_PASSWORD:-operator}"
  echo "$PASSWORD" | "$BIN/argus-admin" principals set-password --name operator \
    --principal-id "$OPID" --password-stdin > /dev/null || die "could not set the operator password"
  AGENT_ID="$("$BIN/argus-admin" principals add --kind agent 2> /dev/null | awk '/^principal_id:/{print $2}')"
  "$BIN/argus-admin" uavs add uav-1 --model gz_x500_stereo --namespace uav_1 > /dev/null \
    || die "could not register uav-1"

  BACKEND="" VITE=""
  teardown() {
    trap - EXIT INT TERM
    say "stopping the dashboard and the backend"
    alive "$VITE" && { kill -TERM "$VITE"; wait "$VITE"; }
    alive "$BACKEND" && { kill -TERM "$BACKEND"; wait "$BACKEND"; }
    say "stopped"
  }
  trap teardown EXIT
  trap 'exit 130' INT TERM
  # The gateway token goes only into the backend's and the tool check's environment.
  (
    ARGUS_OPENCLAW_TOKEN="$(cat "$HOME/.openclaw-argus/argus-gateway.token")"
    export ARGUS_OPENCLAW_TOKEN ARGUS_OPENCLAW_MODEL="${ARGUS_OPENCLAW_MODEL:-openai/gpt-6-sol}"
    export ARGUS_AGENT_PRINCIPAL_ID="$AGENT_ID"
    "$BIN/argus-admin" openclaw check-tools > "$E/backend/check-tools.log" 2>&1 \
      || { echo "OpenClaw does not forward the ARGUS tools: $E/backend/check-tools.log" >&2; exit 1; }
    exec "$BIN/uvicorn" argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000 \
      > "$E/backend/backend.log" 2>&1 9>&-
  ) &
  BACKEND=$!
  until curl -sf "$API/api/v1/health" > /dev/null; do
    alive "$BACKEND" || die "the backend did not start: $E/backend/check-tools.log, $E/backend/backend.log"
    sleep 1
  done
  say "backend up on $API (OpenClaw forwards the ARGUS tools)"
  (cd apps/dashboard && exec node_modules/.bin/vite --host 127.0.0.1 --port 5173 --strictPort 9>&-) \
    > "$E/vite.log" 2>&1 &
  VITE=$!
  until curl -sf "$DASHBOARD" > /dev/null; do alive "$VITE" || die "the dashboard did not start: $E/vite.log"; sleep 1; done
  say "dashboard up on $DASHBOARD"

  S="bash simulation/scripts/m2_run.sh"
  PW_NOTE="operator / operator"
  [ -n "${ARGUS_CONSOLE_PASSWORD:-}" ] && PW_NOTE="operator / (your ARGUS_CONSOLE_PASSWORD)"
  if [ "$M2_SLAM" = orbslam3 ]; then
    SLAM_CHOICE="SLAM orbslam3-stereo-inertial-v1"
    LAUNCH_NOTE="The launch commands it shows are the next two terminals"
    SLAM_STEP="3. Terminal 4, ORB-SLAM3:     $S slam $NAME
   wait for: \"live: waiting for\""
    MARKS="#91's pass marks"
  else
    SLAM_CHOICE="SLAM: No SLAM (the default)"
    LAUNCH_NOTE="The launch command it shows is the next terminal"
    SLAM_STEP="3. No SLAM: there is no terminal 4. Sightings are recorded unplaced."
    MARKS="#91's three pass marks that do not concern ORB-SLAM3"
  fi
  tee "$E/next-steps.txt" <<EOF

================================ M2 session $NAME is up ================================
Backend $API and dashboard $DASHBOARD. Leave this terminal running; Ctrl-C stops both.

1. Dashboard: open $DASHBOARD and sign in as $PW_NOTE.
   Run setup: a new profile with UAV uav-1, scenario $M2_SCENE_ID / $M2_VARIANT,
   report monitor $MONITOR_ID and $SLAM_CHOICE. Save it, then Prepare.
   $LAUNCH_NOTE, with <R>, <name> and the token
   filled in by this script.
2. Terminal 3, the stack:     $S stack $NAME
   wait for: "stack ready: uav-1 fresh"
$SLAM_STEP
4. Dashboard: the readiness checklist turns green; click Start run.
5. Terminal 5, perception:    $S perception $NAME
   wait for: ">>> NOW: review the proposal in the dashboard"
6. Terminal 6, the report:    $S report $NAME
   OpenClaw's proposal appears in the dashboard about 30 s later (Missions).
7. Dashboard: open the mission, review the route, Approve (and confirm), then Dispatch.
   Terminal 5 follows the flight; after landing it stops the stages, computes depth,
   synchronizes the journal and prints $MARKS.
8. Dashboard: look at Sightings, then End run. Ctrl-C terminal 3, then this one.

Optional 3D view (adds load; a run with it open ended in a PX4 failsafe): $S view $NAME
Logs: $E/  (backend/, stack-*/, slam/ (with ORB-SLAM3), det/, vlm/, dpt/, perception.log)
=======================================================================================
EOF
  while alive "$BACKEND" && alive "$VITE"; do sleep 2; done
  alive "$BACKEND" || die "the backend stopped: $E/backend/backend.log"
  die "the dashboard stopped: $E/vite.log"
fi

# ======================================================================== stack
if [ "$CMD" = stack ]; then
  load_session
  R="$E/stack-$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$R/control"
  echo "$R" > "$E/current-stack"
  EX="$(mint executor --uav uav-1)"; OP="$(mint operator)"
  [ -n "$EX" ] && [ -n "$OP" ] || die "could not create the stack's credentials"
  # #95's observation journal follows this session's stage folders (as #101). With no SLAM
  # (#190) it follows no SLAM folder, and the executor journals PX4's local position itself.
  JOURNAL="detector_run:=$E/det depth_run:=$E/dpt annotation_run:=$E/vlm"
  FOLLOWED="det,dpt,vlm"
  if [ "$M2_SLAM" = orbslam3 ]; then JOURNAL+=" slam_run:=$E/slam"; FOLLOWED="det,dpt,slam,vlm"; fi
  JOURNAL+=" calibration:=$R/calibration.json observation_journal_path:=$R/executor/observation-journal.sqlite"
  say "the dashboard's stack command, filled in (<R> = $R, the token stays hidden):"
  echo "  ARGUS_VEHICLE=x500_stereo ARGUS_GZ_WORLDS_DIR=$M2_SCENE_DIR PX4_GZ_WORLD=$M2_WORLD \\"
  echo "  ARGUS_EXTERNAL_BACKEND=$API ARGUS_EXECUTOR_KEY=<uav-1 executor token> \\"
  echo "  ARGUS_EXECUTOR_DIR=$R/executor ARGUS_RUN_DIR=$R GZ_FUEL_CACHE_PATH=$ARGUS_DATA/fuel \\"
  echo "  ARGUS_EXECUTOR_LAUNCH_ARGS='<the journal folders>' bash simulation/scripts/sitl_executor.sh external"
  STACK="" TIMELINE="" EXEC_LAUNCH=""
  teardown() {
    trap - EXIT INT TERM
    say "stopping the stack"
    alive "$TIMELINE" && { touch "$R/control/timeline-stop"; wait "$TIMELINE"; }
    local left=""
    [ -n "$EXEC_LAUNCH" ] && left="$EXEC_LAUNCH $(descendants "$EXEC_LAUNCH")"
    alive "$STACK" && { kill -TERM "$STACK"; wait "$STACK"; }
    # sitl_executor.sh external can leave the executor running (M2-UI01): stop it by PID.
    for p in $left; do alive "$p" && { say "stopping leftover executor process $p"; kill -TERM "$p"; }; done
    say "stack stopped; its artifacts: $R"
  }
  trap teardown EXIT
  trap 'exit 130' INT TERM
  ARGUS_VEHICLE=x500_stereo ARGUS_GZ_WORLDS_DIR="$M2_SCENE_DIR" PX4_GZ_WORLD="$M2_WORLD" \
    ARGUS_EXTERNAL_BACKEND="$API" ARGUS_EXECUTOR_KEY="$EX" ARGUS_EXECUTOR_DIR="$R/executor" \
    ARGUS_RUN_DIR="$R" GZ_FUEL_CACHE_PATH="$ARGUS_DATA/fuel" ARGUS_EXECUTOR_LAUNCH_ARGS="$JOURNAL" \
    bash simulation/scripts/sitl_executor.sh external > "$R/stack.out" 2>&1 &
  STACK=$!
  unset EX
  say "starting PX4, Gazebo and the executor (about a minute): $R/stack.out"
  until [ -s "$R/env.txt" ]; do alive "$STACK" || die "the stack stopped: $R/stack.out"; sleep 2; done
  # Vehicle state at about 2 Hz into <R>/timeline.jsonl: the recorder stops on it after landing
  # and #91's pass marks read it.
  QA01_TOKEN="$OP" "$PY" experiments/memory/qa01.py timeline --api "$API" --run-dir "$R" \
    > "$R/timeline.log" 2>&1 &
  TIMELINE=$!
  until api "$OP" /fleet/uav-1 | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin).get("fresh") else 1)' 2> /dev/null; do
    alive "$STACK" || die "the stack stopped: $R/stack.out"
    sleep 3
  done
  EXEC_LAUNCH="$(python3 -c 'import json;print(json.load(open("/tmp/argus/processes.json"))["executor"])' 2> /dev/null)"
  grep -q "observation journal" "$R/executor.log" 2> /dev/null \
    && say "executor journal following $E/{$FOLLOWED}" \
    || say "note: no journal line in $R/executor.log yet"
  say "stack ready: uav-1 fresh. Leave it running; Ctrl-C stops it (after the run has ended)."
  wait "$STACK"
  exit $?
fi

# ======================================================================== slam
if [ "$CMD" = slam ]; then
  load_session slam
  current_stack
  [ -e "$E/slam" ] && die "$E/slam exists: ORB-SLAM3 already ran in this session; start a new session"
  say "the dashboard's ORB-SLAM3 command, filled in (<name> = slam, <R> = $R):"
  echo "  experiments/slam/orbslam3/scripts/run_adapter.sh live slam --px4-run $R"
  say "it stops by itself after landing (terminal 5 touches $E/slam/stop)"
  ARGUS_SLM01_OUT="$E" exec experiments/slam/orbslam3/scripts/run_adapter.sh live slam --px4-run "$R"
fi

# ======================================================================== report
if [ "$CMD" = report ]; then
  load_session
  TEXT="${*:-$REPORT_TEXT}"
  "$BIN/argus-admin" reports emit "$M2_ZONE" "$TEXT" || die "the report was not written"
  say "report emitted for $M2_ZONE; OpenClaw analyses it about 30 s after the last report"
  exit 0
fi

# ======================================================================== view (optional)
if [ "$CMD" = view ]; then
  load_session
  cat <<'EOF'
WARNING: the Gazebo 3D view is OPTIONAL and adds load. On the 8 GB reference laptop the owner's
run with it open (m2-demo-3, 2026-12-11) ended in a PX4 failsafe, and all four of #91's pass
marks failed (real-time factor 0.87, ORB-SLAM3 fell behind, swap grew 2.4 GB). The guide's
run of record is flown without it. Close it before Dispatch if you open it now.
EOF
  read -r -p "Open the 3D view anyway? [y/N] " answer
  [ "$answer" = y ] || [ "$answer" = Y ] || exit 0
  set +u
  # shellcheck disable=SC1091
  source simulation/scripts/gz_harmonic_env.sh && source simulation/scripts/gpu_render_env.sh \
    && source "$ARGUS_DEPS/PX4-Autopilot/build/px4_sitl_default/rootfs/gz_env.sh" || exit 1
  set -u
  export GZ_FUEL_CACHE_PATH="$ARGUS_DATA/fuel" GZ_SIM_RESOURCE_PATH="${GZ_SIM_RESOURCE_PATH:-}:$ROOT/simulation/models"
  GZ_IP=127.0.0.1 exec gz sim -g --render-engine-gui "$ARGUS_GZ_RENDER_PLUGIN"
fi

# ======================================================================== perception
if [ "$CMD" = perception ]; then
  load_session
  current_stack
  A="$ARGUS_DATA/replay/$NAME"
  for p in "$E/vlm" "$E/det" "$E/dpt" "$A"; do [ -e "$p" ] && die "$p exists: perception already ran; start a new session"; done
  if [ "$M2_SLAM" = orbslam3 ]; then
    [ -d "$E/slam" ] || die "start ORB-SLAM3 first (terminal 4: m2_run.sh slam $NAME)"
  fi
  OP="$(mint operator)"; [ -n "$OP" ] || die "could not create the perception terminal's credentials"
  ros_env
  mkdir -p "$ARGUS_DATA/replay"
  LOG="$E/perception.log"
  exec > >(tee -a "$LOG") 2>&1
  VLM="" DET="" REC=""
  teardown() {
    trap - EXIT INT TERM
    alive "$REC" && { kill -TERM "$REC"; wait "$REC"; }
    alive "$DET" && { kill -INT "$DET"; wait "$DET"; }
    alive "$VLM" && { touch "$E/vlm/stop"; wait "$VLM"; }
    say "perception stopped"
  }
  trap teardown EXIT
  trap 'exit 130' INT TERM
  last() { tail -1 "$R/timeline.jsonl" 2> /dev/null | python3 -c "import json,sys;r=json.loads(sys.stdin.read());sys.exit(0 if $1 else 1)" 2> /dev/null; }
  until_log() { # until_log <file> <regex> <timeout s> <pid>
    local deadline=$((SECONDS + $3))
    until grep -qE "$2" "$1" 2> /dev/null; do
      [ $SECONDS -ge $deadline ] && die "no '$2' in $1 within $3 s"
      alive "$4" || die "$1: the process exited before '$2'"
      sleep 2
    done
  }

  say "waiting for the configured run: click Start run in the dashboard when the checklist is green"
  until RUN_ID="$(api "$OP" /runs/active | python3 -c 'import json,sys;print(json.load(sys.stdin)["run_id"])' 2> /dev/null)"; do sleep 5; done
  say "configured run $RUN_ID is active"
  grep -q "observation journal" "$R/executor.log" || die "the executor's observation journal is not running: $R/executor.log"

  "$BIN/argus-vlm" annotate --settings config/vlm/annotation-live-standin-v1.json --weights "$ARGUS_VLM_WEIGHTS" \
    --detector-run "$E/det" --out "$E/vlm" --gpu-duty 0.5 --duration-s 3600 > "$E/vlm.log" 2>&1 &
  VLM=$!
  say "loading the VLM stand-in (SmolVLM-256M, not admitted)"
  until_log "$E/vlm.log" "model ready|model unavailable" 600 "$VLM"
  grep -q "model unavailable" "$E/vlm.log" && die "the stand-in did not load: $E/vlm.log"
  # SIGINT stops the detector cleanly; a background job would otherwise ignore it.
  env --default-signal=INT "$BIN/argus-detect" live --device cuda --duration-s 3600 --out "$E/det" \
    --weights "$ARGUS_DETECTOR_WEIGHTS" --condition "scene=$M2_SCENE_ID/$M2_VARIANT" \
    --condition "m2-run=$NAME" > "$E/det.log" 2>&1 &
  DET=$!
  until_log "$E/det.log" "subscribed" 400 "$DET"
  until_log "$E/vlm.log" "following" 300 "$VLM"
  say "detector subscribed; the worker follows it"
  python3 experiments/replay/raw_replay.py record --px4-run "$R" --out "$A" --flight dispatched \
    --kind development \
    --label "M2 session $NAME (#164 guide): the dispatched flight over $M2_ZONE ($M2_SCENE_ID/$M2_VARIANT), with init refs and the sealed true path" \
    --with-init-refs --with-truth --stop-after-landing --after-landing-s 3 --wait-for-topics-s 120 \
    --post-stop-observe-s 40 --max-seconds 3000 > "$ARGUS_DATA/replay/$NAME.log" 2>&1 &
  REC=$!
  sleep 20
  alive "$REC" || die "the recorder exited: $ARGUS_DATA/replay/$NAME.log"
  say "recording to $A"
  say "=================================================================="
  say ">>> NOW: review the proposal in the dashboard, then Approve and Dispatch <<<"
  say "    (no proposal yet? run terminal 6: m2_run.sh report $NAME)"
  say "=================================================================="
  until last 'r.get("armed")'; do alive "$REC" || die "the recorder stopped before takeoff: $ARGUS_DATA/replay/$NAME.log"; sleep 2; done
  say "armed: the flight is under way"
  DEADLINE=$((SECONDS + 1800))
  until last 'r.get("landed") and r.get("armed") is False and r.get("state") in ("completed","failed","aborted")'; do
    [ $SECONDS -ge $DEADLINE ] && die "not landed within 1800 s"; sleep 2
  done
  say "landed and disarmed: $(tail -1 "$R/timeline.jsonl")"

  wait "$REC"; say "recorder exit $?"; REC=""
  if [ "$M2_SLAM" = orbslam3 ]; then
    touch "$E/slam/stop"
    for _ in $(seq 1 120); do [ -f "$E/slam/run-end.json" ] && break; sleep 1; done
    say "ORB-SLAM3: $(cat "$E/slam/run-end.json" 2> /dev/null || echo 'not ended within 120 s; see terminal 4')"
  fi
  kill -INT "$DET"; wait "$DET"; say "detector exit $?"; DET=""
  touch "$E/vlm/stop"; wait "$VLM"; say "worker exit $?"; VLM=""
  "$BIN/argus-depth" bag --bag "$A/bag" --detections "$E/det" --out "$E/dpt" \
    --calibration "$A/calibration.json" > "$E/dpt.log" 2>&1
  say "depth from the recording's stereo bag: exit $?"
  SYNC_ARGS=() READ_ARGS=() MARKS_ARGS=(--out "$E/pass-marks.json")
  if [ "$M2_SLAM" = orbslam3 ]; then
    READ_ARGS=(--slam "$E/slam"); MARKS_ARGS=("$E/slam")
  else
    SYNC_ARGS=(--no-slam)
  fi
  QA01_TOKEN="$OP" "$PY" experiments/memory/qa01.py wait-sync --api "$API" --run-id "$RUN_ID" \
    --journal "$R/executor/observation-journal.sqlite" "${SYNC_ARGS[@]}" \
    || say "WARNING: the journal did not fully synchronize; see GET /api/v1/sync"
  QA01_TOKEN="$OP" "$PY" experiments/memory/qa01.py readback --api "$API" --run-id "$RUN_ID" \
    --db "$E/backend/argus.db" --data-dir "$E/backend/data" "${READ_ARGS[@]}" \
    --out "$E/readback" --sightings "$E/sightings.json" > "$E/readback.log" 2>&1 \
    || say "WARNING: the read-back failed: $E/readback.log"
  "$PY" experiments/slam/orbslam3/slm01.py pass-marks "${MARKS_ARGS[@]}" --px4-run "$R" > "$E/pass-marks.txt" 2>&1
  say "#91's pass marks ($E/pass-marks.txt; with no SLAM, the three that do not concern ORB-SLAM3):"
  cat "$E/pass-marks.txt"
  python3 - "$A" "$E" <<'PY'
import json, sys
from pathlib import Path
a, e = Path(sys.argv[1]), Path(sys.argv[2])
try:
    att = json.loads((a / "record-attempt.json").read_text())
    print("recording verdict:", att["verdict"], att.get("reasons"))
except (OSError, ValueError, KeyError) as error:
    print("recording verdict: unreadable:", error)
try:
    s = json.loads((e / "sightings.json").read_text())
    reasons = {}
    for x in s:
        if x["status"] != "resolved":
            reasons[x["unresolved_reason"]] = reasons.get(x["unresolved_reason"], 0) + 1
    print("sightings:", len(s), "resolved:", sum(x["status"] == "resolved" for x in s), "unplaced:", reasons)
except (OSError, ValueError, KeyError) as error:
    print("sightings: unreadable:", error)
PY
  say "=================================================================="
  say ">>> DONE: look at Sightings in the dashboard, then End run. Then Ctrl-C terminal 3 and terminal 2. <<<"
  say "=================================================================="
  exit 0
fi

usage
