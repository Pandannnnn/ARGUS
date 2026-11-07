"""The executor's flight logic, independent of ROS: one ``tick`` per 10 Hz control cycle.

Inputs are a PX4 snapshot, the wall clock, whether the ground link is up and any operator
abort. Outputs are the setpoint to stream (or none) and PX4 commands. State changes go to
the journal, which queues the matching events. PX4 keeps control of failsafes: when it leaves
offboard on its own, the executor stops commanding and only waits for it to land.
"""

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from argus_executor.carrot import Carrot, Point, home_legs, route_legs
from argus_executor.journal import Entry, Journal

ORIGIN = (0.0, 0.0)
NAV_AUTO_LAND = 18
"""PX4 ``VehicleStatus.NAVIGATION_STATE_AUTO_LAND``."""


class Phase(StrEnum):
    IDLE = "idle"
    RECOVER = "recover"
    """Restarted with an open execution: decide from the vehicle state what is safe."""
    RETAKE = "retake"
    """Airborne after a restart: stream the current position and re-enter offboard."""
    CHECK = "check"
    PRIME = "prime"
    ARM = "arm"
    FLY = "fly"
    RETURN = "return"
    LAND = "land"
    PX4_FAILSAFE = "px4_failsafe"


class Command(StrEnum):
    OFFBOARD_AND_ARM = "offboard_and_arm"
    LAND = "land"
    HOLD = "hold"
    """Leave OFFBOARD for PX4's Hold mode once landed and disarmed (see ``_tick_idle``)."""


@dataclass(frozen=True)
class Vehicle:
    """What PX4 reports this tick (``None`` before the first message)."""

    sim_ns: int
    position: Point | None
    armed: bool | None
    landed: bool | None
    offboard: bool
    nav_state: int | None
    preflight_ok: bool | None
    failsafe: bool | None
    battery_pct: float | None

    @property
    def known(self) -> bool:
        return None not in (self.position, self.armed, self.landed, self.preflight_ok)

    @property
    def landed_and_disarmed(self) -> bool:
        return self.landed is True and self.armed is False


@dataclass(frozen=True)
class Limits:
    """This vehicle's own hard limits and local checks (executor config, not the plan)."""

    max_speed_m_s: float = 5.0
    max_altitude_m: float = 30.0
    min_battery_pct: float = 50.0
    origin_tolerance_m: float = 3.0
    vertical_speed_m_s: float = 1.0
    arrival_m: float = 1.0
    lead_s: float = 1.15
    """The setpoint pauses when it is more than ``lead_s × speed + 0.2 m`` ahead of the vehicle,
    so PX4 never sprints to catch up (e.g. after reversing for an abort). PX4's default
    position gain trails a 2 m/s setpoint by about 2.1 m, inside the 2.5 m leash."""
    prime_ticks: int = 15
    command_retry_s: float = 1.0
    arm_timeout_s: float = 15.0
    vehicle_wait_s: float = 10.0


@dataclass
class Output:
    setpoint: Point | None = None
    commands: list[Command] = field(default_factory=list)


