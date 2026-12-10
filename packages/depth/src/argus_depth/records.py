"""Image-local depth records: one per detected region, written as JSON lines.

A :class:`DepthSample` is the outcome of the fixed sampling rule for one region: either a
resolved supported sample (an actual left-image pixel, its own disparity, its depth and its
left optical-frame point) or an explicit unresolved reason. Both keep the statistics the rule
judged, so failures can be inspected and replayed. :meth:`DepthSample.evidence` gives the
observation contract's :class:`DepthEvidence` unchanged.

Nothing here holds a pose or a world coordinate: a mission-frame location needs a capture
pose and alignment and belongs to Spatial Memory (#92). The camera-frame point keeps its full
3D position, so height is never discarded or replaced by a ground or water plane.
"""

import uuid
from enum import StrEnum
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, UavId
from argus_contracts.observations import (
    ArtifactRef,
    DepthEvidence,
    Detection,
    FrameName,
    Vector3,
)
from pydantic import UUID4, Field, FiniteFloat, model_validator

DEPTH_RECORD_KIND = "argus.depth-region"
STEREO_RECORD_KIND = "argus.stereo-frame"


class DepthUnresolved(StrEnum):
    """The closed list of reasons a region gets no depth."""

    MISSING_STEREO_PAIR = "missing_stereo_pair"
    """No right image with the left image's exact capture time, or no disparity for it."""
    REGION_TOO_SMALL = "region_too_small"
    NO_VALID_DISPARITY = "no_valid_disparity"
    INSUFFICIENT_VALID_DISPARITY = "insufficient_valid_disparity"
    AMBIGUOUS_SURFACES = "ambiguous_surfaces"
    """No single surface holds enough of the core: several depths compete."""
    NEARER_SURFACE_IN_REGION = "nearer_surface_in_region"
    """Part of the region is nearer than the selected surface: background was selected
    behind the person, or something occludes them. Depth cannot tell which."""
    OUT_OF_RANGE = "out_of_range"
    TOO_NEAR = "too_near"
    """``supported-core-mode/v2``: the supported sample sits at the matcher's search ceiling,
    so the surface may be nearer than the search reaches and its disparity is no depth."""


class PixelRect(ContractModel):
    """Inclusive pixel-index rectangle in the left image."""

    u0: int = Field(ge=0)
    v0: int = Field(ge=0)
    u1: int = Field(ge=0)
    v1: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.u1 < self.u0 or self.v1 < self.v0:
            raise ValueError("an empty rectangle")
        return self

    @property
    def pixels(self) -> int:
        return (self.u1 - self.u0 + 1) * (self.v1 - self.v0 + 1)


class Sample(ContractModel):
    """One actual left-image pixel and its own matcher disparity."""

    u_px: int = Field(ge=0)
    v_px: int = Field(ge=0)
    disparity_px: FiniteFloat


class Point(ContractModel):
    x_m: FiniteFloat
    y_m: FiniteFloat
    z_m: FiniteFloat = Field(gt=0)


