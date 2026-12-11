"""Live observation synchronization (#95): journal streams, received entries and artifacts, and
depth updates joined to sightings recorded before their depth.

``observation_depth_updates`` rows are written once (triggers abort UPDATE and DELETE). The
``sync_*`` tables are bookkeeping: an entry's state moves on as its dependencies arrive.

Revision ID: 0015_observation_sync
Revises: 0014_frame_annotations
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_observation_sync"
down_revision: str | None = "0014_frame_annotations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "observation_depth_updates",
        sa.Column("update_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("calibration_sha256", sa.String(length=71), nullable=False),
        sa.Column("right_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("disparity_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("depth_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["disparity_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_observation_depth_updates_disparity_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.observation_id"],
            name=op.f("fk_observation_depth_updates_observation_id_observations"),
        ),
        sa.ForeignKeyConstraint(
            ["right_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_observation_depth_updates_right_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_observation_depth_updates_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("update_id", name=op.f("pk_observation_depth_updates")),
        sa.UniqueConstraint(
            "observation_id", name=op.f("uq_observation_depth_updates_observation_id")
        ),
    )
    op.create_table(
        "sync_streams",
        sa.Column("stream_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("acked_through", sa.BigInteger(), nullable=False),
        sa.Column("highest_received", sa.BigInteger(), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=True),
        sa.Column("calibration_sha256", sa.String(length=71), nullable=True),
        sa.Column("calibration_artifact_sha256", sa.String(length=71), nullable=True),
        sa.Column("stages_json", sa.Text(), nullable=False),
        sa.Column("alignment_applied", sa.Boolean(), nullable=False),
        sa.Column("journal_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_contact_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_sync_streams_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("stream_id", name=op.f("pk_sync_streams")),
    )
    op.create_table(
        "sync_entries",
        sa.Column("stream_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("body_json", sa.Text(), nullable=False),
        sa.Column("artifacts_json", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=71), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.String(length=500), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("applied_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["stream_id"],
            ["sync_streams.stream_id"],
            name=op.f("fk_sync_entries_stream_id_sync_streams"),
        ),
        sa.PrimaryKeyConstraint("stream_id", "sequence", name=op.f("pk_sync_entries")),
    )
    with op.batch_alter_table("sync_entries", schema=None) as batch_op:
        batch_op.create_index("ix_sync_entries_stream_state", ["stream_id", "state"], unique=False)
        batch_op.create_index("ix_sync_entries_stream_key", ["stream_id", "key"], unique=False)
    op.create_table(
        "sync_artifacts",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(length=71), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("stream_id", sa.Uuid(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_sync_artifacts_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("run_id", "sha256", name=op.f("pk_sync_artifacts")),
    )
    for action in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER observation_depth_updates_no_{action.lower()} BEFORE {action} "
            "ON observation_depth_updates "
            "BEGIN SELECT RAISE(ABORT, 'observation_depth_updates rows are immutable'); END"
        )


def downgrade() -> None:
    for action in ("update", "delete"):
        op.execute(f"DROP TRIGGER IF EXISTS observation_depth_updates_no_{action}")
    op.drop_table("sync_artifacts")
    with op.batch_alter_table("sync_entries", schema=None) as batch_op:
        batch_op.drop_index("ix_sync_entries_stream_key")
        batch_op.drop_index("ix_sync_entries_stream_state")
    op.drop_table("sync_entries")
    op.drop_table("sync_streams")
    op.drop_table("observation_depth_updates")
