"""Observation, pose-history and semantic-annotation contracts (M2-OBS01, #84).

These are the normalized records SLAM adapters and perception produce for Spatial Memory
(``docs/slam-interface.md``, ``docs/spatial-memory.md``; ADRs 0011, 0012, 0020, 0026).
One common memory worker consumes them, so nothing here names ORB-SLAM3, VINS-Fusion or
Kimera, and no field depends on one estimator's internals.

Conventions (owner-approved in the #84 grill):

- Frames follow ROS REP-103/105: the world frame is ``mission_enu`` (x east, y north, z up),
  bodies are FLU (forward, left, up) and cameras use the optical frame (z forward, x right,
  y down). PX4's NED/FRD frames are converted at the adapter boundary, so frame names ending
  in ``ned`` or ``frd`` are rejected here.
- A :class:`Transform` is the pose of ``child_frame`` expressed in ``parent_frame``
  (``T_parent_child``). Quaternions are ``x, y, z, w`` and must be unit length. Units are
  metres, radians and simulation time in nanoseconds.
- Covariance is either a full value or the literal ``"unavailable"``, never a fabricated zero.
- Capture poses are referenced by structured fields (UAV, estimator instance, map session,
  sequence), never by parsing a compound string.
- Clocks stay separate: ``capture_time_ns`` (when the image/state was sensed),
  ``availability_time_ns`` (when the estimate or correction actually existed), and the
  metadata's wall ``recorded_at`` (receipt).

The pose and observation contracts are final for M2. The semantic-annotation contracts
(:class:`CropCapture`, :class:`SemanticAnnotation`) are **provisional** until M2-VLM01/02
(#93/#94) see real model output (ADR 0027: early localization work must not wait on them).
"""

import math
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import UUID4, AwareDatetime, Field, FiniteFloat, StringConstraints, model_validator

from argus_contracts.common import ContractModel, Position, Sha256Digest, UavId
from argus_contracts.metadata import EventMetadata

EstimatorInstanceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
"""One running estimator on one UAV, e.g. ``orbslam3-a``. Unique per UAV and run."""

FrameName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(/[a-z0-9_]+)*$")]
"""A frame name such as ``mission_enu``, ``orbslam3_a/map`` or ``uav_1/left_camera_optical``."""

QUATERNION_TOLERANCE = 1e-6


def _frame_tokens(frame: str) -> list[str]:
    """Name tokens of a frame's last path segment: ``uav_1/body_frd`` → ``["body", "frd"]``."""

    return frame.rsplit("/", 1)[-1].split("_")


class Vector3(ContractModel):
    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat


class Quaternion(ContractModel):
    """Rotation in ROS ``x, y, z, w`` order; must be unit length."""

    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat
    w: FiniteFloat

    @model_validator(mode="after")
    def _unit(self) -> Self:
        norm = math.sqrt(self.x**2 + self.y**2 + self.z**2 + self.w**2)
        if abs(norm - 1.0) > QUATERNION_TOLERANCE:
            raise ValueError(f"quaternion must be unit length (norm {norm:.9f})")
        return self


class Transform(ContractModel):
    """Pose of ``child_frame`` in ``parent_frame`` (``T_parent_child``)."""

    parent_frame: FrameName
    child_frame: FrameName
    translation_m: Vector3
    rotation_xyzw: Quaternion

    @model_validator(mode="after")
    def _frames(self) -> Self:
        if self.parent_frame == self.child_frame:
            raise ValueError("parent_frame and child_frame must differ")
        for frame in (self.parent_frame, self.child_frame):
            # Whole tokens only: ``uav_1/aligned`` is not an NED frame, ``local_ned`` is.
            if {"ned", "frd"} & set(_frame_tokens(frame)):
                raise ValueError(
                    f"frame {frame!r}: PX4 NED/FRD frames are converted at the adapter boundary"
                )
        return self


class PoseCovariance(ContractModel):
    """6×6 covariance of (x, y, z, roll, pitch, yaw): the upper triangle, row-major (21)."""

    upper_triangle: Annotated[tuple[FiniteFloat, ...], Field(min_length=21, max_length=21)]

    @model_validator(mode="after")
    def _plausible(self) -> Self:
        diagonal = [self.upper_triangle[i] for i in (0, 6, 11, 15, 18, 20)]
        if any(value < 0 for value in diagonal):
            raise ValueError("covariance variances must be non-negative")
        if all(value == 0 for value in self.upper_triangle):
            raise ValueError('an all-zero covariance is fabricated; use "unavailable"')
        return self


Covariance = PoseCovariance | Literal["unavailable"]


