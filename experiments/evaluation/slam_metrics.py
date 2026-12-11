"""Trajectory metrics for the early RQ1 localization pilot (M2-EVL01, #100): pure functions.

Conventions (the issue's "explicit ATE/RPE conventions"):

- **Frames.** Everything is scored in the metric mission frame: ENU, origin at PX4's local
  origin, with the body as FLU ``base_link``. The simulator's true path is converted from
  Gazebo's world (logged in NED) by :func:`mission_from_world`; orientations by
  :func:`q_enu_flu_from_ned_frd`.
- **Time.** Simulation time in ns. An estimate is compared with the true pose at its capture
  time, interpolated linearly (positions) and by normalized linear interpolation (orientation)
  between true samples at most ``max_gap_ns`` apart; otherwise the truth is missing there, which
  is an evaluation gap and is counted, not an estimator failure.
- **ATE.** The 3D position error of each estimate; RMSE, mean, median, p95 and max, plus its
  horizontal and vertical parts. Causal ATE uses the alignment the estimator had at the time;
  final ATE fits a rigid rotation and translation (:func:`fit_rigid`), **never scale**.
- **RPE.** For each estimate, the first later estimate at least ``d`` metres further along the
  true path; the pair counts if the true path between them is at most ``max_stretch`` × ``d``
  (so a pair never spans a long gap). Error: the translation (m) and rotation (deg) difference
  of the two relative motions, each in the earlier pose's body frame; drift is the translation
  error per metre of ``d``.
- **Coverage.** Two consecutive positions at most ``gap_s`` apart cover the time between them.
  Anything else in the evaluated interval is uncovered, and each uncovered stretch is a failure
  period: never dropped, always reported with its duration and recovery.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass

import numpy as np

EARTH_RADIUS_M = 6_371_000.0  # PX4's CONSTANTS_RADIUS_OF_EARTH (its map projection)
COVER_GAP_S = 0.5
"""Coverage convention: two positions at most 0.5 s apart (10 frames of the 20 Hz rig) cover the
time between them. A reporting convention, not a pass mark."""
TRUTH_MAX_GAP_NS = 100_000_000
RPE_DISTANCES_M = (1.0, 5.0)
RPE_MAX_STRETCH = 1.5

Quat = tuple[float, float, float, float]  # x, y, z, w (ROS order)


# ---------------------------------------------------------------- frames


def ned_to_enu(v) -> tuple[float, float, float]:
    return (float(v[1]), float(v[0]), -float(v[2]))


def _qmul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _qnorm(q: Quat) -> Quat:
    n = math.sqrt(sum(c * c for c in q))
    x, y, z, w = (c / n for c in q)
    return (-x, -y, -z, -w) if w < 0 else (x, y, z, w)


_S = math.sqrt(0.5)
Q_ENU_NED: Quat = (_S, _S, 0.0, 0.0)  # 180° about (x + y)/√2: swaps x/y, flips z
Q_FRD_FLU: Quat = (1.0, 0.0, 0.0, 0.0)  # 180° about x


def q_enu_flu_from_ned_frd(q_wxyz) -> Quat:
    """PX4's attitude (FRD body in NED, ``(w, x, y, z)``) as the FLU body in ENU, ``(x, y, z, w)``."""

    w, x, y, z = (float(c) for c in q_wxyz)
    return _qnorm(_qmul(_qmul(Q_ENU_NED, (x, y, z, w)), Q_FRD_FLU))


def geodetic_offset_enu(
    lat_deg: float, lon_deg: float, alt_m: float, ref_lat: float, ref_lon: float, ref_alt: float
) -> tuple[float, float, float]:
    """ENU position of a geodetic point relative to a nearby reference (centimetres apart here)."""

    north = math.radians(lat_deg - ref_lat) * EARTH_RADIUS_M
    east = math.radians(lon_deg - ref_lon) * EARTH_RADIUS_M * math.cos(math.radians(ref_lat))
    return (east, north, alt_m - ref_alt)


