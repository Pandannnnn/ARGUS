"""The offline VLM screening scorer, live gate and review page (M2-VLM01, #93), on hand-made
records."""

import importlib.util
import json
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
CRITERIA = json.loads(
    (HERE.parents[1] / "config" / "vlm" / "screening-criteria-v1.json").read_text()
)


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


score = load("vlm_score")
gate = load("vlm_live_gate")
review = load("vlm_reference_review")

B = ["building", "roof", "tree", "water"]


def ref(pid, person="yes", support="roof", landmarks=B, conditions=("flooding",), checked="owner"):
    return {
        "pair_id": pid,
        "image_id": f"uav-1/left_camera_optical/{pid}",
        "person": person,
        "support": support,
        "landmarks": list(landmarks),
        "conditions": list(conditions),
        "note": "",
        "checked_by": checked,
    }


def pair(pid, rule="matched", height=30, visibility="full"):
    return {
        "pair_id": pid,
        "image_id": f"uav-1/left_camera_optical/{pid}",
        "crop": {"path": f"images/{pid}-crop.png"},
        "context": {"path": f"images/{pid}-context.png"},
        "condition": {"layout": "flood-dev-a", "variant": "baseline", "height_m": "12"},
        "detection": {"confidence": 0.5},
        "hint": {
            "rule": rule,
            "best_iou": 0.8,
            "person_height_px": height,
            "visibility": visibility,
        },
    }


def reply(
    person="yes",
    support="roof",
    landmarks=("building",),
    conditions=("flooding",),
    uncertain=(),
    description="A person on a roof.",
):
    return {
        "person": person,
        "support": support,
        "landmarks": list(landmarks),
        "conditions": list(conditions),
        "uncertain": list(uncertain),
        "description": description,
    }


def write_set(folder: Path, pairs, refs) -> Path:
    folder.mkdir(parents=True)
    (folder / "pairs.jsonl").write_text("".join(json.dumps(p) + "\n" for p in pairs))
    (folder / "references.jsonl").write_text("".join(json.dumps(r) + "\n" for r in refs))
    return folder


def write_run(folder: Path, config_id, parameters, replies: dict, pairs_sha, task="sha256:t"):
    folder.mkdir(parents=True)
    run = {
        "config": {"config_id": config_id, "model": {"repo_id": config_id, "revision": "r"}},
        "model": {"parameters": parameters, "device": "cuda"},
        "task_sha256": task,
        "pairs_sha256": pairs_sha,
    }
    (folder / "run.json").write_text(json.dumps(run))
    lines = []
    for pid, value in replies.items():
        valid = isinstance(value, dict)
        lines.append(
            json.dumps(
                {
                    "pair_id": pid,
                    "schema_valid": valid,
                    "schema_error": None if valid else "not_json",
                    "annotation": {
                        "structured": value if valid else None,
                        "raw_output": json.dumps(value) if valid else value,
                    },
                }
            )
        )
    (folder / "results.jsonl").write_text("\n".join(lines) + "\n")
    (folder / "summary.json").write_text(json.dumps({"request_ms": {"p50": 900, "p95": 1500}}))
    return folder


@pytest.fixture
def pair_set(tmp_path):
    pairs = [pair("p0"), pair("p1", height=12), pair("p2", rule="background"), pair("p3")]
    refs = [
        ref("p0"),
        ref("p1"),
        ref("p2", person="no", support="none"),
        ref("p3", person="unclear", support="unclear"),
    ]
    return write_set(tmp_path / "pairs", pairs, refs), pairs, refs


