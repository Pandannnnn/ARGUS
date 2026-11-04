"""UAV registry with an execution slot, and latest telemetry per UAV.

Revision ID: 0004_fleet
Revises: 0003_missions
Create Date: 2026-11-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_fleet"
down_revision: str | None = "0003_missions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "uavs",
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("namespace", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("retired_at", sa.DateTime(), nullable=True),
        sa.Column("assigned_execution_id", sa.Uuid(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("uav_id", name=op.f("pk_uavs")),
        sa.UniqueConstraint("assigned_execution_id", name=op.f("uq_uavs_assigned_execution_id")),
    )
    op.create_table(
        "uav_telemetry",
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("px4_timestamp_us", sa.BigInteger(), nullable=False),
        sa.Column("east_m", sa.Float(), nullable=False),
        sa.Column("north_m", sa.Float(), nullable=False),
        sa.Column("up_m", sa.Float(), nullable=False),
        sa.Column("speed_m_s", sa.Float(), nullable=False),
        sa.Column("battery_pct", sa.Float(), nullable=False),
        sa.Column("armed", sa.Boolean(), nullable=False),
        sa.Column("landed", sa.Boolean(), nullable=False),
        sa.Column("flight_mode", sa.String(length=32), nullable=False),
        sa.Column("health_ok", sa.Boolean(), nullable=False),
        sa.Column("preflight_ok", sa.Boolean(), nullable=False),
        sa.Column("reported_execution_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("last_availability", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["uav_id"], ["uavs.uav_id"], name=op.f("fk_uav_telemetry_uav_id_uavs")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_uav_telemetry_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("uav_id", name=op.f("pk_uav_telemetry")),
    )


def downgrade() -> None:
    op.drop_table("uav_telemetry")
    op.drop_table("uavs")
