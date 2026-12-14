"""M2-SYN01 (#95): the executor's observation journal synchronized into Spatial Memory.

Controlled checks. The executor's own journal, follower and uploader
(``runtime/ros2_ws/src/argus_executor``) upload to the real backend application through a
controlled ground link that can be cut. Controlled stage folders (``memory_support``) stand in
for the detector, depth, SLAM-adapter and annotation runs. The recording-based end-to-end run
with the real components is in docs/evidence/m2-syn01.md.
"""

import dataclasses
import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from argus_backend.app import create_app
from argus_backend.features.fleet.registry import add_uav
from argus_backend.features.runs.models import ClockKind
from argus_backend.features.runs.repository import add_run
from argus_backend.features.spatial_memory import live_sync
from argus_backend.features.spatial_memory.annotation_runs import bind_annotations
from argus_backend.features.spatial_memory.ingest import (
    IngestInputs,
    ingest,
    observation_identity,
)
from argus_backend.features.spatial_memory.models import (
    MemoryRevision,
    ObservationDepthUpdate,
    ObservationEstimateRecord,
    ObservationRecord,
    SyncEntry,
)
from argus_backend.features.spatial_memory.queries import list_observations, verify
from argus_backend.features.spatial_memory.sources import SourceError
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.database import Database
from argus_contracts import PrincipalKind
from argus_executor.observation_sync import ObservationUploader, UploadConfig
from argus_executor.observations import (
    LOCAL_POSITION_LOG,
    LocalPositionLog,
    ObservationFollower,
    ObservationJournal,
    Sources,
)
from argus_executor.sync import Response, Unreachable
from fastapi.testclient import TestClient
from memory_support import ANSWER, CALIBRATION, DOWN, AnnotationRun, StageRuns, aligned
from sqlalchemy import func, select, text
from sqlalchemy.exc import DatabaseError

S = 1_000_000_000
ALIGNMENT = aligned(0.0, (0.0, 0.0, 0.0), 9 * S) | {"alignment_version": 1}


# --- a controlled flight ----------------------------------------------------------------------


class Flight:
    """Stage folders of one short flight; the depth folder appears only when ``depth_done()``
    is called (depth after the flight, owner decision 5), and the end markers on ``land()``.

    | t (s) | estimator           | region                     | expected                  |
    | 3     | (on the pad)        | centre, d = 8              | excluded: before_takeoff  |
    | 10    | pose                | centre, d = 8              | (1, 2, 0)                 |
    | 11    | pose                | u = 352, v = 208, d = 8    | (2, 3, 0)                 |
    | 12    | pose                | no valid disparity         | depth_unavailable         |
    | 20    | tracking, no sample | centre, d = 8              | pose_not_yet_available    |
    | 33    | (landed)            | centre, d = 8              | excluded: after_landing   |
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        runs = self.runs = StageRuns(root / "stages")
        runs.references([(t * S, 0.0 if t <= 5 or t >= 31 else 5.0) for t in range(1, 36)])
        runs.event(9 * S, "status", "tracking")
        for t in (10, 11, 12):
            runs.pose(t * S, 100 + t, (1.0, 2.0, 10.0), DOWN)
        runs.event(26 * S, "status", "tracking")
        runs.event(35 * S, "status", "tracking")
        centre = {"box": (300.0, 220.0, 40.0, 40.0), "confidence": 0.8}
        runs.capture(3 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
        runs.capture(10 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
        runs.capture(
            11 * S,
            [
                {
                    "box": (330.0, 190.0, 40.0, 40.0),
                    "confidence": 0.7,
                    "depth": ("resolved", 352, 208, 8.0),
                }
            ],
        )
        runs.capture(12 * S, [centre | {"depth": ("unresolved", "no_valid_disparity")}])
        runs.capture(20 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
        runs.capture(33 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
        runs.write(ALIGNMENT)
        (runs.slam / "alignments.jsonl").write_text(json.dumps(ALIGNMENT) + "\n")
        self.vlm = AnnotationRun(root / "vlm", runs)
        self.first = self.vlm.request("first_sighting", 10 * S)
        self.periodic = self.vlm.request("periodic", 12 * S)
        self.vlm.state(self.first, "pending")
        self.vlm.state(self.periodic, "pending")
        self.depth = root / "depth-later"
        self.sources = Sources(
            detector=runs.det,
            depth=self.depth,
            slam=runs.slam,
            annotations=self.vlm.folder,
            calibration=CALIBRATION,
        )

    def describe(self) -> None:
        self.vlm.state(self.first, "completed", raw_output=json.dumps(ANSWER), structured=ANSWER)
        self.vlm.state(self.periodic, "skipped", reason="stale: waited 31.0 s")

    def depth_done(self) -> None:
        shutil.copytree(self.runs.dpt, self.depth)
        (self.depth / "regions-summary.json").write_text("{}")

    def land(self) -> None:
        (self.runs.slam / "run-end.json").write_text("{}")
        (self.runs.det / "summary.json").write_text("{}")
        (self.vlm.folder / "summary.json").write_text("{}")


class Ground:
    """The executor's HTTP client, routed into the application; ``down`` cuts the link."""

    def __init__(self, client: TestClient, token: str) -> None:
        self.client = client
        self.token = token
        self.down = False
        self.batches: list[dict] = []

    def post(self, path: str, body: dict) -> Response:
        if self.down:
            raise Unreachable("ground link cut")
        self.batches.append(body)
        reply = self.client.post(path, json=body, headers={"Authorization": f"Bearer {self.token}"})
        if reply.status_code >= 500 or reply.status_code in (401, 403):
            raise Unreachable(f"HTTP {reply.status_code}")
        return Response(reply.status_code, reply.json())


