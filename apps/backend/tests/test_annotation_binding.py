"""M2-VLM02 (#94): binding the annotation worker's results to sightings and frames, and the
read-only views (API and CLI). The run folder is a controlled one in the worker's format; the
real worker's output is in docs/evidence/m2-vlm02.md.
"""

import base64
import json
import uuid
from pathlib import Path

import pytest
from argus_backend import cli
from argus_backend.app import create_app
from argus_backend.features.spatial_memory.annotation_runs import bind_annotations
from argus_backend.features.spatial_memory.ingest import ingest
from argus_backend.features.spatial_memory.models import (
    CropCaptureRecord,
    FrameAnnotationRecord,
    FrameCaptureRecord,
    ObservationEstimateRecord,
    ObservationRecord,
)
from argus_backend.features.spatial_memory.queries import (
    annotation_views,
    show_observation,
    verify,
)
from argus_backend.features.spatial_memory.sources import SourceError
from argus_backend.infrastructure.auth import PrincipalStore
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient
from memory_support import ANSWER, AnnotationRun
from sqlalchemy import func, select, text
from sqlalchemy.exc import DatabaseError
from test_spatial_memory import S, data_dir, database, flight, inputs  # noqa: F401 (fixtures)


@pytest.fixture
def recorded(tmp_path, database, data_dir):  # noqa: F811
    """A flight's sightings, ingested, and an annotation run of every kind of outcome."""

    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    folder = AnnotationRun(tmp_path / "ann", runs)
    requests = {
        "completed": folder.request("first_sighting", 10 * S),
        "malformed": folder.request("first_sighting", 11 * S),
        "queue_full": folder.request("first_sighting", 12 * S),
        "pending": folder.request("first_sighting", 13 * S),
        "periodic": folder.request("periodic", 14 * S),
        "unknown": folder.request("first_sighting", 15 * S, candidate=str(uuid.uuid4())),
    }
    for request in requests.values():
        folder.state(request, "pending")
    folder.state(
        requests["completed"],
        "completed",
        seconds=95,  # a late answer: long after the sighting was stored
        raw_output=json.dumps(ANSWER),
        structured=ANSWER,
    )
    folder.state(
        requests["malformed"],
        "failed",
        raw_output="I can see a person on a roof.",
        reason="malformed_output: not_json",
    )
    folder.state(requests["queue_full"], "skipped", reason="queue_full")
    folder.state(
        requests["periodic"],
        "completed",
        raw_output=json.dumps(ANSWER),
        structured=ANSWER,  # "person: yes", but a periodic frame never becomes a sighting
    )
    folder.state(requests["unknown"], "failed", reason="model_unavailable: the model crashed")
    return folder, requests


def observation_at(database, t_ns):  # noqa: F811
    with database.unit_of_work() as session:
        return session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == t_ns)
        ).first()


def test_the_fixture_is_in_the_workers_own_format(recorded):
    annotation = pytest.importorskip("argus_vlm.annotation")
    folder, _ = recorded
    for line in folder.lines:
        annotation.AnnotationStateRecord.model_validate(line)


