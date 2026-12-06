"""Rigid transforms with ROS conventions: quaternions ``(x, y, z, w)``, metres, radians.

A :class:`Pose` is ``T_parent_child``: the pose of a child frame expressed in its parent, as
in ``argus_contracts.observations.Transform``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]  # x, y, z, w


def q_normalize(q: Quat) -> Quat:
    n = math.sqrt(sum(c * c for c in q))
    if n == 0 or not math.isfinite(n):
        raise ValueError("quaternion has no direction")
    x, y, z, w = (c / n for c in q)
    if w < 0:  # one canonical hemisphere, so equal rotations compare equal
        x, y, z, w = -x, -y, -z, -w
    return (x, y, z, w)


def q_mul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def q_conj(q: Quat) -> Quat:
    return (-q[0], -q[1], -q[2], q[3])


def q_rotate(q: Quat, v: Vec3) -> Vec3:
    x, y, z, _ = q_mul(q_mul(q, (v[0], v[1], v[2], 0.0)), q_conj(q))
    return (x, y, z)


def q_angle(q: Quat) -> float:
    """Rotation angle of ``q`` in radians, in [0, pi]."""

    w = min(1.0, abs(q_normalize(q)[3]))
    return 2.0 * math.acos(w)


def q_from_yaw(yaw: float) -> Quat:
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))


def q_yaw(q: Quat) -> float:
    """Heading of ``q`` about +z (ZYX yaw)."""

    x, y, z, w = q
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_norm(a: Vec3) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


@dataclass(frozen=True)
class Pose:
    t: Vec3
    q: Quat

    @staticmethod
    def identity() -> Pose:
        return Pose((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))

    @staticmethod
    def of(t, q) -> Pose:
        return Pose((float(t[0]), float(t[1]), float(t[2])), q_normalize(tuple(map(float, q))))

    def compose(self, other: Pose) -> Pose:
        """``self * other``: ``T_a_b * T_b_c = T_a_c``."""

        return Pose(v_add(self.t, q_rotate(self.q, other.t)), q_normalize(q_mul(self.q, other.q)))

    def inverse(self) -> Pose:
        qi = q_conj(self.q)
        t = q_rotate(qi, self.t)
        return Pose((-t[0], -t[1], -t[2]), q_normalize(qi))

    def apply(self, p: Vec3) -> Vec3:
        return v_add(self.t, q_rotate(self.q, p))


def pose_error(a: Pose, b: Pose) -> tuple[float, float]:
    """Translation (m) and rotation (rad) difference between two poses of one frame."""

    return v_norm(v_sub(a.t, b.t)), q_angle(q_mul(q_conj(a.q), b.q))


def induced_point_error(a: Pose, b: Pose, point_in_child: Vec3) -> float:
    """How far apart a point fixed in the child frame lands under two poses (m).

    With a camera child frame and a point ``range`` metres along its optical axis, this is
    the person-location error a pose difference induces at that range.
    """

    return v_norm(v_sub(a.apply(point_in_child), b.apply(point_in_child)))
