"""M2-EVL01 (#100): known-error analytical fixtures for the RQ1 pilot scorer (controlled checks).

Every expected number below is derived by hand from the fixture's construction; none comes from
running the scorer. Real estimator results are the replay evidence in docs/evidence/m2-evl01.md.
"""

import importlib.util
import json
import math
import sys
import uuid
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "experiments/replay/tests"))
sm = importlib.import_module("slam_metrics")
SPEC = importlib.util.spec_from_file_location("slam_score", HERE / "slam_score.py")
score = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(score)

from argus_replay import truth_sidecar  # noqa: E402
from argus_slam.common import records as rec  # noqa: E402
from argus_slam.common.geometry import Pose, q_from_yaw  # noqa: E402
from synth import write_truth_ulog  # noqa: E402

NS = 1_000_000_000
CAL_PATH = ROOT / "simulation/models/x500_stereo/calibration.json"
CAL = json.loads(CAL_PATH.read_text())


def rot(q, v):
    return np.array(Pose.of((0, 0, 0), q).apply(tuple(v)))


# ---------------------------------------------------------------- frames


def test_px4_attitude_converts_to_the_flu_body_in_enu():
    c, s = math.cos, math.sin
    # Level, heading east in NED (yaw 90°) is ENU yaw 0: the identity.
    q = sm.q_enu_flu_from_ned_frd((c(math.pi / 4), 0, 0, s(math.pi / 4)))
    assert np.allclose(q, (0, 0, 0, 1), atol=1e-12)
    # Heading north, nose 10° up: the body x axis points north and up, body y (left) west.
    p = math.radians(10)
    q = sm.q_enu_flu_from_ned_frd((c(p / 2), 0, s(p / 2), 0))
    assert np.allclose(rot(q, (1, 0, 0)), (0, c(p), s(p)), atol=1e-12)
    assert np.allclose(rot(q, (0, 1, 0)), (-1, 0, 0), atol=1e-12)
    assert sm.ned_to_enu((1.0, 2.0, -3.0)) == (2.0, 1.0, 3.0)


def test_the_mission_origin_is_placed_by_the_two_geodetic_references():
    sim = {"lat_deg": 47.0, "lon_deg": 8.0, "alt_m": 100.0, "vehicle_ned_m_at_reference": [0, 0, 0]}
    r = sm.EARTH_RADIUS_M
    px4 = {
        "lat_deg": 47.0 + math.degrees(1.0 / r),  # 1 m north
        "lon_deg": 8.0 + math.degrees(2.0 / (r * math.cos(math.radians(47.0)))),  # 2 m east
        "alt_m": 100.5,
    }
    f = sm.mission_from_world(sim, px4)
    assert np.allclose(f["origin_world_enu_m"], (2.0, 1.0, 0.5), atol=1e-9)
    # The vehicle stood 3 m east of the world origin when the simulator took its reference.
    f = sm.mission_from_world(sim | {"vehicle_ned_m_at_reference": [0, 3, 0]}, px4)
    assert np.allclose(f["origin_world_enu_m"], (5.0, 1.0, 0.5), atol=1e-9)


# ---------------------------------------------------------------- ATE, fit, RPE


def line(n=201, speed=1.25, rate=20.0):
    """A straight level flight east: (time, position, FLU-in-ENU orientation).

    1.25 m/s at 20 Hz: 1/16 m steps, exact in binary, so 1 m and 5 m are whole steps.
    """

    return [
        (round(k / rate * NS), np.array([speed * k / rate, 0.0, 5.0]), (0, 0, 0, 1))
        for k in range(n)
    ]


def test_ate_of_a_constant_offset_is_that_offset():
    gt = np.array([p for _, p, _ in line()])
    e = sm.errors(gt + [0.3, 0.4, 0.0], gt)
    assert e["position_m"]["rmse"] == pytest.approx(0.5)
    assert e["horizontal_m"]["max"] == pytest.approx(0.5)
    assert e["vertical_m"]["max"] == pytest.approx(0.0)
    e = sm.errors(gt + [0.0, 0.0, -0.2], gt)
    assert e["vertical_m"]["rmse"] == pytest.approx(0.2) and e["position_m"][
        "p95"
    ] == pytest.approx(0.2)


