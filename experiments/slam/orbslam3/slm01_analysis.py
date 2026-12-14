"""Analysis of one M2-SLM01 (#91) run folder (uv run: validates against ``argus_contracts``).

Reads ``records.jsonl`` (the normalized records the adapter emitted online), ``alignment.json``
(the frozen startup alignment, or why there is none), ``native/`` (the ORB-SLAM3 node's raw
export, for audit and the native checks of M3-ORB01) and the replayed archive's index. It
answers the #91 contract with numbers: contract validity, coverage, latency growth, sessions
and resets, the memory state the records produce against ORB-SLAM3's own history, admission,
reconstruction, alignment and which positions stay unresolved.

With a PX4 ulog it adds an OFFLINE comparison: the same window rule applied to PX4's estimate
from the ulog. It is labelled as such; it is never an input of the run, and PX4's estimate is
not ground truth. Evaluator ground truth is not read here.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from pathlib import Path

from argus_contracts.observations import (
    EstimatorDeclaration,
    EstimatorMeasurement,
    PoseRevisionBatch,
    PoseSample,
    SessionEvent,
)
from argus_orb01 import analysis as orb
from argus_orb01.settings import _extrinsic, homogeneous
from argus_slam.common import aligner as alg
from argus_slam.common import alignment as al
from argus_slam.common import records as rec
from argus_slam.common import runlog
from argus_slam.common.admission import admission
from argus_slam.common.geometry import Pose, pose_error
from argus_slam.common.reconstruct import Anchor, validate_leave_one_out
from argus_slam.orbslam3.normalizer import CHANGE_DEG, CHANGE_M

MODELS = {
    rec.ESTIMATOR_DECLARATION: EstimatorDeclaration,
    rec.POSE_SAMPLE: PoseSample,
    rec.POSE_REVISION_BATCH: PoseRevisionBatch,
    rec.SESSION_EVENT: SessionEvent,
    rec.ESTIMATOR_MEASUREMENT: EstimatorMeasurement,
}
MOVED_M = 0.01
FRAME_PERIOD_MS = 50.0  # the rig's 20 Hz stereo
ULOG_ASSESSMENT = "ulog-assessment.json"
BASIS = re.compile(r"_s(\d+)_b(\d+)$")


def _stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "p95": ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)],
        "max": ordered[-1],
    }


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _of(lines: list[dict], record_type: str) -> list[dict]:
    return [ln["record"] for ln in lines if ln["record_type"] == record_type]


def contract_check(lines: list[dict]) -> dict:
    counts: dict[str, int] = {}
    invalid, last, order_errors = [], -1, 0
    for ln in lines:
        t = ln["record_type"]
        counts[t] = counts.get(t, 0) + 1
        try:
            MODELS[t].model_validate(ln["record"])
        except Exception as error:  # noqa: BLE001 - every failure is reported
            invalid.append({"sequence": ln["sequence"], "type": t, "error": str(error)[:300]})
        order_errors += ln["sequence"] <= last
        last = ln["sequence"]
    return {
        "records": len(lines),
        "by_type": counts,
        "invalid": len(invalid),
        "invalid_examples": invalid[:5],
        "sequence_order_errors": order_errors,
    }


def rebase_links(lines: list[dict]) -> dict[str, tuple[str, Pose]]:
    links = {}
    for e in _of(lines, rec.SESSION_EVENT):
        if e.get("rebase"):
            rb = e["rebase"]
            links[rb["child_frame"]] = (rb["parent_frame"], rec.pose_of(rb))
    return links


def _express(links: dict, frame: str, target: str) -> Pose | None:
    return alg.StartupAligner(Pose.identity(), links=links).express(frame, target)


def memory_replay(lines: list[dict]) -> dict:
    """Apply every record as a memory worker would and measure each batch's moves.

    The state per session is capture → (frame, pose, origin, availability). Moves compare a
    capture's previous pose with its corrected one in one frame (through declared rebases).
    """

    links: dict[str, tuple[str, Pose]] = {}
    state: dict[str, dict[int, dict]] = {}
    applied: dict[str, int] = {}
    samples: dict[tuple[str, int], dict] = {}
    batches, order_errors = [], 0
    for ln in lines:
        r, t = ln["record"], ln["record_type"]
        if t == rec.SESSION_EVENT and r.get("rebase"):
            rb = r["rebase"]
            links[rb["child_frame"]] = (rb["parent_frame"], rec.pose_of(rb))
        elif t == rec.POSE_SAMPLE:
            ref = r["capture_pose"]
            sid, seq = ref["map_session_id"], ref["capture_sequence"]
            entry = {
                "frame": r["pose"]["parent_frame"],
                "pose": rec.pose_of(r["pose"]),
                "origin": "sample",
                "time_ns": ref["capture_time_ns"],
            }
            state.setdefault(sid, {})[seq] = entry
            samples[(sid, seq)] = entry
        elif t == rec.POSE_REVISION_BATCH:
            sid = r["session"]["map_session_id"]
            if r["kind"] == "incremental" and applied.get(sid) != r["predecessor_revision"]:
                order_errors += 1
            applied[sid] = r["revision"]
            old = state.get(sid, {})
            new = {} if r["kind"] == "complete" else dict(old)
            moves, rots, oldest = [], [], None
            for c in r["corrected"]:
                entry = {
                    "frame": c["pose"]["parent_frame"],
                    "pose": rec.pose_of(c["pose"]),
                    "origin": c["origin"],
                    "time_ns": c["capture_time_ns"],
                }
                prev = old.get(c["capture_sequence"])
                if prev is not None:
                    link = _express(links, prev["frame"], entry["frame"])
                    if link is not None:
                        dt, dr = pose_error(link.compose(prev["pose"]), entry["pose"])
                        moves.append(dt)
                        rots.append(math.degrees(dr))
                        if dt > MOVED_M and (oldest is None or entry["time_ns"] < oldest):
                            oldest = entry["time_ns"]
                new[c["capture_sequence"]] = entry
            state[sid] = new
            batches.append(
                {
                    "session": sid[:8],
                    "revision": r["revision"],
                    "kind": r["kind"],
                    "cause": r["cause"],
                    "available_s": r["correction_available_time_ns"] / 1e9,
                    "corrected": len(r["corrected"]),
                    "native": sum(c["origin"] == "native" for c in r["corrected"]),
                    "moved_over_1cm": sum(m > MOVED_M for m in moves),
                    "max_move_m": max(moves, default=0.0),
                    "max_rotation_deg": max(rots, default=0.0),
                    "oldest_moved_capture_s": oldest / 1e9 if oldest else None,
                    "detail": r["cause_detail"],
                }
            )
    return {
        "state": state,
        "samples": samples,
        "links": links,
        "batches": batches,
        "order_errors": order_errors,
    }


def _session_index_frame(lines: list[dict], index: int, basis: int) -> str:
    decl = _of(lines, rec.ESTIMATOR_DECLARATION)[-1]
    f = rec.RecordFactory("x", decl["uav_id"], decl["estimator_instance_id"])
    return f.basis_frame(index, basis)


def memory_vs_native(lines: list[dict], mem: dict, native: orb.Run) -> dict:
    """The memory state from the records against ORB-SLAM3's last history of each session."""

    out = {}
    last: dict[str, dict] = {}
    for b in native.batches:
        last[b["session"]] = b
    for sid, b in last.items():
        frame = _session_index_frame(lines, b["session_index"], b["basis"])
        have = mem["state"].get(sid, {})
        dts, drs, missing = [], [], 0
        for c in b["captures"]:
            if c[3] < 0:
                continue
            m = have.get(c[0])
            if m is None:
                missing += 1
                continue
            link = _express(mem["links"], m["frame"], frame)
            if link is None:
                missing += 1
                continue
            dt, dr = pose_error(link.compose(m["pose"]), Pose.of(c[5:8], c[8:12]))
            dts.append(dt)
            drs.append(math.degrees(dr))
        out[sid[:8]] = {
            "native_revision": b["revision"],
            "post_shutdown": b.get("post_shutdown"),
            "native_captures": len(b["captures"]),
            "memory_captures": len(have),
            "missing_in_memory": missing,
            "max_translation_m": max(dts, default=None),
            "max_rotation_deg": max(drs, default=None),
            "bound_m": CHANGE_M,
            "bound_deg": CHANGE_DEG,
        }
    return out