def test_results_bind_to_their_sightings_and_frames_without_touching_evidence(
    recorded,
    database,  # noqa: F811
    data_dir,  # noqa: F811
):
    folder, requests = recorded
    with database.unit_of_work() as session:
        before_estimates = session.scalar(
            select(func.count()).select_from(ObservationEstimateRecord)
        )
        before = show_observation(session, observation_at(database, 10 * S).observation_id)
    result = bind_annotations(database, data_dir, folder.folder)
    summary = result.summary()
    assert summary["requests"] == 6
    assert summary["bound_to_sightings"] == 4 and summary["bound_to_frames"] == 1
    assert summary["unbound"] == {"no_sighting": 1}
    assert summary["states_appended"] == 9  # 5 bound requests: 5 pending + 4 final
    assert summary["latest_states"] == {
        "completed": 2,
        "failed: malformed_output": 1,
        "failed: model_unavailable": 1,
        "pending": 1,
        "skipped: queue_full": 1,
    }

    sighting = observation_at(database, 10 * S)
    with database.unit_of_work() as session:
        trace = show_observation(session, sighting.observation_id)
        estimates = session.scalar(select(func.count()).select_from(ObservationEstimateRecord))
        observations = session.scalar(select(func.count()).select_from(ObservationRecord))
        frame = session.get(FrameCaptureRecord, uuid.UUID(requests["periodic"]["capture_id"]))
        assert verify(session, data_dir, sighting.run_id)["consistent"]
        views = annotation_views(session, sighting.run_id)
    # The late answer is on the original capture: its ID, image crop and capture time.
    assert [a["status"] for a in trace["annotations"]] == ["pending", "completed"]
    assert trace["annotations"][1]["capture_time_ns"] == 10 * S
    assert trace["annotations"][1]["structured"]["support"] == "roof"
    (crop,) = trace["crop_captures"]
    assert crop["capture_id"] == requests["completed"]["capture_id"]
    assert crop["crop_box"]["width_px"] == 240.0
    assert crop["crop"]["sha256"] == requests["completed"]["crop"]["sha256"]
    # Evidence and estimates unchanged; the periodic "person: yes" made no sighting.
    assert trace["observation"] == before["observation"]
    assert trace["estimates"] == before["estimates"]
    assert estimates == before_estimates == observations == 8
    assert frame is not None and frame.capture_time_ns == 14 * S
    kinds = {(v["kind"], v["status"]) for v in views}
    assert ("periodic", "completed") in kinds and ("first_sighting", "pending") in kinds
    malformed = next(v for v in views if v["reason"] == "malformed_output: not_json")
    assert malformed["raw_output"] == "I can see a person on a roof."
    assert malformed["answer"] is None
    assert all(v["model_label"] == "development model, not admitted" for v in views)
    periodic = next(v for v in views if v["kind"] == "periodic")
    assert periodic["observation_id"] is None


def test_a_later_bind_appends_only_what_finished_since(
    recorded,
    database,  # noqa: F811
    data_dir,  # noqa: F811
):
    folder, requests = recorded
    bind_annotations(database, data_dir, folder.folder)
    folder.state(requests["pending"], "completed", raw_output=json.dumps(ANSWER), structured=ANSWER)
    again = bind_annotations(database, data_dir, folder.folder).summary()
    assert again["states_appended"] == 1 and again["states_already_recorded"] == 9
    assert bind_annotations(database, data_dir, folder.folder).summary()["states_appended"] == 0
    with database.unit_of_work() as session:
        trace = show_observation(session, observation_at(database, 13 * S).observation_id)
        captures = session.scalar(select(func.count()).select_from(CropCaptureRecord))
    assert [a["status"] for a in trace["annotations"]] == ["pending", "completed"]
    assert captures == 4  # one per bound sighting request, never duplicated


def test_a_result_on_another_capture_time_or_changed_file_is_refused(
    tmp_path,
    database,  # noqa: F811
    data_dir,  # noqa: F811
):
    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    folder = AnnotationRun(tmp_path / "ann", runs)
    request = folder.request("first_sighting", 10 * S)
    request["capture_time_ns"] = 11 * S  # the candidate of 10 s, claimed for 11 s
    folder.state(request, "pending")
    with pytest.raises(SourceError, match="not the request's"):
        bind_annotations(database, data_dir, folder.folder)

    other = AnnotationRun(tmp_path / "ann2", runs)
    request = other.request("first_sighting", 10 * S)
    other.state(request, "pending")
    (other.folder / request["crop"]["path"]).write_bytes(b"changed")
    with pytest.raises(SourceError, match="is not the recorded"):
        bind_annotations(database, data_dir, other.folder)
    with database.unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(CropCaptureRecord)) == 0


def test_frame_annotation_rows_are_immutable(
    recorded,
    database,  # noqa: F811
    data_dir,  # noqa: F811
):
    folder, _ = recorded
    bind_annotations(database, data_dir, folder.folder)
    for table in ("frame_captures", "frame_annotations"):
        for statement in (f"UPDATE {table} SET recorded_at = recorded_at", f"DELETE FROM {table}"):
            with pytest.raises(DatabaseError, match="immutable"):
                with database.unit_of_work() as session:
                    session.execute(text(statement))
    with database.unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(FrameAnnotationRecord)) == 2


