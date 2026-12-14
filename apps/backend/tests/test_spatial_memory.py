"""M2-OBS02 (#92): the sighting store on temporary SQLite and artifact folders.

Controlled stage folders (``memory_support``) stand in for real detector, depth and SLAM
runs; the real-data runs are in docs/evidence/m2-obs02.md.
"""

import json
import math
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from argus_backend import cli
from argus_backend.features.runs.models import ClockKind, RunEvent
from argus_backend.features.runs.repository import add_run
from argus_backend.features.spatial_memory import ingest as ingest_module
from argus_backend.features.spatial_memory.annotations import (
    AnnotationRefused,
    add_crop_capture,
    append_annotation,
)
from argus_backend.features.spatial_memory.artifacts import ArtifactMismatch
from argus_backend.features.spatial_memory.ingest import IngestInputs, ingest
from argus_backend.features.spatial_memory.models import (
    MemoryAlignment,
    MemoryRevision,
    ObservationEstimateRecord,
    ObservationRecord,
)
from argus_backend.features.spatial_memory.queries import (
    list_observations,
    show_observation,
    verify,
)
from argus_backend.features.spatial_memory.sources import SourceError
from argus_backend.infrastructure.database import Database
from argus_contracts.observations import Observation, ObservationEstimate, SemanticAnnotation
from argus_executor.observations import LOCAL_POSITION_LOG, LocalPositionLog
from memory_support import DOWN, NEW_SESSION, SESSION, StageRuns, aligned, sha
from sqlalchemy import func, select, text
from sqlalchemy.exc import DatabaseError

S = 1_000_000_000
SRC = Path(ingest_module.__file__).parent


@pytest.fixture
def database(migrated_url):
    db = Database(migrated_url)
    with db.unit_of_work() as session:
        add_run(
            session,
            run_id=uuid.uuid4(),
            clock_kind=ClockKind.SIMULATION,
            created_at=datetime.now(UTC),
            label="obs02",
        )
    yield db
    db.dispose()


@pytest.fixture
def data_dir(tmp_path):
    path = tmp_path / "data"
    path.mkdir()
    return path


