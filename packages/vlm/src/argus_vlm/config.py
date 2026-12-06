"""The versioned VLM configuration: checkpoint pins, runtime, bounded inputs and outputs.

One JSON file under ``config/vlm/`` fixes everything that shapes a description: the pinned
checkpoint files, device and precision, the processor bounds (no image splitting, one 512 px
tile and 64 image tokens per image), how the crop and context images are built, the prompt
file and its hash, the output schema and token limit, and the live queue. Its canonical hash
is recorded with every output. Changing any value means a new ``config_id``.

Screening compares two checkpoints "with the same criteria" (#93): their configs may differ
only in the model pin, the processor class names and the identity fields. ``task_sha256``
covers everything else, and the two screening configs must share it.
"""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, sha256_digest
from pydantic import Field, StringConstraints, model_validator

ConfigId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,49}$")]
GitRevision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Rgb = tuple[
    Annotated[int, Field(ge=0, le=255)],
    Annotated[int, Field(ge=0, le=255)],
    Annotated[int, Field(ge=0, le=255)],
]
WEIGHT_FILES = (
    "added_tokens.json",
    "chat_template.json",
    "config.json",
    "generation_config.json",
    "merges.txt",
    "model.safetensors",
    "preprocessor_config.json",
    "processor_config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
)
"""Every file the processor and model read. The model card (README.md) is recorded, not pinned."""
CROP_MARK = "<image:crop>"
CONTEXT_MARK = "<image:context>"
"""Where the prompt file places the crop and the context image."""

# Each checkpoint family's upstream class names. Transformers 5 picks the PIL image-processor
# backend when torchvision is absent, which is how ARGUS installs it.
FAMILIES = {
    "Idefics3ForConditionalGeneration": {
        "model_type": "idefics3",
        "processor": "Idefics3Processor",
        "image_processor_type": "Idefics3ImageProcessor",
        "image_processor": "Idefics3ImageProcessorPil",
    },
    "SmolVLMForConditionalGeneration": {
        "model_type": "smolvlm",
        "processor": "SmolVLMProcessor",
        "image_processor_type": "SmolVLMImageProcessor",
        "image_processor": "SmolVLMImageProcessorPil",
    },
}


class ModelPin(ContractModel):
    repo_id: Annotated[str, Field(min_length=1, max_length=100)]
    revision: GitRevision
    license: Annotated[str, Field(min_length=1, max_length=50)]
    source: Annotated[str, Field(min_length=1, max_length=200)]
    architecture: Literal["Idefics3ForConditionalGeneration", "SmolVLMForConditionalGeneration"]
    files: dict[str, Sha256Digest]

    @model_validator(mode="after")
    def _all_files(self) -> Self:
        if set(self.files) != set(WEIGHT_FILES):
            raise ValueError(f"files must pin exactly {', '.join(WEIGHT_FILES)}")
        return self


class Runtime(ContractModel):
    device: Literal["cuda", "cpu"]
    dtype: Literal["bfloat16", "float32"]
    attention: Literal["sdpa", "eager"]


class ProcessorSpec(ContractModel):
    processor: Literal["Idefics3Processor", "SmolVLMProcessor"]
    image_processor: Literal["Idefics3ImageProcessorPil", "SmolVLMImageProcessorPil"]
    do_image_splitting: Literal[False]
    """One tile per image: the token count per request is fixed and small."""
    longest_edge_px: int = Field(gt=0, le=2048)
    """Both the processor's ``size`` and ``max_image_size``. The images arrive at this size."""
    image_seq_len: int = Field(gt=0)
    """Image tokens per tile, as the checkpoint's processor_config.json declares."""


class CropSpec(ContractModel):
    shape: Literal["square"]
    scale: float = Field(ge=1, le=10)
    """Window side = scale × the box's longer side, at least ``min_side_px``."""
    min_side_px: int = Field(gt=0)
    out_px: int = Field(gt=0)
    resample: Literal["bicubic"]


