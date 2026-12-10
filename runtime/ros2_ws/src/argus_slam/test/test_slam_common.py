"""argus_slam.common (#99, shared with #91): records, run log, reconstruction, alignment."""

import json
import math
import uuid

import pytest
from argus_slam.common import alignment as al
from argus_slam.common import records as rec
from argus_slam.common import runlog
from argus_slam.common.admission import admission
from argus_slam.common.geometry import Pose, pose_error, q_from_yaw, q_yaw
from argus_slam.common.reconstruct import (
    RULE,
    Anchor,
    Capture,
    reconstruct,
    validate_leave_one_out,
)
from slam_fixtures import RUN_ID, validate


def _factory() -> rec.RecordFactory:
    return rec.RecordFactory(RUN_ID, "uav-1", "test-estimator-a")


def test_geometry_round_trip():
    a = Pose.of((1.0, -2.0, 3.0), (0.1, 0.2, 0.3, 0.9))
    b = Pose.of((0.5, 0.0, -1.0), q_from_yaw(1.2))
    dt, dr = pose_error(a.compose(b).compose(b.inverse()), a)
    assert dt < 1e-12 and dr < 1e-7
    assert math.isclose(q_yaw(q_from_yaw(-2.5)), -2.5)


def test_every_record_builder_matches_its_contract():
    f = _factory()
    sid = str(uuid.uuid4())
    p = Pose.of((1.0, 2.0, 3.0), (0, 0, 0, 1))
    out = [
        (
            rec.ESTIMATOR_DECLARATION,
            f.declaration(
                10,
                pipeline="x",
                upstream_ref="r",
                config_sha256="sha256:" + "0" * 64,
                wrapper_sha256="sha256:" + "1" * 64,
                historical_corrections="native",
                keyframes="native",
                loop_closure="native",
                covariance="unavailable",
                correction_batches="both",
            ),
        ),
        (
            rec.POSE_SAMPLE,
            f.pose_sample(
                20,
                session_id=sid,
                capture_sequence=0,
                capture_time_ns=15,
                pose=p,
                child_frame="uav_1/stereo_imu",
                tracking="tracking",
                pose_revision=0,
            ),
        ),
        (
            rec.POSE_REVISION_BATCH,
            f.revision_batch(
                30,
                session_id=sid,
                revision=1,
                kind="complete",
                cause="loop_closure",
                corrected=[
                    f.corrected_pose(
                        capture_sequence=0,
                        capture_time_ns=15,
                        pose=p,
                        child_frame="uav_1/stereo_imu",
                    ),
                    f.corrected_pose(
                        capture_sequence=1,
                        capture_time_ns=16,
                        pose=p,
                        child_frame="uav_1/stereo_imu",
                        anchor_sequence=0,
                        reconstruction_rule=RULE,
                    ),
                ],
            ),
        ),
        (
            rec.SESSION_EVENT,
            f.session_event(
                40,
                session_id=str(uuid.uuid4()),
                kind="reset",
                tracking="lost",
                previous_session_id=sid,
                native_reason="x",
            ),
        ),
        (
            rec.ESTIMATOR_MEASUREMENT,
            f.measurement(
                50,
                session_id=sid,
                processing_ms=1.0,
                queue_depth=0,
                dropped_inputs=0,
                late_inputs=0,
                method="test",
            ),
        ),
    ]
    models = validate(out)
    assert models[1].covariance == "unavailable"
    assert models[2].corrected[1].origin == "reconstructed"
    assert models[1].pose.parent_frame == "uav_1/test_estimator_a/map"


def test_run_log_is_append_only_and_ordered(tmp_path):
    f = _factory()
    path = tmp_path / "run" / runlog.LOG_NAME
    sid = str(uuid.uuid4())
    with runlog.RunLog(path) as log:
        log.append(
            rec.SESSION_EVENT,
            f.session_event(1, session_id=sid, kind="status", tracking="initializing"),
        )
        with pytest.raises(ValueError):
            stale = f.session_event(2, session_id=sid, kind="status", tracking="tracking")
            stale["metadata"]["sequence"] = 0
            log.append(rec.SESSION_EVENT, stale)
    with runlog.RunLog(path) as log:  # reopening continues, never truncates
        log.append(
            rec.SESSION_EVENT,
            f.session_event(3, session_id=sid, kind="status", tracking="tracking"),
        )
    lines = list(runlog.read(path))
    assert [ln["sequence"] for ln in lines] == [0, 2]
    assert lines[0]["map_session_id"] == sid and lines[0]["schema"] == rec.SCHEMA
    path.write_text(path.read_text() + '{"torn":')
    with pytest.raises(ValueError, match="torn"):
        list(runlog.read(path))


