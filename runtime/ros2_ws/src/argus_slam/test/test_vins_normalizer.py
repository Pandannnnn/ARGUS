"""VINS-Fusion adapter core (#99): native VINS/loop_fusion outputs → common records.

Controlled fixtures with synthetic native messages. They verify the deterministic mapping;
the real estimator runs in docs/evidence/m2-vin01.md establish what VINS actually does.
"""

import itertools
import json
import math

from argus_slam.common import records as rec
from argus_slam.common.admission import admission
from argus_slam.common.geometry import Pose, pose_error, q_from_yaw
from argus_slam.common.reconstruct import RULE
from argus_slam.vins_fusion import config as vins_config
from argus_slam.vins_fusion.normalizer import VinsNormalizer, stamp_key
from slam_fixtures import RUN_ID, validate

FRAME_NS = 100_000_000  # VINS estimates every second 20 Hz frame
LATENCY_NS = 30_000_000


def _ids():
    counter = itertools.count()
    return lambda: f"00000000-0000-4000-8000-{next(counter):012d}"


def make(loop: bool = True) -> VinsNormalizer:
    return VinsNormalizer(
        rec.RecordFactory(RUN_ID, "uav-1", "vins-fusion-a"),
        loop_fusion=loop,
        child_frame="uav_1/stereo_imu",
        upstream_ref="test",
        config_sha256="sha256:" + "a" * 64,
        wrapper_sha256="sha256:" + "b" * 64,
        new_session_id=_ids(),
    )


def status(t: int, solver: str = "non_linear", track: int = 80, images: int = 0) -> dict:
    return {
        "t_ns": t,
        "solver": solver,
        "track_num": track,
        "features": track,
        "process_ms": 12.5,
        "images_in": images,
        "queued": 0,
        "sync_dropped": 0,
        "failure_occur": False,
        "wall_ns": 0,
    }


def odom(i: int) -> Pose:
    return Pose.of((0.5 * i, 0.0, 10.0), q_from_yaw(0.0))


def feed(n: VinsNormalizer, i: int, track: int = 80, rect_shift: float = 0.0) -> list:
    t = 21_000_000_000 + i * FRAME_NS
    now = t + LATENCY_NS
    out = n.on_status(status(t - 1, track=track, images=2 * i), now)  # truncated stamp
    out += n.on_vio(t, odom(i), [0.0] * 36, now)
    rect = Pose.of((0.5 * i + rect_shift, 0.0, 10.0), q_from_yaw(0.0))
    if n.loop:
        out += n.on_rect(t, rect, now)
    return out


def kf(index: int, i: int, seq: int = 1, x_shift: float = 0.0, yaw: float = 0.0) -> dict:
    t = 21_000_000_000 + i * FRAME_NS
    o = odom(i)
    corrected = Pose.of((o.t[0] + x_shift, o.t[1], o.t[2]), q_from_yaw(yaw))
    return {
        "index": index,
        "sequence": seq,
        "t_ns": t,
        "p": list(corrected.t),
        "q": list(corrected.q),
        "vio_p": list(o.t),
        "vio_q": list(o.q),
        "has_loop": False,
        "loop_index": -1,
    }


def types(out) -> list[str]:
    return [t for t, _ in out]


def test_stamp_key_rounds_truncated_vins_stamps():
    assert stamp_key(21_051_999_999) == 21_052_000_000
    assert stamp_key(21_052_000_000) == 21_052_000_000


def test_initialization_tracking_and_pose_samples():
    n = make()
    out = n.declaration(1)
    t0 = 21_000_000_000
    out += n.on_status(status(t0 - FRAME_NS, solver="initial"), t0)
    out += feed(n, 0) + feed(n, 1)
    models = validate(out)
    assert types(out)[:3] == [rec.ESTIMATOR_DECLARATION, rec.SESSION_EVENT, rec.SESSION_EVENT]
    assert models[1].tracking == "initializing" and models[2].tracking == "tracking"
    samples = [m for m in models if type(m).__name__ == "PoseSample"]
    assert [s.capture_pose.capture_sequence for s in samples] == [0, 1]
    assert samples[1].capture_pose.capture_time_ns == t0 + FRAME_NS
    assert samples[1].availability_time_ns - samples[1].capture_pose.capture_time_ns == LATENCY_NS
    assert all(s.covariance == "unavailable" for s in samples)
    assert models[0].capabilities.historical_corrections == "native"


def test_keyframe_is_an_incremental_native_revision():
    n = make()
    out = n.declaration(1) + feed(n, 0) + feed(n, 1) + feed(n, 2)
    out += n.on_history({"event": "keyframe", "keyframe": kf(10, 1)}, 21_400_000_000)
    models = validate(out)
    batch = models[-1]
    assert batch.kind == "incremental" and batch.revision == 1 and batch.predecessor_revision == 0
    assert batch.corrected[0].origin == "native" and batch.corrected[0].capture_sequence == 1
    assert batch.cause == "other" and "keyframe 10" in batch.cause_detail


