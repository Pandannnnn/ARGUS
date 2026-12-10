"""M2-OBS02 (#92): analytical fixtures for the common projection and its unresolved cases.

Every expected point is worked out by hand from the rig calibration (fx = 320 px,
cx = 320, cy = 240, baseline 0.25 m, so depth = 80 / disparity) and a chosen pose.
"""

import math
import uuid
from datetime import UTC, datetime

import pytest
from argus_backend.features.spatial_memory.geometry import FrameGraph, Rigid
from argus_backend.features.spatial_memory.projection import (
    Alignment,
    Calibration,
    DepthPixel,
    FrameLink,
    ProjectionInputError,
    TrackingAt,
    project,
)
from argus_contracts.observations import PoseSample, TrackingState, UnresolvedReason
from memory_support import CALIBRATION, CAMERA, DOWN, MAP, SESSION, back_project, transform

CAL = Calibration.parse(CALIBRATION.read_bytes(), "sha256:" + "0" * 64)
T = 10_000_000_000
OTHER_SESSION = str(uuid.uuid4())


def pixel(u: int, v: int, d: float) -> DepthPixel:
    return DepthPixel(u, v, d, back_project(u, v, d))


def pose(
    t_xyz=(1.0, 2.0, 10.0),
    q=DOWN,
    *,
    frame=MAP,
    child=CAMERA,
    tracking="tracking",
    session=SESSION,
    capture=T,
    available=T + 20_000_000,
) -> PoseSample:
    return PoseSample.model_validate(
        {
            "metadata": {
                "schema_version": 1,
                "event_id": str(uuid.uuid4()),
                "run_id": str(uuid.uuid4()),
                "producer_id": "uav-1/est-a",
                "sequence": 1,
                "simulation_time_ns": available,
                "recorded_at": datetime.now(UTC).isoformat(),
            },
            "capture_pose": {
                "uav_id": "uav-1",
                "estimator_instance_id": "est-a",
                "map_session_id": session,
                "capture_sequence": 7,
                "capture_time_ns": capture,
            },
            "pose": transform(frame, child, t_xyz, q),
            "tracking": tracking,
            "pose_revision": 0,
            "availability_time_ns": available,
            "covariance": "unavailable",
        }
    )


def alignment(yaw=math.pi / 2, t=(5.0, 0.0, 1.0), frame=MAP, frozen_at=T + 1_000_000_000):
    return Alignment(1, "aligned", None, SESSION, frame, yaw, t, frozen_at)


MISSING = Alignment(1, "alignment_missing", "no references", None, None, None, None, None)
TRACKING = TrackingAt(True, SESSION, TrackingState.TRACKING)


def run(**overrides):
    args = {
        "capture_time_ns": T,
        "camera_frame": CAMERA,
        "depth": pixel(320, 240, 8.0),
        "calibration": CAL,
        "pose": pose(),
        "tracking_at": TRACKING,
        "alignment": alignment(),
        "links": [],
    }
    return project(**(args | overrides))