def test_the_rigid_fit_recovers_rotation_and_translation_and_never_scale():
    rng = np.random.default_rng(1)
    gt = rng.uniform(-10, 10, (200, 3))
    q = Pose.of((0, 0, 0), (0.05, -0.03, math.sin(0.4), math.cos(0.4))).q
    r = np.array([rot(q, e) for e in np.eye(3)]).T
    est = (r.T @ (gt - [3.0, -2.0, 1.0]).T).T  # truth = R est + t
    fit = sm.fit_rigid(est, gt)
    assert np.allclose(sm.apply_rigid(fit, est), gt, atol=1e-9)
    assert not fit["scale_fitted"]
    # A 10 % scale error on a circle of radius 10 m about its centre: the best rigid fit is the
    # identity and leaves exactly 1 m at every point. Fitting scale would hide it.
    a = np.linspace(0, 2 * math.pi, 360, endpoint=False)
    circle = np.c_[10 * np.cos(a), 10 * np.sin(a), np.zeros_like(a)]
    fit = sm.fit_rigid(1.1 * circle, circle)
    res = sm.errors(sm.apply_rigid(fit, 1.1 * circle), circle)["position_m"]
    assert res["rmse"] == pytest.approx(1.0) and res["max"] == pytest.approx(1.0)
    assert fit["rotation_deg"] == pytest.approx(0.0, abs=1e-6)


def test_rpe_of_a_two_percent_scale_drift_is_two_percent_of_the_distance():
    truth = sm.Trajectory.build(line())
    est = [(t, 1.02 * p - [0, 0, 0.1 * p[2]], q) for t, p, q in line()]  # 2 % longer, any offset
    r = sm.rpe(est, truth, 1.0)
    assert r["translation_m"]["max"] == pytest.approx(0.02, abs=1e-9)
    assert r["drift_pct"]["mean"] == pytest.approx(2.0, abs=1e-6)
    assert r["rotation_deg"]["max"] == pytest.approx(0.0, abs=1e-9)
    assert sm.rpe(est, truth, 5.0)["translation_m"]["rmse"] == pytest.approx(0.1, abs=1e-9)


def test_rpe_ignores_a_rigid_transform_and_measures_heading_drift():
    truth = sm.Trajectory.build(line())
    g = Pose.of((4.0, -1.0, 2.0), q_from_yaw(1.2))
    moved = [(t, np.array(g.apply(tuple(p))), g.compose(Pose.of(p, q)).q) for t, p, q in line()]
    r = sm.rpe(moved, truth, 5.0)
    assert r["translation_m"]["max"] < 1e-9 and r["rotation_deg"]["max"] < 1e-6
    # A heading that drifts 1° per metre: 5° of rotation error over 5 m.
    drift = [(t, p, q_from_yaw(math.radians(p[0]))) for t, p, q in line()]
    r = sm.rpe(drift, truth, 5.0)
    assert r["rotation_deg"]["mean"] == pytest.approx(5.0, abs=1e-6)


def test_rpe_pairs_never_span_a_gap():
    truth = sm.Trajectory.build(line())
    est = [e for e in line() if not 2 * NS < e[0] < 6 * NS]  # a 4 s (5 m) gap from 2.5 m
    r = sm.rpe(est, truth, 1.0)
    assert r["pairs_spanning_a_gap_skipped"] == 16  # every start in the last metre before it
    assert r["translation_m"]["max"] < 1e-12


# ---------------------------------------------------------------- coverage and failures


