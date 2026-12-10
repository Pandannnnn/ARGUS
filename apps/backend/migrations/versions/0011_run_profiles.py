"""Run profiles and immutable configured-run snapshots and participant sets (M2-CFG01).

Revision ID: 0011_run_profiles
Revises: 0010_operator_sessions
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_run_profiles"
down_revision: str | None = "0010_operator_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IMMUTABLE = ("run_configurations", "run_participants")


def upgrade() -> None:
    op.create_table(
        "run_profiles",
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("settings_json", sa.Text(), nullable=False),
        sa.Column("settings_sha256", sa.String(length=71), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("origin_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("profile_id", name=op.f("pk_run_profiles")),
        sa.UniqueConstraint("name", name=op.f("uq_run_profiles_name")),
    )
    op.create_table(
        "run_configurations",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("profile_revision", sa.Integer(), nullable=False),
        sa.Column("configuration_json", sa.Text(), nullable=False),
        sa.Column("configuration_sha256", sa.String(length=71), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_run_configurations_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_run_configurations")),
    )
    op.create_table(
        "run_participants",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_run_participants_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("run_id", "uav_id", name=op.f("pk_run_participants")),
    )
    # A configured run's snapshot and participant set are fixed at its start.
    for table in IMMUTABLE:
        for operation in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{operation.lower()} BEFORE {operation} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} are immutable'); END"
            )


def downgrade() -> None:
    for table in IMMUTABLE:
        for operation in ("update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_no_{operation}")
    op.drop_table("run_participants")
    op.drop_table("run_configurations")
    op.drop_table("run_profiles")
