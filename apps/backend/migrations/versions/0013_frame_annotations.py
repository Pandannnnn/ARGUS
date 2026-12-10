"""Periodic frame annotations: captures and states described against the frame only (#94).

Also adds ``model_label`` to ``semantic_annotations``: how the producing run labelled its model
("development model, not admitted", "development stand-in, not admitted"). A nullable column
added in place (SQLite ``ADD COLUMN``), so 0012's immutability triggers stay.

Rows are written once: triggers abort any UPDATE or DELETE on these tables. #97 (launch
configuration) also has a pending migration numbered 0012/0013; whichever merges second
renumbers onto the other.

Revision ID: 0013_frame_annotations
Revises: 0012_spatial_memory
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_frame_annotations"
down_revision: str | None = "0012_spatial_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IMMUTABLE_TABLES = ("frame_captures", "frame_annotations")


def upgrade() -> None:
    op.create_table(
        "frame_captures",
        sa.Column("capture_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("capture_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("image_id", sa.String(length=200), nullable=False),
        sa.Column("frame_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("crop_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("context_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("capture_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["context_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_frame_captures_context_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["crop_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_frame_captures_crop_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["frame_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_frame_captures_frame_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_frame_captures_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("capture_id", name=op.f("pk_frame_captures")),
    )
    with op.batch_alter_table("frame_captures", schema=None) as batch_op:
        batch_op.create_index(
            "ix_frame_captures_run_capture", ["run_id", "capture_time_ns"], unique=False
        )
    op.create_table(
        "frame_annotations",
        sa.Column("row_id", sa.Uuid(), nullable=False),
        sa.Column("annotation_id", sa.Uuid(), nullable=False),
        sa.Column("state_index", sa.Integer(), nullable=False),
        sa.Column("capture_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("annotation_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("model_label", sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(
            ["capture_id"],
            ["frame_captures.capture_id"],
            name=op.f("fk_frame_annotations_capture_id_frame_captures"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_frame_annotations_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("row_id", name=op.f("pk_frame_annotations")),
        sa.UniqueConstraint(
            "annotation_id", "state_index", name=op.f("uq_frame_annotations_annotation_id")
        ),
    )
    op.add_column(
        "semantic_annotations", sa.Column("model_label", sa.String(length=100), nullable=True)
    )
    for table in IMMUTABLE_TABLES:
        _immutable(table)


def _immutable(table: str) -> None:
    for action in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} rows are immutable'); END"
        )


def downgrade() -> None:
    for table in (*IMMUTABLE_TABLES, "semantic_annotations"):
        for action in ("update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_no_{action}")
    with op.batch_alter_table("semantic_annotations", schema=None) as batch_op:
        batch_op.drop_column("model_label")
    _immutable("semantic_annotations")
    op.drop_table("frame_annotations")
    with op.batch_alter_table("frame_captures", schema=None) as batch_op:
        batch_op.drop_index("ix_frame_captures_run_capture")
    op.drop_table("frame_captures")
