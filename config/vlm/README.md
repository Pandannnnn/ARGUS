# VLM configurations

Each `*.json` file except the criteria is one versioned VLM configuration for `argus-vlm` (M2-VLM01, #93). It holds:
- the pinned checkpoint: repository, revision, license, architecture and the SHA-256 of every file the processor and model read;
- the runtime device, precision and attention;
- the processor bounds: no image splitting, one 512 px tile and 64 image tokens per image;
- how the crop and the context image are built;
- the prompt file and its SHA-256;
- the output schema, strategy, reply prefix, stop strings, token limit and parse rule;
- the live queue.

Every run records the file's canonical hash and its `task_sha256`, the hash of everything but the checkpoint.

## Screening candidates

The owner approved screening both checkpoints on the same reviewed pairs with the same criteria (#93, 2026-12-05). Each reply format is one *variant*; the two configs of a variant differ only in the checkpoint, and a test checks they share `task_sha256`.

| Variant | 256M | 500M | Reply |
|---|---|---|---|
| A, `json` | `smolvlm-256m-json-v1` | `smolvlm2-500m-json-v1` | one JSON object, started by the pinned prefix `{"person": "` |
| B, `lines` | `smolvlm-256m-lines-v1` | `smolvlm2-500m-lines-v1` | six `key: value` lines, started by `person:` |
| C, `fields` | `smolvlm-256m-fields-v1` | `smolvlm2-500m-fields-v1` | six short questions, one per key, answered separately |

Shared settings:
- **Checkpoints:** `HuggingFaceTB/SmolVLM-256M-Instruct` at `d039ab0d4b9311b617e8ffec1d06c8464364aeb3` and `HuggingFaceTB/SmolVLM2-500M-Video-Instruct` at `4cde9d208e19519c36917aa170fffc7e381aa0ad`, both Apache-2.0.
- **Runtime:** CUDA, bfloat16, SDPA attention, batch size 1, greedy decoding.
- **Crop:** a square window centred on the candidate box, 3 × its longer side and at least 64 px, kept inside the frame, resized to 512 × 512 (bicubic).
- **Context:** the whole 640 × 480 left frame with the crop window outlined in yellow (2 px), padded top and bottom to a square, resized to 512 × 512. The source frame is not changed.
- **Bounds:** 2 images × 64 tokens; at most 160 new tokens per reply (A, B) or 40 per question (C).
- **Live queue:** the top candidate of each newly finished detector frame, at most 1 pending, the oldest dropped.

`screening-criteria-v1.json` holds the pilot rule, the screening gates and the live gate. **Its values are proposals with no pilot data behind them. The owner confirms or changes them before the screening run; from then on they are frozen.**

Rules:
- Changing anything means a new file with a new `config_id`.
- A prompt file is pinned by hash; editing it without a new config is refused.
- Configs and prompts must never reference evaluator truth (CI checks).
