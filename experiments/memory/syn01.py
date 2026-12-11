"""M2-SYN01 (#95) evidence helper: the recording-based end-to-end synchronization run.

    syn01.py run --archive data/replay/evl01-perim8-1 --vlm-weights W --out data/runs/syn01-e2e-1
             [--cut-after-s 25] [--cut-for-s 60] [--detector-s 300]

Under the shared heavy lock, with nothing else heavy running. One recording (#100's accepted
``evl01`` archive) is replayed at 1x in ROS domain 89 through the real components:
- ``argus-detect live`` (CUDA) on the replayed left camera;
- ``argus-vlm annotate`` with the SmolVLM-256M stand-in (``annotation-live-standin-v1``,
  ``--gpu-duty 0.5``), following the detector run;
- ORB-SLAM3 and its ARGUS adapter (``run_adapter.sh replay``; it drives the replay), with the
  startup alignment from the replayed PX4 local position;
- the ARGUS executor node with its observation journal following those four folders, uploading
  through a TCP relay to a scratch backend (its own database, run and keys under ``--out``);
- after the replay, ``argus-depth bag`` judges the detector's captures from the archive's bag:
  the depth reaches the ground as updates (owner decision 5).

The relay refuses every upload for ``--cut-for-s`` seconds, starting ``--cut-after-s`` after
the first detector frame. The run then waits until the ground has acknowledged the whole
journal, reads everything back, and runs #92's after-flight ingest and #94's binding on the
same folders: they must find only repeats (shared IDs). ``report.json`` and ``report.md`` hold
the numbers. Nothing here starts PX4, Gazebo or a mission; nothing reads evaluator truth.
"""

import argparse
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENV = ROOT / ".venv" / "bin"
ROS = "source /opt/ros/jazzy/setup.bash; source $HOME/argus-deps/ws_px4/install/setup.bash"
BACKEND_PORT, RELAY_PORT = 8095, 8096


def log(message: str) -> None:
    print(f"[syn01 {datetime.now(UTC).strftime('%H:%M:%S')}] {message}", flush=True)


class Relay:
    """TCP relay executor → backend; ``open = False`` refuses new connections (the cut)."""

    def __init__(self, listen: int, target: int) -> None:
        self.target = target
        self.open = True
        self.refused = 0
        self.server = socket.create_server(("127.0.0.1", listen), reuse_port=True)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            if not self.open:
                self.refused += 1
                client.close()
                continue
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket) -> None:
        try:
            upstream = socket.create_connection(("127.0.0.1", self.target), timeout=5)
        except OSError:
            client.close()
            return

        def pipe(a: socket.socket, b: socket.socket) -> None:
            try:
                while data := a.recv(65536):
                    b.sendall(data)
            except OSError:
                pass
            finally:
                for s in (a, b):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
        pipe(upstream, client)

    def close(self) -> None:
        self.server.close()


