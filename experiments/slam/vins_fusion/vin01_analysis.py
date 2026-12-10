"""Analysis of one M2-VIN01 run folder (uv run: validates against ``argus_contracts``).

Reads ``records.jsonl`` (the normalized records), ``native-history.jsonl`` and
``native-vio.jsonl`` (VINS's raw outputs, for audit) and the replayed archive's index. With a
PX4 ulog it adds an OFFLINE comparison against PX4's own navigation estimate: it is labelled as
such, it is never an estimator or alignment input during the run, and PX4's estimate is not
ground truth.
"""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path

from argus_contracts.observations import (
    EstimatorDeclaration,
    EstimatorMeasurement,
    PoseRevisionBatch,
    PoseSample,
    SessionEvent,
)
from argus_slam.common import alignment as al
from argus_slam.common import records as rec
from argus_slam.common import runlog
from argus_slam.common.admission import admission
from argus_slam.common.geometry import Pose
from argus_slam.common.reconstruct import Anchor, Capture, reconstruct_one, validate_leave_one_out
from argus_slam.vins_fusion import config as vins_config
from argus_slam.vins_fusion.normalizer import stamp_key

MODELS = {
    rec.ESTIMATOR_DECLARATION: EstimatorDeclaration,
    rec.POSE_SAMPLE: PoseSample,
    rec.POSE_REVISION_BATCH: PoseRevisionBatch,
    rec.SESSION_EVENT: SessionEvent,
    rec.ESTIMATOR_MEASUREMENT: EstimatorMeasurement,
}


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


def _archive_images(archive: Path) -> list[int]:
    stamps = []
    with (archive / "index.jsonl").open() as f:
        for line in f:
            e = json.loads(line)
            if e.get("stream") == "left_image":
                stamps.append(int(e["stamp_ns"]))
    return sorted(stamps)


def contract_check(lines: list[dict]) -> dict:
    counts: dict[str, int] = {}
    invalid = []
    last = -1
    order_errors = 0
    for ln in lines:
        t = ln["record_type"]
        counts[t] = counts.get(t, 0) + 1
        try:
            MODELS[t].model_validate(ln["record"])
        except Exception as error:  # noqa: BLE001 - every failure is reported
            invalid.append({"sequence": ln["sequence"], "type": t, "error": str(error)[:300]})
        if ln["sequence"] <= last:
            order_errors += 1
        last = ln["sequence"]
    return {
        "records": len(lines),
        "by_type": counts,
        "invalid": len(invalid),
        "invalid_examples": invalid[:5],
        "sequence_order_errors": order_errors,
    }


def _anchors_from_history(history: list[dict], vio: dict[int, Pose]) -> tuple[dict, str]:
    """Native corrected keyframes (latest optimized snapshot, else the keyframe events)."""

    snapshots = [h for h in history if h["event"] == "optimized"]
    if snapshots:
        kfs, source = snapshots[-1]["keyframes"], f"optimized snapshot {snapshots[-1]['revision']}"
    else:
        kfs, source = [h["keyframe"] for h in history if h["event"] == "keyframe"], "keyframes"
    by_seq: dict[int, list[Anchor]] = {}
    for kf in kfs:
        t = stamp_key(kf["t_ns"])
        if t in vio:
            by_seq.setdefault(kf["sequence"], []).append(
                Anchor(kf["index"], t, Pose.of(kf["p"], kf["q"]), vio[t])
            )
    return by_seq, source


