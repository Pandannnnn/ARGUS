"""Screening and live runs with a stub VLM (controlled checks, not the model)."""

import json
import threading
import time

import pytest
from argus_contracts.observations import AnnotationStatus
from argus_vlm import cli
from argus_vlm.live import PendingPairs, RecordFollower, run_live
from argus_vlm.pairs import build_review_pairs, read_pairs, write_pairs
from argus_vlm.screening import ResultWriter, check_pairs, reviewed, run_screening

PERSON = (0.9, 0.5, 0.5, 0.05, 0.1)
BACKGROUND = (0.5, 0.1, 0.1, 0.05, 0.05)
PERSON_BOX = {"x_px": 304, "y_px": 216, "width_px": 32, "height_px": 48}


@pytest.fixture
def pair_set(tmp_path, config, make_detector_run, labels):
    records = make_detector_run(tmp_path / "run", [0, 500_000_000], [PERSON, BACKGROUND])
    path = labels(tmp_path / "labels.jsonl", [(r, [PERSON_BOX]) for r in records])
    out = tmp_path / "pairs"
    write_pairs(build_review_pairs(path, [tmp_path / "run"], config.images, out), out)
    return out


def writer_for(tmp_path, config, name="screen"):
    return ResultWriter(tmp_path / name, config, cli.DEFAULT_CONFIG, {"mode": "screen"})


def test_a_screening_run_keeps_every_reply_and_its_validity(tmp_path, config, stub_vlm, pair_set):
    pairs = read_pairs(pair_set)
    assert len(pairs) == 4
    valid = (
        ' {"person": "yes", "support": "roof", "landmarks": ["tree"], "conditions": [], '
        '"uncertain": [], "description": "A person."}'
    )
    model = stub_vlm(replies=(valid, "No."))
    writer = writer_for(tmp_path, config)
    run_screening(config, model, writer, pair_set, pairs)
    summary = writer.close({}, model.describe())
    results = [json.loads(x) for x in (writer.out_dir / "results.jsonl").read_text().splitlines()]
    assert [r["schema_valid"] for r in results] == [True, False, True, False]
    assert results[1]["schema_error"] == "not_json"
    for result, pair in zip(results, pairs, strict=True):
        annotation = result["annotation"]
        assert annotation["status"] == "completed"
        assert annotation["capture_id"] == str(pair.pair_id)
        assert annotation["capture_time_ns"] == pair.capture_time_ns
        assert annotation["raw_output"] in model.replies  # every reply kept, valid or not
        assert annotation["model_revision"] == config.model.revision
        assert annotation["prompt_sha256"] == config.prompt.sha256
        assert annotation["precision"] == "bfloat16"
    assert results[0]["annotation"]["structured"]["person"] == "yes"
    assert results[1]["annotation"]["structured"] is None
    assert summary["schema_valid_rate"] == 0.5
    assert summary["schema_errors"] == {"not_json": 2}
    manifest = json.loads((writer.out_dir / "run.json").read_text())
    assert manifest["task_sha256"] == config.task_sha256
    assert manifest["model"]["adapter"] == "StubVlm"


def test_a_two_step_result_keeps_both_turns(tmp_path, stub_vlm, pair_set):
    from argus_vlm.config import load_config
    from argus_vlm.description import two_step_reply

    config = load_config(cli.CONFIG_DIR / "minicpm-v4.6-twostep-v2.json")
    second = (
        '{"support": "roof", "landmarks": [], "conditions": [], "uncertain": [], '
        '"description": "A person on a roof."}'
    )
    model = stub_vlm(replies=(two_step_reply("Yes, a person on a roof.", second),))
    writer = writer_for(tmp_path, config)
    run_screening(config, model, writer, pair_set, read_pairs(pair_set))
    writer.close({}, {})
    first = json.loads((writer.out_dir / "results.jsonl").read_text().splitlines()[0])
    assert first["schema_valid"] and first["annotation"]["structured"]["person"] == "yes"
    assert first["generated"] == model.replies[0]  # the stub's "generated" is its reply


def test_an_inference_error_is_a_failed_annotation(tmp_path, config, stub_vlm, pair_set):
    writer = writer_for(tmp_path, config)
    model = stub_vlm(fail=RuntimeError("CUDA OOM"))
    run_screening(config, model, writer, pair_set, read_pairs(pair_set))
    summary = writer.close({}, {})
    first = json.loads((writer.out_dir / "results.jsonl").read_text().splitlines()[0])
    assert first["annotation"]["status"] == "failed"
    assert first["annotation"]["reason"] == "RuntimeError: CUDA OOM"
    assert first["annotation"]["raw_output"] is None
    assert summary["status"]["failed"] == 4