def test_metrics_count_invalid_replies_against_every_rate(tmp_path, pair_set):
    folder, pairs, refs = pair_set
    run = write_run(
        tmp_path / "a",
        "small",
        256,
        {
            "p0": reply(landmarks=("building", "boat"), conditions=("flooding", "dark")),
            "p1": reply(person="unclear", support="unclear", uncertain=("small",)),
            "p2": reply(person="yes", description="Water 2 m deep around a person."),
            "p3": "not json",
        },
        "x",
    )
    result = score.score_run(run, pairs, {r["pair_id"]: r for r in refs}, CRITERIA)
    m = result["metrics"]
    assert m["schema_valid_rate"] == 0.75
    assert m["person_accuracy"] == 0.25  # only p0; p3's invalid reply counts as wrong
    assert m["false_confirmation_rate"] == 1.0  # p2 has no person and the reply says yes
    assert m["support_accuracy"] == 0.5  # p0 right, p1 says unclear
    # claims: p0 {building, boat, flooding, dark}, p1 {building, flooding}, p2 the same
    assert m["unsupported_claim_rate"] == round(2 / 8, 4)
    assert m["prohibited_claims"] == 1  # "2 m"
    assert m["hard_pair_flag_rate"] == 1.0 and m["clear_pair_flag_rate"] == 0.0
    assert m["unclear_reference_match_rate"] == 0.0
    assert not result["passed"]
    problems = {item["pair_id"]: item["problems"] for item in result["per_pair"]}
    assert "unsupported landmarks: boat" in problems["p0"]
    assert "false confirmation" in problems["p2"]
    assert problems["p3"] == ["not_json"]


def perfect(pairs_sha, folder, config_id, parameters, worse=0):
    replies = {
        "p0": reply(),
        "p1": reply(),
        "p2": reply(person="no", support="none"),
        "p3": reply(person="unclear", support="unclear"),
    }
    if worse:
        replies["p1"] = reply(support="water")
    return write_run(folder, config_id, parameters, replies, pairs_sha)


def run_main(tmp_path, folder, runs):
    out = tmp_path / "score"
    criteria = HERE.parents[1] / "config" / "vlm" / "screening-criteria-v1.json"
    score.main(["--pairs", str(folder), "--criteria", str(criteria), "--out", str(out)] + runs)
    return json.loads((out / "score.json").read_text())


def test_comparable_quality_sends_the_smaller_checkpoint_first(tmp_path, pair_set):
    folder, _, _ = pair_set
    sha = score.sha256_file(folder / "pairs.jsonl")
    a = perfect(sha, tmp_path / "a", "smolvlm-256m", 256)
    b = perfect(sha, tmp_path / "b", "smolvlm2-500m", 507)
    report = run_main(tmp_path, folder, [str(b), str(a)])
    assert [r["passed"] for r in report["runs"]] == [True, True]
    assert report["decision"]["comparable"] is True
    assert report["decision"]["live_order"] == ["smolvlm-256m", "smolvlm2-500m"]
    assert (tmp_path / "score" / "score.md").read_text().count("✓") >= 10


def test_a_clearly_better_larger_checkpoint_goes_first(tmp_path, pair_set):
    folder, _, _ = pair_set
    sha = score.sha256_file(folder / "pairs.jsonl")
    a = perfect(sha, tmp_path / "a", "smolvlm-256m", 256, worse=1)  # support 0.5: fails
    b = perfect(sha, tmp_path / "b", "smolvlm2-500m", 507)
    report = run_main(tmp_path, folder, [str(a), str(b)])
    assert report["decision"]["live_order"] == ["smolvlm2-500m"]
    decision = score.decide(
        [
            {**report["runs"][0], "passed": True},
            {**report["runs"][1], "passed": True},
        ],
        0.05,
    )
    assert decision["comparable"] is False
    assert decision["live_order"] == ["smolvlm2-500m", "smolvlm-256m"]
    assert decision["smaller_worse_by"]["support_accuracy"] == 0.5