def test_the_cli_binds_at_ingest_and_lists_every_state(
    tmp_path,
    migrated_url,
    database,  # noqa: F811
    data_dir,  # noqa: F811
    monkeypatch,
    capsys,
):
    runs = flight(tmp_path)
    folder = AnnotationRun(tmp_path / "ann", runs)
    request = folder.request("first_sighting", 10 * S)
    folder.state(request, "pending")
    folder.state(request, "skipped", reason="stale: waited 31.2 s")
    monkeypatch.setenv("ARGUS_DATABASE_URL", migrated_url)
    monkeypatch.setenv("ARGUS_DATA_DIR", str(data_dir))
    argv = ["observations", "ingest", "--detections", str(runs.det), "--depth", str(runs.dpt)]
    argv += ["--slam", str(runs.slam), "--annotations", str(folder.folder)]
    assert cli.main(argv) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["observations_added"] == 8
    assert summary["annotations"]["bound_to_sightings"] == 1
    assert cli.main(["observations", "annotations", "--status", "skipped"]) == 0
    (view,) = json.loads(capsys.readouterr().out)
    assert view["reason"] == "stale: waited 31.2 s"
    assert [s["status"] for s in view["states"]] == ["pending", "skipped"]


@pytest.fixture
def client(settings, principals_file):
    store = PrincipalStore(principals_file)
    tokens = {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": store.add(PrincipalKind.AGENT)[1],
    }
    with TestClient(create_app(settings)) as test_client:
        test_client.tokens = tokens
        yield test_client


def get(client, path, who="operator"):
    return client.get(f"/api/v1{path}", headers={"Authorization": f"Bearer {client.tokens[who]}"})


def test_the_api_lists_sightings_with_their_picture_and_description(
    recorded,
    database,  # noqa: F811
    data_dir,  # noqa: F811
    client,
):
    folder, requests = recorded
    bind_annotations(database, data_dir, folder.folder)
    sightings = get(client, "/sightings").json()
    assert len(sightings) == 8
    assert [s["capture_time_ns"] for s in sightings] == sorted(
        (s["capture_time_ns"] for s in sightings), reverse=True
    )
    first = next(s for s in sightings if s["capture_time_ns"] == 10 * S)
    assert first["estimate_status"] == "resolved"
    assert first["position_enu_m"]["east_m"] == pytest.approx(3.0)
    assert first["picture"] == "crop"
    assert first["annotation"]["status"] == "completed"
    assert first["annotation"]["answer"]["person"] == "yes"
    assert first["annotation"]["model_label"] == "development model, not admitted"
    assert first["annotation"]["admitted"] is False
    unresolved = next(s for s in sightings if s["capture_time_ns"] == 12 * S)
    assert unresolved["position_enu_m"] is None
    assert unresolved["unresolved_reason"] == "depth_unavailable"
    none = next(s for s in sightings if s["capture_time_ns"] == 16 * S)
    assert none["annotation"] is None and none["picture"] == "frame"

    picture = get(client, f"/sightings/{first['observation_id']}/picture").json()
    crop = (folder.folder / requests["completed"]["crop"]["path"]).read_bytes()
    assert picture["view"] == "crop" and base64.b64decode(picture["data_base64"]) == crop
    frame = get(client, f"/sightings/{none['observation_id']}/picture").json()
    assert frame["view"] == "frame"
    assert get(client, f"/sightings/{uuid.uuid4()}/picture").status_code == 404

    periodic = get(client, "/annotations?kind=periodic").json()
    assert [(a["status"], a["observation_id"]) for a in periodic] == [("completed", None)]
    pending = get(client, "/annotations?status=pending").json()
    assert len(pending) == 1 and pending[0]["capture_time_ns"] == 13 * S
    # Development-model output is for the operator only: never in OpenClaw's context.
    assert get(client, "/sightings", "agent").status_code == 403
    assert get(client, "/annotations", "agent").status_code == 403


@pytest.fixture
def caught_up(recorded):
    """#162: after landing, the worker describes the first sightings without an in-flight
    description: the queue-full one (on its in-flight capture), one deferred in flight (no
    in-flight request) and one the run ended before."""

    folder, requests = recorded
    later = {
        "queue_full": folder.after_landing(12 * S, requests["queue_full"]),
        "deferred": folder.after_landing(16 * S),
        "run_ended": folder.after_landing(14 * S),
    }
    for request in later.values():
        folder.state(request, "pending")
    folder.state(later["queue_full"], "completed", raw_output=json.dumps(ANSWER), structured=ANSWER)
    folder.state(later["deferred"], "completed", raw_output=json.dumps(ANSWER), structured=ANSWER)
    folder.state(later["run_ended"], "skipped", reason="run_ended")
    return folder, requests, later


