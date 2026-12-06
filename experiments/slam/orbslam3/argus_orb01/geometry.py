"""Small SE(3) helpers for the M3-ORB01 analysis (numpy only)."""

import math

import numpy as np


def quat_to_rot(qx: float, qy: float, qz: float, qw: float) -> np.ndarray:
    q = np.array([qx, qy, qz, qw], dtype=float)
    q /= np.linalg.norm(q)
    x, y, z, w = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def rot_to_quat(r: np.ndarray) -> tuple[float, float, float, float]:
    """Unit quaternion ``x, y, z, w`` (``w >= 0``) of a rotation matrix."""

    m = np.asarray(r, dtype=float)
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = (
            0.25 * s,
            (m[2, 1] - m[1, 2]) / s,
            (m[0, 2] - m[2, 0]) / s,
            (m[1, 0] - m[0, 1]) / s,
        )
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (
            (m[2, 1] - m[1, 2]) / s,
            0.25 * s,
            (m[0, 1] + m[1, 0]) / s,
            (m[0, 2] + m[2, 0]) / s,
        )
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (
            (m[0, 2] - m[2, 0]) / s,
            (m[0, 1] + m[1, 0]) / s,
            0.25 * s,
            (m[1, 2] + m[2, 1]) / s,
        )
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (
            (m[1, 0] - m[0, 1]) / s,
            (m[0, 2] + m[2, 0]) / s,
            (m[1, 2] + m[2, 1]) / s,
            0.25 * s,
        )
    q = np.array([x, y, z, w])
    q /= np.linalg.norm(q)
    if q[3] < 0:
        q = -q
    return float(q[0]), float(q[1]), float(q[2]), float(q[3])


def se3(tq) -> np.ndarray:
    """4x4 transform from ``[tx, ty, tz, qx, qy, qz, qw]``."""

    t = np.eye(4)
    t[:3, :3] = quat_to_rot(*tq[3:7])
    t[:3, 3] = tq[0:3]
    return t


def inv(t: np.ndarray) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = t[:3, :3].T
    out[:3, 3] = -t[:3, :3].T @ t[:3, 3]
    return out


def delta(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Translation (m) and rotation (deg) between two poses expressed in the same frame."""

    d = inv(a) @ b
    c = (np.trace(d[:3, :3]) - 1) / 2
    ang = math.degrees(math.acos(max(-1.0, min(1.0, c))))
    return float(np.linalg.norm(b[:3, 3] - a[:3, 3])), ang


def rebase(t_old_c: np.ndarray, rotation_rowmajor, translation, scale: float) -> np.ndarray:
    """Pose in a map after ORB-SLAM3's ``Map::ApplyScaledRotation(T_new_old, s)``."""

    t_new_old = np.eye(4)
    t_new_old[:3, :3] = np.asarray(rotation_rowmajor, dtype=float).reshape(3, 3)
    t_new_old[:3, 3] = translation
    scaled = t_old_c.copy()
    scaled[:3, 3] *= scale
    return t_new_old @ scaled


def rigid_fit(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, float]:
    """Least-squares rotation+translation mapping ``src`` points onto ``dst`` (Kabsch).

    Returns the 4x4 transform and the RMS residual: zero for a rigid (geometry-preserving)
    change, positive when the relative geometry of the points changed.
    """

    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    h = (src - cs).T @ (dst - cd)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    t = np.eye(4)
    t[:3, :3] = r
    t[:3, 3] = cd - r @ cs
    res = dst - (src @ r.T + t[:3, 3])
    return t, float(np.sqrt((res**2).sum(axis=1).mean()))
