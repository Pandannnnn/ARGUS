"""M5-REP01 (#89): the recorder end to end, with a fake `ros2 bag record` (no ROS, no simulator)."""

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from argus_replay import archive as arc
from argus_replay import checks, inputs, record
from argus_replay.consumer import HashingConsumer, compare_attempts
from argus_replay.replay import ReplayOptions, replay
from synth import idle_sample, make_run, write_timeline, write_ulog

FAKE = Path(__file__).resolve().parent / "fake_recorder.py"
# Wall-clock checks on a shared, possibly loaded machine: relaxed but recorded thresholds, so a
# scheduler hiccup in the fake recorder cannot flake the tests; the paused case pauses for 3 s.
TOLERANT = dict(checks.THRESHOLDS, max_imu_arrival_gap_s=1.5, min_mean_real_time_factor=0.5)


def fake(*extra: str):
    def command(bag, topics):
        return [sys.executable, str(FAKE), *extra, str(bag), *topics]

    return command


def options(tmp_path, run, **kw) -> record.Options:
    base = dict(
        archive=tmp_path / "archive",
        run=run,
        flight="none",
        kind="freeze-repro",
        seconds=1.5,
        post_stop_observe_s=0.5,
        poll_s=0.05,
        thresholds=dict(TOLERANT),
    )
    return record.Options(**(base | kw))


def idle_timeline(run, stop: threading.Event):
    def loop():
        while not stop.is_set():
            write_timeline(run, [idle_sample()])
            time.sleep(0.2)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


@pytest.fixture
def run(tmp_path):
    run = make_run(tmp_path)
    stop = threading.Event()
    idle_timeline(run, stop)
    yield run
    stop.set()


def test_a_no_flight_recording_is_sealed_assessed_and_accepted(tmp_path, run):
    result = record.record(options(tmp_path, run), inputs.load(), command=fake())
    assert result["verdict"] == "accepted", result["reasons"]
    archive = tmp_path / "archive"
    c = result["checks"]
    assert c["integrity"]["ok"]
    assert c["a_flight_outcome_and_failsafes"]["outcome"] == "no flight dispatched"
    b = c["b_no_simulator_freeze"]
    assert b["passed"] and b["thresholds"]["max_imu_arrival_gap_s"] == 1.5
    assert b["thresholds"]["min_mean_real_time_factor"] == 0.5
    assert checks.THRESHOLDS["max_imu_arrival_gap_s"] == 0.5  # the contract defaults
    assert checks.THRESHOLDS["min_mean_real_time_factor"] == 0.9
    assert b["post_stop_diagnostic"]["source"] == "sentinel"
    assert c["c_stopped_after_landing_or_idle"]["passed"]
    assert result["stop"]["reason"] == "seconds"
    assert result["stop"]["recorder"]["signal"] == "SIGINT"
    assert result["thresholds"] == TOLERANT
    saved = json.loads((archive / "record-attempt.json").read_text())
    assert saved["attempt_id"] == result["attempt_id"] != saved["recording_id"]
    assert (archive / "record-attempt.md").read_text().startswith("# Recording attempt")
    assert arc.verify(archive)["ok"]
    manifest = arc.load_manifest(archive)
    assert manifest["source"]["env"]["vehicle"] == "x500_stereo"
    assert manifest["recorder"]["command"][1] == str(FAKE)
    assert (archive / "sentinel" / "bag_0.mcap").exists()
    # The accepted recording replays.
    out = tmp_path / "replay"
    out.mkdir()
    r = replay(archive, HashingConsumer(out), ReplayOptions(), out_dir=out)
    assert r["status"] == "completed"


def test_a_paused_world_fails_check_b_and_is_kept_but_never_replayed(tmp_path, run):
    opts = options(tmp_path, run, seconds=4.5, kind="paused-negative")
    result = record.record(
        opts, inputs.load(), command=fake("--pause-at", "0.8", "--pause-for", "3.0")
    )
    assert result["verdict"] == "failed"
    b = result["checks"]["b_no_simulator_freeze"]
    assert not b["passed"] and b["max_imu_arrival_gap_s"] > 2.5
    assert "publisher stopped" in b["worst_gap"]["likely_cause"]
    assert any(r.startswith("(b)") for r in result["reasons"])
    archive = tmp_path / "archive"
    assert arc.verify(archive)["ok"]  # intact, retained, but marked failed
    assert arc.recording_status(archive)["verdict"] == "failed"
    out = tmp_path / "replay"
    out.mkdir()
    r = replay(archive, HashingConsumer(out), ReplayOptions(), out_dir=out)
    assert r["status"] == "refused"


