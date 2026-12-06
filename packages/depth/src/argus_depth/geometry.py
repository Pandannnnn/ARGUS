"""Analytic stereo geometry: disparity → depth → camera-frame point, and rigid transforms.

Pure functions with no OpenCV, so they are tested against exact expected points. Frames
follow ROS REP-103/105 as in the observation contracts: the optical frame has z forward,
x right and y down.
"""

import math

from argus_contracts.observations import Quaternion, Transform

from argus_depth.calibration import StereoCalibration


def depth_from_disparity(disparity_px: float, calibration: StereoCalibration) -> float:
    """Optical depth ``Z = fx · baseline / d``; the disparity must be positive and finite."""

    if not math.isfinite(disparity_px) or disparity_px <= 0:
        raise ValueError(f"disparity must be positive and finite, got {disparity_px}")
    return calibration.fx_baseline / disparity_px


def back_project(
    u_px: float, v_px: float, disparity_px: float, calibration: StereoCalibration
) -> tuple[float, float, float]:
    """The left optical-frame point seen at pixel ``(u, v)`` with disparity ``d``.

    ``(u, v)`` use the intrinsics' convention (pixel index ``u`` is centred on ``u``).
    """

    z = depth_from_disparity(disparity_px, calibration)
    return (
        (u_px - calibration.cx_px) * z / calibration.fx_px,
        (v_px - calibration.cy_px) * z / calibration.fy_px,
        z,
    )


def project(point: tuple[float, float, float], calibration: StereoCalibration):
    """``(u, v, disparity)`` of a left optical-frame point in front of the camera."""

    x, y, z = point
    if z <= 0:
        raise ValueError("the point is not in front of the camera")
    return (
        calibration.fx_px * x / z + calibration.cx_px,
        calibration.fy_px * y / z + calibration.cy_px,
        calibration.fx_baseline / z,
    )


def rotate(q: Quaternion, v: tuple[float, float, float]) -> tuple[float, float, float]:
    """Rotate ``v`` by the unit quaternion ``q`` (``x, y, z, w``)."""

    qx, qy, qz, qw = q.x, q.y, q.z, q.w
    vx, vy, vz = v
    # t = 2 q_vec × v ; v' = v + w t + q_vec × t
    tx = 2 * (qy * vz - qz * vy)
    ty = 2 * (qz * vx - qx * vz)
    tz = 2 * (qx * vy - qy * vx)
    return (
        vx + qw * tx + (qy * tz - qz * ty),
        vy + qw * ty + (qz * tx - qx * tz),
        vz + qw * tz + (qx * ty - qy * tx),
    )


def apply(transform: Transform, point: tuple[float, float, float]) -> tuple[float, float, float]:
    """Express a ``child_frame`` point in ``parent_frame`` (``T_parent_child · p``)."""

    r = rotate(transform.rotation_xyzw, point)
    t = transform.translation_m
    return (r[0] + t.x, r[1] + t.y, r[2] + t.z)


def camera_to_body(
    point: tuple[float, float, float], calibration: StereoCalibration
) -> tuple[float, float, float]:
    """A left optical-frame point in the UAV body frame (calibrated extrinsics only)."""

    return apply(calibration.body_to_left, point)
