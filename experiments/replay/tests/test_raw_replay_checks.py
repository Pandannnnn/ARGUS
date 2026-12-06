"""M5-REP01 (#89) amendment checks: (a) failsafes, (b) no simulator freeze, (c) stop after landing."""

import pytest
from argus_replay import checks
from argus_replay.checks import Arrival

NS = 1_000_000_000
T0 = 1_800_000_000 * NS


def imu(seconds, rtf=1.0, freeze=None, stall=None, start_delay=0.2, rate=200):
    """IMU arrivals. ``freeze`` = (at, for): the simulator stops (no publishing, no sim time).
    ``stall`` = (at, for): the recorder stalls; samples queue and arrive late in a burst."""

    out = []
    period = 1 / rate
    wall = start_delay
    sim = 100.0
    while wall < seconds:
        if freeze and freeze[0] <= wall < freeze[0] + freeze[1]:
            wall = freeze[0] + freeze[1]
            continue
        recv = wall
        if stall and stall[0] <= wall < stall[0] + stall[1]:
            recv = stall[0] + stall[1]
        out.append(Arrival(T0 + int(recv * NS), int(sim * NS), T0 + int(wall * NS)))
        wall += period / rtf
        sim += period
    return out


def test_steady_real_time_passes_and_records_both_thresholds():
    r = checks.freeze_check(imu(10), T0, T0 + 10 * NS)
    assert r["passed"], r["reasons"]
    assert r["thresholds"]["max_imu_arrival_gap_s"] == 0.5
    assert r["thresholds"]["min_mean_real_time_factor"] == 0.9
    assert r["mean_real_time_factor"] == pytest.approx(1.0, abs=0.01)
    assert r["max_imu_arrival_gap_s"] < 0.01


def test_a_paused_world_fails_and_is_blamed_on_the_publisher():
    r = checks.freeze_check(imu(10, freeze=(4, 2)), T0, T0 + 10 * NS)
    assert not r["passed"]
    assert r["max_imu_arrival_gap_s"] == pytest.approx(2.0, abs=0.01)
    assert r["worst_gap"]["sim_advance_s"] < 0.01  # wall time advanced, simulation time did not
    assert "publisher stopped" in r["worst_gap"]["likely_cause"]
    assert r["mean_real_time_factor"] < 0.9


def test_a_gap_just_above_half_a_second_fails():
    assert not checks.freeze_check(imu(10, freeze=(5, 0.52)), T0, T0 + 10 * NS)["passed"]
    assert checks.freeze_check(imu(10, freeze=(5, 0.45)), T0, T0 + 10 * NS)["passed"]


def test_a_recorder_stall_fails_too_but_is_told_apart():
    r = checks.freeze_check(imu(10, stall=(3, 1.5)), T0, T0 + 10 * NS)
    assert not r["passed"]
    assert "recorder stalled" in r["worst_gap"]["likely_cause"]


def stepped(arrivals, at_s, step_s):
    """The wall clock steps by ``step_s`` at ``at_s`` (systemd-timesyncd on WSL2): every later
    arrival reads ``step_s`` off, while the simulator runs on undisturbed. Receive order is kept."""

    at, step = T0 + int(at_s * NS), int(step_s * NS)
    out = [
        Arrival(a.recv_ns + step if a.recv_ns >= at else a.recv_ns, a.stamp_ns, a.pub_ns)
        for a in arrivals
    ]
    last_before = max(a.recv_ns for a in arrivals if a.recv_ns < at)
    return out, checks.ClockStep(last_before, step, mono_ns=at - T0)


STEADY = (T0, T0 + 10 * NS, None)


def test_a_forward_clock_step_is_not_a_freeze_once_corrected():
    arrivals, step = stepped(imu(10), 4.0, 1.25)
    raw = checks.freeze_check(arrivals, T0, T0 + 10 * NS + step.delta_ns)
    assert not raw["passed"]  # uncorrected: a fake 1.25 s "freeze"
    assert raw["max_imu_arrival_gap_s"] == pytest.approx(1.25, abs=0.01)
    fixed = checks.freeze_check(
        arrivals, T0, T0 + 10 * NS + step.delta_ns, clock_steps=[step], steady_window=STEADY
    )
    assert fixed["passed"], fixed["reasons"]
    assert fixed["max_imu_arrival_gap_s"] < 0.01
    assert fixed["mean_real_time_factor"] == pytest.approx(1.0, abs=0.01)
    assert fixed["clock"]["steps"] == 1
    assert fixed["clock"]["forward_step_total_s"] == pytest.approx(1.25)


