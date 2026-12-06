"""Initialization-only alignment of an estimator map to the metric mission frame (ADR 0026).

The window (owner decision for #91 and #99, amended 2026-12-06): the first 10 s after the
estimator's IMU initialization. If the estimator has not initialized within 30 s of takeoff,
there is no alignment, and positions stay unresolved for that flight. Only run inputs are used.

The map is gravity-aligned (stereo-inertial), so only yaw and translation are estimated, never
scale. Yaw comes from the body heading (estimator body vs the reference attitude), which is
observable even while the vehicle climbs vertically or stands still, and translation from body
positions. The residuals are kept as the measured initialization error. The result is frozen:
nothing later refits it, and a genuine historical correction must move mission coordinates.

References must be PX4's sensor-derived navigation outputs. Simulator poses, spawn metadata,
ground-truth topics and evaluator fitting are refused by name.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass

from argus_slam.common.geometry import Pose, q_from_yaw, q_yaw

WINDOW_S = 10.0
"""The window is the first 10 s after the estimator's IMU initialization."""
INIT_DEADLINE_S = 30.0
"""No alignment if the estimator has not initialized within 30 s of takeoff."""
TAKEOFF_RISE_M = 0.5
"""Takeoff: the reference altitude first rises this far above its first sample."""
PAIRING_TOLERANCE_NS = 20_000_000
MIN_PAIRS = 10

PERMITTED_SOURCES = (
    "px4/vehicle_local_position",
    "px4/vehicle_attitude",
    "px4/vehicle_global_position",
)
_TRUTH_MARKERS = ("groundtruth", "ground_truth", "/world/", "/model/", "gazebo", "spawn", "truth")


class RefusedSource(ValueError):
    pass


def check_source(name: str) -> None:
    lowered = name.lower()
    if any(marker in lowered for marker in _TRUTH_MARKERS):
        raise RefusedSource(f"{name!r}: simulator/evaluator truth is never an alignment input")
    if not any(lowered.endswith(p) or lowered == p for p in PERMITTED_SOURCES):
        raise RefusedSource(f"{name!r} is not a permitted PX4 sensor-derived navigation output")


def ned_to_enu(north: float, east: float, down: float) -> tuple[float, float, float]:
    return (east, north, -down)


def frd_heading_to_flu_enu_yaw(heading_ned: float) -> float:
    """PX4 heading (FRD body in NED, clockwise from north) → FLU body yaw in ENU."""

    return math.atan2(math.sin(math.pi / 2 - heading_ned), math.cos(math.pi / 2 - heading_ned))


@dataclass(frozen=True)
class Reference:
    time_ns: int
    position_enu: tuple[float, float, float]
    yaw_enu: float  # FLU body heading in ENU


@dataclass(frozen=True)
class EstimatorBodyPose:
    time_ns: int
    pose: Pose  # T_map_body, body = the same physical frame as the reference (FLU base_link)


def takeoff_time(references: list[Reference], rise_m: float = TAKEOFF_RISE_M) -> int | None:
    """When the reference altitude first rises ``rise_m`` above its first sample."""

    refs = sorted(references, key=lambda r: r.time_ns)
    if not refs:
        return None
    ground = refs[0].position_enu[2]
    return next((r.time_ns for r in refs if r.position_enu[2] >= ground + rise_m), None)


def startup_window(
    init_time_ns: int | None,
    takeoff_time_ns: int | None,
    window_s: float = WINDOW_S,
    init_deadline_s: float = INIT_DEADLINE_S,
) -> dict:
    """The fixed window, or why there is none."""

    if init_time_ns is None:
        return {"status": "alignment_missing", "reason": "estimator never initialized"}
    if takeoff_time_ns is None:
        return {"status": "alignment_missing", "reason": "no takeoff in the references"}
    if init_time_ns > takeoff_time_ns + int(init_deadline_s * 1e9):
        return {
            "status": "alignment_missing",
            "reason": f"estimator initialized more than {init_deadline_s:g} s after takeoff",
            "init_time_ns": init_time_ns,
            "takeoff_ns": takeoff_time_ns,
        }
    return {
        "status": "window",
        "start_ns": init_time_ns,
        "end_ns": init_time_ns + int(window_s * 1e9),
        "takeoff_ns": takeoff_time_ns,
    }


def _wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def fit(window: dict, estimates: list[EstimatorBodyPose], references: list[Reference]) -> dict:
    """Yaw and translation of ``T_mission_map`` from pairs inside the window; no scale."""

    if window.get("status") != "window":
        return window
    refs = sorted(references, key=lambda r: r.time_ns)
    times = [r.time_ns for r in refs]
    pairs = []
    for e in estimates:
        if not window["start_ns"] <= e.time_ns <= window["end_ns"]:
            continue
        i = bisect.bisect_left(times, e.time_ns)
        near = [refs[j] for j in (i - 1, i) if 0 <= j < len(refs)]
        if not near:
            continue
        r = min(near, key=lambda r: abs(r.time_ns - e.time_ns))
        if abs(r.time_ns - e.time_ns) <= PAIRING_TOLERANCE_NS:
            pairs.append((e, r))
    if len(pairs) < MIN_PAIRS:
        return window | {
            "status": "alignment_missing",
            "reason": f"{len(pairs)} paired samples in the window (need {MIN_PAIRS})",
        }
    diffs = [_wrap(r.yaw_enu - q_yaw(e.pose.q)) for e, r in pairs]
    yaw = math.atan2(sum(math.sin(d) for d in diffs), sum(math.cos(d) for d in diffs))
    rot = Pose((0.0, 0.0, 0.0), q_from_yaw(yaw))
    offsets = [
        tuple(r.position_enu[k] - rot.apply(e.pose.t)[k] for k in range(3)) for e, r in pairs
    ]
    t = tuple(sum(o[k] for o in offsets) / len(offsets) for k in range(3))
    mission_from_map = Pose(t, q_from_yaw(yaw))
    pos_res = [math.dist(mission_from_map.apply(e.pose.t), r.position_enu) for e, r in pairs]
    yaw_res = [math.degrees(_wrap(d - yaw)) for d in diffs]
    return window | {
        "status": "aligned",
        "frozen": True,
        "pairs": len(pairs),
        "yaw_rad": yaw,
        "translation_m": list(t),
        "scale_fitted": False,
        "position_residual_rms_m": math.sqrt(sum(x * x for x in pos_res) / len(pos_res)),
        "position_residual_max_m": max(pos_res),
        "yaw_residual_rms_deg": math.sqrt(sum(x * x for x in yaw_res) / len(yaw_res)),
    }


def mission_pose(alignment: dict, pose: Pose) -> Pose | None:
    """``T_mission_body`` under a frozen alignment, or None while unresolved."""

    if alignment.get("status") != "aligned":
        return None
    return Pose(tuple(alignment["translation_m"]), q_from_yaw(alignment["yaw_rad"])).compose(pose)