def reconstruction_check(run: Path, calibration: dict, lines: list[dict]) -> dict:
    history = _jsonl(run / "native-history.jsonl")
    vio = {stamp_key(v["t_ns"]): Pose.of(v["p"], v["q"]) for v in _jsonl(run / "native-vio.jsonl")}
    camera = vins_config.body_to_camera(calibration)
    by_seq, source = _anchors_from_history(history, vio)
    # Per loop_fusion sequence: never across a session boundary.
    loo = {
        str(seq): validate_leave_one_out(a, camera) if len(a) > 1 else {"pairs": 0}
        for seq, a in sorted(by_seq.items())
    }
    loo["anchors_from"] = source
    # Independently recompute every reconstructed pose in the delivered batches.
    max_dev, checked = 0.0, 0
    for ln in lines:
        if ln["record_type"] != rec.POSE_REVISION_BATCH:
            continue
        corrected = ln["record"]["corrected"]
        native = {c["capture_sequence"]: c for c in corrected if c["origin"] == "native"}
        for c in corrected:
            if c["origin"] != "reconstructed":
                continue
            a = native.get(c["anchor_sequence"])
            if a is None or stamp_key(a["capture_time_ns"]) not in vio:
                continue
            want = reconstruct_one(
                Anchor(
                    a["capture_sequence"],
                    a["capture_time_ns"],
                    rec.pose_of(a["pose"]),
                    vio[stamp_key(a["capture_time_ns"])],
                ),
                Capture(
                    c["capture_sequence"],
                    c["capture_time_ns"],
                    vio[stamp_key(c["capture_time_ns"])],
                ),
            )
            got = rec.pose_of(c["pose"])
            max_dev = max(max_dev, math.dist(want.t, got.t))
            checked += 1
    return {
        "leave_one_out": loo,
        "recomputed_reconstructions": checked,
        "recompute_max_deviation_m": max_dev,
    }


def _ulog_references(ulog: Path) -> list[al.Reference]:
    from argus_replay.ulog import read_ulog

    log = read_ulog(ulog, ("vehicle_local_position",))
    refs = []
    for s in log.data.get("vehicle_local_position", []):
        if not (s.get("xy_valid") and s.get("z_valid")):
            continue
        refs.append(
            al.Reference(
                int(s["timestamp"]) * 1000,
                al.ned_to_enu(s["x"], s["y"], s["z"]),
                al.frd_heading_to_flu_enu_yaw(s["heading"]),
            )
        )
    return refs


def _body_samples(lines: list[dict], calibration: dict) -> tuple[int | None, list]:
    """IMU-initialization time and first-session pose samples as base_link poses."""

    imu_to_base = vins_config.imu_to_base(calibration)
    init = next(
        (
            ln["record"]["metadata"]["simulation_time_ns"]
            for ln in lines
            # IMU initialization: the first state after "initializing"
            if ln["record_type"] == rec.SESSION_EVENT and ln["record"]["tracking"] != "initializing"
        ),
        None,
    )
    samples = [ln["record"] for ln in lines if ln["record_type"] == rec.POSE_SAMPLE]
    first = samples[0]["capture_pose"]["map_session_id"] if samples else None
    est = [
        al.EstimatorBodyPose(
            s["capture_pose"]["capture_time_ns"], rec.pose_of(s["pose"]).compose(imu_to_base)
        )
        for s in samples
        if s["capture_pose"]["map_session_id"] == first
    ]
    return init, est