def test_a_flight_recording_stops_after_landing_and_checks_the_ulog(tmp_path):
    run = make_run(tmp_path)
    stop = threading.Event()

    def flight():
        # The flight starts once the recorder runs, so a slow recorder start cannot shrink the
        # capture window to a few samples (that made this test flaky).
        bag = tmp_path / "archive" / "bag"
        while not bag.exists() and not stop.is_set():
            write_timeline(run, [{"wall": time.time(), "armed": False, "landed": True}])
            time.sleep(0.05)
        t0 = time.time()
        while not stop.is_set():
            dt = time.time() - t0
            armed = 0.3 <= dt < 1.2
            write_timeline(
                run, [{"wall": time.time(), "armed": armed, "landed": not (0.5 <= dt < 1.0)}]
            )
            if dt > 0.4 and not (run / "px4-rootfs/log/2026-12-05/10_00_00.ulg").exists():
                write_ulog(run / "px4-rootfs/log/2026-12-05/10_00_00.ulg")
            time.sleep(0.1)

    threading.Thread(target=flight, daemon=True).start()
    try:
        opts = options(
            tmp_path,
            run,
            flight="dispatched",
            kind="development",
            seconds=None,
            stop_after_landing=True,
            after_landing_s=0.3,
            max_seconds=10,
        )
        result = record.record(opts, inputs.load(), command=fake())
    finally:
        stop.set()
    assert result["stop"]["reason"] == "landed_and_disarmed"
    assert result["verdict"] == "accepted", result["reasons"]
    a = result["checks"]["a_flight_outcome_and_failsafes"]
    assert a["outcome"] == "flight without PX4 failsafe"
    assert [u["flight"] for u in a["ulogs"]] == [True]
    assert result["checks"]["c_stopped_after_landing_or_idle"]["passed"]


def test_a_flight_with_a_px4_failsafe_is_not_accepted(tmp_path):
    run = make_run(tmp_path)
    stop = threading.Event()
    threading.Thread(target=lambda: _flying_then_landed(run, stop), daemon=True).start()
    write_ulog(run / "px4-rootfs/log/2026-12-05/11_00_00.ulg", failsafe_at=8)
    try:
        opts = options(
            tmp_path,
            run,
            flight="dispatched",
            kind="development",
            seconds=None,
            stop_after_landing=True,
            after_landing_s=0.2,
            max_seconds=10,
        )
        result = record.record(opts, inputs.load(), command=fake())
    finally:
        stop.set()
    assert result["verdict"] == "failed"
    assert any("PX4 failsafe" in r for r in result["reasons"])


def _flying_then_landed(run, stop):
    t0 = time.time()
    while not stop.is_set():
        dt = time.time() - t0
        write_timeline(run, [{"wall": time.time(), "armed": dt < 1.0, "landed": dt >= 0.9}])
        time.sleep(0.1)


def test_stopping_a_flight_recording_by_time_fails_check_c(tmp_path):
    run = make_run(tmp_path)
    write_ulog(run / "px4-rootfs/log/2026-12-05/12_00_00.ulg")
    stop = threading.Event()

    def flying():
        while not stop.is_set():
            write_timeline(run, [{"wall": time.time(), "armed": True, "landed": False}])
            time.sleep(0.1)

    threading.Thread(target=flying, daemon=True).start()
    try:
        opts = options(tmp_path, run, flight="dispatched", kind="development", seconds=1.0)
        result = record.record(opts, inputs.load(), command=fake())
    finally:
        stop.set()
    assert result["verdict"] == "failed"
    assert not result["checks"]["c_stopped_after_landing_or_idle"]["passed"]


