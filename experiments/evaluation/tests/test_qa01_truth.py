"""M2-QA01 (#101): the evaluator-only truth check on hand-built fixtures (controlled checks).

Expected numbers follow from each fixture's construction. The recording and SLAM run are #100's
scorer fixtures (``test_slam_score``), so the trajectory part is checked against the known errors
that file derives by hand.
"""

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
SPEC = importlib.util.spec_from_file_location("qa01_truth", HERE / "qa01_truth.py")
truth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(truth)

import test_slam_score as fixtures  # noqa: E402

KEY = {
    "scene_id": "flood-test",
    "variant": "baseline",
    "evaluator_only": True,
    "targets": [
        {
            "target_id": "target_00",
            "on": "house_01",
            "asset": "standing_person",
            "height_m": 1.8,
            "position_m": {"frame_id": "mission_enu", "east_m": 10.0, "north_m": 0.0, "up_m": 3.0},
        },
        {
            "target_id": "target_01",
            "on": "school",
            "asset": "visitor_kid_sit",
            "height_m": 0.8,
            "position_m": {"frame_id": "mission_enu", "east_m": -10.0, "north_m": 5.0, "up_m": 6.0},
        },
    ],
}


def sighting(position, status="resolved", reason=None):
    return {
        "observation_id": f"o-{position}",
        "capture_time_ns": 0,
        "status": status,
        "unresolved_reason": reason,
        "position_enu_m": list(position) if position else None,
    }


def test_people_are_shifted_into_the_mission_frame_by_the_px4_origin():
    targets = truth.targets_in_mission_frame(KEY, (1.0, -2.0, 0.5))
    assert targets[0]["support_m"] == pytest.approx((9.0, 2.0, 2.5))
    assert targets[1]["support_m"] == pytest.approx((-11.0, 7.0, 5.5))
    with pytest.raises(ValueError):
        truth.targets_in_mission_frame(
            {"targets": [KEY["targets"][0] | {"position_m": {"frame_id": "world"}}]}, (0, 0, 0)
        )


def test_each_resolved_sighting_is_compared_with_its_nearest_person():
    targets = truth.targets_in_mission_frame(KEY, (0.0, 0.0, 0.0))
    sightings = [
        sighting((10.6, 0.8, 4.5)),  # target_00: 1.0 m, 1.5 m above its support
        sighting((10.0, 1.5, 3.0)),  # target_00: 1.5 m
        sighting((-10.0, 1.0, 6.2)),  # target_01: 4.0 m
        sighting((0.0, -20.0, 0.0)),  # 20.6 m from the nearest person: far from every person
        sighting(None, "unresolved", "depth_unavailable"),
    ]
    p = truth.compare_people(sightings, targets)
    assert p["resolved"] == 4 and p["unresolved_by_reason"] == {"depth_unavailable": 1}
    assert p["resolved_within"] == {"1m": 1, "2m": 2, "5m": 3}
    assert p["resolved_farther_than_5m_from_every_person"] == 1
    first = p["per_sighting"][0]
    assert first["nearest_target"] == "target_00"
    assert first["horizontal_m"] == pytest.approx(1.0)
    assert first["above_support_m"] == pytest.approx(1.5)
    assert first["above_top_m"] == pytest.approx(-0.3)
    t0, t1 = p["per_target"]
    assert (t0["within_1m"], t0["within_2m"], t0["within_5m"]) == (1, 2, 2)
    assert t0["closest_horizontal_m"] == pytest.approx(1.0)
    assert t0["median_horizontal_m_within_5m"] == pytest.approx(1.25)
    assert (t1["within_2m"], t1["within_5m"]) == (0, 1)
    assert p["people_with_a_resolved_sighting_within_2m"] == 1


def test_the_check_scores_the_trajectory_with_the_scorer_and_places_people_by_the_seal(tmp_path):
    archive = fixtures.make_recording(tmp_path)
    run = fixtures.make_run(tmp_path, "online", True)
    # PX4's origin lies at (-0.3, 0.5, 0) in the world (the fixture's ORIGIN_NED), so target_00's
    # support point (10, 0, 3) in the world is (10.3, -0.5, 3) in the mission frame. A sighting
    # at the world coordinates is therefore 0.58 m from it: the person is shifted, not the
    # sighting.
    (tmp_path / "sightings.json").write_text(json.dumps([sighting((10.0, 0.0, 3.0))]))
    (tmp_path / "targets.json").write_text(json.dumps(KEY))
    out = tmp_path / "truth"
    assert (
        truth.main(
            [
                "--sightings",
                str(tmp_path / "sightings.json"),
                "--targets",
                str(tmp_path / "targets.json"),
                "--archive",
                str(archive),
                "--slam",
                str(run),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    report = json.loads((out / "truth.json").read_text())
    assert report["frame"]["origin_world_enu_m"] == pytest.approx([-0.3, 0.5, 0.0])
    s = report["people"]["per_sighting"][0]
    assert s["horizontal_m"] == pytest.approx(math.hypot(0.3, 0.5), abs=1e-4)
    t = report["trajectory"][0]
    # #100's hand-derived errors for this run (test_slam_score): 346 resolved, 200 unresolved,
    # causal RMSE 0.3 * sqrt(160 / 346), final best fit exact.
    assert t["causal_resolved"] == 346 and t["causal_unresolved"] == 200
    assert t["causal_ate_m"]["rmse"] == pytest.approx(0.3 * math.sqrt(160 / 346), abs=1e-4)
    assert t["final_ate_best_fit_m"]["max"] < 1e-4
    assert t["alignment"]["source"] == "online alignments.jsonl"
    assert "EVALUATOR ONLY" in report["label"]
    md = (out / "truth.md").read_text()
    assert "target_00" in md and "online" in md
