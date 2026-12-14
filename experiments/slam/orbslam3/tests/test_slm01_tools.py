"""M2-SLM01 (#91): tools, analysis and the isolation/no-truth guards (controlled checks)."""

import json
import re
import sys
from pathlib import Path

import slm01
from argus_slam.common.runlog import RunLog

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[2]
CAL = ROOT / "simulation/models/x500_stereo/calibration.json"
sys.path.insert(0, str(ROOT / "runtime/ros2_ws/src/argus_slam/test"))

from orb_fixtures import FRAME_NS, S0, T0, Stream, make, walk  # noqa: E402

TRUTH = re.compile(r"groundtruth|ground_truth|/world/|/model/|/tf\b|/evaluation|\.ulg")


def test_wrapper_hash_and_upstream_reference(capsys):
    assert slm01.main(["wrapper-hash"]) == 0
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", capsys.readouterr().out.strip())
    names = [p.name for p in slm01.wrapper_files()]
    assert "history_probe.cpp" in names and "normalizer.py" in names and "aligner.py" in names
    assert sum(n.endswith(".patch") for n in names) == 5
    assert slm01.main(["upstream-ref"]) == 0
    assert capsys.readouterr().out.startswith("UZ-SLAMLab/ORB_SLAM3@4452a3c4ab75+5 ARGUS patches")


def test_scripts_use_no_truth_and_start_no_simulator():
    run = (HERE / "scripts/run_adapter.sh").read_text()
    offenders = [ln for ln in run.splitlines() if TRUTH.search(ln)]
    assert offenders == []
    fmu = [ln for ln in run.splitlines() if "/fmu/" in ln and not ln.lstrip().startswith("#")]
    assert fmu == [
        "  INIT_TOPIC=/uav_1/fmu/out/vehicle_local_position_v1   # PX4 sensor-derived output (ADR 0026)"
    ]
    assert "--ros-domain-id 89" in run and "bin/px4" not in run and "gz sim" not in run
    adapter = ROOT / "runtime/ros2_ws/src/argus_slam/argus_slam/orbslam3"
    for path in adapter.glob("*.py"):
        assert not TRUTH.search(path.read_text().replace(".ulg", "")), path


def test_the_node_refuses_the_crashing_full_reset():
    src = (HERE / "ros2_ws/src/argus_orbslam3_probe/src/history_probe.cpp").read_text()
    assert 'reset_kind_ == "full" && diagnostic_full_reset' in src
    assert "SignalHandlerOptions::None" in src  # final histories are published after a signal


