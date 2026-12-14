"""M2-QA01 (#101) evidence helper: the live configured run's glue, its read-back and reproduction.

The live run (``qa01_flight.sh``, machine tab) calls:

    qa01.py timeline --api URL --run-dir R
        PX4 vehicle state and the execution state, about 2 Hz, into ``R/timeline.jsonl`` (the
        format ``executor_scenario.py`` writes). The raw recorder (#89) reads it to stop after
        landing; ``sitl_executor.sh external`` has no scenario script to write it.
    qa01.py await-proposal --api URL --out F [--expect-zone flood-dev-a --expect-pattern lawnmower
            --expect-altitude-m 12]
        Waits for OpenClaw's proposal in the active run, prints it for review (report, rationale,
        survey, compiled route) and checks the zone and route; the mission view goes to F.
    qa01.py approve --api URL --mission F [--checked]
        The operator's approval of exactly the reviewed revision and authorization hash, then
        dispatch. Asks y/N on the terminal unless ``--checked`` (the route check of
        ``await-proposal`` stands in for the prompt, as #100's flights did).
    qa01.py wait-sync --api URL --run-id ID --journal J [--no-slam]
        Until the executor's observation journal (#95) is acknowledged to its last entry and
        every stage (detector, depth, SLAM, annotations; with ``--no-slam`` (#190) no SLAM)
        has ended. The executor's own PX4 local-position samples (#190), which it journals for
        as long as it runs, are not waited for.
    qa01.py readback --api URL --run-id ID --db DB --data-dir DIR [--slam S] --out DIR
            --sightings F
        The API views, the run export and configuration, ``argus-admin observations verify``,
        ``list`` and ``show`` (the first resolved sighting), the historical corrections
        (``history.json``, only with ``--slam``), and ``sightings.json`` (each sighting with its
        detector candidate and its mission-frame capture pose) for ``match``.

After the flight (implementation tab, under the heavy lock):

    qa01.py replay --archive A --out DIR [--orb-node N --slam-install I]
        The run's raw recording replayed at 1x in ROS domain 89 through the same detector
        (``argus-detect live``, CUDA) and ORB-SLAM3 (``run_adapter.sh replay``), then
        ``argus-depth bag`` on the recording's bag, then #92's after-flight ingest into a
        scratch store and ``sightings.json``. No VLM, no executor, no PX4 or Gazebo.
    qa01.py match --live DIR --replay DIR --archive A --out DIR
        Sightings matched by image fingerprint (the detector's image SHA-256, which its
        candidate IDs embed): same detections, same depth, capture poses and positions compared
        with #91's bounds. Every difference is classified with its cause.
    qa01.py hashes --live DIR --replay DIR --archive A --scene DIR --out DIR
        Versions, calibration, scene and recording hashes of the live run, the recording and
        the replay.

Each run folder has the same layout: ``det/`` (argus-detect), ``dpt/`` (argus-depth), ``slam/``
(the ORB-SLAM3 adapter run) and ``sightings.json``; the live one also ``vlm/``, ``stack/``,
``backend/`` and ``readback/``. Nothing here reads evaluator truth; the truth check is
``experiments/evaluation/qa01_truth.py``. Secrets: the operator token comes from
``QA01_TOKEN`` and is never printed or written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENV = ROOT / ".venv" / "bin"
ROS = "source /opt/ros/jazzy/setup.bash; source $HOME/argus-deps/ws_px4/install/setup.bash"
NS = 1_000_000_000

# #91's frozen bound (memory against native history): a capture pose within 1 mm and 0.05° is
# the same pose. Live and replayed ORB-SLAM3 are separate runs and ORB-SLAM3 is not
# deterministic (#91, #100), so larger differences are classified, never hidden.
POSE_BOUND_M = 0.001
POSE_BOUND_DEG = 0.05
BOX_TOLERANCE_PX = 0.01
"""Boxes are recorded to 0.01 px."""
CONFIDENCE_TOLERANCE = 1e-6
DEPTH_TOLERANCE_M = 1e-6


def log(message: str) -> None:
    print(f"[qa01 {datetime.now(UTC).strftime('%H:%M:%S')}] {message}", flush=True)


def lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for text in path.read_text().splitlines():
        if text.strip():
            try:
                out.append(json.loads(text))
            except ValueError:
                continue  # a line still being written
    return out


def load(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.is_file() else None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str) + "\n")


# ---------------------------------------------------------------- the backend API


class Api:
    def __init__(self, base: str, token: str | None = None) -> None:
        self.base = base.rstrip("/") + "/api/v1"
        self.token = token if token is not None else os.environ.get("QA01_TOKEN", "")
        if not self.token:
            raise SystemExit("set QA01_TOKEN to the operator's token")

    def call(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())

    def try_call(self, method: str, path: str, body: dict | None = None):
        try:
            return self.call(method, path, body)
        except urllib.error.HTTPError as error:
            return {"http_status": error.code, "body": error.read().decode(errors="replace")}


def active_run_id(api: Api) -> str:
    return api.call("GET", "/runs/active")["run_id"]


# ---------------------------------------------------------------- live: timeline sampler


def timeline_record(uav: dict, execution: dict | None, wall: float) -> dict:
    """One sample in ``executor_scenario.py``'s timeline format."""

    return {
        "wall": wall,
        "state": execution and execution["state"],
        "claims": execution and execution.get("claim_count"),
        "position": uav.get("position"),
        "speed": uav.get("speed_m_s"),
        "fresh": uav.get("fresh"),
        "armed": uav.get("armed"),
        "landed": uav.get("landed"),
        "mode": uav.get("flight_mode"),
    }


def cmd_timeline(args) -> int:
    api = Api(args.api)
    path = args.run_dir / "timeline.jsonl"
    stop = args.run_dir / "control" / "timeline-stop"
    halted = False

    def halt(_sig, _frame):
        nonlocal halted
        halted = True

    signal.signal(signal.SIGTERM, halt)
    signal.signal(signal.SIGINT, halt)
    execution, checked = None, 0.0
    with path.open("a", encoding="utf-8") as out:
        while not halted and not stop.exists():
            now = time.time()
            record: dict = {"wall": now}
            try:
                if now - checked >= 2.0:
                    checked = now
                    execution = latest_execution(api)
                record = timeline_record(api.call("GET", "/fleet/uav-1"), execution, now)
            except (urllib.error.URLError, OSError, KeyError, ValueError) as error:
                record["error"] = str(error)[:200]
            out.write(json.dumps(record) + "\n")
            out.flush()
            time.sleep(args.period_s)
    return 0


def latest_execution(api: Api) -> dict | None:
    try:
        run_id = active_run_id(api)
    except urllib.error.HTTPError:
        return None
    missions = api.call("GET", f"/missions?run_id={run_id}")
    for summary in sorted(missions, key=lambda m: m["created_at"], reverse=True):
        view = api.call("GET", f"/missions/{summary['mission_id']}")
        if view["executions"]:
            return view["executions"][-1]
    return None


# ---------------------------------------------------------------- live: review and approval


def envelope_zone_id(envelope: dict) -> str | None:
    """The envelope's zone ID. The mission view nests it: ``envelope.zone.zone_id``."""

    zone = envelope.get("zone")
    return zone.get("zone_id") if isinstance(zone, dict) else None


