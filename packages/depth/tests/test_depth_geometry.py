"""Analytic camera, disparity and extrinsic cases against exact expected 3D points."""

import math

import pytest
from argus_contracts.observations import Quaternion, Transform, Vector3
from argus_depth.calibration import CalibrationError
from argus_depth.geometry import (
    apply,
    back_project,
    camera_to_body,
    depth_from_disparity,
    project,
    rotate,
)


def test_the_committed_rig_is_a_rectified_pair(calibration):
    assert calibration.fx_baseline == pytest.approx(320.0 * 0.25)
    assert (calibration.cx_px, calibration.cy_px) == (320.0, 240.0)
    assert calibration.left_frame == "uav_1/left_camera_optical"
    assert calibration.sha256.startswith("sha256:")


@pytest.mark.parametrize(
    ("disparity", "depth"), [(80.0, 1.0), (8.0, 10.0), (4.0, 20.0), (3.2, 25.0), (0.5, 160.0)]
)
def test_depth_is_fx_baseline_over_disparity(calibration, disparity, depth):
    assert depth_from_disparity(disparity, calibration) == pytest.approx(depth)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_unusable_disparities_are_refused(calibration, bad):
    with pytest.raises(ValueError):
        depth_from_disparity(bad, calibration)


@pytest.mark.parametrize(
    "point",
    [(0.0, 0.0, 10.0), (2.5, -1.25, 12.0), (-7.0, 4.0, 30.0), (0.3, 0.2, 2.0), (12.0, -9.0, 25.0)],
)
def test_projection_and_back_projection_reconstruct_exact_points(calibration, point):
    u, v, d = project(point, calibration)
    assert back_project(u, v, d, calibration) == pytest.approx(point, abs=1e-9)


def test_the_principal_point_lies_on_the_optical_axis(calibration):
    # Pixel index (320, 240) is centred on the principal point in the OpenCV convention.
    assert back_project(320, 240, 8.0, calibration) == pytest.approx((0.0, 0.0, 10.0))
    # One pixel right and down at 10 m is fx = 320 px per metre of x/z.
    assert back_project(352, 272, 8.0, calibration) == pytest.approx((1.0, 1.0, 10.0))


def test_quaternion_rotation_matches_a_known_rotation():
    quarter_turn_z = Quaternion(x=0, y=0, z=math.sqrt(0.5), w=math.sqrt(0.5))
    assert rotate(quarter_turn_z, (1.0, 0.0, 0.0)) == pytest.approx((0.0, 1.0, 0.0))
    t = Transform(
        parent_frame="a",
        child_frame="b",
        translation_m=Vector3(x=1, y=2, z=3),
        rotation_xyzw=quarter_turn_z,
    )
    assert apply(t, (1.0, 0.0, 0.0)) == pytest.approx((1.0, 3.0, 3.0))


def test_the_optical_axis_points_forward_and_45_degrees_down_in_the_body(calibration):
    """The calibrated mount: left camera at (0.19, 0.125, -0.045) m, pitched 45° down (FLU)."""

    for z in (1.0, 10.0, 25.0):
        expected = (0.19 + z * math.sqrt(0.5), 0.125, -0.045 - z * math.sqrt(0.5))
        assert camera_to_body((0.0, 0.0, z), calibration) == pytest.approx(expected, abs=1e-6)
    # Optical +x (image right) is body −y (to the right of a forward-facing UAV).
    right = camera_to_body((1.0, 0.0, 0.0), calibration)
    assert right == pytest.approx((0.19, 0.125 - 1.0, -0.045), abs=1e-6)


def test_a_rooftop_point_keeps_its_height(calibration):
    """A person surface on a roof 4 m above the water, seen from a UAV hovering at 12 m.

    The camera-frame point from disparity, carried through the calibrated extrinsics and a
    known level body pose, lands on the roof, not on the 0.6 m water plane the same pixel ray
    would hit.
    """

    body_height = 12.24  # model origin at 12 m, base_link 0.24 m above it
    roof_point_world = (14.0, 0.0, 4.0)  # straight ahead of a UAV at the origin facing east
    # World → body for a level body facing +x: a pure translation.
    body = (roof_point_world[0], roof_point_world[1], roof_point_world[2] - body_height)
    # Body → left optical: invert T_body_left.
    t = calibration.body_to_left
    offset = (body[0] - t.translation_m.x, body[1] - t.translation_m.y, body[2] - t.translation_m.z)
    q = t.rotation_xyzw
    inverse = Quaternion(x=-q.x, y=-q.y, z=-q.z, w=q.w)
    optical = rotate(inverse, offset)
    u, v, d = project(optical, calibration)
    recovered = camera_to_body(back_project(u, v, d, calibration), calibration)
    world_z = recovered[2] + body_height
    assert world_z == pytest.approx(4.0, abs=1e-6)  # the rig file has 9-digit quaternions
    # The same pixel's ray meets the water plane far further away and 3.4 m lower.
    ray = camera_to_body(back_project(u, v, d, calibration), calibration)
    origin = (t.translation_m.x, t.translation_m.y, t.translation_m.z)
    scale = (0.6 - body_height - origin[2]) / (ray[2] - origin[2])
    water_x = origin[0] + scale * (ray[0] - origin[0])
    assert water_x > roof_point_world[0] + 3.0


@pytest.mark.parametrize(
    ("change", "value"),
    [
        ("cameras__left__distortion", [0.1, 0, 0, 0, 0]),
        ("cameras__right__fx_px", 321.0),
        ("stereo__rotation_xyzw", {"x": 0.0, "y": 0.0087265, "z": 0.0, "w": 0.9999619}),
        ("stereo__translation_m", {"x": 0.25, "y": 0.01, "z": 0.0}),
        ("baseline_m", 0.3),
    ],
)
def test_a_pair_that_is_not_rectified_is_refused(calibration_with, change, value):
    with pytest.raises(CalibrationError):
        calibration_with(**{change: value})