def mission_from_world(truth_geodetic: dict | None, px4_origin: dict | None) -> dict:
    """Where PX4's local origin (the mission frame's origin) lies in Gazebo's world, in ENU.

    The true positions are world coordinates. The simulator's geodetic reference is the
    vehicle's first NavSat fix, taken where the vehicle stood then; PX4's origin is its own
    geodetic reference. Their difference places the mission origin in the world. Without both
    references the origin is taken as the world origin, and that is reported.
    """

    if not truth_geodetic or not px4_origin:
        return {
            "origin_world_enu_m": (0.0, 0.0, 0.0),
            "method": "world origin (references missing)",
        }
    vehicle = ned_to_enu(truth_geodetic["vehicle_ned_m_at_reference"])
    d = geodetic_offset_enu(
        px4_origin["lat_deg"],
        px4_origin["lon_deg"],
        px4_origin["alt_m"],
        truth_geodetic["lat_deg"],
        truth_geodetic["lon_deg"],
        truth_geodetic["alt_m"],
    )
    origin = tuple(vehicle[k] + d[k] for k in range(3))
    return {
        "origin_world_enu_m": origin,
        "px4_origin_from_simulator_reference_enu_m": d,
        "method": "PX4 local origin placed by the geodetic difference of the two references",
    }


# ---------------------------------------------------------------- trajectories


@dataclass
class Trajectory:
    """Timestamped positions (and optional orientations) in one frame, sorted by time."""

    times_ns: list[int]
    positions: np.ndarray  # (n, 3)
    orientations: list[Quat | None]

    @staticmethod
    def build(samples: list[tuple[int, tuple, Quat | None]]) -> Trajectory:
        samples = sorted(samples, key=lambda s: s[0])
        dedup: dict[int, tuple] = {}
        for s in samples:
            dedup[int(s[0])] = s
        ordered = [dedup[t] for t in sorted(dedup)]
        return Trajectory(
            [int(s[0]) for s in ordered],
            np.array([s[1] for s in ordered], dtype=float).reshape(-1, 3),
            [s[2] for s in ordered],
        )

    def __len__(self) -> int:
        return len(self.times_ns)

    def at(self, t_ns: int, max_gap_ns: int = TRUTH_MAX_GAP_NS) -> tuple | None:
        """(position, orientation or None) at ``t_ns``, or None outside the trajectory/in a gap."""

        ts = self.times_ns
        i = bisect.bisect_left(ts, t_ns)
        if i < len(ts) and ts[i] == t_ns:
            return self.positions[i], self.orientations[i]
        if i == 0 or i == len(ts):
            return None
        t0, t1 = ts[i - 1], ts[i]
        if t1 - t0 > max_gap_ns:
            return None
        a = (t_ns - t0) / (t1 - t0)
        p = (1 - a) * self.positions[i - 1] + a * self.positions[i]
        q0, q1 = self.orientations[i - 1], self.orientations[i]
        q = None
        if q0 is not None and q1 is not None:
            if sum(x * y for x, y in zip(q0, q1, strict=True)) < 0:
                q1 = tuple(-c for c in q1)
            q = _qnorm(tuple((1 - a) * x + a * y for x, y in zip(q0, q1, strict=True)))
        return p, q

    def arc_length(self) -> list[float]:
        """Cumulative path length at each sample."""

        if len(self) == 0:
            return []
        steps = np.linalg.norm(np.diff(self.positions, axis=0), axis=1)
        return [0.0, *np.cumsum(steps).tolist()]

    def arc_at(self, t_ns: int, arc: list[float]) -> float | None:
        ts = self.times_ns
        i = bisect.bisect_left(ts, t_ns)
        if i < len(ts) and ts[i] == t_ns:
            return arc[i]
        if i == 0 or i == len(ts):
            return None
        a = (t_ns - ts[i - 1]) / (ts[i] - ts[i - 1])
        return (1 - a) * arc[i - 1] + a * arc[i]


def flight_interval(truth: Trajectory, climb_m: float = 0.5) -> tuple[int, int] | None:
    """Takeoff to landing from the true heights: above the first second's ground level + climb."""

    if len(truth) == 0:
        return None
    t0 = truth.times_ns[0]
    ground = [truth.positions[i][2] for i, t in enumerate(truth.times_ns) if t - t0 <= 1e9]
    level = float(np.median(ground)) + climb_m
    above = [t for t, p in zip(truth.times_ns, truth.positions, strict=True) if p[2] >= level]
    return (above[0], above[-1]) if above else None


