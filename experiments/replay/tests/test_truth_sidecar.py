"""M2-EVL01 (#100): the evaluator-only true path, sealed beside a recording (no ROS, no simulator)."""

import json
import math
import os
import stat
import threading
import time

import pytest
from argus_replay import archive as arc
from argus_replay import inputs, record, truth_sidecar
from argus_replay.consumer import HashingConsumer
from argus_replay.replay import ReplayOptions, replay
from synth import make_run, write_timeline, write_truth_ulog
from test_raw_replay_record import fake, options

ULOG = "px4-rootfs/log/2026-12-10/10_00_00.ulg"


def hover(t_s: float):
    """At the world origin, climbing to 5 m between 2 and 7 s, heading east (FRD yaw 90°)."""

    up = min(5.0, max(0.0, t_s - 2.0))
    return (0.0, 0.0, -up), (math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4))


def fly(run, stop, tmp_path, with_truth=True):
    """A flight that starts once the recorder runs, with a flight log written mid-flight."""

    bag = tmp_path / "replay" / "rec" / "bag"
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
        if dt > 0.4 and not (run / ULOG).exists():
            write_truth_ulog(run / ULOG, hover, 0.0, 10.0, with_truth=with_truth)
        time.sleep(0.1)


def record_flight(tmp_path, with_truth_topics=True, **kw):
    run = make_run(tmp_path)
    (tmp_path / "replay").mkdir()
    stop = threading.Event()
    threading.Thread(target=fly, args=(run, stop, tmp_path, with_truth_topics), daemon=True).start()
    try:
        opts = options(
            tmp_path,
            run,
            archive=tmp_path / "replay" / "rec",
            flight="dispatched",
            kind="development",
            seconds=None,
            stop_after_landing=True,
            after_landing_s=0.3,
            max_seconds=10,
            with_truth=True,
            **kw,
        )
        return record.record(opts, inputs.load(), command=fake())
    finally:
        stop.set()


def test_the_true_path_is_sealed_beside_the_archive_and_the_manifest_keeps_only_its_hash(
    tmp_path,
):
    result = record_flight(tmp_path)
    assert result["verdict"] == "accepted", result["reasons"]
    archive = tmp_path / "replay" / "rec"
    side = tmp_path / "evaluation" / "truth" / "rec"  # default: beside the replay folder
    assert sorted(p.name for p in side.iterdir()) == [
        "px4-reference.jsonl",
        "true-path.json",
        "true-path.jsonl",
    ]
    meta = json.loads((side / "true-path.json").read_text())
    manifest = arc.load_manifest(archive)
    assert manifest["evaluator_truth"]["sidecar_sha256"] == truth_sidecar._sha256(
        side / "true-path.json"
    )
    assert meta["recording_id"] == manifest["recording_id"] and meta["evaluator_only"]
    assert meta["true_path"]["samples"] == 501 and meta["true_path"]["with_attitude"] == 501
    # The archive names no sidecar file, path or truth topic: only the hash. (The manifest's
    # allowlist does list the refused topic patterns, such as "groundtruth".)
    for name in ("manifest.json", "record-attempt.json", "index.jsonl"):
        text = (archive / name).read_text()
        for word in ("true-path", "evaluation/truth", "_groundtruth", str(side)):
            assert word not in text, (name, word)
    assert result["truth_sidecar"]["status"] == "written"
    assert set(result["truth_sidecar"]) == {
        "status",
        "sha256",
        "samples",
        "reference_samples",
        "sources",
    }
    # Sealed: read-only, and the archive itself still verifies on its own.
    for p in side.iterdir():
        assert not os.stat(p).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    assert arc.verify(archive)["ok"]
    # The true path is the world pose; the reference is PX4's estimate, kept apart.
    first = json.loads((side / "true-path.jsonl").read_text().splitlines()[0])
    assert first["ned_m"] == [0.0, 0.0, 0.0] and first["q_ned_frd_wxyz"][0] == pytest.approx(
        math.cos(math.pi / 4)
    )
    assert "reference" in meta["px4_reference"]["label"]


def test_replay_and_verify_never_read_the_true_path(tmp_path):
    result = record_flight(tmp_path)
    assert result["verdict"] == "accepted", result["reasons"]
    archive = tmp_path / "replay" / "rec"
    side = tmp_path / "evaluation" / "truth" / "rec"
    os.chmod(side, 0)  # nothing may even list it
    try:
        assert arc.verify(archive)["ok"]
        out = tmp_path / "attempt"
        r = replay(archive, HashingConsumer(out), ReplayOptions(max_lateness_s=1.0), out_dir=out)
        assert r["status"] == "completed"
    finally:
        os.chmod(side, stat.S_IRWXU)


def test_a_flight_log_without_the_true_pose_fails_the_requested_recording(tmp_path):
    result = record_flight(tmp_path, with_truth_topics=False)
    assert result["verdict"] == "failed"
    assert result["truth_sidecar"]["status"] == "failed"
    assert any(r.startswith("(truth)") for r in result["reasons"])
    assert "sidecar_sha256" not in arc.load_manifest(tmp_path / "replay" / "rec")["evaluator_truth"]


def test_refusals_before_recording(tmp_path):
    run = make_run(tmp_path)
    base = dict(archive=tmp_path / "replay" / "rec", with_truth=True)
    with pytest.raises(ValueError, match="dispatched"):
        record.record(options(tmp_path, run, **base), inputs.load(), command=fake())
    flight = dict(base, flight="dispatched", seconds=None, stop_after_landing=True)
    (tmp_path / "evaluation" / "truth" / "rec").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        record.record(options(tmp_path, run, **flight), inputs.load(), command=fake())
    elsewhere = dict(flight, archive=tmp_path / "somewhere" / "rec")
    with pytest.raises(ValueError, match="sidecar root"):
        record.record(options(tmp_path, run, **elsewhere), inputs.load(), command=fake())
    assert not (tmp_path / "replay" / "rec").exists()


def test_the_sidecar_is_never_inside_the_archive(tmp_path):
    archive = tmp_path / "replay" / "rec"
    archive.mkdir(parents=True)
    log = write_truth_ulog(tmp_path / "f.ulg", hover, 0.0, 2.0)
    with pytest.raises(truth_sidecar.TruthError, match="inside the archive"):
        truth_sidecar.write(archive, "r", [log], root=archive, stable_s=0.0)


def test_px4_origin_and_simulator_reference_are_kept_for_the_frame(tmp_path):
    archive = tmp_path / "replay" / "rec"
    log = write_truth_ulog(
        tmp_path / "f.ulg", hover, 0.0, 2.0, px4_origin_offset_ned=(1.0, 2.0, 0.0)
    )
    out = truth_sidecar.write(archive, "r", [log], stable_s=0.0)
    meta = json.loads((tmp_path / "evaluation/truth/rec/true-path.json").read_text())
    assert out["sha256"].startswith("sha256:")
    assert meta["truth_geodetic"]["vehicle_ned_m_at_reference"] == [0.0, 0.0, 0.0]
    assert meta["px4_local_origin"]["lat_deg"] > meta["truth_geodetic"]["lat_deg"]
    assert meta["px4_local_origin"]["changes"] == []
