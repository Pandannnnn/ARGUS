"""Approvals, executions and executor events; approved/dispatched/completed missions.

SQLite cannot alter a CHECK constraint, so the mission status columns are rebuilt. Their
tables are referenced by foreign keys, so the rebuild follows SQLite's documented procedure:
foreign keys off (outside the transaction), rebuild, ``foreign_key_check``, foreign keys on.

Revision ID: 0006_dispatch
Revises: 0005_route_plans
Create Date: 2026-11-04
"""

import warnings
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_dispatch"
down_revision: str | None = "0005_route_plans"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = ("pending_review", "deferred", "rejected")
NEW_STATUSES = (*OLD_STATUSES, "approved", "dispatched", "completed")
EXECUTION_STATES = (
    "queued",
    "received",
    "started",
    "completed",
    "failed",
    "aborted",
    "uncertain",
)


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=16)


def _set_statuses(statuses: tuple[str, ...]) -> None:
    with warnings.catch_warnings():
        # Reflecting the referenced runs table cannot read its expression index; the rebuild
        # does not touch it.
        warnings.filterwarnings("ignore", message=".*expression-based index uq_runs_one_active")
        _rebuild_status_checks(statuses)


def _rebuild_status_checks(statuses: tuple[str, ...]) -> None:
    for table, column, name in (
        ("missions", "status", "mission_status"),
        ("review_decisions", "resulting_status", "resulting_status"),
    ):
        with op.batch_alter_table(table, recreate="always") as batch:
            # The naming convention expands both names to ck_<table>_<name>.
            batch.drop_constraint(name, type_="check")
            batch.create_check_constraint(name, sa.column(column).in_(statuses))


def _without_foreign_keys(change) -> None:
    context = op.get_context()
    with context.autocommit_block():
        op.execute("PRAGMA foreign_keys=OFF")
    try:
        change()
        problems = op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"foreign key violations after rebuild: {problems}")
    finally:
        with context.autocommit_block():
            op.execute("PRAGMA foreign_keys=ON")


def upgrade() -> None:
    _without_foreign_keys(lambda: _set_statuses(NEW_STATUSES))
    op.create_table(
        "approvals",
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("authorization_hash", sa.String(length=71), nullable=False),
        sa.Column("operator_principal_id", sa.Uuid(), nullable=False),
        sa.Column("approved_at", sa.DateTime(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["mission_id"], ["missions.mission_id"], name=op.f("fk_approvals_mission_id_missions")
        ),
        sa.PrimaryKeyConstraint("approval_id", name=op.f("pk_approvals")),
    )
    op.create_table(
        "executions",
        sa.Column("execution_id", sa.Uuid(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("authorization_hash", sa.String(length=71), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("route_hash", sa.String(length=71), nullable=False),
        sa.Column("command_json", sa.Text(), nullable=False),
        sa.Column("state", _enum("execution_state", *EXECUTION_STATES), nullable=False),
        sa.Column(
            "state_before_uncertain",
            _enum("state_before_uncertain", *EXECUTION_STATES),
            nullable=True,
        ),
        sa.Column("uncertain_reason", sa.Text(), nullable=True),
        sa.Column("outcome_detail", sa.Text(), nullable=True),
        sa.Column("issued_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("first_claimed_at", sa.DateTime(), nullable=True),
        sa.Column("last_claimed_at", sa.DateTime(), nullable=True),
        sa.Column("claim_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["mission_id"],
            ["missions.mission_id"],
            name=op.f("fk_executions_mission_id_missions"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_executions_run_id_runs")
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approvals.approval_id"],
            name=op.f("fk_executions_approval_id_approvals"),
        ),
        sa.PrimaryKeyConstraint("execution_id", name=op.f("pk_executions")),
    )
    op.create_table(
        "execution_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("execution_id", sa.Uuid(), nullable=False),
        sa.Column("state", _enum("execution_event_state", *EXECUTION_STATES), nullable=False),
        sa.Column("sim_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("event_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["executions.execution_id"],
            name=op.f("fk_execution_events_execution_id_executions"),
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_execution_events")),
    )


def downgrade() -> None:
    op.drop_table("execution_events")
    op.drop_table("executions")
    op.drop_table("approvals")
    # Approved, dispatched and completed missions have no older equivalent: back to review.
    op.execute(
        "UPDATE missions SET status = 'pending_review' "
        "WHERE status IN ('approved', 'dispatched', 'completed')"
    )
    _without_foreign_keys(lambda: _set_statuses(OLD_STATUSES))
