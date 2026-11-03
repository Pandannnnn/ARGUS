"""M1-SIM01 developer smoke route: take off, fly a configured box, land (SITL only).

DEVELOPER TOOL — NOT APPLICATION DISPATCH. This node proves the ROS 2 → uXRCE-DDS → PX4
command and telemetry path for issue #8. It has no ARGUS mission authority: it does not
consult operator approval, mission revisions or the backend. Authorized flight dispatch is
implemented separately (M1-MIS02/M1-EXE01). PX4 retains control and failsafes.

Run with ``use_sim_time:=true`` and the Gazebo ``/clock`` bridged, and with PX4 started with
``UXRCE_DDS_SYNCT=0`` so PX4 message timestamps stay on the simulation clock.
"""

import json
import statistics
import sys
from enum import StrEnum
from pathlib import Path

import rclpy
from px4_msgs.msg import (
    OffboardControlMode,
    TrajectorySetpoint,
    VehicleCommand,
    VehicleLandDetected,
    VehicleLocalPosition,
    VehicleStatus,
)
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy

from argus_bringup.route import Enu, distance_m, enu_to_ned, load_route, ned_to_enu

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)
NAN = float("nan")
TICK_S = 0.1
PRIME_TICKS = 15
COMMAND_RETRY_S = 1.0
TIMESTAMP_TOLERANCE_NS = 100_000_000
# VEHICLE_CMD_DO_SET_MODE parameters selecting PX4's offboard mode.
MAV_MODE_FLAG_CUSTOM_MODE_ENABLED = 1.0
PX4_CUSTOM_MAIN_MODE_OFFBOARD = 6.0


class Phase(StrEnum):
    WAIT_READY = "wait_ready"
    PRIME_OFFBOARD = "prime_offboard"
    ARMING = "arming"
    TAKEOFF = "takeoff"
    ROUTE = "route"
    LANDING = "landing"
    DONE = "done"
    FAILED = "failed"


