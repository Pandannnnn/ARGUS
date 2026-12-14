"""ROS 2 executor node (M1-EXE01): fly backend-authorized commands with one PX4 SITL UAV.

The 10 Hz timer (simulation time) runs the flight logic and publishes the offboard heartbeat
and setpoints. A separate thread does all HTTP work (``SyncWorker``); the two share only the
local journal and small lock-protected snapshots, so HTTP waits never block the heartbeat.

Configuration: ROS parameters (see ``executor.launch.py``) and ``ARGUS_EXECUTOR_KEY`` (the
executor token, from the environment so it never appears in parameters or logs).
"""

import dataclasses
import json
import logging
import math
import os
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import rclpy
from px4_msgs.msg import (
    BatteryStatus,
    OffboardControlMode,
    TrajectorySetpoint,
    VehicleCommand,
    VehicleLandDetected,
    VehicleLocalPosition,
    VehicleStatus,
)
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from argus_executor.flight import Command, Flight, Limits, Phase, Vehicle
from argus_executor.journal import Journal
from argus_executor.observation_sync import ObservationUploader, UploadConfig
from argus_executor.observations import (
    GB,
    LOCAL_POSITION_LOG,
    LocalPositionLog,
    ObservationFollower,
    ObservationJournal,
    Sources,
)
from argus_executor.runtime import RuntimeIdentity
from argus_executor.sync import Backend, SyncConfig, SyncWorker

LATCHED_QOS = QoSProfile(
    reliability=ReliabilityPolicy.RELIABLE,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)
PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)
NAN = float("nan")
TICK_S = 0.1
MAV_MODE_FLAG_CUSTOM_MODE_ENABLED = 1.0
PX4_CUSTOM_MAIN_MODE_OFFBOARD = 6.0
PX4_CUSTOM_MAIN_MODE_AUTO = 4.0
PX4_CUSTOM_SUB_MODE_AUTO_LOITER = 3.0
NAV_STATES = {
    value: name.removeprefix("NAVIGATION_STATE_")
    for name, value in vars(VehicleStatus).items()
    if name.startswith("NAVIGATION_STATE_") and isinstance(value, int)
}


def _path(value: str) -> Path | None:
    return Path(value) if value else None


