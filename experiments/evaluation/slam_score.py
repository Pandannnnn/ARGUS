#!/usr/bin/env python3
"""Score early paired raw-stream localization pilots (M2-EVL01, #100). Evaluator only.

    uv run --frozen python experiments/evaluation/slam_score.py score --archive A \\
        [--init-refs F] --out DIR RUN [RUN ...]
    uv run --frozen python experiments/evaluation/slam_score.py summarize DIR [DIR ...] --out D

``score`` takes one recording and any number of estimator run folders that replayed it, and
writes one JSON per run plus ``px4-reference.json`` into ``DIR``. It is estimator-neutral: it
reads only the common records (``records.jsonl``), the alignment versions
(``alignments.jsonl``), ``run.json``/``run-end.json``, the replay attempt and the resource
samples, and the recording's calibration and index. Nothing in it names an estimator.

The true path is the sealed, evaluator-only sidecar that ``record --with-truth`` wrote beside the
recording. It is read only here, and only after its hash matches the one in the recording's
manifest. PX4's own estimate is scored the same way and labelled **reference**, not truth.

Two accuracies are reported separately (ADR 0026, docs/experiment-plan.md):

- **causal (as available):** every pose sample as it was published in flight, placed in the
  mission frame with the alignment version available at its availability time, against the true
  pose at its capture time. Before any alignment exists a position is unresolved.
- **final:** the last corrected pose of every capture (all records applied as a memory worker
  would), with a best-fit rotation and translation, never scale, plus the mission-frame error
  under the latest alignment version.

Lost tracking, unresolved sessions and missing alignment are failure periods, never dropped:
coverage and every failure period are reported beside the errors. RPE is over 1 m and 5 m of
true travel. Results are developmental: no thresholds, no winner (pipeline selection is #111).

``summarize`` gathers scores into per-recording tables with the spread over repeated replays.
Conventions: see ``slam_metrics.py``. This module imports no detector, depth, memory, VLM or
fleet code (a test checks its import closure).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (HERE, ROOT / "experiments/replay", ROOT / "runtime/ros2_ws/src/argus_slam"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import slam_metrics as sm  # noqa: E402
from argus_replay import truth_sidecar  # noqa: E402
from argus_slam.common import aligner as alg  # noqa: E402
from argus_slam.common import alignment as al  # noqa: E402
from argus_slam.common import records as rec  # noqa: E402
from argus_slam.common.geometry import Pose, q_yaw  # noqa: E402

SCHEMA = "argus-slam-pilot-score/v1"
LABEL = (
    "DEVELOPMENTAL pilot (M2-EVL01, #100): reported without pass/fail thresholds and without a "
    "winner; pipeline selection is #111, and formal RQ1-RQ3 scoring is M5 work."
)
NAVIGATING = ("tracking", "degraded")


class ScoreError(Exception):
    pass


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _json(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.exists() else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


# ---------------------------------------------------------------- the sealed true path


def load_truth(archive: Path, truth_root: Path | None = None) -> dict:
    """The recording's true path and PX4 reference, after checking the seal."""

    manifest = _json(archive / "manifest.json")
    if manifest is None:
        raise ScoreError(f"{archive}: no manifest.json")
    expected = (manifest.get("evaluator_truth") or {}).get("sidecar_sha256")
    if not expected:
        raise ScoreError(f"{archive.name}: no sealed true path (recorded without --with-truth)")
    side = truth_sidecar.sidecar_dir(archive, truth_root)
    mpath = side / truth_sidecar.MANIFEST
    if not mpath.exists():
        raise ScoreError(f"{side}: the sealed true path is missing")
    if _sha256(mpath) != expected:
        raise ScoreError(f"{mpath}: hash differs from the recording manifest's")
    meta = json.loads(mpath.read_text())
    if meta.get("recording_id") != manifest.get("recording_id"):
        raise ScoreError(f"{mpath}: belongs to another recording")
    for name, f in meta["files"].items():
        if _sha256(side / name) != f["sha256"]:
            raise ScoreError(f"{side / name}: hash differs from the sidecar manifest")
    frame = sm.mission_from_world(meta.get("truth_geodetic"), meta.get("px4_local_origin"))
    origin = np.asarray(frame["origin_world_enu_m"], float)
    path = []
    for s in _jsonl(side / truth_sidecar.PATH_FILE):
        p = np.asarray(sm.ned_to_enu(s["ned_m"])) - origin
        q = sm.q_enu_flu_from_ned_frd(s["q_ned_frd_wxyz"]) if s["q_ned_frd_wxyz"] else None
        path.append((s["t_us"] * 1000, p, q))
    ref = []
    for s in _jsonl(side / truth_sidecar.REFERENCE_FILE):
        if not (s["xy_valid"] and s["z_valid"]):
            continue
        q = sm.q_enu_flu_from_ned_frd(s["q_ned_frd_wxyz"]) if s["q_ned_frd_wxyz"] else None
        ref.append((s["t_us"] * 1000, np.asarray(sm.ned_to_enu(s["ned_m"])), q))
    return {
        "recording_id": manifest["recording_id"],
        "manifest_sha256": _sha256(archive / "manifest.json"),
        "sidecar_sha256": expected,
        "meta": meta,
        "frame": frame,
        "truth": sm.Trajectory.build(path),
        "reference": sm.Trajectory.build(ref),
    }