class Vehicle:
    """The executor's observation side: journal, follower and uploader."""

    def __init__(self, flight: Flight, ground: Ground, path: Path, **limits) -> None:
        self.flight, self.ground, self.path, self.limits = flight, ground, path, limits
        self.open()

    def open(self) -> None:
        self.journal = ObservationJournal(
            self.path, "uav-1", self.flight.sources.describe(), **self.limits
        )
        self.follower = ObservationFollower(self.journal, self.flight.sources)
        self.uploader = ObservationUploader(self.ground, self.journal, UploadConfig(uav_id="uav-1"))

    def close(self) -> None:
        self.journal.close()

    def step(self) -> None:
        """One follower pass, then upload until nothing more goes."""

        self.follower.poll()
        for _ in range(100):
            if not self.uploader.step():
                break
        self.uploader._next_status = 0.0  # the next step also sends the status


@pytest.fixture
def ground(settings, principals_file):
    store = PrincipalStore(principals_file)
    tokens = {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
        "uav-2": store.add(PrincipalKind.EXECUTOR, uav_id="uav-2")[1],
    }
    live_sync._BUILDERS.clear()
    live_sync._POSITIONS.clear()
    with TestClient(create_app(settings)) as client:
        with client.app.state.database.unit_of_work() as session:
            add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
            run = add_run(
                session,
                run_id=uuid.uuid4(),
                clock_kind=ClockKind.SIMULATION,
                created_at=datetime.now(UTC),
                label="syn01",
            )
        g = Ground(client, tokens["uav-1"])
        g.tokens = tokens
        g.run_id = run.run_id
        g.settings = settings
        yield g


def get(ground: Ground, path: str):
    reply = ground.client.get(
        f"/api/v1{path}", headers={"Authorization": f"Bearer {ground.tokens['operator']}"}
    )
    assert reply.status_code == 200, reply.text
    return reply.json()