def route_check(view: dict, pattern: str, altitude_m: float, zone_id: str | None = None) -> dict:
    """The reviewed revision's compiled route against what this run must fly."""

    revision = view["revisions"][-1]
    route = revision.get("route") or {}
    waypoints = route.get("waypoints") or []
    heights = sorted({round(w["position"]["up_m"], 3) for w in waypoints})
    problems = []
    if view["origin"] != "agent":
        problems.append(f"origin {view['origin']}, not an OpenClaw proposal")
    if view["status"] != "pending_review":
        problems.append(f"status {view['status']}, not pending_review")
    zone = envelope_zone_id(revision.get("envelope") or {})
    if zone_id is not None and zone != zone_id:
        problems.append(f"zone {zone}, expected {zone_id}")
    if route.get("pattern") != pattern:
        problems.append(f"pattern {route.get('pattern')}, expected {pattern}")
    if route.get("altitude_m") is None or abs(route["altitude_m"] - altitude_m) > 1e-9:
        problems.append(f"route altitude {route.get('altitude_m')} m, expected {altitude_m} m")
    if not waypoints or heights != [round(altitude_m, 3)]:
        problems.append(f"waypoint heights {heights}, expected all {altitude_m} m")
    return {
        "mission_id": view["mission_id"],
        "revision": revision["revision"],
        "authorization_hash": revision["authorization_hash"],
        "route_hash": revision.get("route_hash"),
        "pattern": route.get("pattern"),
        "generator_version": route.get("generator_version"),
        "altitude_m": route.get("altitude_m"),
        "waypoints": len(waypoints),
        "length_m": route.get("length_m"),
        "estimated_duration_sim_s": route.get("estimated_duration_sim_s"),
        "zone_id": zone,
        "survey": (revision.get("envelope") or {}).get("survey"),
        "ok": not problems,
        "problems": problems,
    }


def print_review(view: dict, check: dict, reports: list[dict]) -> None:
    revision = view["revisions"][-1]
    envelope = revision["envelope"]
    print(f"\n=== OpenClaw proposal: mission {view['mission_id']} (revision {check['revision']})")
    for report in reports:
        print(f"report: {report.get('text') or report.get('body') or report}")
    print(f"objective: {envelope.get('objective')}")
    print(f"rationale: {view.get('rationale')}")
    print(f"zone {envelope_zone_id(envelope)}, UAVs {envelope.get('uav_ids')}")
    print(f"limits: {envelope.get('limits')}")
    print(f"survey: {check['survey']}")
    print(
        f"route: {check['pattern']} ({check['generator_version']}), {check['altitude_m']} m, "
        f"{check['waypoints']} waypoints, {check['length_m']} m, "
        f"about {check['estimated_duration_sim_s']} s"
    )
    for w in (revision.get("route") or {}).get("waypoints", []):
        p = w["position"]
        print(f"   {p['east_m']:7.2f} {p['north_m']:7.2f} {p['up_m']:5.2f}")
    print(f"route hash {check['route_hash']}")
    print("route check:", "as expected" if check["ok"] else f"NOT as expected: {check['problems']}")


def cmd_await_proposal(args) -> int:
    api = Api(args.api)
    run_id = active_run_id(api)
    deadline = time.monotonic() + args.wait_s
    seen: set[str] = set()
    while time.monotonic() < deadline:
        for summary in api.call("GET", f"/missions?run_id={run_id}"):
            if summary["origin"] != "agent" or summary["mission_id"] in seen:
                continue
            seen.add(summary["mission_id"])
            view = api.call("GET", f"/missions/{summary['mission_id']}")
            if view["status"] != "pending_review":
                continue
            reports = [
                r
                for r in api.try_call("GET", f"/reports?run_id={run_id}") or []
                if isinstance(r, dict) and r.get("report_id") in set(view["source_report_ids"])
            ]
            analyses = api.try_call("GET", f"/agent/analyses?run_id={run_id}")
            check = route_check(view, args.expect_pattern, args.expect_altitude_m, args.expect_zone)
            write_json(
                args.out,
                {"mission": view, "check": check, "reports": reports, "analyses": analyses},
            )
            print_review(view, check, reports)
            return 0 if check["ok"] else 1
        time.sleep(3)
    print(f"no OpenClaw proposal within {args.wait_s} s; see GET /api/v1/agent/analyses")
    return 2


def cmd_approve(args) -> int:
    api = Api(args.api)
    reviewed = json.loads(args.mission.read_text())
    check = reviewed["check"]
    if not check["ok"]:
        print(f"refusing: the reviewed route is not as expected: {check['problems']}")
        return 1
    if not args.checked:
        with open("/dev/tty") as tty:
            print(
                f"Approve and dispatch mission {check['mission_id']} revision "
                f"{check['revision']} (the route above)? [y/N] ",
                end="",
                flush=True,
            )
            if tty.readline().strip() != "y":
                print("not approved")
                return 1
    mission = check["mission_id"]
    approved = api.call(
        "POST",
        f"/missions/{mission}/approve",
        {"expected_revision": check["revision"], "authorization_hash": check["authorization_hash"]},
    )
    log(f"approved {mission} revision {check['revision']} hash {check['authorization_hash']}")
    deadline = time.monotonic() + 120
    while not api.call("GET", f"/missions/{mission}")["readiness"]["ready"]:
        if time.monotonic() > deadline:
            print("not ready within 120 s:", api.call("GET", f"/missions/{mission}")["readiness"])
            return 1
        time.sleep(1)
    dispatched = api.call(
        "POST", f"/missions/{mission}/dispatch", {"expected_revision": check["revision"]}
    )
    log(f"dispatched {mission}")
    write_json(
        args.mission.with_name(args.mission.stem + "-dispatched.json"),
        {"approved": approved, "dispatched": dispatched, "wall": time.time()},
    )
    return 0


# ---------------------------------------------------------------- live: synchronization


CONTINUOUS_KINDS = ("local_position",)
"""Entries the executor journals for as long as it runs (#190's PX4 local position)."""


def journal_state(path: Path) -> tuple[int, int]:
    """(last sequence, acknowledged through) of the executor's observation journal; the last
    sequence leaves out the samples it keeps journaling while it runs."""

    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        last = (
            db.execute(
                "SELECT MAX(seq) FROM entries WHERE kind NOT IN "
                f"({', '.join('?' for _ in CONTINUOUS_KINDS)})",
                CONTINUOUS_KINDS,
            ).fetchone()[0]
            or 0
        )
        acked = int(db.execute("SELECT value FROM meta WHERE key = 'acked_through'").fetchone()[0])
    finally:
        db.close()
    return last, acked


STAGES = ("slam", "detector", "depth", "annotations")


def synchronized(
    streams: list[dict], last: int, acked: int, stages: tuple[str, ...] = STAGES
) -> bool:
    """Everything journaled is acknowledged, nothing waits, and every stage has ended."""

    if not streams or acked < last:
        return False
    received = sum(s["entries"].get("received", 0) for s in streams)
    ended = all(s["stages"].get(k, {}).get("ended") for s in streams for k in stages)
    return received == 0 and ended


def cmd_wait_sync(args) -> int:
    api = Api(args.api)
    deadline = time.monotonic() + args.timeout_s
    stable = 0
    while time.monotonic() < deadline:
        last, acked = journal_state(args.journal)
        streams = api.call("GET", f"/sync?run_id={args.run_id}")
        stages = tuple(k for k in STAGES if k != "slam") if args.no_slam else STAGES
        stable = stable + 1 if synchronized(streams, last, acked, stages) else 0
        if stable >= 5:
            log(f"synchronized: journal {last} entries, acknowledged through {acked}")
            return 0
        time.sleep(2)
    log(f"NOT synchronized within {args.timeout_s} s: journal {journal_state(args.journal)}")
    return 1