def test_three_checkpoints_follow_the_same_rule_pairwise(tmp_path, pair_set):
    """The owner's third checkpoint (2026-12-06): only passing ones are ordered; a smaller one
    goes ahead of a larger one when it is comparable on every gated rate."""

    folder, _, _ = pair_set
    sha = score.sha256_file(folder / "pairs.jsonl")
    bad = {p: "No." for p in ("p0", "p1", "p2", "p3")}
    a = write_run(tmp_path / "a", "smolvlm-256m", 256, bad, sha)
    b = write_run(tmp_path / "b", "smolvlm2-500m", 507, bad, sha)
    c = perfect(sha, tmp_path / "c", "minicpm-v4.6", 1300)
    report = run_main(tmp_path, folder, [str(a), str(b), str(c)])
    assert [r["passed"] for r in report["runs"]] == [False, False, True]
    assert report["decision"]["live_order"] == ["minicpm-v4.6"]
    runs = [{**r, "passed": True} for r in report["runs"]]
    for r in runs[:2]:
        r["metrics"] = dict(runs[2]["metrics"])
    runs[1]["metrics"]["support_accuracy"] -= 0.5
    runs[1]["quality_score"] = runs[2]["quality_score"] - 0.1
    decision = score.decide(runs, 0.05)
    assert decision["live_order"] == ["smolvlm-256m", "minicpm-v4.6", "smolvlm2-500m"]
    assert score.decide(runs[:1], 0.05)["live_order"] == []


def test_no_checkpoint_passing_admits_nothing(tmp_path, pair_set):
    folder, _, _ = pair_set
    sha = score.sha256_file(folder / "pairs.jsonl")
    bad = {p: "No." for p in ("p0", "p1", "p2", "p3")}
    runs = [write_run(tmp_path / n, n, s, bad, sha) for n, s in (("a", 256), ("b", 507), ("c", 9))]
    report = run_main(tmp_path, folder, [str(r) for r in runs])
    assert report["decision"]["live_order"] == []
    assert report["decision"]["decision"].startswith("no checkpoint passed")


def test_neither_passing_admits_nothing(tmp_path, pair_set):
    folder, _, _ = pair_set
    sha = score.sha256_file(folder / "pairs.jsonl")
    bad = {p: "No." for p in ("p0", "p1", "p2", "p3")}
    a = write_run(tmp_path / "a", "small", 256, bad, sha)
    b = write_run(tmp_path / "b", "large", 507, bad, sha)
    report = run_main(tmp_path, folder, [str(a), str(b)])
    assert report["decision"]["live_order"] == []
    assert "documented alternative" in report["decision"]["decision"]


def test_runs_must_share_the_pair_set_task_and_owner_checked_references(tmp_path, pair_set):
    folder, pairs, refs = pair_set
    sha = score.sha256_file(folder / "pairs.jsonl")
    a = perfect(sha, tmp_path / "a", "small", 256)
    b = perfect("sha256:other", tmp_path / "b", "large", 507)
    with pytest.raises(SystemExit, match="did not describe this pair set"):
        run_main(tmp_path, folder, [str(a), str(b)])
    c = write_run(tmp_path / "c", "large", 507, {}, sha, task="sha256:other")
    with pytest.raises(SystemExit, match="different task settings"):
        run_main(tmp_path, folder, [str(a), str(c)])
    unchecked = write_set(tmp_path / "u", pairs, [ref("p0", checked=None)] + refs[1:])
    with pytest.raises(SystemExit, match="not owner-checked"):
        score.load_references(unchecked)
    missing = write_set(tmp_path / "m", pairs, refs[:2])
    with pytest.raises(SystemExit, match="2 pairs have no owner-checked"):
        score.load_references(missing)


def live_inputs(**overrides):
    values = {
        "flight": {"result": "passed"},
        "resources": {
            "duration_s": 100,
            "real_time_factor": {"mean": 0.99, "min": 0.9},
            "gpu": {"mem_used_mb_max": 1800},
            "system": {"mem_available_mb_min": 2000, "swap_used_mb_max": 2},
            "px4_battery_stale": {"samples": 0},
        },
        "detector": {"selected_per_sim_s": 2.0, "status": {"skipped": 0, "failed": 0}},
        "vlm": {
            "status": {"completed": 40, "failed": 0},
            "request_ms": {"p95": 2500},
            "evidence_age_ms": {"p95": 4000},
        },
        "slam_base": {"tracking_ms": {"p95": 20.0}, "lost_events": 0, "dropped_frames": 1},
        "slam_run": {"tracking_ms": {"p95": 21.0}, "lost_events": 0, "dropped_frames": 1},
    }
    values.update(overrides)
    return values


