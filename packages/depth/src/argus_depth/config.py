"""The versioned depth configuration: stereo matcher, sampling rule, selection and queue.

One JSON file under ``config/depth/`` fixes every number that shapes a depth result. Its
canonical hash is recorded with every output; changing any value means a new ``config_id``.
Pilot configurations are tuned on development evidence only and frozen before held-out
evaluation (#88).
"""

from pathlib import Path
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, sha256_digest
from pydantic import Field, StringConstraints, model_validator

ConfigId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,49}$")]
RULE_ID = "supported-core-mode/v1"


class InputSpec(ContractModel):
    reference: Literal["left"]
    """Disparity is computed for the left image, the detector's image."""
    encoding: Literal["rgb8"]
    grayscale: Literal["opencv-rgb2gray"]
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)


class Sgbm(ContractModel):
    """OpenCV ``StereoSGBM`` parameters, by their OpenCV names."""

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


class Sampling(ContractModel):
    """The fixed sample selection/rejection rule (see :mod:`argus_depth.sampling`)."""

    rule: Literal["supported-core-mode/v1"]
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

    @property
    def sha256(self) -> Sha256Digest:
        return sha256_digest(self)

    @property
    def method_version(self) -> str:
        """``DepthEvidence.method_version``: the rule and the configuration that applied it."""

        return f"{self.sampling.rule}/{self.config_id}"


def load_config(path: Path) -> DepthConfig:
    return DepthConfig.model_validate_json(Path(path).read_bytes())