class ExecutorNode(Node):
    def __init__(self) -> None:
        super().__init__("argus_executor")
        param = self.declare_parameter
        ns = param("px4_namespace", "/uav_1").value.rstrip("/")
        self.uav_id = param("uav_id", "uav-1").value
        api_url = param("api_url", "http://127.0.0.1:8000").value
        # Defaults live under the git-ignored data/ folder (relative to the working directory).
        journal_path = Path(
            param("journal_path", "").value or "data/executor/executor-journal.sqlite"
        )
        run_dir = Path(param("run_dir", "").value or "data/executor")
        self.target_system = int(param("target_system", 1).value)
        limits = Limits(
            max_speed_m_s=float(param("max_speed_m_s", 5.0).value),
            max_altitude_m=float(param("max_altitude_m", 30.0).value),
            min_battery_pct=float(param("min_battery_pct", 50.0).value),
            origin_tolerance_m=float(param("origin_tolerance_m", 3.0).value),
        )
        link_timeout_s = float(param("link_timeout_s", 10.0).value)
        # #95: the observation journal follows these stage run folders (empty: not followed).
        sources = Sources(
            detector=_path(param("detector_run", "").value),
            depth=_path(param("depth_run", "").value),
            slam=_path(param("slam_run", "").value),
            annotations=_path(param("annotation_run", "").value),
            calibration=_path(param("calibration", "").value),
            airborne_gate=bool(param("airborne_gate", True).value),
        )
        journaling = any((sources.detector, sources.depth, sources.slam, sources.annotations))
        # #190: with no SLAM run, the executor logs PX4's local position itself, for the
        # ground's airborne gate only (never a capture pose).
        self.local_position_log = None
        if journaling and sources.slam is None:
            self.local_position_log = LocalPositionLog(run_dir / LOCAL_POSITION_LOG)
            sources = dataclasses.replace(sources, local_position=self.local_position_log.path)
        observation_journal_path = Path(
            param("observation_journal_path", "").value
            or "data/executor/observation-journal.sqlite"
        )
        buffer_gb = float(param("observation_buffer_gb", 2.0).value)
        token = os.environ.get("ARGUS_EXECUTOR_KEY")
        if not token:
            raise ValueError("set ARGUS_EXECUTOR_KEY to this UAV's executor token")

        self.status: VehicleStatus | None = None
        self.position: VehicleLocalPosition | None = None
        self.landed: VehicleLandDetected | None = None
        self.battery: BatteryStatus | None = None
        self._telemetry_lock = threading.Lock()
        self._telemetry: dict | None = None
        self._sim_ns = 0
        self._abort: str | None = None
        self._abort_checked = 0.0

        self.journal = Journal(journal_path, self.uav_id)
        self.flight = Flight(self.journal, self.uav_id, limits)
        # #97: what this UAV's runtime loaded (SLAM adapter identity, Gazebo world), for the
        # backend's launch verification. It never affects flight.
        self.runtime = RuntimeIdentity(ns)
        self.sync = SyncWorker(
            Backend(api_url, token),
            self.journal,
            SyncConfig(uav_id=self.uav_id, link_timeout_s=link_timeout_s),
            telemetry=self._telemetry_snapshot,
            sim_ns=lambda: self._sim_ns,
            runtime=self.runtime.report,
        )

        # #95: journal the perception stages' outputs and upload them on their own threads;
        # neither ever touches PX4 or waits for the flight thread.
        self.observations = None
        self.follower = None
        self.uploader = None
        if journaling:
            self.observations = ObservationJournal(
                observation_journal_path,
                self.uav_id,
                sources.describe(),
                limit_bytes=int(buffer_gb * GB),
            )
            self.follower = ObservationFollower(self.observations, sources)
            self.uploader = ObservationUploader(
                Backend(api_url, token, timeout_s=30.0),
                self.observations,
                UploadConfig(uav_id=self.uav_id),
                trace=run_dir / "observation-sync.jsonl",
            )

        self.pub_mode = self.create_publisher(
            OffboardControlMode, f"{ns}/fmu/in/offboard_control_mode", PX4_QOS
        )
        self.pub_setpoint = self.create_publisher(
            TrajectorySetpoint, f"{ns}/fmu/in/trajectory_setpoint", PX4_QOS
        )
        self.pub_command = self.create_publisher(
            VehicleCommand, f"{ns}/fmu/in/vehicle_command", PX4_QOS
        )
        sub = self.create_subscription
        sub(VehicleStatus, f"{ns}/fmu/out/vehicle_status_v1", self._on_status, PX4_QOS)
        sub(VehicleLocalPosition, f"{ns}/fmu/out/vehicle_local_position_v1", self._on_pos, PX4_QOS)
        sub(VehicleLandDetected, f"{ns}/fmu/out/vehicle_land_detected", self._on_land, PX4_QOS)
        sub(BatteryStatus, f"{ns}/fmu/out/battery_status_v1", self._on_battery, PX4_QOS)
        sub(
            String,
            f"{ns}/slam/runtime",
            lambda m: self.runtime.on_slam_runtime(m.data),
            LATCHED_QOS,
        )

        run_dir.mkdir(parents=True, exist_ok=True)
        self.trace = (run_dir / "executor-trace.jsonl").open("a", encoding="utf-8")
        self.logged_phases = 0
        self.create_timer(TICK_S, self._tick)
        self.sync.start()
        self.runtime.start()
        if self.follower is not None:
            self.follower.start()
            self.uploader.start()
            self.get_logger().info(
                f"observation journal {observation_journal_path} (stream "
                f"{self.observations.stream_id}, limit {buffer_gb} GB)"
            )
        self.get_logger().info(
            f"executor for {self.uav_id} on {ns}; backend {api_url}; journal {journal_path}"
        )

    # --- PX4 inputs -------------------------------------------------------------------------

    def _on_status(self, msg: VehicleStatus) -> None:
        self.status = msg

    def _on_pos(self, msg: VehicleLocalPosition) -> None:
        self.position = msg
        if self.local_position_log is not None:
            self.local_position_log.write(
                msg.timestamp, msg.x, msg.y, msg.z, msg.heading, msg.xy_valid, msg.z_valid
            )

    def _on_land(self, msg: VehicleLandDetected) -> None:
        self.landed = msg

    def _on_battery(self, msg: BatteryStatus) -> None:
        self.battery = msg

    def _vehicle(self, sim_ns: int) -> Vehicle:
        s, p = self.status, self.position
        position = None
        if p is not None and p.xy_valid and p.z_valid:
            position = (float(p.y), float(p.x), float(-p.z))  # NED → mission_enu
        battery = None
        if self.battery is not None and self.battery.connected and self.battery.remaining >= 0:
            battery = round(float(self.battery.remaining) * 100.0, 1)
        return Vehicle(
            sim_ns=sim_ns,
            position=position,
            armed=None if s is None else s.arming_state == VehicleStatus.ARMING_STATE_ARMED,
            landed=None if self.landed is None else bool(self.landed.landed),
            offboard=s is not None and s.nav_state == VehicleStatus.NAVIGATION_STATE_OFFBOARD,
            nav_state=None if s is None else int(s.nav_state),
            preflight_ok=None if s is None else bool(s.pre_flight_checks_pass),
            failsafe=None if s is None else bool(s.failsafe),
            battery_pct=battery,
        )

    # --- outputs ----------------------------------------------------------------------------

    def _stream(self, sim_ns: int, point) -> None:
        stamp_us = sim_ns // 1000
        east, north, up = point
        self.pub_mode.publish(OffboardControlMode(timestamp=stamp_us, position=True))
        self.pub_setpoint.publish(
            TrajectorySetpoint(
                timestamp=stamp_us,
                position=[north, east, -up],
                velocity=[NAN, NAN, NAN],
                acceleration=[NAN, NAN, NAN],
                jerk=[NAN, NAN, NAN],
                yaw=NAN,
                yawspeed=NAN,
            )
        )

    def _command(
        self,
        sim_ns: int,
        command: int,
        param1: float = 0.0,
        param2: float = 0.0,
        param3: float = 0.0,
    ):
        self.pub_command.publish(
            VehicleCommand(
                timestamp=sim_ns // 1000,
                command=command,
                param1=param1,
                param2=param2,
                param3=param3,
                target_system=self.target_system,
                target_component=1,
                source_system=1,
                source_component=1,
                from_external=True,
            )
        )

    # --- the control cycle ------------------------------------------------------------------

    def _tick(self) -> None:
        sim_ns = self.get_clock().now().nanoseconds
        if sim_ns == 0:
            return  # no /clock yet
        self._sim_ns = sim_ns
        vehicle = self._vehicle(sim_ns)
        execution_id = self.flight.execution_id
        if execution_id is not None and time.monotonic() - self._abort_checked >= 0.5:
            self._abort_checked = time.monotonic()
            entry = self.journal.get(execution_id)
            self._abort = entry.abort_action if entry else None
        elif execution_id is None:
            self._abort = None
        link_ok = self.sync.link_ok()
        output = self.flight.tick(vehicle, datetime.now(UTC), link_ok, self._abort)
        if output.setpoint is not None:
            self._stream(sim_ns, output.setpoint)
        for command in output.commands:
            if command is Command.OFFBOARD_AND_ARM:
                self._command(
                    sim_ns,
                    VehicleCommand.VEHICLE_CMD_DO_SET_MODE,
                    MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                    PX4_CUSTOM_MAIN_MODE_OFFBOARD,
                )
                self._command(sim_ns, VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, 1.0)
            elif command is Command.LAND:
                self._command(sim_ns, VehicleCommand.VEHICLE_CMD_NAV_LAND)
            elif command is Command.HOLD:
                self._command(
                    sim_ns,
                    VehicleCommand.VEHICLE_CMD_DO_SET_MODE,
                    MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                    PX4_CUSTOM_MAIN_MODE_AUTO,
                    PX4_CUSTOM_SUB_MODE_AUTO_LOITER,
                )
        self._publish_telemetry(vehicle)
        self._trace(vehicle, output, link_ok)

    def _publish_telemetry(self, vehicle: Vehicle) -> None:
        p = self.position
        if vehicle.position is None or vehicle.armed is None or vehicle.landed is None:
            body = None
        else:
            east, north, up = vehicle.position
            body = {
                "sequence": time.time_ns() // 1_000_000,  # increases across executor restarts
                "px4_timestamp_us": int(p.timestamp) if p else 0,
                "position": {
                    "frame_id": "mission_enu",
                    "east_m": round(east, 3),
                    "north_m": round(north, 3),
                    "up_m": round(up, 3),
                },
                "speed_m_s": round(min(100.0, math.hypot(p.vx, p.vy)), 3) if p else 0.0,
                "battery_pct": vehicle.battery_pct if vehicle.battery_pct is not None else 0.0,
                "armed": vehicle.armed,
                "landed": vehicle.landed,
                "flight_mode": NAV_STATES.get(vehicle.nav_state, str(vehicle.nav_state))[:32],
                "health_ok": not vehicle.failsafe,
                "preflight_ok": bool(vehicle.preflight_ok),
                "execution_id": self.flight.execution_id,
            }
        with self._telemetry_lock:
            self._telemetry = body

    def _telemetry_snapshot(self) -> dict | None:
        with self._telemetry_lock:
            return dict(self._telemetry) if self._telemetry else None

    def _trace(self, vehicle: Vehicle, output, link_ok: bool) -> None:
        p = self.position
        record = {
            "sim_ns": vehicle.sim_ns,
            "wall": time.time(),
            "phase": self.flight.phase.value,
            "execution_id": self.flight.execution_id,
            "enu": vehicle.position,
            "speed_xy": round(math.hypot(p.vx, p.vy), 3) if p else None,
            "setpoint": output.setpoint,
            "nav_state": vehicle.nav_state,
            "armed": vehicle.armed,
            "landed": vehicle.landed,
            "link_ok": link_ok,
            "abort": self._abort,
        }
        self.trace.write(json.dumps(record) + "\n")
        for _at, phase, detail in self.flight.log[self.logged_phases :]:
            self.get_logger().info(f"phase={phase} {detail}".rstrip())
        self.logged_phases = len(self.flight.log)
        if self.flight.phase is Phase.IDLE:
            self.trace.flush()

    def shutdown(self) -> None:
        if self.follower is not None:
            self.follower.stop()
            self.uploader.stop()
            self.observations.close()
        if self.local_position_log is not None:
            self.local_position_log.close()
        self.runtime.stop()
        self.sync.stop()
        self.trace.close()
        self.journal.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    rclpy.init()
    node = ExecutorNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    main()