def _chain(n: int, correction: Pose) -> tuple[list[Anchor], list[Capture], dict]:
    """Odometry along x; corrected = a nonuniform bend (yaw grows along the path)."""

    anchors, captures, truth = [], [], {}
    for i in range(n):
        t = i * 50_000_000
        odom = Pose.of((i * 0.5, 0.0, 10.0), q_from_yaw(0.0))
        bend = Pose.of(correction.t, q_from_yaw(0.002 * i))
        corrected = bend.compose(odom)
        captures.append(Capture(i, t, odom))
        truth[i] = corrected
        if i % 5 == 0:
            anchors.append(Anchor(i, t, corrected, odom))
    return anchors, captures, truth


def test_reconstruction_uses_anchor_relative_odometry():
    anchors, captures, truth = _chain(21, Pose.of((1.0, -2.0, 0.0), (0, 0, 0, 1)))
    out = {r.sequence: r for r in reconstruct(anchors, captures)}
    assert set(out) == {c.sequence for c in captures} - {a.sequence for a in anchors}
    assert out[7].anchor_sequence == 5  # latest anchor at or before the capture
    # The rule keeps the measured relative motion (not the anchor's pose)...
    assert pose_error(out[7].pose, anchors[1].corrected)[0] > 0.5
    # ...and differs from the bent truth only by the rotation accumulated since the anchor.
    assert pose_error(out[7].pose, truth[7])[0] < 0.05


def test_leave_one_out_validation_reports_errors_and_induced_location_error():
    anchors, _, _ = _chain(41, Pose.identity())
    camera = Pose.of((0.0, 0.0, 0.0), (-0.5, 0.5, -0.5, 0.5))  # FLU body → optical
    report = validate_leave_one_out(anchors, camera)
    assert report["pairs"] == len(anchors) - 1
    assert report["translation_m"]["max"] > 0
    assert (
        report["induced_location_error_m"]["40"]["max"]
        > report["induced_location_error_m"]["10"]["max"]
    )
    perfect = [Anchor(a.sequence, a.time_ns, a.odom, a.odom) for a in anchors]
    assert validate_leave_one_out(perfect, camera)["translation_m"]["max"] < 1e-9


def _refs(yaw: float, shift: tuple, climb_s: float = 12.0) -> tuple[list, list]:
    mission_from_map = Pose.of(shift, q_from_yaw(yaw))
    refs, ests = [], []
    for i in range(0, 400):
        t = i * 100_000_000
        z = min(20.0, max(0.0, (t / 1e9 - 2.0) * 20.0 / climb_s))
        body_map = Pose.of((0.01 * i, 0.0, z), q_from_yaw(0.3))
        body_mission = mission_from_map.compose(body_map)
        refs.append(al.Reference(t, body_mission.t, q_yaw(body_mission.q)))
        ests.append(al.EstimatorBodyPose(t, body_map))
    return refs, ests


def test_startup_alignment_recovers_yaw_and_translation_without_scale():
    refs, ests = _refs(0.7, (5.0, -3.0, 0.5))
    window = al.startup_window(1_000_000_000, refs)  # initialized on the ground
    assert window["status"] == "window" and window["end_ns"] == 12_400_000_000
    result = al.fit(window, ests, refs)
    assert result["status"] == "aligned" and result["frozen"] and not result["scale_fitted"]
    assert math.isclose(result["yaw_rad"], 0.7, abs_tol=1e-9)
    assert result["position_residual_rms_m"] < 1e-9
    mission = al.mission_pose(result, ests[-1].pose)
    assert math.dist(mission.t, refs[-1].position_enu) < 1e-9


def test_startup_window_is_ten_seconds_from_the_later_of_init_and_takeoff():
    """Owner decision of 2026-12-10 (#99, shared with #91)."""

    refs, _ = _refs(0.0, (0, 0, 0))  # climbs from 2.0 s: takeoff (0.5 m up) at the 2.4 s sample
    assert al.takeoff_time(refs) == 2_400_000_000
    window = al.startup_window(32_000_000_000, refs)  # 29.6 s after takeoff
    assert window["status"] == "window"
    assert (window["start_ns"], window["end_ns"]) == (32_000_000_000, 42_000_000_000)
    assert window["start_reason"] == "initialization"
    ground = al.startup_window(1_000_000_000, refs)  # initialized before takeoff
    assert (ground["start_ns"], ground["end_ns"]) == (2_400_000_000, 12_400_000_000)
    assert ground["start_reason"] == "takeoff"
    late = al.startup_window(32_500_000_000, refs)  # 30.1 s after takeoff
    assert late["status"] == "alignment_missing" and "30 s after takeoff" in late["reason"]
    assert al.startup_window(None, refs)["status"] == "alignment_missing"
    flat = [al.Reference(r.time_ns, (0.0, 0.0, 0.0), 0.0) for r in refs]
    assert al.startup_window(1_000_000_000, flat)["reason"] == "no takeoff in the references"
    assert al.mission_pose(late, Pose.identity()) is None