# ---------------------------------------------------------------- recording context


def child_to_body(calibration: dict, child_frame: str) -> Pose:
    """``T_child_body`` for the frame the estimator's poses are of, from the rig calibration."""

    body = calibration["frames"]["body"]
    if child_frame == body:
        return Pose.identity()
    for e in calibration["extrinsics"]:
        if e["parent_frame"] == body and e["child_frame"] == child_frame:
            t, q = e["translation_m"], e["rotation_xyzw"]
            return Pose.of((t["x"], t["y"], t["z"]), (q["x"], q["y"], q["z"], q["w"])).inverse()
    raise ScoreError(f"the calibration has no {body} -> {child_frame} extrinsic")


def stereo_times(archive: Path, start_ns: int, end_ns: int) -> list[int]:
    out = []
    with (archive / "index.jsonl").open() as f:
        for line in f:
            if '"left_image"' in line:
                e = json.loads(line)
                if start_ns <= e["stamp_ns"] <= end_ns:
                    out.append(e["stamp_ns"])
    return sorted(out)


def read_references(path: Path | None) -> list[al.Reference]:
    """The recording's PX4 local-position references (run inputs), either export format."""

    if path is None or not path.exists():
        return []
    refs = []
    for r in _jsonl(path):
        if "position_enu" in r:
            refs.append(al.Reference(int(r["time_ns"]), tuple(r["position_enu"]), r["yaw_enu"]))
        else:
            ref = alg.reference_from_local_position(
                r["timestamp_us"], r["x"], r["y"], r["z"], r["heading"], r["xy_valid"], r["z_valid"]
            )
            if ref is not None:
                refs.append(ref)
    return sorted(refs, key=lambda r: r.time_ns)


# ---------------------------------------------------------------- the run's records


def links_of(lines: list[dict]) -> dict[str, tuple[str, Pose]]:
    links = {}
    for ln in lines:
        r = ln["record"]
        if ln["record_type"] == rec.SESSION_EVENT and r.get("rebase"):
            rb = r["rebase"]
            links[rb["child_frame"]] = (rb["parent_frame"], rec.pose_of(rb))
    return links


def express(links: dict, frame: str, target: str) -> Pose | None:
    return alg.StartupAligner(Pose.identity(), links=links).express(frame, target)


def final_state(lines: list[dict]) -> dict[str, dict[int, tuple[int, str, Pose]]]:
    """Every capture's last pose per session, applying the records as a memory worker would."""

    state: dict[str, dict[int, tuple[int, str, Pose]]] = {}
    for ln in lines:
        r, t = ln["record"], ln["record_type"]
        if t == rec.POSE_SAMPLE:
            ref = r["capture_pose"]
            state.setdefault(ref["map_session_id"], {})[ref["capture_sequence"]] = (
                ref["capture_time_ns"],
                r["pose"]["parent_frame"],
                rec.pose_of(r["pose"]),
            )
        elif t == rec.POSE_REVISION_BATCH:
            sid = r["session"]["map_session_id"]
            new = {} if r["kind"] == "complete" else dict(state.get(sid, {}))
            for c in r["corrected"]:
                new[c["capture_sequence"]] = (
                    c["capture_time_ns"],
                    c["pose"]["parent_frame"],
                    rec.pose_of(c["pose"]),
                )
            state[sid] = new
    return state


def status_timeline(lines: list[dict]) -> list[tuple[int, str, str, str]]:
    """(time, session, tracking, native reason) for every session event."""

    out = []
    for ln in lines:
        if ln["record_type"] == rec.SESSION_EVENT:
            r = ln["record"]
            out.append(
                (
                    r["metadata"]["simulation_time_ns"],
                    r["session"]["map_session_id"],
                    r["tracking"],
                    r.get("native_reason") or "",
                )
            )
    return out


def alignment_versions(
    run: Path, lines: list[dict], refs: list[al.Reference], to_body: Pose
) -> dict:
    """The alignment versions with the time each became available.

    The run's own ``alignments.jsonl`` when its adapter aligned online. Otherwise they are
    recomputed causally from the run's inputs with the shared aligner: the recording's PX4
    references and the records, in the order they were produced, with initialization taken as
    the first status that leaves ``initializing`` (the rule #99 applied offline). A recomputed
    version is labelled as such.
    """

    online = alg.read_versions(run)
    source = "online alignments.jsonl"
    if not online and (run / alg.ALIGNMENT_LATEST).exists():
        online = [json.loads((run / alg.ALIGNMENT_LATEST).read_text())]
        source = "online alignment.json (a run from before the re-fit)"
    if online:
        versions = online
    elif refs:
        versions = recompute_versions(lines, refs, to_body)
        source = (
            "recomputed causally from run inputs (the recording's PX4 references and "
            "records.jsonl); the adapter has no online aligner"
        )
    else:
        return {"source": "none", "versions": [], "reason": "no references and no online log"}
    for i, v in enumerate(versions):
        v["available_ns"] = v.get("available_ns") or v.get("frozen_at_ns")
        v.setdefault("alignment_version", i + 1)
    return {"source": source, "versions": versions}