class SessionRef(ContractModel):
    """One estimator map session. Native IDs are only meaningful inside it."""

    uav_id: UavId
    estimator_instance_id: EstimatorInstanceId
    map_session_id: UUID4


class CapturePoseRef(SessionRef):
    """Stable reference to the estimator's pose at one capture."""

    capture_sequence: int = Field(ge=0)
    capture_time_ns: int = Field(ge=0)

    def session(self) -> SessionRef:
        return SessionRef(
            uav_id=self.uav_id,
            estimator_instance_id=self.estimator_instance_id,
            map_session_id=self.map_session_id,
        )


class Capability(StrEnum):
    NATIVE = "native"
    ADAPTER_DERIVED = "adapter_derived"
    UNAVAILABLE = "unavailable"


class TrackingState(StrEnum):
    INITIALIZING = "initializing"
    TRACKING = "tracking"
    DEGRADED = "degraded"
    LOST = "lost"
    UNAVAILABLE = "unavailable"


class UnresolvedReason(StrEnum):
    """The closed list of reasons a location (or a staged batch) cannot be resolved yet."""

    POSE_NOT_YET_AVAILABLE = "pose_not_yet_available"
    AWAITING_PREDECESSOR = "awaiting_predecessor_revision"
    SESSION_RESET = "session_reset"
    ANCHOR_CULLED = "anchor_culled"
    ALIGNMENT_MISSING = "alignment_missing"
    DEPTH_UNAVAILABLE = "depth_unavailable"
    DEPTH_PENDING = "depth_pending"
    """Live synchronization (#95): the sighting arrived before its stereo depth, which joins
    later as an update and a new estimate version."""
    TRACKING_LOST = "tracking_lost"
    NO_POSITION_SOURCE = "no_position_source"
    """The run has no position source (no SLAM selected, #190): the sighting is kept unplaced
    and no position is invented. PX4's own local position is not a capture pose."""


class BatchDisposition(StrEnum):
    """What a memory worker did with a delivered revision batch."""

    APPLIED = "applied"
    AWAITING_PREDECESSOR = "awaiting_predecessor_revision"
    DUPLICATE = "duplicate"
    STALE = "stale"


def _require_uav_producer(metadata: EventMetadata, uav_id: str, component: str) -> None:
    if metadata.simulation_time_ns is None:
        raise ValueError(f"{component} records require a simulation timestamp")
    if not metadata.producer_id.startswith(uav_id + "/"):
        raise ValueError(f"producer_id must name the UAV ({uav_id}/...)")


class EstimatorCapabilities(ContractModel):
    historical_corrections: Capability
    keyframes: Capability
    loop_closure: Capability
    covariance: Capability

    @property
    def primary_admissible(self) -> bool:
        """Historical corrections are mandatory for primary admission (ADR 0026)."""

        return self.historical_corrections is not Capability.UNAVAILABLE


class EstimatorDeclaration(ContractModel):
    """An estimator's identity, configuration and declared capabilities for one run."""

    metadata: EventMetadata
    uav_id: UavId
    estimator_instance_id: EstimatorInstanceId
    pipeline: Annotated[str, Field(min_length=1, max_length=64)]
    upstream_ref: Annotated[str, Field(min_length=1, max_length=128)]
    config_sha256: Sha256Digest
    wrapper_sha256: Sha256Digest
    clock: Literal["simulation"]
    capabilities: EstimatorCapabilities
    correction_batches: Literal["complete", "incremental", "both", "none"]
    """Which correction batches it emits; ``none`` exactly when it has no historical corrections."""

    @model_validator(mode="after")
    def _producer(self) -> Self:
        _require_uav_producer(self.metadata, self.uav_id, "estimator")
        no_history = self.capabilities.historical_corrections is Capability.UNAVAILABLE
        if no_history != (self.correction_batches == "none"):
            raise ValueError(
                'correction_batches is "none" exactly when historical_corrections is unavailable'
            )
        return self


class PoseSample(ContractModel):
    """The estimator's pose at one capture, as it was available at the time."""

    metadata: EventMetadata
    capture_pose: CapturePoseRef
    pose: Transform
    tracking: TrackingState
    pose_revision: int = Field(ge=0)
    availability_time_ns: int = Field(ge=0)
    covariance: Covariance

    @model_validator(mode="after")
    def _causal(self) -> Self:
        _require_uav_producer(self.metadata, self.capture_pose.uav_id, "pose")
        if self.availability_time_ns < self.capture_pose.capture_time_ns:
            raise ValueError("a pose cannot be available before its capture")
        if self.tracking in (TrackingState.LOST, TrackingState.UNAVAILABLE):
            raise ValueError("lost/unavailable tracking is a session event, not a pose sample")
        return self


