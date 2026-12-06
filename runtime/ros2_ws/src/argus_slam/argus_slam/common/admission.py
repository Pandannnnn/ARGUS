"""Primary history admission check over one run's records (ADR 0025/0026, Q6).

Primary admission needs *operational* corrected historical poses: the estimator declares
historical corrections and, in the run, a native optimization actually delivers a revision
batch that changes earlier captures' poses, with its availability time. An odometry-only path
(no declared corrections, no batches, or only a latest-pose/drift transform) fails. The check
reads only the normalized records, so it is the same for every estimator.

Poses are compared in one frame per session: a declared rebase (``SessionEvent`` ``rebase``,
the new map frame expressed in the old one) links the frames exactly, so a pure change of basis
moves no capture here, while a genuine correction does.
"""

from __future__ import annotations

from argus_slam.common.geometry import Pose, pose_error
from argus_slam.common.records import (
    ESTIMATOR_DECLARATION,
    POSE_REVISION_BATCH,
    POSE_SAMPLE,
    SESSION_EVENT,
    pose_of,
)

NATIVE_OPTIMIZATION_CAUSES = ("loop_closure", "global_optimization", "relocalization", "map_merge")
MOVED_M = 0.01
"""A capture counts as corrected when its pose moves more than this (1 cm)."""
NONUNIFORM_M = 0.01
"""A batch is nonuniform when its per-capture position changes differ by more than this."""


def admission(lines: list[dict]) -> dict:
    """``lines`` are run-log envelopes (``argus_slam.common.runlog.read``)."""

    declarations = [ln["record"] for ln in lines if ln["record_type"] == ESTIMATOR_DECLARATION]
    reasons: list[str] = []
    if not declarations:
        return {"admitted": False, "reasons": ["no estimator declaration"]}
    caps = declarations[-1]["capabilities"]
    if caps["historical_corrections"] == "unavailable":
        reasons.append("odometry_only: historical corrections are declared unavailable")

    latest: dict[tuple[str, int], tuple] = {}  # (session, capture seq) → (pose, time)
    frames: dict[str, Pose] = {}  # map frame → its pose in the first frame of its rebase chain

    def common(transform: dict) -> Pose:
        base = frames.get(transform["parent_frame"], Pose.identity())
        return base.compose(pose_of(transform))

    batches = []
    for ln in lines:
        rec = ln["record"]
        if ln["record_type"] == SESSION_EVENT and rec.get("rebase"):
            rb = rec["rebase"]
            frames[rb["child_frame"]] = common(rb)
        elif ln["record_type"] == POSE_SAMPLE:
            ref = rec["capture_pose"]
            key = (ref["map_session_id"], ref["capture_sequence"])
            latest[key] = (common(rec["pose"]), ref["capture_time_ns"])
        elif ln["record_type"] == POSE_REVISION_BATCH:
            sid = rec["session"]["map_session_id"]
            moved, deltas = [], []
            for c in rec["corrected"]:
                key = (sid, c["capture_sequence"])
                new = common(c["pose"])
                if key in latest:
                    dt, _ = pose_error(latest[key][0], new)
                    delta = tuple(new.t[k] - latest[key][0].t[k] for k in range(3))
                    deltas.append(delta)
                    if dt > MOVED_M:
                        moved.append(c)
                latest[key] = (new, c["capture_time_ns"])
            spread = 0.0
            if deltas:
                mean = [sum(d[k] for d in deltas) / len(deltas) for k in range(3)]
                spread = max(sum((d[k] - mean[k]) ** 2 for k in range(3)) ** 0.5 for d in deltas)
            batches.append(
                {
                    "revision": rec["revision"],
                    "kind": rec["kind"],
                    "cause": rec["cause"],
                    "available_ns": rec["correction_available_time_ns"],
                    "corrected": len(rec["corrected"]),
                    "native": sum(c["origin"] == "native" for c in rec["corrected"]),
                    "moved_historical": len(moved),
                    "oldest_moved_capture_ns": min(
                        (c["capture_time_ns"] for c in moved), default=None
                    ),
                    "nonuniform": spread > NONUNIFORM_M,
                    "delta_spread_m": spread,
                }
            )
    optimizations = [
        b
        for b in batches
        if b["cause"] in NATIVE_OPTIMIZATION_CAUSES and b["moved_historical"] > 0 and b["native"]
    ]
    if caps["historical_corrections"] != "unavailable" and not optimizations:
        reasons.append(
            "no native optimization moved earlier capture poses in this run "
            "(declared capability, not demonstrated here)"
        )
    return {
        "admitted": not reasons,
        "reasons": reasons,
        "declared": caps,
        "batches": len(batches),
        "native_optimization_batches": len(optimizations),
        "nonuniform_optimization_batches": sum(b["nonuniform"] for b in optimizations),
        "batch_summary": batches,
    }