def recompute_versions(lines: list[dict], refs: list[al.Reference], to_body: Pose) -> list[dict]:
    a = alg.StartupAligner(to_body)
    i, versions = 0, []
    for ln in lines:
        r, t = ln["record"], ln["record_type"]
        now = r["metadata"]["simulation_time_ns"]
        while i < len(refs) and refs[i].time_ns <= now:
            a.on_reference(refs[i])
            i += 1
        if t == rec.SESSION_EVENT and r["tracking"] != "initializing" and a.init is None:
            a.on_initialized(now, r["session"]["map_session_id"])
        v = alg.feed(a, t, r)
        if v is not None:
            versions.append(dict(v))
        first = a.poll(now)
        if first is not None:
            versions.append(dict(first))
    for ref in refs[i:]:
        a.on_reference(ref)
    if not a.frozen:
        versions.append(dict(a.finish(refs[-1].time_ns if refs else 0)))
    return versions


def version_at(versions: list[dict], t_ns: int, session: str) -> dict | None:
    """The latest aligned version of ``session`` available at ``t_ns``."""

    best = None
    for v in versions:
        if (
            v.get("status") == "aligned"
            and v.get("map_session_id") == session
            and v.get("available_ns") is not None
            and v["available_ns"] <= t_ns
        ):
            best = v
    return best


# ---------------------------------------------------------------- scoring one trajectory


def _truth_pairs(truth: sm.Trajectory, items):
    """(item, true position, true orientation) for items with truth at their time."""

    out, missing = [], 0
    for it in items:
        g = truth.at(it[0])
        if g is None:
            missing += 1
            continue
        out.append((it, g[0], g[1]))
    return out, missing


def _rpe_all(estimates, truth) -> dict:
    return {f"{d:g}m": sm.rpe(estimates, truth, d) for d in sm.RPE_DISTANCES_M}


def _latency(lines: list[dict]) -> dict:
    samples = [ln["record"] for ln in lines if ln["record_type"] == rec.POSE_SAMPLE]
    pts = [
        (
            s["capture_pose"]["capture_time_ns"] / 1e9,
            (s["availability_time_ns"] - s["capture_pose"]["capture_time_ns"]) / 1e6,
        )
        for s in samples
    ]
    out: dict = {"capture_to_pose_ms": sm.stats([d for _, d in pts]), "clock": "simulation"}
    if len(pts) > 2:
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        mx, my = statistics.fmean(xs), statistics.fmean(ys)
        var = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in pts) / var if var else 0.0
        out["growth_over_run_ms"] = slope * (xs[-1] - xs[0])
    meas = [ln["record"] for ln in lines if ln["record_type"] == rec.ESTIMATOR_MEASUREMENT]
    out["processing_ms"] = sm.stats([m["processing_ms"] for m in meas])
    out["correction_delay_ms"] = sm.stats(
        [m["correction_delay_ms"] for m in meas if m["correction_delay_ms"] is not None]
    )
    out["max_queue_depth"] = max((m["queue_depth"] for m in meas), default=None)
    out["final_dropped_inputs"] = meas[-1]["dropped_inputs"] if meas else None
    out["final_late_inputs"] = meas[-1]["late_inputs"] if meas else None
    out["measurement_method"] = sorted({m["method"] for m in meas})
    batches = [ln["record"] for ln in lines if ln["record_type"] == rec.POSE_REVISION_BATCH]
    by: dict[str, int] = {}
    for b in batches:
        key = f"{b['kind']}/{b['cause']}"
        by[key] = by.get(key, 0) + 1
    out["revision_batches"] = {"total": len(batches), "by_kind_and_cause": by}
    out["optimizations"] = [
        {
            "revision": b["revision"],
            "cause": b["cause"],
            "available_s": b["correction_available_time_ns"] / 1e9,
            "corrected": len(b["corrected"]),
            "detail": b["cause_detail"],
        }
        for b in batches
        if b["cause"] in ("global_optimization", "loop_closure", "map_merge")
    ]
    return out


