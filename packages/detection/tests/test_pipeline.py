"""Frames to records and run folders, with a stub model (controlled checks, not the model)."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from argus_detection import cli
from argus_detection.annotate import annotate_run
from argus_detection.config import file_sha256
from argus_detection.pipeline import DropOldestQueue, Frame, FrameProcessor, RunWriter
from argus_detection.records import FrameRecord, SourceRef
from argus_detection.selection import Selected
from argus_detection.sources import image_from_msg, load_records, run_replay
from PIL import Image

UAV, CAMERA = "uav-1", "uav_1/left_camera_optical"


def frame(t_ns: int, rgb=None, missed=()) -> Frame:
    rgb = np.full((480, 640, 3), t_ns % 251, np.uint8) if rgb is None else rgb
    return Frame(
        rgb=rgb,
        capture_time_ns=t_ns,
        selection=Selected(t_ns // 500_000_000, t_ns % 500_000_000, missed),
        source=SourceRef(kind="ros_topic", topic="/uav_1/stereo/left/image_raw", message_index=0),
        received_wall_ns=1,
    )


def start(tmp_path, config, model, name="run"):
    writer = RunWriter(
        tmp_path / name,
        config,
        cli.DEFAULT_CONFIG,
        {"conditions": {"x": "y"}, "uav_id": UAV, "camera_frame": CAMERA},
    )
    return writer, FrameProcessor(config, model, writer, UAV, CAMERA)


def test_a_processed_frame_keeps_its_image_and_regions(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub())
    record = processor.process(frame(1_000_000_000))
    assert record.status == "processed"
    assert record.image_id == "uav-1/left_camera_optical/1000000000"
    assert record.image.sha256 == file_sha256(writer.out_dir / record.image.path)
    saved = np.asarray(Image.open(writer.out_dir / record.image.path))
    assert (saved == 1_000_000_000 % 251).all()  # lossless
    [region] = record.regions
    assert region.candidate and region.detection.confidence == pytest.approx(0.9)
    assert record.selection.policy == "sensor-time-bins/v1"
    assert record.config_sha256 == config.sha256


def test_zero_detection_frames_are_retained(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub(rows=((0.01, 0.5, 0.5, 0.1, 0.1),)))
    record = processor.process(frame(0))
    assert record.status == "processed" and record.regions == ()
    summary = writer.close({"kind": "test"}, {})
    assert summary["images_without_candidates"] == 1 and summary["images_with_candidates"] == 0


def test_failures_and_wrong_images_become_failed_records(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub(fail=RuntimeError("CUDA out of memory")))
    failed = processor.process(frame(0))
    assert failed.status == "failed" and "CUDA out of memory" in failed.reason
    _, other = start(tmp_path, config, stub(), name="other")
    wrong = other.process(frame(500_000_000, rgb=np.zeros((240, 320, 3), np.uint8)))
    assert wrong.status == "failed" and "640x480" in wrong.reason


def test_the_run_folder_records_everything(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub())
    processor.process(frame(0))
    processor.skip(frame(500_000_000), "queue_full: busy")
    processor.process(frame(1_500_000_000, missed=(2,)))
    summary = writer.close({"kind": "test", "messages": 30}, {"adapter": "StubModel"})
    manifest = json.loads((writer.out_dir / "run.json").read_text())
    assert manifest["config_sha256"] == config.sha256
    assert manifest["config"]["model"]["revision"] == config.model.revision
    assert manifest["model"] == {"adapter": "StubModel"}
    assert manifest["conditions"] == {"x": "y"}
    assert summary["status"] == {"processed": 2, "skipped": 1, "failed": 0}
    assert summary["missed_bins"] == 1
    assert summary["source"]["messages"] == 30
    records = load_records(writer.out_dir)
    assert [r.status for r in records] == ["processed", "skipped", "processed"]
    assert json.loads((writer.out_dir / "summary.json").read_text()) == summary


def test_a_run_folder_is_never_overwritten(tmp_path, config, stub):
    start(tmp_path, config, stub())
    with pytest.raises(FileExistsError):
        start(tmp_path, config, stub())


def test_replay_reproduces_regions_on_the_identical_images(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub())
    processor.process(frame(0))
    processor.skip(frame(500_000_000), "queue_full: busy")
    writer.close({}, {})
    replay_writer, replay = start(tmp_path, config, stub(), name="replay")
    stats = run_replay(replay, writer.out_dir)
    replay_writer.close(stats, {})
    original, again = load_records(writer.out_dir), load_records(replay_writer.out_dir)
    assert again[0].image.sha256 == original[0].image.sha256
    assert again[0].regions == original[0].regions  # same IDs, boxes and confidences
    assert again[0].source.kind == "replay"
    assert again[1].status == "skipped" and "queue_full" in again[1].reason


def test_replay_refuses_an_image_that_changed(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub())
    record = processor.process(frame(0))
    writer.close({}, {})
    Image.new("RGB", (640, 480)).save(writer.out_dir / record.image.path)
    replay_writer, replay = start(tmp_path, config, stub(), name="replay")
    stats = run_replay(replay, writer.out_dir)
    assert "checksum differs" in stats["decode_errors"][0]
    assert replay_writer.records == []


def test_the_queue_drops_the_oldest_frame_when_busy():
    queue = DropOldestQueue(2)
    assert queue.put("a") is None and queue.put("b") is None
    assert queue.put("c") == "a"
    assert queue.get() == "b"
    queue.close()
    assert queue.get() == "c" and queue.get() is None


def test_ros_images_are_decoded_with_row_padding():
    rgb = np.arange(4 * 3 * 3, dtype=np.uint8).reshape(4, 3, 3)
    padded = np.concatenate([rgb.reshape(4, 9), np.zeros((4, 3), np.uint8)], axis=1)
    msg = SimpleNamespace(encoding="rgb8", height=4, width=3, step=12, data=padded.tobytes())
    assert (image_from_msg(msg) == rgb).all()
    with pytest.raises(ValueError, match="rgb8"):
        image_from_msg(SimpleNamespace(encoding="bgr8", height=4, width=3, step=9, data=b""))
    with pytest.raises(ValueError, match="bytes"):
        image_from_msg(SimpleNamespace(encoding="rgb8", height=4, width=3, step=9, data=b"x"))


def test_annotation_draws_on_copies_only(tmp_path, config, stub):
    writer, processor = start(tmp_path, config, stub())
    record = processor.process(frame(0))
    writer.close({}, {})
    [path] = annotate_run(load_records(writer.out_dir), writer.out_dir)
    assert path.parent.name == "annotated" and path.is_file()
    assert file_sha256(writer.out_dir / record.image.path) == record.image.sha256


def test_records_reject_inconsistent_content(tmp_path, config, stub):
    _, processor = start(tmp_path, config, stub())
    good = processor.process(frame(0)).model_dump()
    with pytest.raises(ValueError, match="image_id"):
        FrameRecord.model_validate({**good, "image_id": "uav-1/left_camera_optical/5"})
    with pytest.raises(ValueError, match="no regions"):
        FrameRecord.model_validate({**good, "status": "skipped", "reason": "x", "image": None})


def test_the_cli_refuses_the_sealed_evaluation_layout(tmp_path):
    with pytest.raises(SystemExit, match="sealed"):
        cli.parse_conditions(["layout=flood-eval-a"])
    with pytest.raises(SystemExit, match="sealed"):
        cli.refuse_sealed([str(tmp_path / "data/runs/det01-flood_eval_a")])
    assert cli.parse_conditions(["layout=flood-dev-a", "height_m=15"]) == {
        "layout": "flood-dev-a",
        "height_m": "15",
    }
    with pytest.raises(SystemExit, match="key=value"):
        cli.parse_conditions(["layout"])


def test_cli_verify_checks_files_without_loading(fake_weights, tmp_path, capsys):
    folder, pinned = fake_weights
    config_path = tmp_path / "config.json"
    config_path.write_text(pinned.model_dump_json())
    assert (
        cli.main(["verify", "--config", str(config_path), "--weights", str(folder), "--no-load"])
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["verified_files"] == dict(pinned.model.files)


def test_default_weights_follow_the_pin(config, monkeypatch):
    monkeypatch.delenv("ARGUS_DETECTOR_WEIGHTS", raising=False)
    path = cli.default_weights(config)
    assert path.parts[-2:] == ("PekingU--rtdetr_r18vd", config.model.revision)
    monkeypatch.setenv("ARGUS_DETECTOR_WEIGHTS", "/elsewhere")
    assert str(cli.default_weights(config)) == "/elsewhere"