class ContextSpec(ContractModel):
    view: Literal["full_frame"]
    marker: Literal["crop_window_outline"]
    """The crop window is outlined on a copy of the frame; the source image is not changed."""
    marker_rgb: Rgb
    marker_width_px: int = Field(gt=0, le=8)
    letterbox_rgb: Rgb
    """The frame is padded to a square (top and bottom), keeping its aspect ratio."""
    out_px: int = Field(gt=0)
    resample: Literal["bicubic"]


class ImagesSpec(ContractModel):
    source_camera: Literal["left"]
    source_width_px: int = Field(gt=0)
    source_height_px: int = Field(gt=0)
    crop: CropSpec
    context: ContextSpec
    order: tuple[Literal["crop"], Literal["context"]]

    @property
    def sha256(self) -> Sha256Digest:
        return sha256_digest(self)


class PromptSpec(ContractModel):
    file: Annotated[str, StringConstraints(pattern=r"^prompts/[a-z0-9.-]+\.txt$")]
    sha256: Sha256Digest


class OutputSpec(ContractModel):
    schema_id: Literal["argus.vlm-description/v1"]
    strategy: Literal["single", "per_field"]
    """``single``: one reply holds the whole description. ``per_field``: one short question per
    key (the prompt file's ``### fields`` section), each answered on its own over the same two
    images; the answers are joined as ``key: answer`` lines, the reply that is parsed."""
    reply_prefix: Annotated[str, Field(max_length=40)]
    """Pinned text the assistant turn starts with; the reply is this prefix plus the generation."""
    stop_strings: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=8)], ...], Field(max_length=4)
    ]
    """Generation also stops once the reply ends with one of these (besides end of turn)."""
    max_new_tokens: int = Field(gt=0, le=512)
    """Per request (``single``) or per question (``per_field``)."""
    decoding: Literal["greedy"]
    parse: Literal["json-object-optional-fence", "key-value-lines"]
    """How the reply must be laid out (``argus_vlm.description``); nothing is repaired."""

    @model_validator(mode="after")
    def _strategy(self) -> Self:
        if self.strategy == "per_field" and (self.parse, self.reply_prefix) != (
            "key-value-lines",
            "",
        ):
            raise ValueError("per_field answers are joined as key-value lines with no prefix")
        return self


class QueueSpec(ContractModel):
    selection: Literal["top-candidate-newest-frame"]
    """Live: the highest-confidence candidate region of each newly finished detector frame."""
    max_pending: int = Field(ge=1, le=16)
    overflow: Literal["drop_oldest"]
    batch_size: Literal[1]


class VlmConfig(ContractModel):
    schema_version: SchemaVersion
    config_id: ConfigId
    status: Annotated[str, Field(min_length=1, max_length=300)]
    model: ModelPin
    runtime: Runtime
    processor: ProcessorSpec
    images: ImagesSpec
    prompt: PromptSpec
    output: OutputSpec
    queue: QueueSpec

    @model_validator(mode="after")
    def _family(self) -> Self:
        family = FAMILIES[self.model.architecture]
        if (self.processor.processor, self.processor.image_processor) != (
            family["processor"],
            family["image_processor"],
        ):
            raise ValueError(f"{self.model.architecture} uses {family['processor']} classes")
        return self

    @property
    def sha256(self) -> Sha256Digest:
        return sha256_digest(self)

    @property
    def task_sha256(self) -> Sha256Digest:
        """Everything but the checkpoint: what two screened candidates must share."""

        return sha256_digest(
            _TaskIdentity(
                runtime=self.runtime,
                bounds=(
                    self.processor.do_image_splitting,
                    self.processor.longest_edge_px,
                    self.processor.image_seq_len,
                ),
                images=self.images,
                prompt=self.prompt,
                output=self.output,
                queue=self.queue,
            )
        )


