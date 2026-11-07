"""OpenClaw analyses of new reports.

Revision ID: 0009_agent_analyses
Revises: 0008_execution_abort
Create Date: 2026-11-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_agent_analyses"
down_revision: str | None = "0008_execution_abort"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_analyses",
        sa.Column("analysis_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column(
            "trigger",
            sa.Enum(
                "automatic",
                "manual",
                name="trigger",
                native_enum=False,
                length=16,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "proposed",
                "no_proposal",
                "failed",
                name="status",
                native_enum=False,
                length=16,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("report_ids_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("failure_kind", sa.String(length=32), nullable=True),
        sa.Column("mission_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_id", sa.Uuid(), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("instructions_sha256", sa.String(length=71), nullable=False),
        sa.Column("turns", sa.Integer(), nullable=False),
        sa.Column("refused_proposals", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_agent_analyses_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("analysis_id", name=op.f("pk_agent_analyses")),
    )


def downgrade() -> None:
    op.drop_table("agent_analyses")