def test_loop_optimization_is_a_complete_batch_with_reconstructed_captures():
    n = make()
    out = n.declaration(1)
    for i in range(12):
        out += feed(n, i)
    for index, i in ((0, 0), (1, 4), (2, 8)):
        out += n.on_history({"event": "keyframe", "keyframe": kf(index, i)}, 22_200_000_000)
    out += n.on_history({"event": "loop_detected", "cur_index": 2, "old_index": 0}, 22_200_000_000)
    bent = [kf(0, 0), kf(1, 4, x_shift=0.3, yaw=0.01), kf(2, 8, x_shift=0.9, yaw=0.03)]
    optimized = {
        "event": "optimized",
        "revision": 1,
        "cur_index": 2,
        "first_looped_index": 0,
        "cur_t_ns": 21_800_000_000,
        "keyframes": bent,
    }
    out += n.on_history(optimized, 22_300_000_000)
    models = validate(out)
    batch = models[-1]
    assert batch.kind == "complete" and batch.cause == "loop_closure"
    assert batch.correction_available_time_ns == 22_300_000_000
    by_seq = {c.capture_sequence: c for c in batch.corrected}
    assert set(by_seq) == set(range(12))
    assert {s for s, c in by_seq.items() if c.origin == "native"} == {0, 4, 8}
    c6 = by_seq[6]
    assert c6.origin == "reconstructed" and c6.anchor_sequence == 4
    assert c6.reconstruction_rule == RULE
    # T_map_c = T_map_a · T_odom_a⁻¹ · T_odom_c
    anchor = Pose.of(bent[1]["p"], bent[1]["q"])
    expected = anchor.compose(odom(4).inverse()).compose(odom(6))
    got = rec.pose_of(c6.pose.model_dump())
    assert pose_error(got, expected)[0] < 1e-9
    assert by_seq[11].anchor_sequence == 8  # after the last anchor: latest before it
    lines = [rec.envelope(t, r) for t, r in out]
    result = admission(lines)
    assert result["admitted"] and result["nonuniform_optimization_batches"] == 1


def test_lost_tracking_gives_no_pose_and_no_reconstruction():
    n = make()
    out = n.declaration(1)
    for i in range(6):
        out += feed(n, i, track=0 if i in (2, 3) else 80)
    out += n.on_history({"event": "keyframe", "keyframe": kf(0, 0)}, 21_700_000_000)
    out += n.on_history(
        {
            "event": "optimized",
            "revision": 1,
            "cur_index": 0,
            "first_looped_index": 0,
            "keyframes": [kf(0, 0, x_shift=0.2)],
        },
        21_700_000_000,
    )
    models = validate(out)
    states = [m.tracking for m in models if type(m).__name__ == "SessionEvent"]
    assert states == ["tracking", "lost", "tracking"]
    sampled = {m.capture_pose.capture_sequence for m in models if type(m).__name__ == "PoseSample"}
    assert sampled == {0, 1, 4, 5}
    batch = models[-1]
    assert {c.capture_sequence for c in batch.corrected} == {0, 1, 4, 5}
    assert n.stats["frames_lost"] == 2


def test_new_sequence_is_a_reset_and_merge_reconnects():
    n = make()
    out = n.declaration(1) + feed(n, 0) + feed(n, 1)
    first = n.current.id
    out += n.on_history(
        {"event": "new_sequence", "sequence": 2, "reason": "image_discontinuity"}, 21_200_000_000
    )
    out += feed(n, 2)
    out += n.on_history(
        {"event": "sequence_merged", "sequence": 2, "into": 1, "cur_index": 30, "old_index": 3},
        21_300_000_000,
    )
    models = validate(out)
    events = [m for m in models if type(m).__name__ == "SessionEvent"]
    reset, merge = events[-2], events[-1]
    assert reset.kind == "reset" and str(reset.previous_session_id) == first
    assert "image_discontinuity" in reset.native_reason
    assert merge.kind == "merge" and merge.session == reset.session
    assert str(merge.previous_session_id) == first
    last_sample = [m for m in models if type(m).__name__ == "PoseSample"][-1]
    assert last_sample.capture_pose.map_session_id == reset.session.map_session_id
    assert last_sample.capture_pose.capture_sequence == 0  # new session, new sequences


def test_odometry_only_declares_no_history_and_fails_admission():
    n = make(loop=False)
    out = n.declaration(1)
    for i in range(4):
        out += feed(n, i)
    models = validate(out)
    assert models[0].capabilities.historical_corrections == "unavailable"
    assert models[0].correction_batches == "none"
    assert not any(type(m).__name__ == "PoseRevisionBatch" for m in models)
    result = admission([rec.envelope(t, r) for t, r in out])
    assert not result["admitted"] and "odometry_only" in result["reasons"][0]


def test_measurements_are_periodic_and_valid():
    n = make()
    out = n.declaration(1)
    for i in range(25):
        out += feed(n, i)
    models = validate(out)
    measured = [m for m in models if type(m).__name__ == "EstimatorMeasurement"]
    assert len(measured) == 2
    assert measured[0].processing_ms == 12.5
    assert math.isclose(measured[0].capture_to_pose_ms, LATENCY_NS / 1e6)
    json.dumps([r for _, r in out])


def test_vins_config_from_the_rig_calibration():
    from pathlib import Path

    root = Path(__file__).resolve().parents[5]
    cal = json.loads((root / "simulation/models/x500_stereo/calibration.json").read_text())
    files = vins_config.render(cal, "/tmp/run")
    vins = files["vins.yaml"]
    assert 'image0_topic: "/uav_1/stereo/left/image_raw"' in vins
    assert "estimate_extrinsic: 0" in vins and "g_norm: 9.8" in vins
    assert "fx: 320.0" in files["cam0.yaml"] and "k1: 0.0" in files["cam0.yaml"]
    # IMU (FLU) → left optical: optical z = IMU x, so column 3 of R is (1, 0, 0).
    data = vins.split("body_T_cam0")[1].split("data: [")[1].split("]")[0]
    m = [float(v) for v in data.split(",")]
    assert [round(m[2]), round(m[6]), round(m[10])] == [1, 0, 0]
    assert math.isclose(m[7], 0.125)  # left camera 12.5 cm to the left
    assert vins_config.config_sha256(cal) == vins_config.config_sha256(cal)
    camera = vins_config.body_to_camera(cal)
    assert math.isclose(camera.t[1], 0.125)
