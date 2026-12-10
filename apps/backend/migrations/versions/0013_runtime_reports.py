"""Latest runtime identity reported by each UAV's executor (M2-CFG02).

Revision ID: 0013_runtime_reports
Revises: 0012_spatial_memory
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_runtime_reports"
down_revision: str | None = "0012_spatial_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "uav_runtime_reports",
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("executor_instance_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("report_json", sa.Text(), nullable=False),
        sa.Column("drift_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["uav_id"], ["uavs.uav_id"], name=op.f("fk_uav_runtime_reports_uav_id_uavs")
        ),
        sa.PrimaryKeyConstraint("uav_id", name=op.f("pk_uav_runtime_reports")),
    )


def downgrade() -> None:
    op.drop_table("uav_runtime_reports")