class Flight:
    def __init__(self, journal: Journal, uav_id: str, limits: Limits) -> None:
        self.journal = journal
        self.uav_id = uav_id
        self.limits = limits
        self.phase = Phase.IDLE
        self.entry: Entry | None = None
        self.carrot: Carrot | None = None
        self.hold: Point | None = None
        self.final: tuple[str, str | None] = ("completed", None)
        self.ticks = 0
        self.phase_ns = 0
        self.last_command_ns: int | None = None
        self.last_ns: int | None = None
        self.last_poll_ns = -(10**12)
        self.log: list[tuple[int, str, str]] = []

    # --- helpers ----------------------------------------------------------------------------

    @property
    def execution_id(self) -> str | None:
        return self.entry.execution_id if self.entry else None

    def _enter(self, phase: Phase, now_ns: int, detail: str = "") -> None:
        self.phase = phase
        self.phase_ns = now_ns
        self.ticks = 0
        self.last_command_ns = None
        self.log.append((now_ns, phase.value, detail))
        if self.entry is not None and phase is not Phase.IDLE:
            self.journal.set_phase(self.entry.execution_id, phase.value)

    def _elapsed_s(self, now_ns: int) -> float:
        return (now_ns - self.phase_ns) / 1e9

    def _report(self, state: str, now_ns: int, reason: str | None = None) -> None:
        assert self.entry is not None
        self.journal.report(self.entry.execution_id, state, now_ns, reason)
        if state in ("completed", "failed", "aborted"):
            self.entry = None
            self.carrot = None
            self._enter(Phase.IDLE, now_ns, f"{state}: {reason or ''}")

    def _retry_due(self, now_ns: int) -> bool:
        return (
            self.last_command_ns is None
            or now_ns - self.last_command_ns >= self.limits.command_retry_s * 1e9
        )

    def _command(self, output: Output, command: Command, now_ns: int) -> None:
        output.commands.append(command)
        self.last_command_ns = now_ns

    def _land(self, now_ns: int, state: str, reason: str | None) -> None:
        self.final = (state, reason)
        self._enter(Phase.LAND, now_ns, f"then {state}")

    def _return(self, vehicle: Vehicle, now_ns: int, state: str, reason: str) -> None:
        self.final = (state, reason)
        here = vehicle.position or (self.carrot.position if self.carrot else self.hold)
        self.carrot = Carrot(home_legs(here, (*ORIGIN, 0.0), self._cruise()))
        self._enter(Phase.RETURN, now_ns, reason)

    def _cruise(self) -> float:
        plan = self.entry.command["plan"] if self.entry else {}
        return min(float(plan.get("cruise_speed_m_s", 1.0)), self.limits.max_speed_m_s)

    # --- tick -------------------------------------------------------------------------------

    def tick(self, vehicle: Vehicle, wall: datetime, link_ok: bool, abort: str | None) -> Output:
        now = vehicle.sim_ns
        dt = 0.0 if self.last_ns is None else max(0.0, min(0.5, (now - self.last_ns) / 1e9))
        self.last_ns = now
        self.ticks += 1
        output = Output()
        handler = getattr(self, f"_tick_{self.phase.value}")
        handler(vehicle, wall, link_ok, abort, dt, output)
        return output

    def _tick_idle(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        if vehicle.offboard and vehicle.landed_and_disarmed and self._retry_due(vehicle.sim_ns):
            # PX4 stays in OFFBOARD after landing. With no setpoints its pre-flight checks then
            # fail, so the UAV would never be ready for the next mission. Hold passes them.
            self._command(output, Command.HOLD, vehicle.sim_ns)
        if vehicle.sim_ns - self.last_poll_ns < 1e9:
            return
        self.last_poll_ns = vehicle.sim_ns
        entry = self.journal.active()
        if entry is None:
            return
        self.entry = entry
        if entry.phase in ("received", Phase.CHECK.value):
            self._enter(Phase.CHECK, vehicle.sim_ns)
        else:  # the executor restarted after this execution began
            self._enter(Phase.RECOVER, vehicle.sim_ns, f"journal phase {entry.phase}")

    def _tick_recover(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        if not vehicle.known:
            if self._elapsed_s(now) > self.limits.vehicle_wait_s:
                self._report("failed", now, "executor restarted; no PX4 state to recover from")
            return
        if vehicle.landed_and_disarmed:
            if self.entry.state == "started":
                self._report("failed", now, "executor restarted mid-flight; vehicle is landed")
            elif abort:
                self._report("aborted", now)
            else:
                self._enter(Phase.CHECK, now, "restarted before takeoff")
            return
        if vehicle.landed:
            return  # armed on the ground: PX4 disarms shortly after landing
        # Airborne: take control back only to bring it home (owner decision Q6).
        self.hold = vehicle.position
        output.setpoint = self.hold
        self._enter(Phase.RETAKE, now)

    def _tick_retake(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        output.setpoint = self.hold
        if vehicle.landed_and_disarmed:
            self._report("failed", now, "executor restarted mid-flight; PX4 landed it")
            return
        if vehicle.offboard and vehicle.armed and self.ticks > self.limits.prime_ticks:
            if abort == "land_here":
                self._land(now, "aborted", None)
            else:
                state = "aborted" if abort else "failed"
                reason = (
                    "operator abort: return home"
                    if abort
                    else "executor restarted mid-flight; returned to launch"
                )
                self._return(vehicle, now, state, reason)
            return
        if self._elapsed_s(now) > self.limits.arm_timeout_s:
            self.final = ("failed", "executor restarted mid-flight; PX4 kept control and landed")
            self._enter(Phase.PX4_FAILSAFE, now, "could not re-enter offboard")
            return
        if self.ticks >= self.limits.prime_ticks and self._retry_due(now):
            self._command(output, Command.OFFBOARD_AND_ARM, now)

    def _tick_check(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        if abort:
            self._report("aborted", now)
            return
        if not vehicle.known or vehicle.battery_pct is None:
            # PX4 publishes battery at 1 Hz: a just-started executor waits for every input.
            if self._elapsed_s(now) > self.limits.vehicle_wait_s:
                missing = "battery" if vehicle.known else "position/status"
                self._report("failed", now, f"no PX4 {missing} within the wait")
            return
        problem = self._local_problem(vehicle, wall)
        if problem:
            self._report("failed", now, f"local check: {problem}")
            return
        self.hold = vehicle.position
        self._enter(Phase.PRIME, now)

    def _local_problem(self, vehicle: Vehicle, wall: datetime) -> str | None:
        command = self.entry.command
        limits = self.limits
        try:
            expires = datetime.fromisoformat(command["expires_at"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            return "the command has no valid expiry"
        if wall.astimezone(UTC) >= expires:
            return f"the command expired at {command['expires_at']}"
        if command.get("uav_id") != self.uav_id or command["plan"].get("uav_id") != self.uav_id:
            return f"the command is not for {self.uav_id}"
        if not vehicle.preflight_ok:
            return "PX4 pre-flight checks do not pass"
        if vehicle.failsafe:
            return "PX4 is in a failsafe state"
        if not vehicle.landed_and_disarmed:
            return "the vehicle is not landed and disarmed"
        if vehicle.battery_pct is None or vehicle.battery_pct < limits.min_battery_pct:
            return f"battery {vehicle.battery_pct} % is below {limits.min_battery_pct:g} %"
        offset = math.dist(vehicle.position[:2], ORIGIN)
        if offset > limits.origin_tolerance_m:
            return f"{offset:.1f} m from the launch origin (limit {limits.origin_tolerance_m:g} m)"
        plan = command["plan"]
        speed = float(plan.get("cruise_speed_m_s", 0))
        if not 0 < speed <= limits.max_speed_m_s:
            return f"cruise speed {speed:g} m/s exceeds this vehicle's {limits.max_speed_m_s:g}"
        waypoints = plan.get("waypoints") or []
        if not waypoints:
            return "the plan has no waypoints"
        for waypoint in waypoints:
            up = float(waypoint["position"]["up_m"])
            if not 0 < up <= limits.max_altitude_m:
                return (
                    f"waypoint altitude {up:g} m exceeds this vehicle's {limits.max_altitude_m:g}"
                )
        return None

    def _tick_prime(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        output.setpoint = self.hold
        if abort:
            self._report("aborted", vehicle.sim_ns)
            return
        if self.ticks >= self.limits.prime_ticks:
            self._enter(Phase.ARM, vehicle.sim_ns)

    def _tick_arm(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        output.setpoint = self.hold
        if vehicle.offboard and vehicle.armed:
            plan = self.entry.command["plan"]
            waypoints = [
                (
                    (
                        float(w["position"]["east_m"]),
                        float(w["position"]["north_m"]),
                        float(w["position"]["up_m"]),
                    ),
                    float(w.get("hold_sim_s", 0.0)),
                )
                for w in plan["waypoints"]
            ]
            self.carrot = Carrot(
                route_legs(self.hold, waypoints, self._cruise(), self.limits.vertical_speed_m_s)
            )
            self._report("started", now)
            self._enter(Phase.FLY, now)
            return
        if abort:
            self._report("aborted", now)  # never left the ground
            return
        if self._elapsed_s(now) > self.limits.arm_timeout_s:
            self._report("failed", now, "PX4 did not arm in offboard mode")
            return
        if self._retry_due(now):
            self._command(output, Command.OFFBOARD_AND_ARM, now)

    def _airborne_checks(self, vehicle: Vehicle, now: int) -> bool:
        """PX4 took over (a failsafe or another mode): stop commanding, wait for landing."""

        if vehicle.offboard and vehicle.armed:
            return True
        mode = vehicle.nav_state if vehicle.nav_state is not None else "unknown"
        self.final = ("failed", f"PX4 left offboard (nav_state {mode}); PX4 failsafe landed it")
        self._enter(Phase.PX4_FAILSAFE, now, f"nav_state {mode}")
        return False

    def _tick_fly(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        if not self._airborne_checks(vehicle, now):
            return
        if abort == "land_here":
            self._land(now, "aborted", None)
            return
        if abort:
            self._return(vehicle, now, "aborted", "operator abort: return home")
            output.setpoint = self.carrot.position
            return
        policy = self.entry.command.get("interruption_policy", "complete_approved_route")
        if not link_ok and policy == "return_to_launch":
            self._return(vehicle, now, "failed", "ground link lost; returned to launch")
            output.setpoint = self.carrot.position
            return
        output.setpoint = self._advance(vehicle, dt)
        if self._arrived(vehicle):
            self._land(now, "completed", None)

    def _advance(self, vehicle: Vehicle, dt: float) -> Point:
        """Step the carrot, unless the vehicle has fallen behind its leash."""

        assert self.carrot is not None
        if vehicle.position is not None:
            leash = self.limits.lead_s * self._cruise() + 0.2
            if math.dist(vehicle.position, self.carrot.position) > leash:
                return self.carrot.position
        return self.carrot.step(dt)

    def _arrived(self, vehicle: Vehicle) -> bool:
        return (
            self.carrot is not None
            and self.carrot.done
            and vehicle.position is not None
            and math.dist(vehicle.position, self.carrot.position) <= self.limits.arrival_m
        )

    def _tick_return(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        if not self._airborne_checks(vehicle, now):
            return
        if abort == "land_here":
            self._land(now, "aborted", None)
            return
        if abort and self.final[0] != "aborted":
            self.final = ("aborted", None)  # an abort during a return ends as aborted
        output.setpoint = self._advance(vehicle, dt)
        if self._arrived(vehicle):
            self._land(now, *self.final)

    def _tick_land(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        now = vehicle.sim_ns
        if vehicle.landed_and_disarmed:
            self._report(*self.final[:1], now, self.final[1])
            return
        if vehicle.offboard:
            # Keep the heartbeat (hold here) until PX4 switches to its land mode.
            output.setpoint = vehicle.position or self.hold
        if vehicle.nav_state != NAV_AUTO_LAND and not vehicle.landed and self._retry_due(now):
            self._command(output, Command.LAND, now)

    def _tick_px4_failsafe(self, vehicle, wall, link_ok, abort, dt, output) -> None:
        if vehicle.landed_and_disarmed:
            self._report(*self.final[:1], vehicle.sim_ns, self.final[1])