def _alignment_evidence(al_info: dict, truth: sm.Trajectory, lines, to_body, links) -> dict:
    versions = al_info["versions"]
    aligned = [v for v in versions if v.get("status") == "aligned"]
    keys = (
        "alignment_version",
        "status",
        "reason",
        "cause",
        "revision",
        "available_ns",
        "start_ns",
        "end_ns",
        "start_reason",
        "takeoff_ns",
        "init_time_ns",
        "init_after_takeoff_s",
        "pairs",
        "yaw_rad",
        "translation_m",
        "position_residual_rms_m",
        "position_residual_max_m",
        "yaw_residual_rms_deg",
        "map_session_id",
    )
    out = {
        "source": al_info["source"],
        "reference_input": "PX4 local position (run input, ADR 0026)",
        "versions": len(versions),
        "aligned_versions": len(aligned),
        "first": {k: versions[0].get(k) for k in keys} if versions else None,
        "latest": {k: versions[-1].get(k) for k in keys} if versions else None,
    }
    if not aligned:
        return out
    v1 = aligned[0]
    # Initialization error against the true path: the same window and estimates, fitted to the
    # truth instead of PX4's references (yaw and translation, no scale), compared with v1.
    window = {k: v1[k] for k in ("status", "start_ns", "end_ns") if k in v1} | {"status": "window"}
    est = []
    for ln in lines:
        if ln["record_type"] != rec.POSE_SAMPLE:
            continue
        r = ln["record"]
        ref = r["capture_pose"]
        if (
            ref["map_session_id"] != v1["map_session_id"]
            or r["availability_time_ns"] > v1["available_ns"]
        ):
            continue
        link = express(links, r["pose"]["parent_frame"], v1["map_frame"])
        if link is None:
            continue
        est.append(
            al.EstimatorBodyPose(
                ref["capture_time_ns"], link.compose(rec.pose_of(r["pose"]).compose(to_body))
            )
        )
    truth_refs = []
    for t, p, q in zip(truth.times_ns, truth.positions, truth.orientations, strict=True):
        if q is not None and window["start_ns"] - 1e9 <= t <= window["end_ns"] + 1e9:
            truth_refs.append(al.Reference(t, tuple(map(float, p)), q_yaw(q)))
    best = al.fit(window, est, truth_refs)
    if best.get("status") == "aligned":
        d_yaw = math.degrees(
            math.atan2(
                math.sin(v1["yaw_rad"] - best["yaw_rad"]), math.cos(v1["yaw_rad"] - best["yaw_rad"])
            )
        )
        out["v1_against_truth"] = {
            "label": "v1 against the yaw/translation the same window's estimates fit to the "
            "true path (evaluator only)",
            "yaw_error_deg": d_yaw,
            "translation_difference_m": math.dist(v1["translation_m"], best["translation_m"]),
            "truth_fit_residual_rms_m": best["position_residual_rms_m"],
            "pairs": best["pairs"],
        }
    return out