def test_a_recorder_that_ignores_sigint_is_escalated(tmp_path, run, monkeypatch):
    import signal

    monkeypatch.setattr(
        record, "STOP_ESCALATION", ((signal.SIGINT, 0.5), (signal.SIGTERM, 5), (signal.SIGKILL, 5))
    )
    opts = options(tmp_path, run, seconds=1.0, sentinel=False)
    result = record.record(opts, inputs.load(), command=fake("--ignore-sigint"))
    assert result["stop"]["recorder"]["signal"] == "SIGTERM"
    assert result["verdict"] == "accepted", result["reasons"]


def test_a_recorder_that_dies_fails_the_recording(tmp_path, run):
    def broken(bag, topics):
        return [sys.executable, "-c", "import sys; sys.exit(3)"]

    result = record.record(options(tmp_path, run), inputs.load(), command=broken)
    assert result["verdict"] == "failed"
    assert result["stop"]["reason"] == "recorder_exited"
    assert any("bag_missing" in r for r in result["reasons"])


def test_a_zstd_compressed_recording_is_accepted_and_replays_identically(tmp_path, run):
    result = record.record(options(tmp_path, run), inputs.load(), command=fake("--zstd"))
    assert result["verdict"] == "accepted", result["reasons"]
    assert result["storage"]["mode"] == "disk"
    assert result["storage"]["compression"] == record.COMPRESSION_PRESET == "zstd_fast"
    archive = tmp_path / "archive"
    entries = arc.read_index(archive)
    assert entries and all(e.compression == "zstd" for e in entries)
    out = tmp_path / "replay"
    out.mkdir()
    # Tolerate a loaded test machine (as the replay tests do); recorded in the result.
    r = replay(archive, HashingConsumer(out), ReplayOptions(max_lateness_s=1.0), out_dir=out)
    assert r["status"] == "completed", r


def test_the_recorder_writes_zstd_chunks_and_ram_is_refused(tmp_path, run):
    cmd = record.ros2_bag_record(tmp_path / "bag", ["/a"])
    assert cmd[cmd.index("--storage-preset-profile") + 1] == "zstd_fast"
    with pytest.raises(ValueError, match="RAM"):
        record.record(options(tmp_path, run, storage="ram"), inputs.load(), command=fake())
    assert not (tmp_path / "archive").exists()


def test_a_full_host_drive_refuses_before_recording(tmp_path, run, monkeypatch):
    monkeypatch.setattr(record, "HOST_RESERVE_BYTES", 1 << 62)
    opts = options(tmp_path, run, host_free_path=tmp_path)
    with pytest.raises(arc.Refused) as error:
        record.record(opts, inputs.load(), command=fake())
    assert error.value.refusals[0]["code"] == "insufficient_space"
    assert not (tmp_path / "archive").exists()


def test_refusals_before_recording(tmp_path, run):
    (tmp_path / "archive").mkdir()
    with pytest.raises(FileExistsError):
        record.record(options(tmp_path, run), inputs.load(), command=fake())
    os.rmdir(tmp_path / "archive")
    (run / "calibration.json").unlink()
    with pytest.raises(arc.Refused) as error:
        record.record(options(tmp_path, run), inputs.load(), command=fake())
    assert error.value.refusals[0]["code"] == "calibration_missing"
    with pytest.raises(ValueError):
        record.record(
            options(tmp_path, run, flight="none", stop_after_landing=True, seconds=None),
            inputs.load(),
            command=fake(),
        )


def test_the_capture_window_starts_once_the_rig_topics_exist(tmp_path, run):
    seen = iter([set(), {"/clock"}, set(inputs.load().topics()) | {"/rosout"}])
    opts = options(tmp_path, run, seconds=1.0, wait_for_topics_s=10, sentinel=False)
    result = record.record(opts, inputs.load(), command=fake(), topic_lister=lambda: next(seen))
    assert result["waited_for_topics_s"] >= 2.0
    assert result["verdict"] == "accepted", result["reasons"]


