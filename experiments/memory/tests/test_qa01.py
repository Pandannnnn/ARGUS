"""M2-QA01 (#101): controlled checks of the live run's glue and the reproduction tools.

The stage folders are #92's controlled fixtures (``memory_support.StageRuns``: the real detector,
depth and SLAM record formats with hand-chosen geometry), ingested by #92's real ingest into a
scratch store. They are not model, simulator or flight evidence; the live run and its replay
are (docs/evidence/m2-qa01.md).
"""

import importlib.util
import json
import math
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/backend/tests"))
sys.path.insert(0, str(ROOT / "experiments/replay/tests"))
SPEC = importlib.util.spec_from_file_location("qa01", ROOT / "experiments/memory/qa01.py")
qa01 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qa01)

from argus_replay import checks, record  # noqa: E402
from memory_support import DOWN, StageRuns, aligned  # noqa: E402

S = 1_000_000_000


# ---------------------------------------------------------------- live glue


def proposal(pattern="lawnmower", altitude=12.0, heights=None, origin="agent", zone="flood-dev-a"):
    heights = heights or [altitude] * 26
    return {
        "mission_id": "m-1",
        "origin": origin,
        "status": "pending_review",
        "revisions": [
            {
                "revision": 1,
                "authorization_hash": "sha256:auth",
                "route_hash": "sha256:route",
                "envelope": {"zone": {"zone_id": zone, "frame_id": "mission_enu"}, "survey": None},
                "route": {
                    "pattern": pattern,
                    "generator_version": f"{pattern}/1",
                    "altitude_m": altitude,
                    "length_m": 118.6,
                    "estimated_duration_sim_s": 83.2,
                    "waypoints": [
                        {"position": {"east_m": 0.0, "north_m": 0.0, "up_m": h}} for h in heights
                    ],
                },
            }
        ],
    }


def test_the_review_accepts_only_openclaws_lawnmower_over_flood_dev_a_at_12_m():
    ok = qa01.route_check(proposal(), "lawnmower", 12.0, "flood-dev-a")
    assert ok["ok"] and ok["revision"] == 1 and ok["authorization_hash"] == "sha256:auth"
    assert ok["waypoints"] == 26 and ok["route_hash"] == "sha256:route"
    assert ok["zone_id"] == "flood-dev-a"
    other_zone = qa01.route_check(proposal(zone="demo-zone-a"), "lawnmower", 12.0, "flood-dev-a")
    assert other_zone["problems"] == ["zone demo-zone-a, expected flood-dev-a"]
    assert not qa01.route_check(proposal(altitude=8.0), "lawnmower", 12.0, "flood-dev-a")["ok"]
    assert not qa01.route_check(
        proposal(pattern="perimeter_sweep"), "lawnmower", 12.0, "flood-dev-a"
    )["ok"]
    assert not qa01.route_check(proposal(heights=[12.0, 8.0]), "lawnmower", 12.0)["ok"]
    other = qa01.route_check(proposal(zone="demo-zone-a"), "lawnmower", 12.0, "flood-dev-a")
    assert other["problems"] == ["zone demo-zone-a, expected flood-dev-a"]
    manual = qa01.route_check(proposal(origin="manual"), "lawnmower", 12.0, "flood-dev-a")
    assert manual["problems"] == ["origin manual, not an OpenClaw proposal"]


def test_the_timeline_feeds_the_raw_recorders_landing_and_stop_checks(tmp_path):
    """The sampler writes executor_scenario.py's format, which the recorder (#89) reads."""

    t0 = time.time()
    uav = {"position": None, "speed_m_s": 0.0, "fresh": True, "flight_mode": "OFFBOARD"}
    states = [(False, True, None), (True, False, "started"), (False, True, "completed")]
    rows = [
        qa01.timeline_record(
            uav | {"armed": armed, "landed": landed},
            {"state": state, "claim_count": 1} if state else None,
            t0 + i,
        )
        for i, (armed, landed, state) in enumerate(states)
    ]
    path = tmp_path / "timeline.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    samples = record.Timeline(path).poll()
    assert record.landed_after_flight(samples, int(t0 * S)) == pytest.approx(t0 + 2)
    stop = checks.stop_check(samples, int(t0 * S), int((t0 + 2.5) * S), "dispatched", 1.0)
    assert stop["passed"] and stop["last_sample"]["terminal_landed_disarmed"]


def test_synchronized_needs_everything_acknowledged_and_every_stage_ended():
    ended = {k: {"ended": True} for k in qa01.STAGES}
    stream = {"entries": {"applied": 10}, "stages": ended}
    assert qa01.synchronized([stream], 10, 10)
    assert not qa01.synchronized([stream], 11, 10)
    assert not qa01.synchronized([stream | {"entries": {"received": 1}}], 10, 10)
    assert not qa01.synchronized([stream | {"stages": ended | {"depth": {"ended": False}}}], 10, 10)
    assert not qa01.synchronized([], 0, 0)