def close(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def test_centre_pixel_straight_down_lands_below_the_camera_then_yaw_and_offset():
    # Z = 80/8 = 10 m along the optical axis; the camera at map (1, 2, 10) looks down, so the
    # point is map (1, 2, 0). Alignment: yaw +90° then (5, 0, 1): (-2, 1, 0) + (5, 0, 1).
    result = run()
    assert result.status == "resolved"
    assert close(result.camera_point, (0.0, 0.0, 10.0))
    assert close(result.position_enu, (3.0, 1.0, 1.0))


def test_off_centre_pixel_moves_along_the_image_axes():
    # u = 352: x = 32·10/320 = 1 m right (map +x, east); v = 208: y = −1 m (image up = north).
    result = run(depth=pixel(352, 208, 8.0))
    # map (2, 3, 0) → yaw 90°: (−3, 2, 0) + (5, 0, 1) = (2, 2, 1)
    assert close(result.position_enu, (2.0, 2.0, 1.0))


def test_height_is_kept_not_projected_onto_a_ground_plane():
    # The same pixel at disparity 16 is 5 m away: half way down to the ground, so up = 5 + 1.
    result = run(depth=pixel(320, 240, 16.0))
    assert close(result.position_enu, (3.0, 1.0, 6.0))


def test_a_pure_rebase_preserves_geometry():
    # The estimator re-expresses its map in basis b1 = b0 rotated 30° about z and moved.
    b1 = "uav_1/est_a/map_s0_b1"
    b0_from_b1 = Rigid.of(
        (2.0, -1.0, 0.5), (0.0, 0.0, math.sin(math.pi / 12), math.cos(math.pi / 12))
    )
    camera_in_b0 = Rigid.of((1.0, 2.0, 10.0), DOWN)
    camera_in_b1 = b0_from_b1.inverse().compose(camera_in_b0)
    link = FrameLink(MAP, b1, b0_from_b1, T - 5_000_000_000, "rebase:1")
    in_b1 = run(pose=pose(camera_in_b1.t, camera_in_b1.q, frame=b1), links=[link])
    assert in_b1.status == "resolved"
    assert close(in_b1.position_enu, (3.0, 1.0, 1.0), 1e-9)
    assert in_b1.links_used == ("rebase:1",)
    # And the other way: the pose in b0 while the alignment was frozen on b1.
    on_b1 = alignment(frame=b1)
    expected = on_b1.mission_from_map().compose(b0_from_b1.inverse()).apply((1.0, 2.0, 0.0))
    in_b0 = run(alignment=on_b1, links=[link])
    assert close(in_b0.position_enu, expected, 1e-9)


def test_a_pose_of_another_rig_frame_goes_through_the_calibrated_extrinsics():
    # VINS-Fusion reports the IMU frame: T_map_imu = T_map_cam · T_cam_imu.
    imu_from_cam, _ = CAL.graph.express(CAMERA, "uav_1/stereo_imu")
    map_from_imu = Rigid.of((1.0, 2.0, 10.0), DOWN).compose(imu_from_cam.inverse())
    result = run(pose=pose(map_from_imu.t, map_from_imu.q, child="uav_1/stereo_imu"))
    assert close(result.position_enu, (3.0, 1.0, 1.0), 1e-9)


def test_the_rig_camera_looks_45_degrees_down_ahead_of_a_level_body():
    # A level body heading east at 5 m (FLU base_link, identity rotation, zero alignment):
    # the calibration puts the left camera 0.19 m ahead, 0.125 m left, 0.045 m down, pitched
    # 45° down. A point 10 m along its optical axis is 7.07 m ahead and 7.07 m lower.
    result = run(
        pose=pose((0.0, 0.0, 5.0), (0.0, 0.0, 0.0, 1.0), child="uav_1/base_link"),
        alignment=alignment(yaw=0.0, t=(0.0, 0.0, 0.0)),
    )
    s = math.sqrt(0.5)
    assert close(result.position_enu, (0.19 + 10 * s, 0.125, 5.0 - 0.045 - 10 * s), 1e-6)


def test_availability_is_when_the_last_input_existed():
    late_link = FrameLink(MAP, "uav_1/est_a/map_s0_b1", Rigid.identity(), T + 9_000_000_000, "rb")
    result = run(
        pose=pose((1.0, 2.0, 10.0), DOWN, frame="uav_1/est_a/map_s0_b1"), links=[late_link]
    )
    assert result.availability_time_ns == T + 9_000_000_000
    assert run().availability_time_ns == T + 1_000_000_000  # the alignment's freeze


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"depth": None}, UnresolvedReason.DEPTH_UNAVAILABLE),
        (
            {"pose": None, "tracking_at": TrackingAt(True, SESSION, TrackingState.LOST)},
            UnresolvedReason.TRACKING_LOST,
        ),
        ({"alignment": MISSING}, UnresolvedReason.ALIGNMENT_MISSING),
        ({"alignment": None}, UnresolvedReason.ALIGNMENT_MISSING),
        ({"pose": pose(session=OTHER_SESSION)}, UnresolvedReason.SESSION_RESET),
        (
            {
                "pose": None,
                "tracking_at": TrackingAt(
                    True, OTHER_SESSION, TrackingState.INITIALIZING, session_from_reset=True
                ),
            },
            UnresolvedReason.SESSION_RESET,
        ),
        ({"pose": pose(tracking="initializing")}, UnresolvedReason.POSE_NOT_YET_AVAILABLE),
        ({"pose": None, "tracking_at": TrackingAt(False)}, UnresolvedReason.POSE_NOT_YET_AVAILABLE),
        ({"pose": None, "tracking_at": TRACKING}, UnresolvedReason.POSE_NOT_YET_AVAILABLE),
        (
            {"pose": pose(frame="uav_1/est_a/map_s0_b7")},
            UnresolvedReason.ALIGNMENT_MISSING,
        ),
    ],
)
def test_failures_stay_unresolved_with_their_reason(overrides, reason):
    result = run(**overrides)
    assert result.status == "unresolved"
    assert result.position_enu is None
    assert result.reason is reason


def test_every_failing_input_is_kept_in_order_depth_pose_alignment():
    result = run(
        depth=None,
        pose=None,
        tracking_at=TrackingAt(True, SESSION, TrackingState.LOST),
        alignment=MISSING,
    )
    assert result.reasons == (
        UnresolvedReason.DEPTH_UNAVAILABLE,
        UnresolvedReason.TRACKING_LOST,
        UnresolvedReason.ALIGNMENT_MISSING,
    )


def test_a_reset_session_is_named_even_when_nothing_is_aligned():
    result = run(
        pose=pose(session=OTHER_SESSION),
        tracking_at=TrackingAt(
            True, OTHER_SESSION, TrackingState.TRACKING, session_from_reset=True
        ),
        alignment=MISSING,
    )
    assert result.reasons == (UnresolvedReason.SESSION_RESET, UnresolvedReason.ALIGNMENT_MISSING)


def test_degraded_tracking_resolves_and_keeps_its_quality_apart():
    result = run(pose=pose(tracking="degraded"))
    assert result.status == "resolved"
    assert result.localization == "degraded"


def test_a_pose_of_another_capture_is_never_substituted():
    with pytest.raises(ProjectionInputError, match="another capture time"):
        run(pose=pose(capture=T - 50_000_000))


def test_a_depth_point_that_is_not_its_own_pixel_under_this_calibration_is_refused():
    wrong = DepthPixel(320, 240, 8.0, (0.0, 0.0, 9.0))
    with pytest.raises(ProjectionInputError, match="not the back-projection"):
        run(depth=wrong)


def test_frame_graph_walks_links_both_ways():
    graph = FrameGraph()
    a_from_b = Rigid.of((1.0, 0.0, 0.0), (0.0, 0.0, math.sin(0.3), math.cos(0.3)))
    graph.add("a", "b", a_from_b, "ab")
    b_from_a, labels = graph.express("a", "b")
    assert labels == ["ab"]
    assert close(b_from_a.compose(a_from_b).t, (0.0, 0.0, 0.0))
    assert graph.express("a", "c") is None