def _synthetic_run(tmp_path: Path) -> tuple[Path, Path]:
    run, archive = tmp_path / "run", tmp_path / "archive"
    (run / "native").mkdir(parents=True)
    archive.mkdir()
    (archive / "calibration.json").write_text(CAL.read_text())
    with (archive / "index.jsonl").open("w") as f:
        for i in range(12):
            f.write(json.dumps({"stream": "left_image", "stamp_ns": T0 + i * FRAME_NS}) + "\n")
    s, norm = Stream(), make()
    lines = [
        s.native("map_created"),
        s.line(
            type="session_event",
            kind="start",
            session=S0,
            session_index=0,
            previous=None,
            native_map_id=0,
            trigger_seq=1,
            wall_ns=0,
            avail_sim_ns=0,
        ),
    ]
    lines.append(s.status(0, S0, "UNKNOWN", "OK"))
    lines += [s.pose(i, S0, 0, walk(i)) for i in range(10)]
    ba = s.native("local_ba", kf_id=1)
    lines += [
        ba,
        s.batch(
            S0,
            0,
            1,
            [(i, walk(i), 0, 0 if i == 0 else 1) for i in range(10)],
            T0 + 11 * FRAME_NS,
            [[ba["seq"], "local_ba", 1]],
        ),
    ]
    viba = s.native("inertial_ba2")
    lines += [
        viba,
        s.batch(
            S0,
            0,
            2,
            [(i, walk(i, dx=0.05 * i), 0, 0 if i == 0 else 1) for i in range(10)],
            T0 + 12 * FRAME_NS,
            [[viba["seq"], "inertial_ba2", -1]],
        ),
    ]
    end = {
        "type": "probe_end",
        "left_in": 12,
        "right_in": 12,
        "unpaired_left": 1,
        "unpaired_right": 1,
        "pending_left": 1,
        "pending_right": 1,
        "processed": 10,
    }
    out = []
    for ln in lines:
        out += norm.on_line(ln)
    with RunLog(run / "records.jsonl") as log:
        for record_type, record in out:
            log.append(record_type, record)
    native = {"poses.jsonl": [], "events.jsonl": [end], "batches.jsonl": []}
    for ln in lines:
        name = {"pose": "poses.jsonl", "batch": "batches.jsonl"}.get(ln["type"], "events.jsonl")
        native[name].insert(-1 if name == "events.jsonl" else len(native[name]), ln)
    for name, rows in native.items():
        (run / "native" / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    (run / "alignment.json").write_text(
        json.dumps({"status": "alignment_missing", "reason": "no initialization references"})
    )
    return run, archive


def test_analysis_of_a_synthetic_run(tmp_path, capsys):
    run, archive = _synthetic_run(tmp_path)
    assert slm01.main(["analyze", str(run), "--archive", str(archive)]) == 0
    r = json.loads((run / "analysis.json").read_text())
    assert r["contract"]["invalid"] == 0
    assert r["coverage"]["images_with_pose_sample"] == 10
    assert r["coverage"]["accounting"]["every_received_frame_accounted"]
    assert r["admission"]["admitted"]
    assert r["revisions"] == r["revisions"] | {"complete": 2, "incremental": 0, "order_errors": 0}
    head = r["revisions"]["native_optimizations"][0]
    assert head["cause"] == "global_optimization" and head["moved_over_1cm"] == 9
    mem = next(iter(r["memory_vs_native"].values()))
    assert mem["missing_in_memory"] == 0 and mem["max_translation_m"] < 1e-9
    assert r["resolution"]["sessions"][0]["unresolved_reason"] == "alignment_missing"
    assert r["latency"]["growth_below_one_frame_period"]
    assert "ADMITTED" in capsys.readouterr().out


def test_pass_marks_need_a_flight_log(tmp_path):
    run, _ = _synthetic_run(tmp_path)
    (run / "run-end.json").write_text(json.dumps({"orbslam3_exit": 0, "adapter_exit": 0}))
    px4 = tmp_path / "px4"
    px4.mkdir()
    (px4 / "summary.json").write_text(json.dumps({"result": "passed"}))
    (px4 / "timeline.jsonl").write_text(
        "".join(json.dumps({"wall": 100.0 + i, "armed": True}) + "\n" for i in range(5))
    )
    (px4 / "resources.jsonl").write_text(
        "".join(
            json.dumps(
                {
                    "wall": 100.0 + i,
                    "sim": {"real_time_factor": 0.95},
                    "system": {"swap_used_mb": 2, "mem_available_mb": 3000},
                }
            )
            + "\n"
            for i in range(5)
        )
    )
    assert slm01.main(["pass-marks", str(run), "--px4-run", str(px4)]) == 1  # no ulog: not shown
    marks = json.loads((run / "pass-marks.json").read_text())["marks"]
    assert not marks["flight_completes_without_px4_failsafe"]["pass"]
    assert marks["mean_gazebo_rtf_at_least_0_9"]["pass"]
    assert marks["orbslam3_keeps_up"]["pass"]
    assert marks["no_memory_crisis"]["pass"]


def _console_run(tmp_path: Path, state: str) -> tuple[Path, Path]:
    """A console run: no summary.json, a timeline without execution state, the backend DB."""

    import sqlite3

    run, _ = _synthetic_run(tmp_path)
    (run / "run-end.json").write_text(json.dumps({"orbslam3_exit": 0, "adapter_exit": 0}))
    px4 = tmp_path / "console"
    (px4 / "backend").mkdir(parents=True)
    (px4 / "ulog").mkdir()
    (px4 / "ulog" / "flight.ulg").write_bytes(b"")
    con = sqlite3.connect(px4 / "backend" / "argus.db")
    con.execute("create table executions (execution_id, state, outcome_detail, issued_at)")
    con.execute("insert into executions values ('e1', ?, null, '2026-12-06 14:34:01')", (state,))
    con.commit()
    con.close()
    rows = [{"wall": 100.0 + i, "state": None, "armed": i < 4, "landed": i >= 4} for i in range(6)]
    (px4 / "timeline.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (px4 / "resources.jsonl").write_text(
        "".join(
            json.dumps(
                {
                    "wall": 100.0 + i,
                    "sim": {"real_time_factor": 0.99},
                    "system": {"swap_used_mb": 2, "mem_available_mb": 3000},
                }
            )
            + "\n"
            for i in range(6)
        )
    )
    return run, px4


def test_pass_marks_read_a_console_runs_execution_from_its_backend(tmp_path, monkeypatch):
    import argus_replay.ulog

    monkeypatch.setattr(
        argus_replay.ulog, "assess_ulog", lambda path: {"ulog": str(path), "flight": True}
    )
    run, px4 = _console_run(tmp_path / "ok", "completed")
    assert slm01.main(["pass-marks", str(run), "--px4-run", str(px4)]) == 0
    report = json.loads((run / "pass-marks.json").read_text())
    flight = report["marks"]["flight_completes_without_px4_failsafe"]
    assert flight["pass"] and "backend executions ['completed']" in flight["evidence"]
    assert report["executions"][0]["state"] == "completed"
    # The ulog is deleted after evaluation (owner disk rule): the saved assessment is used.
    (px4 / "ulog" / "flight.ulg").unlink()
    assert slm01.main(["pass-marks", str(run), "--px4-run", str(px4)]) == 0
    flight = json.loads((run / "pass-marks.json").read_text())["marks"][
        "flight_completes_without_px4_failsafe"
    ]
    assert flight["pass"] and "saved assessment ulog-assessment.json" in flight["evidence"]
    run, px4 = _console_run(tmp_path / "failed", "failed")
    assert slm01.main(["pass-marks", str(run), "--px4-run", str(px4)]) == 1
    marks = json.loads((run / "pass-marks.json").read_text())["marks"]
    assert not marks["flight_completes_without_px4_failsafe"]["pass"]


def test_pass_marks_of_a_flight_with_no_slam(tmp_path, monkeypatch):
    """#190: with no SLAM, the three marks that do not concern ORB-SLAM3, from the SITL run."""

    import argus_replay.ulog

    monkeypatch.setattr(
        argus_replay.ulog, "assess_ulog", lambda path: {"ulog": str(path), "flight": True}
    )
    _, px4 = _console_run(tmp_path, "completed")
    out = tmp_path / "pass-marks.json"
    assert slm01.main(["pass-marks", "--px4-run", str(px4), "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert (report["slam"], report["run"]) == ("none", None)
    assert set(report["marks"]) == {
        "flight_completes_without_px4_failsafe",
        "mean_gazebo_rtf_at_least_0_9",
        "no_memory_crisis",
    }
    assert all(mark["pass"] for mark in report["marks"].values())
    assert (px4 / "ulog-assessment.json").is_file()  # kept beside the SITL run
    assert slm01.main(["pass-marks", "--px4-run", str(px4)]) == 0
    assert (px4 / "pass-marks.json").is_file()
