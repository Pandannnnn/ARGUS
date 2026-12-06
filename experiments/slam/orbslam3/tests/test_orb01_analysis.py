"""M3-ORB01 (#90): the history analysis on a small synthetic probe run (no ORB-SLAM3 needed).

The synthetic run has one rotation-only rebase, a genuine nonuniform correction of already
published captures, a culled anchor reconstructed through its parent and a reset into a new
session. Real estimator evidence is in docs/evidence/m3-orb01.md, not here.
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from argus_orb01 import analysis
from argus_orb01 import geometry as g

ROOT = Path(__file__).resolve().parents[4]
CAL = ROOT / "simulation/models/x500_stereo/calibration.json"
S0 = "0b6f3c9e-1d2a-4c5b-8e7f-0123456789ab"
S1 = "1c7f4d0f-2e3b-4d6c-9f80-123456789abc"
ROT_Z90 = [0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]  # row-major, new world from old


def pose(x: float, y: float = 0.0, z: float = 0.0) -> list[float]:
    return [x, y, z, 0.0, 0.0, 0.0, 1.0]


def rotated(p: list[float]) -> list[float]:
    m = g.rebase(g.se3(p), ROT_Z90, [0, 0, 0], 1.0)
    return [*m[:3, 3].tolist(), *g.rot_to_quat(m[:3, :3])]


def write(run: Path, name: str, rows: list[dict]) -> None:
    (run / name).write_text("".join(json.dumps(r) + "\n" for r in rows))


def make_run(tmp_path: Path) -> Path:
    run = tmp_path / "synthetic-1"
    run.mkdir()
    wall = 1_800_000_000_000_000_000
    events = [
        {"type": "probe_start", "wall_ns": wall, "init_ms": 3000.0},
        {
            "type": "native_event",
            "seq": 1,
            "kind": "map_created",
            "map_id": 0,
            "other_map_id": -1,
            "kf_id": -1,
            "parent_kf_id": -1,
            "steady_ns": 1,
            "ingest_wall_ns": wall,
        },
        {
            "type": "session_event",
            "kind": "start",
            "session": S0,
            "session_index": 0,
            "previous": None,
            "native_map_id": 0,
            "trigger_seq": 1,
            "wall_ns": wall,
            "avail_sim_ns": 0,
        },
        {
            "type": "status",
            "seq": 0,
            "stamp_ns": 1_000_000_000,
            "from": "UNKNOWN",
            "to": "OK",
            "session": S0,
            "wall_ns": wall + 1,
        },
        {
            "type": "native_event",
            "seq": 5,
            "kind": "scaled_rotation",
            "map_id": 0,
            "other_map_id": -1,
            "kf_id": -1,
            "parent_kf_id": -1,
            "steady_ns": 5,
            "ingest_wall_ns": wall + 5,
            "rotation": ROT_Z90,
            "translation": [0, 0, 0],
            "scale": 1.0,
        },
        {
            "type": "session_event",
            "kind": "rebase",
            "session": S0,
            "session_index": 0,
            "basis_from": 0,
            "basis_to": 1,
            "trigger_seq": 5,
            "scale": 1.0,
            "wall_ns": wall + 5,
            "avail_sim_ns": 2_100_000_000,
        },
        {
            "type": "native_event",
            "seq": 6,
            "kind": "inertial_ba1",
            "map_id": 0,
            "other_map_id": -1,
            "kf_id": 2,
            "parent_kf_id": -1,
            "steady_ns": 6,
            "ingest_wall_ns": wall + 6,
        },
        {
            "type": "native_event",
            "seq": 7,
            "kind": "kf_culled",
            "map_id": 0,
            "other_map_id": -1,
            "kf_id": 1,
            "parent_kf_id": 0,
            "steady_ns": 7,
            "ingest_wall_ns": wall + 7,
        },
        {
            "type": "native_event",
            "seq": 9,
            "kind": "map_cleared",
            "map_id": 0,
            "other_map_id": -1,
            "kf_id": -1,
            "parent_kf_id": -1,
            "steady_ns": 9,
            "ingest_wall_ns": wall + 9,
        },
        {
            "type": "session_event",
            "kind": "reset",
            "session": S1,
            "session_index": 1,
            "previous": S0,
            "native_map_id": 0,
            "trigger_seq": 9,
            "wall_ns": wall + 9,
            "avail_sim_ns": 4_000_000_000,
        },
        {
            "type": "probe_reset_request",
            "kind": "active_map",
            "seq": 4,
            "stamp_ns": 4_000_000_000,
            "wall_ns": wall + 9,
        },
        {
            "type": "status",
            "seq": 4,
            "stamp_ns": 4_000_000_000,
            "from": "OK",
            "to": "NOT_INITIALIZED",
            "session": S1,
            "wall_ns": wall + 10,
        },
        {"type": "probe_end", "wall_ns": wall + 20, "shutdown_ms": 1.0, "dropped_pairs": 0},
    ]
    poses = []
    for seq, (x, basis, ref) in enumerate([(0.0, 0, 0), (1.0, 0, 1), (2.0, 1, 1), (3.0, 1, 2)]):
        p = pose(x)
        poses.append(
            {
                "type": "pose",
                "seq": seq,
                "stamp_ns": (seq + 1) * 1_000_000_000,
                "frame_id": seq,
                "state": "OK",
                "has_pose": True,
                "session": S0,
                "session_index": 0,
                "basis": basis,
                "event_seq": 4 if basis == 0 else 6,
                "pose_revision": 0,
                "ref_kf": ref,
                "ref_kf_frame": ref,
                "T_map_cam": rotated(p) if basis else p,
                "avail_wall_ns": wall + seq,
                "avail_steady_ns": seq,
                "avail_sim_ns": (seq + 1) * 1_000_000_000 + 10_000_000,
                "track_ms": 5.0,
                "features": 400,
                "tracked_points": 200,
                "imu_n": 10,
            }
        )
    poses.append(
        {
            "type": "pose",
            "seq": 4,
            "stamp_ns": 5_000_000_000,
            "frame_id": 4,
            "state": "NOT_INITIALIZED",
            "has_pose": False,
            "session": S1,
            "session_index": 1,
            "basis": 0,
            "event_seq": 9,
            "pose_revision": 0,
            "avail_wall_ns": wall + 10,
            "avail_steady_ns": 10,
            "avail_sim_ns": 5_000_000_000,
            "track_ms": 3.0,
            "features": 0,
            "tracked_points": 0,
        }
    )
    snap = {
        "locked": True,
        "lock_wait_ms": 0.1,
        "read_ms": 1.0,
        "pose_writes_before": 10,
        "pose_writes_after": 10,
    }
    batch1 = {  # all in basis 1; capture 0 corrected by 0.5 m (nonuniform), 1 is a culled KF
        "type": "batch",
        "session": S0,
        "session_index": 0,
        "revision": 1,
        "cut_seq": 7,
        "basis": 1,
        "native_map_id": 0,
        "final": False,
        "post_shutdown": False,
        "avail_wall_ns": wall + 8,
        "avail_steady_ns": 8,
        "avail_sim_ns": 4_500_000_000,
        "snapshot": snap,
        "map": {
            "change_idx": 3,
            "big_change_idx": 1,
            "imu_initialized": True,
            "inertial_ba1": True,
            "inertial_ba2": False,
            "keyframes": 2,
        },
        "cause_events": [[6, "inertial_ba1", 2], [7, "kf_culled", 1]],
        "counts": {},
        "anchors": [[0, 0, 0, *rotated(pose(0.5))], [2, 3, 3, *rotated(pose(3.0))]],
        "captures": [
            [0, 1_000_000_000, 0, 0, 0, *rotated(pose(0.5))],
            [1, 2_000_000_000, 0, 0, 1, *rotated(pose(1.0))],
            [2, 3_000_000_000, 0, 0, 1, *rotated(pose(2.0))],
            [3, 4_000_000_000, 2, 3, 0, *rotated(pose(3.0))],
        ],
        "culled": [[1, 1, 0]],
        "unresolved": [],
    }
    batch2 = {
        **batch1,
        "session": S1,
        "session_index": 1,
        "revision": 1,
        "cut_seq": 9,
        "basis": 0,
        "cause_events": [],
        "anchors": [],
        "captures": [],
        "culled": [],
        "unresolved": [[4, "no_pose"]],
        "avail_wall_ns": wall + 11,
    }
    write(run, "events.jsonl", events)
    write(run, "poses.jsonl", poses)
    write(run, "batches.jsonl", [batch1, batch2])
    write(
        run,
        "snapshots.jsonl",
        [
            {"type": "snapshot", "session": S0, "cut_seq": 7, "coherent": True, **snap},
            {"type": "snapshot", "session": S1, "cut_seq": 9, "coherent": True, **snap},
        ],
    )
    write(
        run,
        "resources.jsonl",
        [
            {
                "type": "resources",
                "cpu_pct": 90.0,
                "rss_mb": 700.0,
                "hwm_mb": 710.0,
                "threads": 20,
                "processed": 5,
                "imu_late": 0,
            },
        ],
    )
    return run


def test_rebase_is_exact_and_only_genuine_corrections_count(tmp_path):
    r = analysis.analyze(make_run(tmp_path), CAL)
    b = r["corrections"]["per_batch"][0]
    # Captures 1-3 only changed basis (rotated exactly); capture 0 moved by 0.5 m.
    assert b["published_changed"] == 1
    assert b["published_max_change_m"] == pytest.approx(0.5)
    h = r["corrections"]["headline"]
    assert (
        h["capture_sequence"] == 0 and h["major"] and h["causes"] == ["inertial_ba1", "kf_culled"]
    )
    assert h["corrected"]["available_sim_s"] == pytest.approx(4.5)
    assert r["rebases"][0]["rotation_deg"] == pytest.approx(90.0)
    assert r["rebases"][0]["geometry_preserving"]


def test_reset_starts_an_unconnected_session(tmp_path):
    (reset,) = analysis.analyze(make_run(tmp_path), CAL)["resets"]
    assert reset["reason"] == "reset" and reset["native_trigger"] == "map_cleared"
    assert reset["previous_session_index"] == 0 and reset["induced_by_probe"]
    assert reset["previous_captures_in_new_session_batches"] == 0
    assert reset["native_map_id"] == reset["previous_native_map_id"] == 0  # native ID reused


def test_culled_anchor_is_reconstructed_or_unresolved_and_records_validate(tmp_path):
    r = analysis.analyze(make_run(tmp_path), CAL)
    s0 = r["culling"]["sessions"][0]
    assert s0["captures_reconstructed_through_culled_ancestry"] == 2
    assert s0["culled_anchor_own_captures"] == 1
    for policy in ("ancestry", "unresolve"):
        c = r["contract"][policy]
        assert c["errors"] == [], c["errors"]
        assert not any(k.endswith("_rejected") for k in c["counts"]), c["counts"]
        assert c["counts"]["PoseSample"] == 4
        assert c["counts"]["SessionEvent.rebase"] == 1
        assert c["counts"]["SessionEvent.reset"] == 1
    assert r["verdict"]["contract_records_valid"]


def test_snapshot_checks(tmp_path):
    s = analysis.analyze(make_run(tmp_path), CAL)["snapshots"]
    assert s["revisions_consecutive_and_cuts_monotonic"]
    assert s["captures_missing_from_complete_batches"] == 0
    assert s["rejected_pose_written_during_read"] == 0


def test_rigid_fit_separates_rebase_from_nonuniform_change():
    rng = np.random.default_rng(1)
    pts = rng.normal(size=(20, 3))
    rot = g.quat_to_rot(0, 0, math.sin(0.3), math.cos(0.3))
    _, rms = g.rigid_fit(pts, pts @ rot.T + [1, 2, 3])
    assert rms < 1e-9
    bent = pts @ rot.T
    bent[0] += [0.5, 0, 0]
    assert g.rigid_fit(pts, bent)[1] > 0.05
