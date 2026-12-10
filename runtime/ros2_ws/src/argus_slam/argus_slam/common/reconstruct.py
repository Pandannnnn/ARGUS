"""Capture-pose reconstruction from corrected native anchors (ADR 0026, Q13).

Rule ``anchor_relative_odometry/v1``: a capture without its own corrected native pose takes
its anchor's corrected pose composed with the relative transform between anchor and capture
that the estimator itself produced online, in one continuous odometry frame:

    T_map_c = T_map_a(corrected) · T_odom_a⁻¹ · T_odom_c

The anchor is the latest anchor captured at or before the capture, or, for captures before
the first anchor, the earliest anchor after it. Both must belong to the same map session.
This keeps the measured relative motion; it is not nearest-keyframe substitution, which
would copy the anchor's pose onto the capture.

Validation compares reconstructions with native corrected poses the rule did not use
(leave-one-out over anchors): translation, rotation and the location error induced at a point
some metres along the camera's optical axis.
"""

from __future__ import annotations

import bisect
import math
import statistics
from dataclasses import dataclass

from argus_slam.common.geometry import Pose, induced_point_error, pose_error

RULE = "anchor_relative_odometry/v1"


@dataclass(frozen=True)
class Anchor:
    sequence: int
    time_ns: int
    corrected: Pose
    odom: Pose


@dataclass(frozen=True)
class Capture:
    sequence: int
    time_ns: int
    odom: Pose


@dataclass(frozen=True)
class Reconstructed:
    sequence: int
    time_ns: int
    pose: Pose
    anchor_sequence: int


def choose_anchor(anchors: list[Anchor], time_ns: int) -> Anchor | None:
    """Latest anchor at or before ``time_ns``, else the earliest after it (anchors by time)."""

    if not anchors:
        return None
    times = [a.time_ns for a in anchors]
    i = bisect.bisect_right(times, time_ns)
    return anchors[i - 1] if i > 0 else anchors[0]


def reconstruct_one(anchor: Anchor, capture: Capture) -> Pose:
    return anchor.corrected.compose(anchor.odom.inverse()).compose(capture.odom)


def reconstruct(anchors: list[Anchor], captures: list[Capture]) -> list[Reconstructed]:
    """Corrected poses of every capture that is not itself an anchor."""

    ordered = sorted(anchors, key=lambda a: a.time_ns)
    own = {a.sequence for a in ordered}
    out = []
    for c in captures:
        if c.sequence in own:
            continue
        a = choose_anchor(ordered, c.time_ns)
        if a is None:
            continue
        out.append(Reconstructed(c.sequence, c.time_ns, reconstruct_one(a, c), a.sequence))
    return out


def _summary(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "p95": p95,
        "max": ordered[-1],
    }


def validate_leave_one_out(
    anchors: list[Anchor],
    body_to_camera: Pose,
    ranges_m: tuple[float, ...] = (10.0, 20.0, 40.0),
) -> dict:
    """Reconstruct each anchor from its predecessor and compare with its native pose.

    ``body_to_camera`` is ``T_body_camera`` (the pose's child frame to the camera's optical
    frame), so induced errors are for a point ``r`` metres along the optical axis.
    """

    ordered = sorted(anchors, key=lambda a: a.time_ns)
    trans, rot, gaps = [], [], []
    induced: dict[float, list[float]] = {r: [] for r in ranges_m}
    for prev, cur in zip(ordered, ordered[1:], strict=False):
        rebuilt = reconstruct_one(prev, Capture(cur.sequence, cur.time_ns, cur.odom))
        dt, dr = pose_error(rebuilt, cur.corrected)
        trans.append(dt)
        rot.append(math.degrees(dr))
        gaps.append((cur.time_ns - prev.time_ns) / 1e9)
        cam_a = rebuilt.compose(body_to_camera)
        cam_b = cur.corrected.compose(body_to_camera)
        for r in ranges_m:
            induced[r].append(induced_point_error(cam_a, cam_b, (0.0, 0.0, r)))
    return {
        "rule": RULE,
        "method": "leave-one-out: each native anchor rebuilt from its predecessor anchor",
        "pairs": len(trans),
        "anchor_gap_s": _summary(gaps),
        "translation_m": _summary(trans),
        "rotation_deg": _summary(rot),
        "induced_location_error_m": {f"{r:g}": _summary(v) for r, v in induced.items()},
    }
