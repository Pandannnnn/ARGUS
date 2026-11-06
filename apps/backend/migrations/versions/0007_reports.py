"""Reports polled from the controlled feed, their rejections and feed health, per run.

Revision ID: 0007_reports
Revises: 0006_dispatch
Create Date: 2026-11-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_reports"
down_revision: str | None = "0006_dispatch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _run_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["run_id"], ["runs.run_id"], name=op.f(f"fk_{table}_run_id_runs")
    )


def upgrade() -> None:
    op.create_table(
        "reports",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=False),
        sa.Column("item_id", sa.String(length=200), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), nullable=False),
        sa.Column("zone_id", sa.String(length=64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=71), nullable=False),
        sa.Column("feed_path", sa.String(length=500), nullable=False),
        sa.Column("feed_sha256", sa.String(length=71), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        _run_fk("reports"),
        sa.PrimaryKeyConstraint("report_id", name=op.f("pk_reports")),
        sa.UniqueConstraint("run_id", "source_id", "item_id", name=op.f("uq_reports_run_id")),
    )
    op.create_table(
        "report_rejections",
        sa.Column("rejection_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("line_sha256", sa.String(length=71), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=True),
        sa.Column("item_id", sa.String(length=200), nullable=True),
        sa.Column("feed_path", sa.String(length=500), nullable=False),
        sa.Column("feed_sha256", sa.String(length=71), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("rejected_at", sa.DateTime(), nullable=False),
        _run_fk("report_rejections"),
        sa.PrimaryKeyConstraint("rejection_id", name=op.f("pk_report_rejections")),
        sa.UniqueConstraint("run_id", "line_sha256", name=op.f("uq_report_rejections_run_id")),
    )
    op.create_table(
        "report_feed_health",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("since", sa.DateTime(), nullable=True),
        _run_fk("report_feed_health"),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_report_feed_health")),
    )


def downgrade() -> None:
    op.drop_table("report_feed_health")
    op.drop_table("report_rejections")
    op.drop_table("reports")