def test_screening_waits_for_the_owner_checked_references(tmp_path, pair_set):
    pairs = read_pairs(pair_set)
    with pytest.raises(ValueError, match="owner reviews the pairs"):
        reviewed(pair_set, pairs)
    refs = pair_set / "references.jsonl"
    refs.write_text(json.dumps({"pair_id": str(pairs[0].pair_id), "checked_by": "owner"}) + "\n")
    with pytest.raises(ValueError, match="3 pairs have no owner-checked"):
        reviewed(pair_set, pairs)
    refs.write_text(
        "".join(json.dumps({"pair_id": str(p.pair_id), "checked_by": None}) + "\n" for p in pairs)
    )
    with pytest.raises(ValueError, match="not owner-checked"):
        reviewed(pair_set, pairs)
    refs.write_text(
        "".join(
            json.dumps({"pair_id": str(p.pair_id), "checked_by": "owner"}) + "\n" for p in pairs
        )
    )
    assert reviewed(pair_set, pairs) == refs


def test_pairs_built_with_other_image_settings_are_refused(config, pair_set):
    pairs = read_pairs(pair_set)
    other = config.images.model_copy(
        update={"crop": config.images.crop.model_copy(update={"scale": 4.0})}
    )
    changed = config.model_copy(update={"images": other})
    with pytest.raises(ValueError, match="another images section"):
        check_pairs(changed, pairs)
    with pytest.raises(ValueError, match="empty"):
        check_pairs(config, [])


def test_the_cli_refuses_an_unreviewed_set_before_loading_a_model(tmp_path, pair_set):
    with pytest.raises(ValueError, match="owner reviews the pairs"):
        cli.main(["screen", "--pairs", str(pair_set), "--out", str(tmp_path / "out")])
    with pytest.raises(SystemExit, match="sealed"):
        cli.main(["screen", "--pairs", str(pair_set), "--out", str(tmp_path / "flood-eval-x")])


def test_the_follower_yields_only_complete_lines(tmp_path, make_detector_run):
    records = make_detector_run(tmp_path / "run", [0, 500_000_000], [PERSON])
    path = tmp_path / "run" / "detections.jsonl"
    text = path.read_text()
    path.write_text("")
    follower = RecordFollower(path)
    assert follower.poll() == []
    cut = len(text.splitlines()[0]) + 10
    path.write_text(text[:cut])
    assert [r.image_id for r in follower.poll()] == [records[0].image_id]
    path.write_text(text)
    assert [r.image_id for r in follower.poll()] == [records[1].image_id]
    assert follower.poll() == []


def test_the_pending_queue_drops_the_oldest_and_returns_the_rest_on_close():
    queue = PendingPairs(1)
    assert queue.put("a") is None
    assert queue.put("b") == "a"
    assert queue.get() == "b"
    queue.put("c")
    assert queue.close() == ["c"]
    assert queue.get() is None


def test_live_describes_new_candidates_and_records_every_dropped_one(
    tmp_path, config, stub_vlm, make_detector_run
):
    detector = tmp_path / "det"
    make_detector_run(detector, [0], [PERSON])  # the run exists before the worker starts
    writer = ResultWriter(tmp_path / "vlm", config, cli.DEFAULT_CONFIG, {"mode": "live"})
    model = stub_vlm(delay_s=0.3)

    def append_later():
        time.sleep(0.2)
        more = make_detector_run(
            tmp_path / "more", [500_000_000 * i for i in range(1, 6)], [PERSON], close=False
        )
        with open(detector / "detections.jsonl", "a") as handle:
            for record in more:
                frame = detector / record.image.path
                frame.write_bytes((tmp_path / "more" / record.image.path).read_bytes())
                handle.write(record.model_dump_json() + "\n")

    thread = threading.Thread(target=append_later)
    thread.start()
    stats = run_live(config, model, writer, detector, duration_s=1.2, poll_s=0.01)
    thread.join()
    summary = writer.close({"live": stats}, model.describe())
    results = [json.loads(x) for x in (writer.out_dir / "results.jsonl").read_text().splitlines()]
    assert stats["frames_seen"] == 6 and stats["enqueued"] == 6 and not stats["pair_errors"]
    statuses = [r["annotation"]["status"] for r in results]
    assert len(results) == 6  # every enqueued pair ends as one record
    assert statuses.count("completed") == model.calls
    assert statuses.count("skipped") == stats["replaced_in_queue"] + stats["left_at_end"] > 0
    for result in results:
        timing = result["timing"]
        assert timing["source_received_wall_ns"] <= timing["detector_finished_wall_ns"]
        assert timing["detector_finished_wall_ns"] <= timing["enqueued_wall_ns"]
        if result["annotation"]["status"] == AnnotationStatus.SKIPPED:
            assert result["annotation"]["reason"]
    pairs = [json.loads(x) for x in (writer.out_dir / "pairs.jsonl").read_text().splitlines()]
    assert len(pairs) == 6 and all(p["selection"] == "live" for p in pairs)
    assert summary["evidence_age_ms"]["n"] == model.calls
