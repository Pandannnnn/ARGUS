"""Compiled routes, one per mission revision.

Revision ID: 0005_route_plans
Revises: 0004_fleet
Create Date: 2026-11-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_route_plans"
down_revision: str | None = "0004_fleet"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "route_plans",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("route_json", sa.Text(), nullable=False),
        sa.Column("route_hash", sa.String(length=71), nullable=False),
        sa.Column("generator_version", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["mission_revisions.revision_id"],
            name=op.f("fk_route_plans_revision_id_mission_revisions"),
        ),
        sa.PrimaryKeyConstraint("revision_id", name=op.f("pk_route_plans")),
    )


def downgrade() -> None:
    op.drop_table("route_plans")