# ---------------------------------------------------------------- statistics


def stats(values) -> dict:
    v = [float(x) for x in values]
    if not v:
        return {"n": 0}
    a = np.asarray(v)
    ordered = np.sort(a)
    return {
        "n": len(v),
        "rmse": float(math.sqrt(float(np.mean(a * a)))),
        "mean": float(np.mean(a)),
        "median": float(np.median(a)),
        "p95": float(ordered[min(len(v) - 1, math.ceil(0.95 * len(v)) - 1)]),
        "max": float(ordered[-1]),
    }


def errors(est: np.ndarray, truth: np.ndarray) -> dict:
    """ATE of matched positions: 3D, horizontal and vertical."""

    d = np.asarray(est, float) - np.asarray(truth, float)
    if d.size == 0:
        return {"position_m": {"n": 0}}
    return {
        "position_m": stats(np.linalg.norm(d, axis=1)),
        "horizontal_m": stats(np.linalg.norm(d[:, :2], axis=1)),
        "vertical_m": stats(np.abs(d[:, 2])),
    }


# ---------------------------------------------------------------- rigid fit (never scale)


def fit_rigid(est: np.ndarray, truth: np.ndarray) -> dict:
    """Least-squares rotation and translation mapping ``est`` onto ``truth``; no scale.

    Kabsch/Umeyama with the scale fixed to 1: ``truth ≈ R @ est + t``.
    """

    x = np.asarray(est, float)
    y = np.asarray(truth, float)
    if len(x) < 3:
        raise ValueError("a rigid fit needs at least 3 positions")
    mx, my = x.mean(axis=0), y.mean(axis=0)
    h = (x - mx).T @ (y - my)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    t = my - r @ mx
    angle = _angle_deg(r)
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, float(r[2, 2])))))
    return {
        "rotation": r,
        "translation_m": t,
        "rotation_deg": angle,
        "tilt_deg": tilt,
        "yaw_deg": math.degrees(math.atan2(r[1, 0], r[0, 0])),
        "scale_fitted": False,
    }


def apply_rigid(fit: dict, pts: np.ndarray) -> np.ndarray:
    return (fit["rotation"] @ np.asarray(pts, float).T).T + fit["translation_m"]


# ---------------------------------------------------------------- RPE


def _rot(q: Quat) -> np.ndarray:
    x, y, z, w = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def _angle_deg(r: np.ndarray) -> float:
    """Rotation angle of ``r`` in degrees. ``atan2`` of the sine and cosine parts stays exact
    for small angles, where ``acos((trace - 1) / 2)`` loses precision (about 1e-6 degrees)."""

    axis = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
    return math.degrees(math.atan2(float(np.linalg.norm(axis)) / 2, (np.trace(r) - 1) / 2))


def rpe(
    estimates: list[tuple[int, np.ndarray, Quat]],
    truth: Trajectory,
    distance_m: float,
    max_stretch: float = RPE_MAX_STRETCH,
    max_gap_ns: int = TRUTH_MAX_GAP_NS,
) -> dict:
    """Relative pose error over ``distance_m`` of true travel (see the module conventions).

    ``estimates``: (capture time, position, orientation) in one consistent frame (any frame:
    RPE needs no alignment).
    """

    arc = truth.arc_length()
    est = []
    for t, p, q in sorted(estimates, key=lambda e: e[0]):
        g = truth.at(t, max_gap_ns)
        s = truth.arc_at(t, arc)
        if g is None or g[1] is None or s is None or q is None:
            continue
        est.append((t, np.asarray(p, float), q, g[0], g[1], s))
    s_list = [e[5] for e in est]
    trans, rots, starts, spanning = [], [], 0, 0
    for i, (_, p_i, q_i, g_i, gq_i, s_i) in enumerate(est):
        j = bisect.bisect_left(s_list, s_i + distance_m, lo=i + 1)
        if j >= len(est):
            break
        starts += 1
        _, p_j, q_j, g_j, gq_j, s_j = est[j]
        if s_j - s_i > max_stretch * distance_m:
            spanning += 1
            continue
        r_i, r_j, gr_i, gr_j = _rot(q_i), _rot(q_j), _rot(gq_i), _rot(gq_j)
        d_est = r_i.T @ (p_j - p_i)
        d_gt = gr_i.T @ (g_j - g_i)
        trans.append(float(np.linalg.norm(d_est - d_gt)))
        rots.append(_angle_deg((gr_i.T @ gr_j).T @ (r_i.T @ r_j)))
    return {
        "distance_m": distance_m,
        "pairs": len(trans),
        "starts_with_a_partner": starts,
        "pairs_spanning_a_gap_skipped": spanning,
        "translation_m": stats(trans),
        "rotation_deg": stats(rots),
        "drift_pct": stats([100 * x / distance_m for x in trans]),
    }