# ---------------------------------------------------------------- read-back


def _hex(value: str) -> str:
    return uuid.UUID(str(value)).hex


def sightings_from_db(db_path: Path, run_id: str) -> list[dict]:
    """Every sighting of a run with its candidate, its latest estimate and capture pose."""

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT observation_id, detection_candidate_id, capture_time_ns, evidence_json "
            "FROM observations WHERE run_id = ? ORDER BY capture_time_ns, observation_id",
            (_hex(run_id),),
        ).fetchall()
        out = []
        for obs, candidate, capture, evidence in rows:
            latest = db.execute(
                "SELECT memory_revision, status, unresolved_reason, east_m, north_m, up_m, "
                "provenance_json FROM observation_estimates WHERE observation_id = ? "
                "ORDER BY memory_revision DESC LIMIT 1",
                (obs,),
            ).fetchone()
            estimates = db.execute(
                "SELECT COUNT(*) FROM observation_estimates WHERE observation_id = ?", (obs,)
            ).fetchone()[0]
            item = {
                "observation_id": str(uuid.UUID(obs)),
                "candidate_id": str(uuid.UUID(candidate)),
                "capture_time_ns": capture,
                "source": "live-sync" if "sync" in json.loads(evidence) else "ingest",
                "estimates": estimates,
                "memory_revision": None,
                "status": None,
                "unresolved_reason": None,
                "position_enu_m": None,
                "mission_from_camera": None,
                "localization": None,
                "alignment": None,
            }
            if latest:
                revision, status, reason, e, n, u, provenance = latest
                prov = json.loads(provenance)
                item |= {
                    "memory_revision": revision,
                    "status": status,
                    "unresolved_reason": reason,
                    "position_enu_m": [e, n, u] if status == "resolved" else None,
                    "mission_from_camera": prov.get("mission_from_camera"),
                    "localization": prov.get("localization"),
                    "alignment": (prov.get("alignment") or {}).get("content_sha256"),
                }
            out.append(item)
        return out
    finally:
        db.close()


def history_summary(records: Path, db_path: Path, run_id: str) -> dict:
    """Historical pose corrections as the estimator delivered them and as memory applied them.

    From the SLAM run's records: the revision batches (kind, cause, captures corrected) and the
    tracking states of the session events. From the store: the revision batches the live
    journal (#95) delivered to the ground, where the later memory worker reads them (sighting
    estimates use the capture-time pose; history is applied later, ADR 0011), memory
    revisions, alignment versions and why later estimates superseded earlier ones.
    """

    batches, tracking = [], Counter()
    for line in lines(records):
        r = line.get("record") or {}
        if line.get("record_type") == "pose_revision_batch":
            batches.append(
                {
                    "revision": r.get("revision"),
                    "kind": r.get("kind"),
                    "cause": r.get("cause"),
                    "corrected": len(r.get("corrected") or []),
                    "available_s": (r.get("correction_available_time_ns") or 0) / NS,
                }
            )
        elif line.get("record_type") == "session_event":
            tracking[f"{r.get('kind')}: {r.get('tracking')}"] += 1
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rid = _hex(run_id)

        def count(sql: str) -> int:
            try:
                return db.execute(sql, (rid,)).fetchone()[0]
            except sqlite3.Error:
                return -1

        reasons = Counter(
            json.loads(e).get("supersession_reason") or "first estimate"
            for (e,) in db.execute(
                "SELECT estimate_json FROM observation_estimates WHERE run_id = ?", (rid,)
            )
        )
        synchronized_batches: Counter = Counter()
        try:
            rows = db.execute(
                "SELECT e.state, e.body_json FROM sync_entries e JOIN sync_streams s "
                "ON e.stream_id = s.stream_id WHERE s.run_id = ? AND e.kind = 'slam_record'",
                (rid,),
            ).fetchall()
        except sqlite3.Error:
            rows = []
        for state, body in rows:
            if (json.loads(body).get("line") or {}).get("record_type") == "pose_revision_batch":
                synchronized_batches[state] += 1
        memory = {
            "revision_batches_synchronized_by_state": dict(synchronized_batches),
            "memory_revisions": count("SELECT COUNT(*) FROM memory_revisions WHERE run_id = ?"),
            "alignment_versions": count("SELECT COUNT(*) FROM memory_alignments WHERE run_id = ?"),
            "capture_pose_revisions": count(
                "SELECT COUNT(*) FROM memory_capture_poses WHERE run_id = ? AND pose_revision > 0"
            ),
            "estimates_by_supersession_reason": dict(reasons),
        }
    finally:
        db.close()
    native = [
        b
        for b in batches
        if b["cause"] in ("global_optimization", "loop_closure", "map_merge", "relocalization")
    ]
    return {
        "revision_batches": len(batches),
        "by_kind_and_cause": dict(Counter(f"{b['kind']}/{b['cause']}" for b in batches)),
        "native_optimizations": native,
        "session_events": dict(tracking),
        "memory": memory,
    }


def _admin(env: dict, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [str(VENV / "argus-admin"), "observations", *args],
        capture_output=True,
        text=True,
        env=os.environ | env,
        cwd=ROOT,
    )
    return proc.returncode, proc.stdout


def cmd_readback(args) -> int:
    api = Api(args.api)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    rid = args.run_id
    views = {
        "sightings": f"/sightings?run_id={rid}",
        "annotations": f"/annotations?run_id={rid}",
        "sync": f"/sync?run_id={rid}",
        "missions": f"/missions?run_id={rid}",
        "analyses": f"/agent/analyses?run_id={rid}",
        "run-export": f"/runs/{rid}/export",
        "run-configuration": f"/runs/{rid}/configuration",
        "run-runtime": f"/runs/{rid}/runtime",
        "fleet-uav-1": "/fleet/uav-1",
    }
    for name, path in views.items():
        write_json(out / f"{name}.json", api.try_call("GET", path))
    for summary in api.call("GET", f"/missions?run_id={rid}"):
        write_json(
            out / f"mission-{summary['mission_id']}.json",
            api.call("GET", f"/missions/{summary['mission_id']}"),
        )
    env = {"ARGUS_DATABASE_URL": f"sqlite:///{args.db}", "ARGUS_DATA_DIR": str(args.data_dir)}
    for name in ("verify", "list"):
        code, text = _admin(env, name, "--run-id", rid)
        (out / f"observations-{name}.json").write_text(text)
        log(f"argus-admin observations {name}: exit {code}")
    sightings = sightings_from_db(args.db, rid)
    write_json(args.sightings, sightings)
    resolved = [s for s in sightings if s["status"] == "resolved"]
    if resolved:  # one inspectable observation's whole trace (evidence, pose, alignment)
        code, text = _admin(env, "show", resolved[0]["observation_id"])
        (out / "observation-show-first-resolved.json").write_text(text)
    if args.slam is not None:
        write_json(out / "history.json", history_summary(args.slam / "records.jsonl", args.db, rid))
    counts = Counter(
        s["status"] if s["status"] == "resolved" else s["unresolved_reason"] for s in sightings
    )
    log(f"{len(sightings)} sightings: {dict(counts)}; read-back in {out}")
    return 0


# ---------------------------------------------------------------- reproduction: the replay