class _TaskIdentity(ContractModel):
    runtime: Runtime
    bounds: tuple[bool, int, int]
    images: ImagesSpec
    prompt: PromptSpec
    output: OutputSpec
    queue: QueueSpec


def load_config(path: Path) -> VlmConfig:
    return VlmConfig.model_validate_json(Path(path).read_bytes())


def file_sha256(path: Path) -> Sha256Digest:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


class PinMismatch(RuntimeError):
    pass


def load_prompt(config: VlmConfig, config_path: Path) -> str:
    """The prompt file next to the config, refused unless it matches its pinned hash."""

    path = Path(config_path).parent / config.prompt.file
    digest = file_sha256(path)
    if digest != config.prompt.sha256:
        raise PinMismatch(f"{path}: {digest} does not match the pinned {config.prompt.sha256}")
    text = path.read_text(encoding="utf-8")
    if config.output.strategy == "per_field":
        split_fields(text)
    else:
        split_prompt(text)
    return text


FIELDS_MARK = "\n### fields\n"
"""In a ``per_field`` prompt file, the questions follow this line, one ``key: question`` each."""


def split_fields(text: str) -> tuple[str, dict[str, str]]:
    """``(shared intro with both images, {key: question})`` of a per-field prompt file."""

    from argus_vlm.description import KEYS

    if text.count(FIELDS_MARK) != 1:
        raise PinMismatch("a per-field prompt has exactly one '### fields' section")
    intro, section = text.split(FIELDS_MARK)
    questions = {}
    for line in section.strip().splitlines():
        key, sep, question = line.partition(":")
        if not sep or key.strip() not in KEYS or key.strip() in questions:
            raise PinMismatch(f"bad per-field question line: {line!r}")
        questions[key.strip()] = question.strip()
    if tuple(questions) != KEYS:
        raise PinMismatch(f"per-field questions must be exactly {', '.join(KEYS)}, in order")
    split_prompt(intro)
    return intro, questions


def split_prompt(text: str) -> tuple[str, str, str]:
    """``(before crop, between crop and context, after context)``; each mark exactly once."""

    if text.count(CROP_MARK) != 1 or text.count(CONTEXT_MARK) != 1:
        raise PinMismatch(f"the prompt must contain {CROP_MARK} and {CONTEXT_MARK} once each")
    before, rest = text.split(CROP_MARK)
    if CONTEXT_MARK not in rest:
        raise PinMismatch("the crop image comes before the context image")
    middle, after = rest.split(CONTEXT_MARK)
    return before, middle, after


def verify_weights(config: VlmConfig, weights_dir: Path) -> dict[str, Sha256Digest]:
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
        raise PinMismatch(
            f"weights in {weights_dir} are not the pinned files: " + "; ".join(problems)
        )
    check_upstream_files(config, Path(weights_dir))
    return found


def check_upstream_files(config: VlmConfig, weights_dir: Path) -> None:
    """The checkpoint's own config files must describe what the ARGUS config declares."""

    family = FAMILIES[config.model.architecture]
    model = json.loads((weights_dir / "config.json").read_text())
    image = json.loads((weights_dir / "preprocessor_config.json").read_text())
    processor = json.loads((weights_dir / "processor_config.json").read_text())
    expected = {
        "architectures": [config.model.architecture],
        "model_type": family["model_type"],
        "image_processor_type": family["image_processor_type"],
        "processor_class": config.processor.processor,
        "max_image_size": {"longest_edge": config.processor.longest_edge_px},
        "image_seq_len": config.processor.image_seq_len,
    }
    actual = {
        "architectures": model.get("architectures"),
        "model_type": model.get("model_type"),
        "image_processor_type": image.get("image_processor_type"),
        "processor_class": processor.get("processor_class"),
        "max_image_size": image.get("max_image_size"),
        "image_seq_len": processor.get("image_seq_len"),
    }
    wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
    if wrong:
        raise PinMismatch(f"the checkpoint's files differ from the config: {wrong}")