def reconstruction(lines: list[dict], mem: dict, native: orb.Run, calibration: dict) -> dict:
    t_b_c = homogeneous(
        _extrinsic(calibration, calibration["frames"]["imu"], calibration["frames"]["left"])
    )
    import numpy as np

    report: dict = {"orbslam3_export": orb.native_comparison(native, np.array(t_b_c))}
    # The common rule (anchor_relative_odometry/v1) on ORB-SLAM3's data: native keyframe
    # captures as anchors, the tracking-time pose samples as the odometry. Informative only:
    # the adapter uses ORB-SLAM3's own rule (reference keyframe + retained ancestry).
    loo = {}
    for sid, caps in mem["state"].items():
        anchors = []
        for seq, m in caps.items():
            sample = mem["samples"].get((sid, seq))
            if m["origin"] != "native" or sample is None:
                continue
            link = _express(mem["links"], sample["frame"], m["frame"])
            if link is not None:
                anchors.append(Anchor(seq, m["time_ns"], m["pose"], link.compose(sample["pose"])))
        if len(anchors) > 1:
            loo[sid[:8]] = validate_leave_one_out(anchors, Pose.identity())
    report["common_rule_leave_one_out"] = loo
    return report


def coverage(native: orb.Run, source: Path, lines: list[dict]) -> dict:
    """``source`` is the replayed archive (its index lists every image) or a live run."""

    stamps: list[int] | None = None
    if (source / "index.jsonl").exists():
        stamps = []
        with (source / "index.jsonl").open() as f:
            for line in f:
                e = json.loads(line)
                if e.get("stream") == "left_image":
                    stamps.append(int(e["stamp_ns"]))
    samples = _of(lines, rec.POSE_SAMPLE)
    sampled = {s["capture_pose"]["capture_time_ns"] for s in samples}
    end = native.end
    processed = [p for p in native.poses if not p.get("dropped")]
    dropped = len(native.poses) - len(processed)
    accounted = None
    if "left_in" in end:
        accounted = {
            "left_received": end["left_in"],
            "processed_pairs": len(processed),
            "dropped_pairs": dropped,
            "unpaired_left": end["unpaired_left"],
            "pending_left_at_end": end["pending_left"],
            "every_received_frame_accounted": end["left_in"]
            == len(processed) + dropped + end["unpaired_left"] + end["pending_left"],
        }
    return {
        "archive_left_images": len(stamps) if stamps is not None else None,
        "node_pose_lines": len(native.poses),
        "node_processed": len(processed),
        "node_dropped_pairs": dropped,
        "pose_samples": len(samples),
        "images_with_pose_sample": len(sampled & set(stamps)) if stamps is not None else None,
        "accounting": accounted,
    }


