"""Telemetry report and fleet board views (backend ↔ executor/dashboard; see OpenAPI)."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from argus_backend.features.fleet.availability import Availability
from argus_contracts import Position
from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TelemetryReport(_Model):
    """A low-rate status summary from one UAV's executor (not raw sensor data)."""

    sequence: Annotated[int, Field(ge=0)]
    """Increases with every report from this executor; older reports are ignored."""
    px4_timestamp_us: Annotated[int, Field(ge=0)]
    """PX4's own timestamp (simulation time in SITL)."""
    position: Position
    """Current position in ``mission_enu``; ``up_m`` is the altitude."""
    speed_m_s: Annotated[float, Field(ge=0, le=100)]
    battery_pct: Annotated[float, Field(ge=0, le=100)]
    armed: bool
    landed: bool
    flight_mode: Annotated[str, Field(min_length=1, max_length=32)]
    health_ok: bool
    preflight_ok: bool
    execution_id: UUID | None = None
    """The execution the executor is running, if any."""


class TelemetryAck(_Model):
    accepted: bool
    detail: str
    availability: Availability


class UavStatusView(_Model):
    uav_id: str
    model: str
    namespace: str
    availability: Availability
    reasons: list[str]
    fresh: bool
    age_s: float | None
    """Wall-clock seconds since the backend received the last report."""
    received_at: datetime | None
    sequence: int | None
    px4_timestamp_us: int | None
    position: Position | None
    speed_m_s: float | None
    battery_pct: float | None
    armed: bool | None
    landed: bool | None
    flight_mode: str | None
    health_ok: bool | None
    preflight_ok: bool | None
    assigned_execution_id: UUID | None
    reported_execution_id: UUID | None
    telemetry_run_id: UUID | None
    """The run that was active when the last report was received."""


class FleetView(_Model):
    run_id: UUID | None
    """The currently active run, if any."""
    generated_at: datetime
    stale_after_s: float
    uavs: list[UavStatusView]


# --- runtime identity (#97, launch verification) ---------------------------------------------

Text = Annotated[str, Field(max_length=200)]


class WorldReading(_Model):
    """The Gazebo worlds the executor's host currently serves (read from Gazebo transport)."""

    names: Annotated[list[Annotated[str, Field(max_length=100)]], Field(max_length=8)]
    age_s: Annotated[float, Field(ge=0)] | None
    """Seconds since the executor last read Gazebo; null when it has not read it yet."""
    error: Text | None = None
    """Why the last read failed, if it did."""


class SlamRuntimeReading(BaseModel):
    """The SLAM adapter's runtime identity (``/<uav>/slam/runtime``), as its executor got it.

    The adapter hashes the files it actually loaded: the native settings and the calibration.
    Unknown fields from a newer adapter are ignored; a missing one reads as empty, so it is
    reported as a mismatch rather than refusing the whole report.
    """

    model_config = ConfigDict(extra="ignore")

    instance_id: Text = ""
    """Changes when the adapter process restarts."""
    uav_id: Text = ""
    estimator_instance_id: Text = ""
    pipeline: Text = ""
    upstream_ref: Text = ""
    native_tree: Text = ""
    """The patched ORB-SLAM3 source tree the native node was built from."""
    pins_sha256: Text = ""
    settings_sha256: Text = ""
    """SHA-256 of the native settings file the estimator loaded."""
    config_sha256: Text = ""
    """The configuration hash in the estimator declaration."""
    calibration_sha256: Text = ""
    rig_id: Text = ""
    rig_sha256: Text = ""
    wrapper_sha256: Text = ""
    capabilities: dict[str, Text] = {}
    correction_batches: Text = ""
    init_reference_topic: Text = ""
    """Where the startup alignment takes its initialization reference; empty when none."""
    native_lines: Annotated[int, Field(ge=0)] = 0
    native_age_s: Annotated[float, Field(ge=0)] | None = None
    """Seconds since the adapter last received the native estimator's output; null if never."""
    received_age_s: Annotated[float, Field(ge=0)]
    """Seconds since the executor received this identity from the adapter."""


class RuntimeReport(_Model):
    """What the running per-UAV components loaded, reported by the UAV's executor."""

    executor_instance_id: UUID
    sequence: Annotated[int, Field(ge=0)]
    """Increases with every report from one executor instance."""
    px4_namespace: Annotated[str, Field(min_length=1, max_length=64)]
    world: WorldReading
    slam: SlamRuntimeReading | None = None
    """Null when no SLAM adapter identity has been received."""


class RuntimeAck(_Model):
    accepted: bool
    detail: str


class RuntimeReportView(_Model):
    uav_id: str
    received_at: datetime
    age_s: float
    """Wall-clock seconds since the backend received the report."""
    report: RuntimeReport
