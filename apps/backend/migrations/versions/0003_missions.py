"""Missions, immutable revisions, review decisions and source-report provenance.

Revision ID: 0003_missions
Revises: 0002_run_records
Create Date: 2026-11-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_missions"
down_revision: str | None = "0002_run_records"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=16)


STATUSES = ("pending_review", "deferred", "rejected")


def upgrade() -> None:
    op.create_table(
        "missions",
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("origin", _enum("mission_origin", "agent", "manual"), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_sha256", sa.String(length=71), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("status", _enum("mission_status", *STATUSES), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.run_id"], name=op.f("fk_missions_run_id_runs")),
        sa.PrimaryKeyConstraint("mission_id", name=op.f("pk_missions")),
        sa.UniqueConstraint("proposal_id", name=op.f("uq_missions_proposal_id")),
    )
    op.create_table(
        "mission_revisions",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("envelope_json", sa.Text(), nullable=False),
        sa.Column("authorization_hash", sa.String(length=71), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["mission_id"],
            ["missions.mission_id"],
            name=op.f("fk_mission_revisions_mission_id_missions"),
        ),
        sa.PrimaryKeyConstraint("revision_id", name=op.f("pk_mission_revisions")),
        sa.UniqueConstraint("mission_id", "revision", name=op.f("uq_mission_revisions_mission_id")),
    )
    op.create_table(
        "review_decisions",
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column(
            "action", _enum("review_action", "modify", "defer", "reopen", "reject"), nullable=False
        ),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_status", _enum("resulting_status", *STATUSES), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["mission_id"],
            ["missions.mission_id"],
            name=op.f("fk_review_decisions_mission_id_missions"),
        ),
        sa.PrimaryKeyConstraint("decision_id", name=op.f("pk_review_decisions")),
    )
    op.create_table(
        "mission_source_reports",
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["mission_id"],
            ["missions.mission_id"],
            name=op.f("fk_mission_source_reports_mission_id_missions"),
        ),
        sa.PrimaryKeyConstraint("mission_id", "report_id", name=op.f("pk_mission_source_reports")),
    )


def downgrade() -> None:
    op.drop_table("mission_source_reports")
    op.drop_table("review_decisions")
    op.drop_table("mission_revisions")
    op.drop_table("missions")