def test_topics_that_never_appear_refuse_the_recording(tmp_path, run):
    opts = options(tmp_path, run, wait_for_topics_s=1.5)
    with pytest.raises(arc.Refused) as error:
        record.record(opts, inputs.load(), command=fake(), topic_lister=lambda: {"/clock"})
    assert error.value.refusals[0]["code"] == "missing_required_input"
    assert not (tmp_path / "archive").exists()


def test_the_recorder_stops_on_sigint_even_when_started_with_sigint_ignored(tmp_path):
    # A non-interactive shell starts background jobs with SIGINT ignored; children inherit it.
    import signal

    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        child = record.Process(
            [sys.executable, "-c", "import time; time.sleep(30)"], tmp_path / "c.log"
        )
    finally:
        signal.signal(signal.SIGINT, previous)
    os.killpg(child.proc.pid, signal.SIGINT)
    assert child.proc.wait(5) != 0


def replay_and_compare(archive: Path) -> None:
    attempts = []
    for n in (1, 2):
        out = archive / "replays" / f"inprocess-{n}"
        out.mkdir(parents=True)
        assert replay(archive, HashingConsumer(out), ReplayOptions(), out_dir=out)["status"] == (
            "completed"
        )
        attempts.append(out)
    c = compare_attempts(archive, attempts)
    assert c["passed"]
    (archive / "replays" / "comparison-1").mkdir()
    (archive / "replays" / "comparison-1" / "comparison.json").write_text(json.dumps(c))


def test_prune_deletes_the_bag_keeps_the_evidence_and_refuses_replay(tmp_path, run):
    result = record.record(options(tmp_path, run), inputs.load(), command=fake("--zstd"))
    assert result["verdict"] == "accepted", result["reasons"]
    archive = tmp_path / "archive"
    with pytest.raises(arc.Refused) as early:
        arc.prune(archive, "test")
    assert early.value.refusals[0]["code"] == "not_replayed"
    assert list((archive / "bag").glob("*.mcap"))
    replay_and_compare(archive)
    sealed = arc.load_manifest(archive)["files"]["bag/bag_0.mcap"]
    pruned = arc.prune(archive, "test")
    assert pruned["deleted"] == [
        {
            "file": "bag/bag_0.mcap",
            "bytes": sealed["bytes"],
            "sealed_bytes": sealed["bytes"],
            "sealed_sha256": sealed["sha256"],
        }
    ]
    assert not list((archive / "bag").glob("*.mcap"))
    for kept in ("manifest.json", "index.jsonl", "record-attempt.json", "calibration.json"):
        assert (archive / kept).exists()
    v = arc.verify(archive)
    assert not v["ok"] and v["refusals"][0]["code"] == "bag_pruned"
    out = tmp_path / "replay"
    out.mkdir()
    r = replay(archive, HashingConsumer(out), ReplayOptions(), out_dir=out)
    assert r["status"] == "refused"
    assert [x["code"] for x in r["refusals"]] == ["bag_pruned"]


def test_the_clock_watch_logs_forward_steps_of_the_wall_clock():
    mono = {"t": 0}
    wall_offset = {"t": 1_000 * 10**9}

    def mono_ns():
        mono["t"] += 10_000_000  # 10 ms per read
        return mono["t"]

    def wall_ns():
        return mono["t"] + wall_offset["t"]

    watch = record.ClockWatch(every_s=0.001, wall=wall_ns, mono=mono_ns)
    watch.start()
    time.sleep(0.05)
    wall_offset["t"] += 1_250_000_000  # timesyncd steps the clock forward
    time.sleep(0.05)
    steps = watch.stop()
    assert len(steps) == 1
    assert abs(steps[0]["delta_ns"] - 1_250_000_000) < 20_000_000


def test_a_failed_recording_can_be_pruned_once_assessed(tmp_path, run):
    result = record.record(options(tmp_path, run), inputs.load(), command=fake("--zstd"))
    archive = tmp_path / "archive"
    attempt = json.loads((archive / "record-attempt.json").read_text())
    attempt["verdict"] = "failed"
    (archive / "record-attempt.json").write_text(json.dumps(attempt))
    assert result["verdict"] == "accepted"  # the test marks it failed afterwards
    assert arc.prune(archive, "failed recording, kept as evidence")["deleted"]