class Procs:
    """The processes this run started, stopped by their own PIDs only."""

    def __init__(self, logs: Path) -> None:
        self.logs = logs
        self.running: dict[str, subprocess.Popen] = {}

    def start(self, name: str, command: str, env: dict | None = None) -> subprocess.Popen:
        handle = (self.logs / f"{name}.log").open("w")
        proc = subprocess.Popen(
            ["bash", "-c", command],
            cwd=ROOT,
            env=os.environ | {"PYTHONUNBUFFERED": "1"} | (env or {}),
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.running[name] = proc
        log(f"started {name} (pid {proc.pid})")
        return proc

    def wait_log(self, name: str, text: str, timeout_s: float) -> None:
        path = self.logs / f"{name}.log"
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if text in path.read_text(errors="replace"):
                return
            if self.running[name].poll() is not None:
                raise RuntimeError(f"{name} exited before '{text}'; see {path}")
            time.sleep(1)
        raise RuntimeError(f"{name}: no '{text}' within {timeout_s} s; see {path}")

    def stop(self, name: str, timeout_s: float = 60) -> int | None:
        proc = self.running.get(name)
        if proc is None or proc.poll() is not None:
            return proc.returncode if proc else None
        os.killpg(proc.pid, signal.SIGINT)
        try:
            return proc.wait(timeout_s)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            return proc.wait(30)

    def stop_all(self) -> None:
        for name in reversed(list(self.running)):
            self.stop(name, 30)


class Api:
    def __init__(self, port: int, token: str) -> None:
        self.base = f"http://127.0.0.1:{port}/api/v1"
        self.token = token

    def call(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())


def setup_backend(out: Path) -> dict:
    from argus_backend.features.fleet.registry import add_uav
    from argus_backend.infrastructure.auth import PrincipalStore
    from argus_backend.infrastructure.database import Database
    from argus_backend.infrastructure.migrations import upgrade_to_head
    from argus_contracts import PrincipalKind

    backend = out / "backend"
    (backend / "data").mkdir(parents=True)
    env = {
        "ARGUS_DATABASE_URL": f"sqlite:///{backend / 'argus.db'}",
        "ARGUS_DATA_DIR": str(backend / "data"),
        "ARGUS_PRINCIPALS_FILE": str(backend / "principals.json"),
    }
    upgrade_to_head(env["ARGUS_DATABASE_URL"])
    store = PrincipalStore(Path(env["ARGUS_PRINCIPALS_FILE"]))
    operator = store.add(PrincipalKind.OPERATOR)[1]
    executor = store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1]
    database = Database(env["ARGUS_DATABASE_URL"])
    with database.unit_of_work() as session:
        add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
    database.dispose()
    return {"env": env, "operator": operator, "executor": executor}


def journal_state(path: Path) -> tuple[int, int]:
    """(last sequence, acknowledged through) of the executor's observation journal."""

    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        last = db.execute("SELECT MAX(seq) FROM entries").fetchone()[0] or 0
        acked = int(db.execute("SELECT value FROM meta WHERE key = 'acked_through'").fetchone()[0])
    finally:
        db.close()
    return last, acked


def lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def run(args) -> int:
    out = args.out.resolve()
    archive = args.archive.resolve()
    if out.exists():
        raise SystemExit(f"{out} exists")
    out.mkdir(parents=True)
    logs = out / "logs"
    logs.mkdir()
    folders = {
        "det": out / "det",
        "vlm": out / "vlm",
        "slam": out / "slam" / "orb",
        "dpt": out / "dpt",
        "executor": out / "executor",
    }
    folders["executor"].mkdir()
    calibration = archive / "calibration.json"
    backend = setup_backend(out)
    procs = Procs(logs)
    timeline: list[dict] = []

    def mark(event: str, **extra) -> None:
        timeline.append({"wall": time.time(), "event": event} | extra)
        log(event)

    ros = {"ROS_DOMAIN_ID": "89", "FASTDDS_BUILTIN_TRANSPORTS": "SHM", "PYTHONNOUSERSITE": "1"}
    relay = None
    try:
        procs.start(
            "backend",
            f"exec {VENV}/uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 "
            f"--port {BACKEND_PORT}",
            backend["env"],
        )
        procs.wait_log("backend", "Application startup complete", 60)
        api = Api(BACKEND_PORT, backend["operator"])
        run_view = api.call("POST", "/runs", {"label": "m2-syn01 end-to-end replay"})
        run_id = run_view["run_id"]
        mark("run started", run_id=run_id)
        relay = Relay(RELAY_PORT, BACKEND_PORT)

        procs.start(
            "vlm",
            f"exec {VENV}/argus-vlm annotate --settings config/vlm/annotation-live-standin-v1.json "
            f"--weights {args.vlm_weights} --detector-run {folders['det']} --out {folders['vlm']} "
            f"--gpu-duty 0.5 --duration-s 1800",
        )
        procs.wait_log("vlm", "model ready", 300)
        mark("annotation worker: model ready")
        procs.start(
            "detector",
            f"{ROS}; exec {VENV}/argus-detect live --device cuda --duration-s {args.detector_s} "
            f"--out {folders['det']} --condition source={archive.name} --condition m2-syn01=e2e",
            ros,
        )
        procs.wait_log("detector", "subscribed", 400)
        procs.wait_log("vlm", "following", 300)
        mark("detector subscribed; worker following")
        executor_args = {
            "use_sim_time": "true",
            "uav_id": "uav-1",
            "px4_namespace": "/uav_1",
            "api_url": f"http://127.0.0.1:{RELAY_PORT}",
            "journal_path": folders["executor"] / "executor-journal.sqlite",
            "run_dir": folders["executor"],
            "detector_run": folders["det"],
            "depth_run": folders["dpt"],
            "slam_run": folders["slam"],
            "annotation_run": folders["vlm"],
            "calibration": calibration,
            "observation_journal_path": folders["executor"] / "observation-journal.sqlite",
        }
        params = " ".join(f"-p {k}:={v}" for k, v in executor_args.items())
        procs.start(
            "executor",
            f"{ROS}; export PYTHONPATH={ROOT}/runtime/ros2_ws/src/argus_executor:$PYTHONPATH; "
            f"exec python3 -m argus_executor.executor_node --ros-args {params}",
            ros | {"ARGUS_EXECUTOR_KEY": backend["executor"]},
        )
        procs.wait_log("executor", "observation journal", 120)
        mark("executor journal following")
        procs.start(
            "slam",
            f"exec bash experiments/slam/orbslam3/scripts/run_adapter.sh replay {archive} orb",
            {"ARGUS_SLM01_OUT": str(out / "slam")}
            | ({"ARGUS_ORB_NODE": str(args.orb_node)} if args.orb_node else {})
            | ({"ARGUS_SLAM_INSTALL": str(args.slam_install)} if args.slam_install else {}),
        )
        detections = folders["det"] / "detections.jsonl"
        while not (detections.is_file() and detections.stat().st_size > 0):
            if procs.running["slam"].poll() is not None:
                raise RuntimeError("the SLAM replay ended before any detector frame")
            time.sleep(0.5)
        mark("replay: first detector frame")
        time.sleep(args.cut_after_s)
        relay.open = False
        cut_start = time.time()
        before = journal_state(folders["executor"] / "observation-journal.sqlite")
        mark("ground link CUT", journal=before)
        time.sleep(args.cut_for_s)
        during = journal_state(folders["executor"] / "observation-journal.sqlite")
        relay.open = True
        cut_end = time.time()
        mark("ground link restored", journal=during, refused_connections=relay.refused)
        slam_rc = procs.running["slam"].wait(900)
        mark("SLAM replay finished", exit=slam_rc)
        detector_rc = procs.running["detector"].wait(args.detector_s + 120)
        mark("detector finished", exit=detector_rc)
        (folders["vlm"] / "stop").touch()
        vlm_rc = procs.running["vlm"].wait(300)
        mark("annotation worker finished", exit=vlm_rc)
        procs.start(
            "depth",
            f"{ROS}; exec {VENV}/argus-depth bag --bag {archive / 'bag'} "
            f"--detections {folders['det']} --out {folders['dpt']} --calibration {calibration}",
        )
        depth_rc = procs.running["depth"].wait(1800)
        mark("depth from the recorded bag finished", exit=depth_rc)

        journal = folders["executor"] / "observation-journal.sqlite"
        deadline = time.monotonic() + 600
        stable = 0
        while time.monotonic() < deadline:
            last, acked = journal_state(journal)
            streams = api.call("GET", f"/sync?run_id={run_id}")
            received = sum(s["entries"].get("received", 0) for s in streams)
            ended = streams and all(
                s["stages"].get(k, {}).get("ended")
                for s in streams
                for k in ("slam", "detector", "depth", "annotations")
            )
            stable = stable + 1 if (last == acked and not received and ended) else 0
            if stable >= 5:
                break
            time.sleep(2)
        mark("synchronized", journal=journal_state(journal))
        procs.stop("executor")
        mark("executor stopped")
        report = readback(out, api, run_id, backend["env"], folders, cut_start, cut_end, timeline)
        report["exits"] = {
            "slam": slam_rc,
            "detector": detector_rc,
            "vlm": vlm_rc,
            "depth": depth_rc,
        }
        (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True, default=str))
        log(f"report: {out / 'report.json'}")
    finally:
        procs.stop_all()
        if relay is not None:
            relay.close()
        (out / "timeline.json").write_text(json.dumps(timeline, indent=1, default=str))
    return 0


