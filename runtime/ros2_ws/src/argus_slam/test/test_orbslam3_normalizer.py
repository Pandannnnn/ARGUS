"""ORB-SLAM3 adapter core (#91): the native history stream → common records.

Controlled fixtures with synthetic native lines. They verify the deterministic mapping; what
ORB-SLAM3 actually does on recorded/live inputs is in docs/evidence/m2-slm01.md.
"""

import json
import math

from argus_slam.common import records as rec
from argus_slam.common.admission import admission
from argus_slam.common.geometry import Pose, pose_error, q_from_yaw
from argus_slam.orbslam3.normalizer import RULE, rebase_transform
from orb_fixtures import FRAME_NS, S0, S1, T0, Stream, make, rotation_rowmajor, walk
from slam_fixtures import validate


def types(out) -> list[str]:
    return [t for t, _ in out]


def of(out, record_type: str) -> list[dict]:
    return [r for t, r in out if t == record_type]


def start(n, s: Stream) -> list:
    out = n.on_line(s.native("map_created"))
    out += n.on_line(s.session("start", S0, 0, 1))
    return out


def test_declaration_session_start_tracking_and_pose_samples():
    n, s = make(), Stream()
    out = start(n, s)
    out += n.on_line(s.status(0, S0, "UNKNOWN", "NOT_INITIALIZED"))
    out += n.on_line(s.pose(0, S0, 0, None, state="NOT_INITIALIZED"))
    out += n.on_line(s.status(1, S0, "NOT_INITIALIZED", "OK"))
    for i in range(1, 4):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    out += n.on_line(s.status(4, S0, "OK", "RECENTLY_LOST"))
    out += n.on_line(s.pose(4, S0, 0, walk(4), state="RECENTLY_LOST"))
    out += n.on_line(s.status(5, S0, "RECENTLY_LOST", "LOST"))
    out += n.on_line(s.pose(5, S0, 0, None, state="LOST"))
    validate(out)
    decl = of(out, rec.ESTIMATOR_DECLARATION)[0]
    assert decl["capabilities"] == {
        "historical_corrections": "native",
        "keyframes": "native",
        "loop_closure": "native",
        "covariance": "unavailable",
    }
    samples = of(out, rec.POSE_SAMPLE)
    assert [x["capture_pose"]["capture_sequence"] for x in samples] == [1, 2, 3, 4]
    assert [x["tracking"] for x in samples] == ["tracking"] * 3 + ["degraded"]
    assert samples[0]["pose"]["parent_frame"] == "uav_1/orbslam3_a/map_s0_b0"
    assert samples[0]["pose"]["child_frame"] == "uav_1/left_camera_optical"
    assert (
        samples[0]["availability_time_ns"] - samples[0]["capture_pose"]["capture_time_ns"]
        == 20_000_000
    )
    assert all(x["covariance"] == "unavailable" for x in samples)
    tracking = [e["tracking"] for e in of(out, rec.SESSION_EVENT)]
    assert tracking == ["initializing", "tracking", "degraded", "lost"]
    assert n.stats["frames_received"] == 6 and n.stats["frames_without_pose"] == 2


