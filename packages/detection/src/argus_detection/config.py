"""The versioned detector configuration: weights pins, preprocessing, thresholds, scheduling.

One JSON file under ``config/detection/`` fixes everything that shapes a detection. Its
canonical hash is recorded with every output, and the preprocessing section's hash is the
contract's ``Detection.preprocessing_sha256``. Changing any value means a new ``config_id``.
"""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, sha256_digest
from pydantic import Field, StringConstraints, model_validator

ConfigId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,49}$")]
"""Short enough that ``<revision>/<config_id>`` fits ``Detection.detector_version``."""
GitRevision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
WEIGHT_FILES = ("config.json", "model.safetensors", "preprocessor_config.json")


class ModelPin(ContractModel):
    repo_id: Annotated[str, Field(min_length=1, max_length=100)]
    revision: GitRevision
    license: Annotated[str, Field(min_length=1, max_length=50)]
    source: Annotated[str, Field(min_length=1, max_length=200)]
    files: dict[str, Sha256Digest]
    person_label: Literal["person"]
    person_class_index: int = Field(ge=0)

    @model_validator(mode="after")
    def _all_files(self) -> Self:
        if set(self.files) != set(WEIGHT_FILES):
            raise ValueError(f"files must pin exactly {', '.join(WEIGHT_FILES)}")
        return self


class Runtime(ContractModel):
    device: Literal["cuda", "cpu"]
    dtype: Literal["float32"]


class InputSpec(ContractModel):
    camera: Literal["left"]
    encoding: Literal["rgb8"]
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)


class Resize(ContractModel):
    height_px: int = Field(gt=0)
    width_px: int = Field(gt=0)
    resample: Literal["bilinear"]
    keep_aspect_ratio: Literal[False]
    """A pure stretch: normalized model boxes map linearly onto the source image."""


class Preprocessing(ContractModel):
    processor: Literal["RTDetrImageProcessor"]
    backend: Literal["pil"]
    """Transformers 5's PIL image-processor backend (``RTDetrImageProcessorPil``)."""
    crop: Literal["none"]
    resize: Resize
    rescale_factor: float = Field(gt=0)
    normalize: Literal[False]
    pad: Literal[False]


class Postprocessing(ContractModel):
    score: str
    box_mapping: str
    clip_to_image: Literal[True]
    nms: Literal["none"]


class Thresholds(ContractModel):
    record_floor: float = Field(ge=0, le=1)
    """Regions scoring at least this are retained, so thresholds can be re-chosen offline."""
    candidate: float = Field(ge=0, le=1)
    """Regions scoring at least this are candidate person regions."""
    max_records_per_image: int = Field(gt=0, le=300)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.record_floor > self.candidate:
            raise ValueError("record_floor must not exceed the candidate threshold")
        return self


class Selection(ContractModel):
    policy: Literal["sensor-time-bins/v1"]
    period_ns: int = Field(gt=0)


class Queue(ContractModel):
    max_pending: int = Field(ge=1, le=100)
    overflow: Literal["drop_oldest"]


class DetectorConfig(ContractModel):
    schema_version: SchemaVersion
    config_id: ConfigId
    status: Annotated[str, Field(min_length=1, max_length=200)]
    model: ModelPin
    runtime: Runtime
    input: InputSpec
    preprocessing: Preprocessing
    postprocessing: Postprocessing
    thresholds: Thresholds
    selection: Selection
    queue: Queue

    @property
    def sha256(self) -> Sha256Digest:
        return sha256_digest(self)

    @property
    def preprocessing_sha256(self) -> Sha256Digest:
        """What ``Detection.preprocessing_sha256`` names: the input, resize and processor file."""

        return sha256_digest(
            _PreprocessingIdentity(
                input=self.input,
                preprocessing=self.preprocessing,
                processor_file=self.model.files["preprocessor_config.json"],
            )
        )

    @property
    def detector_name(self) -> str:
        return self.model.repo_id

    @property
    def detector_version(self) -> str:
        return f"{self.model.revision}/{self.config_id}"


class _PreprocessingIdentity(ContractModel):
    input: InputSpec
    preprocessing: Preprocessing
    processor_file: Sha256Digest


def load_config(path: Path) -> DetectorConfig:
    return DetectorConfig.model_validate_json(Path(path).read_bytes())


def file_sha256(path: Path) -> Sha256Digest:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


class WeightsMismatch(RuntimeError):
    pass


def verify_weights(config: DetectorConfig, weights_dir: Path) -> dict[str, Sha256Digest]:
    """Refuse to load anything but the pinned files. Returns the verified digests."""

    found = {}
    problems = []
    for name, pinned in sorted(config.model.files.items()):
        path = Path(weights_dir) / name
        if not path.is_file():
            problems.append(f"{name}: missing")
            continue
        found[name] = file_sha256(path)
        if found[name] != pinned:
            problems.append(f"{name}: {found[name]} does not match the pinned {pinned}")
    if problems:
        raise WeightsMismatch(
            f"weights in {weights_dir} are not the pinned files: " + "; ".join(problems)
        )
    processor = json.loads((Path(weights_dir) / "preprocessor_config.json").read_text())
    check_processor_config(config, processor)
    return found


def check_processor_config(config: DetectorConfig, processor: dict) -> None:
    """The upstream processor file must do exactly what the config declares."""

    pre = config.preprocessing
    expected = {
        "image_processor_type": pre.processor,
        "do_resize": True,
        "size": {"height": pre.resize.height_px, "width": pre.resize.width_px},
        "resample": 2,  # PIL.Image.BILINEAR
        "do_rescale": True,
        "rescale_factor": pre.rescale_factor,
        "do_normalize": pre.normalize,
        "do_pad": pre.pad,
    }
    wrong = {k: processor.get(k) for k, v in expected.items() if processor.get(k) != v}
    if wrong:
        raise WeightsMismatch(f"preprocessor_config.json differs from the config: {wrong}")