class SitlSmokeRoute(Node):
    def __init__(self) -> None:
        super().__init__("sitl_smoke_route")
        ns = self.declare_parameter("px4_namespace", "/uav_1").value.rstrip("/")
        route_file = self.declare_parameter("route_file", "").value
        run_dir = self.declare_parameter("run_dir", "").value
        if not route_file or not run_dir:
            raise ValueError("route_file and run_dir parameters are required")
        self.route = load_route(route_file)
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.target_system = int(self.declare_parameter("target_system", 1).value)

        self.status: VehicleStatus | None = None
        self.position: VehicleLocalPosition | None = None
        self.landed: VehicleLandDetected | None = None
        self.offsets_ns: list[int] = []
        self.last_px4_us = -1
        self.non_monotonic_px4 = 0
        self.last_sim_ns = -1
        self.non_monotonic_sim = 0

        self.phase = Phase.WAIT_READY
        self.climb_target: Enu | None = None
        self.result: str | None = None
        self.phase_started_ns = 0
        self.prime_ticks = 0
        self.waypoint_index = 0
        self.last_command_ns = 0
        self.failure: str | None = None
        self.max_up_m = 0.0
        self.reached: list[dict] = []
        self.finished = False

        self.pub_mode = self.create_publisher(
            OffboardControlMode, f"{ns}/fmu/in/offboard_control_mode", PX4_QOS
        )
        self.pub_setpoint = self.create_publisher(
            TrajectorySetpoint, f"{ns}/fmu/in/trajectory_setpoint", PX4_QOS
        )
        self.pub_command = self.create_publisher(
            VehicleCommand, f"{ns}/fmu/in/vehicle_command", PX4_QOS
        )
        self.create_subscription(
            VehicleStatus, f"{ns}/fmu/out/vehicle_status_v1", self._on_status, PX4_QOS
        )
        self.create_subscription(
            VehicleLocalPosition,
            f"{ns}/fmu/out/vehicle_local_position_v1",
            self._on_position,
            PX4_QOS,
        )
        self.create_subscription(
            VehicleLandDetected, f"{ns}/fmu/out/vehicle_land_detected", self._on_land, PX4_QOS
        )

        self.telemetry = (self.run_dir / "telemetry.jsonl").open("w", encoding="utf-8")
        self.events = (self.run_dir / "events.jsonl").open("w", encoding="utf-8")
        self.create_timer(TICK_S, self._tick)
        self.get_logger().warn("DEVELOPER SMOKE TOOL: no ARGUS mission authority (issue #8).")

    # --- telemetry -------------------------------------------------------------------------

    def _sim_ns(self) -> int:
        return self.get_clock().now().nanoseconds

    def _on_status(self, msg: VehicleStatus) -> None:
        self.status = msg

    def _on_land(self, msg: VehicleLandDetected) -> None:
        self.landed = msg

    def _on_position(self, msg: VehicleLocalPosition) -> None:
        now = self._sim_ns()
        if now > 0 and msg.timestamp > 0:
            self.offsets_ns.append(now - int(msg.timestamp) * 1000)
            if msg.timestamp < self.last_px4_us:
                self.non_monotonic_px4 += 1
            if now < self.last_sim_ns:
                self.non_monotonic_sim += 1
            self.last_px4_us, self.last_sim_ns = int(msg.timestamp), now
        self.position = msg

    def _enu(self) -> Enu | None:
        p = self.position
        if p is None or not (p.xy_valid and p.z_valid):
            return None
        return ned_to_enu(p.x, p.y, p.z)

    def _record(self, stream, **fields) -> None:
        stream.write(json.dumps({"sim_time_ns": self._sim_ns(), **fields}) + "\n")
        stream.flush()

    # --- commands --------------------------------------------------------------------------

    def _stream_setpoint(self, target: Enu) -> None:
        stamp_us = self._sim_ns() // 1000
        mode = OffboardControlMode(timestamp=stamp_us, position=True)
        north, east, down = enu_to_ned(target)
        setpoint = TrajectorySetpoint(
            timestamp=stamp_us,
            position=[north, east, down],
            velocity=[NAN, NAN, NAN],
            acceleration=[NAN, NAN, NAN],
            jerk=[NAN, NAN, NAN],
            yaw=NAN,
            yawspeed=NAN,
        )
        self.pub_mode.publish(mode)
        self.pub_setpoint.publish(setpoint)

    def _command(self, command: int, param1: float = 0.0, param2: float = 0.0) -> None:
        self.pub_command.publish(
            VehicleCommand(
                timestamp=self._sim_ns() // 1000,
                command=command,
                param1=param1,
                param2=param2,
                target_system=self.target_system,
                target_component=1,
                source_system=1,
                source_component=1,
                from_external=True,
            )
        )
        self.last_command_ns = self._sim_ns()

    def _request_offboard_and_arm(self) -> None:
        self._command(
            VehicleCommand.VEHICLE_CMD_DO_SET_MODE,
            MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
            PX4_CUSTOM_MAIN_MODE_OFFBOARD,
        )
        self._command(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, 1.0)

    def _landed_and_disarmed(self, s: VehicleStatus | None) -> bool:
        return (
            s is not None
            and self.landed is not None
            and bool(self.landed.landed)
            and s.arming_state == VehicleStatus.ARMING_STATE_DISARMED
        )

    def _retry_due(self) -> bool:
        return self._sim_ns() - self.last_command_ns >= COMMAND_RETRY_S * 1e9

    # --- state machine ---------------------------------------------------------------------

    def _enter(self, phase: Phase, **detail) -> None:
        self.phase = phase
        self.phase_started_ns = self._sim_ns()
        self._record(self.events, phase=phase.value, **detail)
        self.get_logger().info(f"phase={phase.value} {detail}")

    def _fail(self, reason: str) -> None:
        self.failure = reason
        self._command(VehicleCommand.VEHICLE_CMD_NAV_LAND)
        self._enter(Phase.FAILED, reason=reason)

    def _tick(self) -> None:
        now = self._sim_ns()
        if now == 0:
            return  # no /clock yet
        here = self._enu()
        if here is not None:
            self.max_up_m = max(self.max_up_m, here.up_m)
        s = self.status
        self._record(
            self.telemetry,
            phase=self.phase.value,
            px4_timestamp_us=int(self.position.timestamp) if self.position else None,
            enu_m=[here.east_m, here.north_m, here.up_m] if here else None,
            nav_state=int(s.nav_state) if s else None,
            arming_state=int(s.arming_state) if s else None,
            landed=bool(self.landed.landed) if self.landed else None,
        )
        elapsed_s = (now - self.phase_started_ns) / 1e9
        if (
            self.phase not in (Phase.DONE, Phase.FAILED)
            and self.phase_started_ns
            and elapsed_s > self.route.phase_timeout_s
        ):
            self._fail(f"timeout in {self.phase.value} after {elapsed_s:.1f} s sim time")
            return
        getattr(self, f"_tick_{self.phase.value}")(now, here, s)

    def _tick_wait_ready(self, now, here, s) -> None:
        if not self.phase_started_ns:
            self.phase_started_ns = now
        if here is not None and s is not None and s.pre_flight_checks_pass:
            self.climb_target = Enu(here.east_m, here.north_m, self.route.takeoff_altitude_m)
            self._enter(Phase.PRIME_OFFBOARD, origin_enu_m=[here.east_m, here.north_m])

    def _tick_prime_offboard(self, now, here, s) -> None:
        self._stream_setpoint(self.climb_target)
        self.prime_ticks += 1
        if self.prime_ticks >= PRIME_TICKS:
            self._request_offboard_and_arm()
            self._enter(Phase.ARMING)

    def _tick_arming(self, now, here, s) -> None:
        self._stream_setpoint(self.climb_target)
        offboard = s.nav_state == VehicleStatus.NAVIGATION_STATE_OFFBOARD
        armed = s.arming_state == VehicleStatus.ARMING_STATE_ARMED
        if offboard and armed:
            self._enter(Phase.TAKEOFF)
        elif self._retry_due():
            self._request_offboard_and_arm()

    def _check_in_flight(self, s) -> bool:
        if s.arming_state != VehicleStatus.ARMING_STATE_ARMED:
            self._fail("vehicle disarmed in flight")
            return False
        if s.nav_state != VehicleStatus.NAVIGATION_STATE_OFFBOARD:
            self._fail(f"left offboard mode (nav_state={s.nav_state})")
            return False
        return True

    def _tick_takeoff(self, now, here, s) -> None:
        self._stream_setpoint(self.climb_target)
        if not self._check_in_flight(s):
            return
        if here and distance_m(here, self.climb_target) <= self.route.acceptance_radius_m:
            self._reach("takeoff", here)
            self._enter(Phase.ROUTE, waypoint=0)

    def _tick_route(self, now, here, s) -> None:
        target = self.route.waypoints[self.waypoint_index]
        self._stream_setpoint(target)
        if not self._check_in_flight(s):
            return
        if here and distance_m(here, target) <= self.route.acceptance_radius_m:
            self._reach(f"waypoint_{self.waypoint_index}", here)
            self.waypoint_index += 1
            if self.waypoint_index == len(self.route.waypoints):
                self._command(VehicleCommand.VEHICLE_CMD_NAV_LAND)
                self._enter(Phase.LANDING)
            else:
                self.phase_started_ns = now

    def _tick_landing(self, now, here, s) -> None:
        if self._landed_and_disarmed(s):
            self._reach("landed_disarmed", here)
            self._enter(Phase.DONE)
            self._finish()
        elif s.nav_state == VehicleStatus.NAVIGATION_STATE_OFFBOARD and self._retry_due():
            self._command(VehicleCommand.VEHICLE_CMD_NAV_LAND)

    def _tick_done(self, now, here, s) -> None:
        self._finish()

    def _tick_failed(self, now, here, s) -> None:
        # Status may never have arrived (e.g. a topic/QoS mismatch); still record the failure.
        if s is None or self._landed_and_disarmed(s):
            self._finish()
        elif (now - self.phase_started_ns) / 1e9 > self.route.phase_timeout_s:
            self._finish()
        elif s.arming_state == VehicleStatus.ARMING_STATE_ARMED and self._retry_due():
            self._command(VehicleCommand.VEHICLE_CMD_NAV_LAND)

    def _reach(self, label: str, here: Enu | None) -> None:
        position = [here.east_m, here.north_m, here.up_m] if here else None
        self.reached.append({"label": label, "sim_time_ns": self._sim_ns(), "enu_m": position})

    def _finish(self, interrupted: bool = False) -> None:
        if self.finished:
            return
        if interrupted and self.phase is not Phase.DONE and self.failure is None:
            self.failure = f"interrupted in {self.phase.value} before completion"
        offsets = self.offsets_ns
        timestamps = {
            "samples": len(offsets),
            "offset_ns_min": min(offsets) if offsets else None,
            "offset_ns_median": int(statistics.median(offsets)) if offsets else None,
            "offset_ns_max": max(offsets) if offsets else None,
            "tolerance_ns": TIMESTAMP_TOLERANCE_NS,
            "non_monotonic_px4": self.non_monotonic_px4,
            "non_monotonic_sim": self.non_monotonic_sim,
        }
        consistent = bool(offsets) and (
            max(abs(o) for o in offsets) <= TIMESTAMP_TOLERANCE_NS
            and self.non_monotonic_px4 == 0
            and self.non_monotonic_sim == 0
        )
        summary = {
            "result": "passed" if self.phase is Phase.DONE and consistent else "failed",
            "flight_completed": self.phase is Phase.DONE,
            "failure": self.failure,
            "timestamps_consistent": consistent,
            "timestamps": timestamps,
            "max_altitude_m": round(self.max_up_m, 3),
            "milestones": self.reached,
            "route": {
                "takeoff_altitude_m": self.route.takeoff_altitude_m,
                "waypoints_enu_m": [[w.east_m, w.north_m, w.up_m] for w in self.route.waypoints],
                "acceptance_radius_m": self.route.acceptance_radius_m,
            },
            "authority": "developer smoke tool; no ARGUS mission authority",
        }
        (self.run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        self.result = summary["result"]
        self.telemetry.close()
        self.events.close()
        self.finished = True
        self.get_logger().info(
            f"result={summary['result']} summary={self.run_dir / 'summary.json'}"
        )


def main() -> None:
    rclpy.init()
    node = SitlSmokeRoute()
    try:
        while rclpy.ok() and not node.finished:
            rclpy.spin_once(node, timeout_sec=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        # Launch shutdown or Ctrl-C before completion still leaves a failure summary.
        node._finish(interrupted=True)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    sys.exit(0 if node.result == "passed" else 1)


if __name__ == "__main__":
    main()