def test_rebase_is_exact_and_moves_no_capture():
    n, s = make(), Stream()
    inits = []
    n.on_initialized = lambda t, sid: inits.append((t, sid))
    out = start(n, s)
    for i in range(3):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    yaw = math.radians(131.4)
    new_from_old = Pose.of((0.3, -0.2, 0.1), q_from_yaw(yaw))
    rot = s.native(
        "scaled_rotation",
        rotation=rotation_rowmajor(yaw),
        translation=list(new_from_old.t),
        scale=1.0,
    )
    out += n.on_line(rot)
    out += n.on_line(
        s.session("rebase", S0, 0, rot["seq"], basis_from=0, basis_to=1, sim=T0 + 3 * FRAME_NS)
    )
    for i in range(3, 5):
        out += n.on_line(s.pose(i, S0, 0, new_from_old.compose(walk(i)), basis=1))
    # The first history after the rotation: every capture in basis 1, geometry unchanged.
    out += n.on_line(
        s.batch(
            S0,
            0,
            1,
            [(i, new_from_old.compose(walk(i)), i, 0) for i in range(5)],
            T0 + 6 * FRAME_NS,
            [[rot["seq"], "scaled_rotation", -1]],
            basis=1,
        )
    )
    validate(out)
    rb = [e for e in of(out, rec.SESSION_EVENT) if e["kind"] == "rebase"][0]
    assert rb["rebase"]["parent_frame"].endswith("map_s0_b0")
    assert rb["rebase"]["child_frame"].endswith("map_s0_b1")
    old_from_new = rec.pose_of(rb["rebase"])
    dt, dr = pose_error(old_from_new, new_from_old.inverse())
    assert dt < 1e-9 and dr < 1e-6
    assert of(out, rec.POSE_SAMPLE)[-1]["pose"]["parent_frame"].endswith("map_s0_b1")
    batch = of(out, rec.POSE_REVISION_BATCH)[0]
    assert batch["kind"] == "complete" and batch["cause"] == "other"
    result = admission([rec.envelope(t, r) for t, r in out])
    assert result["batch_summary"][0]["moved_historical"] == 0  # a rebase is not a correction
    assert inits == [(T0 + 3 * FRAME_NS, S0)]


def test_rebase_transform_inverts_the_native_new_from_old():
    pose, scale = rebase_transform(
        {"rotation": rotation_rowmajor(0.5), "translation": [1.0, 2.0, 3.0], "scale": 1.0}
    )
    assert scale == 1.0
    dt, dr = pose_error(pose.inverse(), Pose.of((1.0, 2.0, 3.0), q_from_yaw(0.5)))
    assert dt < 1e-9 and dr < 1e-9


def test_local_ba_is_incremental_and_optimizations_are_complete():
    n, s = make(), Stream()
    out = start(n, s)
    for i in range(6):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    ba = s.native("local_ba", kf_id=2)
    out += n.on_line(ba)
    caps = [(i, walk(i), 0 if i < 3 else 3, 0 if i in (0, 3) else 1) for i in range(6)]
    out += n.on_line(s.batch(S0, 0, 1, caps, T0 + 7 * FRAME_NS, [[ba["seq"], "local_ba", 2]]))
    # Local BA: captures 4 and 5 move 5 mm, the rest 0.2 mm (below the 1 mm bound).
    ba2 = s.native("local_ba", kf_id=3)
    out += n.on_line(ba2)
    caps2 = [
        (i, walk(i, dx=0.005 if i >= 4 else 0.0002), c[2], c[3])
        for i, c in zip(range(6), caps, strict=True)
    ]
    out += n.on_line(s.batch(S0, 0, 2, caps2, T0 + 8 * FRAME_NS, [[ba2["seq"], "local_ba", 3]]))
    # The full inertial BA: a nonuniform correction of every capture.
    viba = s.native("inertial_ba2")
    out += n.on_line(viba)
    caps3 = [(i, walk(i, dx=0.1 * i), c[2], c[3]) for i, c in zip(range(6), caps, strict=True)]
    out += n.on_line(
        s.batch(S0, 0, 3, caps3, T0 + 9 * FRAME_NS, [[viba["seq"], "inertial_ba2", -1]])
    )
    validate(out)
    b1, b2, b3 = of(out, rec.POSE_REVISION_BATCH)
    assert (b1["kind"], b1["revision"], b1["predecessor_revision"]) == ("complete", 1, None)
    assert (b2["kind"], b2["revision"], b2["predecessor_revision"]) == ("incremental", 2, 1)
    assert [c["capture_sequence"] for c in b2["corrected"]] == [4, 5]
    assert b2["cause"] == "other" and "local_ba" in b2["cause_detail"]
    assert b3["kind"] == "complete" and b3["cause"] == "global_optimization"
    assert len(b3["corrected"]) == 6
    origins = {c["capture_sequence"]: c for c in b1["corrected"]}
    assert origins[0]["origin"] == "native" and origins[3]["origin"] == "native"
    assert origins[4]["origin"] == "reconstructed"
    assert origins[4]["anchor_sequence"] == 3 and origins[4]["reconstruction_rule"] == RULE
    result = admission([rec.envelope(t, r) for t, r in out])
    assert result["admitted"], result
    assert result["nonuniform_optimization_batches"] == 1


