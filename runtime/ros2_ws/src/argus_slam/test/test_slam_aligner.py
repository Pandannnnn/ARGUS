"""argus_slam.common.aligner (#91, shared): the online startup alignment, frozen once decided."""

import math

import pytest
from argus_slam.common import aligner as alg
from argus_slam.common import alignment as al
from argus_slam.common.geometry import Pose, pose_error, q_from_yaw

NS = 1_000_000_000
YAW = 0.7  # mission ← map heading
SHIFT = (3.0, -2.0, 0.0)


def mission_from_map() -> Pose:
    return Pose(SHIFT, q_from_yaw(YAW))


def climb(t_s: float) -> float:
    return min(5.0, max(0.0, t_s - 25.0))  # 1 m/s from 25 s, route altitude 5 m at 30 s


def body_in_mission(t_s: float) -> Pose:
    return Pose.of((0.1 * (t_s - 25.0), 0.0, climb(t_s)), q_from_yaw(0.3))


def feed_refs(a: alg.StartupAligner, until_s: float) -> None:
    for k in range(2100, int(round(until_s * 100)) + 1):  # 100 Hz, on the pose times
        t = k / 100
        body = body_in_mission(t)
        # PX4 NED and FRD heading from the ENU/FLU truth of this fixture.
        heading = math.pi / 2 - 0.3
        a.on_reference(
            alg.reference_from_local_position(
                round(t * 1e6), body.t[1], body.t[0], -body.t[2], heading, True, True
            )
        )


def test_window_freezes_with_an_exact_rebase_inside_it():
    a = alg.StartupAligner(Pose.identity())
    a.on_initialized(int(26.0 * NS), "s0")
    old_from_new = Pose.of((0.5, 0.2, 0.0), q_from_yaw(-0.4))
    a.on_rebase("m_b1", "m_b2", old_from_new)
    for k in range(int(26.0 * 20), int(37.0 * 20)):
        t = k / 20
        map_pose = mission_from_map().inverse().compose(body_in_mission(t))  # in frame m_b1
        if t < 28.0:
            a.on_pose("s0", round(t * NS), "m_b1", map_pose)
        else:  # after the rebase the same geometry is published in the new frame
            a.on_pose("s0", round(t * NS), "m_b2", old_from_new.inverse().compose(map_pose))
    feed_refs(a, 35.0)
    assert a.poll(int(35.0 * NS)) is None  # the 10 s window has not closed yet
    feed_refs(a, 37.0)
    result = a.poll(int(37.0 * NS))
    assert result["status"] == "aligned" and result["frozen"] and not result["scale_fitted"]
    assert (result["start_ns"], result["end_ns"]) == (26 * NS, 36 * NS)
    assert result["takeoff_ns"] == round(25.5 * NS) and result["map_frame"] == "m_b2"
    assert result["position_residual_max_m"] < 1e-6
    assert a.poll(int(40.0 * NS)) is None  # frozen: never refit
    assert a.finish(int(99 * NS)) is result
    # A point published in m_b1 maps to the same mission point through the declared link.
    probe = Pose.of((1.0, 2.0, 3.0), (0, 0, 0, 1))
    via_link = alg.mission_pose(result, "m_b1", probe, a.links)
    dt, _ = pose_error(via_link, mission_from_map().compose(probe))
    assert dt < 1e-6
    assert alg.mission_pose(result, "other_frame", probe, a.links) is None


def test_no_references_or_late_initialization_leave_the_alignment_missing():
    a = alg.StartupAligner(Pose.identity())
    a.on_initialized(int(26.0 * NS), "s0")
    assert a.poll(int(80 * NS)) is None
    result = a.finish(int(99 * NS))
    assert result["status"] == "alignment_missing"
    assert result["reason"] == "no initialization references in the run inputs"
    late = alg.StartupAligner(Pose.identity())
    feed_refs(late, 60.0)  # takeoff at 25.5 s
    late.on_initialized(int(56.0 * NS), "s0")  # 30.5 s after takeoff
    result = late.poll(int(60 * NS))
    assert result["status"] == "alignment_missing"
    assert "30 s after takeoff" in result["reason"]
    never = alg.StartupAligner(Pose.identity())
    feed_refs(never, 50.0)
    assert never.poll(int(50 * NS)) is None  # the deadline (55.5 s) has not passed yet
    feed_refs(never, 60.0)
    result = never.poll(int(60 * NS))
    assert result["reason"] == "estimator not initialized within 30 s of takeoff"
    assert never.finish(int(99 * NS)) is result


def test_other_sessions_do_not_feed_the_window():
    a = alg.StartupAligner(Pose.identity())
    a.on_initialized(int(26.0 * NS), "s0")
    a.on_pose("s1", int(27 * NS), "m", Pose.identity())
    assert a.poses == []


@pytest.mark.parametrize(
    "topic",
    ["/world/argus_flood/state", "/uav_1/groundtruth/odom", "/model/x500/pose", "/uav_1/imu"],
)
def test_reference_topic_refuses_truth_and_other_inputs(topic):
    with pytest.raises(al.RefusedSource):
        alg.check_reference_topic(topic)


def test_reference_topic_accepts_px4_local_position():
    alg.check_reference_topic("/uav_1/replay/init_reference/vehicle_local_position")
    assert alg.reference_from_local_position(1, 0, 0, 0, 0, False, True) is None


def test_an_estimator_initialized_on_the_ground_is_aligned_from_takeoff():
    """Owner decision of 2026-12-10: the window starts at the later of init and takeoff."""

    a = alg.StartupAligner(Pose.identity())
    a.on_initialized(int(20.0 * NS), "s0")  # on the pad, before takeoff at 25.5 s
    for k in range(int(20.0 * 20), int(37.0 * 20)):
        t = k / 20
        a.on_pose(
            "s0", round(t * NS), "m", mission_from_map().inverse().compose(body_in_mission(t))
        )
    feed_refs(a, 37.0)
    result = a.poll(int(37.0 * NS))
    assert result["status"] == "aligned" and result["start_reason"] == "takeoff"
    assert (result["start_ns"], result["end_ns"]) == (round(25.5 * NS), round(35.5 * NS))
    assert result["position_residual_max_m"] < 1e-6
