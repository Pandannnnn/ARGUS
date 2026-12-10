"""The versioned VLM configuration: checkpoint pins, runtime, bounded inputs and outputs.

One JSON file under ``config/vlm/`` fixes everything that shapes a description: the pinned
checkpoint files, device and precision, the processor bounds (no image splitting, one 512 px
tile and 64 image tokens per image), how the crop and context images are built, the prompt
file and its hash, the output schema and token limit, and the live queue. Its canonical hash
is recorded with every output. Changing any value means a new ``config_id``.

Screening compares checkpoints "with the same criteria" (#93): their configs may differ only
in the model pin, the processor class names and the identity fields. ``task_sha256`` covers
everything else, and the screening configs of one reply format must share it.
"""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, sha256_digest
from pydantic import Field, StringConstraints, model_serializer, model_validator

ConfigId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,49}$")]
GitRevision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Rgb = tuple[
    Annotated[int, Field(ge=0, le=255)],
    Annotated[int, Field(ge=0, le=255)],
    Annotated[int, Field(ge=0, le=255)],
]
SMOLVLM_FILES = (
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
"""Every file a SmolVLM processor and model read. The model card (README.md) is recorded, not
pinned."""
WEIGHT_FILES = SMOLVLM_FILES
MINICPM_V_FILES = (
    "chat_template.jinja",
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "preprocessor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
"""Every file the MiniCPM-V 4.6 processor and model read (no processor_config.json: its
processor settings are in preprocessor_config.json)."""
QWEN3_5_FILES = (
    "chat_template.jinja",
    "config.json",
    "merges.txt",
    "model.safetensors-00001-of-00001.safetensors",
    "model.safetensors.index.json",
    "preprocessor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "video_preprocessor_config.json",
    "vocab.json",
)
"""Every file the Qwen3.5 processor and model read (round 3, owner decision 2026-12-10)."""
GEMMA4_FILES = (
    "chat_template.jinja",
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
"""Every file the Gemma 4 processor and model read (round 3, owner decision 2026-12-10)."""
CROP_MARK = "<image:crop>"
CONTEXT_MARK = "<image:context>"
"""Where the prompt file places the crop and the context image."""

# Each checkpoint family's upstream class names and the files it reads. ARGUS always asks for
# the PIL image-processor backend.
#
# MiniCPM-V 4.6 has no size setting: its image processor resizes each (512 px) image to its own
# ``scale_resolution`` tile, 448 px here, with ``patch_px`` patches merged ``merge``-fold
# ("16x" downsampling), so one image is (448 / 14)² / 16 = 64 tokens. Those values come from the
# pinned preprocessor_config.json and are checked against the config's ``image_seq_len``.
FAMILIES = {
    "Idefics3ForConditionalGeneration": {
        "model_type": "idefics3",
        "processor": "Idefics3Processor",
        "image_processor_type": "Idefics3ImageProcessor",
        "image_processor": "Idefics3ImageProcessorPil",
        "files": SMOLVLM_FILES,
    },
    "SmolVLMForConditionalGeneration": {
        "model_type": "smolvlm",
        "processor": "SmolVLMProcessor",
        "image_processor_type": "SmolVLMImageProcessor",
        "image_processor": "SmolVLMImageProcessorPil",
        "files": SMOLVLM_FILES,
    },
    "MiniCPMV4_6ForConditionalGeneration": {
        "model_type": "minicpmv4_6",
        "processor": "MiniCPMV4_6Processor",
        "image_processor_type": "MiniCPMV4_6ImageProcessor",
        "image_processor": "MiniCPMV4_6ImageProcessorPil",
        "files": MINICPM_V_FILES,
        "tile_px": 448,
        "patch_px": 14,
        "downsample_mode": "16x",
        "merge": 16,
    },
    # Qwen3.5: each image is resized so its pixel count is at most ``max_pixels``; 16 px patches
    # merged 2 × 2 give 64 tokens for a 256 × 256 image (65,536 pixels).
    "Qwen3_5ForConditionalGeneration": {
        "kind": "qwen",
        "model_type": "qwen3_5",
        "processor": "Qwen3VLProcessor",
        "image_processor_type": "Qwen2VLImageProcessorFast",
        "image_processor": "Qwen2VLImageProcessorPil",
        "files": QWEN3_5_FILES,
        "patch_px": 16,
        "merge_size": 2,
        "max_pixels": 65_536,
    },
    # Gemma 4: a soft-token budget (70, 140, 280, 560 or 1120); a square image within the
    # 70-token budget is 384 × 384 px, 24 × 24 patches pooled 3 × 3: 64 tokens.
    "Gemma4ForConditionalGeneration": {
        "kind": "gemma",
        "model_type": "gemma4",
        "processor": "Gemma4Processor",
        "image_processor_type": "Gemma4ImageProcessor",
        "image_processor": "Gemma4ImageProcessorPil",
        "files": GEMMA4_FILES,
        "patch_px": 16,
        "pooling": 3,
        "max_soft_tokens": 70,
    },
}
Architecture = Literal[
    "Idefics3ForConditionalGeneration",
    "SmolVLMForConditionalGeneration",
    "MiniCPMV4_6ForConditionalGeneration",
    "Qwen3_5ForConditionalGeneration",
    "Gemma4ForConditionalGeneration",
]


def minicpm_tokens_per_image(family: dict) -> int:
    return (family["tile_px"] // family["patch_px"]) ** 2 // family["merge"]


class ModelPin(ContractModel):
    repo_id: Annotated[str, Field(min_length=1, max_length=100)]
    revision: GitRevision
    license: Annotated[str, Field(min_length=1, max_length=50)]
    source: Annotated[str, Field(min_length=1, max_length=200)]
    architecture: Architecture
    files: dict[str, Sha256Digest]
    quantization: Literal["bnb-int8", "bnb-nf4"] | None = None
    """How the weights are held on the GPU when bfloat16 does not fit: bitsandbytes 8-bit
    (LLM.int8) or 4-bit NF4 linear layers, bfloat16 compute. ``None`` (omitted from the file and
    the hash) is plain ``runtime.dtype``."""

    @model_validator(mode="after")
    def _all_files(self) -> Self:
        expected = FAMILIES[self.architecture]["files"]
        if set(self.files) != set(expected):
            raise ValueError(f"files must pin exactly {', '.join(expected)}")
        return self

    @model_serializer(mode="wrap")
    def _omit_unquantized(self, handler):
        data = handler(self)
        if data.get("quantization") is None:
            data.pop("quantization", None)
        return data


class Runtime(ContractModel):
    device: Literal["cuda", "cpu"]
    dtype: Literal["bfloat16", "float32"]
    attention: Literal["sdpa", "eager"]


class ProcessorSpec(ContractModel):
    processor: Literal[
        "Idefics3Processor",
        "SmolVLMProcessor",
        "MiniCPMV4_6Processor",
        "Qwen3VLProcessor",
        "Gemma4Processor",
    ]
    image_processor: Literal[
        "Idefics3ImageProcessorPil",
        "SmolVLMImageProcessorPil",
        "MiniCPMV4_6ImageProcessorPil",
        "Qwen2VLImageProcessorPil",
        "Gemma4ImageProcessorPil",
    ]
    do_image_splitting: Literal[False]
    """One tile per image: the token count per request is fixed and small (MiniCPM-V:
    ``slice_mode`` off)."""
    longest_edge_px: int = Field(gt=0, le=2048)
    """The images arrive at this size. SmolVLM: also the processor's ``size`` and
    ``max_image_size``. MiniCPM-V resizes them to its own fixed tile (see ``FAMILIES``)."""
    image_seq_len: int = Field(gt=0)
    """Image tokens per tile, as the checkpoint's processor files declare (SmolVLM's
    processor_config.json; MiniCPM-V's tile, patch and downsampling)."""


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
    strategy: Literal["single", "per_field", "two_step", "forced"]
    """``single``: one reply holds the whole description. ``per_field``: one short question per
    key (the prompt file's ``### fields`` section), each answered on its own over the same two
    images; the answers are joined as ``key: answer`` lines, the reply that is parsed.
    ``two_step`` (v2 form): a first turn asks only whether there is a person and for one
    sentence; a second turn in the same conversation (the prompt file's ``### then`` section)
    asks for the other five keys as JSON. The reply is ``person: <first word of turn 1>`` and
    turn 2 (``argus_vlm.description.two_step_reply``).
    ``forced`` (v3, round 3): constrained decoding. Each enumerated field is the allowed value
    the model scores highest; each list option is kept when the model scores "yes" above "no"
    (strongest first, up to the schema's maximum); only ``description`` is generated freely
    (``max_new_tokens``, ``stop_strings``). The reply is the resulting JSON object, so its
    format is valid by construction."""
    reply_prefix: Annotated[str, Field(max_length=40)]
    """Pinned text the assistant turn starts with; the reply is this prefix plus the generation."""
    stop_strings: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=8)], ...], Field(max_length=4)
    ]
    """Generation also stops once the reply ends with one of these (besides end of turn)."""
    max_new_tokens: int = Field(gt=0, le=512)
    """Per request (``single``), per question (``per_field``) or per turn (``two_step``)."""
    decoding: Literal["greedy"]
    parse: Literal["json-object-optional-fence", "key-value-lines", "person-line-then-json"]
    """How the reply must be laid out (``argus_vlm.description``); nothing is repaired."""

    @model_validator(mode="after")
    def _strategy(self) -> Self:
        if self.strategy == "per_field" and (self.parse, self.reply_prefix) != (
            "key-value-lines",
            "",
        ):
            raise ValueError("per_field answers are joined as key-value lines with no prefix")
        if (self.strategy == "two_step") != (self.parse == "person-line-then-json"):
            raise ValueError("two_step replies, and only they, parse as person-line-then-json")
        if self.strategy == "two_step" and self.reply_prefix:
            raise ValueError("two_step turns have no reply prefix")
        if self.strategy == "forced" and (self.parse, self.reply_prefix) != (
            "json-object-optional-fence",
            "",
        ):
            raise ValueError("forced replies are one JSON object with no prefix")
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
    """SHA-256 of a file, read in 64 KiB pieces. Weights on a Windows drive (WSL's 9p mount) can
    fail a read with ENOMEM when kernel memory is fragmented; such a read is retried."""

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := _read(handle, 1 << 16):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _read(handle, size: int, attempts: int = 8) -> bytes:
    import errno
    import time

    for attempt in range(attempts):
        position = handle.tell()
        try:
            return handle.read(size)
        except OSError as error:
            if error.errno != errno.ENOMEM or attempt == attempts - 1:
                raise
            handle.seek(position)
            time.sleep(0.5 * (attempt + 1))
    return b""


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
    elif config.output.strategy == "two_step":
        split_two_step(text)
    elif config.output.strategy == "forced":
        split_forced(text)
    else:
        split_prompt(text)
    return text


