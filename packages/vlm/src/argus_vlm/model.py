"""The model seam: a VLM takes a crop and a context image and returns its raw reply.

:class:`TransformersVlmModel` loads a pinned SmolVLM or MiniCPM-V checkpoint through Hugging
Face Transformers (native classes, no remote code). It imports torch lazily, loads only
verified local files, never contacts the network, and refuses a processor or model that
differs from the config: another class, image splitting, another tile size or token count, or
incompletely loaded weights. Tests substitute a controlled model with the same methods.

The output strategy decides how many generations one request takes:

- ``single``: one generation; the reply is the pinned reply prefix plus the generated text;
- ``per_field``: one short question per key over the same two images; each answer is its
  first line (enumerated answers lowercased, one trailing full stop removed) and the reply is
  the ``key: answer`` lines. Every generated text is kept as well;
- ``two_step`` (v2 form): two turns of one conversation over the same two images. Turn 1 asks
  whether there is a person and for one sentence; turn 2, with turn 1 in the history, asks for
  the other five keys as JSON. The reply is ``person: <first word of turn 1>`` and turn 2.
"""

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

from argus_vlm.config import (
    FAMILIES,
    PinMismatch,
    VlmConfig,
    minicpm_tokens_per_image,
    split_fields,
    split_prompt,
    split_two_step,
    verify_weights,
)
from argus_vlm.description import two_step_reply


@dataclass(frozen=True)
class Generation:
    reply: str
    """What is parsed: the whole assistant turn (``single``) or the joined answers."""
    generated: str
    """Only what the model generated (per question, joined by newlines)."""
    prompt_tokens: int
    generated_tokens: int
    hit_token_limit: bool
    preprocess_ms: float
    generate_ms: float


class VlmModel(Protocol):
    def generate(self, crop: Image.Image, context: Image.Image) -> Generation: ...

    def describe(self) -> dict:
        """Runtime facts for the run manifest (versions, device, memory)."""
        ...


def chat_messages(prompt: str) -> list[dict]:
    """One user turn: text and images in the prompt file's order, crop first."""

    before, middle, after = split_prompt(prompt)
    content: list[dict] = []
    for text in (before, middle):
        if text.strip():
            content.append({"type": "text", "text": text.strip()})
        content.append({"type": "image"})
    if after.strip():
        content.append({"type": "text", "text": after.strip()})
    return [{"role": "user", "content": content}]


def field_answer(key: str, generated: str) -> str:
    """A per-field answer: its first line, trimmed. Enumerated answers are also lowercased and
    lose one trailing full stop ("Yes." is "yes"); the vocabulary check stays strict."""

    lines = generated.strip().splitlines()
    answer = lines[0].strip() if lines else ""
    if key != "description":
        answer = answer.lower()
        if answer.endswith("."):
            answer = answer[:-1].rstrip()
    return answer


def check_loaded_processor(config: VlmConfig, processor) -> None:
    """The processor as loaded (library defaults included) must match the declared bounds."""

    family = FAMILIES[config.model.architecture]
    if "tile_px" in family:
        return _check_minicpm_processor(config, family, processor)
    image = processor.image_processor
    size = image.size
    longest = size.get("longest_edge") if isinstance(size, dict) else size.longest_edge
    actual = {
        "processor": type(processor).__name__,
        "image_processor": type(image).__name__,
        "do_image_splitting": bool(image.do_image_splitting),
        "size": longest,
        "max_image_size": image.max_image_size.get("longest_edge"),
        "image_seq_len": int(processor.image_seq_len),
    }
    spec = config.processor
    expected = {
        "processor": spec.processor,
        "image_processor": spec.image_processor,
        "do_image_splitting": spec.do_image_splitting,
        "size": spec.longest_edge_px,
        "max_image_size": spec.longest_edge_px,
        "image_seq_len": spec.image_seq_len,
    }
    wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
    if wrong:
        raise PinMismatch(f"the loaded processor differs from the config: {wrong}")