def test_loop_and_merge_causes():
    n, s = make(), Stream()
    out = start(n, s)
    out += n.on_line(s.pose(0, S0, 0, walk(0)))
    out += n.on_line(s.batch(S0, 0, 1, [(0, walk(0), 0, 0)], T0 + FRAME_NS, []))
    loop = s.native("loop_sim3_correction", kf_id=0)
    out += n.on_line(loop)
    out += n.on_line(
        s.batch(
            S0,
            0,
            2,
            [(0, walk(0, dx=0.3), 0, 0)],
            T0 + 2 * FRAME_NS,
            [[loop["seq"], "loop_sim3_correction", 0]],
        )
    )
    batches = of(out, rec.POSE_REVISION_BATCH)
    assert batches[-1]["cause"] == "loop_closure" and batches[-1]["kind"] == "complete"
    assert n.stats["loop_events"] == 1
    out += n.on_line(s.native("map_created", map_id=1))
    out += n.on_line(s.session("new_map", S1, 1, 99, previous=S0, native_map_id=1))
    out += n.on_line(s.native("map_merge", map_id=1, other_map_id=0))
    out += n.on_line(
        s.line(
            type="session_event",
            kind="merge",
            session=S1,
            session_index=1,
            previous=S0,
            other_map_id=0,
            trigger_seq=100,
            wall_ns=0,
        )
    )
    validate(out)
    merge = [e for e in of(out, rec.SESSION_EVENT) if e["kind"] == "merge"][0]
    assert merge["session"]["map_session_id"] == S1 and merge["previous_session_id"] == S0


def test_reset_starts_a_disconnected_session():
    n, s = make(), Stream()
    out = start(n, s)
    for i in range(3):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    out += n.on_line(
        s.batch(
            S0, 0, 1, [(i, walk(i), 0, 0 if i == 0 else 1) for i in range(3)], T0 + 4 * FRAME_NS, []
        )
    )
    out += n.on_line(s.status(3, S0, "OK", "LOST"))
    out += n.on_line(s.pose(3, S0, 0, None, state="LOST"))
    cleared = s.native("map_cleared")
    out += n.on_line(cleared)
    out += n.on_line(s.session("reset", S1, 1, cleared["seq"], previous=S0, sim=T0 + 4 * FRAME_NS))
    out += n.on_line(s.status(5, S1, "LOST", "OK"))
    for i in range(5, 8):
        out += n.on_line(s.pose(i, S1, 1, walk(i - 5)))
    out += n.on_line(
        s.batch(
            S1,
            1,
            1,
            [(i, walk(i - 5), 5, 0 if i == 5 else 1) for i in range(5, 8)],
            T0 + 9 * FRAME_NS,
            [],
        )
    )
    validate(out)
    reset = [e for e in of(out, rec.SESSION_EVENT) if e["kind"] == "reset"][0]
    assert reset["session"]["map_session_id"] == S1 and reset["previous_session_id"] == S0
    assert "map_cleared" in reset["native_reason"] and reset["tracking"] in ("lost", "initializing")
    new = of(out, rec.POSE_REVISION_BATCH)[-1]
    assert new["session"]["map_session_id"] == S1 and new["kind"] == "complete"
    assert {c["capture_sequence"] for c in new["corrected"]} == {5, 6, 7}
    assert all(c["pose"]["parent_frame"].endswith("map_s1_b0") for c in new["corrected"])
    assert n.stats["resets"] == 1