def sightings(ground: Ground) -> dict[int, dict]:
    return {s["capture_time_ns"] // S: s for s in get(ground, f"/sightings?run_id={ground.run_id}")}


def database(ground: Ground) -> Database:
    return ground.client.app.state.database


def fly(tmp_path, ground, **limits) -> tuple[Flight, Vehicle]:
    flight = Flight(tmp_path)
    return flight, Vehicle(flight, ground, tmp_path / "vehicle" / "journal.sqlite", **limits)


def finish(flight: Flight, vehicle: Vehicle) -> None:
    flight.describe()
    flight.land()
    flight.depth_done()
    for _ in range(3):
        vehicle.step()


# --- acceptance 1: before descriptions; later updates join the right record -----------------


def test_sightings_arrive_before_depth_and_descriptions_and_updates_join_them_later(
    tmp_path, ground
):
    flight, vehicle = fly(tmp_path, ground)
    vehicle.step()
    early = sightings(ground)
    # Every airborne sighting is recorded at once, depth and description still pending; the
    # 33 s capture waits until the flight's airborne window is known to end.
    assert sorted(early) == [10, 11, 12, 20]
    assert {s["depth"] for s in early.values()} == {"pending"}
    assert {s["unresolved_reason"] for s in early.values()} == {"depth_pending"}
    assert early[10]["annotation"]["status"] == "pending"
    status = get(ground, f"/sync?run_id={ground.run_id}")[0]
    assert status["waiting"] == {"awaiting_airborne_window": 1}
    assert status["excluded"] == {"before_takeoff": 1}
    assert status["acked_through"] == vehicle.journal.last_sequence()

    finish(flight, vehicle)
    final = sightings(ground)
    assert sorted(final) == [10, 11, 12, 20]  # 33 s: after landing, never a sighting
    assert final[10]["depth"] == "joined"
    assert final[10]["position_enu_m"] == pytest.approx(
        {"east_m": 1.0, "north_m": 2.0, "up_m": 0.0}, abs=1e-6
    )
    assert final[11]["position_enu_m"] == pytest.approx(
        {"east_m": 2.0, "north_m": 3.0, "up_m": 0.0}, abs=1e-6
    )
    assert final[12]["unresolved_reason"] == "depth_unavailable"
    assert final[20]["unresolved_reason"] == "pose_not_yet_available"
    # The late description is on the sighting of its own capture.
    assert final[10]["annotation"]["status"] == "completed"
    assert final[10]["annotation"]["capture_id"] == flight.first["capture_id"]
    assert final[10]["picture"] == "crop"
    periodic = get(ground, f"/annotations?run_id={ground.run_id}&kind=periodic")
    assert [a["status"] for a in periodic] == ["skipped"] and periodic[0]["observation_id"] is None

    with database(ground).unit_of_work() as session:
        obs = observation_identity(ground.run_id, uuid.UUID(flight.runs.candidates[1]))
        estimates = list(
            session.scalars(
                select(ObservationEstimateRecord)
                .where(ObservationEstimateRecord.observation_id == obs)
                .order_by(ObservationEstimateRecord.memory_revision)
            )
        )
        # The depth-pending estimate is kept; the depth's estimate supersedes it.
        assert [e.unresolved_reason for e in estimates] == ["depth_pending", None]
        assert estimates[1].supersedes_estimate_id == estimates[0].estimate_id
        assert json.loads(estimates[1].estimate_json)["supersession_reason"] == "depth joined"
        assert session.scalar(select(func.count()).select_from(ObservationDepthUpdate)) == 4
        report = verify(session, ground.settings.data_dir, ground.run_id)
    assert report["consistent"], report["problems"]
    assert report["depth_updates"] == 4 and report["orphan_files"] == []


def test_after_landing_descriptions_arrive_live_on_their_first_sightings_capture(tmp_path, ground):
    """#162: the worker's after-landing requests reach the run through the journal like any
    other state, on the first sighting's own capture, labelled as after landing."""

    flight, vehicle = fly(tmp_path, ground)
    vehicle.step()
    flight.describe()
    deferred = flight.vlm.after_landing(11 * S)  # below the in-flight threshold: no request
    flight.vlm.state(deferred, "pending")
    vehicle.step()
    assert sightings(ground)[11]["annotation"]["status"] == "pending"
    flight.vlm.state(deferred, "completed", raw_output=json.dumps(ANSWER), structured=ANSWER)
    flight.land()
    flight.depth_done()
    for _ in range(3):
        vehicle.step()
    final = sightings(ground)
    assert final[11]["annotation"]["kind"] == "after_landing"
    assert final[11]["annotation"]["status"] == "completed"
    assert final[11]["annotation"]["capture_id"] == deferred["capture_id"]
    assert final[11]["picture"] == "crop"
    assert final[10]["annotation"]["kind"] == "first_sighting"  # described in flight
    after = get(ground, f"/annotations?run_id={ground.run_id}&kind=after_landing")
    assert [(a["capture_time_ns"], a["status"]) for a in after] == [(11 * S, "completed")]


# --- acceptance 3: ground loss does not block the vehicle; nothing lost or duplicated --------


def test_a_link_cut_keeps_the_vehicle_journaling_and_uploads_everything_once_in_order(
    tmp_path, ground
):
    flight, vehicle = fly(tmp_path, ground)
    vehicle.step()
    acked = vehicle.journal.acked_through
    ground.down = True
    finish(flight, vehicle)  # descriptions, landing and depth all happen during the cut
    assert vehicle.journal.last_sequence() > acked
    assert vehicle.journal.acked_through == acked  # nothing acknowledged, nothing dropped
    assert vehicle.uploader.link_ok is False
    ground.down = False
    vehicle.step()
    assert vehicle.journal.acked_through == vehicle.journal.last_sequence()
    sent = [e["sequence"] for b in ground.batches for e in b["entries"]]
    assert sent == sorted(sent) and len(sent) == len(set(sent))  # once each, in order
    assert sent == list(range(1, vehicle.journal.last_sequence() + 1))
    with database(ground).unit_of_work() as session:
        states = dict(
            session.execute(select(SyncEntry.state, func.count()).group_by(SyncEntry.state)).all()
        )
    assert "refused" not in states and "waiting" not in states and "repeat" not in states
    final = sightings(ground)
    assert sorted(final) == [10, 11, 12, 20] and final[10]["annotation"]["status"] == "completed"
    # The vehicle's buffer gave its space back once acknowledged.
    assert vehicle.journal.used_bytes == 0
    assert not any(p.is_file() for p in vehicle.journal.buffer.rglob("*"))


# --- acceptance 2: restart, repeats, reordering and missing dependencies ---------------------


def test_restarts_of_the_executor_and_the_backend_keep_consistent_evidence(
    tmp_path, ground, settings
):
    flight, vehicle = fly(tmp_path, ground)
    ground.down = True
    vehicle.step()
    journaled = vehicle.journal.last_sequence()
    stream = vehicle.journal.stream_id
    vehicle.close()  # the executor stops with nothing acknowledged
    vehicle.open()
    vehicle.follower.poll()
    assert vehicle.journal.stream_id == stream
    assert vehicle.journal.last_sequence() == journaled  # re-reading journals nothing twice
    ground.down = False
    vehicle.step()
    before = sightings(ground)

    # The backend restarts: its estimator views are rebuilt from the received entries.
    live_sync._BUILDERS.clear()
    live_sync._POSITIONS.clear()
    ground.client = TestClient(create_app(settings))
    ground.client.__enter__()
    assert sightings(ground) == before
    finish(flight, vehicle)
    final = sightings(ground)
    assert final[10]["depth"] == "joined" and final[11]["position_enu_m"] is not None
    with database(ground).unit_of_work() as session:
        assert verify(session, settings.data_dir, ground.run_id)["consistent"]
        assert session.scalar(select(func.count()).select_from(ObservationRecord)) == 4
    ground.client.__exit__(None, None, None)


def _entry(sequence: int, kind: str = "stage", artifacts=(), **body) -> dict:
    return {
        "sequence": sequence,
        "kind": kind,
        "key": f"{kind}:{sequence}",
        "body": body or {"stage": f"s{sequence}"},
        "artifacts": list(artifacts),
    }


def _post(ground: Ground, entries, files=(), stream=None, token=None):
    body = {
        "schema_version": 1,
        "stream_id": stream or ground.stream,
        "entries": entries,
        "files": list(files),
    }
    return ground.client.post(
        "/api/v1/executors/uav-1/sync",
        json=body,
        headers={"Authorization": f"Bearer {token or ground.token}"},
    )


def test_repeated_and_reordered_batches_are_acknowledged_contiguously_once(ground):
    ground.stream = str(uuid.uuid4())
    later = _post(ground, [_entry(3), _entry(4)]).json()
    assert later["acked_through"] == 0 and later["received"] == 2  # kept, not acknowledged
    first = _post(ground, [_entry(1), _entry(2)]).json()
    assert first["acked_through"] == 4
    again = _post(ground, [_entry(1), _entry(2), _entry(3), _entry(4)]).json()
    assert (again["acked_through"], again["received"], again["repeats"]) == (4, 0, 4)
    changed = _post(ground, [_entry(2, stage="other")])
    assert changed.status_code == 409 and changed.json()["reason"] == "hash_mismatch"
    with database(ground).unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(SyncEntry)) == 4
    # Another UAV's executor can neither write this UAV's stream nor reuse it.
    other = ground.client.post(
        "/api/v1/executors/uav-1/sync",
        json={"schema_version": 1, "stream_id": ground.stream, "entries": []},
        headers={"Authorization": f"Bearer {ground.tokens['uav-2']}"},
    )
    assert other.status_code == 403