def test_without_slam_synchronized_needs_no_slam_stage_nor_the_px4_samples(tmp_path):
    """#190: a no-SLAM journal has no SLAM stage, and the executor keeps journaling its PX4
    local position after everything else is acknowledged."""

    import sqlite3

    no_slam = {k: {"ended": True} for k in qa01.STAGES if k != "slam"}
    stream = {"entries": {"applied": 10}, "stages": no_slam}
    assert not qa01.synchronized([stream], 10, 10)  # the SLAM stage would never end
    stages = ("detector", "depth", "annotations")
    assert qa01.synchronized([stream], 10, 10, stages)
    db = sqlite3.connect(tmp_path / "journal.sqlite")
    db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("CREATE TABLE entries (seq INTEGER PRIMARY KEY, kind TEXT NOT NULL)")
    db.execute("INSERT INTO meta VALUES ('acked_through', '3')")
    kinds = ["config", "sighting", "source_end", "local_position", "local_position"]
    db.executemany("INSERT INTO entries VALUES (?, ?)", enumerate(kinds, start=1))
    db.commit()
    db.close()
    assert qa01.journal_state(tmp_path / "journal.sqlite") == (3, 3)


# ---------------------------------------------------------------- reproduction


def flight(
    root: Path,
    times=(10, 11, 12, 13),
    shift_m: float = 0.0,
    confidence: float = 0.8,
    takeoff_s: float = 5.0,
) -> Path:
    """One run's det/dpt/slam folders: a person below each capture, all resolved (3, 1, 1)."""

    runs = StageRuns(root)
    runs.references([(int(t * S), 0.0 if t <= takeoff_s or t >= 31 else 5.0) for t in range(1, 36)])
    runs.event(9 * S, "status", "tracking")
    for k, t in enumerate(times):
        runs.pose(int(t * S), 100 + k, (1.0 + shift_m, 2.0, 10.0), DOWN)
    for t in times:
        runs.capture(
            int(t * S),
            [
                {
                    "box": (300.0, 220.0, 40.0, 40.0),
                    "confidence": confidence,
                    "depth": ("resolved", 320, 240, 8.0),
                }
            ],
        )
    runs.write(aligned(math.pi / 2, (5.0, 0.0, 1.0), 9 * S + S // 2))
    sightings = qa01.scratch_ingest(root / "ingest", runs.det, runs.dpt, runs.slam)
    (root / "sightings.json").write_text(json.dumps(sightings))
    return root


def archive_window(root: Path, start_s: float, end_s: float) -> Path:
    archive = root / "archive"
    archive.mkdir()
    with (archive / "index.jsonl").open("w") as f:
        for k in range(int(start_s * 20), int(end_s * 20) + 1):
            f.write(json.dumps({"stream": "left_image", "stamp_ns": k * 50_000_000}) + "\n")
    return archive


def test_the_replay_of_the_same_inputs_matches_every_sighting_exactly(tmp_path):
    live = flight(tmp_path / "live")
    replay = flight(tmp_path / "replay")
    sightings = json.loads((live / "sightings.json").read_text())
    assert [s["status"] for s in sightings] == ["resolved"] * 4
    assert sightings[0]["position_enu_m"] == pytest.approx([3.0, 1.0, 1.0])
    assert sightings[0]["mission_from_camera"]["translation_m"] == pytest.approx([3.0, 1.0, 11.0])

    m = qa01.match(live, replay, archive_window(tmp_path, 9.0, 20.0))
    assert m["frames"]["matched_by_fingerprint"] == 4
    assert m["frames"]["live_only"] == {} and m["frames"]["replay_only"] == {}
    assert m["detections"]["identical"] == 4
    assert m["depth"]["same"] == m["depth"]["matched_regions"] == 4
    s = m["sightings"]
    assert s["matched"] == 4 and s["same_outcome"] == 4
    assert s["capture_pose_within_bound"] == s["capture_pose_compared"] == 4
    assert s["capture_positions_after_rigid_fit"]["residual_m"]["max"] == pytest.approx(0, abs=1e-9)
    assert s["position_m_both_resolved"]["max"] == pytest.approx(0.0, abs=1e-9)
    assert s["explanations"] == {"within #91's 1 mm / 0.05° bound": 4}
    assert m["unexplained"] == []


def test_every_difference_of_a_replay_is_classified_with_its_cause(tmp_path):
    # Live: frames 10-13. The recording starts at 10.5 s, so frame 10 is live only. The replay
    # detector selected 12.2 instead of 12 (same 0.5 s bin) and ran on to 14, after the live
    # detector stopped. Its ORB-SLAM3 map is 5 cm off, and its PX4 references see the takeoff
    # only after 11 s, so #92's gate excludes its capture at 11 s.
    live = flight(tmp_path / "live", times=(10, 11, 12, 13))
    replay = flight(tmp_path / "replay", times=(11, 12.2, 13, 14), shift_m=0.05, takeoff_s=11.0)
    m = qa01.match(live, replay, archive_window(tmp_path, 10.5, 20.0))

    assert m["frames"]["matched_by_fingerprint"] == 2  # 11 and 13
    assert m["frames"]["live_only"] == {
        "outside the recording (captured before it started or after it stopped)": 1,
        "the replay detector selected another frame of the same selection bin": 1,
    }
    assert m["frames"]["replay_only"] == {
        "outside the live detector's span": 1,
        "the live detector selected another frame of the same selection bin": 1,
    }
    s = m["sightings"]
    assert s["matched"] == 1  # 13: the replay's 11 is not a sighting
    assert s["capture_translation_m"]["max"] == pytest.approx(0.05, abs=1e-9)
    assert s["position_m_both_resolved"]["max"] == pytest.approx(0.05, abs=1e-9)
    assert s["explanations"] == {"ORB-SLAM3 run-to-run difference (not deterministic, #91/#100)": 1}
    assert sum(s["live_only"].values()) == 3
    assert any("airborne gate" in k for k in s["live_only"])
    assert any("outside the recording" in k for k in s["live_only"])
    assert sum(s["replay_only"].values()) == 2
    assert m["unexplained"] == []


def test_a_detector_that_differs_on_an_identical_image_is_unexplained(tmp_path):
    live = flight(tmp_path / "live")
    replay = flight(tmp_path / "replay", confidence=0.81)
    m = qa01.match(live, replay, None)
    assert m["detections"]["within_tolerance"] == 0
    assert m["detections"]["max_confidence_delta"] == pytest.approx(0.01)
    assert len(m["unexplained"]) == 4 and qa01.match_markdown(m).count("detections differ") == 4


def test_identity_checks_need_every_value_present_and_equal():
    assert qa01.check("x", {"a": "sha256:1", "b": "sha256:1"})["ok"]
    assert not qa01.check("x", {"a": "sha256:1", "b": "sha256:2"})["ok"]
    assert not qa01.check("x", {"a": "sha256:1", "b": None})["ok"]
    assert qa01.code_unchanged("abc", "abc", qa01.CODE_PATHS)["ok"]
    assert not qa01.code_unchanged(None, "abc", qa01.CODE_PATHS)["ok"]


def test_the_history_summary_shows_the_estimators_corrections_and_memorys_revisions(tmp_path):
    root = tmp_path / "live"
    runs = StageRuns(root)
    runs.references([(t * S, 0.0 if t <= 5 or t >= 31 else 5.0) for t in range(1, 36)])
    runs.event(9 * S, "status", "tracking")
    runs.pose(10 * S, 100, (1.0, 2.0, 10.0), DOWN)
    runs.batch(
        12 * S,
        1,
        [
            {
                "capture_sequence": 100,
                "capture_time_ns": 10 * S,
                "pose": {
                    "parent_frame": "uav_1/est_a/map_s0_b0",
                    "child_frame": "uav_1/left_camera_optical",
                    "translation_m": {"x": 1.5, "y": 2.0, "z": 10.0},
                    "rotation_xyzw": {"x": 1.0, "y": 0.0, "z": 0.0, "w": 0.0},
                },
                "origin": "native",
                "anchor_sequence": None,
                "reconstruction_rule": None,
            }
        ],
    )
    runs.capture(
        10 * S,
        [
            {
                "box": (300.0, 220.0, 40.0, 40.0),
                "confidence": 0.8,
                "depth": ("resolved", 320, 240, 8.0),
            }
        ],
    )
    runs.write(aligned(math.pi / 2, (5.0, 0.0, 1.0), 9 * S + S // 2))
    sightings = qa01.scratch_ingest(root / "ingest", runs.det, runs.dpt, runs.slam)
    db = root / "ingest" / "backend" / "argus.db"
    import sqlite3

    run_id = sqlite3.connect(db).execute("SELECT run_id FROM runs").fetchone()[0]
    h = qa01.history_summary(runs.slam / "records.jsonl", db, run_id)
    assert h["revision_batches"] == 1
    assert h["by_kind_and_cause"] == {"complete/global_optimization": 1}
    assert h["native_optimizations"][0]["corrected"] == 1
    assert h["session_events"] == {"status: tracking": 1}
    assert h["memory"]["memory_revisions"] >= 1 and h["memory"]["alignment_versions"] >= 1
    # The after-flight ingest synchronizes nothing; estimates use the capture-time pose sample
    # (the batch is kept for the later memory worker, ADR 0011).
    assert h["memory"]["revision_batches_synchronized_by_state"] == {}
    assert sightings[0]["position_enu_m"] == pytest.approx([3.0, 1.0, 1.0])


def test_outcome_differences_are_explained_only_by_the_estimators_state():
    def d(a, b):
        return {"status": [a[0], b[0]], "reason": [a[1], b[1]]}

    resolved = ("resolved", None)
    for reason in ("session_reset", "tracking_lost", "pose_not_yet_available"):
        assert qa01.explain_pose(d(("unresolved", reason), resolved)).startswith(
            "different SLAM state"
        )
    depth = qa01.explain_pose(d(("unresolved", "depth_unavailable"), resolved))
    assert depth.startswith("UNEXPLAINED")
    assert qa01.explain_pose(d(("unresolved", "other"), resolved)).startswith("UNEXPLAINED")
