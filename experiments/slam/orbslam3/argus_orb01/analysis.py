"""Check an ORB-SLAM3 history-probe run against the common pose contract (M3-ORB01, #90).

Reads the probe's online records (``poses``, ``batches``, ``events``, ``snapshots``,
``resources``) and answers the issue's record points with numbers:

- tracking, keyframes and sessions as they happened;
- genuine optimizations that changed already published capture-time poses while the
  estimator ran (which capture, by how much, when the correction became available);
- reconstruction: the probe's last history against ORB-SLAM3's own trajectory export;
- culled anchors (retained ancestry, or marked unresolved), resets and pure rebases;
- coherent snapshots (map-lock cut, pose-write counter, lock waits);
- every record mapped onto :mod:`argus_contracts` and validated by the shared models.

Evaluator ground truth is not read here.
"""

import gzip
import hashlib
import json
import statistics
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from argus_orb01 import geometry as g

PRODUCER = "uav-1/orbslam3-a"
UAV = "uav-1"
INSTANCE = "orbslam3-a"
CAMERA_FRAME = "uav_1/left_camera_optical"
RECONSTRUCTION_RULE = "orbslam3_reference_keyframe_v1"
HERE = Path(__file__).resolve().parents[1]
PROBE_SOURCE = HERE / "ros2_ws/src/argus_orbslam3_probe/src/history_probe.cpp"
PATCHES = sorted((HERE / "patches").glob("*.patch"))
CHANGE_M = 0.001  # a published pose counts as changed above 1 mm ...
CHANGE_DEG = 0.05  # ... or 0.05 degrees
MAJOR = {
    "imu_init",
    "inertial_ba1",
    "inertial_ba2",
    "inertial_refinement",
    "loop_sim3_correction",
    "loop_closed",
    "essential_graph",
    "essential_graph_4dof",
    "global_ba",
    "map_merge",
    "map_merge_inertial",
    "merge_local_ba",
    "merge_inertial_ba",
    "merge_essential_graph",
    "full_inertial_ba_applied",
}
STATE_TO_TRACKING = {
    "OK": "tracking",
    "OK_KLT": "tracking",
    "RECENTLY_LOST": "degraded",
    "LOST": "lost",
    "NOT_INITIALIZED": "initializing",
    "NO_IMAGES_YET": "initializing",
    "SYSTEM_NOT_READY": "unavailable",
}