def score_run(run: Path, archive: Path, truth: dict, refs: list[al.Reference]) -> dict:
    lines = _jsonl(run / "records.jsonl")
    if not lines:
        raise ScoreError(f"{run}: no records.jsonl")
    calibration = json.loads((archive / "calibration.json").read_text())
    decl = next(ln["record"] for ln in lines if ln["record_type"] == rec.ESTIMATOR_DECLARATION)
    samples = [ln for ln in lines if ln["record_type"] == rec.POSE_SAMPLE]
    child = (
        samples[0]["record"]["pose"]["child_frame"] if samples else calibration["frames"]["body"]
    )
    to_body = child_to_body(calibration, child)
    links = links_of(lines)
    T: sm.Trajectory = truth["truth"]
    flight = sm.flight_interval(T)
    if flight is None:
        raise ScoreError("no flight in the true path")
    f0, f1 = flight
    al_info = alignment_versions(run, lines, refs, to_body)
    versions = al_info["versions"]
    aligned = [v for v in versions if v.get("status") == "aligned"]
    timeline = status_timeline(lines)

    # ---- causal: every pose sample as published, with the version available then
    causal_items, unresolved, by_tracking = [], 0, {}
    for ln in samples:
        r = ln["record"]
        ref = r["capture_pose"]
        c = ref["capture_time_ns"]
        if not f0 <= c <= f1:
            continue
        body = rec.pose_of(r["pose"]).compose(to_body)
        v = version_at(versions, r["availability_time_ns"], ref["map_session_id"])
        mp = alg.mission_pose(v, r["pose"]["parent_frame"], body, links) if v else None
        if mp is None:
            unresolved += 1
            continue
        causal_items.append((c, np.asarray(mp.t), mp.q, r["tracking"], v["alignment_version"]))
    pairs, truth_missing = _truth_pairs(T, causal_items)
    est = np.array([it[1] for it, _, _ in pairs]).reshape(-1, 3)
    gt = np.array([g for _, g, _ in pairs]).reshape(-1, 3)
    causal = {
        "label": "as available in flight: each pose sample with the alignment version "
        "available at its availability time",
        "samples_in_flight": sum(
            f0 <= s["record"]["capture_pose"]["capture_time_ns"] <= f1 for s in samples
        ),
        "resolved": len(causal_items),
        "unresolved": unresolved,
        "truth_missing": truth_missing,
        "ate": sm.errors(est, gt),
    }
    for status in NAVIGATING:
        sel = [i for i, (it, _, _) in enumerate(pairs) if it[3] == status]
        by_tracking[status] = sm.errors(est[sel], gt[sel]) if sel else {"position_m": {"n": 0}}
    causal["ate_by_tracking"] = by_tracking
    first_version_ns = min((v["available_ns"] for v in aligned), default=None)
    aligned_session = aligned[-1]["map_session_id"] if aligned else None

    def reason_at(a_ns: int, b_ns: int, alignment: bool = True) -> str:
        """Why no resolved position: the alignment state and the estimator's own statuses."""

        if not alignment:
            head = None
        elif not aligned:
            why = (versions[-1].get("reason") if versions else al_info.get("reason")) or "none"
            head = f"unresolved: no alignment ({why})"
        elif first_version_ns is not None and a_ns < first_version_ns:
            head = "awaiting the startup alignment"
        else:
            head = None
        states, prev = [], None
        for t, sid, tracking, native in timeline:
            if t > b_ns:
                break
            if t <= a_ns:
                prev = (sid, tracking, native)
                continue
            states.append((sid, tracking, native))
        seq = ([prev] if prev else []) + states
        if not seq:
            return (head + "; " if head else "") + "no estimator output yet"
        parts = []
        for sid, tracking, _native in seq:
            label = (
                tracking if sid == aligned_session or not aligned else f"{tracking} (new session)"
            )
            if not parts or parts[-1] != label:
                parts.append(label)
        text = "status " + " -> ".join(parts)
        if head is None:
            sid, tracking, native = seq[0]
            if aligned and sid != aligned_session:
                head = "new map session after a reset, unresolved"
            elif tracking in NAVIGATING and len(parts) == 1:
                head = "no pose samples"
            else:
                head = native[:80] or tracking
        return f"{head}; {text}"

    cov = sm.coverage([it[0] for it in causal_items], f0, f1)
    causal["coverage"] = {k: v for k, v in cov.items() if k != "uncovered"}
    causal["failures"] = sm.failure_periods(cov, reason_at)
    if first_version_ns is not None and first_version_ns < f1:
        post = sm.coverage([it[0] for it in causal_items], max(f0, first_version_ns), f1)
        causal["coverage_after_first_alignment"] = {
            k: v for k, v in post.items() if k != "uncovered"
        }

    # ---- final: every capture's last corrected pose
    state = final_state(lines)
    in_flight = {sid: sum(f0 <= c[0] <= f1 for c in caps.values()) for sid, caps in state.items()}
    session = aligned_session or (max(in_flight, key=in_flight.get) if in_flight else None)
    final: dict = {
        "label": "final optimized trajectory: each capture's last corrected pose; best-fit "
        "rotation and translation, never scale",
        "session": session,
        "captures_in_flight_by_session": {k[:8]: v for k, v in in_flight.items()},
    }
    caps = sorted(state.get(session, {}).values(), key=lambda c: c[0]) if session else []
    target = caps[-1][1] if caps else None
    items = []
    for c_time, frame, pose in caps:
        if not f0 <= c_time <= f1:
            continue
        link = express(links, frame, target)
        if link is None:
            continue
        b = link.compose(pose.compose(to_body))
        items.append((c_time, np.asarray(b.t), b.q, frame, pose))
    fpairs, f_missing = _truth_pairs(T, items)
    final["captures"] = len(items)
    final["truth_missing"] = f_missing
    fcov = sm.coverage([it[0] for it in items], f0, f1)
    final["coverage"] = {k: v for k, v in fcov.items() if k != "uncovered"}
    final["failures"] = sm.failure_periods(fcov, lambda a, b: reason_at(a, b, alignment=False))
    if len(fpairs) >= 3:
        fe = np.array([it[1] for it, _, _ in fpairs])
        fg = np.array([g for _, g, _ in fpairs])
        fit = sm.fit_rigid(fe, fg)
        final["best_fit"] = {
            "rotation_deg": fit["rotation_deg"],
            "tilt_deg": fit["tilt_deg"],
            "yaw_deg": fit["yaw_deg"],
            "translation_m": fit["translation_m"].tolist(),
            "scale_fitted": False,
        }
        final["ate_best_fit"] = sm.errors(sm.apply_rigid(fit, fe), fg)
        final["rpe"] = _rpe_all([(it[0], it[1], it[2]) for it, _, _ in fpairs], T)
        if aligned:
            latest = aligned[-1]
            mm = []
            for it, g, _ in fpairs:
                mp = alg.mission_pose(latest, it[3], it[4].compose(to_body), links)
                if mp is not None:
                    mm.append((np.asarray(mp.t), g))
            final["ate_mission_frame_latest_alignment"] = {
                "alignment_version": latest["alignment_version"],
                **sm.errors(np.array([m for m, _ in mm]), np.array([g for _, g in mm])),
            }

    # ---- causal RPE: the samples as published, within the scoring session
    if session is not None and target is not None:
        raw = []
        for ln in samples:
            r = ln["record"]
            ref = r["capture_pose"]
            if ref["map_session_id"] != session or not f0 <= ref["capture_time_ns"] <= f1:
                continue
            link = express(links, r["pose"]["parent_frame"], target)
            if link is None:
                continue
            b = link.compose(rec.pose_of(r["pose"]).compose(to_body))
            raw.append((ref["capture_time_ns"], np.asarray(b.t), b.q))
        causal["rpe_as_published"] = _rpe_all(raw, T)

    stereo = stereo_times(archive, f0, f1)
    sample_tracking: dict[str, int] = {}
    for s in samples:
        if f0 <= s["record"]["capture_pose"]["capture_time_ns"] <= f1:
            k = s["record"]["tracking"]
            sample_tracking[k] = sample_tracking.get(k, 0) + 1
    run_json = _json(run / "run.json") or {}
    replay = _json(run / "replay" / "replay-attempt.json")
    return {
        "schema": SCHEMA,
        "label": LABEL,
        "kind": "estimator",
        "run": run.name,
        "run_dir": str(run),
        "estimator": {
            k: decl.get(k)
            for k in (
                "estimator_instance_id",
                "pipeline",
                "upstream_ref",
                "config_sha256",
                "wrapper_sha256",
                "clock",
                "capabilities",
            )
        },
        "flight_s": [f0 / 1e9, f1 / 1e9],
        "frames": {
            "stereo_pairs_in_flight": len(stereo),
            "pose_samples_in_flight_by_tracking": sample_tracking,
            "pose_frame": child,
        },
        "causal": causal,
        "final": final,
        "alignment": _alignment_evidence(al_info, T, lines, to_body, links),
        "timing": _latency(lines),
        "pacing": _pacing(replay),
        "resources": resources(run),
        "trace": {
            "run_json": run_json,
            "run_end": _json(run / "run-end.json"),
            "records_sha256": _sha256(run / "records.jsonl"),
            "records": len(lines),
            "clocks": "capture, availability, alignment and truth times are simulation time "
            "(ns); resources and replay timing are wall time",
        },
    }