def test_an_entry_is_acknowledged_only_once_its_files_have_arrived(ground):
    import base64
    import hashlib

    ground.stream = str(uuid.uuid4())
    data = b"calibration bytes"
    sha = "sha256:" + hashlib.sha256(data).hexdigest()
    entries = [_entry(1), _entry(2, "stage", [sha], stage="x")]
    reply = _post(ground, entries).json()
    assert reply["acked_through"] == 1 and reply["missing_files"] == [sha]
    corrupt = {"sha256": sha, "media_type": "text/plain", "suffix": ".txt", "size_bytes": 3}
    reply = _post(ground, [], [corrupt | {"data_base64": base64.b64encode(b"bad").decode()}])
    assert reply.json()["acked_through"] == 1  # a file that is not its checksum is refused
    good = corrupt | {"data_base64": base64.b64encode(data).decode(), "size_bytes": len(data)}
    assert _post(ground, [], [good]).json()["acked_through"] == 2


def test_a_sighting_waits_for_its_estimator_and_calibration_then_is_recorded(tmp_path, ground):
    flight = Flight(tmp_path)
    sources = Sources(
        detector=flight.runs.det, slam=tmp_path / "slam-later", calibration=CALIBRATION
    )
    journal = ObservationJournal(tmp_path / "j.sqlite", "uav-1", sources.describe())
    follower = ObservationFollower(journal, sources)
    uploader = ObservationUploader(ground, journal, UploadConfig(uav_id="uav-1"))
    follower.poll()
    while uploader.step():
        pass
    assert sightings(ground) == {}
    status = get(ground, f"/sync?run_id={ground.run_id}")[0]
    assert status["waiting"] == {"awaiting_estimator_declaration": 6}
    assert status["acked_through"] == journal.last_sequence()  # staged, yet received
    shutil.copytree(flight.runs.slam, tmp_path / "slam-later")
    follower.poll()
    while uploader.step():
        pass
    assert sorted(sightings(ground)) == [10, 11, 12, 20]
    journal.close()