class DepthSample(ContractModel):
    status: Literal["resolved", "unresolved"]
    reason: DepthUnresolved | None = None
    region: PixelRect | None = None
    core: PixelRect | None = None
    core_pixels: int = Field(default=0, ge=0)
    core_valid: int = Field(default=0, ge=0)
    region_valid: int = Field(default=0, ge=0)
    tolerance_px: FiniteFloat | None = Field(default=None, gt=0)
    mode_fraction: FiniteFloat | None = Field(default=None, ge=0, le=1)
    nearer_fraction: FiniteFloat | None = Field(default=None, ge=0, le=1)
    mode_disparity_range_px: tuple[FiniteFloat, FiniteFloat] | None = None
    surroundings_same_surface_fraction: FiniteFloat | None = Field(default=None, ge=0, le=1)
    """Share of valid pixels in a ring around the box on the selected surface. Informational:
    a person on a roof is often indistinguishable from it in depth."""
    candidate: Sample | None = None
    """The supported sample the rule chose; kept for inspection when it was then rejected."""
    depth_m: FiniteFloat | None = Field(default=None, gt=0)
    point_camera: Point | None = None
    """The resolved sample in the left optical frame (z forward, x right, y down)."""
    surface_attribution: Literal["unverified"] = "unverified"
    """Depth consistency does not prove that the selected surface belongs to the person."""

    @property
    def valid_fraction(self) -> float:
        return self.core_valid / self.core_pixels if self.core_pixels else 0.0

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        resolved = self.status == "resolved"
        if resolved == (self.reason is not None):
            raise ValueError("an unresolved sample has a reason; a resolved one has none")
        if resolved and (self.candidate is None or self.point_camera is None):
            raise ValueError("a resolved sample has its pixel and camera-frame point")
        if not resolved and (self.point_camera is not None or self.depth_m is not None):
            raise ValueError("an unresolved sample has no depth or point")
        if self.core_valid > self.core_pixels:
            raise ValueError("more valid core samples than core pixels")
        return self

    def evidence(self, method_version: str) -> DepthEvidence:
        """The observation contract's depth evidence for this region."""

        resolved = self.status == "resolved"
        return DepthEvidence(
            method_version=method_version,
            disparity_px=self.candidate.disparity_px if resolved else None,
            depth_m=self.depth_m if resolved else None,
            valid_pixel_fraction=self.valid_fraction,
        )


class StereoTiming(ContractModel):
    received_wall_ns: int | None = Field(default=None, ge=0)
    started_wall_ns: int | None = Field(default=None, ge=0)
    finished_wall_ns: int | None = Field(default=None, ge=0)
    matcher_ms: FiniteFloat | None = Field(default=None, ge=0)
    write_ms: FiniteFloat | None = Field(default=None, ge=0)

    @property
    def latency_ms(self) -> float | None:
        if self.received_wall_ns is None or self.finished_wall_ns is None:
            return None
        return (self.finished_wall_ns - self.received_wall_ns) / 1e6


class StereoFrameRecord(ContractModel):
    """One selected stereo capture: both images and the disparity, or why there is none."""

    schema_version: SchemaVersion
    kind: Literal["argus.stereo-frame"]
    run_id: UUID4
    uav_id: UavId
    camera_frame: FrameName
    capture_time_ns: int = Field(ge=0)
    status: Literal["processed", "skipped", "failed"]
    reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    left_image: ArtifactRef | None = None
    right_image: ArtifactRef | None = None
    disparity: ArtifactRef | None = None
    config_id: Annotated[str, Field(min_length=1, max_length=64)]
    config_sha256: Sha256Digest
    calibration_sha256: Sha256Digest
    timing: StereoTiming

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        processed = self.status == "processed"
        if processed != (self.reason is None):
            raise ValueError("a processed record has no reason; others have one")
        if processed and None in (self.left_image, self.right_image, self.disparity):
            raise ValueError("a processed record has both images and the disparity")
        return self


class DepthRegionRecord(ContractModel):
    """The depth outcome for one detector region, with everything needed to re-check it."""

    schema_version: SchemaVersion
    kind: Literal["argus.depth-region"]
    run_id: UUID4
    image_id: Annotated[str, Field(min_length=1, max_length=200)]
    uav_id: UavId
    camera_frame: FrameName
    capture_time_ns: int = Field(ge=0)
    candidate_id: uuid.UUID | None = None
    """The detector's region ID; None for a region supplied another way (a box file)."""
    detection: Detection
    left_image: ArtifactRef
    """The detector's image as the detector recorded it (path in the detection run). The depth
    run's ``left/<t>.png`` is the identical file, checked before judging."""
    right_image: ArtifactRef | None
    """Path in the depth run; None when the pair is missing."""
    disparity: ArtifactRef | None
    """Path in the depth run; None when the pair is missing."""
    calibration_sha256: Sha256Digest
    config_id: Annotated[str, Field(min_length=1, max_length=64)]
    config_sha256: Sha256Digest
    sample: DepthSample
    depth_evidence: DepthEvidence
    point_body: Vector3 | None = None
    """The resolved point in the UAV body frame via the calibrated extrinsics. Body z is not
    a height above ground: it is relative to the UAV."""
