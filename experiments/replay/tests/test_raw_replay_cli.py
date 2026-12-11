"""M5-REP01 (#89): the command line, exit codes and the derived fault copies."""

import json

import pytest
from argus_replay import archive as arc
from argus_replay.cli import main
from synth import make_archive, write_ulog


def out_json(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def test_verify_and_inspect(tmp_path, capsys):
    archive = make_archive(tmp_path, seconds=0.3)
    assert main(["verify", str(archive)]) == 0
    assert out_json(capsys)["ok"]
    assert main(["inspect", str(archive)]) == 0
    text = capsys.readouterr().out
    assert "verdict accepted" in text and "imu" in text


@pytest.mark.parametrize(
    "fault, code",
    [
        ("truncate-bag", "file_incomplete"),
        ("flip-byte", "file_hash_mismatch"),
        ("drop-calibration", "calibration_missing"),
        ("drop-manifest", "manifest_missing"),
        ("drop-stream:imu", "missing_required_input"),
    ],
)
def test_derived_fault_copies_are_refused_and_marked(tmp_path, capsys, fault, code):
    archive = make_archive(tmp_path, seconds=0.5)
    dst = tmp_path / "fault"
    assert main(["derive-fault", str(archive), str(dst), "--fault", fault]) == 0
    report = out_json(capsys)["verify"]
    assert not report["ok"] and code in {r["code"] for r in report["refusals"]}
    assert main(["verify", str(dst)]) == 2
    capsys.readouterr()
    assert main(["replay", str(dst), "--out", str(tmp_path / "r")]) == 2
    if (dst / "record-attempt.json").exists():
        assert arc.recording_status(dst)["verdict"] == "failed"
    assert arc.verify(archive)["ok"]  # the original is untouched


def test_replay_twice_and_compare(tmp_path, capsys):
    archive = make_archive(tmp_path, seconds=0.5)
    a, b = tmp_path / "a", tmp_path / "b"
    assert main(["replay", str(archive), "--out", str(a)]) == 0
    assert main(["replay", str(archive), "--out", str(b)]) == 0
    result = json.loads((a / "replay-attempt.json").read_text())
    assert result["consumer_check"]["passed"]
    capsys.readouterr()
    assert main(["compare", str(archive), str(a), str(b)]) == 0
    assert "PASSED" in capsys.readouterr().out
    saved = sorted((archive / "replays").glob("comparison-*/comparison.json"))
    assert json.loads(saved[-1].read_text())["passed"]
    assert arc.verify(archive)["ok"]  # replay attempts never change the sealed archive


def test_replay_refusals_and_overflow_exit_codes(tmp_path, capsys):
    archive = make_archive(tmp_path, seconds=0.5)
    assert main(["replay", str(archive), "--rate", "0.5", "--out", str(tmp_path / "x")]) == 2
    assert main(["replay", str(archive), "--sink", "ros", "--ros-domain-id", "0"]) == 2
    slow = ["--queue-depth", "2", "--consumer-delay-ms", "50", "--out", str(tmp_path / "y")]
    assert main(["replay", str(archive), *slow]) == 1
    result = json.loads((tmp_path / "y" / "replay-attempt.json").read_text())
    assert result["failure"]["code"] == "buffer_overflow"


def test_check_ulog_exit_codes(tmp_path, capsys):
    clean = write_ulog(tmp_path / "clean.ulg")
    failsafe = write_ulog(tmp_path / "fs.ulg", failsafe_at=5)
    idle = write_ulog(tmp_path / "idle.ulg", flight=False)
    assert main(["check-ulog", str(idle), str(clean)]) == 0
    assert out_json(capsys)["flights"] == 1
    assert main(["check-ulog", str(idle), str(failsafe)]) == 1
    assert not out_json(capsys)["passed"]
    assert main(["check-ulog", str(idle)]) == 1  # no flight at all is not a passing flight


@pytest.mark.parametrize("fault", ["camera-blackout", "camera-dropout"])
def test_camera_fault_copies_verify_and_replay_only_as_labelled_diagnostics(
    tmp_path, capsys, fault
):
    """#91/#99: a 3–5 s camera fault on a copy, for tracking loss and reset evidence."""

    from argus_replay import cdr
    from argus_replay.mcap import McapReader
    from synth import TOPICS

    archive = make_archive(tmp_path, seconds=6.0)
    dst = tmp_path / "fault"
    assert main(["derive-fault", str(archive), str(dst), "--fault", f"{fault}:1:3"]) == 0
    derived = out_json(capsys)
    assert derived["verify"]["ok"]  # resealed: integrity holds, the content is the fault
    manifest = arc.load_manifest(dst)
    source = arc.load_manifest(archive)
    assert manifest["recording_id"] != source["recording_id"]
    assert manifest["label"].startswith(f"FAULT TEST ({fault})")
    status = arc.recording_status(dst)
    assert status["verdict"] == "failed"
    window = status["derived_fault"]["window_stamp_ns"]
    assert window[1] - window[0] == 3_000_000_000
    images = {TOPICS["left_image"], TOPICS["right_image"]}
    seen_in_window = 0
    for msg in McapReader(arc.bag_files(dst)[0]).messages():
        if msg.channel.topic not in images:
            continue
        stamp = cdr.stamp_ns(msg.data, "header")
        if window[0] <= stamp < window[1]:
            seen_in_window += 1
            size = cdr.image_info(msg.data)["data_bytes"]
            assert msg.data[-size:] == bytes(size)  # black
    assert (seen_in_window > 0) == (fault == "camera-blackout")
    assert status["derived_fault"]["affected"]["images"] == 2 * 60
    # Only a labelled diagnostic replay uses it.
    assert main(["replay", str(dst), "--out", str(tmp_path / "r")]) == 2
    capsys.readouterr()
    assert main(["replay", str(dst), "--diagnostic", "--out", str(tmp_path / "d")]) == 0
    assert arc.verify(archive)["ok"]  # the original is untouched


@pytest.mark.parametrize(
    "arg",
    [
        "camera-blackout",
        "camera-blackout:1:2",
        "camera-dropout:1:6",
        "camera-dropout:-1:4",
        "camera-blackout:x:4",
    ],
)
def test_camera_fault_duration_is_three_to_five_seconds(tmp_path, capsys, arg):
    archive = make_archive(tmp_path, seconds=0.5)
    assert main(["derive-fault", str(archive), str(tmp_path / "f"), "--fault", arg]) == 2
    assert out_json(capsys)["status"] == "refused"
    assert not (tmp_path / "f").exists()


def test_input_gap_copy_stops_camera_and_imu_and_replays_only_as_a_diagnostic(tmp_path, capsys):
    """#151: camera and IMU both stop in the window; the clock keeps running."""

    from argus_replay import cdr
    from argus_replay.mcap import McapReader
    from synth import TOPICS

    archive = make_archive(tmp_path, seconds=6.0)
    dst = tmp_path / "gap"
    assert main(["derive-fault", str(archive), str(dst), "--fault", "input-gap:1:2.5"]) == 0
    assert out_json(capsys)["verify"]["ok"]
    manifest = arc.load_manifest(dst)
    assert manifest["recording_id"] != arc.load_manifest(archive)["recording_id"]
    assert manifest["label"].startswith("FAULT TEST (input-gap): no camera or IMU messages")
    status = arc.recording_status(dst)
    assert status["verdict"] == "failed"
    lo, hi = status["derived_fault"]["window_stamp_ns"]
    assert hi - lo == 2_500_000_000
    stopped = {TOPICS[s] for s in ("left_image", "right_image", "left_camera_info", "imu")}
    stopped.add(TOPICS["right_camera_info"])
    in_window: dict[str, int] = {}
    for msg in McapReader(arc.bag_files(dst)[0]).messages():
        topic = msg.channel.topic
        stamp = cdr.stamp_ns(msg.data, "clock" if topic == "/clock" else "header")
        if lo <= stamp < hi:
            in_window[topic] = in_window.get(topic, 0) + 1
    assert not stopped & set(in_window)  # camera and IMU stopped
    assert in_window["/clock"] == 250  # the clock (100 Hz) kept running
    assert status["derived_fault"]["affected"] == {"images": 100, "camera_info": 100, "imu": 500}
    assert main(["replay", str(dst), "--out", str(tmp_path / "r")]) == 2
    capsys.readouterr()
    assert main(["replay", str(dst), "--diagnostic", "--out", str(tmp_path / "d")]) == 0
    assert arc.verify(archive)["ok"]


@pytest.mark.parametrize(
    "arg",
    [
        "input-gap",
        "input-gap:1:0.05",
        "input-gap:1:11",
        "input-gap:-1:2",
        "input-gap:1:2:1.5",
        "input-gap:1:2:-0.1",
        "input-gap:1:2:0.1:4",
        "camera-dropout:1:4:0.1",
    ],
)
def test_input_gap_duration_is_bounded(tmp_path, capsys, arg):
    archive = make_archive(tmp_path, seconds=0.5)
    assert main(["derive-fault", str(archive), str(tmp_path / "f"), "--fault", arg]) == 2
    assert out_json(capsys)["status"] == "refused"
    assert not (tmp_path / "f").exists()


def test_input_gap_imu_can_stop_before_the_camera(tmp_path, capsys):
    """#151: with an IMU lead the IMU stops first; the camera stops for the window only."""

    from argus_replay import cdr
    from argus_replay.mcap import McapReader
    from synth import TOPICS

    archive = make_archive(tmp_path, seconds=6.0)
    dst = tmp_path / "gap"
    assert main(["derive-fault", str(archive), str(dst), "--fault", "input-gap:1:2:0.2"]) == 0
    assert out_json(capsys)["verify"]["ok"]
    assert "the IMU stopping 0.2 s before the camera" in arc.load_manifest(dst)["label"]
    derived = arc.recording_status(dst)["derived_fault"]
    lo, hi = derived["window_stamp_ns"]
    assert derived["imu_window_stamp_ns"] == [lo - 200_000_000, hi]
    assert derived["affected"] == {"images": 80, "camera_info": 80, "imu": 440}
    images = imu = 0
    for msg in McapReader(arc.bag_files(dst)[0]).messages():
        stamp = cdr.stamp_ns(msg.data, "clock" if msg.channel.topic == "/clock" else "header")
        if lo - 200_000_000 <= stamp < lo:
            images += msg.channel.topic == TOPICS["left_image"]
            imu += msg.channel.topic == TOPICS["imu"]
    assert images == 4 and imu == 0  # frames still arrive while the IMU is already missing