class CorrectedPose(ContractModel):
    capture_sequence: int = Field(ge=0)
    capture_time_ns: int = Field(ge=0)
    """The capture this pose belongs to (with the sequence, as in :class:`CapturePoseRef`)."""
    pose: Transform
    origin: Literal["native", "reconstructed"]
    anchor_sequence: int | None = Field(default=None, ge=0)
    """The corrected native anchor a reconstructed pose was derived from."""
    reconstruction_rule: Annotated[str, Field(min_length=1, max_length=64)] | None = None

    @model_validator(mode="after")
    def _provenance(self) -> Self:
        reconstructed = self.origin == "reconstructed"
        if reconstructed != (self.anchor_sequence is not None):
            raise ValueError("anchor_sequence is required for, and only for, reconstructed poses")
        if reconstructed != (self.reconstruction_rule is not None):
            raise ValueError(
                "reconstruction_rule is required for, and only for, reconstructed poses"
            )
        if self.anchor_sequence is not None and self.anchor_sequence == self.capture_sequence:
            raise ValueError("a reconstructed pose cannot be anchored on itself")
        return self


class RevisionCause(StrEnum):
    LOOP_CLOSURE = "loop_closure"
    GLOBAL_OPTIMIZATION = "global_optimization"
    RELOCALIZATION = "relocalization"
    MAP_MERGE = "map_merge"
    OTHER = "other"


class PoseRevisionBatch(ContractModel):
    """One coherent historical correction of a map session.

    ``complete`` replaces every earlier pose of the session; ``incremental`` names the
    revision it builds on and is staged until that predecessor is applied.
    """

    metadata: EventMetadata
    session: SessionRef
    batch_id: UUID4
    revision: int = Field(ge=1)
    kind: Literal["complete", "incremental"]
    predecessor_revision: int | None = Field(default=None, ge=0)
    corrected: tuple[CorrectedPose, ...]
    culled_anchors: tuple[int, ...] = ()
    """Native anchors removed by the estimator; poses depending only on them are unresolved."""
    correction_available_time_ns: int = Field(ge=0)
    cause: RevisionCause
    cause_detail: Annotated[str, Field(max_length=500)] | None = None

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        _require_uav_producer(self.metadata, self.session.uav_id, "revision")
        if self.kind == "incremental":
            if self.predecessor_revision is None:
                raise ValueError("an incremental batch must name its predecessor_revision")
            if self.predecessor_revision >= self.revision:
                raise ValueError("predecessor_revision must be lower than revision")
        elif self.predecessor_revision is not None:
            raise ValueError("a complete batch replaces everything and has no predecessor")
        if not self.corrected and not self.culled_anchors:
            raise ValueError("a batch must correct poses or cull anchors")
        sequences = [pose.capture_sequence for pose in self.corrected]
        if len(set(sequences)) != len(sequences):
            raise ValueError("a capture pose may appear only once per batch")
        if len(set(self.culled_anchors)) != len(self.culled_anchors):
            raise ValueError("culled_anchors must be unique")
        culled = set(self.culled_anchors)
        if culled & set(sequences):
            raise ValueError("a capture pose cannot be both corrected and culled in one batch")
        if any(pose.anchor_sequence in culled for pose in self.corrected):
            raise ValueError(
                "a reconstructed pose cannot use an anchor culled in the same batch; "
                "it is unresolved instead"
            )
        if any(self.correction_available_time_ns < p.capture_time_ns for p in self.corrected):
            raise ValueError("a correction cannot be available before the capture it corrects")
        return self


class SessionEventKind(StrEnum):
    STATUS = "status"
    RESET = "reset"
    DISCONNECT = "disconnect"
    RECONNECT = "reconnect"
    MERGE = "merge"
    REBASE = "rebase"


class SessionEvent(ContractModel):
    """Tracking status and session continuity: resets, merges and pure rebases."""

    metadata: EventMetadata
    session: SessionRef
    kind: SessionEventKind
    tracking: TrackingState
    native_reason: Annotated[str, Field(max_length=200)] | None = None
    previous_session_id: UUID4 | None = None
    """For reset/reconnect/merge: the session this one starts after or joins."""
    rebase: Transform | None = None
    """For a pure change of basis: new frame expressed in the old one. It moves no geometry."""

    @model_validator(mode="after")
    def _continuity(self) -> Self:
        _require_uav_producer(self.metadata, self.session.uav_id, "session")
        links = (SessionEventKind.RESET, SessionEventKind.RECONNECT, SessionEventKind.MERGE)
        if (self.kind in links) != (self.previous_session_id is not None):
            raise ValueError(
                "previous_session_id is required for, and only for, reset/reconnect/merge"
            )
        if self.previous_session_id == self.session.map_session_id:
            raise ValueError("previous_session_id must be a different session")
        if (self.kind is SessionEventKind.REBASE) != (self.rebase is not None):
            raise ValueError("a rebase transform is required for, and only for, rebase events")
        return self


