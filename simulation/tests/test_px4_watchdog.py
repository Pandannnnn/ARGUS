"""#73: the PX4 stall watchdog's parsing and restart decision (controlled checks, no PX4)."""

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_watchdog():
    spec = importlib.util.spec_from_file_location(
        "px4_watchdog", ROOT / "simulation" / "scripts" / "px4_watchdog.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module


wd = load_watchdog()

BATTERY = """
TOPIC: battery_status
 battery_status
    timestamp: 412000000 (%s seconds ago)
    voltage_v: 16.20000
    remaining: 0.98000
"""
LANDED = """
TOPIC: vehicle_land_detected
 vehicle_land_detected
    timestamp: 412000000 (0.10000 seconds ago)
    freefall: False
    ground_contact: False
    maybe_landed: False
    landed: %s
"""
STATUS = """
TOPIC: vehicle_status_v1
 vehicle_status
    timestamp: 412000000 (0.20000 seconds ago)
    armed_time: 0
    arming_state: %d
    latest_arming_reason: 0
"""


def test_parses_the_listener_output():
    assert wd.parse_age(BATTERY % "0.004000") == pytest.approx(0.004)
    assert wd.parse_age(BATTERY % "37.512000") == pytest.approx(37.512)
    assert wd.parse_landed(LANDED % "True") is True
    assert wd.parse_landed(LANDED % "False") is False
    assert wd.parse_armed(STATUS % 2) is True
    assert wd.parse_armed(STATUS % 1) is False


def test_missing_output_parses_as_unknown():
    # px4-listener prints nothing when PX4 is down or the call timed out.
    assert wd.parse_age("") is None
    assert wd.parse_landed("") is None
    assert wd.parse_armed("") is None


def test_a_battery_that_was_never_published_counts_as_stale():
    # PX4 answered, but nothing publishes battery_status (e.g. the simulator stopped).
    assert wd.parse_age("never published\n") == math.inf
    assert wd.decide(snap(age=wd.parse_age("never published\n")), 5.0) == "restart"


def test_land_detector_flags_do_not_count_as_landed():
    assert wd.parse_landed(LANDED % "False") is False  # maybe_landed: False is not landed


def trace(tmp_path: Path, *rows: dict) -> Path:
    path = tmp_path / "executor-trace.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_executor_idle_reads_the_newest_trace_row(tmp_path):
    busy = {"phase": "fly", "execution_id": "e-1"}
    idle = {"phase": "idle", "execution_id": None}
    assert wd.executor_idle(trace(tmp_path, busy, idle)) is True
    assert wd.executor_idle(trace(tmp_path, idle, busy)) is False
    assert (
        wd.executor_idle(trace(tmp_path, {"phase": "px4_failsafe", "execution_id": "e-1"})) is False
    )


def test_executor_idle_is_false_without_a_readable_trace(tmp_path):
    assert wd.executor_idle(tmp_path / "missing.jsonl") is False
    (tmp_path / "empty.jsonl").write_text("")
    assert wd.executor_idle(tmp_path / "empty.jsonl") is False
    (tmp_path / "torn.jsonl").write_text('{"phase": "idle", "exec')  # a half-written row
    assert wd.executor_idle(tmp_path / "torn.jsonl") is False


def snap(
    age: float | None = 10.0, landed: bool | None = True, armed: bool | None = False, idle=True
):
    return wd.Snapshot(battery_age_s=age, landed=landed, armed=armed, executor_idle=idle)


def test_fresh_or_unknown_battery_is_ok():
    assert wd.decide(snap(age=0.01), 5.0) == "ok"
    assert wd.decide(snap(age=5.0), 5.0) == "ok"
    assert wd.decide(snap(age=None), 5.0) == "ok"  # PX4 down or listener failed: not a stall


def test_stale_battery_restarts_only_when_landed_disarmed_and_idle():
    assert wd.decide(snap(), 5.0) == "restart"
    assert wd.decide(snap(landed=False), 5.0) == "stall_in_flight"
    assert wd.decide(snap(armed=True), 5.0) == "stall_in_flight"
    assert wd.decide(snap(idle=False), 5.0) == "stall_in_flight"
    # Unknown landed/armed state never restarts.
    assert wd.decide(snap(landed=None), 5.0) == "stall_in_flight"
    assert wd.decide(snap(armed=None), 5.0) == "stall_in_flight"


def test_records_are_strict_json():
    never = snap(age=math.inf).record()
    assert never["battery_age_s"] is None and never["battery_never_published"] is True
    json.dumps(never, allow_nan=False)
    assert snap(age=7.5).record()["battery_age_s"] == 7.5


def test_restart_needs_two_polls_and_stops_after_a_failed_recovery():
    assert wd.should_restart("restart", "restart", restarts_disabled=False)
    assert not wd.should_restart("restart", "ok", restarts_disabled=False)
    assert not wd.should_restart("restart", "stall_in_flight", restarts_disabled=False)
    assert not wd.should_restart("ok", "restart", restarts_disabled=False)
    # After a restart that did not recover, keep watching but never loop on restarts.
    assert not wd.should_restart("restart", "restart", restarts_disabled=True)