# --- the buffer: 2 GB per UAV, visible refusals, unacknowledged evidence kept -----------------


def test_a_full_buffer_refuses_new_sightings_visibly_and_keeps_what_is_unacknowledged(
    tmp_path, ground
):
    flight = Flight(tmp_path)
    probe = ObservationJournal(tmp_path / "probe.sqlite", "uav-1", flight.sources.describe())
    ObservationFollower(probe, Sources(slam=flight.runs.slam, calibration=CALIBRATION)).poll()
    header = probe.used_bytes
    probe.close()
    # Room for the SLAM records and about two sightings, with no reserve for updates.
    vehicle = Vehicle(
        flight,
        ground,
        tmp_path / "vehicle" / "journal.sqlite",
        limit_bytes=header + 4000,
        reserve_bytes=0,
    )
    ground.down = True
    vehicle.follower.poll()
    status = vehicle.journal.status()
    refused = status["refused_sightings"].get("buffer_full", 0)
    assert refused >= 1
    kept = vehicle.journal.last_sequence()
    assert status["acked_through"] == 0  # nothing was dropped to make room
    # The refused regions' descriptions are refused with them; updates past the limit pause.
    assert (
        "annotations" in status["paused_sources"]
        or "slam" in status["paused_sources"]
        or (vehicle.follower.counts.get("refused", 0) > refused)
    )
    ground.down = False
    for _ in range(4):
        vehicle.step()
    assert vehicle.journal.last_sequence() >= kept
    stream = get(ground, f"/sync?run_id={ground.run_id}")[0]
    assert stream["vehicle_refusals"]["buffer_full"] >= refused
    assert stream["journal"]["refused_sightings"]["buffer_full"] == refused
    recorded = sightings(ground)
    assert 0 < len(recorded) < 4  # what was kept arrived; what was refused is shown as refused
    with database(ground).unit_of_work() as session:
        assert verify(session, ground.settings.data_dir, ground.run_id)["consistent"]