def operational_alignment(
    lines: list[dict], archive: Path, calibration: dict, init_refs: Path | None
) -> dict:
    """The alignment from run inputs only: the recording's own PX4 references.

    Uses only pose samples available when the window closes (capture within the window,
    availability before its end) and freezes the result.
    """

    path = archive / "manifest.json"
    streams = json.loads(path.read_text()).get("streams", {}) if path.exists() else {}
    if "init_local_position" not in streams:
        return {
            "status": "alignment_missing",
            "reason": "the recording holds no PX4 initialization references "
            "(recorded without --with-init-refs); positions stay unresolved in mission ENU",
        }
    if init_refs is None:
        return {"status": "not_evaluated", "reason": "pass --init-refs (vin01.py init-refs)"}
    refs = [
        al.Reference(r["time_ns"], tuple(r["position_enu"]), r["yaw_enu"])
        for r in _jsonl(init_refs)
    ]
    init, est = _body_samples(lines, calibration)
    window = al.startup_window(init, refs)
    session = _first_session(lines)
    imu_to_base = vins_config.imu_to_base(calibration)
    window_refs = [r for r in refs if r.time_ns <= window.get("end_ns", 0)]
    versions = al.AlignmentVersions(window, window_refs)
    if window.get("status") != "window":
        result = al.fit(window, est, window_refs)
    else:
        # Version 1: the latest poses available when the window closes (samples and any
        # corrections delivered by then). Later corrections of window captures re-fit.
        end_ns = window["end_ns"]
        latest = {
            ln["record"]["capture_pose"]["capture_time_ns"]: rec.pose_of(ln["record"]["pose"])
            for ln in lines
            if ln["record_type"] == rec.POSE_SAMPLE
            and ln["record"]["capture_pose"]["map_session_id"] == session
            and ln["record"]["availability_time_ns"] <= end_ns
        }
        batches = sorted(
            (
                ln["record"]
                for ln in lines
                if ln["record_type"] == rec.POSE_REVISION_BATCH
                and ln["record"]["session"]["map_session_id"] == session
            ),
            key=lambda b: (b["correction_available_time_ns"], b["revision"]),
        )
        for b in batches:
            if b["correction_available_time_ns"] <= end_ns:
                latest |= {c["capture_time_ns"]: rec.pose_of(c["pose"]) for c in b["corrected"]}
        versions.initial(
            [al.EstimatorBodyPose(t, p.compose(imu_to_base)) for t, p in latest.items()]
        )
        for b in batches:
            if b["correction_available_time_ns"] > end_ns:
                versions.on_correction(
                    {
                        c["capture_time_ns"]: rec.pose_of(c["pose"]).compose(imu_to_base)
                        for c in b["corrected"]
                    },
                    revision=b["revision"],
                    batch_id=b["batch_id"],
                    available_ns=b["correction_available_time_ns"],
                )
        result = dict(versions.latest)
        result["versions"] = [
            {
                k: v.get(k)
                for k in (
                    "alignment_version",
                    "cause",
                    "revision",
                    "available_ns",
                    "corrected_in_window",
                    "status",
                    "pairs",
                    "yaw_rad",
                    "translation_m",
                    "position_residual_rms_m",
                )
            }
            for v in versions.versions
        ]
    result["source"] = "recorded px4/vehicle_local_position (run input), " + str(init_refs.name)
    result["references"] = len(refs)
    if result.get("status") != "aligned":
        return result
    # How far online positions are from PX4's own estimate over the whole flight under the
    # latest alignment version (PX4's EKF, not ground truth).
    result["online_pose_samples_vs_px4_m"] = _compare(
        result, _body_samples(lines, calibration)[1], refs
    )
    return result


def _first_session(lines: list[dict]) -> str | None:
    return next(
        (
            ln["record"]["capture_pose"]["map_session_id"]
            for ln in lines
            if ln["record_type"] == rec.POSE_SAMPLE
        ),
        None,
    )


def _compare(fit: dict, est: list, refs: list) -> dict:
    import bisect

    ref_t = [r.time_ns for r in refs]
    errs = []
    for e in est:
        i = bisect.bisect_left(ref_t, e.time_ns)
        near = [refs[j] for j in (i - 1, i) if 0 <= j < len(refs)]
        if not near:
            continue
        r = min(near, key=lambda r: abs(r.time_ns - e.time_ns))
        if abs(r.time_ns - e.time_ns) <= al.PAIRING_TOLERANCE_NS:
            errs.append(math.dist(al.mission_pose(fit, e.pose).t, r.position_enu))
    return _stats(errs)