def run_gate(values):
    return gate.evaluate(
        CRITERIA,
        values["flight"],
        values["resources"],
        values["detector"],
        values["vlm"],
        values["slam_base"],
        values["slam_run"],
    )


def test_the_live_gate_passes_only_when_every_check_passes():
    checks = run_gate(live_inputs())
    assert all(c["passed"] for c in checks), [c for c in checks if not c["passed"]]
    slow = live_inputs(
        slam_run={"tracking_ms": {"p95": 23.0}, "lost_events": 0, "dropped_frames": 1}
    )
    failed = [c["check"] for c in run_gate(slow) if not c["passed"]]
    assert failed == ["ORB-SLAM3 tracking ms p95, with / without the VLM"]
    crashed = live_inputs(flight={"result": "failed"})
    assert [c["check"] for c in run_gate(crashed) if not c["passed"]] == ["flight result"]


def test_unmeasured_slam_timing_never_passes_the_gate():
    checks = run_gate(live_inputs(slam_base=None, slam_run=None))
    missing = [c for c in checks if c["value"] is None]
    assert len(missing) == 3
    assert all(not c["passed"] and c["note"] == "not measured" for c in missing)


def test_the_gate_cli_writes_its_report(tmp_path):
    values = live_inputs()
    flight, det, vlm = tmp_path / "flight", tmp_path / "det", tmp_path / "vlm"
    for folder in (flight, det, vlm):
        folder.mkdir()
    (flight / "summary.json").write_text(json.dumps(values["flight"]))
    (flight / "resources-summary.json").write_text(json.dumps(values["resources"]))
    (det / "summary.json").write_text(json.dumps(values["detector"]))
    (vlm / "summary.json").write_text(json.dumps(values["vlm"]))
    (vlm / "run.json").write_text(json.dumps({"config": {"config_id": "smolvlm-256m-json-v1"}}))
    base, run = tmp_path / "base.json", tmp_path / "run.json"
    base.write_text(json.dumps(values["slam_base"]))
    run.write_text(json.dumps(values["slam_run"]))
    criteria = HERE.parents[1] / "config" / "vlm" / "screening-criteria-v1.json"
    args = ["--criteria", str(criteria), "--flight-run", str(flight), "--detector-run", str(det)]
    args += ["--vlm-run", str(vlm), "--out", str(tmp_path / "gate")]
    assert gate.main(args + ["--slam-baseline", str(base), "--slam-run", str(run)]) == 0
    assert json.loads((tmp_path / "gate" / "gate.json").read_text())["passed"] is True
    assert gate.main(args) == 1


def test_the_review_page_embeds_every_pair_and_its_draft(tmp_path):
    folder = tmp_path / "pairs"
    folder.mkdir()
    pairs = [pair("p0"), pair("p1", rule="background")]
    (folder / "pairs.jsonl").write_text("".join(json.dumps(p) + "\n" for p in pairs))
    drafts = [ref("p0", checked=None), ref("p1", person="no", support="none", checked=None)]
    (folder / "references-draft.jsonl").write_text("".join(json.dumps(r) + "\n" for r in drafts))
    page = review.build(folder).read_text()
    assert "images/p0-crop.png" in page and "images/p1-context.png" in page
    assert "flood-dev-a baseline 12" in page and '"checked_by": "owner"' not in page
    assert 'checked_by: "owner"' in page
    (folder / "references-draft.jsonl").write_text(json.dumps(drafts[0]) + "\n")
    with pytest.raises(SystemExit, match="no drafted reference"):
        review.build(folder)