def _pacing(replay: dict | None) -> dict | None:
    if replay is None:
        return None
    return {
        "status": replay.get("status"),
        "failure": replay.get("failure"),
        "rate": (replay.get("pacing") or {}).get("rate"),
        "messages": replay.get("messages"),
        "achieved_rate": (replay.get("timing") or {}).get("achieved_rate"),
        "max_lateness_s": (replay.get("timing") or {}).get("max_lateness_s"),
        "max_queue_depth_seen": (replay.get("timing") or {}).get("max_queue_depth_seen"),
        "wall_s": (replay.get("timing") or {}).get("wall_s"),
        "attempt_id": replay.get("attempt_id"),
        "manifest_sha256": replay.get("manifest_sha256"),
    }


def resources(run: Path) -> dict | None:
    """The common sampler's CPU/RAM/GPU samples (``pilot-resources.jsonl``), summarized."""

    lines = _jsonl(run / "pilot-resources.jsonl")
    if not lines:
        return None
    head = lines[0] if "method" in lines[0] else {}
    samples = [x for x in lines if "procs" in x]
    est_cpu, est_rss, rep_cpu, avail, swap_used, gpu_util, gpu_mem = [], [], [], [], [], [], []
    names: dict[str, float] = {}
    for s in samples:
        cpu = rss = rcpu = 0.0
        seen = False
        for p in s["procs"].values():
            if p["role"] == "estimator":
                seen = True
                cpu += p["cpu_pct"] or 0.0
                rss += p["rss_mb"]
                names[p["name"]] = max(names.get(p["name"], 0.0), p["rss_mb"])
            elif p["role"] == "replay":
                rcpu += p["cpu_pct"] or 0.0
        if seen:
            est_cpu.append(cpu)
            est_rss.append(rss)
            rep_cpu.append(rcpu)
        m = s["meminfo_kb"]
        avail.append(m["MemAvailable"] / 1024)
        swap_used.append((m["SwapTotal"] - m["SwapFree"]) / 1024)
        g = s.get("gpu")
        if g:
            gpu_util.append(g["utilization_pct"])
            gpu_mem.append(g["memory_used_mb"])
    return {
        "method": head.get("method"),
        "estimator_cpu_pct_of_one_core": sm.stats(est_cpu),
        "estimator_rss_mb_total": sm.stats(est_rss),
        "estimator_peak_rss_mb_by_process": names,
        "replay_publisher_cpu_pct": sm.stats(rep_cpu),
        "machine_mem_available_min_mb": min(avail, default=None),
        "machine_swap_used_growth_mb": (swap_used[-1] - swap_used[0]) if swap_used else None,
        "gpu_utilization_pct": sm.stats(gpu_util),
        "gpu_memory_used_mb": sm.stats(gpu_mem),
        "gpu_note": head.get("gpu_note"),
        "samples": len(samples),
    }