def test_lost_tracking_is_a_failure_period_never_dropped():
    times = [round(k * 0.05 * NS) for k in range(0, 201) if not 80 <= k < 120]  # lost 4.0-6.0 s
    cov = sm.coverage(times, 0, 10 * NS)
    assert cov["covered_s"] == pytest.approx(10.0 - 2.05)  # 3.95 → 6.00 uncovered
    f = sm.failure_periods(cov, lambda a, b: "lost")
    assert f["count"] == 1 and f["periods"][0]["duration_s"] == pytest.approx(2.05)
    assert f["after_startup"]["recovered"] == 1 and f["periods"][0]["reason"] == "lost"
    # Lost until the end: a failure that never recovers.
    cov = sm.coverage([t for t in times if t < 4 * NS], 0, 10 * NS)
    f = sm.failure_periods(cov)
    assert f["after_startup"]["not_recovered"] == 1
    assert f["failure_s"] == pytest.approx(10.0 - 3.95)
    # Nothing before 2 s: the startup period still counts as failure time.
    cov = sm.coverage([t for t in times if t >= 2 * NS], 0, 10 * NS)
    f = sm.failure_periods(cov)
    assert f["periods"][0]["startup"] and f["failure_s"] == pytest.approx(2.0 + 2.05)


def test_coverage_edges_and_gap_convention():
    # 10 Hz positions cover; the interval's ends within the gap convention count as covered.
    times = [round((0.3 + k * 0.1) * NS) for k in range(95)]  # 0.3 .. 9.7 s
    cov = sm.coverage(times, 0, 10 * NS)
    assert cov["fraction"] == pytest.approx(1.0) and cov["uncovered"] == []
    cov = sm.coverage(times[::6], 0, 10 * NS)  # 0.6 s apart: above the 0.5 s convention
    assert cov["covered_s"] == pytest.approx(0.3)  # only the start edge


