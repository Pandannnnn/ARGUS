"""Executor flight logic against a controlled PX4 adapter (not real flight evidence)."""

import math
from datetime import timedelta

import pytest
from argus_executor.flight import Command, Phase
from conftest import RUN_ID, WALL, command, make_flight, reasons, route, run, states


def accept(journal, cmd, sim_ns=1):
    assert journal.accept(cmd, RUN_ID, sim_ns)
    return cmd


def arm_requested(outputs):
    return any(Command.OFFBOARD_AND_ARM in o.commands for o in outputs)


def test_flies_the_route_at_the_approved_speed_and_lands(journal, px4):
    cmd = accept(journal, command(speed=2.0))
    flight = make_flight(journal)
    outputs = run(flight, px4)
    assert states(journal) == ["received", "started", "completed"]
    assert px4.landed and not px4.armed
    assert math.dist(px4.position[:2], (0, 0)) < 0.5  # the route returns to the origin
    # The fake PX4 could do 8 m/s; the carrot holds it to the cruise speed.
    assert max(px4.speeds) <= 2.0 + 0.5
    reached = {tuple(round(c) for c in o.setpoint[:2]) for o in outputs if o.setpoint}
    for waypoint in cmd["plan"]["waypoints"]:
        assert (
            round(waypoint["position"]["east_m"]),
            round(waypoint["position"]["north_m"]),
        ) in reached
    assert journal.get(cmd["execution_id"]).terminal


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"expires": WALL - timedelta(seconds=1)}, "expired"),
        ({"uav": "uav-2"}, "not for uav-1"),
        ({"speed": 6.0}, "exceeds this vehicle's 5"),
        ({"waypoints": route((0, 0), up=40.0)}, "altitude 40"),
    ],
)
def test_local_command_checks_fail_without_arming(journal, px4, change, problem):
    accept(journal, command(**change))
    outputs = run(make_flight(journal), px4)
    assert states(journal) == ["received", "failed"]
    assert problem in reasons(journal)[-1]
    assert not arm_requested(outputs) and not px4.armed


@pytest.mark.parametrize(
    ("vehicle", "problem"),
    [
        ({"battery_pct": 30.0}, "battery 30.0 % is below 50"),
        ({"position": (4.0, 0.0, 0.0)}, "4.0 m from the launch origin"),
        ({"preflight_ok": False}, "pre-flight"),
        ({"failsafe": True}, "failsafe"),
        ({"armed": True}, "not landed and disarmed"),
    ],
)
def test_local_vehicle_checks_fail_without_arming(journal, px4, vehicle, problem):
    for key, value in vehicle.items():
        setattr(px4, key, value)
    accept(journal, command())
    outputs = run(make_flight(journal), px4, ticks=200)
    assert states(journal) == ["received", "failed"]
    assert problem in reasons(journal)[-1]
    assert not arm_requested(outputs)


def test_abort_before_takeoff_never_arms(journal, px4):
    cmd = accept(journal, command())
    journal.set_abort(cmd["execution_id"], "return_home")
    outputs = run(make_flight(journal), px4, abort=lambda t: "return_home")
    assert states(journal) == ["received", "aborted"]
    assert not arm_requested(outputs)