def score_reference(truth: dict) -> dict:
    """PX4's own EKF estimate on the same flight: the "reference", not truth and not a candidate."""

    T, R = truth["truth"], truth["reference"]
    flight = sm.flight_interval(T)
    if flight is None:
        raise ScoreError("no flight in the true path")
    f0, f1 = flight
    items = [
        (t, p, q)
        for t, p, q in zip(R.times_ns, R.positions, R.orientations, strict=True)
        if f0 <= t <= f1
    ]
    pairs, missing = _truth_pairs(T, items)
    est = np.array([it[1] for it, _, _ in pairs]).reshape(-1, 3)
    gt = np.array([g for _, g, _ in pairs]).reshape(-1, 3)
    cov = sm.coverage([it[0] for it in items], f0, f1)
    out = {
        "schema": SCHEMA,
        "label": LABEL,
        "kind": "reference",
        "run": "px4-reference",
        "estimator": {"pipeline": "PX4 EKF2 (GNSS-aided flight estimate): REFERENCE, not truth"},
        "flight_s": [f0 / 1e9, f1 / 1e9],
        "causal": {
            "label": "PX4's estimate in its local (mission) frame as logged in flight; no "
            "alignment",
            "resolved": len(items),
            "truth_missing": missing,
            "ate": sm.errors(est, gt),
            "coverage": {k: v for k, v in cov.items() if k != "uncovered"},
            "failures": sm.failure_periods(cov),
            "rpe_as_published": _rpe_all([it for it, _, _ in pairs], T),
        },
    }
    if len(pairs) >= 3:
        fit = sm.fit_rigid(est, gt)
        out["final"] = {
            "label": "the same estimate with a best-fit rotation and translation (no revisions "
            "exist), never scale",
            "best_fit": {
                "rotation_deg": fit["rotation_deg"],
                "translation_m": fit["translation_m"].tolist(),
            },
            "ate_best_fit": sm.errors(sm.apply_rigid(fit, est), gt),
            "coverage": out["causal"]["coverage"],
        }
    return out


