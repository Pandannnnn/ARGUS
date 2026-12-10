"""The versioned depth configuration: stereo matcher, sampling rule, selection and queue.

One JSON file under ``config/depth/`` fixes every number that shapes a depth result. Its
canonical hash is recorded with every output; changing any value means a new ``config_id``.
Pilot configurations are tuned on development evidence only and frozen before held-out
evaluation (#88).

Fields added after ``sgbm-pilot-v1`` was frozen (#147) are left out of the canonical JSON
while they are absent, so that configuration keeps its pinned hash.
"""

from pathlib import Path
from typing import Annotated, ClassVar, Literal, Self

from argus_contracts.common import (
    AddedFieldsModel,
    ContractModel,
    SchemaVersion,
    Sha256Digest,
    sha256_digest,
)
from pydantic import Field, StringConstraints, model_validator

ConfigId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,49}$")]
RULE_V1 = "supported-core-mode/v1"
RULE_V2 = "supported-core-mode/v2"
"""``v1`` plus the search-ceiling guard (#147)."""


class InputSpec(ContractModel):
    reference: Literal["left"]
    """Disparity is computed for the left image, the detector's image."""
    encoding: Literal["rgb8"]
    grayscale: Literal["opencv-rgb2gray"]
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)


class Sgbm(AddedFieldsModel):
    """OpenCV ``StereoSGBM`` parameters, by their OpenCV names, and the left-border padding."""

    _omitted_when_none: ClassVar[frozenset[str]] = frozenset({"left_padding_px"})

    min_disparity: int
    num_disparities: int = Field(gt=0)
    block_size: int = Field(ge=1, le=11)
    p1: int = Field(ge=0)
    p2: int = Field(gt=0)
    disp12_max_diff: int
    """Left-right consistency in whole pixels; negative disables the check."""
    uniqueness_ratio: int = Field(ge=0, le=100)
    speckle_window_size: int = Field(ge=0)
    speckle_range: int = Field(ge=0)
    pre_filter_cap: int = Field(gt=0)
    mode: Literal["sgbm", "hh", "sgbm_3way", "hh4"]
    left_padding_px: int | None = Field(default=None, ge=1, le=256)
    """Blank (zero) columns added to the left of both grayscale images before matching and
    cropped from the result (#147). Without them a left-reference search cannot reach the
    first ``max_disparity_px`` columns of the left image, which stay invalid."""

    @property
    def max_disparity_px(self) -> int:
        """The search ceiling: the largest disparity the matcher can return."""

        return self.min_disparity + self.num_disparities - 1

    @model_validator(mode="after")
    def _valid(self) -> Self:
        if self.num_disparities % 16:
            raise ValueError("num_disparities must be a multiple of 16")
        if self.block_size % 2 == 0:
            raise ValueError("block_size must be odd")
        if self.p2 <= self.p1:
            raise ValueError("p2 must exceed p1")
        return self


class Runtime(ContractModel):
    device: Literal["cpu"]
    threads: int = Field(ge=1, le=16)


class Sampling(AddedFieldsModel):
    """The fixed sample selection/rejection rule (see :mod:`argus_depth.sampling`)."""

    _omitted_when_none: ClassVar[frozenset[str]] = frozenset({"ceiling_disparity_px"})

    rule: Literal["supported-core-mode/v1", "supported-core-mode/v2"]
    core_width_fraction: float = Field(gt=0, le=1)
    core_height_fraction: float = Field(gt=0, le=1)
    min_core_samples: int = Field(ge=1)
    """Core pixels needed before the region is judged at all."""
    min_valid_fraction: float = Field(gt=0, le=1)
    """Valid disparities needed in the core."""
    surface_depth_m: float = Field(gt=0)
    """Half-width, in depth, of what counts as one surface."""
    noise_floor_px: float = Field(gt=0)
    """The surface window never shrinks below this disparity half-width (matcher noise)."""
    min_mode_fraction: float = Field(gt=0, le=1)
    """The supported surface must hold this share of the core's valid samples."""
    max_nearer_fraction: float = Field(ge=0, le=1)
    """A share of the whole region's valid samples nearer than the selected surface (by more
    than its window) above this makes the region ambiguous: background selected behind the
    person, or an occluder in front of them."""
    min_disparity_px: float = Field(gt=0)
    """The far limit: smaller disparities are out of range (too imprecise to use)."""
    surroundings_ring_px: int = Field(ge=1)
    """Width of the ring around the box used only for the informational surroundings flag."""
    ceiling_disparity_px: float | None = Field(default=None, gt=0)
    """``supported-core-mode/v2`` only, the near limit: a supported sample at or above this
    disparity sits at the matcher's search ceiling, where the true surface may be nearer
    than the search reaches, so it is ``too_near`` instead of a depth."""

    @model_validator(mode="after")
    def _guard(self) -> Self:
        if (self.rule == RULE_V2) != (self.ceiling_disparity_px is not None):
            raise ValueError(f"{RULE_V2}, and only it, has a ceiling_disparity_px")
        if self.ceiling_disparity_px is not None and (
            self.ceiling_disparity_px <= self.min_disparity_px
        ):
            raise ValueError("the ceiling must lie above the far limit")
        return self


class Selection(ContractModel):
    policy: Literal["sensor-time-bins/v1"]
    period_ns: int = Field(gt=0)


class Queue(ContractModel):
    max_pending: int = Field(ge=1, le=100)
    overflow: Literal["drop_oldest"]


class DepthConfig(ContractModel):
    schema_version: SchemaVersion
    config_id: ConfigId
    status: Annotated[str, Field(min_length=1, max_length=300)]
    input: InputSpec
    sgbm: Sgbm
    runtime: Runtime
    sampling: Sampling
    selection: Selection
    queue: Queue

    @model_validator(mode="after")
    def _ceiling_reachable(self) -> Self:
        ceiling = self.sampling.ceiling_disparity_px
        if ceiling is not None and ceiling > self.sgbm.max_disparity_px:
            raise ValueError("the ceiling guard lies beyond the matcher's search range")
        return self

    @property
    def sha256(self) -> Sha256Digest:
        return sha256_digest(self)

    @property
    def method_version(self) -> str:
        """``DepthEvidence.method_version``: the rule and the configuration that applied it."""

        return f"{self.sampling.rule}/{self.config_id}"


def load_config(path: Path) -> DepthConfig:
    return DepthConfig.model_validate_json(Path(path).read_bytes())