def test_a_backward_clock_step_is_not_disorder_once_corrected():
    arrivals, step = stepped(imu(10), 4.0, -0.12)
    raw = checks.freeze_check(arrivals, T0, T0 + 10 * NS + step.delta_ns)
    assert not raw["passed"]  # uncorrected: stamps look out of order when sorted by arrival
    assert any("strictly increasing" in r for r in raw["reasons"])
    fixed = checks.freeze_check(
        arrivals, T0, T0 + 10 * NS + step.delta_ns, clock_steps=[step], steady_window=STEADY
    )
    assert fixed["passed"], fixed["reasons"]
    assert fixed["clock"]["backward_step_total_s"] == pytest.approx(-0.12)


def test_a_real_freeze_still_fails_with_clock_steps_corrected():
    arrivals, step = stepped(imu(10, freeze=(6, 1)), 3.0, 1.25)
    r = checks.freeze_check(
        arrivals, T0, T0 + 10 * NS + step.delta_ns, clock_steps=[step], steady_window=STEADY
    )
    assert not r["passed"]
    assert r["max_imu_arrival_gap_s"] == pytest.approx(1.0, abs=0.01)


def test_steady_at_removes_only_earlier_steps():
    steps = [checks.ClockStep(0, 2 * NS, mono_ns=10), checks.ClockStep(0, -NS, mono_ns=20)]
    assert checks.steady_at(100 * NS, 5, steps) == 100 * NS
    assert checks.steady_at(100 * NS, 15, steps) == 98 * NS
    assert checks.steady_at(100 * NS, 25, steps) == 99 * NS


def test_a_slow_simulator_fails_the_mean_real_time_factor():
    r = checks.freeze_check(imu(10, rtf=0.8), T0, T0 + 10 * NS)
    assert not r["passed"]
    assert r["max_imu_arrival_gap_s"] < 0.5
    assert r["mean_real_time_factor"] == pytest.approx(0.8, abs=0.01)


def test_a_freeze_just_before_the_stop_request_counts():
    r = checks.freeze_check(imu(8), T0, T0 + 9 * NS)
    assert not r["passed"]
    assert r["trailing_gap_to_stop_request_s"] == pytest.approx(1.0, abs=0.01)


def test_a_freeze_after_the_stop_request_is_only_a_diagnostic():
    arrivals = imu(20, freeze=(12, 5))
    r = checks.freeze_check(arrivals, T0, T0 + 10 * NS)
    assert r["passed"]
    post = r["post_stop_diagnostic"]
    assert post["observed"] and post["freeze_seen"]
    assert post["max_imu_arrival_gap_s"] == pytest.approx(5.0, abs=0.01)


def test_the_sentinel_supplies_the_post_stop_diagnostic():
    main = [a for a in imu(20) if a.recv_ns <= T0 + 10 * NS]
    sentinel = imu(30, freeze=(11, 25))
    r = checks.freeze_check(main, T0, T0 + 10 * NS, sentinel=sentinel, observe_end_ns=T0 + 30 * NS)
    assert r["passed"]
    assert r["post_stop_diagnostic"]["source"] == "sentinel"
    assert r["post_stop_diagnostic"]["freeze_seen"]
    assert r["post_stop_diagnostic"]["silent_at_end_s"] == pytest.approx(19.0, abs=0.01)


def test_slow_discovery_beyond_the_startup_allowance_fails():
    r = checks.freeze_check(imu(10, start_delay=6), T0, T0 + 10 * NS)
    assert not r["passed"]
    assert any("first IMU arrival" in x for x in r["reasons"])


def test_no_imu_in_the_window_fails():
    assert not checks.freeze_check([], T0, T0 + 10 * NS)["passed"]


def test_thresholds_are_parameters():
    tuned = dict(checks.THRESHOLDS, max_imu_arrival_gap_s=2.5)
    r = checks.freeze_check(imu(10, freeze=(4, 2)), T0, T0 + 10 * NS, tuned)
    assert r["thresholds"]["max_imu_arrival_gap_s"] == 2.5
    assert not r["passed"]  # the pause still drags the mean real-time factor below 0.9


# --- (c) ---------------------------------------------------------------------------------------


def sample(t, armed, landed, state="started"):
    return {"wall": (T0 + t * NS) / NS, "armed": armed, "landed": landed, "state": state}


FLIGHT = [sample(t, False, True) for t in range(0, 3)]
FLIGHT += [sample(t, True, t < 5) for t in range(3, 40)]
FLIGHT += [sample(t, False, True, "completed") for t in range(40, 45)]


def test_stop_after_landing_and_disarming_passes():
    r = checks.stop_check(FLIGHT, T0, T0 + int(44.5 * NS), "dispatched", 2.0)
    assert r["passed"], r
    assert r["last_sample"]["landed"] is True and r["last_sample"]["armed"] is False