def scratch_ingest(out: Path, det: Path, dpt: Path, slam: Path) -> list[dict]:
    """#92's after-flight ingest of the replay's folders into a scratch store."""

    from argus_backend.features.runs.models import ClockKind
    from argus_backend.features.runs.repository import add_run
    from argus_backend.features.spatial_memory.ingest import IngestInputs, ingest
    from argus_backend.features.spatial_memory.queries import list_observations, verify
    from argus_backend.infrastructure.database import Database
    from argus_backend.infrastructure.migrations import upgrade_to_head

    store = out / "backend"
    (store / "data").mkdir(parents=True)
    url = f"sqlite:///{store / 'argus.db'}"
    upgrade_to_head(url)
    database = Database(url)
    try:
        with database.unit_of_work() as session:
            run_id = add_run(
                session,
                run_id=uuid.uuid4(),
                clock_kind=ClockKind.SIMULATION,
                created_at=datetime.now(UTC),
                label="m2-qa01 replay reproduction",
            ).run_id
        # The function `argus-admin observations ingest` calls, with #92's airborne gate.
        result = ingest(database, store / "data", IngestInputs(det, dpt, slam), run_id=run_id)
        write_json(out / "ingest.json", result.summary())
        with database.unit_of_work() as session:
            write_json(out / "observations-verify.json", verify(session, store / "data", run_id))
            write_json(out / "observations-list.json", list_observations(session, run_id))
    finally:
        database.dispose()
    return sightings_from_db(store / "argus.db", str(run_id))


def detect_captures(bag: Path, live_det: Path, out: Path, device: str = "cuda") -> dict:
    """The same detector on exactly the live run's captures, read from the recording's bag.

    The selection policy takes the first frame *received* in each 0.5 s bin. A live run that
    misses camera messages under load, and a 1x ROS replay, therefore select different frames
    of a bin (the tool check found a third of the frames in common between two replays). Here
    each processed live frame's capture time is looked up in the recording and that recorded
    image goes through the detector (``FrameProcessor``, the live run's configuration, its
    selection record): the same image must have the same SHA-256 (the fingerprint, which the
    candidate IDs embed) and the same candidates. Needs ROS 2's Python path (rosbag2_py).
    """

    import rosbag2_py
    from argus_detection import cli
    from argus_detection.config import load_config
    from argus_detection.pipeline import Frame, FrameProcessor, RunWriter
    from argus_detection.records import SourceRef
    from argus_detection.selection import Selected
    from argus_detection.sources import image_from_msg, stamp_ns
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Image as ImageMsg

    manifest = json.loads((live_det / "run.json").read_text())
    config = load_config(cli.DEFAULT_CONFIG)
    if config.sha256 != manifest["config_sha256"]:
        raise SystemExit(
            f"this checkout's detector config {config.sha256} is not the live run's "
            f"{manifest['config_sha256']}"
        )
    wanted = {
        f["capture_time_ns"]: f
        for f in lines(live_det / "detections.jsonl")
        if f.get("status") == "processed"
    }
    topic = (manifest.get("source") or {}).get("topic") or cli.DEFAULT_TOPIC
    model = cli.load_model(config, argparse.Namespace(weights=None, device=device))
    writer = RunWriter(
        out,
        config,
        cli.DEFAULT_CONFIG,
        {
            "command": sys.argv,
            "source": {
                "kind": "bag",
                "bag": str(bag),
                "topic": topic,
                "captures_of": str(live_det),
            },
            "conditions": manifest.get("conditions", {})
            | {"m2-qa01": "recording-at-live-captures"},
            "uav_id": manifest["uav_id"],
            "camera_frame": manifest["camera_frame"],
        },
    )
    processor = FrameProcessor(config, model, writer, manifest["uav_id"], manifest["camera_frame"])
    reader = rosbag2_py.SequentialReader()
    reader.open(
        rosbag2_py.StorageOptions(uri=str(bag), storage_id="mcap"),
        rosbag2_py.ConverterOptions("cdr", "cdr"),
    )
    reader.set_filter(rosbag2_py.StorageFilter(topics=[topic]))
    found, index = set(), -1
    while reader.has_next():
        name, data, _ = reader.read_next()
        if name != topic:
            continue
        index += 1
        msg = deserialize_message(data, ImageMsg)
        capture = stamp_ns(msg.header.stamp)
        live = wanted.get(capture)
        if live is None or capture in found:
            continue
        found.add(capture)
        sel = live["selection"]
        processor.process(
            Frame(
                image_from_msg(msg),
                capture,
                Selected(
                    sel["bin_index"], sel["offset_ns"], tuple(range(sel["missed_bins_before"]))
                ),
                SourceRef(kind="bag", topic=topic, location=str(bag), message_index=index),
                time.time_ns(),
            )
        )
    stats = {
        "kind": "recording at the live run's captures",
        "live_processed_frames": len(wanted),
        "found_in_recording": len(found),
        "not_in_recording_s": sorted(t / NS for t in set(wanted) - found),
    }
    writer.close(stats, model.describe())
    return stats


def cmd_detect_captures(args) -> int:
    stats = detect_captures(args.bag, args.live_det, args.out, args.device)
    print(json.dumps({k: v for k, v in stats.items() if k != "not_in_recording_s"}))
    return 0


def cmd_replay(args) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from syn01 import Procs  # the same process handling as #95's end-to-end replay

    out, archive = args.out.resolve(), args.archive.resolve()
    if out.exists():
        raise SystemExit(f"{out} exists")
    (out / "logs").mkdir(parents=True)
    det, dpt, slam = out / "det", out / "dpt", out / "slam"
    stream = out / "det-stream"  # the detector subscribed to the 1x replay, as live
    procs = Procs(out / "logs")
    ros = {"ROS_DOMAIN_ID": "89", "FASTDDS_BUILTIN_TRANSPORTS": "SHM", "PYTHONNOUSERSITE": "1"}
    timeline: list[dict] = []

    def mark(event: str, **extra) -> None:
        timeline.append({"wall": time.time(), "event": event} | extra)
        log(event)

    try:
        procs.start(
            "detector",
            f"{ROS}; exec {VENV}/argus-detect live --device cuda --duration-s {args.detector_s} "
            f"--out {stream} --condition source={archive.name} --condition m2-qa01=replay",
            ros,
        )
        procs.wait_log("detector", "subscribed", 400)
        mark("detector subscribed")
        procs.start(
            "slam",
            f"exec bash experiments/slam/orbslam3/scripts/run_adapter.sh replay {archive} slam"
            + (" --diagnostic" if args.diagnostic else ""),
            {"ARGUS_SLM01_OUT": str(out)}
            | ({"ARGUS_ORB_NODE": str(args.orb_node)} if args.orb_node else {})
            | ({"ARGUS_SLAM_INSTALL": str(args.slam_install)} if args.slam_install else {}),
        )
        slam_rc = procs.running["slam"].wait(1800)
        mark("SLAM replay finished", exit=slam_rc)
        time.sleep(5)  # the last frames through the detector's queue
        detector_rc = procs.stop("detector")
        mark("detector (1x replay stream) stopped", exit=detector_rc)
        procs.start(
            "detect-captures",
            f"{ROS}; exec {VENV}/python {Path(__file__).resolve()} detect-captures "
            f"--bag {archive / 'bag'} --live-det {args.live.resolve() / 'det'} --out {det}",
        )
        captures_rc = procs.running["detect-captures"].wait(1800)
        mark("detector at the live run's captures finished", exit=captures_rc)
        procs.start(
            "depth",
            f"{ROS}; exec {VENV}/argus-depth bag --bag {archive / 'bag'} --detections {det} "
            f"--out {dpt} --calibration {archive / 'calibration.json'}",
        )
        depth_rc = procs.running["depth"].wait(1800)
        mark("depth from the recorded bag finished", exit=depth_rc)
        sightings = scratch_ingest(out, det, dpt, slam)
        write_json(out / "sightings.json", sightings)
        mark("ingested", sightings=len(sightings))
    finally:
        procs.stop_all()
        write_json(out / "timeline.json", timeline)
    return 0