def _admin(env: dict, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [str(VENV / "argus-admin"), "observations", *args],
        capture_output=True,
        text=True,
        env=os.environ | env,
        cwd=ROOT,
    )
    return proc.returncode, proc.stdout


def readback(out, api, run_id, env, folders, cut_start, cut_end, timeline) -> dict:
    rb = out / "readback"
    rb.mkdir(exist_ok=True)
    views = {
        "sync": api.call("GET", f"/sync?run_id={run_id}"),
        "sightings": api.call("GET", f"/sightings?run_id={run_id}"),
        "annotations": api.call("GET", f"/annotations?run_id={run_id}"),
    }
    for name, data in views.items():
        (rb / f"{name}.json").write_text(json.dumps(data, indent=1, sort_keys=True))
    db = sqlite3.connect(env["ARGUS_DATABASE_URL"].removeprefix("sqlite:///"))
    trace = lines(folders["executor"] / "observation-sync.jsonl")
    during = [t for t in trace if cut_start <= t["wall"] <= cut_end]
    after = [t for t in trace if t["wall"] > cut_end and t["outcome"] == "ok"]
    caught_up = next((t for t in after if t["acked_through"] >= t["last_sequence"]), None)
    entries = db.execute(
        "SELECT COUNT(*), MIN(sequence), MAX(sequence) FROM sync_entries"
    ).fetchone()
    states = dict(db.execute("SELECT state, COUNT(*) FROM sync_entries GROUP BY state").fetchall())
    kinds = dict(db.execute("SELECT kind, COUNT(*) FROM sync_entries GROUP BY kind").fetchall())
    detail = Counter(
        f"{state}: {(d or '').split(':')[0]}"
        for state, d in db.execute(
            "SELECT state, detail FROM sync_entries WHERE state IN ('excluded','refused','repeat')"
        )
    )
    sent = [
        s
        for t in trace
        for s in range(t["first"] or 0, (t["last"] or -1) + 1)
        if t["outcome"] == "ok"
    ]
    estimates = db.execute(
        "SELECT o.observation_id, o.recorded_at, e.memory_revision, e.status, e.unresolved_reason "
        "FROM observations o JOIN observation_estimates e USING (observation_id) "
        "ORDER BY o.observation_id, e.memory_revision"
    ).fetchall()
    versions: dict[str, list] = {}
    for obs, _rec, _rev, status, reason in estimates:
        versions.setdefault(obs, []).append(reason or status)
    first_versions = Counter(v[0] for v in versions.values())
    last_versions = Counter(v[-1] for v in versions.values())
    # Sightings recorded before their description finished (decision 1, AC 1).
    recorded_at = {
        row[0]: datetime.fromisoformat(row[1]).replace(tzinfo=UTC)
        for row in db.execute("SELECT observation_id, recorded_at FROM observations")
    }
    # When each sighting's frame was written on the vehicle, and whether that was during the cut.
    frame_wall = {}
    for frame in lines(folders["det"] / "detections.jsonl"):
        for region in frame.get("regions", []):
            if region.get("candidate"):
                frame_wall[region["candidate_id"]] = frame["timing"]["finished_wall_ns"] / 1e9
    candidates = dict(db.execute("SELECT observation_id, detection_candidate_id FROM observations"))
    lags = {"outside_cut": [], "during_cut": []}
    for obs, rec in recorded_at.items():
        written = frame_wall.get(str(uuid_of(candidates[obs])))
        if written is not None:
            in_cut = cut_start <= written <= cut_end
            lags["during_cut" if in_cut else "outside_cut"].append(rec.timestamp() - written)
    descriptions = Counter()
    for a in views["annotations"]:
        if a["observation_id"] and a["status"] == "completed" and a["finished_at"]:
            obs = a["observation_id"].replace("-", "")
            rec = recorded_at.get(obs)
            if rec is None:
                continue
            finished = datetime.fromisoformat(a["finished_at"].replace("Z", "+00:00"))
            written = frame_wall.get(str(uuid_of(candidates[obs])), 0)
            when = "during_cut" if cut_start <= written <= cut_end else "outside_cut"
            order = "recorded_first" if rec <= finished else "described_first"
            descriptions[f"{when}: {order}"] += 1
    verify_1 = json.loads(_admin(env, "verify", "--run-id", run_id)[1])
    list_1 = _admin(env, "list", "--run-id", run_id)[1]
    code, ingest = _admin(
        env,
        "ingest",
        "--run-id",
        run_id,
        "--detections",
        str(folders["det"]),
        "--depth",
        str(folders["dpt"]),
        "--slam",
        str(folders["slam"]),
        "--annotations",
        str(folders["vlm"]),
    )
    (rb / "ingest-after-sync.json").write_text(ingest)
    list_2 = _admin(env, "list", "--run-id", run_id)[1]
    verify_2 = json.loads(_admin(env, "verify", "--run-id", run_id)[1])
    (rb / "list-1.json").write_text(list_1)
    (rb / "list-2.json").write_text(list_2)
    stream = views["sync"][0] if views["sync"] else {}
    return {
        "run_id": run_id,
        "cut": {
            "start": cut_start,
            "end": cut_end,
            "seconds": round(cut_end - cut_start, 1),
            "uploads_failed_during_cut": sum(1 for t in during if t["outcome"] == "unreachable"),
            "uploads_ok_during_cut": sum(1 for t in during if t["outcome"] == "ok"),
            "journal_at_cut_start": timeline_value(timeline, "ground link CUT"),
            "journal_at_cut_end": timeline_value(timeline, "ground link restored"),
            "max_unacknowledged_entries": max(
                (t["last_sequence"] - t["acked_through"] for t in trace), default=0
            ),
            "max_buffer_bytes": max((t["used_bytes"] for t in trace), default=0),
            "caught_up_after_s": round(caught_up["wall"] - cut_end, 1) if caught_up else None,
        },
        "entries": {
            "received": entries[0],
            "sequences": [entries[1], entries[2]],
            "contiguous": entries[0] == (entries[2] or 0),
            "states": states,
            "kinds": kinds,
            "details": dict(detail),
            "acked_through": stream.get("acked_through"),
            "sent_more_than_once": len(sent) - len(set(sent)),
            "vehicle_refusals": stream.get("vehicle_refusals"),
        },
        "sightings": {
            "count": len(views["sightings"]),
            "first_estimate": dict(first_versions),
            "latest_estimate": dict(last_versions),
            "depth": dict(Counter(s["depth"] for s in views["sightings"])),
            "sync_lag_s": {k: summary(v) for k, v in lags.items()},
            "completed_descriptions": dict(descriptions),
            "annotations": dict(
                Counter(f"{a['kind']}: {a['status']}" for a in views["annotations"])
            ),
        },
        "verify": {"before_ingest": verify_1, "after_ingest": verify_2},
        "ingest_after_sync": json.loads(ingest) if code in (0, 1) and ingest.strip() else ingest,
        "list_unchanged_by_ingest": list_1 == list_2,
        "same_as_after_flight_ingest_alone": ingest_only(env, folders, run_id),
        "uploads": dict(Counter(t["outcome"] for t in trace)),
    }