def test_stop_while_flying_fails():
    r = checks.stop_check(FLIGHT, T0, T0 + int(20.5 * NS), "dispatched", 2.0)
    assert not r["passed"]


def test_stop_with_stale_vehicle_state_fails():
    in_flight = FLIGHT[:20]  # the samples stop while the vehicle is still flying
    r = checks.stop_check(in_flight, T0, T0 + 60 * NS, "dispatched", 2.0)
    assert not r["passed"] and "old" in r["reason"]


def test_a_terminal_landed_disarmed_last_sample_may_be_old():
    # The scenario stops sampling once the execution is completed (observed in rep01-dev-2).
    r = checks.stop_check(FLIGHT, T0, T0 + 60 * NS, "dispatched", 2.0)
    assert r["passed"], r
    assert r["last_sample"]["terminal_landed_disarmed"] is True
    landed_not_terminal = FLIGHT[:-5] + [sample(t, False, True) for t in range(40, 45)]
    r = checks.stop_check(landed_not_terminal, T0, T0 + 60 * NS, "dispatched", 2.0)
    assert not r["passed"] and "old" in r["reason"]


def test_no_flight_recording_needs_an_idle_vehicle():
    idle = [sample(t, False, True) for t in range(0, 30)]
    assert checks.stop_check(idle, T0, T0 + int(29.5 * NS), "none", 2.0)["passed"]
    assert not checks.stop_check(FLIGHT, T0, T0 + int(44.5 * NS), "none", 2.0)["passed"]
    assert not checks.stop_check([], T0, T0 + 10 * NS, "none", 2.0)["passed"]


def test_a_dispatched_recording_without_an_armed_sample_fails():
    idle = [sample(t, False, True) for t in range(0, 30)]
    assert not checks.stop_check(idle, T0, T0 + int(29.5 * NS), "dispatched", 2.0)["passed"]


# --- (a) ---------------------------------------------------------------------------------------

CLEAN = {"ulog": "f.ulg", "flight": True, "failsafe": False, "flight_termination": False}


def test_flight_check_passes_a_clean_flight_and_fails_any_failsafe():
    window = (T0, T0 + 45 * NS)
    ok = checks.flight_check("dispatched", [CLEAN], FLIGHT, *window, {"result": "passed"})
    assert ok["passed"] and ok["outcome"] == "flight without PX4 failsafe"
    fs = dict(CLEAN, failsafe=True, flags_during_failsafe=["offboard_control_signal_lost"])
    bad = checks.flight_check("dispatched", [fs], FLIGHT, *window, None)
    assert not bad["passed"] and "offboard_control_signal_lost" in bad["reasons"][0]
    term = dict(CLEAN, flight_termination=True)
    assert not checks.flight_check("dispatched", [term], FLIGHT, *window, None)["passed"]


def test_flight_check_needs_a_flight_log_and_a_passing_executor():
    window = (T0, T0 + 45 * NS)
    assert not checks.flight_check("dispatched", [], FLIGHT, *window, None)["passed"]
    failed = checks.flight_check("dispatched", [CLEAN], FLIGHT, *window, {"result": "failed"})
    assert not failed["passed"]
    unreadable = checks.flight_check("dispatched", [CLEAN, {"error": "x"}], FLIGHT, *window, None)
    assert not unreadable["passed"]


def test_no_flight_recording_records_that_nothing_was_dispatched():
    idle = [sample(t, False, True) for t in range(0, 30)]
    window = (T0, T0 + 29 * NS)
    boot = dict(CLEAN, flight=False)
    ok = checks.flight_check("none", [boot], idle, *window, None)
    assert ok["passed"] and ok["outcome"] == "no flight dispatched"
    assert not checks.flight_check("none", [CLEAN], idle, *window, None)["passed"]
    assert not checks.flight_check("none", [], FLIGHT, *window, None)["passed"]
    assert not checks.flight_check("none", [], [], *window, None)["passed"]


def test_stream_diagnostics_report_rates_pairs_and_imu_bracketing():
    cams = [100 * NS + i * 50_000_000 for i in range(40)]
    imu_stamps = [100 * NS + i * 5_000_000 for i in range(400)]
    d = checks.stream_diagnostics(
        {"left_image": cams, "right_image": cams, "imu": imu_stamps},
        {"rates_hz": {"cameras": 20, "imu": 200}},
    )
    assert d["left_image"]["rate_hz"] == pytest.approx(20.0)
    assert d["imu"]["rate_hz"] == pytest.approx(200.0)
    assert d["stereo_pairs_identical_stamps"] == 40
    assert d["images_bracketed_by_imu_within_two_periods"] == "40/40"