def test_the_default_buffer_is_two_gigabytes():
    from argus_executor.observations import DEFAULT_LIMIT_BYTES

    assert DEFAULT_LIMIT_BYTES == 2 * 1024**3


# --- decision 8: live sync and the after-flight ingest share the same IDs --------------------


def _inputs(flight: Flight) -> IngestInputs:
    return IngestInputs(
        detection_run=flight.runs.det, depth_run=flight.runs.dpt, slam_run=flight.runs.slam
    )


def _positions(session, run_id) -> dict:
    return {
        o["capture_time_ns"] // S: (o["status"], o["unresolved_reason"], o["position_enu"])
        for o in list_observations(session, run_id)
    }


def test_after_flight_ingest_recognises_live_sightings_and_joins_pending_depth(tmp_path, ground):
    flight, vehicle = fly(tmp_path, ground)
    flight.describe()
    flight.land()
    vehicle.step()
    vehicle.step()  # live: every sighting recorded, depth still pending (no depth stage yet)
    db, data = database(ground), ground.settings.data_dir
    result = ingest(db, data, _inputs(flight), run_id=ground.run_id)
    assert (result.observations_added, result.already_recorded) == (0, 4)
    assert result.depth_joined == 4
    again = ingest(db, data, _inputs(flight), run_id=ground.run_id)
    assert (again.depth_joined, again.depth_already_joined, again.memory_revision) == (0, 0, None)
    bound = bind_annotations(db, data, flight.vlm.folder, run_id=ground.run_id)
    assert bound.states_appended == 0 and bound.states_already_recorded == 4
    # The live depth arriving afterwards is a repeat, not a second update.
    flight.depth_done()
    vehicle.step()
    with db.unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(ObservationDepthUpdate)) == 4
        repeats = session.scalar(
            select(func.count()).where(SyncEntry.kind == "depth", SyncEntry.state == "repeat")
        )
        assert repeats == 4
        live_then_ingest = _positions(session, ground.run_id)

    # The same flight ingested after the flight only (a fresh run): the same locations.
    with db.unit_of_work() as session:
        other = add_run(
            session,
            run_id=uuid.uuid4(),
            clock_kind=ClockKind.SIMULATION,
            created_at=datetime.now(UTC),
            label="ingest only",
            ended_at=datetime.now(UTC),
        ).run_id
        session.flush()
    ingest(db, data, _inputs(flight), run_id=other)
    with db.unit_of_work() as session:
        assert _positions(session, other) == live_then_ingest