def flight(tmp_path: Path, alignment=True) -> StageRuns:
    """A short flight: start, tracking, a rebase, a loss, a reset, and eight candidates.

    | t (s) | what the estimator says      | detector region            | expected       |
    | 10    | pose (b0)                    | centre, d = 8              | (3, 1, 1)      |
    | 11    | pose (b1, after a rebase)    | u = 352, v = 208, d = 8    | (2, 2, 1)      |
    | 12    | pose                         | depth: no valid disparity  | depth          |
    | 12    |                              | missing stereo pair        | depth          |
    | 13    | nothing: tracking lost       | centre, d = 8              | tracking_lost  |
    | 14    | pose in a reset session      | centre, d = 8              | session_reset  |
    | 15    | tracking, but no pose sample | centre, d = 8              | pose_not_yet   |
    | 16    | pose, region with no depth   | depth record missing       | depth          |
    """

    runs = StageRuns(tmp_path / "stages")
    # PX4 local position: on the pad until 5 s, airborne (5 m) from 6 s to 30 s, landed from 31 s.
    runs.references([(t * S, 0.0 if t <= 5 or t >= 31 else 5.0) for t in range(1, 36)])
    b1 = "uav_1/est_a/map_s0_b1"
    runs.event(9 * S, "status", "tracking")
    runs.pose(10 * S, 100, (1.0, 2.0, 10.0), DOWN)
    # A pure rebase at 10.5 s: b1 = b0 shifted 3 m east (T_b0_b1 translation (3, 0, 0)).
    runs.event(
        10 * S + S // 2,
        "rebase",
        "tracking",
        rebase={
            "parent_frame": "uav_1/est_a/map_s0_b0",
            "child_frame": b1,
            "translation_m": {"x": 3.0, "y": 0.0, "z": 0.0},
            "rotation_xyzw": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
        },
    )
    runs.pose(11 * S, 101, (-2.0, 2.0, 10.0), DOWN, frame=b1)  # = (1, 2, 10) in b0
    runs.pose(12 * S, 102, (1.0, 2.0, 10.0), DOWN)
    runs.event(12 * S + S // 2, "status", "lost")
    runs.event(13 * S + S // 2, "reset", "initializing", session=NEW_SESSION, previous=SESSION)
    runs.pose(14 * S, 0, (0.0, 0.0, 0.0), DOWN, session=NEW_SESSION, frame="uav_1/est_a/map_s1_b0")
    runs.event(14 * S + S // 2, "merge", "tracking", session=SESSION, previous=NEW_SESSION)
    runs.pose(16 * S, 106, (1.0, 2.0, 10.0), DOWN)
    runs.batch(
        17 * S,
        1,
        [
            {
                "capture_sequence": 100,
                "capture_time_ns": 10 * S,
                "pose": {
                    "parent_frame": "uav_1/est_a/map_s0_b0",
                    "child_frame": "uav_1/left_camera_optical",
                    "translation_m": {"x": 1.0, "y": 2.0, "z": 10.0},
                    "rotation_xyzw": {"x": 1.0, "y": 0.0, "z": 0.0, "w": 0.0},
                },
                "origin": "native",
                "anchor_sequence": None,
                "reconstruction_rule": None,
            }
        ],
    )
    centre = {"box": (300.0, 220.0, 40.0, 40.0), "confidence": 0.8}
    runs.capture(10 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
    runs.capture(
        11 * S,
        [
            {
                "box": (330.0, 190.0, 40.0, 40.0),
                "confidence": 0.7,
                "depth": ("resolved", 352, 208, 8.0),
            },
            {"box": (0.0, 0.0, 10.0, 10.0), "confidence": 0.05, "candidate": False},
        ],
    )
    runs.capture(
        12 * S,
        [
            centre | {"depth": ("unresolved", "no_valid_disparity")},
            {"box": (100.0, 100.0, 20.0, 20.0), "confidence": 0.3, "depth": ("missing_pair",)},
        ],
    )
    runs.capture(13 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
    runs.capture(14 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
    runs.capture(15 * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
    runs.capture(16 * S, [centre | {"depth": None}])
    runs.capture(17 * S, [], status="skipped")
    runs.write(aligned(math.pi / 2, (5.0, 0.0, 1.0), 9 * S + S // 2) if alignment else None)
    return runs


def inputs(runs: StageRuns) -> IngestInputs:
    return IngestInputs(runs.det, runs.dpt, runs.slam)


def by_time(database) -> dict[int, list[dict]]:
    with database.unit_of_work() as session:
        run_id = session.scalar(select(ObservationRecord.run_id))
        rows = list_observations(session, run_id)
    out: dict[int, list[dict]] = {}
    for row in rows:
        out.setdefault(row["capture_time_ns"] // S, []).append(row)
    return out


def test_every_candidate_is_recorded_with_its_estimate(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    result = ingest(database, data_dir, inputs(runs))

    assert result.observations_added == len(runs.candidates) == 8  # not the 0.05 region
    assert result.memory_revision == 1
    assert result.resolved == 2
    assert result.unresolved == {
        "depth_unavailable": 3,
        "tracking_lost": 1,
        "session_reset": 1,
        "pose_not_yet_available": 1,
    }
    rows = by_time(database)
    assert rows[10][0]["position_enu"] == pytest.approx([3.0, 1.0, 1.0])
    assert rows[11][0]["position_enu"] == pytest.approx([2.0, 2.0, 1.0])  # through the rebase
    assert rows[13][0]["unresolved_reason"] == "tracking_lost"
    assert rows[14][0]["unresolved_reason"] == "session_reset"
    assert rows[15][0]["unresolved_reason"] == "pose_not_yet_available"
    assert {r["unresolved_reason"] for r in rows[12]} == {"depth_unavailable"}


def test_only_airborne_candidates_become_sightings(tmp_path, database, data_dir):
    # The UAV's shadow on the pad before takeoff (3 s) and after landing (33 s) is detected,
    # but the owner's rule records only airborne captures, decided from PX4's local position.
    runs = flight(tmp_path)
    pad = {
        "box": (300.0, 220.0, 40.0, 40.0),
        "confidence": 0.4,
        "depth": ("unresolved", "no_valid_disparity"),
    }
    runs.capture(3 * S, [pad])
    runs.capture(33 * S, [pad, pad])
    runs.write(aligned(math.pi / 2, (5.0, 0.0, 1.0), 9 * S + S // 2))
    result = ingest(database, data_dir, inputs(runs))
    assert result.observations_added == 8  # the flight's airborne candidates only
    assert result.excluded == {"before_takeoff": 1, "after_landing": 2}
    with database.unit_of_work() as session:
        times = set(session.scalars(select(ObservationRecord.capture_time_ns)))
        gate = json.loads(session.scalar(select(MemoryRevision.inputs_json)))["airborne_window"]
    assert not times & {3 * S, 33 * S}
    assert (gate["status"], gate["start_ns"], gate["end_ns"]) == ("window", 6 * S, 30 * S)
    assert gate["excluded"] == {"before_takeoff": 1, "after_landing": 2}
    assert {e["capture_time_ns"] for e in gate["excluded_candidates"]} == {3 * S, 33 * S}
    assert gate["source"].startswith("px4/vehicle_local_position")
    again = ingest(database, data_dir, inputs(runs))  # still excluded, never recorded
    assert (again.observations_added, again.already_recorded) == (0, 8)
    assert again.excluded == {"before_takeoff": 1, "after_landing": 2}


def test_without_px4_references_the_gate_refuses_unless_turned_off(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    (runs.slam / "init-references.jsonl").unlink()
    with pytest.raises(SourceError, match="no-airborne-gate"):
        ingest(database, data_dir, inputs(runs))
    result = ingest(
        database, data_dir, IngestInputs(runs.det, runs.dpt, runs.slam, airborne_gate=False)
    )
    assert result.observations_added == 8 and not result.excluded
    with database.unit_of_work() as session:
        gate = json.loads(session.scalar(select(MemoryRevision.inputs_json)))["airborne_window"]
    assert gate["status"] == "not_applied"


def test_a_flight_that_never_left_the_pad_records_no_sightings(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    runs.references([(t * S, 0.1) for t in range(1, 36)])
    result = ingest(database, data_dir, inputs(runs))
    assert result.observations_added == 0 and result.excluded == {"never_airborne": 8}


def test_each_estimate_traces_to_image_depth_calibration_pose_and_alignment(
    tmp_path, database, data_dir
):
    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    with database.unit_of_work() as session:
        row = session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == 11 * S)
        ).one()
        trace = show_observation(session, row.observation_id)

    observation = Observation.model_validate(trace["observation"])
    assert observation.capture_pose.capture_sequence == 101
    assert str(observation.capture_pose.map_session_id) == SESSION
    assert observation.calibration_sha256 == runs.calibration_sha
    assert observation.detection.confidence == 0.7
    assert observation.depth.depth_m == pytest.approx(10.0)
    assert trace["artifacts"]["left_image"]["sha256"] == sha(f"left {11 * S}".encode())
    assert trace["artifacts"]["right_image"]["sha256"] == sha(f"right {11 * S}".encode())
    assert trace["artifacts"]["disparity"]["sha256"] == sha(f"disp {11 * S}".encode())
    assert trace["artifacts"]["calibration"]["sha256"] == runs.calibration_sha
    assert trace["evidence"]["depth"]["sample"]["candidate"] == {
        "u_px": 352,
        "v_px": 208,
        "disparity_px": 8.0,
    }
    assert trace["capture_pose"]["pose"]["parent_frame"] == "uav_1/est_a/map_s0_b1"
    (estimate,) = trace["estimates"]
    contract = ObservationEstimate.model_validate(estimate["estimate"])
    assert contract.pose_revision == 0 and contract.alignment_revision == 1
    assert contract.capture_pose == observation.capture_pose
    assert estimate["provenance"]["camera_point_m"] == pytest.approx([1.0, -1.0, 10.0])
    assert estimate["alignment"]["reference_source"] == "px4/vehicle_local_position"
    assert len(estimate["rebase_links"]) == 1
    assert estimate["rebase_links"][0]["rebase"]["child_frame"] == "uav_1/est_a/map_s0_b1"
    assert contract.availability_time_ns == 11 * S + 20_000_000  # the pose's availability


def test_anchor_and_session_references_are_retained(tmp_path, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    with database.unit_of_work() as session:
        row = session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == 10 * S)
        ).one()
        evidence = show_observation(session, row.observation_id)["evidence"]
    (anchor,) = evidence["capture_pose_anchors"]
    assert anchor["origin"] == "native" and anchor["anchor_sequence"] == 100
    assert anchor["available_time_ns"] == 17 * S


def test_missing_pair_and_missing_depth_record_keep_the_sighting(tmp_path, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    with database.unit_of_work() as session:
        rows = {
            (r.capture_time_ns, r.right_artifact_id is None): Observation.model_validate_json(
                r.observation_json
            )
            for r in session.scalars(select(ObservationRecord))
        }
    pair_missing = rows[(12 * S, True)]
    assert pair_missing.right_image is None and pair_missing.depth.depth_m is None
    no_record = rows[(16 * S, True)]
    assert no_record.depth.depth_m is None
    assert no_record.capture_pose is not None  # the pose existed; only depth is missing


def test_no_alignment_keeps_everything_unresolved(tmp_path, database, data_dir):
    result = ingest(database, data_dir, inputs(flight(tmp_path, alignment=False)))
    assert result.resolved == 0
    assert result.unresolved["alignment_missing"] == 2  # the two that would have resolved
    assert result.unresolved["session_reset"] == 1  # still named, though nothing is aligned


def test_restart_reads_back_the_same_records_and_files(tmp_path, migrated_url, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    with database.unit_of_work() as session:
        run_id = session.scalar(select(ObservationRecord.run_id))
        before = {
            o["observation_id"]: show_observation(session, uuid.UUID(o["observation_id"]))
            for o in list_observations(session, run_id)
        }
    database.dispose()

    restarted = Database(migrated_url)
    try:
        with restarted.unit_of_work() as session:
            report = verify(session, data_dir, run_id)
            after = {k: show_observation(session, uuid.UUID(k)) for k in before}
    finally:
        restarted.dispose()
    assert report["consistent"], report["problems"]
    assert report["observations"] == report["estimates"] == 8
    assert report["orphan_files"] == []
    assert after == before


def test_reading_the_same_folders_again_adds_nothing(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    again = ingest(database, data_dir, inputs(runs))
    assert again.observations_added == 0 and again.already_recorded == 8
    assert again.memory_revision is None
    with database.unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(ObservationRecord)) == 8
        assert session.scalar(select(func.count()).select_from(MemoryRevision)) == 1


def test_a_later_capture_publishes_the_next_memory_revision(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    runs.pose(18 * S, 108, (1.0, 2.0, 10.0), DOWN)
    runs.capture(
        18 * S,
        [
            {
                "box": (300.0, 220.0, 40.0, 40.0),
                "confidence": 0.9,
                "depth": ("resolved", 320, 240, 8.0),
            }
        ],
    )
    runs.write(aligned(math.pi / 2, (5.0, 0.0, 1.0), 9 * S + S // 2))
    result = ingest(database, data_dir, inputs(runs))
    assert (result.observations_added, result.memory_revision, result.resolved) == (1, 2, 1)


def test_a_refitted_alignment_is_a_new_version_that_never_changes_earlier_estimates(
    tmp_path, database, data_dir
):
    # #91/#99: a revision batch corrected the startup window, so the alignment was re-fitted
    # (version 2, yaw 0 instead of 90°, frozen at 17.5 s, caused by pose revision 1).
    runs = flight(tmp_path)
    # The adapters' format (argus_slam.common.alignment.AlignmentVersions): alignments.jsonl,
    # one version per line; a re-fit names its cause, revision, batch and availability and may
    # leave out the session/frame/reference it shares with the first fit.
    header = {"schema": "argus-slam-alignment/v1"}
    v1 = (
        header
        | aligned(math.pi / 2, (5.0, 0.0, 1.0), 9 * S + S // 2)
        | {"sequence": 0, "alignment_version": 1, "cause": "startup window"}
    )
    (runs.slam / "alignments.jsonl").write_text(json.dumps(v1) + "\n")
    (runs.slam / "alignment.json").write_text(json.dumps(v1))
    ingest(database, data_dir, inputs(runs))
    with database.unit_of_work() as session:
        run_id = session.scalar(select(ObservationRecord.run_id))
        before = {
            o["observation_id"]: show_observation(session, uuid.UUID(o["observation_id"]))
            for o in list_observations(session, run_id)
        }
    v2 = header | {
        "sequence": 1,
        "status": "aligned",
        "frozen": True,
        "scale_fitted": False,
        "alignment_version": 2,
        "cause": "revision",
        "revision": 1,
        "batch_id": "b0c1d2e3-0000-4000-8000-000000000001",
        "available_ns": 17 * S + S // 2,
        "yaw_rad": 0.0,
        "translation_m": [5.0, 0.0, 1.0],
        "position_residual_rms_m": 0.05,
    }
    (runs.slam / "alignments.jsonl").write_text(json.dumps(v1) + "\n" + json.dumps(v2) + "\n")
    (runs.slam / "alignment.json").write_text(json.dumps(v2))  # the latest version
    runs.pose(18 * S, 108, (1.0, 2.0, 10.0), DOWN)
    runs.capture(
        18 * S,
        [
            {
                "box": (300.0, 220.0, 40.0, 40.0),
                "confidence": 0.9,
                "depth": ("resolved", 320, 240, 8.0),
            }
        ],
    )
    runs.write(None)  # keeps both alignment files
    result = ingest(database, data_dir, inputs(runs))
    assert (result.observations_added, result.memory_revision) == (1, 2)

    with database.unit_of_work() as session:
        after = {k: show_observation(session, uuid.UUID(k)) for k in before}
        new = session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == 18 * S)
        ).one()
        (estimate,) = show_observation(session, new.observation_id)["estimates"]
        versions = session.scalars(
            select(MemoryAlignment.revision).order_by(MemoryAlignment.revision)
        ).all()
    assert after == before  # earlier estimates keep version 1 and their positions
    assert {
        e["estimate"]["alignment_revision"] for t in after.values() for e in t["estimates"]
    } <= {1, None}
    assert versions == [1, 2]
    contract = ObservationEstimate.model_validate(estimate["estimate"])
    assert contract.alignment_revision == 2
    assert estimate["provenance"]["alignment"]["version"] == 2
    assert estimate["provenance"]["alignment"]["caused_by_revision"] == 1
    assert estimate["provenance"]["alignment"]["caused_by_batch_id"] == v2["batch_id"]
    assert estimate["alignment"]["revision"] == 1  # the stored version record, as read
    assert estimate["alignment"]["inherited_from_previous_version"] == [
        "map_session_id",
        "map_frame",
        "reference_source",
    ]
    # yaw 0: map (1, 2, 0) + (5, 0, 1)
    assert contract.position.east_m == pytest.approx(6.0)
    assert contract.position.north_m == pytest.approx(2.0)
    assert contract.position.up_m == pytest.approx(1.0)


def test_a_recorded_alignment_version_is_never_replaced(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    ingest(database, data_dir, inputs(runs))
    runs.capture(18 * S, [{"box": (300.0, 220.0, 40.0, 40.0), "confidence": 0.9}])
    runs.write(aligned(0.3, (5.0, 0.0, 1.0), 9 * S + S // 2))  # version 1, other content
    with pytest.raises(SourceError, match="never replaced"):
        ingest(database, data_dir, inputs(runs))


def test_alignment_versions_must_be_ordered_and_agree_with_the_latest(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    v1 = aligned(0.0, (0.0, 0.0, 0.0), 20 * S) | {"alignment_version": 1}
    v2 = {
        "status": "aligned",
        "frozen": True,
        "alignment_version": 2,
        "cause": "revision",
        "revision": 3,
        "batch_id": "x",
        "available_ns": 10 * S,
        "yaw_rad": 0.0,
        "translation_m": [0.0, 0.0, 0.0],
    }
    lines = runs.slam / "alignments.jsonl"
    lines.write_text(json.dumps(v1) + "\n" + json.dumps(v2) + "\n")
    (runs.slam / "alignment.json").write_text(json.dumps(v2))
    with pytest.raises(SourceError, match="available before an earlier"):
        ingest(database, data_dir, inputs(runs))
    lines.write_text(json.dumps(v2) + "\n")
    with pytest.raises(SourceError, match="1..n in order"):
        ingest(database, data_dir, inputs(runs))
    lines.write_text(json.dumps(v1) + "\n")
    with pytest.raises(SourceError, match="not the latest version"):
        ingest(database, data_dir, inputs(runs))
    lines.unlink()
    with pytest.raises(SourceError, match="alignments.jsonl is missing"):
        ingest(database, data_dir, inputs(runs))


def test_the_adapters_unnumbered_missing_alignment_is_version_1(tmp_path, database, data_dir):
    # As the adapter writes it when the estimator never initialized (no alignment_version).
    runs = flight(tmp_path, alignment=False)
    missing = {
        "schema": "argus-slam-alignment/v1",
        "sequence": 0,
        "status": "alignment_missing",
        "reason": "estimator never initialized",
        "frozen_at_ns": 20 * S,
    }
    (runs.slam / "alignments.jsonl").write_text(json.dumps(missing) + "\n")
    (runs.slam / "alignment.json").write_text(json.dumps(missing))
    result = ingest(database, data_dir, inputs(runs))
    assert result.resolved == 0 and result.unresolved["alignment_missing"] == 2
    with database.unit_of_work() as session:
        row = session.scalars(select(MemoryAlignment)).one()
    assert (row.revision, row.status, row.reason) == (
        1,
        "alignment_missing",
        "estimator never initialized",
    )
    (runs.slam / "alignments.jsonl").write_text(json.dumps(missing | {"schema": "other/v9"}) + "\n")
    with pytest.raises(SourceError, match="unknown alignment schema"):
        ingest(database, data_dir, inputs(runs))


def test_a_legacy_single_alignment_file_is_version_1(tmp_path, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))  # alignment.json, no version field
    with database.unit_of_work() as session:
        assert session.scalars(select(MemoryAlignment.revision)).all() == [1]
        estimates = [
            ObservationEstimate.model_validate_json(e.estimate_json)
            for e in session.scalars(select(ObservationEstimateRecord))
        ]
    assert {e.alignment_revision for e in estimates if e.status == "resolved"} == {1}


def test_evidence_and_estimates_are_immutable_in_the_database(tmp_path, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    for statement in (
        "UPDATE observations SET uav_id = 'uav-2'",
        "DELETE FROM observations",
        "UPDATE observation_estimates SET east_m = 0",
        "DELETE FROM observation_estimates",
        "UPDATE memory_capture_poses SET tracking = 'lost'",
        "UPDATE memory_alignments SET status = 'aligned'",
    ):
        with pytest.raises(DatabaseError, match="immutable"):
            with database.unit_of_work() as session:
                session.execute(text(statement))


def test_verify_reports_a_changed_or_missing_artifact(tmp_path, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    with database.unit_of_work() as session:
        row = session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == 10 * S)
        ).one()
        trace = show_observation(session, row.observation_id)
        run_id = row.run_id
    (data_dir / trace["artifacts"]["left_image"]["path"]).write_bytes(b"tampered")
    (data_dir / trace["artifacts"]["disparity"]["path"]).unlink()
    with database.unit_of_work() as session:
        report = verify(session, data_dir, run_id)
    assert not report["consistent"]
    assert any("size" in p or "content" in p for p in report["problems"])
    assert any("missing" in p for p in report["problems"])


def test_an_interrupted_ingest_leaves_only_unreferenced_files(
    tmp_path, database, data_dir, monkeypatch
):
    runs = flight(tmp_path)

    def crash(*args, **kwargs):
        raise RuntimeError("power cut")

    monkeypatch.setattr(ingest_module, "record_event", crash)
    with pytest.raises(RuntimeError):
        ingest(database, data_dir, inputs(runs))
    monkeypatch.undo()
    with database.unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(ObservationRecord)) == 0
        run_id = session.scalar(select(MemoryRevision.run_id)) or session.scalar(
            text("SELECT run_id FROM runs")
        )
        report = verify(session, data_dir, uuid.UUID(str(run_id)))
    assert report["consistent"] and report["orphan_files"]  # copied files, no references

    ingest(database, data_dir, inputs(runs))
    with database.unit_of_work() as session:
        report = verify(session, data_dir, uuid.UUID(str(run_id)))
    assert report["consistent"] and report["orphan_files"] == []


def test_a_source_file_that_changed_since_its_stage_recorded_it_is_refused(
    tmp_path, database, data_dir
):
    runs = flight(tmp_path)
    (runs.det / "frames" / f"{10 * S}.png").write_bytes(b"swapped image")
    with pytest.raises(ArtifactMismatch):
        ingest(database, data_dir, inputs(runs))


def test_evaluator_truth_is_never_an_online_input(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    truth = tmp_path / "evaluation" / "scenes"
    shutil.copytree(runs.slam, truth)
    with pytest.raises(SourceError, match="evaluator-only"):
        ingest(database, data_dir, IngestInputs(runs.det, runs.dpt, truth))
    alignment = json.loads((runs.slam / "alignment.json").read_text())
    alignment["reference_source"] = "gazebo/model/x500_0/pose"
    (runs.slam / "alignment.json").write_text(json.dumps(alignment))
    with pytest.raises(SourceError, match="sensor-derived"):
        ingest(database, data_dir, inputs(runs))


def test_spatial_memory_code_reads_no_evaluation_or_simulator_truth():
    for path in SRC.glob("*.py"):
        code = path.read_text()
        for forbidden in ("experiments", "import argus_slam", "/world/", "/model/", "gazebo"):
            assert forbidden not in code, f"{path.name} mentions {forbidden}"


def test_a_calibration_other_than_the_depth_stages_is_refused(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    other = tmp_path / "calibration.json"
    data = json.loads(
        Path(json.loads((runs.dpt / "run.json").read_text())["calibration_path"]).read_text()
    )
    data["baseline_m"] = data["baseline_m"]  # same content, different bytes
    other.write_text(json.dumps(data))
    with pytest.raises(SourceError, match="judged under calibration"):
        ingest(database, data_dir, IngestInputs(runs.det, runs.dpt, runs.slam, other))


# -- semantic annotations (ADR 0020) ----------------------------------------------------------


def annotation(capture_id, capture_time_ns, status, annotation_id=None, **extra):
    requested = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    fields = {
        "annotation_id": str(annotation_id or uuid.uuid4()),
        "capture_id": str(capture_id),
        "capture_time_ns": capture_time_ns,
        "status": status,
        "model": "controlled-annotator",
        "model_revision": "fixture-1",
        "precision": "fp32",
        "prompt_sha256": sha(b"prompt"),
        "requested_at": requested.isoformat(),
    }
    if status != "pending":
        fields["finished_at"] = (requested + timedelta(seconds=4)).isoformat()
    return SemanticAnnotation.model_validate(fields | extra)


def test_a_late_annotation_is_appended_to_its_capture_without_touching_evidence(
    tmp_path, migrated_url, database, data_dir
):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    with database.unit_of_work() as session:
        row = session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == 10 * S)
        ).one()
        observation_id, run_id = row.observation_id, row.run_id
        before = show_observation(session, observation_id)
        capture = add_crop_capture(session, data_dir, observation_id)
    assert before["annotations"] == []  # stored before any inference

    first = annotation(capture.capture_id, 10 * S, "pending")
    with database.unit_of_work() as session:
        assert append_annotation(session, first) == 0
    done = annotation(
        capture.capture_id,
        10 * S,
        "completed",
        first.annotation_id,
        raw_output="one person on a roof, waving",
        structured={"people": 1},
    )
    with database.unit_of_work() as session:
        assert append_annotation(session, done) == 1
    database.dispose()

    restarted = Database(migrated_url)
    try:
        with restarted.unit_of_work() as session:
            after = show_observation(session, observation_id)
            assert verify(session, data_dir, run_id)["consistent"]
            events = [
                e.event_type for e in session.scalars(select(RunEvent).order_by(RunEvent.sequence))
            ]
            with pytest.raises(AnnotationRefused, match="already final"):
                append_annotation(
                    session,
                    annotation(
                        capture.capture_id,
                        10 * S,
                        "failed",
                        first.annotation_id,
                        reason="late duplicate",
                    ),
                )
    finally:
        restarted.dispose()
    assert [a["status"] for a in after["annotations"]] == ["pending", "completed"]
    assert after["annotations"][1]["raw_output"] == "one person on a roof, waving"
    for key in ("observation", "evidence", "artifacts", "capture_pose", "estimates"):
        assert after[key] == before[key], key
    assert events.index("ObservationRecorded") < events.index("SemanticAnnotationAppended")


def test_an_annotation_must_belong_to_its_capture_and_start_pending(tmp_path, database, data_dir):
    ingest(database, data_dir, inputs(flight(tmp_path)))
    with database.unit_of_work() as session:
        row = session.scalars(
            select(ObservationRecord).where(ObservationRecord.capture_time_ns == 10 * S)
        ).one()
        capture = add_crop_capture(session, data_dir, row.observation_id)
    with pytest.raises(AnnotationRefused, match="own sighting's capture time"):
        with database.unit_of_work() as session:
            append_annotation(session, annotation(capture.capture_id, 11 * S, "pending"))
    first = annotation(capture.capture_id, 10 * S, "pending")
    with database.unit_of_work() as session:
        append_annotation(session, first)
    with pytest.raises(AnnotationRefused, match="pending once"):
        with database.unit_of_work() as session:
            append_annotation(
                session, annotation(capture.capture_id, 10 * S, "pending", first.annotation_id)
            )
    with database.unit_of_work() as session:
        estimates = session.scalar(select(func.count()).select_from(ObservationEstimateRecord))
    assert estimates == 8  # annotations never add or move estimates


# --- no position source (no SLAM, #190) ----------------------------------------------------------


def executor_log(tmp_path: Path, runs: StageRuns) -> Path:
    """The executor's own PX4 local-position log of the same flight (the gate's source)."""

    log = LocalPositionLog(tmp_path / "stack" / "executor" / LOCAL_POSITION_LOG)
    for line in (runs.slam / "init-references.jsonl").read_text().splitlines():
        row = json.loads(line)
        log.write(row["timestamp_us"], 0.0, 0.0, row["z"], 0.0, True, True)
    log.close()
    return log.path


def test_without_slam_every_airborne_sighting_is_recorded_unplaced(tmp_path, database, data_dir):
    runs = flight(tmp_path)
    pad = {
        "box": (300.0, 220.0, 40.0, 40.0),
        "confidence": 0.4,
        "depth": ("resolved", 320, 240, 8.0),
    }
    runs.capture(3 * S, [pad])
    runs.capture(33 * S, [pad])
    runs.write(None)
    log = executor_log(tmp_path, runs)
    result = ingest(database, data_dir, IngestInputs(runs.det, runs.dpt, local_position=log))
    assert result.observations_added == 8 and result.resolved == 0
    assert result.unresolved == {"no_position_source": 8}  # no position is invented
    assert result.excluded == {"before_takeoff": 1, "after_landing": 1}
    rows = by_time(database)
    assert {r["position_enu"] is None for rs in rows.values() for r in rs} == {True}
    assert rows[10][0]["all_reasons"] == ["no_position_source"]  # its depth is known
    assert {tuple(r["all_reasons"]) for r in rows[12]} == {
        ("no_position_source", "depth_unavailable")
    }
    with database.unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(MemoryAlignment)) == 0
        assert {r.capture_pose_id for r in session.scalars(select(ObservationRecord))} == {None}
        inputs_json = json.loads(session.scalar(select(MemoryRevision.inputs_json)))
        estimates = list(session.scalars(select(ObservationEstimateRecord)))
    assert inputs_json["slam_run"] is None and inputs_json["position_source"] == "none"
    gate = inputs_json["airborne_window"]
    assert (gate["status"], gate["start_ns"], gate["end_ns"]) == ("window", 6 * S, 30 * S)
    assert gate["source"] == f"px4/vehicle_local_position via {LOCAL_POSITION_LOG}"
    for row in estimates:
        estimate = ObservationEstimate.model_validate_json(row.estimate_json)
        assert estimate.capture_pose is None and estimate.position is None
        assert json.loads(row.provenance_json)["estimator"] is None
    again = ingest(database, data_dir, IngestInputs(runs.det, runs.dpt, local_position=log))
    assert (again.observations_added, again.already_recorded) == (0, 8)
    with database.unit_of_work() as session:
        report = verify(session, data_dir, session.scalar(select(ObservationRecord.run_id)))
    assert report["consistent"], report["problems"]


def test_without_slam_the_gate_needs_the_executors_log_unless_turned_off(
    tmp_path, database, data_dir
):
    runs = flight(tmp_path)
    with pytest.raises(SourceError, match="--local-position"):
        ingest(database, data_dir, IngestInputs(runs.det, runs.dpt))
    empty = tmp_path / "empty" / LOCAL_POSITION_LOG
    empty.parent.mkdir()
    empty.write_text("")
    with pytest.raises(SourceError, match="no-airborne-gate"):
        ingest(database, data_dir, IngestInputs(runs.det, runs.dpt, local_position=empty))
    result = ingest(database, data_dir, IngestInputs(runs.det, runs.dpt, airborne_gate=False))
    assert result.unresolved == {"no_position_source": 8}


def test_the_cli_ingests_without_slam(
    tmp_path, migrated_url, database, data_dir, monkeypatch, capsys
):
    runs = flight(tmp_path)
    log = executor_log(tmp_path, runs)
    monkeypatch.setenv("ARGUS_DATABASE_URL", migrated_url)
    monkeypatch.setenv("ARGUS_DATA_DIR", str(data_dir))
    argv = ["observations", "ingest", "--detections", str(runs.det), "--depth", str(runs.dpt)]
    assert cli.main([*argv, "--local-position", str(log.parent)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["observations_added"] == 8
    assert summary["unresolved"] == {"no_position_source": 8}
