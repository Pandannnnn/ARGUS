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