# ---------------------------------------------------------------- reproduction: matching


def frames_by_fingerprint(det: Path) -> dict[str, dict]:
    """The detector's processed frames by their image SHA-256 (the fingerprint)."""

    out = {}
    for frame in lines(det / "detections.jsonl"):
        image = frame.get("image") or {}
        if frame.get("status") == "processed" and image.get("sha256"):
            out[image["sha256"]] = frame
    return out


def depth_by_candidate(dpt: Path) -> dict[str, dict]:
    return {r["candidate_id"]: r for r in lines(dpt / "depth.jsonl")}


def recording_window(archive: Path) -> tuple[int, int] | None:
    """First and last left-image stamp of the recording (simulation time, ns)."""

    stamps = []
    index = archive / "index.jsonl"
    if not index.is_file():
        return None
    with index.open() as f:
        for text in f:
            if '"left_image"' in text:
                stamps.append(json.loads(text)["stamp_ns"])
    return (min(stamps), max(stamps)) if stamps else None


def _bin(frame: dict) -> int:
    return frame["capture_time_ns"] // frame["selection"]["period_ns"]


def _span(frames: dict[str, dict]) -> tuple[int, int] | None:
    times = [f["capture_time_ns"] for f in frames.values()]
    return (min(times), max(times)) if times else None


def classify_unmatched_frame(
    frame: dict,
    other: dict[str, dict],
    window: tuple[int, int] | None,
    other_span: tuple[int, int] | None,
    other_name: str,
) -> str:
    """Why a frame processed on one side has no identical image on the other."""

    t = frame["capture_time_ns"]
    same_time = [f for f in other.values() if f["capture_time_ns"] == t]
    if same_time:
        return "UNEXPLAINED: the same capture time with a different image"
    if window is not None and not window[0] <= t <= window[1]:
        return "outside the recording (captured before it started or after it stopped)"
    if other_span is None or not other_span[0] <= t <= other_span[1]:
        return f"outside the {other_name} detector's span"
    if any(_bin(f) == _bin(frame) for f in other.values()):
        return f"the {other_name} detector selected another frame of the same selection bin"
    return f"the {other_name} detector processed no frame of this selection bin (queue or skip)"


def compare_regions(live: dict, replay: dict) -> dict:
    """The regions of two frames with the same image: by candidate ID (image, config, query)."""

    a = {r["candidate_id"]: r for r in live.get("regions", [])}
    b = {r["candidate_id"]: r for r in replay.get("regions", [])}
    box_delta, conf_delta, differences = 0.0, 0.0, []
    for cid in sorted(set(a) | set(b)):
        if cid not in a or cid not in b:
            differences.append({"candidate_id": cid, "only": "live" if cid in a else "replay"})
            continue
        ra, rb = a[cid], b[cid]
        ba, bb = ra["detection"]["box"], rb["detection"]["box"]
        d_box = max(abs(ba[k] - bb[k]) for k in ("x_px", "y_px", "width_px", "height_px"))
        d_conf = abs(ra["detection"]["confidence"] - rb["detection"]["confidence"])
        box_delta, conf_delta = max(box_delta, d_box), max(conf_delta, d_conf)
        if (
            d_box > BOX_TOLERANCE_PX
            or d_conf > CONFIDENCE_TOLERANCE
            or ra["candidate"] != rb["candidate"]
        ):
            differences.append(
                {
                    "candidate_id": cid,
                    "box_px": d_box,
                    "confidence": d_conf,
                    "candidate": [ra["candidate"], rb["candidate"]],
                }
            )
    identical = not differences and box_delta == 0.0 and conf_delta == 0.0
    return {
        "regions": [len(a), len(b)],
        "identical": identical,
        "within_tolerance": not differences,
        "max_box_delta_px": box_delta,
        "max_confidence_delta": conf_delta,
        "differences": differences,
    }


def compare_depth(live: dict, replay: dict) -> dict:
    sa, sb = live["sample"], replay["sample"]
    da, db = sa.get("depth_m"), sb.get("depth_m")
    delta = abs(da - db) if da is not None and db is not None else None
    same = (
        sa["status"] == sb["status"]
        and sa.get("reason") == sb.get("reason")
        and (da is None) == (db is None)
        and (delta is None or delta <= DEPTH_TOLERANCE_M)
    )
    images = all(
        (live.get(k) or {}).get("sha256") == (replay.get(k) or {}).get("sha256")
        for k in ("left_image", "right_image")
    )
    return {
        "same": same and images,
        "status": [sa["status"], sb["status"]],
        "reason": [sa.get("reason"), sb.get("reason")],
        "depth_m": [da, db],
        "delta_m": delta,
        "same_stereo_images": images,
        "disparity_sha_equal": (live.get("disparity") or {}).get("sha256")
        == (replay.get("disparity") or {}).get("sha256"),
    }


def _rotation_angle_deg(qa: list[float], qb: list[float]) -> float:
    dot = abs(sum(x * y for x, y in zip(qa, qb, strict=True)))
    norm = math.sqrt(sum(x * x for x in qa) * sum(y * y for y in qb))
    return math.degrees(2 * math.acos(max(-1.0, min(1.0, dot / norm))))


def compare_pose(live: dict, replay: dict) -> dict:
    """Capture pose (mission from camera) and position of one sighting, live against replay."""

    out: dict = {
        "status": [live["status"], replay["status"]],
        "reason": [live["unresolved_reason"], replay["unresolved_reason"]],
    }
    pa, pb = live.get("mission_from_camera"), replay.get("mission_from_camera")
    if pa and pb:
        out["capture_translation_m"] = math.dist(pa["translation_m"], pb["translation_m"])
        out["capture_rotation_deg"] = _rotation_angle_deg(pa["rotation_xyzw"], pb["rotation_xyzw"])
        out["within_bound"] = (
            out["capture_translation_m"] <= POSE_BOUND_M
            and out["capture_rotation_deg"] <= POSE_BOUND_DEG
        )
    if live.get("position_enu_m") and replay.get("position_enu_m"):
        out["position_m"] = math.dist(live["position_enu_m"], replay["position_enu_m"])
        out["horizontal_m"] = math.dist(live["position_enu_m"][:2], replay["position_enu_m"][:2])
    out["explanation"] = explain_pose(out)
    return out


SLAM_REASONS = {
    "pose_not_yet_available",
    "alignment_missing",
    "tracking_lost",
    "session_reset",
}
"""Unresolved because of the estimator's state at the capture (not detection or depth)."""


def explain_pose(d: dict) -> str:
    if d["status"][0] != d["status"][1] or d["reason"][0] != d["reason"][1]:
        if "depth_unavailable" in d["reason"]:
            return "UNEXPLAINED: depth outcome differs although depth matched"
        if set(d["reason"]) & SLAM_REASONS:
            return (
                "different SLAM state at this capture (separate ORB-SLAM3 runs: tracking loss, "
                "map resets and coverage differ)"
            )
        return "UNEXPLAINED: a different outcome"
    if "capture_translation_m" not in d:
        return "both unresolved for the same reason" if d["status"][0] != "resolved" else "n/a"
    if d.get("within_bound"):
        return "within #91's 1 mm / 0.05° bound"
    return "ORB-SLAM3 run-to-run difference (not deterministic, #91/#100)"


