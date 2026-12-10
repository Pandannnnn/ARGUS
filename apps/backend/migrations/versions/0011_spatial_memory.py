"""Spatial Memory: immutable sightings, capture poses, alignments, estimates, annotations (#92).

Evidence rows are written once: triggers abort any UPDATE or DELETE on these tables.

Revision ID: 0011_spatial_memory
Revises: 0010_operator_sessions
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_spatial_memory"
down_revision: str | None = "0010_operator_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


IMMUTABLE_TABLES = (
    "observations",
    "observation_estimates",
    "memory_revisions",
    "memory_capture_poses",
    "memory_frame_links",
    "memory_alignments",
    "crop_captures",
    "semantic_annotations",
)


def upgrade() -> None:
    op.create_table(
        "memory_alignments",
        sa.Column("alignment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("estimator_instance_id", sa.String(length=64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("map_session_id", sa.Uuid(), nullable=True),
        sa.Column("map_frame", sa.String(length=200), nullable=True),
        sa.Column("frozen_at_ns", sa.BigInteger(), nullable=True),
        sa.Column("source_sha256", sa.String(length=71), nullable=False),
        sa.Column("record_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_memory_alignments_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("alignment_id", name=op.f("pk_memory_alignments")),
        sa.UniqueConstraint(
            "run_id",
            "uav_id",
            "estimator_instance_id",
            "revision",
            name=op.f("uq_memory_alignments_run_id"),
        ),
    )
    op.create_table(
        "memory_capture_poses",
        sa.Column("capture_pose_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("estimator_instance_id", sa.String(length=64), nullable=False),
        sa.Column("map_session_id", sa.Uuid(), nullable=False),
        sa.Column("capture_sequence", sa.BigInteger(), nullable=False),
        sa.Column("capture_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("pose_revision", sa.Integer(), nullable=False),
        sa.Column("parent_frame", sa.String(length=200), nullable=False),
        sa.Column("child_frame", sa.String(length=200), nullable=False),
        sa.Column("tracking", sa.String(length=16), nullable=False),
        sa.Column("availability_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("source_event_id", sa.Uuid(), nullable=False),
        sa.Column("record_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_memory_capture_poses_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("capture_pose_id", name=op.f("pk_memory_capture_poses")),
        sa.UniqueConstraint(
            "run_id",
            "uav_id",
            "estimator_instance_id",
            "map_session_id",
            "capture_sequence",
            "pose_revision",
            name=op.f("uq_memory_capture_poses_run_id"),
        ),
    )
    op.create_table(
        "memory_frame_links",
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("estimator_instance_id", sa.String(length=64), nullable=False),
        sa.Column("map_session_id", sa.Uuid(), nullable=False),
        sa.Column("parent_frame", sa.String(length=200), nullable=False),
        sa.Column("child_frame", sa.String(length=200), nullable=False),
        sa.Column("availability_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("source_event_id", sa.Uuid(), nullable=False),
        sa.Column("record_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_memory_frame_links_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("link_id", name=op.f("pk_memory_frame_links")),
        sa.UniqueConstraint("run_id", "source_event_id", name=op.f("uq_memory_frame_links_run_id")),
    )
    op.create_table(
        "memory_revisions",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("cause", sa.String(length=200), nullable=False),
        sa.Column("observations_added", sa.Integer(), nullable=False),
        sa.Column("estimates_added", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.Column("inputs_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_memory_revisions_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("revision_id", name=op.f("pk_memory_revisions")),
        sa.UniqueConstraint("run_id", "revision", name=op.f("uq_memory_revisions_run_id")),
    )
    op.create_table(
        "observations",
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("uav_id", sa.String(length=16), nullable=False),
        sa.Column("capture_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("detection_candidate_id", sa.Uuid(), nullable=False),
        sa.Column("left_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("right_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("disparity_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("calibration_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("capture_pose_id", sa.Uuid(), nullable=True),
        sa.Column("observation_json", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["calibration_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_observations_calibration_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["capture_pose_id"],
            ["memory_capture_poses.capture_pose_id"],
            name=op.f("fk_observations_capture_pose_id_memory_capture_poses"),
        ),
        sa.ForeignKeyConstraint(
            ["disparity_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_observations_disparity_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["left_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_observations_left_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["right_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_observations_right_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_observations_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("observation_id", name=op.f("pk_observations")),
        sa.UniqueConstraint(
            "run_id", "detection_candidate_id", name=op.f("uq_observations_run_id")
        ),
    )
    with op.batch_alter_table("observations", schema=None) as batch_op:
        batch_op.create_index(
            "ix_observations_run_capture", ["run_id", "capture_time_ns"], unique=False
        )

    op.create_table(
        "crop_captures",
        sa.Column("capture_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("crop_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("context_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("crop_capture_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["context_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_crop_captures_context_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["crop_artifact_id"],
            ["artifacts.artifact_id"],
            name=op.f("fk_crop_captures_crop_artifact_id_artifacts"),
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.observation_id"],
            name=op.f("fk_crop_captures_observation_id_observations"),
        ),
        sa.PrimaryKeyConstraint("capture_id", name=op.f("pk_crop_captures")),
    )
    op.create_table(
        "observation_estimates",
        sa.Column("estimate_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("memory_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("east_m", sa.Float(), nullable=True),
        sa.Column("north_m", sa.Float(), nullable=True),
        sa.Column("up_m", sa.Float(), nullable=True),
        sa.Column("unresolved_reason", sa.String(length=64), nullable=True),
        sa.Column("capture_pose_id", sa.Uuid(), nullable=True),
        sa.Column("alignment_id", sa.Uuid(), nullable=True),
        sa.Column("availability_time_ns", sa.BigInteger(), nullable=False),
        sa.Column("supersedes_estimate_id", sa.Uuid(), nullable=True),
        sa.Column("projection_rule", sa.String(length=64), nullable=False),
        sa.Column("estimate_json", sa.Text(), nullable=False),
        sa.Column("provenance_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["alignment_id"],
            ["memory_alignments.alignment_id"],
            name=op.f("fk_observation_estimates_alignment_id_memory_alignments"),
        ),
        sa.ForeignKeyConstraint(
            ["capture_pose_id"],
            ["memory_capture_poses.capture_pose_id"],
            name=op.f("fk_observation_estimates_capture_pose_id_memory_capture_poses"),
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.observation_id"],
            name=op.f("fk_observation_estimates_observation_id_observations"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_observation_estimates_run_id_runs")
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_estimate_id"],
            ["observation_estimates.estimate_id"],
            name=op.f("fk_observation_estimates_supersedes_estimate_id_observation_estimates"),
        ),
        sa.PrimaryKeyConstraint("estimate_id", name=op.f("pk_observation_estimates")),
        sa.UniqueConstraint(
            "observation_id",
            "memory_revision",
            name=op.f("uq_observation_estimates_observation_id"),
        ),
    )
    op.create_table(
        "semantic_annotations",
        sa.Column("row_id", sa.Uuid(), nullable=False),
        sa.Column("annotation_id", sa.Uuid(), nullable=False),
        sa.Column("state_index", sa.Integer(), nullable=False),
        sa.Column("capture_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("annotation_json", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["capture_id"],
            ["crop_captures.capture_id"],
            name=op.f("fk_semantic_annotations_capture_id_crop_captures"),
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.observation_id"],
            name=op.f("fk_semantic_annotations_observation_id_observations"),
        ),
        sa.PrimaryKeyConstraint("row_id", name=op.f("pk_semantic_annotations")),
        sa.UniqueConstraint(
            "annotation_id", "state_index", name=op.f("uq_semantic_annotations_annotation_id")
        ),
    )

    for table in IMMUTABLE_TABLES:
        for action in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} rows are immutable'); END"
            )


def downgrade() -> None:
    for table in IMMUTABLE_TABLES:
        for action in ("update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_no_{action}")
    op.drop_table("semantic_annotations")
    op.drop_table("observation_estimates")
    op.drop_table("crop_captures")
    with op.batch_alter_table("observations", schema=None) as batch_op:
        batch_op.drop_index("ix_observations_run_capture")

    op.drop_table("observations")
    op.drop_table("memory_revisions")
    op.drop_table("memory_frame_links")
    op.drop_table("memory_capture_poses")
    op.drop_table("memory_alignments")
