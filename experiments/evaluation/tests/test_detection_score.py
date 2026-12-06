"""The offline reference-label scorer for M2-DET01 (#87), on hand-made records."""

import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "detection_score", Path(__file__).resolve().parents[1] / "detection_score.py"
)
score_mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(score_mod)


def sha(t: int, run: int = 0) -> str:
    return f"sha256:{run:02d}{t:062x}"


def box(x, y, w, h):
    return {"x_px": x, "y_px": y, "width_px": w, "height_px": h}


def region(b, confidence, candidate=True):
    return {"candidate": candidate, "detection": {"box": b, "confidence": confidence}}


def write_run(folder: Path, conditions: dict, records: list[dict], run: int = 0) -> Path:
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"conditions": conditions}))
    lines = [
        json.dumps(
            {
                "image_id": f"uav-1/left_camera_optical/{t}",
                "status": status,
                "config_id": "pilot",
                "image": {"sha256": sha(t, run)} if status == "processed" else None,
                "regions": regions,
            }
        )
        for t, status, regions in records
    ]
    (folder / "detections.jsonl").write_text("\n".join(lines) + "\n")
    return folder


def label(t, persons, view="usable", image_sha=None, run=0):
    return {
        "image_id": f"uav-1/left_camera_optical/{t}",
        "image_sha256": image_sha or sha(t, run),
        "view": view,
        "persons": persons,
    }


@pytest.fixture
def images(tmp_path):
    run = write_run(
        tmp_path / "run",
        {"layout": "flood-dev-a", "variant": "baseline", "height_m": "15"},
        [
            # a hit and a false positive
            (
                1,
                "processed",
                [region(box(100, 100, 10, 30), 0.9), region(box(400, 50, 20, 20), 0.3)],
            ),
            # a small partly hidden person missed, only a low-confidence region near it
            (2, "processed", [region(box(10, 10, 8, 12), 0.1, candidate=False)]),
            # an empty view with nothing found
            (3, "processed", []),
            (4, "skipped", []),
        ],
    )
    return score_mod.load_runs([run])


def test_misses_false_positives_and_groups(images):
    labels = [
        label(1, [{"box": box(101, 101, 10, 30), "visibility": "full"}]),
        label(2, [{"box": box(10, 10, 8, 12), "visibility": "partial"}]),
        label(3, []),
    ]
    result = score_mod.score(images, labels, 0.5, None)
    [group] = result["groups"].values()
    assert group["persons"] == 2 and group["matched"] == 1 and group["misses"] == 1
    assert group["false_positives"] == 1 and group["empty_views"] == 1
    assert group["recall"] == 0.5
    assert result["by_person_size"]["<20 px"] == {"persons": 1, "matched": 0, "recall": 0.0}
    assert result["by_visibility"]["full"]["recall"] == 1.0
    assert [m["image_id"] for m in result["misses"]] == ["uav-1/left_camera_optical/2"]
    assert list(result["groups"]) == ["height_m=15 layout=flood-dev-a variant=baseline"]


def test_a_lower_threshold_recovers_the_retained_region(images):
    labels = [label(2, [{"box": box(10, 10, 8, 12), "visibility": "partial"}])]
    assert score_mod.score(images, labels, 0.5, 0.05)["groups"].popitem()[1]["matched"] == 1
    rows = score_mod.sweep(images, labels, 0.5)
    assert rows[0]["threshold"] == 0.05 and rows[0]["recall"] == 1.0
    assert rows[-1]["recall"] == 0.0


def test_labels_must_match_the_exact_evidence(images):
    labels = [label(1, [], image_sha="sha256:" + "22" * 32), label(4, []), label(9, [])]
    result = score_mod.score(images, labels, 0.5, None)
    assert len(result["problems"]) == 3
    assert all("no processed record with this image" in p for p in result["problems"])


def test_the_same_image_id_in_two_runs_stays_with_its_own_condition(tmp_path):
    # Separate captures restart simulation time, so image IDs recur across runs.
    low = write_run(tmp_path / "low", {"height_m": "12"}, [(1, "processed", [])], run=1)
    high = write_run(
        tmp_path / "high",
        {"height_m": "18"},
        [(1, "processed", [region(box(100, 100, 10, 30), 0.9)])],
        run=2,
    )
    images = score_mod.load_runs([low, high])
    person = {"box": box(100, 100, 10, 30), "visibility": "full"}
    result = score_mod.score(images, [label(1, [], run=1), label(1, [person], run=2)], 0.5, None)
    assert not result["problems"]
    assert result["groups"]["height_m=12"]["persons"] == 0
    assert result["groups"]["height_m=18"]["matched"] == 1


def test_unusable_views_are_counted_not_scored(images):
    result = score_mod.score(images, [label(1, [], view="unusable")], 0.5, None)
    [group] = result["groups"].values()
    assert group["unusable_views"] == 1 and "false_positives" not in group


def test_one_prediction_matches_one_person():
    persons = [{"box": box(0, 0, 10, 10)}, {"box": box(1, 1, 10, 10)}]
    matched, misses, extra = score_mod.match(
        [{"box": box(0, 0, 10, 10), "confidence": 1}], persons, 0.5
    )
    assert matched == 1 and len(misses) == 1 and extra == []


def test_main_writes_json_and_markdown(tmp_path, images):
    run = tmp_path / "run"
    labels_path = tmp_path / "labels.jsonl"
    labels_path.write_text(json.dumps(label(3, [])) + "\n")
    out = tmp_path / "score"
    assert score_mod.main([str(run), "--labels", str(labels_path), "--out", str(out)]) == 0
    assert "sweep" in json.loads((out / "score.json").read_text())
    assert "| Condition |" in (out / "score.md").read_text()