TURN_MARK = "\n### then\n"
"""In a ``two_step`` prompt file, the second turn's text follows this line."""


def split_two_step(text: str) -> tuple[str, str]:
    """``(first turn with both images, second turn's text)`` of a two-step prompt file."""

    if text.count(TURN_MARK) != 1:
        raise PinMismatch("a two-step prompt has exactly one '### then' section")
    first, second = text.split(TURN_MARK)
    split_prompt(first)
    if CROP_MARK in second or CONTEXT_MARK in second or not second.strip():
        raise PinMismatch("the second turn is text only; the images come in the first turn")
    return first, second.strip()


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


def split_forced(text: str) -> tuple[str, dict]:
    """``(intro with both images, questions)`` of a forced (v3) prompt file.

    Sections ``### person``, ``### support`` and ``### description`` hold one question each;
    ``### landmarks``, ``### conditions`` and ``### uncertain`` hold one ``option: question``
    line per allowed value, in the schema's order.
    """

    from argus_vlm.description import CONDITIONS, LANDMARKS, UNCERTAINTIES

    lists = {"landmarks": LANDMARKS, "conditions": CONDITIONS, "uncertain": UNCERTAINTIES}
    order = ("person", "support", "landmarks", "conditions", "uncertain", "description")
    parts = text.split("\n### ")
    intro, sections = parts[0], parts[1:]
    if [section.split("\n", 1)[0].strip() for section in sections] != list(order):
        raise PinMismatch(f"a forced prompt has the sections {', '.join(order)}, in order")
    questions: dict = {}
    for section in sections:
        name, _, body = section.partition("\n")
        name, body = name.strip(), body.strip()
        if name in lists:
            options = {}
            for line in body.splitlines():
                option, sep, question = line.partition(":")
                if not sep or not question.strip():
                    raise PinMismatch(f"bad {name} line: {line!r}")
                options[option.strip()] = question.strip()
            if tuple(options) != lists[name]:
                raise PinMismatch(f"{name} must ask {', '.join(lists[name])}, in order")
            questions[name] = options
        else:
            if not body or "\n" in body:
                raise PinMismatch(f"the {name} section is one question")
            questions[name] = body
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
    if family.get("kind") == "gemma":
        processor = json.loads((weights_dir / "processor_config.json").read_text())
        image = processor.get("image_processor", {})
        expected = {
            "architectures": [config.model.architecture],
            "model_type": family["model_type"],
            "image_processor_type": family["image_processor_type"],
            "processor_class": config.processor.processor,
            "patch_size": family["patch_px"],
            "pooling_kernel_size": family["pooling"],
        }
        actual = {
            "architectures": model.get("architectures"),
            "model_type": model.get("model_type"),
            "image_processor_type": image.get("image_processor_type"),
            "processor_class": processor.get("processor_class"),
            "patch_size": image.get("patch_size"),
            "pooling_kernel_size": image.get("pooling_kernel_size"),
        }
        wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
        if wrong:
            raise PinMismatch(f"the checkpoint's files differ from the config: {wrong}")
        return
    image = json.loads((weights_dir / "preprocessor_config.json").read_text())
    expected = {
        "architectures": [config.model.architecture],
        "model_type": family["model_type"],
        "image_processor_type": family["image_processor_type"],
        "processor_class": config.processor.processor,
    }
    actual = {
        "architectures": model.get("architectures"),
        "model_type": model.get("model_type"),
        "image_processor_type": image.get("image_processor_type"),
    }
    if family.get("kind") == "qwen":
        expected |= {"patch_size": family["patch_px"], "merge_size": family["merge_size"]}
        actual |= {
            "processor_class": image.get("processor_class"),
            "patch_size": image.get("patch_size"),
            "merge_size": image.get("merge_size"),
        }
    elif "tile_px" in family:
        expected |= {
            "scale_resolution": family["tile_px"],
            "patch_size": family["patch_px"],
            "image_seq_len": config.processor.image_seq_len,
        }
        actual |= {
            "processor_class": image.get("processor_class"),
            "scale_resolution": image.get("scale_resolution"),
            "patch_size": image.get("patch_size"),
            "image_seq_len": minicpm_tokens_per_image(family),
        }
    else:
        processor = json.loads((weights_dir / "processor_config.json").read_text())
        expected |= {
            "max_image_size": {"longest_edge": config.processor.longest_edge_px},
            "image_seq_len": config.processor.image_seq_len,
        }
        actual |= {
            "processor_class": processor.get("processor_class"),
            "max_image_size": image.get("max_image_size"),
            "image_seq_len": processor.get("image_seq_len"),
        }
    wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
    if wrong:
        raise PinMismatch(f"the checkpoint's files differ from the config: {wrong}")
