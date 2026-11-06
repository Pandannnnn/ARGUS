"""Operator abort requests on executions.

Revision ID: 0007_execution_abort
Revises: 0006_dispatch
Create Date: 2026-11-06
"""

import warnings
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_execution_abort"
down_revision: str | None = "0006_dispatch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("abort_action", "abort_requested_at", "abort_principal_id", "abort_note")


def upgrade() -> None:
    # Plain ADD COLUMN: nullable columns need no table rebuild on SQLite.
    op.add_column("executions", sa.Column("abort_action", sa.String(length=16), nullable=True))
    op.add_column("executions", sa.Column("abort_requested_at", sa.DateTime(), nullable=True))
    op.add_column("executions", sa.Column("abort_principal_id", sa.Uuid(), nullable=True))
    op.add_column("executions", sa.Column("abort_note", sa.Text(), nullable=True))


def downgrade() -> None:
    with warnings.catch_warnings():
        # Reflecting the referenced runs table cannot read its expression index; the rebuild
        # does not touch it.
        warnings.filterwarnings("ignore", message=".*expression-based index uq_runs_one_active")
        with op.batch_alter_table("executions") as batch:
            for column in reversed(COLUMNS):
                batch.drop_column(column)