def test_a_capture_that_loses_its_anchor_makes_the_batch_complete():
    n, s = make(), Stream()
    out = start(n, s)
    for i in range(3):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    out += n.on_line(
        s.batch(
            S0, 0, 1, [(i, walk(i), 0, 0 if i == 0 else 1) for i in range(3)], T0 + 4 * FRAME_NS, []
        )
    )
    ba = s.native("local_ba")
    out += n.on_line(ba)
    out += n.on_line(
        s.batch(
            S0,
            0,
            2,
            [(i, walk(i), 0, 0 if i == 0 else 1) for i in range(2)],
            T0 + 5 * FRAME_NS,
            [[ba["seq"], "local_ba", 0]],
            unresolved=[[2, "anchor_lost"]],
        )
    )
    validate(out)
    last = of(out, rec.POSE_REVISION_BATCH)[-1]
    assert last["kind"] == "complete" and {c["capture_sequence"] for c in last["corrected"]} == {
        0,
        1,
    }
    assert n.stats["unresolved_anchor_lost"] == 1


def test_non_rigid_rotation_is_not_a_rebase():
    n, s = make(), Stream()
    out = start(n, s)
    out += n.on_line(s.pose(0, S0, 0, walk(0)))
    out += n.on_line(s.batch(S0, 0, 1, [(0, walk(0), 0, 0)], T0 + FRAME_NS, []))
    rot = s.native(
        "scaled_rotation", rotation=rotation_rowmajor(0.1), translation=[0, 0, 0], scale=1.5
    )
    out += n.on_line(rot)
    out += n.on_line(s.session("rebase", S0, 0, rot["seq"], basis_from=0, basis_to=1))
    ba = s.native("local_ba")
    out += n.on_line(ba)
    out += n.on_line(
        s.batch(
            S0, 0, 2, [(0, walk(0), 0, 0)], T0 + 2 * FRAME_NS, [[ba["seq"], "local_ba", 0]], basis=1
        )
    )
    validate(out)
    assert not [e for e in of(out, rec.SESSION_EVENT) if e["kind"] == "rebase"]
    assert of(out, rec.POSE_REVISION_BATCH)[-1]["kind"] == "complete"
    assert n.stats["non_rigid_rebases"] == 1


def test_drops_gaps_and_measurements():
    n, s = make(), Stream()
    out = start(n, s)
    for i in range(50):
        if i % 10 == 9:
            out += n.on_line(
                s.line(
                    type="pose",
                    seq=i,
                    stamp_ns=T0 + i * FRAME_NS,
                    dropped=True,
                    has_pose=False,
                    avail_wall_ns=0,
                    avail_sim_ns=T0 + i * FRAME_NS,
                )
            )
        else:
            out += n.on_line(s.pose(i, S0, 0, walk(i)))
        if i == 20:
            next(s.n)  # one native line lost on the transport
        if i % 20 == 0:
            out += n.on_line(s.line(type="resources", cpu_pct=95.0, rss_mb=700.0, imu_late=0))
    validate(out)
    measures = of(out, rec.ESTIMATOR_MEASUREMENT)
    assert measures and measures[-1]["dropped_inputs"] == 4
    assert measures[-1]["processing_ms"] == 8.0 and measures[-1]["rss_mb"] == 700.0
    assert n.stats["frames_dropped"] == 5 and n.stats["native_gaps"] == 1


