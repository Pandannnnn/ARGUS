"""Spatial Memory tables: immutable sightings, the pose records they used, versioned estimates
and append-only semantic annotations (#92).

Evidence rows are never updated or deleted: the migration installs SQLite triggers that
abort any UPDATE or DELETE on them. A later pose revision adds a new estimate under a new
memory revision; it never edits an earlier one. Images, the disparity and the calibration are
file-backed artifacts (``runs.artifacts``: path under the data directory, SHA-256, size),
referenced by ID.
"""

from datetime import datetime
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import (
    BigInteger,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

IMMUTABLE_TABLES = (
    "observations",
    "observation_estimates",
    "memory_revisions",
    "memory_capture_poses",
    "memory_frame_links",
    "memory_alignments",
    "crop_captures",
    "semantic_annotations",
    "frame_captures",
    "frame_annotations",
)
"""Rows of these tables are written once (the migrations' triggers refuse UPDATE/DELETE)."""


class MemoryRevision(Base):
    """One published memory snapshot: every estimate written in one transaction."""

    __tablename__ = "memory_revisions"
    __table_args__ = (UniqueConstraint("run_id", "revision"),)

    revision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    revision: Mapped[int] = mapped_column(Integer)
    cause: Mapped[str] = mapped_column(String(200))
    observations_added: Mapped[int] = mapped_column(Integer)
    estimates_added: Mapped[int] = mapped_column(Integer)
    published_at: Mapped[datetime] = mapped_column(UtcDateTime)
    inputs_json: Mapped[str] = mapped_column(Text)
    """The stage run folders, their IDs/configurations and the ingest's counts."""


class MemoryAlignment(Base):
    """One version of an estimator's startup alignment (or why it is missing); ``revision`` is
    the version. A re-fit after history corrections (#91/#99) is a new row."""

    __tablename__ = "memory_alignments"
    __table_args__ = (UniqueConstraint("run_id", "uav_id", "estimator_instance_id", "revision"),)

    alignment_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    uav_id: Mapped[str] = mapped_column(String(16))
    estimator_instance_id: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(String(500))
    map_session_id: Mapped[UUID | None] = mapped_column(Uuid)
    map_frame: Mapped[str | None] = mapped_column(String(200))
    frozen_at_ns: Mapped[int | None] = mapped_column(BigInteger)
    source_sha256: Mapped[str] = mapped_column(String(71))
    """Hash of this version's record: a recorded version is never replaced."""
    record_json: Mapped[str] = mapped_column(Text)
    """This version exactly as read (yaw, translation, window, residuals, source, the revision
    that caused a re-fit)."""
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)


class MemoryFrameLink(Base):
    """A declared pure rebase used to express a pose in the aligned map frame."""

    __tablename__ = "memory_frame_links"
    __table_args__ = (UniqueConstraint("run_id", "source_event_id"),)

    link_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    uav_id: Mapped[str] = mapped_column(String(16))
    estimator_instance_id: Mapped[str] = mapped_column(String(64))
    map_session_id: Mapped[UUID] = mapped_column(Uuid)
    parent_frame: Mapped[str] = mapped_column(String(200))
    child_frame: Mapped[str] = mapped_column(String(200))
    availability_time_ns: Mapped[int] = mapped_column(BigInteger)
    source_event_id: Mapped[UUID] = mapped_column(Uuid)
    record_json: Mapped[str] = mapped_column(Text)
    """The ``SessionEvent`` contract record carrying the exact rebase transform."""


class MemoryCapturePose(Base):
    """The estimator's pose of one capture, at one pose revision (a ``PoseSample``)."""

    __tablename__ = "memory_capture_poses"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "uav_id",
            "estimator_instance_id",
            "map_session_id",
            "capture_sequence",
            "pose_revision",
        ),
    )

    capture_pose_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    uav_id: Mapped[str] = mapped_column(String(16))
    estimator_instance_id: Mapped[str] = mapped_column(String(64))
    map_session_id: Mapped[UUID] = mapped_column(Uuid)
    capture_sequence: Mapped[int] = mapped_column(BigInteger)
    capture_time_ns: Mapped[int] = mapped_column(BigInteger)
    pose_revision: Mapped[int] = mapped_column(Integer)
    parent_frame: Mapped[str] = mapped_column(String(200))
    child_frame: Mapped[str] = mapped_column(String(200))
    tracking: Mapped[str] = mapped_column(String(16))
    availability_time_ns: Mapped[int] = mapped_column(BigInteger)
    source_event_id: Mapped[UUID] = mapped_column(Uuid)
    record_json: Mapped[str] = mapped_column(Text)