def latency(lines: list[dict]) -> dict:
    samples = _of(lines, rec.POSE_SAMPLE)
    pts = [
        (
            s["capture_pose"]["capture_time_ns"] / 1e9,
            (s["availability_time_ns"] - s["capture_pose"]["capture_time_ns"]) / 1e6,
        )
        for s in samples
    ]
    out = {"capture_to_pose_ms": _stats([d for _, d in pts])}
    if len(pts) > 2:
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        mx, my = statistics.fmean(xs), statistics.fmean(ys)
        var = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in pts) / var if var else 0.0
        third = max(1, len(pts) // 3)
        out |= {
            "slope_ms_per_s": slope,
            "growth_over_run_ms": slope * (xs[-1] - xs[0]),
            "first_third_mean_ms": statistics.fmean(ys[:third]),
            "last_third_mean_ms": statistics.fmean(ys[-third:]),
            "growth_below_one_frame_period": slope * (xs[-1] - xs[0]) < FRAME_PERIOD_MS,
        }
    measures = _of(lines, rec.ESTIMATOR_MEASUREMENT)
    out["processing_ms"] = _stats([m["processing_ms"] for m in measures])
    out["correction_delay_ms"] = _stats(
        [m["correction_delay_ms"] for m in measures if m["correction_delay_ms"] is not None]
    )
    out["max_queue_depth"] = max((m["queue_depth"] for m in measures), default=None)
    out["final_dropped_inputs"] = measures[-1]["dropped_inputs"] if measures else None
    out["final_late_inputs"] = measures[-1]["late_inputs"] if measures else None
    out["cpu_pct"] = _stats([m["cpu_pct"] for m in measures if m["cpu_pct"] is not None])
    out["rss_mb"] = _stats([m["rss_mb"] for m in measures if m["rss_mb"] is not None])
    return out


def sessions(lines: list[dict]) -> list[dict]:
    return [
        {
            "t_s": e["metadata"]["simulation_time_ns"] / 1e9,
            "kind": e["kind"],
            "tracking": e["tracking"],
            "session": e["session"]["map_session_id"][:8],
            "previous": (e["previous_session_id"] or "")[:8],
            "reason": e["native_reason"],
        }
        for e in _of(lines, rec.SESSION_EVENT)
    ]


def resolution(lines: list[dict], mem: dict, alignment: dict) -> dict:
    """Which positions can be expressed in the mission frame, per session, and why not."""

    aligned = alignment.get("status") == "aligned"
    first = next((s["capture_pose"]["map_session_id"] for s in _of(lines, rec.POSE_SAMPLE)), None)
    # The startup session: where the estimator initialized (the alignment's), else the first.
    joined = {alignment.get("map_session_id") or first}
    for e in _of(lines, rec.SESSION_EVENT):  # native reconnection: merge/reconnect
        if e["kind"] in ("merge", "reconnect") and e["previous_session_id"] in joined:
            joined.add(e["session"]["map_session_id"])
    order = []
    for s in _of(lines, rec.POSE_SAMPLE):
        sid = s["capture_pose"]["map_session_id"]
        if sid not in order:
            order.append(sid)
    for sid in mem["state"]:
        if sid not in order:
            order.append(sid)
    out = []
    for sid in order:
        n_samples = sum(1 for k in mem["samples"] if k[0] == sid)
        n_hist = len(mem["state"].get(sid, {}))
        if sid not in joined:  # disconnected: unresolved whatever the alignment
            resolved, reason = False, "session_reset"
        elif aligned:
            resolved, reason = True, None
        else:
            resolved, reason = False, "alignment_missing"
        out.append(
            {
                "session": sid[:8],
                "pose_samples": n_samples,
                "captures_in_history": n_hist,
                "resolved": resolved,
                "unresolved_reason": reason,
            }
        )
    return {"alignment_status": alignment.get("status"), "sessions": out}


def input_gaps(native: orb.Run) -> dict:
    """What the node's input-gap guard (#151) saw and did; empty for a node without it."""

    end = native.end
    return {
        "counts": {
            k: end.get(k)
            for k in ("withheld", "gaps_reported", "gaps_same_map", "gaps_new_session")
        },
        "withheld": [
            {"t_s": p["stamp_ns"] / 1e9, "reason": p["withheld"], "imu_gap_s": p.get("imu_gap_s")}
            for p in native.poses
            if p.get("withheld")
        ][:20],
        "lost_reports": [
            {"t_s": e["stamp_ns"] / 1e9, "reason": e["reason"]}
            for e in native.events
            if e["type"] == "status" and e.get("reason")
        ],
        "gaps": [
            {k: e[k] for k in ("stamp_ns", "imu_gap_s", "camera_gap_s", "imu_skipped", "action")}
            for e in native.events
            if e["type"] == "input_gap"
        ],
    }


def fault(archive: Path, lines: list[dict], mem: dict) -> dict | None:
    attempt = archive / "record-attempt.json"
    if not attempt.exists():
        return None
    derived = json.loads(attempt.read_text()).get("derived_fault")
    if not derived or "window_stamp_ns" not in derived:
        return None
    lo, hi = derived["window_stamp_ns"]
    lo = min(lo, derived.get("imu_window_stamp_ns", [lo])[0])  # an IMU that stopped first
    events = _of(lines, rec.SESSION_EVENT)
    after = [e for e in events if e["metadata"]["simulation_time_ns"] >= lo]
    samples = _of(lines, rec.POSE_SAMPLE)
    first_session = samples[0]["capture_pose"]["map_session_id"] if samples else None
    later = [s for s in samples if s["capture_pose"]["capture_time_ns"] >= hi]
    return {
        "label": derived.get("fault"),
        "window_s": [lo / 1e9, hi / 1e9],
        "affected": derived.get("affected"),
        "events_from_window_start": [
            {
                "t_s": e["metadata"]["simulation_time_ns"] / 1e9,
                "kind": e["kind"],
                "tracking": e["tracking"],
                "session": e["session"]["map_session_id"][:8],
                "reason": e["native_reason"],
            }
            for e in after
            if e["kind"] != "rebase"
        ][:40],
        "resets_after_window_start": sum(e["kind"] == "reset" for e in after),
        "pose_samples_in_window": sum(
            lo <= s["capture_pose"]["capture_time_ns"] < hi for s in samples
        ),
        "first_pose_after_window_s": later[0]["capture_pose"]["capture_time_ns"] / 1e9
        if later
        else None,
        "pose_samples_after_window_in_first_session": sum(
            s["capture_pose"]["map_session_id"] == first_session for s in later
        ),
        "pose_samples_after_window_in_new_sessions": sum(
            s["capture_pose"]["map_session_id"] != first_session for s in later
        ),
    }


def _ulog_references(ulog: Path) -> list[al.Reference]:
    from argus_replay.ulog import read_ulog

    log = read_ulog(ulog, ("vehicle_local_position",))
    refs = []
    for s in log.data.get("vehicle_local_position", []):
        ref = alg.reference_from_local_position(
            s["timestamp"], s["x"], s["y"], s["z"], s["heading"], s["xy_valid"], s["z_valid"]
        )
        if ref is not None:
            refs.append(ref)
    return refs


def offline_px4_comparison(
    lines: list[dict], mem: dict, ulog: Path, calibration_path: Path
) -> dict:
    """OFFLINE only: the startup rule applied to PX4's ulog estimate, then a comparison."""

    from argus_slam.orbslam3.node import camera_to_body

    refs = _ulog_references(ulog)
    aligner = alg.StartupAligner(camera_to_body(str(calibration_path)))
    for r in refs:
        aligner.on_reference(r)
    aligner.links = dict(mem["links"])
    for s in _of(lines, rec.POSE_SAMPLE):
        m = BASIS.search(s["pose"]["parent_frame"])
        if m and int(m.group(2)) >= 1:
            aligner.on_initialized(
                s["capture_pose"]["capture_time_ns"], s["capture_pose"]["map_session_id"]
            )
        ref = s["capture_pose"]
        aligner.on_pose(
            ref["map_session_id"],
            ref["capture_time_ns"],
            s["pose"]["parent_frame"],
            rec.pose_of(s["pose"]),
        )
    fit = aligner.finish(refs[-1].time_ns if refs else 0)
    out = {
        "label": "OFFLINE comparison against PX4's EKF estimate from the ulog (not ground truth, "
        "never a run input); the ulog stamp is taken as simulation time (lockstep, unverified)",
        "reference_samples": len(refs),
        "alignment": fit,
        "resolution": resolution(lines, mem, fit),
    }
    if fit.get("status") != "aligned":
        return out
    body = camera_to_body(str(calibration_path))
    times = [r.time_ns for r in refs]

    def err(t_ns: int, frame: str, pose: Pose) -> float | None:
        import bisect

        i = bisect.bisect_left(times, t_ns)
        near = [refs[j] for j in (i - 1, i) if 0 <= j < len(refs)]
        r = min(near, key=lambda r: abs(r.time_ns - t_ns))
        if abs(r.time_ns - t_ns) > al.PAIRING_TOLERANCE_NS:
            return None
        mp = alg.mission_pose(fit, frame, pose.compose(body), mem["links"])
        return None if mp is None else math.dist(mp.t, r.position_enu)

    sid = fit["map_session_id"]
    online = [
        err(e["time_ns"], e["frame"], e["pose"]) for (s, _), e in mem["samples"].items() if s == sid
    ]
    final = [err(e["time_ns"], e["frame"], e["pose"]) for e in mem["state"].get(sid, {}).values()]
    out["online_pose_samples_vs_px4_m"] = _stats([e for e in online if e is not None])
    out["final_history_vs_px4_m"] = _stats([e for e in final if e is not None])
    return out


def analyze(run: Path, archive: Path, ulog: Path | None = None) -> dict:
    """``archive`` is the replayed #89 archive, or for a live run its SITL run folder."""

    lines = list(runlog.read(run / runlog.LOG_NAME))
    calibration = json.loads((archive / "calibration.json").read_text())
    native = orb.Run(run / "native")
    mem = memory_replay(lines)
    alignment_path = run / "alignment.json"
    alignment = json.loads(alignment_path.read_text()) if alignment_path.exists() else {}
    decl = _of(lines, rec.ESTIMATOR_DECLARATION)
    adm = admission(lines)
    adm.pop("batch_summary", None)
    optim = [b for b in mem["batches"] if b["cause"] != "other" and b["moved_over_1cm"]]
    report = {
        "run": str(run),
        "archive": str(archive),
        "contract": contract_check(lines),
        "declaration": {
            k: decl[-1][k]
            for k in ("pipeline", "upstream_ref", "config_sha256", "wrapper_sha256", "capabilities")
        }
        if decl
        else None,
        "coverage": coverage(native, archive, lines),
        "tracking": orb.tracking_summary(native),
        "latency": latency(lines),
        "session_events": sessions(lines),
        "revisions": {
            "complete": sum(b["kind"] == "complete" for b in mem["batches"]),
            "incremental": sum(b["kind"] == "incremental" for b in mem["batches"]),
            "order_errors": mem["order_errors"],
            "native_optimizations": optim,
            "largest_local_ba_move": max(
                (b for b in mem["batches"] if b["cause"] == "other"),
                key=lambda b: b["max_move_m"],
                default=None,
            ),
        },
        "memory_vs_native": memory_vs_native(lines, mem, native),
        "admission": adm,
        "reconstruction": reconstruction(lines, mem, native, calibration),
        "native": {
            "snapshots": orb.snapshots(native),
            "resets": orb.resets(native),
            "culling": orb.culling(native),
            "resources": orb.resources(native),
            "loop_merge_global_events": sorted(
                {
                    e["kind"]
                    for e in native.native_events.values()
                    if e["kind"].startswith(("loop", "essential", "map_merge", "merge", "global"))
                }
            ),
        },
        "alignment": alignment,
        "resolution": resolution(lines, mem, alignment),
        "fault": fault(archive, lines, mem),
        "input_gaps": input_gaps(native),
        "adapter_stats": json.loads((run / "adapter-stats.json").read_text())
        if (run / "adapter-stats.json").exists()
        else None,
    }
    report["alignment_versions"] = alignment_versions(run, archive / "calibration.json", lines, mem)
    if ulog is not None:
        report["offline_px4_comparison"] = offline_px4_comparison(
            lines, mem, ulog, archive / "calibration.json"
        )
    return report


def summary_text(r: dict) -> str:
    c, cov, adm, lat = r["contract"], r["coverage"], r["admission"], r["latency"]
    head = r["revisions"]["native_optimizations"]
    out = [
        f"records {c['records']} {c['by_type']} invalid {c['invalid']}",
        f"images {cov['archive_left_images']} node lines {cov['node_pose_lines']} "
        f"dropped {cov['node_dropped_pairs']} with pose sample {cov['images_with_pose_sample']}",
        f"accounting {cov['accounting']}",
        f"capture->pose {lat['capture_to_pose_ms'].get('median')} ms median, growth "
        f"{lat.get('growth_over_run_ms')} ms over the run",
        f"revisions complete {r['revisions']['complete']} incremental "
        f"{r['revisions']['incremental']} order errors {r['revisions']['order_errors']}",
        "native optimizations: "
        + "; ".join(
            f"r{b['revision']} {b['cause']} @{b['available_s']:.2f}s moved {b['moved_over_1cm']}"
            f" max {b['max_move_m']:.2f} m"
            for b in head[:6]
        ),
        f"memory vs native: {json.dumps(r['memory_vs_native'])}",
        f"admission: {'ADMITTED' if adm['admitted'] else 'NOT admitted'} {adm['reasons']}",
        f"alignment: {r['alignment'].get('status')} {r['alignment'].get('reason', '')}",
        f"resolution: {r['resolution']['sessions']}",
        "session events: "
        + str(
            [
                (e["t_s"], e["kind"], e["tracking"])
                for e in r["session_events"]
                if e["kind"] != "rebase"
            ]
        ),
    ]
    g = r.get("input_gaps") or {}
    if any(v for v in (g.get("counts") or {}).values()):
        out.append(f"input-gap guard: {g['counts']}")
        out += [f"  lost {x['t_s']:.3f}s: {x['reason']}" for x in g["lost_reports"]]
        out += [
            f"  gap at {x['stamp_ns'] / 1e9:.3f}s: IMU {x['imu_gap_s']:.3f} s, camera "
            f"{x['camera_gap_s']:.3f} s -> {x['action']}"
            for x in g["gaps"]
        ]
    if r.get("fault"):
        f = r["fault"]
        out.append(
            f"FAULT {f['label']} window {f['window_s']}: resets {f['resets_after_window_start']}, "
            f"new-session samples {f['pose_samples_after_window_in_new_sessions']}"
        )
    if "offline_px4_comparison" in r:
        o = r["offline_px4_comparison"]
        out.append(
            f"OFFLINE vs PX4 EKF: alignment {o['alignment'].get('status')} "
            f"{o['alignment'].get('reason', '')} online {o.get('online_pose_samples_vs_px4_m')}"
        )
    return "\n".join(out)


# ---------------------------------------------------------------- live pass marks


def _flight_window(px4_run: Path) -> tuple[float, float] | None:
    armed = [s["wall"] for s in _jsonl(px4_run / "timeline.jsonl") if s.get("armed")]
    return (armed[0], armed[-1]) if armed else None


def _backend_executions(px4_run: Path) -> list[dict]:
    """Execution states from the run's own backend database, read-only (console runs)."""

    import sqlite3

    db = px4_run / "backend" / "argus.db"
    if not db.exists():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "select execution_id, state, outcome_detail from executions order by issued_at"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return [{"execution_id": r[0], "state": r[1], "outcome_detail": r[2]} for r in rows]


def live_pass_marks(run: Path | None, px4_run: Path) -> dict:
    """The four live-flight pass marks of the #91 contract (2026-12-06).

    ``run=None`` is a flight with no SLAM (#190): the three marks that do not concern
    ORB-SLAM3 (the flight, the real-time factor and memory), with no adapter exits to check.
    The ulog assessment is then kept in the SITL run folder.
    """

    from argus_replay.ulog import ULogError, assess_ulog

    marks: dict[str, dict] = {}
    summary_path = px4_run / "summary.json"  # scripted scenarios; console runs have none
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    timeline = _jsonl(px4_run / "timeline.jsonl")
    executions = _backend_executions(px4_run)
    if executions:  # the backend's own record (a console run's timeline carries no state)
        states = [e["state"] for e in executions]
        executed = all(st == "completed" for st in states)
        source = f"backend executions {states}"
    else:
        states = [s.get("state") for s in timeline if s.get("state")]
        executed = "completed" in states
        source = "timeline execution state" + ("" if states else " (none recorded)")
    landed = bool(timeline) and timeline[-1].get("landed") is True
    landed = landed and timeline[-1].get("armed") is False
    completed = executed and landed
    outcome = summary.get("result") == "passed" if summary else completed
    ulogs = sorted((px4_run / "ulog").glob("*.ulg")) or sorted(
        (px4_run / "px4-rootfs" / "log").rglob("*.ulg")
    )
    assessed = []
    for u in ulogs:
        try:
            assessed.append(assess_ulog(u))
        except (ULogError, OSError) as error:
            assessed.append({"ulog": str(u), "error": str(error)})
    # The ulogs are raw data that the owner's disk rule deletes once evaluated: keep this
    # assessment beside the run, and use it (labelled) when the ulogs are gone.
    saved = (run if run is not None else px4_run) / ULOG_ASSESSMENT
    ulog_source = "ulog assessed now"
    if assessed:
        saved.write_text(json.dumps({"px4_run": str(px4_run), "ulogs": assessed}, indent=2) + "\n")
    elif saved.exists():
        doc = json.loads(saved.read_text())
        assessed = doc["ulogs"]
        ulog_source = f"saved assessment {ULOG_ASSESSMENT} (ulogs since deleted)"
    flights = [a for a in assessed if a.get("flight")]
    failsafe = any(
        a.get("failsafe") or a.get("flight_termination") or a.get("error") for a in assessed
    )
    marks["flight_completes_without_px4_failsafe"] = {
        "pass": outcome and bool(flights) and not failsafe,
        "evidence": f"scenario {summary.get('result', 'console run')}; {source}: completed "
        f"{executed}; timeline ends landed and disarmed {landed}; {len(flights)} flight ulog(s), "
        f"failsafe/termination/error {failsafe} ({ulog_source})",
    }
    window = _flight_window(px4_run)
    rows = _jsonl(px4_run / "resources.jsonl")
    in_flight = [r for r in rows if window and window[0] <= r["wall"] <= window[1]]
    rtf = [
        r["sim"]["real_time_factor"]
        for r in in_flight
        if (r.get("sim") or {}).get("real_time_factor") is not None
    ]
    mean_rtf = statistics.fmean(rtf) if rtf else None
    marks["mean_gazebo_rtf_at_least_0_9"] = {
        "pass": mean_rtf is not None and mean_rtf >= 0.9,
        "evidence": f"mean {mean_rtf} over {len(rtf)} in-flight samples (armed span)",
    }
    lat: dict = {}
    if run is not None:
        lines = list(runlog.read(run / runlog.LOG_NAME))
        native = orb.Run(run / "native")
        lat = latency(lines)
        end = native.end
        processed = sum(1 for p in native.poses if not p.get("dropped"))
        dropped = len(native.poses) - processed
        accounted = (
            "left_in" in end
            and end["left_in"] == processed + dropped + end["unpaired_left"] + end["pending_left"]
        )
        marks["orbslam3_keeps_up"] = {
            "pass": bool(lat.get("growth_below_one_frame_period")) and accounted,
            "evidence": f"capture->pose growth {lat.get('growth_over_run_ms')} ms over the run "
            f"(limit: one 50 ms frame period); received {end.get('left_in')} = processed "
            f"{processed} + dropped {dropped} + unpaired {end.get('unpaired_left')} + pending "
            f"{end.get('pending_left')}: {accounted}",
        }
    swap = [r["system"]["swap_used_mb"] for r in rows if r.get("system")]
    avail = [r["system"]["mem_available_mb"] for r in rows if r.get("system")]
    if run is None:
        end_doc: dict = {"slam": "none (#190): no ORB-SLAM3 node or adapter"}
        exits_ok = True
    else:
        end_doc = (
            json.loads((run / "run-end.json").read_text())
            if (run / "run-end.json").exists()
            else {}
        )
        exits_ok = end_doc.get("orbslam3_exit") == 0 and end_doc.get("adapter_exit") == 0
    swap_growth = (max(swap) - min(swap)) if swap else None
    marks["no_memory_crisis"] = {
        "pass": exits_ok and swap_growth is not None and swap_growth < 1024 and min(avail) > 256,
        "evidence": f"swap growth {swap_growth} MB (limit 1024), min MemAvailable "
        f"{min(avail) if avail else None} MB (limit 256), node/adapter exits {end_doc}",
    }
    return {
        "run": str(run) if run is not None else None,
        "slam": "orbslam3" if run is not None else "none",
        "px4_run": str(px4_run),
        "marks": marks,
        "passed": all(m["pass"] for m in marks.values()),
        "executions": executions,
        "latency": lat,
    }


# ---------------------------------------------------------------- alignment versions


def alignment_versions(
    run: Path, calibration_path: Path, lines: list[dict], mem: dict
) -> dict | None:
    """The startup alignment and its re-fits, recomputed from the run's own inputs.

    The run's PX4 local-position references (``init-references.jsonl``) are fed in time order
    with the records, as the adapter received them, through the same shared aligner. Then the
    heights of the final history's captures at route altitude are compared under v1 and the
    latest version, against PX4's own local position at the same times (a run input).
    """

    from argus_slam.orbslam3.node import camera_to_body

    path = run / "init-references.jsonl"
    if not path.exists():
        return None
    refs = []
    for raw in path.read_text().splitlines():
        r = json.loads(raw)
        ref = alg.reference_from_local_position(
            r["timestamp_us"], r["x"], r["y"], r["z"], r["heading"], r["xy_valid"], r["z_valid"]
        )
        if ref is not None:
            refs.append(ref)
    refs.sort(key=lambda r: r.time_ns)
    body = camera_to_body(str(calibration_path))
    a = alg.StartupAligner(body)
    i, versions = 0, []
    for ln in lines:
        now = ln["record"]["metadata"]["simulation_time_ns"]
        while i < len(refs) and refs[i].time_ns <= now:
            a.on_reference(refs[i])
            i += 1
        r = ln["record"]
        if ln["record_type"] == rec.POSE_SAMPLE and a.init is None:
            m = BASIS.search(r["pose"]["parent_frame"])
            if m and int(m.group(2)) >= 1:
                ref = r["capture_pose"]
                a.on_initialized(ref["capture_time_ns"], ref["map_session_id"])
        version = alg.feed(a, ln["record_type"], r)
        if version is not None:
            versions.append(version)
        first = a.poll(now)
        if first is not None:
            versions.append(first)
    for ref in refs[i:]:
        a.on_reference(ref)
    if not a.frozen:
        versions.append(a.finish(refs[-1].time_ns if refs else 0))
    keys = (
        "alignment_version",
        "status",
        "cause",
        "revision",
        "available_ns",
        "corrected_in_window",
        "yaw_rad",
        "translation_m",
        "position_residual_rms_m",
        "position_residual_max_m",
    )
    online = alg.read_versions(run)
    if not online and (run / "alignment.json").exists():
        online = [json.loads((run / "alignment.json").read_text())]
    out: dict = {
        "label": "recomputed from the run's own inputs (init-references.jsonl, records.jsonl)",
        "versions": len(versions),
        "summary": [{k: v.get(k) for k in keys} for v in versions],
        "online": [{k: v.get(k) for k in keys} for v in online],
    }
    aligned = [v for v in versions if v.get("status") == "aligned"]
    if not aligned:
        return out
    sid = aligned[0]["map_session_id"]
    times = [r.time_ns for r in refs]

    def ref_at(t_ns: int):
        import bisect

        j = bisect.bisect_left(times, t_ns)
        near = [refs[k] for k in (j - 1, j) if 0 <= k < len(refs)]
        best = min(near, key=lambda r: abs(r.time_ns - t_ns)) if near else None
        return best if best and abs(best.time_ns - t_ns) <= al.PAIRING_TOLERANCE_NS else None

    def heights(version: dict) -> dict:
        zs, refz, err = [], [], []
        for e in mem["state"].get(sid, {}).values():
            r = ref_at(e["time_ns"])
            if r is None or r.position_enu[2] < 4.5:  # at route altitude only
                continue
            mp = alg.mission_pose(version, e["frame"], e["pose"].compose(body), mem["links"])
            if mp is None:
                continue
            zs.append(mp.t[2])
            refz.append(r.position_enu[2])
            err.append(math.dist(mp.t, r.position_enu))
        return {
            "captures": len(zs),
            "body_height_m": _stats(zs),
            "px4_height_m": _stats(refz),
            "distance_to_px4_m": _stats(err),
        }

    out["final_history_at_route_altitude"] = {
        "v1": heights(aligned[0]),
        f"v{aligned[-1]['alignment_version']} (latest)": heights(aligned[-1]),
    }
    return out