def _git(args: list[str]) -> str | None:
    try:
        return subprocess.run(
            ["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=10
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def scorer_trace() -> dict:
    return {
        "argus_commit": _git(["rev-parse", "HEAD"]),
        "argus_dirty": bool(_git(["status", "--porcelain", "--", "experiments/evaluation"])),
        "scorer_sha256": _sha256(Path(__file__)),
        "metrics_sha256": _sha256(HERE / "slam_metrics.py"),
    }


def clock_check(refs_path: Path | None) -> dict | None:
    """PX4's clock against the simulation clock, from references logged with both."""

    rows = _jsonl(refs_path) if refs_path else []
    diffs = [abs(r["clock_ns"] - r["timestamp_us"] * 1000) / 1e6 for r in rows if "clock_ns" in r]
    if not diffs:
        return None
    return {
        "label": "|simulation clock at receipt - PX4 timestamp| of the recorded references",
        **sm.stats(diffs),
    }


def _default(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.floating | np.integer):
        return o.item()
    raise TypeError(type(o))


def cmd_score(args: argparse.Namespace) -> int:
    truth = load_truth(args.archive, args.truth_root)
    refs = read_references(args.init_refs)
    args.out.mkdir(parents=True, exist_ok=True)
    common = {
        "recording": args.archive.name,
        "recording_id": truth["recording_id"],
        "recording_manifest_sha256": truth["manifest_sha256"],
        "true_path_sha256": truth["sidecar_sha256"],
        "true_path_frame": truth["frame"],
        "true_path_samples": len(truth["truth"]),
        "references": {"file": str(args.init_refs) if args.init_refs else None, "n": len(refs)},
        "scorer": scorer_trace(),
    }
    ref = score_reference(truth) | common
    (args.out / "px4-reference.json").write_text(json.dumps(ref, indent=2, default=_default))
    status = 0
    for run in args.runs:
        try:
            doc = score_run(run, args.archive, truth, refs) | common
            doc["clock_check"] = clock_check(run / "init-references.jsonl")
        except ScoreError as error:
            print(f"{run}: {error}", file=sys.stderr)
            status = 1
            continue
        name = f"{doc['estimator']['estimator_instance_id']}-{run.name}.json"
        (args.out / name).write_text(json.dumps(doc, indent=2, default=_default))
        print(one_line(doc))
    print(one_line(ref))
    return status


def one_line(d: dict) -> str:
    c = d["causal"]
    f = d.get("final", {})

    def g(x, *keys):
        for k in keys:
            x = (x or {}).get(k)
        return x

    return (
        f"{d['run']}: causal ATE rmse {g(c, 'ate', 'position_m', 'rmse') or float('nan'):.3f} m "
        f"cov {g(c, 'coverage', 'fraction') or 0:.3f}; final ATE rmse "
        f"{g(f, 'ate_best_fit', 'position_m', 'rmse') or float('nan'):.3f} m "
        f"cov {g(f, 'coverage', 'fraction') or 0:.3f}"
    )


# ---------------------------------------------------------------- summary over replays

ROWS = (
    ("causal ATE RMSE (m)", ("causal", "ate", "position_m", "rmse")),
    ("causal ATE p95 (m)", ("causal", "ate", "position_m", "p95")),
    ("causal coverage", ("causal", "coverage", "fraction")),
    ("causal coverage after v1", ("causal", "coverage_after_first_alignment", "fraction")),
    ("failure periods after startup", ("causal", "failures", "after_startup", "count")),
    ("longest failure after startup (s)", ("causal", "failures", "after_startup", "longest_s")),
    ("final ATE RMSE, best fit (m)", ("final", "ate_best_fit", "position_m", "rmse")),
    (
        "final ATE RMSE, latest alignment (m)",
        ("final", "ate_mission_frame_latest_alignment", "position_m", "rmse"),
    ),
    ("final coverage", ("final", "coverage", "fraction")),
    ("RPE 1 m, final (m)", ("final", "rpe", "1m", "translation_m", "rmse")),
    ("RPE 5 m, final (m)", ("final", "rpe", "5m", "translation_m", "rmse")),
    ("RPE 5 m, final (deg)", ("final", "rpe", "5m", "rotation_deg", "rmse")),
    ("RPE 1 m, as published (m)", ("causal", "rpe_as_published", "1m", "translation_m", "rmse")),
    ("RPE 5 m, as published (m)", ("causal", "rpe_as_published", "5m", "translation_m", "rmse")),
    ("alignment v1 residual vs PX4 (m)", ("alignment", "first", "position_residual_rms_m")),
    ("alignment v1 yaw error vs truth (deg)", ("alignment", "v1_against_truth", "yaw_error_deg")),
    ("alignment versions", ("alignment", "versions")),
    ("capture to pose median (ms)", ("timing", "capture_to_pose_ms", "median")),
    ("capture to pose p95 (ms)", ("timing", "capture_to_pose_ms", "p95")),
    ("correction delay median (ms)", ("timing", "correction_delay_ms", "median")),
    ("estimator CPU mean (% of a core)", ("resources", "estimator_cpu_pct_of_one_core", "mean")),
    ("estimator RSS peak (MB)", ("resources", "estimator_rss_mb_total", "max")),
    ("GPU memory used max (MB)", ("resources", "gpu_memory_used_mb", "max")),
    ("replay achieved rate", ("pacing", "achieved_rate")),
    ("replay max lateness (s)", ("pacing", "max_lateness_s")),
)


def _get(d, path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _fmt(values: list) -> str:
    vals = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
    if not vals:
        return "—"
    if len(vals) == 1:
        return f"{vals[0]:.3g}"
    return f"{statistics.fmean(vals):.3g} [{min(vals):.3g}–{max(vals):.3g}]"


def summarize(dirs: list[Path]) -> dict:
    out: dict = {"label": LABEL, "recordings": {}, "inputs": {}}
    for d in dirs:
        docs = [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))]
        groups: dict[str, list[dict]] = {}
        for doc in docs:
            key = doc["estimator"].get("estimator_instance_id") or doc["run"]
            groups.setdefault(key, []).append(doc)
        out["recordings"][d.name] = {
            k: {
                "runs": [g["run"] for g in v],
                "rows": {name: [_get(g, path) for g in v] for name, path in ROWS},
            }
            for k, v in groups.items()
        }
        manifests = {doc.get("recording_manifest_sha256") for doc in docs}
        replayed = {
            _get(doc, ("pacing", "manifest_sha256")) for doc in docs if doc["kind"] == "estimator"
        }
        out["inputs"][d.name] = {
            "recording_id": next((doc.get("recording_id") for doc in docs), None),
            "manifest_sha256": sorted(manifests),
            "true_path_sha256": sorted({doc.get("true_path_sha256") for doc in docs}),
            "replays": sum(doc["kind"] == "estimator" for doc in docs),
            "identical_recording": len(manifests) == 1 and replayed <= manifests,
        }
    return out


def markdown(summary: dict) -> str:
    lines = [f"_{summary['label']}_", ""]
    for recname, groups in summary["recordings"].items():
        keys = sorted(groups, key=lambda k: (k == "px4-reference", k))
        inp = summary["inputs"].get(recname, {})
        lines += [f"### {recname}", ""]
        lines.append(
            f"{inp.get('replays')} replays of recording `{inp.get('recording_id')}`; every replay "
            f"read the same sealed manifest: {'yes' if inp.get('identical_recording') else 'NO'}."
        )
        lines.append("")
        heads = [f"{k} (n={len(groups[k]['runs'])})" for k in keys]
        lines.append("| Measure | " + " | ".join(heads) + " |")
        lines.append("|---|" + "---|" * len(keys))
        for name, _ in ROWS:
            lines.append(
                f"| {name} | " + " | ".join(_fmt(groups[k]["rows"][name]) for k in keys) + " |"
            )
        lines.append("")
    lines.append("Cells: mean [min–max] over the replays; — not applicable or not available.")
    return "\n".join(lines) + "\n"


def cmd_summarize(args: argparse.Namespace) -> int:
    s = summarize(args.dirs)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(s, indent=2, default=_default))
    md = markdown(s)
    (args.out / "summary.md").write_text(md)
    print(md)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="slam_score.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score", help="score runs of one recording against its sealed true path")
    s.add_argument("runs", type=Path, nargs="+", help="estimator run folders")
    s.add_argument("--archive", type=Path, required=True)
    s.add_argument("--init-refs", type=Path, help="the recording's PX4 references (run inputs)")
    s.add_argument("--truth-root", type=Path, help="default: beside the replay folder")
    s.add_argument("--out", type=Path, required=True)
    s.set_defaults(func=cmd_score)
    m = sub.add_parser("summarize", help="tables with the spread over repeated replays")
    m.add_argument("dirs", type=Path, nargs="+", help="score folders, one per recording")
    m.add_argument("--out", type=Path, required=True)
    m.set_defaults(func=cmd_summarize)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
