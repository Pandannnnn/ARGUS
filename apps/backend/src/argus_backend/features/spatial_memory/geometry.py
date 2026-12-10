"""Rigid transforms for the common projection: quaternions ``(x, y, z, w)``, metres, radians.

A :class:`Rigid` is ``T_parent_child`` (the pose of a child frame in its parent), as in
``argus_contracts.observations.Transform``. Pure functions with no NumPy, tested against exact
expected points.
"""

import math
from dataclasses import dataclass

from argus_contracts.observations import Transform

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]


def _q_mul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _q_normalize(q: Quat) -> Quat:
    n = math.sqrt(sum(c * c for c in q))
    if n == 0 or not math.isfinite(n):
        raise ValueError("quaternion has no direction")
    x, y, z, w = (c / n for c in q)
    if w < 0:  # one hemisphere, so equal rotations compare equal
        x, y, z, w = -x, -y, -z, -w
    return (x, y, z, w)


def _rotate(q: Quat, v: Vec3) -> Vec3:
    qx, qy, qz, qw = q
    vx, vy, vz = v
    tx = 2 * (qy * vz - qz * vy)
    ty = 2 * (qz * vx - qx * vz)
    tz = 2 * (qx * vy - qy * vx)
    return (
        vx + qw * tx + (qy * tz - qz * ty),
        vy + qw * ty + (qz * tx - qx * tz),
        vz + qw * tz + (qx * ty - qy * tx),
    )


@dataclass(frozen=True)
class Rigid:
    t: Vec3
    q: Quat

    @staticmethod
    def identity() -> "Rigid":
        return Rigid((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))

    @staticmethod
    def of(t, q) -> "Rigid":
        return Rigid((float(t[0]), float(t[1]), float(t[2])), _q_normalize(tuple(map(float, q))))

    @staticmethod
    def from_yaw(yaw_rad: float, t: Vec3) -> "Rigid":
        return Rigid.of(t, (0.0, 0.0, math.sin(yaw_rad / 2), math.cos(yaw_rad / 2)))

    @staticmethod
    def from_transform(transform: Transform) -> "Rigid":
        t, q = transform.translation_m, transform.rotation_xyzw
        return Rigid.of((t.x, t.y, t.z), (q.x, q.y, q.z, q.w))

    def compose(self, other: "Rigid") -> "Rigid":
        """``self · other``: ``T_a_b · T_b_c = T_a_c``."""

        rotated = _rotate(self.q, other.t)
        return Rigid(
            (self.t[0] + rotated[0], self.t[1] + rotated[1], self.t[2] + rotated[2]),
            _q_normalize(_q_mul(self.q, other.q)),
        )

    def inverse(self) -> "Rigid":
        conjugate = (-self.q[0], -self.q[1], -self.q[2], self.q[3])
        t = _rotate(conjugate, self.t)
        return Rigid((-t[0], -t[1], -t[2]), _q_normalize(conjugate))

    def apply(self, p: Vec3) -> Vec3:
        """Express a child-frame point in the parent frame."""

        r = _rotate(self.q, p)
        return (r[0] + self.t[0], r[1] + self.t[1], r[2] + self.t[2])

    def as_dict(self) -> dict:
        return {"translation_m": list(self.t), "rotation_xyzw": list(self.q)}


class FrameGraph:
    """Rigid links between named frames; finds ``T_target_source`` through any chain of them.

    Each edge is stored in both directions, so a path may walk a link backwards (inverse).
    """

    def __init__(self) -> None:
        self._edges: dict[str, list[tuple[str, Rigid, str]]] = {}

    def add(self, parent: str, child: str, parent_from_child: Rigid, label: str) -> None:
        self._edges.setdefault(parent, []).append((child, parent_from_child, label))
        self._edges.setdefault(child, []).append((parent, parent_from_child.inverse(), label))

    def express(self, source: str, target: str) -> tuple[Rigid, list[str]] | None:
        """``T_target_source`` and the labels of the links used, or None if not connected."""

        if source == target:
            return Rigid.identity(), []
        # Breadth-first from the target: the found chain is T_target_x for each frame x.
        seen = {target: (Rigid.identity(), [])}
        queue = [target]
        while queue:
            frame = queue.pop(0)
            target_from_frame, labels = seen[frame]
            for neighbour, frame_from_neighbour, label in self._edges.get(frame, []):
                if neighbour in seen:
                    continue
                seen[neighbour] = (
                    target_from_frame.compose(frame_from_neighbour),
                    labels + [label],
                )
                if neighbour == source:
                    return seen[neighbour]
                queue.append(neighbour)
        return None
