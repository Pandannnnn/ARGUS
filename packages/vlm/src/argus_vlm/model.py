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
  the other five keys as JSON. The reply is ``person: <first word of turn 1>`` and turn 2;
- ``forced`` (v3): constrained decoding. ``person`` and ``support`` are the allowed value with
  the highest log-likelihood as the whole answer; each list option is a yes/no question kept
  when "yes" outscores "no" (strongest first, up to the schema's maximum); ``description`` is
  generated. The reply is that JSON object; every score is kept as the generated text.

A request may carry a deadline (``time.monotonic()``, #94). The adapter checks it before every
forward pass and bounds each generation with Transformers' ``max_time``, so an over-long
request stops within one forward pass and raises :class:`InferenceTimeout` instead of holding
the GPU.
"""

import json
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
    split_forced,
    split_prompt,
    split_two_step,
    verify_weights,
)
from argus_vlm.description import (
    MAX_CONDITIONS,
    MAX_LANDMARKS,
    MAX_UNCERTAINTIES,
    PERSON,
    SUPPORT,
    two_step_reply,
)

LIST_LIMITS = {
    "landmarks": MAX_LANDMARKS,
    "conditions": MAX_CONDITIONS,
    "uncertain": MAX_UNCERTAINTIES,
}
GEMMA_PLE = "model.language_model.embed_tokens_per_layer"
"""Gemma 4's per-layer embedding table (2.35 B parameters): a lookup, kept in CPU memory."""


class InferenceTimeout(TimeoutError):
    """The request passed its deadline; the model stopped and stays usable."""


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
    def generate(
        self, crop: Image.Image, context: Image.Image, *, deadline: float | None = None
    ) -> Generation:
        """``deadline``: ``time.monotonic()`` after which the request stops with
        :class:`InferenceTimeout` (None: no limit)."""
        ...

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


def forced_choice(scores: dict[str, float], options: tuple[str, ...]) -> str:
    """The allowed value with the highest score; on a tie, the earlier one in the schema."""

    return max(options, key=lambda option: (scores[option], -options.index(option)))


def forced_list(margins: dict[str, float], limit: int) -> list[str]:
    """Options whose "yes" outscores "no", strongest first, at most ``limit``."""

    kept = sorted((o for o in margins if margins[o] > 0), key=lambda o: -margins[o])
    return kept[:limit]


def check_loaded_processor(config: VlmConfig, processor) -> None:
    """The processor as loaded (library defaults included) must match the declared bounds."""

    family = FAMILIES[config.model.architecture]
    if "tile_px" in family:
        return _check_minicpm_processor(config, family, processor)
    if family.get("kind") in ("qwen", "gemma"):
        return _check_round3_processor(config, family, processor)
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


def _check_round3_processor(config: VlmConfig, family: dict, processor) -> None:
    image = processor.image_processor
    actual = {"processor": type(processor).__name__, "image_processor": type(image).__name__}
    expected = {
        "processor": config.processor.processor,
        "image_processor": config.processor.image_processor,
    }
    if family["kind"] == "qwen":
        size = image.size
        get = size.get if isinstance(size, dict) else lambda k: getattr(size, k)
        actual |= {
            "min_pixels": get("shortest_edge"),
            "max_pixels": get("longest_edge"),
            "patch_size": image.patch_size,
            "merge_size": image.merge_size,
        }
        expected |= {
            "min_pixels": family["max_pixels"],
            "max_pixels": family["max_pixels"],
            "patch_size": family["patch_px"],
            "merge_size": family["merge_size"],
        }
    else:
        actual |= {
            "max_soft_tokens": image.max_soft_tokens,
            "patch_size": image.patch_size,
            "pooling_kernel_size": image.pooling_kernel_size,
        }
        expected |= {
            "max_soft_tokens": family["max_soft_tokens"],
            "patch_size": family["patch_px"],
            "pooling_kernel_size": family["pooling"],
        }
    wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
    if wrong:
        raise PinMismatch(f"the loaded processor differs from the config: {wrong}")


def image_processor_options(config: VlmConfig) -> dict:
    """What ARGUS sets on the checkpoint's image processor: the PIL backend, one tile."""

    family = FAMILIES[config.model.architecture]
    if family.get("kind") == "qwen":
        pixels = family["max_pixels"]
        return {"backend": "pil", "size": {"shortest_edge": pixels, "longest_edge": pixels}}
    if family.get("kind") == "gemma":
        return {"backend": "pil", "max_soft_tokens": family["max_soft_tokens"]}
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
        family = FAMILIES[config.model.architecture]
        self.dtype = dtype = getattr(torch, config.runtime.dtype)
        self.model, info = AutoModelForImageTextToText.from_pretrained(
            self.weights_dir,
            local_files_only=True,
            dtype=dtype,
            attn_implementation=self._attention(config, family),
            output_loading_info=True,
            # No Hub kernels: Transformers would otherwise fetch and run kernel code at load.
            use_kernels=False,
            **self._placement(config, family),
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
        if config.model.quantization is None:
            self.model.to(self.device)
        if family.get("kind") == "gemma":
            self._gemma_ple_on_cpu()
        self.model.eval()
        self.load_gpu = None
        if self.device == "cuda":
            # Loading can allocate more than the model keeps (bitsandbytes quantizes from
            # bfloat16 copies); record it apart from the inference peak.
            self.load_gpu = {
                "max_allocated_mb": round(torch.cuda.max_memory_allocated() / 2**20, 1),
                "max_reserved_mb": round(torch.cuda.max_memory_reserved() / 2**20, 1),
                "after_load_allocated_mb": round(torch.cuda.memory_allocated() / 2**20, 1),
            }
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
        # MiniCPM-V, Qwen3.5 and Gemma 4: each image must reach the model as exactly its
        # declared number of placeholder tokens.
        counted = "tile_px" in family or family.get("kind") in ("qwen", "gemma")
        self.image_token_id = self.processor.image_token_id if counted else None
        self.reply_prefix = config.output.reply_prefix
        self.prompts = self._prompts(prompt)
        self.warmup_ms = None
        self._deadline: float | None = None
        self.gpu_duty = 1.0
        """At most this fraction of the time in forward passes; below 1, the adapter pauses
        before each pass for (1 / duty - 1) times the previous pass (#94)."""
        self._pass_started: float | None = None

    @staticmethod
    def _attention(config: VlmConfig, family: dict):
        """The configured attention; Gemma 4's audio encoder (never called: ARGUS sends no
        audio) has only the eager implementation."""

        if family.get("kind") == "gemma":
            return {
                "": config.runtime.attention,
                "text_config": config.runtime.attention,
                "vision_config": config.runtime.attention,
                "audio_config": "eager",
            }
        return config.runtime.attention

    def _placement(self, config: VlmConfig, family: dict) -> dict:
        """bitsandbytes quantization and device placement for checkpoints that need them."""

        if config.model.quantization is None:
            return {}
        from transformers import BitsAndBytesConfig

        gemma = family.get("kind") == "gemma"
        if config.model.quantization == "bnb-int8":
            quant = BitsAndBytesConfig(
                load_in_8bit=True,
                llm_int8_skip_modules=["lm_head"] + ([GEMMA_PLE] if gemma else []),
                llm_int8_enable_fp32_cpu_offload=gemma,
            )
        else:
            quant = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=self.dtype,
                llm_int8_skip_modules=["lm_head"] + ([GEMMA_PLE] if gemma else []),
                llm_int8_enable_fp32_cpu_offload=gemma,
            )
        device_map = {"": 0}
        if gemma:
            device_map = {"": 0, GEMMA_PLE: "cpu"}
        return {"quantization_config": quant, "device_map": device_map}

    def _gemma_ple_on_cpu(self) -> None:
        """Keep Gemma 4's per-layer embedding table in CPU memory and look it up there.

        accelerate maps the table to the CPU as an offloaded module: its parameter is left on
        the meta device and the weights would be copied to the GPU on every call (4.7 GB, more
        than the GPU holds). Instead the lookup reads the CPU copy accelerate keeps and moves
        only the looked-up rows to the GPU, the same arithmetic as the module's own forward.
        """

        torch = self._torch
        module = self.model.get_submodule(GEMMA_PLE)
        hook = getattr(module, "_hf_hook", None)
        hooks = getattr(hook, "hooks", None) or ([hook] if hook is not None else [])
        weights = next((h.weights_map for h in hooks if getattr(h, "weights_map", None)), None)
        if weights is None:
            raise PinMismatch("Gemma 4's per-layer embeddings were not kept in CPU memory")
        weight = weights["weight"]
        if weight.device.type != "cpu" or tuple(weight.shape) != (
            module.num_embeddings,
            module.embedding_dim,
        ):
            raise PinMismatch(
                f"unexpected per-layer embedding table {weight.shape} on {weight.device}"
            )
        scale = torch.tensor(module.scalar_embed_scale).to(weight.dtype)
        padding_idx, device = module.padding_idx, self.device

        def forward(input_ids):
            rows = torch.nn.functional.embedding(input_ids.to("cpu"), weight, padding_idx)
            return (rows * scale).to(device)

        module.forward = forward
        self.ple_bytes = weight.numel() * weight.element_size()

    def _template(self, chat: list[dict]) -> str:
        """The checkpoint's chat template, thinking off where the template has the switch."""

        return self.processor.apply_chat_template(
            chat, add_generation_prompt=True, enable_thinking=False
        )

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
        if self.config.output.strategy == "forced":
            intro, self.forced = split_forced(prompt)
            self.forced_intro = intro.rstrip()
            return []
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
        inputs = self._inputs(text, crop, context)
        prompt_tokens = int(inputs["input_ids"].shape[1])
        self._sync()
        prepared = time.perf_counter()
        bound = {}
        if self._deadline is not None:
            bound["max_time"] = max(0.001, self._deadline - time.monotonic())
        with torch.inference_mode():
            output = self.model.generate(
                **inputs,
                do_sample=False,
                num_beams=1,
                max_new_tokens=limit,
                stop_strings=list(self.config.output.stop_strings) or None,
                tokenizer=self.processor.tokenizer,
                **bound,
            )
        self._sync()
        finished = time.perf_counter()
        self._check_deadline()
        new = output[0, prompt_tokens:]
        generated = self.processor.decode(new, skip_special_tokens=True)
        return generated, prompt_tokens, int(new.shape[0]), prepared - start, finished - prepared

    def _check_deadline(self) -> None:
        if self._deadline is not None and time.monotonic() > self._deadline:
            raise InferenceTimeout("the request passed its deadline")

    def _yield_gpu(self) -> None:
        """Pause so the passes take at most ``gpu_duty`` of the time (other GPU clients, such as
        the simulator's camera rendering, get the rest)."""

        now = time.perf_counter()
        if self.gpu_duty < 1 and self._pass_started is not None:
            pause = (now - self._pass_started) * (1 / self.gpu_duty - 1)
            if self._deadline is not None:
                pause = min(pause, max(0.0, self._deadline - time.monotonic()))
            time.sleep(pause)
            now = time.perf_counter()
        self._pass_started = now

    def _inputs(self, text: str, crop: Image.Image, context: Image.Image):
        self._check_deadline()
        self._yield_gpu()
        inputs = self.processor(text=text, images=[[crop, context]], return_tensors="pt").to(
            self.device
        )
        if "pixel_values" in inputs:
            inputs["pixel_values"] = inputs["pixel_values"].to(self.dtype)
        if self.image_token_id is not None:
            image_tokens = int((inputs["input_ids"] == self.image_token_id).sum())
            if image_tokens != 2 * self.config.processor.image_seq_len:
                raise PinMismatch(f"{image_tokens} image tokens for two images")
        return inputs

    def _logprobs(self, text: str, crop: Image.Image, context: Image.Image):
        """Log-probabilities of the next token after ``text``, and the prompt length."""

        torch = self._torch
        inputs = self._inputs(text, crop, context)
        with torch.inference_mode():
            logits = self.model(**inputs, logits_to_keep=1).logits[0, -1].float()
        return torch.log_softmax(logits, dim=-1), int(inputs["input_ids"].shape[1])

    def _option_score(self, prompt: str, option: str, crop, context) -> tuple[float, int]:
        """Sum of the log-probabilities of ``option``'s tokens as the whole answer."""

        torch = self._torch
        base = self._inputs(prompt, crop, context)
        full = self._inputs(prompt + option, crop, context)
        n = int(base["input_ids"].shape[1])
        ids = full["input_ids"][0]
        if not torch.equal(ids[:n], base["input_ids"][0]):
            raise PinMismatch(f"the answer {option!r} changes the prompt's tokens")
        with torch.inference_mode():
            logits = self.model(**full).logits[0].float()
        logp = torch.log_softmax(logits[n - 1 : -1], dim=-1)
        picked = logp.gather(1, ids[n:].unsqueeze(1)).sum()
        return float(picked), int(full["input_ids"].shape[1])

    def _yes_no_ids(self) -> tuple[list[int], list[int]]:
        tok = self.processor.tokenizer
        ids = {}
        for word in ("yes", "Yes", "no", "No"):
            pieces = tok.encode(word, add_special_tokens=False)
            ids[word] = pieces[0]
        return [ids["yes"], ids["Yes"]], [ids["no"], ids["No"]]

    def _forced_generate(self, crop: Image.Image, context: Image.Image, limit: int) -> Generation:
        torch = self._torch
        start = time.perf_counter()
        prompt_tokens = 0
        scores: dict = {}
        record: dict = {}

        def ask(question: str) -> str:
            return self._template(chat_messages(f"{self.forced_intro}\n{question}"))

        for key, options in (("person", PERSON), ("support", SUPPORT)):
            prompt = ask(self.forced[key])
            option_scores = {}
            for option in options:
                variants = []
                for form in dict.fromkeys((option, option.capitalize())):
                    score, n = self._option_score(prompt, form, crop, context)
                    variants.append(score)
                    prompt_tokens += n
                option_scores[option] = float(torch.logsumexp(torch.tensor(variants), 0))
            scores[key] = {k: round(v, 4) for k, v in option_scores.items()}
            record[key] = forced_choice(option_scores, options)
        yes_ids, no_ids = self._yes_no_ids()
        for key, questions in (
            (k, self.forced[k]) for k in ("landmarks", "conditions", "uncertain")
        ):
            margins = {}
            for option, question in questions.items():
                logp, n = self._logprobs(ask(question), crop, context)
                prompt_tokens += n
                yes = float(torch.logsumexp(logp[yes_ids], 0))
                no = float(torch.logsumexp(logp[no_ids], 0))
                margins[option] = round(yes - no, 4)
            scores[key] = margins
            record[key] = forced_list(margins, LIST_LIMITS[key])
        self._sync()
        scored = time.perf_counter()
        description, n, generated_tokens, pre, gen = self._one(
            ask(self.forced["description"]), crop, context, limit
        )
        prompt_tokens += n
        record["description"] = description.strip()
        return Generation(
            reply=json.dumps(record),
            generated=json.dumps({"scores": scores, "description": description}),
            prompt_tokens=prompt_tokens,
            generated_tokens=generated_tokens,
            hit_token_limit=generated_tokens >= limit,
            preprocess_ms=pre * 1e3,
            generate_ms=(scored - start + gen) * 1e3,
        )

    def generate(
        self,
        crop: Image.Image,
        context: Image.Image,
        max_new_tokens: int | None = None,
        *,
        deadline: float | None = None,
    ) -> Generation:
        self._deadline = deadline
        self._pass_started = None
        try:
            return self._generate(crop, context, max_new_tokens)
        finally:
            self._deadline = None
            self._pass_started = None

    def _generate(
        self, crop: Image.Image, context: Image.Image, max_new_tokens: int | None
    ) -> Generation:
        limit = max_new_tokens or self.config.output.max_new_tokens
        if self.config.output.strategy == "two_step":
            return self._two_step(crop, context, limit)
        if self.config.output.strategy == "forced":
            return self._forced_generate(crop, context, limit)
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
            "quantization": self.config.model.quantization,
            "load_gpu": self.load_gpu,
            "ple_cpu_bytes": getattr(self, "ple_bytes", None),
        }
        if self.device == "cuda":
            facts["gpu"] = torch.cuda.get_device_name(0)
            facts["gpu_max_memory_allocated_mb"] = round(
                torch.cuda.max_memory_allocated() / 2**20, 1
            )
            facts["gpu_max_memory_reserved_mb"] = round(torch.cuda.max_memory_reserved() / 2**20, 1)
        return facts