@pytest.mark.parametrize(
    "source",
    [
        "/world/argus_flood/state",
        "/model/x500/odometry",
        "groundtruth",
        "gazebo/spawn",
        "/uav_1/stereo/imu",
    ],
)
def test_alignment_refuses_truth_and_non_navigation_sources(source):
    with pytest.raises(al.RefusedSource):
        al.check_source(source)


def test_alignment_accepts_px4_sensor_navigation():
    al.check_source("/uav_1/replay/init_reference/px4/vehicle_local_position")
    al.check_source("px4/vehicle_attitude")


def test_admission_refuses_odometry_only_and_unproven_history():
    f = _factory()
    sid = str(uuid.uuid4())

    def declared(hist: str) -> dict:
        return {
            "record_type": rec.ESTIMATOR_DECLARATION,
            "record": f.declaration(
                0,
                pipeline="x",
                upstream_ref="r",
                config_sha256="sha256:" + "0" * 64,
                wrapper_sha256="sha256:" + "0" * 64,
                historical_corrections=hist,
                keyframes="native",
                loop_closure="unavailable",
                covariance="unavailable",
                correction_batches="none" if hist == "unavailable" else "complete",
            ),
        }

    odometry_only = admission([declared("unavailable")])
    assert not odometry_only["admitted"]
    assert "odometry_only" in odometry_only["reasons"][0]
    unproven = admission([declared("native")])
    assert not unproven["admitted"] and "not demonstrated" in unproven["reasons"][0]

    def sample(seq: int, x: float) -> dict:
        r = f.pose_sample(
            seq + 10,
            session_id=sid,
            capture_sequence=seq,
            capture_time_ns=seq,
            pose=Pose.of((x, 0, 0), (0, 0, 0, 1)),
            child_frame="uav_1/stereo_imu",
            tracking="tracking",
            pose_revision=0,
        )
        return {"record_type": rec.POSE_SAMPLE, "record": r}

    batch = f.revision_batch(
        100,
        session_id=sid,
        revision=1,
        kind="complete",
        cause="loop_closure",
        corrected=[
            f.corrected_pose(
                capture_sequence=i,
                capture_time_ns=i,
                pose=Pose.of((i + 0.1 * i, 0, 0), (0, 0, 0, 1)),
                child_frame="uav_1/stereo_imu",
            )
            for i in range(3)
        ],
    )
    lines = [
        declared("native"),
        *(sample(i, float(i)) for i in range(3)),
        {"record_type": rec.POSE_REVISION_BATCH, "record": batch},
    ]
    result = admission(lines)
    assert result["admitted"], result
    assert result["nonuniform_optimization_batches"] == 1
    json.dumps(result)


def test_alignment_is_refitted_when_a_revision_corrects_poses_inside_the_window():
    """Owner decision of 2026-12-10 (#99, shared with #91): same window, same references."""

    refs, ests = _refs(0.7, (5.0, -3.0, 0.5))
    window = al.startup_window(1_000_000_000, refs)
    # Before the correction the estimator's window poses read 3 m too high and are skewed.
    biased = [
        al.EstimatorBodyPose(
            e.time_ns, Pose.of((e.pose.t[0], e.pose.t[1], e.pose.t[2] + 3.0), e.pose.q)
        )
        for e in ests
    ]
    versions = al.AlignmentVersions(window, refs)
    first = versions.initial(biased)
    assert first["alignment_version"] == 1 and first["cause"] == "startup window"
    assert math.isclose(first["translation_m"][2], 0.5 - 3.0, abs_tol=1e-9)
    # A correction outside the window changes nothing.
    outside = {ests[-1].time_ns: ests[-1].pose}
    assert versions.on_correction(outside, revision=3, batch_id="b0", available_ns=40) is None
    # A correction of captures inside the window re-fits from the same window and references.
    inside = {
        e.time_ns: e.pose for e in ests if window["start_ns"] <= e.time_ns <= window["end_ns"]
    }
    second = versions.on_correction(inside, revision=4, batch_id="b1", available_ns=50)
    assert second["alignment_version"] == 2 and second["revision"] == 4
    assert second["batch_id"] == "b1" and second["available_ns"] == 50
    assert (second["start_ns"], second["end_ns"]) == (window["start_ns"], window["end_ns"])
    assert math.isclose(second["translation_m"][2], 0.5, abs_tol=1e-9)
    assert second["position_residual_rms_m"] < 1e-9 and not second["scale_fitted"]
    assert versions.latest is second and versions.versions[0] is first  # history is kept
    mission = al.mission_pose(second, ests[-1].pose)
    assert math.dist(mission.t, refs[-1].position_enu) < 1e-9
