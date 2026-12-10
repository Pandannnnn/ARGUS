"""Initialization-only alignment of an estimator map to the metric mission frame (ADR 0026).

The window (owner decision of 2026-12-10, #99 and #91): ``WINDOW_S`` = 10 s starting at the
later of the estimator's IMU initialization and takeoff, so an estimator that initializes on the
ground is aligned on flight, not on the pad. If the estimator has not initialized within
``INIT_DEADLINE_S`` = 30 s of takeoff, there is no alignment, and positions stay unresolved for
that flight. Takeoff is the first reference at least ``TAKEOFF_CLIMB_M`` above the first one.

Re-fit after corrections (owner decision of 2026-12-10, #99 and #91): whenever a revision batch
corrects poses of captures inside the window, :class:`AlignmentVersions` re-fits from the same
window and the same references against the corrected poses. Each re-fit is a new alignment
version linked to the revision that caused it; the window never moves, and earlier versions are
kept as they were.

The map is gravity-aligned (stereo-inertial), so only yaw and translation are estimated, never
scale. Yaw comes from the body heading (estimator body vs the reference attitude) and
translation from body positions. The residuals are kept as the measured initialization error. Each
version is frozen: only a correction of a capture inside the window produces a new version (above),
and a genuine historical correction outside the window must move mission coordinates.

References must be PX4's sensor-derived navigation outputs. Simulator poses, spawn metadata,
ground-truth topics and evaluator fitting are refused by name.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field

from argus_slam.common.geometry import Pose, q_from_yaw, q_yaw

WINDOW_S = 10.0
"""The alignment window: 10 s from the later of IMU initialization and takeoff."""
INIT_DEADLINE_S = 30.0
"""No alignment if the estimator has not initialized within 30 s of takeoff."""
TAKEOFF_CLIMB_M = 0.5
"""Takeoff: the first reference at least this far above the first reference."""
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


def takeoff_time(references: list[Reference]) -> int | None:
    refs = sorted(references, key=lambda r: r.time_ns)
    if not refs:
        return None
    ground = refs[0].position_enu[2]
    return next((r.time_ns for r in refs if r.position_enu[2] - ground >= TAKEOFF_CLIMB_M), None)


def startup_window(
    init_time_ns: int | None,
    references: list[Reference],
    window_s: float = WINDOW_S,
    init_deadline_s: float = INIT_DEADLINE_S,
) -> dict:
    """The fixed window, or why there is none (as far as the references show it)."""

    takeoff = takeoff_time(references)
    deadline = None if takeoff is None else takeoff + int(init_deadline_s * 1e9)
    if init_time_ns is None:
        return {
            "status": "alignment_missing",
            "reason": "estimator never initialized",
            "takeoff_ns": takeoff,
        }
    if takeoff is None:
        return {"status": "alignment_missing", "reason": "no takeoff in the references"}
    if init_time_ns > deadline:
        return {
            "status": "alignment_missing",
            "reason": f"estimator initialized more than {init_deadline_s:g} s after takeoff",
            "init_time_ns": init_time_ns,
            "takeoff_ns": takeoff,
        }
    start = max(init_time_ns, takeoff)
    return {
        "status": "window",
        "start_ns": start,
        "end_ns": start + int(window_s * 1e9),
        "start_reason": "initialization" if init_time_ns >= takeoff else "takeoff",
        "takeoff_ns": takeoff,
        "init_after_takeoff_s": (init_time_ns - takeoff) / 1e9,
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
        "alignment_version": 1,
        "pairs": len(pairs),
        "yaw_rad": yaw,
        "translation_m": list(t),
        "scale_fitted": False,
        "position_residual_rms_m": math.sqrt(sum(x * x for x in pos_res) / len(pos_res)),
        "position_residual_max_m": max(pos_res),
        "yaw_residual_rms_deg": math.sqrt(sum(x * x for x in yaw_res) / len(yaw_res)),
    }


@dataclass
class AlignmentVersions:
    """The startup alignment and its re-fits after history corrections, for one map session.

    ``estimates`` holds the latest pose of each capture inside the window (capture time →
    ``T_map_body``). :meth:`initial` fits once the window can be decided; :meth:`on_correction`
    takes one revision batch's corrected poses and, if any capture lies inside the window,
    appends a new version fitted from the same window and references.
    """

    window: dict
    references: list[Reference]
    estimates: dict[int, Pose] = field(default_factory=dict)
    versions: list[dict] = field(default_factory=list)

    def _inside(self, time_ns: int) -> bool:
        w = self.window
        return w.get("status") == "window" and w["start_ns"] <= time_ns <= w["end_ns"]

    def _fit(self) -> dict:
        ests = [EstimatorBodyPose(t, p) for t, p in sorted(self.estimates.items())]
        return fit(self.window, ests, self.references)

    def initial(self, estimates: list[EstimatorBodyPose]) -> dict:
        self.estimates = {e.time_ns: e.pose for e in estimates if self._inside(e.time_ns)}
        result = self._fit() | {"cause": "startup window"}
        self.versions.append(result)
        return result

    def on_correction(
        self, corrected: dict[int, Pose], *, revision: int, batch_id: str, available_ns: int
    ) -> dict | None:
        inside = {t: p for t, p in corrected.items() if self._inside(t)}
        if not inside or not self.versions:
            return None
        self.estimates |= inside
        result = self._fit() | {
            "alignment_version": len(self.versions) + 1,
            "cause": "revision",
            "revision": revision,
            "batch_id": batch_id,
            "available_ns": available_ns,
            "corrected_in_window": len(inside),
        }
        self.versions.append(result)
        return result

    @property
    def latest(self) -> dict | None:
        return self.versions[-1] if self.versions else None


def mission_pose(alignment: dict, pose: Pose) -> Pose | None:
    """``T_mission_body`` under a frozen alignment, or None while unresolved."""

    if alignment.get("status") != "aligned":
        return None
    return Pose(tuple(alignment["translation_m"]), q_from_yaw(alignment["yaw_rad"])).compose(pose)