def test_truth_interpolation_and_gaps():
    t = sm.Trajectory.build([(0, (0, 0, 0), (0, 0, 0, 1)), (NS // 10, (1, 0, 0), (0, 0, 0, 1))])
    p, q = t.at(NS // 40)
    assert np.allclose(p, (0.25, 0, 0)) and q == (0, 0, 0, 1)
    gap = sm.Trajectory.build([(0, (0, 0, 0), None), (NS, (1, 0, 0), None)])
    assert gap.at(NS // 2) is None  # more than 100 ms between true samples: no truth there


def test_the_flight_interval_runs_from_takeoff_to_landing():
    up = [
        (round(k * 0.02 * NS), (0, 0, min(5, max(0, k * 0.02 - 2), max(0, 12 - k * 0.02))), None)
        for k in range(700)
    ]
    f = sm.flight_interval(sm.Trajectory.build(up))
    assert f[0] == pytest.approx(2.5 * NS, abs=1e6) and f[1] == pytest.approx(11.5 * NS, abs=1e6)


# ---------------------------------------------------------------- one run, end to end

YAW = 0.7
SHIFT = (3.0, -2.0, 0.5)
ORIGIN_NED = (0.5, -0.3, 0.0)  # PX4's local origin in Gazebo's world


def world(t_s: float):
    """Gazebo world pose: climb 10-15 s, fly east 20 m at 1 m/s, descend 35-40 s (NED, FRD)."""

    up = min(t_s - 10, 5.0) if t_s < 35 else 5.0 - (t_s - 35)
    up = max(0.0, up)
    east = min(max(t_s - 15, 0.0), 20.0)
    return (0.0, east, -up), (math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4))


def mission_body(t_s: float) -> Pose:
    (n, e, d), _ = world(t_s)
    return Pose.of((e - ORIGIN_NED[1], n - ORIGIN_NED[0], -d), (0, 0, 0, 1))


def body_to(child: str) -> Pose:
    for x in CAL["extrinsics"]:
        if x["parent_frame"] == CAL["frames"]["body"] and x["child_frame"] == child:
            return rec.pose_of(x)
    raise KeyError(child)


def make_recording(tmp_path: Path) -> Path:
    archive = tmp_path / "replay" / "rec"
    archive.mkdir(parents=True)
    (archive / "calibration.json").write_text(CAL_PATH.read_text())
    with (archive / "index.jsonl").open("w") as f:
        for k in range(100, 801):
            f.write(json.dumps({"stream": "left_image", "stamp_ns": k * 50_000_000}) + "\n")
    log = write_truth_ulog(
        tmp_path / "f.ulg",
        world,
        5.0,
        45.0,
        px4_error_ned=(0.1, 0.0, 0.0),
        px4_origin_offset_ned=ORIGIN_NED,
    )
    side = truth_sidecar.write(archive, "rec-id", [log], stable_s=0.0)
    manifest = {
        "recording_id": "rec-id",
        "evaluator_truth": {"excluded": True, "sidecar_sha256": side["sha256"]},
    }
    (archive / "manifest.json").write_text(json.dumps(manifest))
    return archive


def make_run(tmp_path: Path, name: str, online_alignment: bool) -> Path:
    """A run whose map is the mission frame turned by YAW and shifted by SHIFT, posing the IMU.

    Lost from 25 to 26 s. Online alignment: v1 at 21 s is 0.3 m off north, v2 at 30 s exact.
    """

    run = tmp_path / name
    run.mkdir()
    f = rec.RecordFactory("run", "uav-1", "est-a")
    sid = str(uuid.uuid4())
    mission_from_map = Pose(SHIFT, q_from_yaw(YAW))
    imu = CAL["frames"]["imu"]
    out = []

    def put(kind, r):
        out.append(rec.envelope(kind, r))

    put(
        rec.ESTIMATOR_DECLARATION,
        f.declaration(
            5 * NS,
            pipeline="fixture",
            upstream_ref="u",
            config_sha256="c",
            wrapper_sha256="w",
            historical_corrections="native",
            keyframes="native",
            loop_closure="native",
            covariance="unavailable",
            correction_batches="both",
        ),
    )
    put(
        rec.SESSION_EVENT,
        f.session_event(5 * NS, session_id=sid, kind="status", tracking="initializing"),
    )
    put(
        rec.SESSION_EVENT,
        f.session_event(11 * NS, session_id=sid, kind="status", tracking="tracking"),
    )
    put(
        rec.SESSION_EVENT,
        f.session_event(
            25 * NS, session_id=sid, kind="status", tracking="lost", native_reason="no features"
        ),
    )
    put(
        rec.SESSION_EVENT,
        f.session_event(26 * NS, session_id=sid, kind="status", tracking="tracking"),
    )
    captures = []
    for k in range(220, 786):  # 11.00 .. 39.25 s
        c = k * 50_000_000
        if 25 * NS <= c < 26 * NS:
            continue
        pose = mission_from_map.inverse().compose(mission_body(c / NS)).compose(body_to(imu))
        captures.append((k, c, pose))
        put(
            rec.POSE_SAMPLE,
            f.pose_sample(
                c + 30_000_000,
                session_id=sid,
                capture_sequence=k,
                capture_time_ns=c,
                pose=pose,
                child_frame=imu,
                tracking="tracking",
                pose_revision=0,
            ),
        )
    end = round(39.6 * NS)
    put(
        rec.POSE_REVISION_BATCH,
        f.revision_batch(
            end,
            session_id=sid,
            revision=1,
            kind="complete",
            cause="global_optimization",
            corrected=[
                f.corrected_pose(capture_sequence=k, capture_time_ns=c, pose=p, child_frame=imu)
                for k, c, p in captures
            ],
        ),
    )
    put(
        rec.ESTIMATOR_MEASUREMENT,
        f.measurement(
            end,
            session_id=sid,
            processing_ms=5.0,
            queue_depth=0,
            dropped_inputs=0,
            late_inputs=0,
            method="fixture",
            correction_delay_ms=40.0,
        ),
    )
    out.sort(key=lambda e: e["simulation_time_ns"])
    (run / "records.jsonl").write_text("".join(json.dumps(e) + "\n" for e in out))
    if online_alignment:
        base = {
            "status": "aligned",
            "map_session_id": sid,
            "map_frame": f.map_frame,
            "yaw_rad": YAW,
            "start_ns": 11 * NS,
            "end_ns": 21 * NS,
            "pairs": 200,
            "position_residual_rms_m": 0.3,
        }
        v1 = base | {
            "alignment_version": 1,
            "cause": "startup window",
            "frozen_at_ns": 21 * NS,
            "translation_m": [SHIFT[0], SHIFT[1] + 0.3, SHIFT[2]],
        }
        v2 = base | {
            "alignment_version": 2,
            "cause": "revision",
            "available_ns": 30 * NS,
            "frozen_at_ns": 21 * NS,
            "translation_m": list(SHIFT),
        }
        (run / "alignments.jsonl").write_text(json.dumps(v1) + "\n" + json.dumps(v2) + "\n")
    (run / "replay").mkdir()
    (run / "replay" / "replay-attempt.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "pacing": {"rate": 1.0},
                "timing": {"achieved_rate": 1.0, "max_lateness_s": 0.004},
            }
        )
    )
    (run / "pilot-resources.jsonl").write_text(
        json.dumps({"method": "fixture"})
        + "\n"
        + "".join(
            json.dumps(
                {
                    "procs": {
                        "1": {
                            "name": "est",
                            "role": "estimator",
                            "cpu_pct": 50.0 + i,
                            "rss_mb": 100.0,
                        },
                        "2": {
                            "name": "raw_replay.py",
                            "role": "replay",
                            "cpu_pct": 10.0,
                            "rss_mb": 50.0,
                        },
                    },
                    "meminfo_kb": {"MemAvailable": 4_000_000, "SwapTotal": 100, "SwapFree": 100},
                    "gpu": {"utilization_pct": 3.0, "memory_used_mb": 500.0},
                }
            )
            + "\n"
            for i in range(3)
        )
    )
    return run


def mission_refs(path: Path) -> Path:
    """The PX4 references of the fixture, exact (a run input in the vin01.py export format)."""

    lines = []
    for k in range(500, 4501):  # 100 Hz: every capture time has a reference
        t = k / 100
        b = mission_body(t)
        lines.append({"time_ns": round(t * NS), "position_enu": list(b.t), "yaw_enu": 0.0})
    path.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return path


def test_one_run_scores_causal_and_final_accuracy_with_known_errors(tmp_path):
    archive = make_recording(tmp_path)
    truth = score.load_truth(archive)
    assert np.allclose(truth["frame"]["origin_world_enu_m"], (-0.3, 0.5, 0.0), atol=1e-6)
    d = score.score_run(make_run(tmp_path, "online", True), archive, truth, [])
    assert d["flight_s"] == pytest.approx([10.5, 39.5], abs=1e-6)
    c = d["causal"]
    # Resolved only once v1 is available (21 s): 160 samples on v1 (0.3 m off), 186 on v2 (exact).
    assert c["resolved"] == 346 and c["unresolved"] == 200
    assert c["ate"]["position_m"]["rmse"] == pytest.approx(0.3 * math.sqrt(160 / 346), abs=1e-4)
    assert c["ate"]["position_m"]["max"] == pytest.approx(0.3, abs=1e-4)
    assert c["ate"]["vertical_m"]["max"] == pytest.approx(0.0, abs=1e-4)
    # Failures: the startup until v1 and the 1.05 s lost period, recovered; never dropped.
    periods = c["failures"]["periods"]
    assert [x for p in periods for x in (p["start_s"], p["end_s"])] == pytest.approx(
        [10.5, 21.0, 24.95, 26.0]
    )
    assert periods[0]["startup"] and "awaiting the startup alignment" in periods[0]["reason"]
    assert periods[1]["recovered"] and "lost" in periods[1]["reason"]
    assert c["coverage"]["fraction"] == pytest.approx((29.0 - 10.5 - 1.05) / 29.0)
    assert c["rpe_as_published"]["5m"]["translation_m"]["max"] < 1e-4
    # Final: every capture exact in the map frame; the fit finds the map's yaw, never a scale.
    f = d["final"]
    assert f["ate_best_fit"]["position_m"]["max"] < 1e-4
    assert f["best_fit"]["yaw_deg"] == pytest.approx(math.degrees(YAW), abs=1e-3)
    assert f["ate_mission_frame_latest_alignment"]["position_m"]["max"] < 1e-4
    assert [
        x for p in f["failures"]["periods"] for x in (p["start_s"], p["end_s"])
    ] == pytest.approx([24.95, 26.0])
    assert f["rpe"]["1m"]["pairs"] > 0 and f["rpe"]["1m"]["translation_m"]["max"] < 1e-4
    # Alignment evidence: v1 is 0.3 m from the fit to the true path, with no yaw error.
    a = d["alignment"]
    assert a["versions"] == 2 and a["source"] == "online alignments.jsonl"
    assert a["v1_against_truth"]["translation_difference_m"] == pytest.approx(0.3, abs=1e-4)
    assert a["v1_against_truth"]["yaw_error_deg"] == pytest.approx(0.0, abs=1e-4)
    t = d["timing"]
    assert t["capture_to_pose_ms"]["median"] == pytest.approx(30.0)
    assert t["correction_delay_ms"]["median"] == 40.0 and len(t["optimizations"]) == 1
    r = d["resources"]
    assert r["estimator_cpu_pct_of_one_core"]["mean"] == pytest.approx(51.0)
    assert r["replay_publisher_cpu_pct"]["mean"] == 10.0 and r["gpu_memory_used_mb"]["max"] == 500.0
    assert "DEVELOPMENTAL" in d["label"] and "winner" in d["label"]


def test_without_an_online_log_the_alignment_is_recomputed_causally_from_run_inputs(tmp_path):
    archive = make_recording(tmp_path)
    truth = score.load_truth(archive)
    refs = score.read_references(mission_refs(tmp_path / "refs.jsonl"))
    d = score.score_run(make_run(tmp_path, "recomputed", False), archive, truth, refs)
    a = d["alignment"]
    assert a["source"].startswith("recomputed causally")
    assert a["first"]["status"] == "aligned" and a["first"]["start_reason"] == "initialization"
    assert a["first"]["position_residual_rms_m"] < 1e-4
    assert a["first"]["available_ns"] >= 21 * NS  # the window closed at 21 s
    assert d["causal"]["ate"]["position_m"]["max"] < 1e-4
    # Without references or a log there is no alignment: every position stays unresolved.
    d = score.score_run(make_run(tmp_path, "none", False), archive, truth, [])
    assert d["causal"]["resolved"] == 0 and d["causal"]["coverage"]["fraction"] == 0.0
    assert d["causal"]["failures"]["periods"][0]["reason"].startswith("unresolved: no alignment")
    assert d["final"]["ate_best_fit"]["position_m"]["max"] < 1e-4  # final needs no alignment


def test_px4_reference_is_scored_in_the_mission_frame_and_labelled(tmp_path):
    truth = score.load_truth(make_recording(tmp_path))
    d = score.score_reference(truth)
    assert d["kind"] == "reference" and "REFERENCE, not truth" in d["estimator"]["pipeline"]
    # PX4's estimate is 0.1 m north of the truth throughout (float32 in the log).
    assert d["causal"]["ate"]["position_m"]["mean"] == pytest.approx(0.1, abs=1e-4)
    assert d["causal"]["ate"]["horizontal_m"]["max"] == pytest.approx(0.1, abs=1e-4)


def test_the_true_path_must_match_the_recording_seal(tmp_path):
    archive = make_recording(tmp_path)
    m = json.loads((archive / "manifest.json").read_text())
    (archive / "manifest.json").write_text(json.dumps(m | {"evaluator_truth": {"excluded": True}}))
    with pytest.raises(score.ScoreError, match="without --with-truth"):
        score.load_truth(archive)
    m["evaluator_truth"]["sidecar_sha256"] = "sha256:" + "0" * 64
    (archive / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(score.ScoreError, match="hash differs"):
        score.load_truth(archive)


def test_summary_reports_the_spread_over_replays(tmp_path):
    archive = make_recording(tmp_path)
    truth = score.load_truth(archive)
    out = tmp_path / "scores" / "rec"
    out.mkdir(parents=True)
    for i in (1, 2):
        d = score.score_run(make_run(tmp_path, f"r{i}", True), archive, truth, [])
        (out / f"est-a-r{i}.json").write_text(json.dumps(d, default=score._default))
    s = score.summarize([out])
    row = s["recordings"]["rec"]["est-a"]["rows"]["causal coverage"]
    assert len(row) == 2 and row[0] == pytest.approx(row[1])
    md = score.markdown(s)
    assert "DEVELOPMENTAL" in md and "est-a (n=2)" in md and "[" in md