def offline_px4_comparison(lines: list[dict], ulog: Path, calibration: dict) -> dict:
    """OFFLINE only: align with the startup-window rule using PX4's ulog estimate, then compare."""

    for name in ("px4/vehicle_local_position",):
        al.check_source(name)
    refs = _ulog_references(ulog)
    imu_to_base = vins_config.imu_to_base(calibration)
    init, est = _body_samples(lines, calibration)
    samples = [ln["record"] for ln in lines if ln["record_type"] == rec.POSE_SAMPLE]
    first_session = samples[0]["capture_pose"]["map_session_id"] if samples else None
    window = al.startup_window(init, refs)
    fit = al.fit(window, est, refs)
    out = {
        "label": "OFFLINE comparison against PX4's EKF estimate from the ulog (not ground truth, "
        "never a run input); the ulog stamp is taken as simulation time (lockstep, unverified)",
        "reference_samples": len(refs),
        "alignment": fit,
    }
    if fit.get("status") != "aligned":
        return out
    ref_t = [r.time_ns for r in refs]

    def err(t_ns: int, body: Pose) -> float | None:
        import bisect

        i = bisect.bisect_left(ref_t, t_ns)
        near = [refs[j] for j in (i - 1, i) if 0 <= j < len(refs)]
        r = min(near, key=lambda r: abs(r.time_ns - t_ns))
        if abs(r.time_ns - t_ns) > al.PAIRING_TOLERANCE_NS:
            return None
        return math.dist(al.mission_pose(fit, body).t, r.position_enu)

    online = [e for e in (err(p.time_ns, p.pose) for p in est) if e is not None]
    out["online_pose_samples_vs_px4_m"] = _stats(online)
    batches = [
        ln["record"]
        for ln in lines
        if ln["record_type"] == rec.POSE_REVISION_BATCH
        and ln["record"]["kind"] == "complete"
        and ln["record"]["session"]["map_session_id"] == first_session
    ]
    if batches:
        final = batches[-1]
        errs = [
            err(c["capture_time_ns"], rec.pose_of(c["pose"]).compose(imu_to_base))
            for c in final["corrected"]
        ]
        out["final_corrected_history_vs_px4_m"] = _stats([e for e in errs if e is not None])
        out["final_corrected_history_revision"] = final["revision"]
    return out


def analyze(
    run: Path, archive: Path, ulog: Path | None = None, init_refs: Path | None = None
) -> dict:
    lines = list(runlog.read(run / runlog.LOG_NAME))
    calibration = json.loads((archive / "calibration.json").read_text())
    report: dict = {"run": str(run), "archive": str(archive)}
    report["contract"] = contract_check(lines)
    decl = [ln["record"] for ln in lines if ln["record_type"] == rec.ESTIMATOR_DECLARATION]
    report["declaration"] = (
        {
            k: decl[-1][k]
            for k in (
                "pipeline",
                "upstream_ref",
                "config_sha256",
                "wrapper_sha256",
                "capabilities",
                "correction_batches",
            )
        }
        if decl
        else None
    )
    events = [ln["record"] for ln in lines if ln["record_type"] == rec.SESSION_EVENT]
    report["session_events"] = [
        {
            "t_s": e["metadata"]["simulation_time_ns"] / 1e9,
            "kind": e["kind"],
            "tracking": e["tracking"],
            "session": e["session"]["map_session_id"][:8],
            "previous": (e["previous_session_id"] or "")[:8],
            "reason": e["native_reason"],
        }
        for e in events
    ]
    samples = [ln["record"] for ln in lines if ln["record_type"] == rec.POSE_SAMPLE]
    images = _archive_images(archive)
    sampled = {stamp_key(s["capture_pose"]["capture_time_ns"]) for s in samples}
    batches = [ln["record"] for ln in lines if ln["record_type"] == rec.POSE_REVISION_BATCH]
    complete = [b for b in batches if b["kind"] == "complete"]
    in_final: set[int] = set()
    for b in complete:
        in_final |= {stamp_key(c["capture_time_ns"]) for c in b["corrected"]}
    report["coverage"] = {
        "archive_left_images": len(images),
        "pose_samples": len(samples),
        "images_with_pose_sample": len(sampled & set(images)),
        "images_in_a_complete_revision": len(in_final & set(images)),
        "first_image_s": images[0] / 1e9 if images else None,
        "first_pose_s": min(sampled) / 1e9 if sampled else None,
    }
    report["latency"] = {
        "capture_to_pose_ms": _stats(
            [
                (s["availability_time_ns"] - s["capture_pose"]["capture_time_ns"]) / 1e6
                for s in samples
            ]
        )
    }
    history = _jsonl(run / "native-history.jsonl")
    loops = [h for h in history if h["event"] == "loop_detected"]
    optimized = [h for h in history if h["event"] == "optimized"]
    report["native"] = {
        "keyframes": sum(h["event"] == "keyframe" for h in history),
        "loops_detected": [
            {
                "cur": h["cur_index"],
                "old": h["old_index"],
                "cur_t_s": h["cur_t_ns"] / 1e9,
                "old_t_s": h["old_t_ns"] / 1e9,
            }
            for h in loops
        ],
        "optimizations": [
            {
                "revision": h["revision"],
                "cur_index": h["cur_index"],
                "keyframes": len(h["keyframes"]),
                "solve_ms": h["solve_ms"],
                "yaw_drift_deg": h["yaw_drift_deg"],
            }
            for h in optimized
        ],
        "new_sequences": [h for h in history if h["event"] == "new_sequence"],
        "merges": [h for h in history if h["event"] == "sequence_merged"],
    }
    report["revisions"] = [
        {
            "revision": b["revision"],
            "kind": b["kind"],
            "cause": b["cause"],
            "available_s": b["correction_available_time_ns"] / 1e9,
            "corrected": len(b["corrected"]),
            "native": sum(c["origin"] == "native" for c in b["corrected"]),
            "reconstructed": sum(c["origin"] == "reconstructed" for c in b["corrected"]),
            "oldest_capture_s": min(c["capture_time_ns"] for c in b["corrected"]) / 1e9,
            "detail": b["cause_detail"],
        }
        for b in complete
    ]
    report["incremental_keyframe_batches"] = sum(b["kind"] == "incremental" for b in batches)
    adm = admission(lines)
    adm.pop("batch_summary", None)
    report["admission"] = adm
    report["admission_moves"] = [
        b for b in admission(lines).get("batch_summary", []) if b["kind"] == "complete"
    ]
    report["reconstruction"] = reconstruction_check(run, calibration, lines)
    measures = [ln["record"] for ln in lines if ln["record_type"] == rec.ESTIMATOR_MEASUREMENT]
    report["measurements"] = {
        "n": len(measures),
        "processing_ms": _stats([m["processing_ms"] for m in measures]),
        "final_dropped_inputs": measures[-1]["dropped_inputs"] if measures else None,
        "final_late_inputs": measures[-1]["late_inputs"] if measures else None,
        "max_queue_depth": max((m["queue_depth"] for m in measures), default=None),
        "rss_mb": _stats([m["rss_mb"] for m in measures if m["rss_mb"] is not None]),
        "cpu_pct": _stats([m["cpu_pct"] for m in measures if m["cpu_pct"] is not None]),
    }
    stats_path = run / "adapter-stats.json"
    report["adapter_stats"] = json.loads(stats_path.read_text()) if stats_path.exists() else None
    report["covariance"] = {
        "declared": report["declaration"]["capabilities"]["covariance"] if decl else None,
        "samples_with_unavailable": sum(s["covariance"] == "unavailable" for s in samples),
        "vins_messages_with_populated_covariance": (report["adapter_stats"] or {}).get(
            "covariance_populated"
        ),
    }
    report["alignment"] = operational_alignment(lines, archive, calibration, init_refs)
    if ulog is not None:
        report["offline_px4_comparison"] = offline_px4_comparison(lines, ulog, calibration)
    return report