def test_live_sync_after_an_after_flight_ingest_is_all_repeats(tmp_path, ground):
    flight = Flight(tmp_path)
    flight.describe()
    flight.land()
    flight.depth_done()
    db, data = database(ground), ground.settings.data_dir
    ingest(db, data, _inputs(flight), run_id=ground.run_id)
    bind_annotations(db, data, flight.vlm.folder, run_id=ground.run_id)
    with db.unit_of_work() as session:
        revisions = session.scalar(select(func.count()).select_from(MemoryRevision))
        before = _positions(session, ground.run_id)
    vehicle = Vehicle(flight, ground, tmp_path / "vehicle" / "journal.sqlite")
    for _ in range(3):
        vehicle.step()
    with db.unit_of_work() as session:
        kinds = dict(
            session.execute(
                select(SyncEntry.kind, func.count())
                .where(SyncEntry.state == "repeat")
                .group_by(SyncEntry.kind)
            ).all()
        )
        assert kinds == {"sighting": 4, "depth": 4, "annotation_state": 4}
        assert session.scalar(select(func.count()).select_from(ObservationRecord)) == 4
        assert session.scalar(select(func.count()).select_from(MemoryRevision)) == revisions
        assert _positions(session, ground.run_id) == before


def test_depth_updates_are_immutable(tmp_path, ground):
    flight, vehicle = fly(tmp_path, ground)
    finish(flight, vehicle)
    with database(ground).unit_of_work() as session:
        for statement in (
            "UPDATE observation_depth_updates SET source = 'x'",
            "DELETE FROM observation_depth_updates",
        ):
            with pytest.raises(DatabaseError, match="immutable"):
                with session.begin_nested():
                    session.execute(text(statement))


def test_sync_needs_an_active_run_and_never_dispatches(tmp_path, ground):
    with database(ground).unit_of_work() as session:
        session.execute(text("UPDATE runs SET ended_at = '2026-12-11 00:00:00'"))
    ground.stream = str(uuid.uuid4())
    reply = _post(ground, [_entry(1)])
    assert reply.status_code == 409 and reply.json()["reason"] == "no_active_run"
    source = Path(live_sync.__file__).read_text()
    for word in ("dispatch", "approve", "ground_truth", "evaluation/"):
        assert word not in source


# --- no SLAM (#190): no position source, the executor's own PX4 local position ----------------


def no_slam(tmp_path: Path, ground: Ground, up=None) -> tuple[Flight, Vehicle]:
    """The controlled flight with no SLAM run: the executor logs PX4's local position itself,
    by default on the pad until 5 s, airborne (5 m) from 6 s to 30 s, landed from 31 s."""

    flight = Flight(tmp_path)
    log = LocalPositionLog(tmp_path / "stack" / "executor" / LOCAL_POSITION_LOG)
    for t in range(1, 36):
        height = up(t) if up else (0.0 if t <= 5 or t >= 31 else 5.0)
        log.write(t * 1_000_000, 1.0, 2.0, -height, 0.0, True, True)
    flight.sources = dataclasses.replace(flight.sources, slam=None, local_position=log.path)
    return flight, Vehicle(flight, ground, tmp_path / "vehicle" / "journal.sqlite")


