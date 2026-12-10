# argus-vlm (M2-VLM01, #93)

Screening and admission of a pretrained crop/context VLM. It describes one candidate person crop and the wider view from the same capture (Q14) as a short structured record: is there a person, what are they on, visible landmarks, scene conditions, uncertainty and one sentence. The description is a model claim about the images, not truth (ADR 0020). It holds no poses or world coordinates and never reads evaluator truth.

- `config.py`: the versioned configuration in `config/vlm/`: checkpoint pins (every file the processor and model read), device and precision, processor bounds (no image splitting, one 512 px tile and 64 tokens per image), crop/context construction, prompt file and hash, output strategy, parse rule and token limit, live queue. Files whose hashes differ from the pins are refused. `task_sha256` covers everything but the checkpoint, so the screened candidates of one reply format provably share their settings.
- `pairs.py`: crop/context pairs from #87 detector records and their exact frames (hash-checked). The fixed review rule takes, per owner-checked reference frame, the top candidate matching a reference person and the top candidate overlapping none. Pilot pairs come from other development frames.
- `description.py`: the strict `argus.vlm-description/v1` schema and the two pinned parse rules. Nothing is repaired.
- `model.py`: the real adapter for SmolVLM, MiniCPM-V 4.6, Qwen3.5-2B and Gemma 4 E2B (torch and Transformers' own classes, local files only, PIL image backend, no remote kernels). MiniCPM-V resizes each 512 px image to its own 448 px tile (64 tokens, no slices). `single` asks for the whole record in one reply; `per_field` asks one short question per key over the same images; `forced` (round 3) picks each enumerated field as the highest-likelihood allowed value, scores list options as yes/no questions and generates only the description. Round-3 weights are quantized with bitsandbytes as their config pins.
- `screening.py`: a run over a fixed pair set. Each result embeds the contract's provisional `SemanticAnnotation`, keeps the raw reply and records validity, tokens and timing.
- `live.py`: follows a live `argus-detect` run and describes the newest candidates through a bounded drop-oldest queue, for #93's coexistence gate.
- `annotation.py` (M2-VLM02, #94): the bounded asynchronous annotation worker. Settings (`config/vlm/annotation-*.json`) pin a model config. It schedules first sightings (each frame's best candidate) and periodic frames (the newest frame every 30 s of capture time); re-inspection is a request type with no trigger yet. Per-UAV queues of 4 by priority; `skipped: queue_full | stale | run_ended`, `failed: timeout | model_unavailable | malformed_output`; one pending and one final line per request in `annotations.jsonl`. The model adapter stops at a request's deadline (`InferenceTimeout`).
- `cli.py`: `argus-vlm verify | pairs | screen | live | annotate | annotations`.

The default install has only NumPy and Pillow. The real models are the `model` extra (torch, torchvision, Transformers, safetensors, num2words, bitsandbytes, accelerate; SmolVLM2's processor needs torchvision and num2words even for still images, and the round-3 quantization needs bitsandbytes and accelerate):

```bash
uv sync --frozen --all-packages --extra model
uv run --frozen argus-vlm verify --config config/vlm/smolvlm-256m-fields-v1.json --frame <640x480 png> --box x,y,w,h
```

The offline scorer, the live gate check and the owner's review page are in `experiments/evaluation/` (`vlm_score.py`, `vlm_live_gate.py`, `vlm_reference_review.py`). Commands and evidence: [the M2-VLM01 evidence](../../docs/evidence/m2-vlm01.md). The tests use a stub model and stub detector (and, for #94, a scripted fake that returns malformed replies, crashes or hangs). They do not show how the real models perform; #94's real-inference evidence is in [the M2-VLM02 evidence](../../docs/evidence/m2-vlm02.md).