def test_after_landing_results_bind_to_the_original_capture_and_in_flight_records_stay(
    caught_up,
    database,  # noqa: F811
    data_dir,  # noqa: F811
    client,
):
    annotation = pytest.importorskip("argus_vlm.annotation")
    folder, requests, later = caught_up
    for line in folder.lines:
        annotation.AnnotationStateRecord.model_validate(line)
    summary = bind_annotations(database, data_dir, folder.folder).summary()
    assert summary["requests"] == 9 and summary["bound_to_sightings"] == 7
    assert summary["states_appended"] == 9 + 6
    assert bind_annotations(database, data_dir, folder.folder).summary()["states_appended"] == 0

    queue_full = observation_at(database, 12 * S)
    with database.unit_of_work() as session:
        trace = show_observation(session, queue_full.observation_id)
        views = annotation_views(session, queue_full.run_id)
        assert verify(session, data_dir, queue_full.run_id)["consistent"]
    # One capture, the in-flight one: the late description is of the picture taken in flight.
    (crop,) = trace["crop_captures"]
    assert crop["capture_id"] == requests["queue_full"]["capture_id"]
    assert crop["selection"] == "first_sighting"
    states = [(a["request_kind"], a["status"]) for a in trace["annotations"]]
    assert states == [
        ("first_sighting", "pending"),
        ("first_sighting", "skipped"),  # the in-flight record, unchanged
        ("after_landing", "pending"),
        ("after_landing", "completed"),
    ]
    assert {a["capture_id"] for a in trace["annotations"]} == {crop["capture_id"]}
    assert {a["capture_time_ns"] for a in trace["annotations"]} == {12 * S}
    in_flight = next(
        v for v in views if v["annotation_id"] == requests["queue_full"]["annotation_id"]
    )
    assert (in_flight["kind"], in_flight["reason"]) == ("first_sighting", "queue_full")

    listed = get(client, "/sightings").json()
    sightings = {s["capture_time_ns"] // S: s for s in listed}  # 12 s has two: by ID below
    caught = next(s for s in listed if s["observation_id"] == str(queue_full.observation_id))
    assert caught["annotation"]["kind"] == "after_landing"
    assert caught["annotation"]["status"] == "completed"
    assert caught["annotation_requests"] == 2
    assert sightings[16]["annotation"]["kind"] == "after_landing"  # deferred in flight
    assert sightings[16]["picture"] == "crop"
    assert sightings[14]["annotation"]["reason"] == "run_ended"
    assert sightings[10]["annotation"]["kind"] == "first_sighting"  # described in flight
    after = get(client, "/annotations?kind=after_landing").json()
    assert sorted(a["capture_time_ns"] // S for a in after) == [12, 14, 16]
    assert all(a["model_label"] == "development model, not admitted" for a in after)
    assert len(get(client, "/annotations?kind=first_sighting").json()) == 4


def test_the_api_returns_nothing_without_a_run(client):
    assert get(client, "/sightings").json() == []
    assert get(client, "/annotations").json() == []


def test_no_annotation_code_names_evaluation_truth():
    folder = Path(bind_annotations.__code__.co_filename).parent
    for name in ("annotation_runs.py", "annotations.py", "api.py"):
        source = (folder / name).read_text().lower()
        assert "ground_truth" not in source and "answer_key" not in source


def test_a_stand_in_runs_own_label_is_kept_through_binding(
    tmp_path,
    database,  # noqa: F811
    data_dir,  # noqa: F811
):
    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    folder = AnnotationRun(tmp_path / "ann", runs, label="development stand-in, not admitted")
    for kind, t in (("first_sighting", 10 * S), ("periodic", 14 * S)):
        request = folder.request(kind, t)
        folder.state(request, "pending")
        folder.state(request, "completed", raw_output=json.dumps(ANSWER), structured=ANSWER)
    bind_annotations(database, data_dir, folder.folder)
    with database.unit_of_work() as session:
        run_id = observation_at(database, 10 * S).run_id
        views = annotation_views(session, run_id)
    assert {v["model_label"] for v in views} == {"development stand-in, not admitted"}
    assert {v["admitted"] for v in views} == {False}