def test_without_slam_sightings_are_recorded_unplaced_and_none_waits_forever(tmp_path, ground):
    flight, vehicle = no_slam(tmp_path, ground)
    vehicle.step()
    early = sightings(ground)
    # Recorded at once, with no estimator to wait for; the 33 s capture waits only until the
    # gate's source ends with the detector.
    assert sorted(early) == [10, 11, 12, 20]
    assert {s["unresolved_reason"] for s in early.values()} == {"no_position_source"}
    assert {s["position_enu_m"] is None for s in early.values()} == {True}
    assert {s["depth"] for s in early.values()} == {"pending"}
    status = get(ground, f"/sync?run_id={ground.run_id}")[0]
    assert status["waiting"] == {"awaiting_airborne_window": 1}
    assert status["excluded"] == {"before_takeoff": 1}
    assert status["kinds"]["local_position"] == 35
    assert not {"slam_record", "reference", "alignment"} & set(status["kinds"])

    finish(flight, vehicle)
    final = sightings(ground)
    assert sorted(final) == [10, 11, 12, 20]  # 33 s: after landing, never a sighting
    assert {s["unresolved_reason"] for s in final.values()} == {"no_position_source"}
    assert {s["position_enu_m"] is None for s in final.values()} == {True}
    assert final[10]["depth"] == "joined"
    assert final[10]["annotation"]["status"] == "completed"
    status = get(ground, f"/sync?run_id={ground.run_id}")[0]
    assert status["waiting"] == {}  # nothing waits forever
    # The two pad captures' depth records join no sighting, as with SLAM.
    assert status["excluded"] == {"before_takeoff": 1, "after_landing": 1, "no_sighting": 2}
    assert set(status["entries"]) <= {"applied", "excluded", "repeat"}
    with database(ground).unit_of_work() as session:
        obs = observation_identity(ground.run_id, uuid.UUID(flight.runs.candidates[1]))
        estimates = list(
            session.scalars(
                select(ObservationEstimateRecord)
                .where(ObservationEstimateRecord.observation_id == obs)
                .order_by(ObservationEstimateRecord.memory_revision)
            )
        )
        assert [e.unresolved_reason for e in estimates] == ["no_position_source"] * 2
        assert [json.loads(e.provenance_json)["reasons"] for e in estimates] == [
            ["no_position_source", "depth_pending"],
            ["no_position_source"],
        ]
        assert estimates[1].supersedes_estimate_id == estimates[0].estimate_id
        assert {e.capture_pose_id for e in estimates} == {None}  # PX4 is never a capture pose
        row = session.get(ObservationRecord, obs)
        gate = json.loads(row.evidence_json)["airborne_window"]
        assert row.capture_pose_id is None
        report = verify(session, ground.settings.data_dir, ground.run_id)
    assert gate["source"] == "px4/vehicle_local_position via the executor, live"
    assert gate["start_ns"] == 6 * S
    assert report["consistent"], report["problems"]


def test_ingest_refuses_leaving_out_the_slam_run_of_a_run_synced_with_slam(tmp_path, ground):
    flight, vehicle = fly(tmp_path, ground)
    finish(flight, vehicle)
    db = database(ground)
    with db.unit_of_work() as session:
        before = _positions(session, ground.run_id)
    inputs = dataclasses.replace(_inputs(flight), slam_run=None, airborne_gate=False)
    with pytest.raises(SourceError, match="followed a SLAM run; pass its --slam"):
        ingest(db, ground.settings.data_dir, inputs, run_id=ground.run_id)
    with db.unit_of_work() as session:
        assert _positions(session, ground.run_id) == before


def test_ingest_refuses_a_slam_run_for_a_run_synced_without_slam(tmp_path, ground):
    flight, vehicle = no_slam(tmp_path, ground)
    vehicle.step()
    finish(flight, vehicle)
    inputs = dataclasses.replace(_inputs(flight), airborne_gate=False)
    with pytest.raises(SourceError, match="followed no SLAM run"):
        ingest(database(ground), ground.settings.data_dir, inputs, run_id=ground.run_id)
    # Without --slam, as the run was synced, it is all repeats.
    inputs = dataclasses.replace(inputs, slam_run=None)
    result = ingest(database(ground), ground.settings.data_dir, inputs, run_id=ground.run_id)
    assert result.already_recorded == 4


def test_without_slam_a_flight_that_never_left_the_pad_records_nothing(tmp_path, ground):
    flight, vehicle = no_slam(tmp_path, ground, up=lambda t: 0.1)
    vehicle.step()
    assert get(ground, f"/sync?run_id={ground.run_id}")[0]["waiting"]["awaiting_takeoff"] == 6
    finish(flight, vehicle)
    assert sightings(ground) == {}
    status = get(ground, f"/sync?run_id={ground.run_id}")[0]
    assert status["waiting"] == {} and status["excluded"]["never_airborne"] == 6