# ---------------------------------------------------------------- coverage and failures


def coverage(times_ns: list[int], start_ns: int, end_ns: int, gap_s: float = COVER_GAP_S) -> dict:
    """Covered time of ``[start, end]`` by positions at ``times_ns`` and the uncovered periods.

    Two consecutive positions at most ``gap_s`` apart cover the time between them. The interval's
    own ends count as covered when the nearest position lies within ``gap_s`` of them (frame
    quantization at takeoff and landing is not a failure).
    """

    gap = int(gap_s * 1e9)
    ts = sorted(t for t in times_ns if start_ns <= t <= end_ns)
    covered: list[list[int]] = []
    for a, b in zip(ts, ts[1:], strict=False):
        if b - a <= gap:
            if covered and covered[-1][1] == a:
                covered[-1][1] = b
            else:
                covered.append([a, b])
    if ts and ts[0] - start_ns <= gap:
        if covered and covered[0][0] == ts[0]:
            covered[0][0] = start_ns
        else:
            covered.insert(0, [start_ns, ts[0]])
    if ts and end_ns - ts[-1] <= gap:
        if covered and covered[-1][1] == ts[-1]:
            covered[-1][1] = end_ns
        else:
            covered.append([ts[-1], end_ns])
    total = end_ns - start_ns
    covered_ns = sum(b - a for a, b in covered)
    uncovered, cursor = [], start_ns
    for a, b in covered:
        if a > cursor:
            uncovered.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end_ns:
        uncovered.append((cursor, end_ns))
    return {
        "interval_s": [start_ns / 1e9, end_ns / 1e9],
        "duration_s": total / 1e9,
        "covered_s": covered_ns / 1e9,
        "fraction": covered_ns / total if total > 0 else None,
        "gap_convention_s": gap_s,
        "uncovered": uncovered,
    }


def failure_periods(cov: dict, reason_at=None) -> dict:
    """Each uncovered stretch as a failure period, with recovery (never dropped).

    ``reason_at(start_ns, end_ns)`` explains a period (from the estimator's own status).
    A period recovers if coverage resumes before the interval ends. The first period, before
    any position at all, is the startup and is marked so; it still counts as failure time.
    """

    start, end = (int(round(x * 1e9)) for x in cov["interval_s"])
    periods = []
    for a, b in cov["uncovered"]:
        periods.append(
            {
                "start_s": a / 1e9,
                "end_s": b / 1e9,
                "duration_s": (b - a) / 1e9,
                "startup": a == start,
                "recovered": b < end,
                "reason": reason_at(a, b) if reason_at else None,
            }
        )
    later = [p for p in periods if not p["startup"]]
    return {
        "periods": periods,
        "count": len(periods),
        "failure_s": sum(p["duration_s"] for p in periods),
        "after_startup": {
            "count": len(later),
            "failure_s": sum(p["duration_s"] for p in later),
            "longest_s": max((p["duration_s"] for p in later), default=0.0),
            "recovered": sum(p["recovered"] for p in later),
            "not_recovered": sum(not p["recovered"] for p in later),
            "recovery_s": stats([p["duration_s"] for p in later if p["recovered"]]),
        },
    }