def load_jsonl(path: Path) -> list[dict]:
    """A probe record file, or its gzip-compressed copy (``<name>.gz``) once a run is archived."""

    if path.exists():
        text = path.read_text()
    elif path.with_name(path.name + ".gz").exists():
        text = gzip.decompress(path.with_name(path.name + ".gz").read_bytes()).decode()
    else:
        return []
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _stats(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    v = sorted(values)
    return {
        "n": len(v),
        "mean": round(statistics.fmean(v), 3),
        "p50": round(v[len(v) // 2], 3),
        "p95": round(v[min(len(v) - 1, int(0.95 * len(v)))], 3),
        "max": round(v[-1], 3),
    }


class Run:
    """The probe's records for one run, indexed for the checks."""

    def __init__(self, run_dir: Path) -> None:
        self.dir = run_dir
        self.poses = load_jsonl(run_dir / "poses.jsonl")
        self.batches = load_jsonl(run_dir / "batches.jsonl")
        self.events = load_jsonl(run_dir / "events.jsonl")
        self.snapshots = load_jsonl(run_dir / "snapshots.jsonl")
        self.resources = load_jsonl(run_dir / "resources.jsonl")
        self.native_events = {e["seq"]: e for e in self.events if e["type"] == "native_event"}
        self.session_events = [e for e in self.events if e["type"] == "session_event"]
        self.status = [e for e in self.events if e["type"] == "status"]
        self.start = next((e for e in self.events if e["type"] == "probe_start"), {})
        self.end = next((e for e in self.events if e["type"] == "probe_end"), {})
        self.sessions: dict[str, dict] = {}
        for e in self.session_events:
            if e["kind"] in ("start", "reset", "new_map", "map_changed"):
                self.sessions[e["session"]] = {
                    "index": e["session_index"],
                    "reason": e["kind"],
                    "previous": e.get("previous"),
                    "native_map_id": e.get("native_map_id"),
                    "trigger_seq": e.get("trigger_seq"),
                    "rebases": {},
                }
        for e in self.session_events:
            if e["kind"] == "rebase":
                ev = self.native_events[e["trigger_seq"]]
                self.sessions[e["session"]]["rebases"][e["basis_to"]] = ev
        self.pose_by_seq = {p["seq"]: p for p in self.poses}

    def to_basis(
        self, session: str, pose: np.ndarray, from_basis: int, to_basis: int
    ) -> np.ndarray:
        """Express a session pose published in one basis in a later basis (exact rebases)."""

        for b in range(from_basis + 1, to_basis + 1):
            ev = self.sessions[session]["rebases"][b]
            pose = g.rebase(pose, ev["rotation"], ev["translation"], ev["scale"])
        return pose


# ---------------------------------------------------------------- record points


def tracking_summary(run: Run) -> dict[str, Any]:
    states: dict[str, int] = {}
    for p in run.poses:
        key = "dropped" if p.get("dropped") else p["state"]
        states[key] = states.get(key, 0) + 1
    with_pose = [p for p in run.poses if p.get("has_pose")]
    first_ok = next((p for p in run.poses if p.get("state") == "OK"), None)
    kf_created = sorted(
        {e["kf_id"] for e in run.native_events.values() if e["kind"] == "kf_culled"}
    )
    max_kf = max(
        (a[0] for b in run.batches for a in b.get("anchors", [])),
        default=-1,
    )
    return {
        "captures": len(run.poses),
        "by_state": states,
        "with_pose": len(with_pose),
        "first_tracking_stamp_s": first_ok["stamp_ns"] / 1e9 if first_ok else None,
        "first_capture_stamp_s": run.poses[0]["stamp_ns"] / 1e9 if run.poses else None,
        "last_capture_stamp_s": run.poses[-1]["stamp_ns"] / 1e9 if run.poses else None,
        "features": _stats([p["features"] for p in run.poses if "features" in p]),
        "tracked_points_when_tracking": _stats(
            [p["tracked_points"] for p in with_pose if "tracked_points" in p]
        ),
        "track_ms": _stats([p["track_ms"] for p in run.poses if "track_ms" in p]),
        "status_changes": [
            {
                "seq": e["seq"],
                "stamp_s": e["stamp_ns"] / 1e9,
                "from": e["from"],
                "to": e["to"],
                "session_index": run.sessions.get(e["session"], {}).get("index"),
            }
            for e in run.status
        ],
        "keyframes_max_native_id": max_kf,
        "keyframes_culled": len(kf_created),
    }


def corrections(run: Run) -> dict[str, Any]:
    """How online batches changed capture poses that had already been published."""

    per_batch = []
    best: dict[str, Any] | None = None
    prev_pose: dict[tuple[str, int], tuple[np.ndarray, int, int]] = {}
    for b in run.batches:
        if b.get("post_shutdown"):
            continue
        sess = b["session"]
        changed_pub, changed_rev = [], []
        src, dst = [], []
        for c in b["captures"]:
            seq, stamp = c[0], c[1]
            corrected = g.se3(c[5:12])
            p = run.pose_by_seq.get(seq)
            if (
                p
                and p.get("has_pose")
                and p["session"] == sess
                and p["avail_wall_ns"] < b["avail_wall_ns"]
            ):
                published = run.to_basis(sess, g.se3(p["T_map_cam"]), p["basis"], b["basis"])
                dt, dr = g.delta(published, corrected)
                if dt > CHANGE_M or dr > CHANGE_DEG:
                    changed_pub.append((dt, dr, seq))
                    src.append(published[:3, 3])
                    dst.append(corrected[:3, 3])
                    cand = {
                        "revision": b["revision"],
                        "session_index": b["session_index"],
                        "capture_sequence": seq,
                        "capture_stamp_s": stamp / 1e9,
                        "published": {
                            "pose_revision": p["pose_revision"],
                            "basis": p["basis"],
                            "available_sim_s": p["avail_sim_ns"] / 1e9,
                            "T_map_cam": p["T_map_cam"],
                        },
                        "corrected": {
                            "basis": b["basis"],
                            "available_sim_s": b["avail_sim_ns"] / 1e9,
                            "T_map_cam": c[5:12],
                            "anchor_kf": c[2],
                            "anchor_sequence": c[3],
                            "culled_ancestry": c[4],
                        },
                        "change_m": round(dt, 4),
                        "change_deg": round(dr, 4),
                        "causes": sorted({k for _, k, _ in b["cause_events"]}),
                        "seconds_after_capture": round((b["avail_sim_ns"] - stamp) / 1e9, 3),
                    }
                    major = bool(MAJOR & set(cand["causes"]))
                    if best is None or (major, dt) > (best["major"], best["change_m"]):
                        best = {**cand, "major": major}
            key = (sess, seq)
            if key in prev_pose:
                before, b_rev, b_basis = prev_pose[key]
                before = run.to_basis(sess, before, b_basis, b["basis"])
                dt, dr = g.delta(before, corrected)
                if dt > CHANGE_M or dr > CHANGE_DEG:
                    changed_rev.append((dt, dr))
            prev_pose[key] = (corrected, b["revision"], b["basis"])
        nonuniform = None
        if len(src) >= 3:
            _, rms = g.rigid_fit(np.array(src), np.array(dst))
            nonuniform = round(rms, 4)
        per_batch.append(
            {
                "revision": b["revision"],
                "session_index": b["session_index"],
                "basis": b["basis"],
                "available_sim_s": round(b["avail_sim_ns"] / 1e9, 3),
                "captures": len(b["captures"]),
                "anchors": len(b["anchors"]),
                "causes": sorted({k for _, k, _ in b["cause_events"]}),
                "published_changed": len(changed_pub),
                "published_max_change_m": round(max((x[0] for x in changed_pub), default=0.0), 4),
                "published_max_change_deg": round(max((x[1] for x in changed_pub), default=0.0), 4),
                "vs_previous_revision_changed": len(changed_rev),
                "vs_previous_revision_max_change_m": round(
                    max((x[0] for x in changed_rev), default=0.0), 4
                ),
                "vs_previous_revision_max_change_deg": round(
                    max((x[1] for x in changed_rev), default=0.0), 4
                ),
                "rigid_fit_rms_m": nonuniform,
            }
        )
    last_input_s = max((p["stamp_ns"] for p in run.poses), default=0) / 1e9
    major_batches = [x for x in per_batch if MAJOR & set(x["causes"])]
    return {
        "thresholds": {"change_m": CHANGE_M, "change_deg": CHANGE_DEG},
        "online_batches": len(per_batch),
        "batches_changing_published_poses": sum(1 for x in per_batch if x["published_changed"]),
        "major_batches": major_batches,
        "headline": best,
        "last_input_stamp_s": last_input_s,
        "per_batch": per_batch,
    }


def rebases(run: Run) -> list[dict]:
    out = []
    for s in run.sessions.values():
        for basis, ev in sorted(s["rebases"].items()):
            r = np.asarray(ev["rotation"], dtype=float).reshape(3, 3)
            angle = float(np.degrees(np.arccos(np.clip((np.trace(r) - 1) / 2, -1, 1))))
            out.append(
                {
                    "session_index": s["index"],
                    "basis_to": basis,
                    "native_event_seq": ev["seq"],
                    "rotation_deg": round(angle, 4),
                    "translation_m": ev["translation"],
                    "scale": ev["scale"],
                    "orthonormal_error": float(np.abs(r @ r.T - np.eye(3)).max()),
                    "geometry_preserving": abs(ev["scale"] - 1.0) < 1e-6,
                }
            )
    return out


def native_comparison(run: Run, t_b_c: np.ndarray) -> dict[str, Any] | None:
    """Last (post-shutdown) history against ORB-SLAM3's SaveTrajectoryEuRoC output."""

    path = run.dir / "native_frames_euroc.txt"
    # ORB-SLAM3 exports its largest map; compare with the post-shutdown history of that map.
    final = [b for b in run.batches if b.get("post_shutdown") and b["anchors"]]
    if not path.exists() or not final:
        return None
    b = max(final, key=lambda x: len(x["anchors"]))
    native = {}
    for line in path.read_text().splitlines():
        f = line.split()
        if len(f) == 8:
            native[round(float(f[0]))] = g.se3([float(x) for x in f[1:8]])
    anchors = sorted(b["anchors"], key=lambda a: a[0])
    t_c_b = g.inv(t_b_c)
    t_w_b0 = g.se3(anchors[0][3:10]) @ t_c_b
    errs_t, errs_r, chained = [], [], 0
    matched = 0
    for c in b["captures"]:
        n = native.get(c[1])
        if n is None:
            continue
        matched += 1
        ours = g.inv(t_w_b0) @ g.se3(c[5:12]) @ t_c_b
        dt, dr = g.delta(n, ours)
        errs_t.append(dt)
        errs_r.append(dr)
        chained += c[4] > 0
    return {
        "native_frames": len(native),
        "probe_captures": len(b["captures"]),
        "matched": matched,
        "matched_through_culled_ancestry": chained,
        "max_translation_error_m": max(errs_t, default=None),
        "max_rotation_error_deg": max(errs_r, default=None),
        "session_index": b["session_index"],
    }


def culling(run: Run) -> dict[str, Any]:
    culled_events = [e for e in run.native_events.values() if e["kind"] == "kf_culled"]
    out: dict[str, Any] = {"kf_culled_events": len(culled_events), "sessions": []}
    for sess, info in run.sessions.items():
        online = [b for b in run.batches if b["session"] == sess and not b.get("post_shutdown")]
        if not online:
            continue
        last = online[-1]
        chained = [c for c in last["captures"] if c[4] > 0]
        out["sessions"].append(
            {
                "session_index": info["index"],
                "last_online_revision": last["revision"],
                "captures": len(last["captures"]),
                "anchors": len(last["anchors"]),
                "culled_anchors_traversed": len(last["culled"]),
                "culled_anchor_own_captures": sum(1 for c in last["culled"] if c[1] >= 0),
                "captures_reconstructed_through_culled_ancestry": len(chained),
                "max_culled_chain": max((c[4] for c in chained), default=0),
                "unresolved": len(last["unresolved"]),
                "unresolved_reasons": sorted({u[1] for u in last["unresolved"]}),
            }
        )
    return out


def resets(run: Run) -> list[dict]:
    out = []
    for sess, s in run.sessions.items():
        if s["reason"] not in ("reset", "new_map"):
            continue
        prev = s["previous"]
        prev_b = [b for b in run.batches if b["session"] == prev and not b.get("post_shutdown")]
        new_b = [b for b in run.batches if b["session"] == sess]
        prev_seqs = {p["seq"] for p in run.poses if p.get("session") == prev}
        leak = sum(1 for b in new_b for c in b["captures"] if c[0] in prev_seqs)
        prev_kfs = {a[0] for b in prev_b for a in b["anchors"]}
        new_kfs = {a[0] for b in new_b for a in b["anchors"]}
        trigger = run.native_events.get(s["trigger_seq"], {})
        first = min((p["seq"] for p in run.poses if p.get("session") == sess), default=None)
        requested = next(
            (
                e
                for e in run.events
                if e["type"] == "probe_reset_request" and first is not None and e["seq"] == first
            ),
            None,
        )
        out.append(
            {
                "session_index": s["index"],
                "reason": s["reason"],
                "native_trigger": trigger.get("kind"),
                "native_map_id": s["native_map_id"],
                "previous_session_index": run.sessions.get(prev, {}).get("index"),
                "previous_native_map_id": run.sessions.get(prev, {}).get("native_map_id"),
                "induced_by_probe": bool(requested),
                "previous_last_revision": prev_b[-1]["revision"] if prev_b else None,
                "previous_last_revision_captures": len(prev_b[-1]["captures"]) if prev_b else 0,
                "new_session_batches": len(new_b),
                "new_session_first_capture": first,
                "previous_captures_in_new_session_batches": leak,
                "keyframe_ids_reused": bool(prev_kfs & new_kfs),
                "previous_max_kf": max(prev_kfs, default=None),
                "new_min_kf": min(new_kfs, default=None),
            }
        )
    return out


def snapshots(run: Run) -> dict[str, Any]:
    snaps = run.snapshots
    batches = [b for b in run.batches]
    order_ok = True
    last: dict[str, tuple[int, int]] = {}
    for b in batches:
        prev = last.get(b["session"])
        if prev and (b["revision"] != prev[0] + 1 or b["cut_seq"] < prev[1]):
            order_ok = False
        last[b["session"]] = (b["revision"], b["cut_seq"])
        if any(seq > b["cut_seq"] for seq, _, _ in b["cause_events"]):
            order_ok = False
    gaps = 0
    for b in batches:
        listed = {c[0] for c in b["captures"]} | {u[0] for u in b["unresolved"]}
        session_caps = {
            p["seq"]
            for p in run.poses
            if p.get("session") == b["session"] and p["seq"] <= max(listed, default=-1)
        }
        gaps += len(session_caps - listed)
    waits = [s["lock_wait_ms"] for s in snaps]
    return {
        "attempts": len(snaps),
        "locked": all(s["locked"] for s in snaps) if snaps else None,
        "coherent": sum(1 for s in snaps if s["coherent"]),
        "rejected_pose_written_during_read": sum(1 for s in snaps if not s["coherent"]),
        "lock_wait_ms": _stats(waits),
        "waited_over_5ms": sum(1 for w in waits if w > 5),
        "read_ms": _stats([s["read_ms"] for s in snaps]),
        "revisions_consecutive_and_cuts_monotonic": order_ok,
        "captures_missing_from_complete_batches": gaps,
    }


def resources(run: Run) -> dict[str, Any]:
    r = [x for x in run.resources if x["processed"] > 0]
    return {
        "cpu_pct": _stats([x["cpu_pct"] for x in r]),
        "rss_mb_max": max((x["rss_mb"] for x in run.resources), default=None),
        "hwm_mb": max((x["hwm_mb"] for x in run.resources), default=None),
        "threads_max": max((x["threads"] for x in run.resources), default=None),
        "dropped_pairs": run.end.get("dropped_pairs"),
        "imu_late": max((x["imu_late"] for x in run.resources), default=None),
        "batch_read_ms": _stats([b["snapshot"]["read_ms"] for b in run.batches]),
        "init_ms": run.start.get("init_ms"),
        "shutdown_ms": run.end.get("shutdown_ms"),
    }


# ---------------------------------------------------------------- argus_contracts mapping


def _uuid4(*parts: object) -> uuid.UUID:
    """A stable UUID4-shaped ID derived from ``parts`` (so a rerun maps to the same IDs)."""

    u = uuid.uuid5(uuid.NAMESPACE_URL, "argus-orb01:" + ":".join(map(str, parts)))
    b = bytearray(u.bytes)
    b[6] = (b[6] & 0x0F) | 0x40
    b[8] = (b[8] & 0x3F) | 0x80
    return uuid.UUID(bytes=bytes(b))


def _digest(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in paths:
        h.update(p.read_bytes())
    return "sha256:" + h.hexdigest()


def _frame(session_index: int, basis: int) -> str:
    return f"orbslam3_a/s{session_index}_b{basis}"


def _transform(parent: str, child: str, mat: np.ndarray) -> dict:
    qx, qy, qz, qw = g.rot_to_quat(mat[:3, :3])
    t = mat[:3, 3]
    return {
        "parent_frame": parent,
        "child_frame": child,
        "translation_m": {"x": float(t[0]), "y": float(t[1]), "z": float(t[2])},
        "rotation_xyzw": {"x": qx, "y": qy, "z": qz, "w": qw},
    }


def contract_records(run: Run, sample_every: int = 1, culled_policy: str = "ancestry") -> dict:
    """Map the run onto argus_contracts and validate every record with the shared models."""

    from argus_contracts.observations import (
        EstimatorDeclaration,
        PoseRevisionBatch,
        PoseSample,
        SessionEvent,
    )

    run_id = _uuid4(run.dir.name, "run")
    seq = iter(range(10**9))
    counts: dict[str, int] = {}
    errors: list[str] = []

    def meta(kind: str, key: object, sim_ns: int, wall_ns: int) -> dict:
        return {
            "schema_version": 1,
            "event_id": _uuid4(run.dir.name, kind, key),
            "run_id": run_id,
            "producer_id": PRODUCER,
            "sequence": next(seq),
            "simulation_time_ns": sim_ns,
            "recorded_at": datetime.fromtimestamp(wall_ns / 1e9, tz=UTC),
        }

    def check(model, name: str, data: dict) -> None:
        try:
            model.model_validate(data)
            counts[name] = counts.get(name, 0) + 1
        except Exception as e:  # noqa: BLE001 - report every rejection
            counts[name + "_rejected"] = counts.get(name + "_rejected", 0) + 1
            if len(errors) < 10:
                errors.append(f"{name}: {e}".splitlines()[0] + " | " + str(e).splitlines()[-1])

    def session_ref(uuid_str: str) -> dict:
        return {"uav_id": UAV, "estimator_instance_id": INSTANCE, "map_session_id": uuid_str}

    first_wall = run.start.get("wall_ns") or (run.poses[0]["avail_wall_ns"] if run.poses else 0)
    settings_meta = (
        json.loads((run.dir / "settings.json").read_text())
        if (run.dir / "settings.json").exists()
        else {}
    )
    check(
        EstimatorDeclaration,
        "EstimatorDeclaration",
        {
            "metadata": meta("declaration", 0, 0, first_wall),
            "uav_id": UAV,
            "estimator_instance_id": INSTANCE,
            "pipeline": "orb_slam3_stereo_inertial",
            "upstream_ref": "UZ-SLAMLab/ORB_SLAM3@4452a3c4+" + _digest(PATCHES)[7:19],
            "config_sha256": settings_meta.get("settings_sha256", "sha256:" + "0" * 64),
            "wrapper_sha256": _digest([PROBE_SOURCE]),
            "clock": "simulation",
            "capabilities": {
                "historical_corrections": "native",
                "keyframes": "native",
                "loop_closure": "native",
                "covariance": "unavailable",
            },
            "correction_batches": "complete",
        },
    )
    for p in run.poses:
        if not p.get("has_pose"):
            continue
        s = run.sessions[p["session"]]
        tracking = STATE_TO_TRACKING.get(p["state"], "unavailable")
        check(
            PoseSample,
            "PoseSample",
            {
                "metadata": meta("pose", p["seq"], p["avail_sim_ns"], p["avail_wall_ns"]),
                "capture_pose": {
                    **session_ref(p["session"]),
                    "capture_sequence": p["seq"],
                    "capture_time_ns": p["stamp_ns"],
                },
                "pose": _transform(
                    _frame(s["index"], p["basis"]), CAMERA_FRAME, g.se3(p["T_map_cam"])
                ),
                "tracking": tracking,
                "pose_revision": p["pose_revision"],
                "availability_time_ns": p["avail_sim_ns"],
                "covariance": "unavailable",
            },
        )
    for e in run.status:
        s = run.sessions.get(e["session"])
        if not s:
            continue
        check(
            SessionEvent,
            "SessionEvent.status",
            {
                "metadata": meta("status", e["seq"], e["stamp_ns"], e["wall_ns"]),
                "session": session_ref(e["session"]),
                "kind": "status",
                "tracking": STATE_TO_TRACKING.get(e["to"], "unavailable"),
                "native_reason": f"ORB-SLAM3 Tracking::{e['to']}",
            },
        )
    for e in run.session_events:
        s = run.sessions[e["session"]]
        sim = e.get("avail_sim_ns") or 0
        if e["kind"] in ("reset", "new_map"):
            check(
                SessionEvent,
                "SessionEvent.reset",
                {
                    "metadata": meta("session", e["trigger_seq"], sim, e["wall_ns"]),
                    "session": session_ref(e["session"]),
                    "kind": "reset",
                    "tracking": "initializing",
                    "native_reason": f"native {run.native_events[e['trigger_seq']]['kind']}",
                    "previous_session_id": e["previous"],
                },
            )
        elif e["kind"] == "rebase":
            ev = run.native_events[e["trigger_seq"]]
            t_new_old = np.eye(4)
            t_new_old[:3, :3] = np.asarray(ev["rotation"]).reshape(3, 3)
            t_new_old[:3, 3] = ev["translation"]
            if abs(ev["scale"] - 1.0) > 1e-6:
                errors.append(f"rebase {ev['seq']} has scale {ev['scale']}: not a Transform")
                continue
            check(
                SessionEvent,
                "SessionEvent.rebase",
                {
                    "metadata": meta("rebase", e["trigger_seq"], sim, e["wall_ns"]),
                    "session": session_ref(e["session"]),
                    "kind": "rebase",
                    "tracking": "tracking",
                    "native_reason": "ORB-SLAM3 Map::ApplyScaledRotation (inertial initialization)",
                    "rebase": _transform(
                        _frame(s["index"], e["basis_from"]),
                        _frame(s["index"], e["basis_to"]),
                        g.inv(t_new_old),
                    ),
                },
            )
    for i, b in enumerate(run.batches):
        if i % sample_every and not b.get("post_shutdown"):
            continue
        parent = _frame(b["session_index"], b["basis"])
        culled_seqs = {c[1] for c in b["culled"] if c[1] >= 0}
        corrected = []
        for c in b["captures"]:
            seq_, stamp, _, anchor_seq, chain = c[0], c[1], c[2], c[3], c[4]
            if anchor_seq < 0:
                counts["capture_anchor_unknown"] = counts.get("capture_anchor_unknown", 0) + 1
                continue
            if culled_policy == "unresolve" and (chain > 0 or seq_ in culled_seqs):
                continue
            native = anchor_seq == seq_ and chain == 0
            corrected.append(
                {
                    "capture_sequence": seq_,
                    "capture_time_ns": stamp,
                    "pose": _transform(parent, CAMERA_FRAME, g.se3(c[5:12])),
                    "origin": "native" if native else "reconstructed",
                    "anchor_sequence": None if native else anchor_seq,
                    "reconstruction_rule": None if native else RECONSTRUCTION_RULE,
                }
            )
        kinds = {k for _, k, _ in b["cause_events"]}
        cause = (
            "loop_closure"
            if kinds
            & {"loop_sim3_correction", "loop_closed", "essential_graph", "essential_graph_4dof"}
            else "map_merge"
            if any(k.startswith("merge") or k.startswith("map_merge") for k in kinds)
            else "global_optimization"
            if kinds
            & {"imu_init", "inertial_ba1", "inertial_ba2", "inertial_refinement", "global_ba"}
            else "other"
        )
        data = {
            "metadata": meta(
                "batch", (b["session"], b["revision"]), b["avail_sim_ns"], b["avail_wall_ns"]
            ),
            "session": session_ref(b["session"]),
            "batch_id": _uuid4(run.dir.name, "batch", b["session"], b["revision"]),
            "revision": b["revision"],
            "kind": "complete",
            "corrected": corrected,
            "culled_anchors": sorted(culled_seqs) if culled_policy == "unresolve" else [],
            "correction_available_time_ns": b["avail_sim_ns"],
            "cause": cause,
            "cause_detail": ", ".join(sorted(kinds))[:500] or None,
        }
        if not corrected and not data["culled_anchors"]:
            counts["batch_without_poses"] = counts.get("batch_without_poses", 0) + 1
            continue
        check(PoseRevisionBatch, "PoseRevisionBatch", data)
    return {"culled_policy": culled_policy, "counts": counts, "errors": errors}


# ---------------------------------------------------------------- entry points


def analyze(run_dir: Path, calibration: Path, sample_every: int = 1) -> dict[str, Any]:
    from argus_orb01.settings import _extrinsic, homogeneous

    cal = json.loads(calibration.read_text())
    t_b_c = np.array(homogeneous(_extrinsic(cal, cal["frames"]["imu"], cal["frames"]["left"])))
    run = Run(run_dir)
    report: dict[str, Any] = {
        "run": run_dir.name,
        "probe": run.start,
        "probe_end": run.end,
        "sessions": [
            {
                "session_index": s["index"],
                "reason": s["reason"],
                "native_map_id": s["native_map_id"],
            }
            for s in run.sessions.values()
        ],
        "tracking": tracking_summary(run),
        "corrections": corrections(run),
        "rebases": rebases(run),
        "native_comparison": native_comparison(run, t_b_c),
        "culling": culling(run),
        "resets": resets(run),
        "snapshots": snapshots(run),
        "resources": resources(run),
        "contract": {
            "ancestry": contract_records(run, sample_every, "ancestry"),
            "unresolve": contract_records(run, max(sample_every, 10), "unresolve"),
        },
    }
    rejected = sum(
        v
        for c in report["contract"].values()
        for k, v in c["counts"].items()
        if k.endswith("_rejected")
    )
    report["verdict"] = {
        "contract_records_valid": rejected == 0
        and not any(c["errors"] for c in report["contract"].values()),
        "online_correction_of_published_pose": bool(
            report["corrections"]["headline"] and report["corrections"]["headline"]["major"]
        ),
        "snapshots_coherent": report["snapshots"]["rejected_pose_written_during_read"] == 0,
    }
    return report


def summary_text(r: dict) -> str:
    t, c, s = r["tracking"], r["corrections"], r["snapshots"]
    lines = [
        f"run {r['run']}: {t['captures']} captures, {t['with_pose']} with pose, states {t['by_state']}",
        f"sessions: {[(x['session_index'], x['reason']) for x in r['sessions']]}",
        f"online batches {c['online_batches']}, changing published poses {c['batches_changing_published_poses']}",
    ]
    h = c["headline"]
    if h:
        lines.append(
            f"headline: rev {h['revision']} {h['causes']} capture {h['capture_sequence']} "
            f"(t={h['capture_stamp_s']:.2f}s) changed {h['change_m']} m / {h['change_deg']} deg, "
            f"available at {h['corrected']['available_sim_s']:.2f}s"
        )
    lines.append(
        f"snapshots: {s['attempts']} attempts, {s['rejected_pose_written_during_read']} rejected, "
        f"lock wait {s['lock_wait_ms']}"
    )
    lines.append(f"native comparison: {r['native_comparison']}")
    lines.append(f"verdict: {r['verdict']}")
    return "\n".join(lines)
