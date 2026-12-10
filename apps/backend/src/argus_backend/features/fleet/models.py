"""UAV registry with one execution slot per UAV, and each UAV's latest telemetry."""

from datetime import datetime
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import BigInteger, Boolean, Float, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class Uav(Base):
    __tablename__ = "uavs"

    uav_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    model: Mapped[str] = mapped_column(String(100))
    namespace: Mapped[str] = mapped_column(String(64))
    """ROS 2 / PX4 uXRCE-DDS namespace, e.g. ``uav_1``."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    retired_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    assigned_execution_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    """The one execution assigned to this UAV (one slot per UAV; one UAV per execution)."""
    assigned_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class UavTelemetry(Base):
    """Latest accepted telemetry summary for one UAV (no history)."""

    __tablename__ = "uav_telemetry"

    uav_id: Mapped[str] = mapped_column(ForeignKey("uavs.uav_id"), primary_key=True)
    sequence: Mapped[int] = mapped_column(BigInteger)
    received_at: Mapped[datetime] = mapped_column(UtcDateTime)
    """Wall-clock time the backend received the report (freshness is measured from this)."""
    px4_timestamp_us: Mapped[int] = mapped_column(BigInteger)
    """PX4's own timestamp (simulation time in SITL)."""
    east_m: Mapped[float] = mapped_column(Float)
    north_m: Mapped[float] = mapped_column(Float)
    up_m: Mapped[float] = mapped_column(Float)
    speed_m_s: Mapped[float] = mapped_column(Float)
    battery_pct: Mapped[float] = mapped_column(Float)
    armed: Mapped[bool] = mapped_column(Boolean)
    landed: Mapped[bool] = mapped_column(Boolean)
    flight_mode: Mapped[str] = mapped_column(String(32))
    health_ok: Mapped[bool] = mapped_column(Boolean)
    preflight_ok: Mapped[bool] = mapped_column(Boolean)
    reported_execution_id: Mapped[UUID | None] = mapped_column(Uuid)
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("runs.run_id"))
    """The run active when this report was received, if any."""
    last_availability: Mapped[str] = mapped_column(String(16))
    """Availability computed at receipt, used to log only changes."""


class UavRuntimeReport(Base):
    """The latest runtime identity an executor reported for its UAV (#97, no history).

    What the running components actually loaded: the executor and its PX4 namespace, the
    Gazebo world it sees and the SLAM adapter's identity, configuration hashes and liveness.
    Launch verification compares it with a prepared run configuration.
    """

    __tablename__ = "uav_runtime_reports"

    uav_id: Mapped[str] = mapped_column(ForeignKey("uavs.uav_id"), primary_key=True)
    executor_instance_id: Mapped[UUID] = mapped_column(Uuid)
    """Changes when the executor process restarts."""
    sequence: Mapped[int] = mapped_column(BigInteger)
    received_at: Mapped[datetime] = mapped_column(UtcDateTime)
    """Wall-clock time the backend received the report (freshness is measured from this)."""
    report_json: Mapped[str] = mapped_column(Text)
    drift_json: Mapped[str | None] = mapped_column(Text)
    """The last comparison recorded in the active configured run, so only changes are logged."""
