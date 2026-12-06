"""Image-local detection records: one per selected image, written as JSON lines.

Each scored region embeds the observation contract's :class:`Detection` (box, confidence,
detector identity and preprocessing hash) unchanged, so a later stage can build an
:class:`~argus_contracts.observations.Observation` from it once depth and pose exist. The
record also keeps what that later stage needs and the detector must not lose: the source
image as a content-addressed artifact, its capture time and camera frame, how the image was
selected, and what happened to it (processed, skipped or failed). Zero-detection images
are records too. Nothing here holds poses, world coordinates or evaluator truth.
"""

import uuid
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, UavId
from argus_contracts.observations import ArtifactRef, Detection, FrameName
from pydantic import UUID4, Field, FiniteFloat, model_validator

RECORD_KIND = "argus.detection-frame"
_CANDIDATE_NAMESPACE = uuid.UUID("5d0f3f8e-6a1b-4f4e-9a52-8b7c0de1a087")


def candidate_id(image_sha256: str, config_sha256: str, query_index: int) -> uuid.UUID:
    """The same image under the same configuration always yields the same region IDs."""

    return uuid.uuid5(_CANDIDATE_NAMESPACE, f"{image_sha256}|{config_sha256}|{query_index}")


def image_id(uav_id: str, camera_frame: str, capture_time_ns: int) -> str:
    """Stable capture identity: UAV, camera frame and sensor time."""

    return f"{uav_id}/{camera_frame.rsplit('/', 1)[-1]}/{capture_time_ns}"


class Region(ContractModel):
    """One scored person region in the source image."""

    candidate_id: uuid.UUID
    rank: int = Field(ge=0)
    """Position by descending confidence among this image's retained regions."""
    query_index: int = Field(ge=0)
    """The model query that produced it."""
    candidate: bool
    """Confidence at or above the configured candidate threshold."""
    detection: Detection
    model_box_cxcywh: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]
    """The model's normalized box before mapping and clipping, for provenance."""


class SelectionRef(ContractModel):
    policy: Literal["sensor-time-bins/v1"]
    period_ns: int = Field(gt=0)
    bin_index: int = Field(ge=0)
    offset_ns: int = Field(ge=0)
    missed_bins_before: int = Field(ge=0)
    """Bins since the previous selection with no frame at all (dropped or never sent)."""


class SourceRef(ContractModel):
    kind: Literal["ros_topic", "bag", "replay"]
    topic: Annotated[str, Field(max_length=200)] | None = None
    location: Annotated[str, Field(max_length=500)] | None = None
    """The bag directory or the earlier run whose images are replayed."""
    message_index: int | None = Field(default=None, ge=0)
    """Index of the message on its topic (bag and live sources)."""


class Timing(ContractModel):
    """Wall-clock processing time. Simulation time is the capture time alone."""

    received_wall_ns: int | None = Field(default=None, ge=0)
    started_wall_ns: int | None = Field(default=None, ge=0)
    finished_wall_ns: int | None = Field(default=None, ge=0)
    image_write_ms: FiniteFloat | None = Field(default=None, ge=0)
    preprocess_ms: FiniteFloat | None = Field(default=None, ge=0)
    inference_ms: FiniteFloat | None = Field(default=None, ge=0)
    postprocess_ms: FiniteFloat | None = Field(default=None, ge=0)

    @property
    def latency_ms(self) -> float | None:
        """Receipt of the frame to its finished record."""

        if self.received_wall_ns is None or self.finished_wall_ns is None:
            return None
        return (self.finished_wall_ns - self.received_wall_ns) / 1e6


class FrameRecord(ContractModel):
    schema_version: SchemaVersion
    kind: Literal["argus.detection-frame"]
    run_id: UUID4
    image_id: Annotated[str, Field(min_length=1, max_length=200)]
    uav_id: UavId
    camera_frame: FrameName
    capture_time_ns: int = Field(ge=0)
    source: SourceRef
    selection: SelectionRef
    status: Literal["processed", "skipped", "failed"]
    reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    image: ArtifactRef | None = None
    image_width_px: int = Field(gt=0)
    image_height_px: int = Field(gt=0)
    config_id: Annotated[str, Field(min_length=1, max_length=64)]
    config_sha256: Sha256Digest
    regions: tuple[Region, ...] = ()
    degenerate_regions: int = Field(default=0, ge=0)
    """Regions above the floor that had no area left inside the image after clipping."""
    timing: Timing

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.image_id != image_id(self.uav_id, self.camera_frame, self.capture_time_ns):
            raise ValueError("image_id must be uav/camera/capture_time_ns")
        if not self.camera_frame.endswith("_optical"):
            raise ValueError("camera_frame must be an optical frame")
        if self.status == "processed":
            if self.image is None or self.reason is not None:
                raise ValueError("a processed record has its image and no reason")
        else:
            if self.reason is None or self.regions:
                raise ValueError("a skipped or failed record has a reason and no regions")
        ranks = [region.rank for region in self.regions]
        if ranks != list(range(len(ranks))):
            raise ValueError("regions are ranked 0..n-1 in order")
        confidences = [region.detection.confidence for region in self.regions]
        if confidences != sorted(confidences, reverse=True):
            raise ValueError("regions are ordered by descending confidence")
        for region in self.regions:
            box = region.detection.box
            # The same strict rule as Observation, so every region can become one.
            if (
                box.x_px + box.width_px > self.image_width_px
                or box.y_px + box.height_px > self.image_height_px
            ):
                raise ValueError("every region must lie inside the source image")
        return self