def _check_minicpm_processor(config: VlmConfig, family: dict, processor) -> None:
    image = processor.image_processor
    divisor = 4 if image.downsample_mode == "4x" else 16
    actual = {
        "processor": type(processor).__name__,
        "image_processor": type(image).__name__,
        "slice_mode": bool(image.slice_mode),
        "processor_slice_mode": bool(processor.slice_mode),
        "scale_resolution": image.scale_resolution,
        "patch_size": image.patch_size,
        "downsample_mode": image.downsample_mode,
        "image_seq_len": (image.scale_resolution // image.patch_size) ** 2 // divisor,
    }
    expected = {
        "processor": config.processor.processor,
        "image_processor": config.processor.image_processor,
        "slice_mode": config.processor.do_image_splitting,
        "processor_slice_mode": config.processor.do_image_splitting,
        "scale_resolution": family["tile_px"],
        "patch_size": family["patch_px"],
        "downsample_mode": family["downsample_mode"],
        "image_seq_len": minicpm_tokens_per_image(family),
    }
    if expected["image_seq_len"] != config.processor.image_seq_len:
        raise PinMismatch("the config's image_seq_len is not the family's tile token count")
    wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
    if wrong:
        raise PinMismatch(f"the loaded processor differs from the config: {wrong}")


def image_processor_options(config: VlmConfig) -> dict:
    """What ARGUS sets on the checkpoint's image processor: the PIL backend, one tile."""

    family = FAMILIES[config.model.architecture]
    if "tile_px" in family:
        return {
            "backend": "pil",
            "slice_mode": config.processor.do_image_splitting,
            "downsample_mode": family["downsample_mode"],
        }
    edge = config.processor.longest_edge_px
    return {
        "backend": "pil",
        "do_image_splitting": config.processor.do_image_splitting,
        "size": {"longest_edge": edge},
        "max_image_size": {"longest_edge": edge},
    }


class TransformersVlmModel:
    def __init__(
        self, config: VlmConfig, weights_dir: Path, prompt: str, device: str | None = None
    ):
        import torch
        import transformers
        from transformers import AutoImageProcessor, AutoModelForImageTextToText, AutoProcessor

        self.config = config
        self.weights_dir = Path(weights_dir)
        self.verified_files = verify_weights(config, self.weights_dir)
        self.device = device or config.runtime.device
        if self.device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but torch sees no CUDA device")
        self._torch = torch
        self._transformers_version = transformers.__version__
        # The PIL image backend, as pinned. The rest of the processor (tokenizer, chat template
        # and, for SmolVLM2 and MiniCPM-V, an unused video processor) comes from the checkpoint
        # as it is.
        image_processor = AutoImageProcessor.from_pretrained(
            self.weights_dir, local_files_only=True, **image_processor_options(config)
        )
        self.processor = AutoProcessor.from_pretrained(
            self.weights_dir, local_files_only=True, image_processor=image_processor
        )
        check_loaded_processor(config, self.processor)
        dtype = getattr(torch, config.runtime.dtype)
        self.model, info = AutoModelForImageTextToText.from_pretrained(
            self.weights_dir,
            local_files_only=True,
            dtype=dtype,
            attn_implementation=config.runtime.attention,
            output_loading_info=True,
        )
        if type(self.model).__name__ != config.model.architecture:
            raise PinMismatch(
                f"loaded {type(self.model).__name__}, not {config.model.architecture}"
            )
        self.loading_info = {key: sorted(map(str, value)) for key, value in info.items()}
        incomplete = {
            key: self.loading_info.get(key)
            for key in ("missing_keys", "mismatched_keys")
            if self.loading_info.get(key)
        }
        if incomplete:
            raise PinMismatch(f"the checkpoint did not load completely: {incomplete}")
        self.model.to(self.device).eval()
        # MiniCPM-V: each image must reach the model as exactly its tile's placeholder tokens.
        minicpm = "tile_px" in FAMILIES[config.model.architecture]
        self.image_token_id = self.processor.image_token_id if minicpm else None
        self.reply_prefix = config.output.reply_prefix
        self.prompts = self._prompts(prompt)
        self.warmup_ms = None

    def _prompts(self, prompt: str) -> list[tuple[str | None, str]]:
        """``(key or None, chat text)`` per question: one for ``single``, one per key else."""

        template = self.processor.apply_chat_template
        if self.config.output.strategy == "single":
            text = template(chat_messages(prompt), add_generation_prompt=True)
            return [(None, text + self.reply_prefix)]
        if self.config.output.strategy == "two_step":
            first, self.second_turn = split_two_step(prompt)
            self.first_chat = chat_messages(first)
            return [(None, template(self.first_chat, add_generation_prompt=True))]
        intro, questions = split_fields(prompt)
        return [
            (key, template(chat_messages(f"{intro.rstrip()}\n{q}"), add_generation_prompt=True))
            for key, q in questions.items()
        ]

    def _sync(self) -> None:
        if self.device == "cuda":
            self._torch.cuda.synchronize()

    def warm_up(self) -> float:
        """One generation on blank images so CUDA setup is not counted as request latency."""

        side = self.config.processor.longest_edge_px
        blank = Image.new("RGB", (side, side))
        start = time.perf_counter()
        self.generate(blank, blank, max_new_tokens=4)
        self.warmup_ms = (time.perf_counter() - start) * 1e3
        return self.warmup_ms

    def _one(self, text: str, crop: Image.Image, context: Image.Image, limit: int):
        torch = self._torch
        start = time.perf_counter()
        inputs = self.processor(text=text, images=[[crop, context]], return_tensors="pt").to(
            self.device
        )
        if "pixel_values" in inputs:
            inputs["pixel_values"] = inputs["pixel_values"].to(self.model.dtype)
        prompt_tokens = int(inputs["input_ids"].shape[1])
        if self.image_token_id is not None:
            image_tokens = int((inputs["input_ids"] == self.image_token_id).sum())
            if image_tokens != 2 * self.config.processor.image_seq_len:
                raise PinMismatch(f"{image_tokens} image tokens for two images")
        self._sync()
        prepared = time.perf_counter()
        with torch.inference_mode():
            output = self.model.generate(
                **inputs,
                do_sample=False,
                num_beams=1,
                max_new_tokens=limit,
                stop_strings=list(self.config.output.stop_strings) or None,
                tokenizer=self.processor.tokenizer,
            )
        self._sync()
        finished = time.perf_counter()
        new = output[0, prompt_tokens:]
        generated = self.processor.decode(new, skip_special_tokens=True)
        return generated, prompt_tokens, int(new.shape[0]), prepared - start, finished - prepared

    def generate(
        self, crop: Image.Image, context: Image.Image, max_new_tokens: int | None = None
    ) -> Generation:
        limit = max_new_tokens or self.config.output.max_new_tokens
        if self.config.output.strategy == "two_step":
            return self._two_step(crop, context, limit)
        texts, lines = [], []
        prompt_tokens = generated_tokens = 0
        hit = False
        pre_s = gen_s = 0.0
        for key, text in self.prompts:
            generated, n_prompt, n_new, pre, gen = self._one(text, crop, context, limit)
            texts.append(generated)
            if key is not None:
                lines.append(f"{key}: {field_answer(key, generated)}")
            prompt_tokens += n_prompt
            generated_tokens += n_new
            hit = hit or n_new >= limit
            pre_s += pre
            gen_s += gen
        if self.config.output.strategy == "single":
            reply, generated = self.reply_prefix + texts[0], texts[0]
        else:
            reply, generated = "\n".join(lines), "\n".join(texts)
        return Generation(
            reply=reply,
            generated=generated,
            prompt_tokens=prompt_tokens,
            generated_tokens=generated_tokens,
            hit_token_limit=hit,
            preprocess_ms=pre_s * 1e3,
            generate_ms=gen_s * 1e3,
        )

    def _two_step(self, crop: Image.Image, context: Image.Image, limit: int) -> Generation:
        first, n1, g1, pre1, gen1 = self._one(self.prompts[0][1], crop, context, limit)
        chat = self.first_chat + [
            {"role": "assistant", "content": [{"type": "text", "text": first.strip()}]},
            {"role": "user", "content": [{"type": "text", "text": self.second_turn}]},
        ]
        text = self.processor.apply_chat_template(chat, add_generation_prompt=True)
        second, n2, g2, pre2, gen2 = self._one(text, crop, context, limit)
        return Generation(
            reply=two_step_reply(first, second),
            generated=f"[turn 1] {first}\n[turn 2] {second}",
            prompt_tokens=n1 + n2,
            generated_tokens=g1 + g2,
            hit_token_limit=g1 >= limit or g2 >= limit,
            preprocess_ms=(pre1 + pre2) * 1e3,
            generate_ms=(gen1 + gen2) * 1e3,
        )

    def describe(self) -> dict:
        torch = self._torch
        facts = {
            "adapter": "TransformersVlmModel",
            "weights_dir": str(self.weights_dir),
            "verified_files": self.verified_files,
            "device": self.device,
            "dtype": self.config.runtime.dtype,
            "output_strategy": self.config.output.strategy,
            "torch": torch.__version__,
            "torch_cuda": torch.version.cuda,
            "transformers": self._transformers_version,
            "processor": type(self.processor).__name__,
            "image_processor": type(self.processor.image_processor).__name__,
            "model_class": type(self.model).__name__,
            "parameters": sum(p.numel() for p in self.model.parameters()),
            "loading_info": self.loading_info,
            "warmup_ms": self.warmup_ms,
        }
        if self.device == "cuda":
            facts["gpu"] = torch.cuda.get_device_name(0)
            facts["gpu_max_memory_allocated_mb"] = round(
                torch.cuda.max_memory_allocated() / 2**20, 1
            )
            facts["gpu_max_memory_reserved_mb"] = round(torch.cuda.max_memory_reserved() / 2**20, 1)
        return facts