class EstimatorMeasurement(ContractModel):
    """Runtime cost and timeliness of an estimator, with how it was measured."""

    metadata: EventMetadata
    session: SessionRef
    processing_ms: FiniteFloat = Field(ge=0)
    capture_to_pose_ms: FiniteFloat | None = Field(default=None, ge=0)
    correction_delay_ms: FiniteFloat | None = Field(default=None, ge=0)
    queue_depth: int = Field(ge=0)
    dropped_inputs: int = Field(ge=0)
    late_inputs: int = Field(ge=0)
    cpu_pct: FiniteFloat | None = Field(default=None, ge=0)
    rss_mb: FiniteFloat | None = Field(default=None, ge=0)
    gpu_mem_mb: FiniteFloat | None = Field(default=None, ge=0)
    method: Annotated[str, Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def _producer(self) -> Self:
        _require_uav_producer(self.metadata, self.session.uav_id, "measurement")
        return self


class ArtifactRef(ContractModel):
    """An immutable image or data artifact, identified by its content."""

    path: Annotated[str, Field(min_length=1, max_length=500)]
    sha256: Sha256Digest
    media_type: Annotated[str, Field(min_length=1, max_length=100)]


class PixelBox(ContractModel):
    """Axis-aligned box in the left rectified image, in pixels (origin top-left)."""

    x_px: FiniteFloat = Field(ge=0)
    y_px: FiniteFloat = Field(ge=0)
    width_px: FiniteFloat = Field(gt=0)
    height_px: FiniteFloat = Field(gt=0)


class Detection(ContractModel):
    box: PixelBox
    confidence: FiniteFloat = Field(ge=0, le=1)
    detector: Annotated[str, Field(min_length=1, max_length=100)]
    detector_version: Annotated[str, Field(min_length=1, max_length=100)]
    preprocessing_sha256: Sha256Digest


class DepthEvidence(ContractModel):
    """Common stereo depth at the detection; quality is separate from detector confidence."""

    method_version: Annotated[str, Field(min_length=1, max_length=100)]
    disparity_px: FiniteFloat | None = Field(default=None, gt=0)
    depth_m: FiniteFloat | None = Field(default=None, gt=0)
    valid_pixel_fraction: FiniteFloat = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _paired(self) -> Self:
        if (self.disparity_px is None) != (self.depth_m is None):
            raise ValueError("disparity_px and depth_m are both present or both unavailable")
        return self


class Observation(ContractModel):
    """Immutable evidence of one sighting. Later location estimates never change it."""

    metadata: EventMetadata
    observation_id: UUID4
    uav_id: UavId
    capture_time_ns: int = Field(ge=0)
    left_image: ArtifactRef
    right_image: ArtifactRef | None
    """None when no right image with the left image's exact capture time arrived (#92). The
    sighting is kept; its depth is then unavailable."""
    image_width_px: int = Field(gt=0)
    image_height_px: int = Field(gt=0)
    calibration_sha256: Sha256Digest
    camera_frame: FrameName
    detection: Detection
    depth: DepthEvidence
    capture_pose: CapturePoseRef | None
    """None while the estimator has no pose for this capture; the evidence is kept anyway."""

    @model_validator(mode="after")
    def _evidence(self) -> Self:
        _require_uav_producer(self.metadata, self.uav_id, "observation")
        box = self.detection.box
        if box.x_px + box.width_px > self.image_width_px or (
            box.y_px + box.height_px > self.image_height_px
        ):
            raise ValueError("the detection box must lie inside the image")
        if self.right_image is None and self.depth.depth_m is not None:
            raise ValueError("depth needs the right image of the same capture")
        if self.capture_pose is not None:
            if self.capture_pose.uav_id != self.uav_id:
                raise ValueError("the capture pose must belong to the observing UAV")
            if self.capture_pose.capture_time_ns != self.capture_time_ns:
                raise ValueError("the capture pose must be for this observation's capture time")
        if _frame_tokens(self.camera_frame)[-1] != "optical":
            raise ValueError("camera_frame must be an optical frame (z forward, x right, y down)")
        return self


class ObservationEstimate(ContractModel):
    """An observation estimate: where one observation is, under one memory revision.

    An unresolved estimate is the glossary's *unresolved location*.
    """

    estimate_id: UUID4
    observation_id: UUID4
    memory_revision: int = Field(ge=1)
    status: Literal["resolved", "unresolved"]
    position: Position | None = None
    unresolved_reason: UnresolvedReason | None = None
    capture_pose: CapturePoseRef | None = None
    pose_revision: int | None = Field(default=None, ge=0)
    alignment_revision: int | None = Field(default=None, ge=0)
    availability_time_ns: int = Field(ge=0)
    supersedes_estimate_id: UUID4 | None = None
    supersession_reason: Annotated[str, Field(max_length=200)] | None = None

    @model_validator(mode="after")
    def _grounded(self) -> Self:
        if self.status == "resolved":
            if self.position is None or self.unresolved_reason is not None:
                raise ValueError("a resolved estimate has a position and no unresolved_reason")
            if None in (self.capture_pose, self.pose_revision, self.alignment_revision):
                raise ValueError(
                    "a resolved estimate names its capture pose, pose and alignment revisions"
                )
        elif self.position is not None or self.unresolved_reason is None:
            raise ValueError("an unresolved estimate has an unresolved_reason and no position")
        if (self.supersedes_estimate_id is None) != (self.supersession_reason is None):
            raise ValueError("supersedes_estimate_id and supersession_reason go together")
        if (
            self.capture_pose is not None
            and self.availability_time_ns < self.capture_pose.capture_time_ns
        ):
            raise ValueError("an estimate cannot be available before its capture")
        return self


class CropCapture(ContractModel):
    """**Provisional** (#93/#94): the crop and context images selected for a VLM request."""

    capture_id: UUID4
    observation_id: UUID4
    crop: ArtifactRef
    context: ArtifactRef
    crop_box: PixelBox
    selection: Literal["first_sighting", "reinspection", "periodic"]


class AnnotationStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class SemanticAnnotation(ContractModel):
    """**Provisional** (#93/#94): an asynchronous VLM description bound to its capture.

    Annotations never move coordinates, change detector confidence or merge identities
    (ADR 0020). ``structured`` stays an open object until real model output is known.
    ``raw_output`` is the model's reply: required when completed, and kept when a reply was
    refused as malformed (``failed``).
    """

    annotation_id: UUID4
    capture_id: UUID4
    capture_time_ns: int = Field(ge=0)
    status: AnnotationStatus
    model: Annotated[str, Field(min_length=1, max_length=200)]
    model_revision: Annotated[str, Field(min_length=1, max_length=100)]
    precision: Annotated[str, Field(min_length=1, max_length=20)]
    prompt_sha256: Sha256Digest
    requested_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    raw_output: Annotated[str, Field(max_length=20000)] | None = None
    structured: dict[str, Any] | None = None
    reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    admitted: bool = False
    """Whether the model is an admitted ARGUS VLM. False for screening candidates (#93) and the
    development sample (#94): such output is never evidence of VLM quality or used for
    decisions. Nothing is admitted before M3's selection (#110)."""

    @model_validator(mode="after")
    def _state(self) -> Self:
        done = self.status is not AnnotationStatus.PENDING
        if done != (self.finished_at is not None):
            raise ValueError("finished_at is set exactly when the annotation is no longer pending")
        if self.finished_at is not None and self.finished_at < self.requested_at:
            raise ValueError("finished_at cannot precede requested_at")
        completed = self.status is AnnotationStatus.COMPLETED
        if completed and self.raw_output is None:
            raise ValueError("a completed annotation keeps its raw_output")
        if self.raw_output is not None and self.status not in (
            AnnotationStatus.COMPLETED,
            AnnotationStatus.FAILED,
        ):
            raise ValueError("only completed or failed annotations carry raw_output")
        if self.structured is not None and not completed:
            raise ValueError("only completed annotations carry structured output")
        needs_reason = self.status in (AnnotationStatus.FAILED, AnnotationStatus.SKIPPED)
        if needs_reason != (self.reason is not None):
            raise ValueError("reason is required for, and only for, failed or skipped annotations")
        return self


OBSERVATION_CONTRACT_MODELS = (
    EstimatorDeclaration,
    PoseSample,
    PoseRevisionBatch,
    SessionEvent,
    EstimatorMeasurement,
    Observation,
    ObservationEstimate,
    CropCapture,
    SemanticAnnotation,
)
"""Top-level observation contracts; JSON Schemas live in packages/contracts/schemas/."""
