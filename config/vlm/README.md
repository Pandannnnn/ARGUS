# VLM configurations

Each `*.json` file except the criteria and the annotation settings is one versioned VLM configuration for `argus-vlm` (M2-VLM01, #93). It holds:
- the pinned checkpoint: repository, revision, license, architecture and the SHA-256 of every file the processor and model read;
- the runtime device, precision and attention;
- the processor bounds: no image splitting, one 512 px tile and 64 image tokens per image;
- how the crop and the context image are built;
- the prompt file and its SHA-256;
- the output schema, strategy, reply prefix, stop strings, token limit and parse rule;
- the live queue.

Every run records the file's canonical hash and its `task_sha256`, the hash of everything but the checkpoint.

## Screening candidates

The owner approved screening both SmolVLM checkpoints on the same reviewed pairs with the same criteria (#93, 2026-12-05), and, after both failed, a third checkpoint, MiniCPM-V 4.6, on the same pairs and criteria (2026-12-06). Each reply format is one *variant*; the configs of a variant differ only in the checkpoint, and a test checks they share `task_sha256`.

| Variant | 256M | 500M | MiniCPM-V 4.6 | Reply |
|---|---|---|---|---|
| A, `json` | `smolvlm-256m-json-v1` | `smolvlm2-500m-json-v1` | `minicpm-v4.6-json-v1` | one JSON object, started by the pinned prefix `{"person": "` |
| B, `lines` | `smolvlm-256m-lines-v1` | `smolvlm2-500m-lines-v1` | `minicpm-v4.6-lines-v1` | six `key: value` lines, started by `person:` |
| C, `fields` | `smolvlm-256m-fields-v1` | `smolvlm2-500m-fields-v1` | `minicpm-v4.6-fields-v1` | six short questions, one per key, answered separately |
| v2, `twostep` | `smolvlm-256m-twostep-v2` | `smolvlm2-500m-twostep-v2` | `minicpm-v4.6-twostep-v2` | two turns of one conversation: "is there a person?" (yes, no or unclear first) and one sentence; then the other five keys as one JSON object |
| v3, `forced` (round 3) | – | – | `minicpm-v4.6-forced-v3` (diagnostic) | constrained decoding: enumerated fields are the best-scoring allowed value, list options yes/no-scored, only the description generated. Round-3 checkpoints: `qwen3.5-2b-forced-v3` (8-bit) and `gemma-4-e2b-forced-v3` (4-bit NF4) |

All three checkpoints failed screening in every v1 form. The owner then decided (2026-12-06) to fix the reply form and re-screen all three: the v2 form comes from an ablation of the v1 `json` form on the pilot pairs only (`experiments/evaluation/vlm_form_ablation.py`). It keeps the schema, the vocabularies, the images and the bounds. `person` is the first word of turn 1, and the reply parsed is `person: <word>` followed by turn 2 (`person-line-then-json`). It has no reply prefix and no stop string, so a list or sentence is never cut at a `}`.

Shared settings:
- **Checkpoints (rounds 1–2):** `HuggingFaceTB/SmolVLM-256M-Instruct` at `d039ab0d4b9311b617e8ffec1d06c8464364aeb3`, `HuggingFaceTB/SmolVLM2-500M-Video-Instruct` at `4cde9d208e19519c36917aa170fffc7e381aa0ad` and `openbmb/MiniCPM-V-4.6` at `97328f3c2d70c4645b6a35594807eb6932068635`, all Apache-2.0. SmolVLM pins 12 files, MiniCPM-V its 7. Round 3: `Qwen/Qwen3.5-2B` at `15852e8c16360a2fea060d615a32b45270f8a8fc` and `google/gemma-4-E2B-it` at `4adf15748de9e1a0097b6274cee9c15836c41c37`, both Apache-2.0, with `model.quantization` pinned.
- **Runtime:** CUDA, bfloat16, SDPA attention, batch size 1, greedy decoding. Round 3 loads its weights quantized with bitsandbytes (`model.quantization`: Qwen3.5-2B `bnb-int8`, Gemma 4 E2B `bnb-nf4`) and computes in bfloat16.
- **Crop:** a square window centred on the candidate box, 3 × its longer side and at least 64 px, kept inside the frame, resized to 512 × 512 (bicubic).
- **Context:** the whole 640 × 480 left frame with the crop window outlined in yellow (2 px), padded top and bottom to a square, resized to 512 × 512. The source frame is not changed.
- **Bounds:** 2 images × 64 tokens (SmolVLM: one 512 px tile; MiniCPM-V: its fixed 448 px tile, no slices, "16x" downsampling); at most 160 new tokens per reply (A, B), 40 per question (C), 160 per turn (v2) or 40 for the generated description (v3). Qwen3.5 and Gemma 4 use one 512 px image with 64 tokens, no splitting.
- **Live queue:** the top candidate of each newly finished detector frame, at most 1 pending, the oldest dropped.

`screening-criteria-v1.json` holds the pilot rule, the screening gates and the live gate. **The owner confirmed its values as proposed on 2026-12-06, before any screening run; they are frozen.** Its pilot section names the two SmolVLM checkpoints; the third checkpoint was screened later under the same file (see [the M2-VLM01 evidence](../../docs/evidence/m2-vlm01.md)).

Rules:
- Changing anything means a new file with a new `config_id`.
- A prompt file is pinned by hash; editing it without a new config is refused.
- Configs and prompts must never reference evaluator truth (CI checks).

## Annotation settings (M2-VLM02, #94)

`annotation-dev-v1.json` configures `argus-vlm annotate`, the owner-approved contract of 2026-12-10. It pins `gemma-4-e2b-forced-v3.json` by its canonical hash and adds what the screening configs' `queue` section does not cover (the worker ignores that section):
- **Model:** the Gemma 4 E2B development sample, `admitted: false`, labelled "development model, not admitted". It is never evidence of VLM quality; M3's trained model (#108–#110) replaces it.
- **Requests:** first sightings (each frame's highest-confidence candidate) and periodic frames (every 30 s of capture time, the newest frame: a 240 px centre square and the whole view). Re-inspection is a request type with no trigger in M2.
- **Queue:** at most 4 waiting per UAV; priority first sighting, re-inspection, periodic; when full, the oldest request of the lowest priority is `skipped: queue_full`.
- **Time limits:** `skipped: stale` after 30 s waiting; `failed: timeout` after 60 s of inference; a model that has not returned 30 s after a timeout is treated as unavailable.

`annotation-live-standin-v1.json` is the same contract for the **live never-blocks check only** (owner decision of 2026-12-10, after Gemma's live flight `vlm02-live-1` overflowed the 4 GB GPU and stalled the machine). It pins `smolvlm-256m-forced-v3.json`: SmolVLM-256M (bfloat16, no quantization) in the v3 forced-valid form, with the same task settings as the other v3 configs (`task_sha256` equal). It is labelled "development stand-in, not admitted"; its answers are never evidence of quality. Only the model and the label differ from `annotation-dev-v1`.

`annotation-dev-v2.json` and `annotation-live-standin-v2.json` (M2-VLM03, #162, owner decisions of 2026-12-11) are the v1 files plus an `after_landing` section; nothing else differs:
- **In flight:** only first sightings with detector confidence ≥ `in_flight_min_confidence` (0.3) are sent to the model. The others create no request and are written to the worker's `deferred.jsonl`.
- **After landing:** every first sighting without a completed in-flight description (deferred, `queue_full`, `stale`, `timeout`...) gets a new `after_landing` request on its first sighting's own capture, highest detector confidence first (`detector_confidence_desc`), until all are done or the run ends.

A settings file without the section (v1) keeps #94's behaviour, and its hash is unchanged: the section is left out of the canonical form while absent.
