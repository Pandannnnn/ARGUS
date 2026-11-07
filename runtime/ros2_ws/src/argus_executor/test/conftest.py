"""Controlled PX4 adapter and command fixtures for the executor tests (no ROS needed)."""

import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from argus_executor.flight import Command, Flight, Limits, Vehicle
from argus_executor.journal import Journal

TICK_NS = 100_000_000
WALL = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
RUN_ID = "3039a030-7661-414f-bf05-7fdc0f4fd963"


def route(*points, up=5.0):
    return [
        {"position": {"frame_id": "mission_enu", "east_m": e, "north_m": n, "up_m": up}}
        for e, n in points
    ]


def command(
    *,
    uav="uav-1",
    waypoints=None,
    speed=2.0,
    policy="complete_approved_route",
    expires=WALL + timedelta(minutes=10),
):
    execution_id = str(uuid.uuid4())
    plan = {
        "schema_version": 1,
        "plan_id": str(uuid.uuid4()),
        "plan_version": 1,
        "mission_id": str(uuid.uuid4()),
        "authorization_revision": 1,
        "authorization_hash": "sha256:" + "a" * 64,
        "uav_id": uav,
        "task_class": "zone_survey",
        "waypoints": waypoints or route((0, 0), (-10, -8), (10, -8), (10, -4), (-10, -4), (0, 0)),
        "cruise_speed_m_s": speed,
    }
    return {
        "schema_version": 1,
        "execution_id": execution_id,
        "mission_id": plan["mission_id"],
        "uav_id": uav,
        "authorization_revision": 1,
        "authorization_hash": plan["authorization_hash"],
        "interruption_policy": policy,
        "plan": plan,
        "issued_at": (WALL - timedelta(seconds=5)).isoformat(),
        "expires_at": expires.isoformat(),
    }


@dataclass
class FakePx4:
    """Point-mass PX4: follows setpoints in offboard (up to 8 m/s, faster than any plan),
    arms after ≥ 1 s of setpoints, lands at 1 m/s on LAND and disarms 1 s after touchdown."""

    position: tuple[float, float, float] = (0.4, -0.3, 0.0)
    armed: bool = False
    nav: str = "posctl"
    battery_pct: float = 95.0
    preflight_ok: bool = True
    failsafe: bool = False
    max_speed: float = 8.0
    sim_ns: int = 1_000_000_000
    streamed_ticks: int = 0
    landed_at: int | None = None
    selected: str = "posctl"
    """The mode the operator/executor last selected (PX4 returns to it after landing)."""
    speeds: list[float] = field(default_factory=list)
    arm_requests: int = 0
    setpoint: tuple[float, float, float] | None = None

    @property
    def landed(self) -> bool:
        return self.position[2] <= 0.05

    def vehicle(self) -> Vehicle:
        return Vehicle(
            sim_ns=self.sim_ns,
            position=self.position,
            armed=self.armed,
            landed=self.landed,
            offboard=self.nav == "offboard",
            nav_state={"offboard": 14, "land": 18, "hold": 4, "posctl": 2}[self.nav],
            preflight_ok=self.preflight_ok,
            failsafe=self.failsafe,
            battery_pct=self.battery_pct,
        )

    def apply(self, output) -> None:
        dt = TICK_NS / 1e9
        if output.setpoint is not None:
            self.streamed_ticks += 1
            self.setpoint = output.setpoint
        elif self.nav == "offboard":
            self.streamed_ticks = 0
            if self.armed:
                self.nav = "hold"  # offboard loss failsafe (PX4 only does this when armed)
        for command in output.commands:
            if command is Command.OFFBOARD_AND_ARM:
                self.arm_requests += 1
                if self.streamed_ticks >= 10:
                    self.nav, self.armed, self.selected = "offboard", True, "offboard"
            elif command is Command.LAND:
                self.nav = "land"
            elif command is Command.HOLD and self.landed and not self.armed:
                self.nav = self.selected = "hold"
                self.preflight_ok = True
        before = self.position
        if self.nav == "offboard" and self.armed and self.setpoint is not None:
            delta = [s - p for s, p in zip(self.setpoint, self.position, strict=True)]
            distance = math.hypot(*delta)
            step = min(distance, self.max_speed * dt)
            if distance > 0:
                self.position = tuple(
                    p + d / distance * step for p, d in zip(self.position, delta, strict=True)
                )
        elif self.nav == "land" and not self.landed:
            east, north, up = self.position
            self.position = (east, north, max(0.0, up - 1.0 * dt))
        if self.armed and self.landed and self.nav in ("land", "hold"):
            self.landed_at = self.landed_at or self.sim_ns
            if self.sim_ns - self.landed_at >= 1_000_000_000:
                # Like PX4: after landing it disarms and returns to the mode the user last
                # selected (offboard). Offboard without setpoints then fails its pre-flight
                # checks until another mode is selected.
                self.armed, self.landed_at = False, None
                if self.selected == "offboard":
                    self.nav = "offboard"
                    self.preflight_ok = False
        self.speeds.append(
            math.hypot(self.position[0] - before[0], self.position[1] - before[1]) / dt
        )
        self.sim_ns += TICK_NS


@pytest.fixture
def journal(tmp_path):
    journal = Journal(tmp_path / "journal.sqlite", "uav-1")
    yield journal
    journal.close()


@pytest.fixture
def px4():
    return FakePx4()


def make_flight(journal, **limits):
    return Flight(journal, "uav-1", Limits(**limits))


def run(flight, px4, *, ticks=4000, link=lambda t: True, abort=lambda t: None, until=None):
    """Tick until idle after an execution (or ``until(px4)``), returning the outputs."""

    outputs = []
    started = False
    for t in range(ticks):
        output = flight.tick(px4.vehicle(), WALL + timedelta(seconds=t / 10), link(t), abort(t))
        outputs.append(output)
        px4.apply(output)
        started = started or flight.execution_id is not None
        if until is not None and until(px4, flight):
            break
        if started and flight.execution_id is None:
            break
    return outputs


def states(journal):
    return [event["state"] for _, event in journal.pending(1000)]


def reasons(journal):
    return [event["failure_reason"] for _, event in journal.pending(1000)]