def uuid_of(value: str) -> str:
    text = value.replace("-", "")
    return f"{text[:8]}-{text[8:12]}-{text[12:16]}-{text[16:20]}-{text[20:]}"


def summary(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "p50": round(ordered[len(ordered) // 2], 2),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 2),
        "max": round(ordered[-1], 2),
    }


def ingest_only(env: dict, folders: dict, run_id: str) -> dict:
    """The same folders through #92's after-flight ingest alone, into a second (ended) run of the
    same store: the locations must match the live-synchronized run's."""

    import uuid as uuid_module

    from argus_backend.features.runs.models import ClockKind
    from argus_backend.features.runs.repository import add_run
    from argus_backend.features.spatial_memory.ingest import IngestInputs, ingest
    from argus_backend.features.spatial_memory.queries import list_observations
    from argus_backend.infrastructure.database import Database

    database = Database(env["ARGUS_DATABASE_URL"])
    now = datetime.now(UTC)
    with database.unit_of_work() as session:
        other = add_run(
            session,
            run_id=uuid_module.uuid4(),
            clock_kind=ClockKind.SIMULATION,
            created_at=now,
            ended_at=now,
            label="m2-syn01: after-flight ingest only, for comparison",
        ).run_id
    inputs = IngestInputs(
        detection_run=folders["det"], depth_run=folders["dpt"], slam_run=folders["slam"]
    )
    ingest(database, Path(env["ARGUS_DATA_DIR"]), inputs, run_id=other)

    def located(rid) -> dict:
        with database.unit_of_work() as session:
            return {
                (o["capture_time_ns"], round(o["confidence"], 6)): (
                    o["status"],
                    o["unresolved_reason"],
                    [round(x, 6) for x in o["position_enu"]] if o["position_enu"] else None,
                )
                for o in list_observations(session, rid)
            }

    live, offline = located(uuid_module.UUID(run_id)), located(other)
    database.dispose()
    differing = sorted(str(k) for k in set(live) | set(offline) if live.get(k) != offline.get(k))
    return {
        "ingest_only_run_id": str(other),
        "sightings_live": len(live),
        "sightings_ingest_only": len(offline),
        "identical": not differing,
        "differing": differing[:20],
    }


def timeline_value(timeline: list[dict], event: str):
    found = [t.get("journal") for t in timeline if t["event"] == event]
    return found[0] if found else None


class SavedViews:
    """The API views ``run`` saved, for ``report`` after the backend has stopped."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def call(self, _method: str, path: str):
        name = path.split("?")[0].strip("/").split("/")[0]
        return json.loads((self.folder / f"{name}.json").read_text())


def report(args) -> int:
    """Rebuild ``report.json`` from a finished run's folders (the read-back step again: #92's
    ingest finds only repeats a second time)."""

    out = args.out.resolve()
    timeline = json.loads((out / "timeline.json").read_text())
    wall = {t["event"]: t["wall"] for t in timeline}
    run_id = next(t["run_id"] for t in timeline if t["event"] == "run started")
    backend = out / "backend"
    env = {
        "ARGUS_DATABASE_URL": f"sqlite:///{backend / 'argus.db'}",
        "ARGUS_DATA_DIR": str(backend / "data"),
        "ARGUS_PRINCIPALS_FILE": str(backend / "principals.json"),
    }
    folders = {
        "det": out / "det",
        "vlm": out / "vlm",
        "slam": out / "slam" / "orb",
        "dpt": out / "dpt",
        "executor": out / "executor",
    }
    result = readback(
        out,
        SavedViews(out / "readback"),
        run_id,
        env,
        folders,
        wall["ground link CUT"],
        wall["ground link restored"],
        timeline,
    )
    result["exits"] = {e["event"]: e.get("exit") for e in timeline if "exit" in e}
    result["slam_run_end"] = json.loads((folders["slam"] / "run-end.json").read_text())
    (out / "report.json").write_text(json.dumps(result, indent=1, sort_keys=True, default=str))
    log(f"report: {out / 'report.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run", help="the end-to-end replay with one upload cut")
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--vlm-weights", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cut-after-s", type=float, default=25.0)
    p.add_argument("--cut-for-s", type=float, default=60.0)
    p.add_argument("--detector-s", type=float, default=300.0)
    p.add_argument(
        "--orb-node", type=Path, help="ORB-SLAM3 node binary (run_adapter's ARGUS_ORB_NODE)"
    )
    p.add_argument("--slam-install", type=Path, help="adapter install (ARGUS_SLAM_INSTALL)")
    p = sub.add_parser("report", help="rebuild report.json of a finished run")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    return run(args) if args.command == "run" else report(args)


if __name__ == "__main__":
    sys.exit(main())