def rigid_difference(pairs: list[tuple[list[float], list[float]]]) -> dict | None:
    """The rotation and translation that best map the replay's capture positions onto the
    live ones (no scale), and what remains after it.

    Two ORB-SLAM3 runs are aligned to the mission frame separately (each its own startup window,
    ADR 0026), so a constant yaw and offset between them is an alignment difference; the
    residual after removing it is the difference in the trajectories' shape.
    """

    import numpy as np

    if len(pairs) < 3:
        return None
    live = np.array([a for a, _ in pairs], float)
    replay = np.array([b for _, b in pairs], float)
    ml, mr = live.mean(axis=0), replay.mean(axis=0)
    u, _, vt = np.linalg.svd((replay - mr).T @ (live - ml))
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    t = ml - r @ mr
    residual = np.linalg.norm((r @ replay.T).T + t - live, axis=1)
    return {
        "yaw_deg": math.degrees(math.atan2(r[1, 0], r[0, 0])),
        "rotation_deg": math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(r) - 1) / 2)))),
        "translation_m": t.tolist(),
        "residual_m": stats(residual.tolist()),
    }


def airborne_exclusion(slam: Path, capture_time_ns: int) -> str | None:
    """#92's airborne gate for a capture, from that run's PX4 references (run inputs)."""

    from argus_backend.features.spatial_memory.sources import read_airborne_window

    return read_airborne_window(slam).exclusion(capture_time_ns)


def classify_unmatched_sighting(
    sighting: dict,
    candidate_frames: dict[str, str],
    other_regions: set[str],
    other_slam: Path | None,
    frame_reasons: dict[str, str],
    other_name: str,
) -> str:
    cid = sighting["candidate_id"]
    sha = candidate_frames.get(cid)
    if sha is None:
        return "UNEXPLAINED: the sighting's candidate is not in its own detector run"
    if sha in frame_reasons:
        return f"frame not processed by the {other_name} detector: {frame_reasons[sha]}"
    if cid not in other_regions:
        return f"the {other_name} detector did not make this region a candidate"
    if other_slam is not None:
        why = airborne_exclusion(other_slam, sighting["capture_time_ns"])
        if why:
            return f"excluded by the {other_name} run's airborne gate ({why})"
    return f"UNEXPLAINED: a {other_name} candidate with no {other_name} sighting"


def stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    v = sorted(values)
    return {
        "n": len(v),
        "median": v[len(v) // 2],
        "p95": v[min(len(v) - 1, math.ceil(0.95 * len(v)) - 1)],
        "max": v[-1],
    }


def match(live: Path, replay: Path, archive: Path | None) -> dict:
    lf, rf = frames_by_fingerprint(live / "det"), frames_by_fingerprint(replay / "det")
    window = recording_window(archive) if archive else None
    common = sorted(set(lf) & set(rf), key=lambda s: lf[s]["capture_time_ns"])
    live_only = {
        s: classify_unmatched_frame(lf[s], rf, window, _span(rf), "replay")
        for s in set(lf) - set(rf)
    }
    replay_only = {
        s: classify_unmatched_frame(rf[s], lf, window, _span(lf), "live") for s in set(rf) - set(lf)
    }
    regions = {s: compare_regions(lf[s], rf[s]) for s in common}
    stream = frames_by_fingerprint(replay / "det-stream")  # the 1x replay's own selection
    ld, rd = depth_by_candidate(live / "dpt"), depth_by_candidate(replay / "dpt")
    depth = {c: compare_depth(ld[c], rd[c]) for c in sorted(set(ld) & set(rd))}
    ls = {s["candidate_id"]: s for s in json.loads((live / "sightings.json").read_text())}
    rs = {s["candidate_id"]: s for s in json.loads((replay / "sightings.json").read_text())}
    poses = {c: compare_pose(ls[c], rs[c]) for c in sorted(set(ls) & set(rs))}

    def candidates(frames: dict[str, dict]) -> dict[str, str]:
        return {r["candidate_id"]: sha for sha, f in frames.items() for r in f.get("regions", [])}

    def flagged(frames: dict[str, dict]) -> set[str]:
        return {r["candidate_id"] for f in frames.values() for r in f["regions"] if r["candidate"]}

    live_sightings_only = {
        c: classify_unmatched_sighting(
            ls[c], candidates(lf), flagged(rf), replay / "slam", live_only, "replay"
        )
        for c in sorted(set(ls) - set(rs))
    }
    replay_sightings_only = {
        c: classify_unmatched_sighting(
            rs[c], candidates(rf), flagged(lf), live / "slam", replay_only, "live"
        )
        for c in sorted(set(rs) - set(ls))
    }
    both_resolved = [p for p in poses.values() if "position_m" in p]
    with_pose = [p for p in poses.values() if "capture_translation_m" in p]
    unexplained = [
        x
        for x in (
            *live_only.values(),
            *replay_only.values(),
            *live_sightings_only.values(),
            *replay_sightings_only.values(),
            *(p["explanation"] for p in poses.values()),
        )
        if x.startswith("UNEXPLAINED")
    ]
    unexplained += [
        f"detections differ on identical image {s[:19]}…"
        for s, r in regions.items()
        if not r["within_tolerance"]
    ]
    unexplained += [f"depth differs for candidate {c}" for c, d in depth.items() if not d["same"]]
    return {
        "label": "M2-QA01 (#101) reproduction: the live run against the replay of its recording",
        "bounds": {
            "box_px": BOX_TOLERANCE_PX,
            "confidence": CONFIDENCE_TOLERANCE,
            "depth_m": DEPTH_TOLERANCE_M,
            "capture_pose_m": POSE_BOUND_M,
            "capture_pose_deg": POSE_BOUND_DEG,
            "pose_bound_source": "#91: memory against native history, 1 mm / 0.05°",
        },
        "recording_window_s": [w / NS for w in window] if window else None,
        "frames": {
            "live": len(lf),
            "replay": len(rf),
            "matched_by_fingerprint": len(common),
            "live_only": dict(Counter(live_only.values())),
            "replay_only": dict(Counter(replay_only.values())),
            "stream_replay": {
                "label": "the detector subscribed to the 1x replay selects the first frame it "
                "receives in each bin, so it shares only some frames with the live run",
                "frames": len(stream),
                "matched_by_fingerprint": len(set(stream) & set(lf)),
            },
        },
        "detections": {
            "matched_frames": len(regions),
            "identical": sum(r["identical"] for r in regions.values()),
            "within_tolerance": sum(r["within_tolerance"] for r in regions.values()),
            "max_box_delta_px": max((r["max_box_delta_px"] for r in regions.values()), default=0),
            "max_confidence_delta": max(
                (r["max_confidence_delta"] for r in regions.values()), default=0
            ),
            "differing": {s: r for s, r in regions.items() if not r["within_tolerance"]},
        },
        "depth": {
            "matched_regions": len(depth),
            "same": sum(d["same"] for d in depth.values()),
            "resolved_both": sum(
                d["depth_m"][0] is not None and d["depth_m"][1] is not None for d in depth.values()
            ),
            "max_delta_m": max(
                (d["delta_m"] for d in depth.values() if d["delta_m"] is not None), default=None
            ),
            "differing": {c: d for c, d in depth.items() if not d["same"]},
        },
        "sightings": {
            "live": len(ls),
            "replay": len(rs),
            "matched": len(poses),
            "same_outcome": sum(
                p["status"][0] == p["status"][1] and p["reason"][0] == p["reason"][1]
                for p in poses.values()
            ),
            "outcomes": dict(
                Counter(
                    f"{p['status'][0]}/{p['reason'][0]} → {p['status'][1]}/{p['reason'][1]}"
                    for p in poses.values()
                )
            ),
            "capture_pose_within_bound": sum(bool(p.get("within_bound")) for p in with_pose),
            "capture_pose_compared": len(with_pose),
            "capture_translation_m": stats([p["capture_translation_m"] for p in with_pose]),
            "capture_rotation_deg": stats([p["capture_rotation_deg"] for p in with_pose]),
            "capture_positions_after_rigid_fit": rigid_difference(
                [
                    (
                        ls[c]["mission_from_camera"]["translation_m"],
                        rs[c]["mission_from_camera"]["translation_m"],
                    )
                    for c, p in poses.items()
                    if "capture_translation_m" in p
                ]
            ),
            "position_m_both_resolved": stats([p["position_m"] for p in both_resolved]),
            "horizontal_m_both_resolved": stats([p["horizontal_m"] for p in both_resolved]),
            "explanations": dict(Counter(p["explanation"] for p in poses.values())),
            "live_only": dict(Counter(live_sightings_only.values())),
            "replay_only": dict(Counter(replay_sightings_only.values())),
            "per_sighting": poses,
        },
        "unexplained": unexplained,
    }


def match_markdown(m: dict) -> str:
    f, d, p, s = m["frames"], m["detections"], m["depth"], m["sightings"]
    out = [
        "# M2-QA01 reproduction: live run against the replay of its recording",
        "",
        f"- Frames: live {f['live']}, replay {f['replay']}, **matched by image fingerprint "
        f"{f['matched_by_fingerprint']}**",
        f"  - live only: {f['live_only']}",
        f"  - replay only: {f['replay_only']}",
        f"  - the 1x replay stream's own selection: {f['stream_replay']['frames']} frames, "
        f"{f['stream_replay']['matched_by_fingerprint']} with a live fingerprint",
        f"- Detections on matched frames: {d['identical']} identical, {d['within_tolerance']} "
        f"within tolerance of {d['matched_frames']} (max box Δ {d['max_box_delta_px']} px, "
        f"max confidence Δ {d['max_confidence_delta']})",
        f"- Depth on matched regions: {p['same']} the same of {p['matched_regions']} "
        f"({p['resolved_both']} resolved on both; max Δ {p['max_delta_m']} m)",
        f"- Sightings: live {s['live']}, replay {s['replay']}, **matched {s['matched']}**, "
        f"same outcome {s['same_outcome']}",
        f"  - outcomes (live → replay): {s['outcomes']}",
        f"  - capture pose within #91's bound: {s['capture_pose_within_bound']} of "
        f"{s['capture_pose_compared']}; translation {_fmt(s['capture_translation_m'])} m, "
        f"rotation {_fmt(s['capture_rotation_deg'])}°",
        f"  - after the best rigid fit of the replay's capture positions onto the live ones: "
        f"{_rigid(s['capture_positions_after_rigid_fit'])}",
        f"  - position, both resolved: {_fmt(s['position_m_both_resolved'])} m "
        f"(horizontal {_fmt(s['horizontal_m_both_resolved'])} m)",
        f"  - explanations: {s['explanations']}",
        f"  - live only: {s['live_only']}",
        f"  - replay only: {s['replay_only']}",
        f"- **Unexplained differences: {len(m['unexplained'])}**",
    ]
    out += [f"  - {u}" for u in m["unexplained"][:50]]
    return "\n".join(out) + "\n"


def _rigid(r: dict | None) -> str:
    if not r:
        return "n/a (fewer than 3 poses)"
    return (
        f"yaw {r['yaw_deg']:.2f}°, rotation {r['rotation_deg']:.2f}°, translation "
        f"{', '.join(f'{v:.2f}' for v in r['translation_m'])} m; residual {_fmt(r['residual_m'])} m"
    )


def _fmt(st: dict) -> str:
    if not st.get("n"):
        return "n/a"
    return f"median {st['median']:.3f}, p95 {st['p95']:.3f}, max {st['max']:.3f} (n {st['n']})"


def cmd_match(args) -> int:
    result = match(args.live, args.replay, args.archive)
    write_json(args.out / "match.json", result)
    (args.out / "match.md").write_text(match_markdown(result))
    print(match_markdown(result))
    return 0 if not result["unexplained"] else 1


# ---------------------------------------------------------------- reproduction: hashes


def check(name: str, values: dict[str, object]) -> dict:
    """One identity check: every named value must be present and equal."""

    present = {k: v for k, v in values.items() if v is not None}
    ok = (
        len(present) == len(values)
        and len({json.dumps(v, sort_keys=True) for v in present.values()}) == 1
    )
    return {"check": name, "ok": ok, "values": values}


def _slam_identity(run: dict | None) -> dict | None:
    if run is None:
        return None
    keys = ("orbslam3_tree", "upstream_ref", "config_sha256", "wrapper_sha256", "node")
    return {k: run.get(k) for k in keys} | {"adapter_install": run.get("adapter_install")}


def _detector_identity(run: dict | None) -> dict | None:
    if run is None:
        return None
    model = run["config"]["model"]
    return {
        "config_sha256": run["config_sha256"],
        "revision": model["revision"],
        "files": model["files"],
        "thresholds": run["config"]["thresholds"],
    }


def code_unchanged(a: str | None, b: str | None, paths: list[str]) -> dict:
    """Whether the code a run used is the same at two commits (``git diff`` over ``paths``)."""

    if not a or not b:
        return {"ok": False, "commits": [a, b], "changed": "a commit is missing"}
    if a == b:
        return {"ok": True, "commits": [a, b], "changed": []}
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--name-only", a, b, "--", *paths],
        capture_output=True,
        text=True,
    )
    changed = proc.stdout.split() if proc.returncode == 0 else [proc.stderr.strip()]
    return {"ok": proc.returncode == 0 and not changed, "commits": [a, b], "changed": changed}


CODE_PATHS = [
    "packages/detection",
    "config/detection",
    "packages/depth",
    "config/depth",
    "experiments/slam/orbslam3",
    "runtime/ros2_ws/src/argus_slam",
    "runtime/ros2_ws/src/argus_slam_msgs",
]


