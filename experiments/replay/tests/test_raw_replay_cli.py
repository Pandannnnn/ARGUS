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