def summary_text(r: dict) -> str:
    c, cov, adm = r["contract"], r["coverage"], r["admission"]
    lines = [
        f"records {c['records']} {c['by_type']} invalid {c['invalid']}",
        f"images {cov['archive_left_images']} with pose sample {cov['images_with_pose_sample']}"
        f" in a complete revision {cov['images_in_a_complete_revision']}",
        f"native: keyframes {r['native']['keyframes']} loops {len(r['native']['loops_detected'])}"
        f" optimizations {len(r['native']['optimizations'])}"
        f" new sequences {len(r['native']['new_sequences'])} merges {len(r['native']['merges'])}",
        f"admission: {'ADMITTED' if adm['admitted'] else 'NOT admitted'} {adm['reasons']}",
        f"session events: {[(e['t_s'], e['kind'], e['tracking']) for e in r['session_events']]}",
        "reconstruction LOO (sequence 1): "
        + json.dumps(r["reconstruction"]["leave_one_out"].get("1", {}).get("translation_m")),
    ]
    if "offline_px4_comparison" in r:
        o = r["offline_px4_comparison"]
        lines.append(
            f"OFFLINE vs PX4 EKF: alignment {o['alignment'].get('status')} "
            f"online {o.get('online_pose_samples_vs_px4_m')}"
        )
    return "\n".join(lines)