def test_memory_stays_within_the_bound_of_the_native_history():
    """Many small local-BA moves: the memory never drifts from native by more than 1 mm."""

    n, s = make(), Stream()
    out = start(n, s)
    for i in range(5):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    state = {i: walk(i) for i in range(5)}
    for k in range(1, 30):
        ba = s.native("local_ba")
        out += n.on_line(ba)
        native = {i: walk(i, dx=0.0004 * k) for i in range(5)}  # 0.4 mm per step
        out += n.on_line(
            s.batch(
                S0,
                0,
                k,
                [(i, native[i], 0, 1 if i else 0) for i in range(5)],
                T0 + (6 + k) * FRAME_NS,
                [[ba["seq"], "local_ba", 0]],
            )
        )
    for t, r in out:
        if t == rec.POSE_REVISION_BATCH:
            for c in r["corrected"]:
                state[c["capture_sequence"]] = rec.pose_of(c["pose"])
    validate(out)
    assert max(pose_error(state[i], native[i])[0] for i in range(5)) <= 0.001
    json.dumps(n.stats)


def test_a_stream_that_stops_without_the_node_end_is_reported_unavailable():
    n, s = make(), Stream()
    out = start(n, s)
    out += n.on_line(s.status(0, S0, "UNKNOWN", "OK"))
    out += n.on_line(s.pose(0, S0, 0, walk(0)))
    lost = n.stream_lost("node stopped")
    validate(out + lost)
    assert [e["tracking"] for e in of(lost, rec.SESSION_EVENT)] == ["unavailable"]
    ended = make()
    t = Stream()
    start(ended, t)
    ended.on_line(t.line(type="probe_end"))
    assert ended.stream_lost("node stopped") == []


def test_input_gaps_reported_by_the_node_are_lost_then_same_map_or_new_session():
    """#151: the node's guard reports LOST with a reason; then recovery or a new session."""

    n, s = make(), Stream()
    out = start(n, s)
    out += n.on_line(s.status(0, S0, "UNKNOWN", "OK"))
    for i in range(3):
        out += n.on_line(s.pose(i, S0, 0, walk(i)))
    # A short gap: LOST while the input is missing, the same map afterwards.
    gap = s.status(3, S0, "OK", "LOST") | {"reason": "input gap: no stereo pair for 0.6 s (wall)"}
    out += n.on_line(gap)
    out += n.on_line(s.line(type="input_gap", seq=3, action="same_map", imu_gap_s=0.4))
    out += n.on_line(s.status(3, S0, "LOST", "OK"))
    out += n.on_line(s.pose(3, S0, 0, walk(3)))
    # A long gap: frames withheld, LOST, then a new map and a new session.
    withheld = s.line(type="pose", seq=4, stamp_ns=T0 + 4 * FRAME_NS, dropped=True)
    out += n.on_line(withheld | {"has_pose": False, "withheld": "imu_gap_open"})
    out += n.on_line(s.status(5, S0, "OK", "LOST") | {"reason": "input gap: IMU missing"})
    created = s.native("map_created", map_id=1)
    out += n.on_line(created)
    out += n.on_line(
        s.session("new_map", S1, 1, created["seq"], previous=S0, native_map_id=1, sim=T0)
    )
    out += n.on_line(s.line(type="input_gap", seq=5, action="new_map", imu_gap_s=5.0))
    out += n.on_line(s.status(5, S1, "LOST", "NOT_INITIALIZED"))
    out += n.on_line(s.pose(5, S1, 1, None, state="NOT_INITIALIZED"))
    validate(out)
    events = of(out, rec.SESSION_EVENT)
    lost = [e for e in events if e["tracking"] == "lost" and e["kind"] == "status"]
    assert [e["native_reason"] for e in lost] == [
        "ARGUS node: input gap: no stereo pair for 0.6 s (wall)",
        "ARGUS node: input gap: IMU missing",
    ]
    assert [e["tracking"] for e in events if e["kind"] == "status"][-3:] == [
        "tracking",
        "lost",
        "initializing",
    ]
    reset = [e for e in events if e["kind"] == "reset"]
    assert len(reset) == 1 and reset[0]["previous_session_id"] == S0
    assert reset[0]["tracking"] == "lost"
    assert n.stats["input_gaps"] == {"same_map": 1, "new_map": 1}
    assert n.stats["frames_dropped"] == 1
