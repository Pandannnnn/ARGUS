"""M5-REP01 (#89): sealed archives and explicit refusals of incomplete/corrupt recordings."""

import json

import pytest
from argus_replay import archive as arc
from argus_replay import inputs
from synth import CALIBRATION, TOPICS, make_archive


def codes(report: dict) -> set[str]:
    return {r["code"] for r in report["refusals"]}


def test_a_sealed_archive_verifies_with_stable_capture_keys(tmp_path):
    archive = make_archive(tmp_path, seconds=1.0)
    report = arc.verify(archive)
    assert report["ok"], report["refusals"]
    assert report["recording"]["verdict"] == "accepted"
    manifest = arc.load_manifest(archive)
    index = arc.read_index(archive)
    assert manifest["index"]["messages"] == len(index) > 0
    assert index[0].key.startswith("rec-rec/")
    assert len({e.key for e in index}) == len(index)
    streams = manifest["streams"]
    assert set(streams) == {
        "left_image",
        "right_image",
        "left_camera_info",
        "right_camera_info",
        "imu",
        "clock",
    }
    assert 195 <= streams["imu"]["count"] <= 205
    assert manifest["calibration"]["sha256"] == inputs.sha256_file(CALIBRATION)
    assert manifest["evaluator_truth"]["excluded"] is True
    assert set(manifest["config_hashes"]) >= {"rig", "stereo_bridge", "model_calibration"}
    assert all(v["sha256"] for v in manifest["config_hashes"].values())
    assert "bag/bag_0.mcap" in manifest["files"] and "index.jsonl" in manifest["files"]
    # Sealing the same bag again yields the same identities, hashes and stamps.
    again = arc.scan_bag(archive, "rec-rec", inputs.load())
    assert [e.__dict__ for e in again.entries] == [e.__dict__ for e in index]


def test_missing_calibration_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    (archive / "calibration.json").unlink()
    assert "calibration_missing" in codes(arc.verify(archive))


def test_truncated_bag_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.5)
    bag = archive / "bag" / "bag_0.mcap"
    bag.write_bytes(bag.read_bytes()[:1000])
    assert "file_incomplete" in codes(arc.verify(archive))


def test_flipped_byte_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.5)
    bag = archive / "bag" / "bag_0.mcap"
    raw = bytearray(bag.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    bag.write_bytes(bytes(raw))
    assert "file_hash_mismatch" in codes(arc.verify(archive))


def test_unfinished_recorder_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3, metadata=False)
    assert "bag_incomplete" in codes(arc.verify(archive))


def test_a_corrupt_bag_cannot_be_sealed(tmp_path):
    archive = tmp_path / "rec"
    archive.mkdir()
    (archive / "calibration.json").write_bytes(CALIBRATION.read_bytes())
    from synth import write_bag

    bag = write_bag(archive / "bag", seconds=0.5)
    path = bag / "bag_0.mcap"
    path.write_bytes(path.read_bytes()[:-30])
    with pytest.raises(arc.Refused) as error:
        arc.seal(archive, _recording(), inputs.load())
    assert "bag_corrupt" in {r["code"] for r in error.value.refusals}
    assert "bag_corrupt" in codes(arc.verify(archive))


@pytest.mark.parametrize("stream", ["imu", "left_camera_info", "right_image", "clock"])
def test_missing_required_input_is_refused(tmp_path, stream):
    topic = {"clock": "/clock"}.get(stream) or TOPICS[stream]
    archive = make_archive(tmp_path, seconds=0.5, drop_topics=(topic,))
    report = arc.verify(archive)
    assert not report["ok"]
    assert {"code": "missing_required_input", "detail": f"no messages on {stream}"} in report[
        "refusals"
    ]


def test_a_flight_input_in_the_bag_is_refused(tmp_path):
    archive = make_archive(
        tmp_path,
        seconds=0.3,
        extra_topics={"/uav_1/fmu/in/vehicle_command": "px4_msgs/msg/VehicleCommand"},
    )
    assert "unexpected_topic" in codes(arc.verify(archive))


def test_camera_info_that_disagrees_with_calibration_is_refused(tmp_path):
    k = [330.0, 0.0, 320.0, 0.0, 330.0, 240.0, 0.0, 0.0, 1.0]
    archive = make_archive(tmp_path, seconds=0.3, k=k)
    assert "calibration_mismatch" in codes(arc.verify(archive))


def test_missing_or_corrupt_manifest_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    (archive / "manifest.json").write_text("{not json")
    assert codes(arc.verify(archive)) == {"manifest_corrupt"}
    (archive / "manifest.json").unlink()
    assert codes(arc.verify(archive)) == {"manifest_missing"}


def test_an_index_that_does_not_describe_the_bag_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    lines = (archive / "index.jsonl").read_text().splitlines()
    first = json.loads(lines[0])
    first["stamp_ns"] += 1
    lines[0] = json.dumps(first, separators=(",", ":"))
    (archive / "index.jsonl").write_text("\n".join(lines) + "\n")
    manifest = arc.load_manifest(archive)
    manifest["files"]["index.jsonl"]["sha256"] = inputs.sha256_file(archive / "index.jsonl")
    arc.write_json(archive / "manifest.json", manifest)
    assert "index_mismatch" in codes(arc.verify(archive))


def test_an_unlisted_file_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    (archive / "bag" / "extra.mcap").write_bytes(b"")
    assert "unexpected_file" in codes(arc.verify(archive))


def _recording() -> dict:
    return {
        "recording_id": "r",
        "kind": "other",
        "label": "",
        "created_utc": "",
        "source": {"flight": "none"},
        "recorder": {},
        "storage": {},
        "capture_window": {"start_wall_ns": 0, "stop_request_wall_ns": 0},
    }


def test_replays_assessments_and_extensions_do_not_break_the_seal(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    for d in ("replays/x", "assessments", "extensions/detector-v0"):
        (archive / d).mkdir(parents=True)
        (archive / d / "f.json").write_text("{}")
    assert arc.verify(archive)["ok"]
    ext = arc.load_manifest(archive)["extensions"]
    assert (
        ext["dir"] == "extensions" and ext["sealed"] is False and "M3-CON01" in ext["reserved_for"]
    )