def hashes(live: Path, replay: Path, archive: Path, scene: Path) -> dict:
    sys.path.insert(0, str(ROOT / "experiments/replay"))
    from argus_replay import archive as arc

    manifest = load(archive / "manifest.json") or {}
    config = (load(live / "readback" / "run-configuration.json") or {}).get("configuration", {})
    slam_files = {f["role"]: f["sha256"] for f in (config.get("slam") or {}).get("files", [])}
    runtime = (config.get("slam") or {}).get("runtime") or {}
    scene_manifest = load(scene / "manifest.json") or {}
    world = scene / f"{scene_manifest.get('world_name')}.sdf"
    ld, rd = load(live / "det" / "run.json"), load(replay / "det" / "run.json")
    lp, rp = load(live / "dpt" / "run.json"), load(replay / "dpt" / "run.json")
    ls, rs = load(live / "slam" / "run.json"), load(replay / "slam" / "run.json")
    verify = arc.verify(archive)
    status = arc.recording_status(archive)
    env = (manifest.get("source") or {}).get("env") or {}
    scene_config = ROOT / str((config.get("scenario") or {}).get("config_path", "-"))
    checks = [
        {
            "check": "recording integrity (argus_replay verify: every file against the manifest)",
            "ok": bool(verify.get("ok")),
            "values": {
                "refusals": verify.get("refusals"),
                "checked": len(verify.get("checked", [])),
            },
        },
        {
            "check": "recording accepted (#89's checks a-c)",
            "ok": status.get("verdict") == "accepted",
            "values": {"verdict": status.get("verdict"), "reasons": status.get("reasons")},
        },
        {
            "check": "recording seals an evaluator-only true path (hash in the manifest only)",
            "ok": bool((manifest.get("evaluator_truth") or {}).get("sidecar_sha256")),
            "values": {"evaluator_truth": manifest.get("evaluator_truth")},
        },
        check(
            "calibration",
            {
                "recording file": sha256_file(archive / "calibration.json"),
                "recording manifest": (manifest.get("calibration") or {}).get("sha256"),
                "live stack": sha256_file(live / "stack" / "calibration.json")
                if (live / "stack" / "calibration.json").is_file()
                else None,
                "run configuration": slam_files.get("calibration"),
                "live depth": (lp or {}).get("calibration_sha256"),
                "replay depth": (rp or {}).get("calibration_sha256"),
            },
        ),
        check(
            "scene world",
            {
                "scene manifest": scene_manifest.get("world_sha256"),
                "world file now": sha256_file(world) if world.is_file() else None,
            },
        ),
        check(
            "scene configuration",
            {
                "run configuration": (config.get("scenario") or {}).get("config_sha256"),
                "scene manifest": scene_manifest.get("config_sha256"),
                "file now": sha256_file(scene_config) if scene_config.is_file() else None,
            },
        ),
        {
            "check": "the recording flew the configured world",
            "ok": str((config.get("scenario") or {}).get("world_name"))
            in str(env.get("gz_world", "")),
            "values": {
                "recording gz_world": env.get("gz_world"),
                "configured": (config.get("scenario") or {}).get("world_name"),
            },
        },
        check("detector", {"live": _detector_identity(ld), "replay": _detector_identity(rd)}),
        check(
            "depth configuration",
            {"live": (lp or {}).get("config_sha256"), "replay": (rp or {}).get("config_sha256")},
        ),
        check(
            "depth libraries",
            {"live": (lp or {}).get("versions"), "replay": (rp or {}).get("versions")},
        ),
        check(
            "ORB-SLAM3 node and adapter", {"live": _slam_identity(ls), "replay": _slam_identity(rs)}
        ),
        check(
            "ORB-SLAM3 settings",
            {
                "run configuration": runtime.get("settings_sha256"),
                "live": (ls or {}).get("config_sha256"),
                "replay": (rs or {}).get("config_sha256"),
            },
        ),
        check(
            "ORB-SLAM3 native tree",
            {
                "run configuration": runtime.get("native_tree"),
                "live": (ls or {}).get("orbslam3_tree"),
                "replay": (rs or {}).get("orbslam3_tree"),
            },
        ),
        {
            "check": "code of the detector, depth and SLAM unchanged between the live and replay "
            "commits"
        }
        | code_unchanged(
            (ls or {}).get("argus_commit"), (rs or {}).get("argus_commit"), CODE_PATHS
        ),
    ]
    return {
        "label": "M2-QA01 (#101): versions, calibration, scene and recording hashes",
        "ok": all(c["ok"] for c in checks),
        "checks": checks,
        "recording": {
            "recording_id": manifest.get("recording_id"),
            "manifest_sha256": sha256_file(archive / "manifest.json"),
            "bag_bytes": (manifest.get("storage") or {}).get("bag_bytes"),
            "argus_commit": env.get("argus_commit"),
        },
        "commits": {
            "live stack": env.get("argus_commit"),
            "live detector": ((ld or {}).get("git") or {}).get("commit"),
            "live depth": ((lp or {}).get("git") or {}).get("commit"),
            "live slam": (ls or {}).get("argus_commit"),
            "replay detector": ((rd or {}).get("git") or {}).get("commit"),
            "replay depth": ((rp or {}).get("git") or {}).get("commit"),
            "replay slam": (rs or {}).get("argus_commit"),
        },
    }


def cmd_hashes(args) -> int:
    result = hashes(args.live, args.replay, args.archive, args.scene)
    write_json(args.out / "hashes.json", result)
    for c in result["checks"]:
        print(f"{'ok  ' if c['ok'] else 'FAIL'} {c['check']}")
    return 0 if result["ok"] else 1


# ---------------------------------------------------------------- command line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("timeline", help="vehicle state into <run-dir>/timeline.jsonl")
    p.add_argument("--api", required=True)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--period-s", type=float, default=0.5)
    p.set_defaults(func=cmd_timeline)
    p = sub.add_parser("await-proposal", help="wait for and review OpenClaw's proposal")
    p.add_argument("--api", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--expect-zone", default="flood-dev-a")
    p.add_argument("--expect-pattern", default="lawnmower")
    p.add_argument("--expect-altitude-m", type=float, default=12.0)
    p.add_argument("--wait-s", type=float, default=600.0)
    p.set_defaults(func=cmd_await_proposal)
    p = sub.add_parser("approve", help="approve the reviewed revision and dispatch it")
    p.add_argument("--api", required=True)
    p.add_argument("--mission", type=Path, required=True, help="await-proposal's output")
    p.add_argument("--checked", action="store_true", help="the route check replaces the prompt")
    p.set_defaults(func=cmd_approve)
    p = sub.add_parser("wait-sync", help="until the observation journal is fully synchronized")
    p.add_argument("--api", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--journal", type=Path, required=True)
    p.add_argument("--timeout-s", type=float, default=900.0)
    p.add_argument("--no-slam", action="store_true", help="the run has no SLAM stage (#190)")
    p.set_defaults(func=cmd_wait_sync)
    p = sub.add_parser("readback", help="API views, verify/list and sightings.json")
    p.add_argument("--api", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sightings", type=Path, required=True)
    p.add_argument("--slam", type=Path, help="the live SLAM adapter run folder (none: no SLAM)")
    p.set_defaults(func=cmd_readback)
    p = sub.add_parser("detect-captures", help="the detector on the live captures' recorded images")
    p.add_argument("--bag", type=Path, required=True)
    p.add_argument("--live-det", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    p.set_defaults(func=cmd_detect_captures)
    p = sub.add_parser("replay", help="replay the recording through detector, SLAM and depth")
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--live", type=Path, required=True, help="the live run folder (its det/)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--detector-s", type=float, default=1800.0)
    p.add_argument("--orb-node", type=Path, help="ORB-SLAM3 node binary (ARGUS_ORB_NODE)")
    p.add_argument("--slam-install", type=Path, help="adapter install (ARGUS_SLAM_INSTALL)")
    p.add_argument(
        "--diagnostic",
        action="store_true",
        help="replay a recording whose attempt was not accepted (labelled, run_adapter.sh)",
    )
    p.set_defaults(func=cmd_replay)
    p = sub.add_parser("match", help="match live and replayed sightings by image fingerprint")
    p.add_argument("--live", type=Path, required=True)
    p.add_argument("--replay", type=Path, required=True)
    p.add_argument("--archive", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_match)
    p = sub.add_parser("hashes", help="versions, calibration, scene and recording hashes")
    p.add_argument("--live", type=Path, required=True)
    p.add_argument("--replay", type=Path, required=True)
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--scene", type=Path, required=True, help="data/scenes/<scene>/<variant>")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_hashes)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