class ObservationRecord(Base):
    """One sighting's immutable evidence: the ``Observation`` contract plus its provenance."""

    __tablename__ = "observations"
    __table_args__ = (
        UniqueConstraint("run_id", "detection_candidate_id"),
        Index("ix_observations_run_capture", "run_id", "capture_time_ns"),
    )

    observation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    uav_id: Mapped[str] = mapped_column(String(16))
    capture_time_ns: Mapped[int] = mapped_column(BigInteger)
    detection_candidate_id: Mapped[UUID] = mapped_column(Uuid)
    """The detector's region ID: the same region is one sighting, however often it is read."""
    left_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    right_artifact_id: Mapped[UUID | None] = mapped_column(ForeignKey("artifacts.artifact_id"))
    disparity_artifact_id: Mapped[UUID | None] = mapped_column(ForeignKey("artifacts.artifact_id"))
    calibration_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    capture_pose_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("memory_capture_poses.capture_pose_id")
    )
    observation_json: Mapped[str] = mapped_column(Text)
    evidence_json: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ObservationEstimateRecord(Base):
    """A location estimate of one sighting under one memory revision (``ObservationEstimate``)."""

    __tablename__ = "observation_estimates"
    __table_args__ = (UniqueConstraint("observation_id", "memory_revision"),)

    estimate_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    observation_id: Mapped[UUID] = mapped_column(ForeignKey("observations.observation_id"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    memory_revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    east_m: Mapped[float | None] = mapped_column(Float)
    north_m: Mapped[float | None] = mapped_column(Float)
    up_m: Mapped[float | None] = mapped_column(Float)
    unresolved_reason: Mapped[str | None] = mapped_column(String(64))
    capture_pose_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("memory_capture_poses.capture_pose_id")
    )
    alignment_id: Mapped[UUID | None] = mapped_column(ForeignKey("memory_alignments.alignment_id"))
    availability_time_ns: Mapped[int] = mapped_column(BigInteger)
    supersedes_estimate_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("observation_estimates.estimate_id")
    )
    projection_rule: Mapped[str] = mapped_column(String(64))
    estimate_json: Mapped[str] = mapped_column(Text)
    provenance_json: Mapped[str] = mapped_column(Text)
    """Camera point, ``T_mission_camera``, the rebase/extrinsic links used and all reasons."""
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)


class CropCaptureRecord(Base):
    """**Provisional** (#93/#94): the crop/context images a semantic annotation describes."""

    __tablename__ = "crop_captures"

    capture_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    observation_id: Mapped[UUID] = mapped_column(ForeignKey("observations.observation_id"))
    crop_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    context_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    crop_capture_json: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)


class SemanticAnnotationRecord(Base):
    """One state of an annotation, appended: pending first, then one final state."""

    __tablename__ = "semantic_annotations"
    __table_args__ = (UniqueConstraint("annotation_id", "state_index"),)

    row_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    annotation_id: Mapped[UUID] = mapped_column(Uuid)
    state_index: Mapped[int] = mapped_column(Integer)
    capture_id: Mapped[UUID] = mapped_column(ForeignKey("crop_captures.capture_id"))
    observation_id: Mapped[UUID] = mapped_column(ForeignKey("observations.observation_id"))
    status: Mapped[str] = mapped_column(String(16))
    annotation_json: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)
    model_label: Mapped[str | None] = mapped_column(String(100))
    """How the producing run labelled its model, e.g. "development stand-in, not admitted"
    (#94, migration 0013); null for states appended without one."""


class FrameCaptureRecord(Base):
    """**Provisional** (#94): a periodic frame's crop and whole view, described against the
    frame only. It is never a sighting, whatever the model says."""

    __tablename__ = "frame_captures"
    __table_args__ = (Index("ix_frame_captures_run_capture", "run_id", "capture_time_ns"),)

    capture_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    uav_id: Mapped[str] = mapped_column(String(16))
    capture_time_ns: Mapped[int] = mapped_column(BigInteger)
    image_id: Mapped[str] = mapped_column(String(200))
    frame_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    crop_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    context_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.artifact_id"))
    capture_json: Mapped[str] = mapped_column(Text)
    """The request as the annotation worker recorded it: source frame, crop window, images."""
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)


class FrameAnnotationRecord(Base):
    """One state of a periodic frame's annotation, appended: pending first, then one final."""

    __tablename__ = "frame_annotations"
    __table_args__ = (UniqueConstraint("annotation_id", "state_index"),)

    row_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    annotation_id: Mapped[UUID] = mapped_column(Uuid)
    state_index: Mapped[int] = mapped_column(Integer)
    capture_id: Mapped[UUID] = mapped_column(ForeignKey("frame_captures.capture_id"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    status: Mapped[str] = mapped_column(String(16))
    annotation_json: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)
    model_label: Mapped[str | None] = mapped_column(String(100))