def test_abort_return_home_flies_back_and_reports_aborted(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    run(
        flight,
        px4,
        until=lambda p, f: f.phase is Phase.FLY and math.dist(p.position[:2], (0, 0)) > 8,
    )
    assert flight.phase is Phase.FLY
    run(flight, px4, abort=lambda t: "return_home")
    assert states(journal) == ["received", "started", "aborted"]
    assert math.dist(px4.position[:2], (0, 0)) < 1.0 and px4.landed and not px4.armed
    assert max(px4.speeds) <= 2.5


def test_abort_land_here_lands_in_place(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    run(
        flight,
        px4,
        until=lambda p, f: f.phase is Phase.FLY and math.dist(p.position[:2], (0, 0)) > 8,
    )
    where = px4.position[:2]
    run(flight, px4, abort=lambda t: "land_here")
    assert states(journal) == ["received", "started", "aborted"]
    assert math.dist(px4.position[:2], where) < 0.5 and px4.landed


def test_link_loss_with_return_policy_comes_home_and_fails(journal, px4):
    accept(journal, command(policy="return_to_launch"))
    flight = make_flight(journal)
    run(
        flight,
        px4,
        until=lambda p, f: f.phase is Phase.FLY and math.dist(p.position[:2], (0, 0)) > 8,
    )
    run(flight, px4, link=lambda t: False)
    assert states(journal) == ["received", "started", "failed"]
    assert reasons(journal)[-1] == "ground link lost; returned to launch"
    assert math.dist(px4.position[:2], (0, 0)) < 1.0 and px4.landed


def test_link_loss_with_complete_policy_finishes_the_route(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    run(
        flight,
        px4,
        until=lambda p, f: f.phase is Phase.FLY and math.dist(p.position[:2], (0, 0)) > 8,
    )
    run(flight, px4, link=lambda t: False)
    assert states(journal) == ["received", "started", "completed"]


def test_px4_failsafe_stops_commanding_and_reports_failed(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    run(flight, px4, until=lambda p, f: f.phase is Phase.FLY and p.position[2] > 4)
    px4.nav, px4.failsafe = "land", True  # e.g. low-battery land
    outputs = run(flight, px4)
    assert all(o.setpoint is None and not o.commands for o in outputs)
    assert states(journal) == ["received", "started", "failed"]
    assert "PX4 left offboard (nav_state 18)" in reasons(journal)[-1]


def test_restart_mid_flight_returns_home_and_never_flies_again(journal, px4):
    cmd = accept(journal, command())
    first = make_flight(journal)
    run(
        first,
        px4,
        until=lambda p, f: f.phase is Phase.FLY and math.dist(p.position[:2], (0, 0)) > 8,
    )
    # The process dies: setpoints stop and PX4 falls back to hold.
    px4.apply(type("Nothing", (), {"setpoint": None, "commands": []})())
    assert px4.nav == "hold" and not px4.landed
    second = make_flight(journal)  # a new process reading the same journal
    run(second, px4)
    assert states(journal) == ["received", "started", "failed"]
    assert reasons(journal)[-1] == "executor restarted mid-flight; returned to launch"
    assert math.dist(px4.position[:2], (0, 0)) < 1.0 and px4.landed
    assert journal.active() is None and journal.get(cmd["execution_id"]).terminal


def test_restart_before_takeoff_continues_the_same_execution(journal, px4):
    accept(journal, command())
    first = make_flight(journal)
    run(first, px4, ticks=8)  # dies while priming, still on the ground
    assert not px4.armed
    run(make_flight(journal), px4)
    assert states(journal) == ["received", "started", "completed"]


def test_restart_after_landing_reports_failed_without_flying(journal, px4):
    accept(journal, command())
    first = make_flight(journal)
    run(first, px4, until=lambda p, f: f.phase is Phase.FLY and p.position[2] > 4)
    px4.nav = "land"  # PX4 lands it while the executor is down
    for _ in range(100):
        px4.apply(type("Nothing", (), {"setpoint": None, "commands": []})())
    assert px4.landed and not px4.armed
    outputs = run(make_flight(journal), px4)
    assert states(journal) == ["received", "started", "failed"]
    assert "restarted mid-flight" in reasons(journal)[-1]
    assert not arm_requested(outputs)


def test_duplicate_delivery_is_recognized(journal):
    cmd = command()
    assert journal.accept(cmd, RUN_ID, 1)
    assert not journal.accept(cmd, RUN_ID, 2)
    assert states(journal) == ["received"]


def test_check_waits_for_the_first_battery_message(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    battery = px4.battery_pct
    px4.battery_pct = None  # a just-started executor has not heard PX4's 1 Hz battery yet
    run(flight, px4, ticks=30)
    assert states(journal) == ["received"] and flight.phase.value == "check"
    px4.battery_pct = battery
    run(flight, px4)
    assert states(journal) == ["received", "started", "completed"]


def test_no_battery_message_fails_after_the_wait(journal, px4):
    accept(journal, command())
    px4.battery_pct = None
    run(make_flight(journal), px4, ticks=300)
    assert states(journal) == ["received", "failed"]
    assert reasons(journal)[-1] == "no PX4 battery within the wait"


def test_the_setpoint_waits_for_a_vehicle_that_fell_behind(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    run(
        flight,
        px4,
        until=lambda p, f: f.phase is Phase.FLY and math.dist(p.position[:2], (0, 0)) > 6,
    )
    held = flight.carrot.position
    behind = (held[0] + 3.0, held[1] + 3.0, held[2])  # ≈ 4.2 m back, beyond the 2.5 m leash
    vehicle = px4.vehicle()
    lagging = type(vehicle)(**{**vehicle.__dict__, "position": behind})
    output = flight.tick(lagging, WALL, True, None)
    assert output.setpoint == held  # paused, not running away


def test_after_a_flight_px4_is_put_in_hold_so_the_next_mission_can_start(journal, px4):
    accept(journal, command())
    flight = make_flight(journal)
    run(flight, px4)
    assert states(journal) == ["received", "started", "completed"]
    for _ in range(30):  # idle ticks after the flight
        px4.apply(flight.tick(px4.vehicle(), WALL, True, None))
    assert px4.nav == "hold" and px4.preflight_ok
    second = accept(journal, command())
    run(flight, px4)
    assert journal.get(second["execution_id"]).state == "completed"
