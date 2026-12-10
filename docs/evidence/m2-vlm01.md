# M2-VLM01 evidence: admitting a pretrained crop/context VLM

Issue: [#93](https://github.com/Pandannnnn/ARGUS/issues/93). The contract is the owner-confirmed grilling record of 2026-12-05 in the issue body. The owner's start instruction (2026-12-05, repeated 2026-12-06) covers implementation and the downloads of both checkpoints.

**Status (2026-12-10): none admitted.** Five checkpoints were screened on the 40 owner-checked pairs with the frozen criteria, and none passed. Under the owner's round-3 rule, **#93 closes as "none admitted"**, and the VLM comes from the M3 fine-tuning path: #108 (VLM training data), #109 (VLM fine-tuning) and #110 (final VLM selection). The live coexistence test has no candidate. Done so far:
1. the owner checked the 40 review pairs (30 person yes, 9 no, 1 unclear);
2. the owner confirmed the criteria as proposed, frozen in `screening-criteria-v1.json`;
3. the reply-format pilot chose `fields`;
4. the screening of both SmolVLM checkpoints and its score: neither passed;
5. by [the owner's amendment](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7458738511), a third checkpoint, MiniCPM-V 4.6 (1.3B), with the same pairs, criteria, pilot and scorer: it also failed, with no schema-valid reply in any format;
6. by [the owner's decision to fix the reply form](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7459367709), a pilot-only ablation, a v2 two-step form and its screening of all three checkpoints (2026-12-06 and 2026-12-10): MiniCPM-V 4.6 improves a lot but fails four gates; neither SmolVLM checkpoint gives a valid v2 reply. No live order (see *Reply-form ablation and v2*);
7. by [the owner's round-3 decision](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7577676999), Qwen3.5-2B (8-bit) and Gemma 4 E2B (4-bit) with forced-valid answers (constrained decoding). Neither passed: Qwen says "yes" on every empty pair, and Gemma hedges and misplaces people on the ground. MiniCPM-V 4.6 ran the same form as a diagnostic; it would fail too (see *Round 3*). How every round's candidates were chosen is in *Candidate choices*.
Acceptance is not weakened. The live coexistence test also needs #91 (ORB-SLAM3 SLAM integration)'s runtime.

Pair sets, runs and weights stay outside Git (`data/`, `~/argus-deps/`).

## The record, point by point

| Owner-confirmed decision (2026-12-05) | As built | Status |
|---|---|---|
| Screen SmolVLM2-500M-Video-Instruct and SmolVLM-256M-Instruct on the same reviewed development crop/context pairs | Both checkpoints pinned and downloaded. One review set of 40 pairs from the owner-checked #87 reference frames (*Review pairs*). `screen` refuses a review set until every pair has an owner-checked reference, so references are never changed after seeing replies. | Done: the owner checked all 40 pairs on 2026-12-06 (30 yes, 9 no, 1 unclear) |
| Score grounded descriptions, schema validity and uncertainty handling with the same criteria | One config per checkpoint and reply format. The two configs of a format share `task_sha256`, everything but the checkpoint, and a test checks it. `vlm_score.py` refuses runs with different pair sets or task settings. Metrics and gates are in *Screening criteria*. | Done: the owner confirmed the criteria as proposed and froze them on 2026-12-06, before any screening run |
| The stronger candidate goes to the live single-UAV Gazebo/ORB-SLAM3 test; 256M first if quality is comparable; the other may follow if the first misses the live gate and it passed screening | `vlm_score.py` decides from the gates: *comparable* means both pass and 256M is within 0.05 of 500M on every gated rate. It writes the live order; a checkpoint that fails screening is never in it. | Built; never ran: no checkpoint passed screening, so `vlm_score.py` wrote no live order |
| Admit one only after both quality and live resource/timing checks pass; live acceptance uses #91's actual ORB-SLAM3 runtime | `argus-vlm live` and `vlm_live_gate.py`. The gate fails any check it cannot measure, so the SLAM checks fail until #91 supplies its timing. | Built; not reached: no checkpoint passed screening (it would also need #91's runtime) |
| Pin the admitted checkpoint, processor/runtime, precision and bounded input/output settings | Each config pins all 12 checkpoint files, the PIL image processor, bfloat16 on CUDA, one 512 px tile per image (64 tokens), the crop/context construction, the prompt hash, the token limit and the parse rule. Every run records the config hash, the verified file hashes, the torch/Transformers versions and the git commit. | Built; **none admitted** (owner rule, 2026-12-10) |
| Later tuning and baseline comparison remain separate | No training code. | Met |
| Amendment (2026-12-06): screen MiniCPM-V 4.6 (1.3B) on the same pairs with the same frozen criteria, pilot and scorer; verify licence, size and runtime first | Verified on the model card and the Hub API, pinned and downloaded (*Third checkpoint*). Three configs, one per format, share `task_sha256` with the SmolVLM configs. Pilot, screening and a three-checkpoint score ran. | Done; **failed** |
| Amendment (2026-12-06): fix the reply form with a pilot-only ablation, then re-screen all three checkpoints on the same pairs and frozen criteria | `vlm_form_ablation.py` on the 16 pilot pairs (refuses the review set); v2 two-step form; all three re-screened (*Reply-form ablation and v2*) | Done; **all failed** (MiniCPM-V fails four gates and exceeds the GPU limit) |
| Decision (2026-12-10): screen Qwen3.5-2B and Gemma 4 E2B with forced-valid answers, quantized to fit the GPU; if both fail, close as "none admitted" | Licences verified on the model cards, revisions and quantization pinned; v3 forced-valid form (*Round 3*) | Done; **both failed**, so #93 closes as "none admitted" and the VLM moves to #108–#110 |

## Checkpoints (downloaded 2026-12-06)

Both are from Hugging Face, fetched by revision into `~/argus-deps/models/<repo>--<name>/<revision>/`, outside Git. Only the files the processor and model read, plus the model card; no ONNX exports. Each `model.safetensors` SHA-256 equals the Hub's LFS object ID.

| | SmolVLM-256M-Instruct | SmolVLM2-500M-Video-Instruct |
|---|---|---|
| Repository | [`HuggingFaceTB/SmolVLM-256M-Instruct`](https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct) | [`HuggingFaceTB/SmolVLM2-500M-Video-Instruct`](https://huggingface.co/HuggingFaceTB/SmolVLM2-500M-Video-Instruct) |
| Revision | `d039ab0d4b9311b617e8ffec1d06c8464364aeb3` (last modified 2026-11-13) | `4cde9d208e19519c36917aa170fffc7e381aa0ad` (last modified 2026-11-13) |
| License | Apache-2.0 (model card) | Apache-2.0 (model card) |
| Architecture | `Idefics3ForConditionalGeneration`, 256,484,928 parameters, stored bfloat16 | `SmolVLMForConditionalGeneration`, 507,482,304 parameters, stored float32 |
| `model.safetensors` | 513,028,808 bytes, `sha256:74dea5904032e5ae99a2e0eef5179e6ac0f1dedc3ab0c7c2a5d4d387c843203e` | 2,029,990,624 bytes, `sha256:b9bfd456c9472c0acd5719d6e514c4b859891af205ee1a736552fd3497b8b0c3` |
| `config.json` | `sha256:b70fb4bfde88df9eeebc9d8ff523733b8bf70d6c9b06c610325960e06ae9db52` | `sha256:ea6bc1237e96247f6258de3e202e2e62b93d6f386dc47e7b36b5588bf3a15e17` |
| `preprocessor_config.json` | `sha256:6cb6e36d6fcb88ca1502c4a26750715dc3e7dedddc9a8f17b27d8d167d1457e7` | `sha256:149e315d9410368e5491455bb06e0f763426e9e56cca731c13b24404a29b6374` |
| `README.md` (card, not pinned) | `sha256:0b687c656b2587d84cb85003825746f8b3a08497dff4ed51b54b1090719fa512` | `sha256:afc4bf5f519438b221a84292979a9eac3de4b9726e5baaa82033c55f59f9f7a5` |
| Training data (card) | The Cauldron, Docmatix | The Cauldron, Docmatix and ten more image/video sets |

The other nine pinned files (tokenizer, chat template, processor and generation configs) are in each `config/vlm/*.json`. Weight licenses do not cover the upstream training data; see [the candidate research](../research/vlm-candidates.md).

Download, from a fresh empty folder:

```bash
get() { repo=$1 rev=$2; d=~/argus-deps/models/${repo/\//--}/$rev; mkdir -p $d
  for f in README.md added_tokens.json chat_template.json config.json generation_config.json merges.txt \
      model.safetensors preprocessor_config.json processor_config.json special_tokens_map.json \
      tokenizer.json tokenizer_config.json vocab.json; do
    curl -sSfL -o $d/$f "https://huggingface.co/$repo/resolve/$rev/$f"; done; }
get HuggingFaceTB/SmolVLM-256M-Instruct d039ab0d4b9311b617e8ffec1d06c8464364aeb3
get HuggingFaceTB/SmolVLM2-500M-Video-Instruct 4cde9d208e19519c36917aa170fffc7e381aa0ad
for c in config/vlm/smolvlm*.json; do uv run --frozen argus-vlm verify --no-load --config $c; done
```

**Runtime (uv.lock):** Python 3.12.3, torch 2.15.0+cu132, torchvision 0.29.2, Transformers 5.26.0 (`Idefics3ImageProcessorPil` / `SmolVLMImageProcessorPil` / `MiniCPMV4_6ImageProcessorPil`), safetensors 0.8.0, num2words 0.5.14 (LGPL), NumPy 1.26.4, Pillow 12.3.0. torchvision and num2words are there only because SmolVLM2's processor will not load without them, although ARGUS sends no video. The image processor is still the PIL one, chosen explicitly.

## Load smoke tests (GPU, 2026-12-06; loading only, not screening)

One candidate from a development frame outside the review set: `det01v2-flood-dev-a-baseline-h12`, frame `11000000000.png`, detector box 110.9, 44.9, 17.8 × 29.0 px (a person on a roof). The first pilot pair is this same candidate. Each line is one `argus-vlm verify --frame … --box …` (or the equivalent script with the same adapter) on the RTX 3050 Laptop GPU.

| | SmolVLM-256M | SmolVLM2-500M |
|---|---|---|
| Pins, processor and loading report | all 12 files match; no missing, unexpected or mismatched keys | the same |
| Load + warm-up | 5–8 s | 6–11 s |
| Peak process RSS | 1.7–1.9 GB | **3.5–3.7 GB** (the float32 file is read, then cast to bfloat16) |
| GPU memory, peak allocated / reserved | 548 / 600 MB | 1,040 / 1,108 MB |
| Prompt tokens | 417 (single), 1,287 over six questions (fields) | the same |

Replies to that one candidate:

| Format | SmolVLM-256M | SmolVLM2-500M |
|---|---|---|
| A, `json` (the committed prompt) | a nested list of every allowed value; invalid; 79 tokens, 2.4 s | copied the instruction text into a JSON-like line and rambled to the 160-token limit; invalid; 4.6 s |
| B, `lines` | repeated the instruction for `person`; invalid; 16 tokens, 0.5 s | repeated the instructions to the 160-token limit; invalid; 4.4 s |
| C, `fields` | `person: yes`, `support: none of the above`, `landmarks: answer: building`, `conditions: none`, `uncertain: view`, `description: A cut from a drone.`; invalid (`support`); 27 tokens, 1.3 s | `person: yes`, `support: roof`, `landmarks: building`, `conditions: occlusion`, `uncertain: not_person`, `description: A person is standing on a roof, looking down at a cityscape.`; **valid**; 31 tokens, 1.5 s |

Two earlier JSON prompt drafts were replaced after their load tests: one with `"yes|no|unclear"` alternatives, which 500M copied verbatim and 256M answered with `No.`; one with an example object, which 500M copied exactly. Neither draft was run on a review pair.

**What this shows:** both pinned checkpoints load and run end to end on the GPU, and both struggle to follow a single structured reply. One candidate is not a quality result. The pilot below decides the format; the screening measures quality.

## Third checkpoint: MiniCPM-V 4.6 (owner amendment, 2026-12-06)

After both SmolVLM checkpoints failed, the owner chose to screen one stronger pretrained checkpoint on the same 40 pairs with the same frozen criteria. Verified before the download (model card, Hub API at the pinned revision):

| | MiniCPM-V 4.6 |
|---|---|
| Repository | [`openbmb/MiniCPM-V-4.6`](https://huggingface.co/openbmb/MiniCPM-V-4.6) (not the `-Thinking`, quantized or gguf variants) |
| Revision | `97328f3c2d70c4645b6a35594807eb6932068635` (last modified 2026-11-11) |
| License | Apache-2.0 (card metadata and its *Model License* section) |
| Architecture | `MiniCPMV4_6ForConditionalGeneration`: a 27-layer SigLIP-style vision encoder and a 24-layer Qwen3.5 text model (3 of 4 layers linear attention), 1,300,428,016 parameters, all 779 tensors stored bfloat16 |
| `model.safetensors` | 2,600,957,528 bytes, `sha256:aa67da5820411176d0f9593a00265bc25a73c45f62dc5a605a93b1b5516a0d34` (equals the Hub's LFS object ID) |
| `tokenizer.json` | `sha256:33861e37bb955af1e3f3061182b820f347eba2b9c2c1011c82794bf0d6e77b54` (equals the LFS ID) |
| `config.json` | `sha256:72d83ac9089bebddf28131b9953908acaf0a5740b868263c8aaac7c40b97991c` |
| `preprocessor_config.json` | `sha256:eb7cd430865c06eeaad22fcd28c6c606ce26b6fd54d3d6d0e99370779b3197a5` |
| `README.md` (card, not pinned) | `sha256:dd1e58bd92c42d5f34797e5930889bcfd17c1ef4d5bb5e8e6f5e572eddbc34f8` |

The other small files (`chat_template.jinja`, `generation_config.json`, `tokenizer_config.json`) are pinned in `config/vlm/minicpm-v4.6-*.json`; every small file's Git blob ID equals the Hub's.

**Runtime:** the card asks for Transformers ≥ 5.7.0; uv.lock has 5.26.0, which ships `minicpmv4_6` natively. The repository has no Python files and its `config.json` no `auto_map`, so **no `trust_remote_code`** and no remote code was read or run. **No dependency change.** Transformers warns that the linear-attention layers fall back to its PyTorch reference kernels because `flash-linear-attention` and `causal-conv1d` are not installed ("correct but much slower"); screening used that fallback.

**How it is loaded:** in bfloat16 on the GPU, PIL image processor, `slice_mode` off (one tile per image, the equivalent of SmolVLM's no splitting), "16x" downsampling. MiniCPM-V has no size setting: it resizes each 512 px crop and context image to its own 448 px tile (14 px patches, merged 16-fold), so each image is **64 tokens, as for SmolVLM**. The tile, patch and downsampling are checked against the pinned preprocessor file and the loaded processor, and every request must carry exactly 2 × 64 image tokens. Its chat template defaults to non-thinking mode (an empty `<think></think>` block before the answer). All task settings are unchanged, so its configs share `task_sha256` with the SmolVLM configs of each format.

**Load smoke test** (the same candidate as above, `fields`, `argus-vlm verify`): all 7 files match; no missing, unexpected or mismatched keys; load + warm-up 62 s (the first generation through the reference kernels takes 33 s); **peak process RSS 3,554 MB**; **GPU peak allocated / reserved 2,689 / 3,060 MB**; 1,344 prompt tokens over six questions. Reply: `person: yes`, `landmarks: building, roof, tree, water`, but `support:` was a sentence ("the person in image 1 is standing on a roof. specifically, …"), so invalid; 7.6 s.

## Candidate choices

How each round's checkpoints were chosen. Owner decisions: [round 2, MiniCPM-V](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7458738511); [fix the reply form](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7459367709); [round 3](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7577676999).

1. **Round 1, the pinned plan:** SmolVLM-256M and SmolVLM2-500M (the 2026-12-05 grilling record).
2. **Round 2, 2026-12-06:** MiniCPM-V 4.6 (1.3B, Apache-2.0), chosen over Qwen2.5-VL-3B, whose licence is the [Qwen Research License](https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct/blob/main/LICENSE) (non-commercial).
3. **Round 3, 2026-12-10:** Qwen3.5-2B and Gemma 4 E2B, from this shortlist. The constraints were the 4 GB GPU, about 200 MB of which the detector needs, and Apache-2.0 or a similar licence. The licence and date columns are as reported and were **verified on each model card or Hub entry on 2026-12-10**; corrections are marked.

| Model | Size (Hub parameter count) | Licence | Fits 4 GB? | Why (not) chosen |
|---|---|---|---|---|
| Qwen3.5-2B (repo created 2026-02-28) | 2.27 B | Apache-2.0 | 8-bit (bf16 is 4.5 GB) | newest Qwen; top pick |
| Gemma 4 E2B (`-it`, repo created 2026-03-02; listed as April 2026) | effective 2 B; **5.12 B stored**, of which 2.35 B is a per-layer embedding table | Apache-2.0 (the card's licence link is the Apache 2.0 text) | **corrected:** not in bf16 (10.2 GB). Only 8-bit, with the embedding table in CPU memory | newest edge model; second pick |
| Qwen3.5-0.8B | 0.87 B | Apache-2.0 | bf16 | likely too weak, as SmolVLM was |
| Qwen3-VL-2B / 4B Instruct (Oct 2025) | 2.13 B / 4.44 B | Apache-2.0 | quantized; 4B tight | older generation |
| Gemma 4 E4B | effective 4 B; 8.0 B stored | Apache-2.0 | tight | too big alongside the detector |
| InternVL3.5-1B / 2B (Aug 2025) | 1.06 B / 2.35 B | Apache-2.0 (Hub metadata) | 1B yes, 2B quantized | older |
| Moondream 2 | 1.93 B | Apache-2.0 | quantized | weak at structured replies |
| Florence-2 base / large | 0.23 B / 0.78 B | MIT | yes | not a chat model; cannot fill the form |
| Qwen2.5-VL-3B Instruct | 3.75 B | Qwen Research License | quantized | licence |
| A cloud or hosted VLM | – | – | – | excluded: the architecture keeps the VLM vehicle-local and working during a ground-link outage (`docs/architecture.md`) |

Sources for the shortlist (the owner's research):
- [tinyweights.dev, best local VLMs 2026](https://tinyweights.dev/posts/best-local-vision-language-models-2026/): a secondary source; the Qwen3-VL-4B against Gemma 3 4B numbers come from one blog;
- [vdf.ai, best small language models](https://vdf.ai/blog/best-small-language-models/): the Gemma 4 and Qwen3.5 families and their licences;
- arXiv 2609.05517 (Gemma 4, April 2026) and 2603.08930 (Qwen3.5, February 2026). The Gemma 4 E2B model card links its technical report as arXiv 2607.02770, not 2609.05517; that was not checked further.

## Review pairs

`argus-vlm pairs --kind review` built **40 pairs** (`/home/pandan/ARGUS/data/vlm/pairs/dev-review-v1/`) from the 32 owner-checked #87 reference frames and the v2 detector runs (`det01v2-*`, threshold 0.10):
- per frame, the highest-confidence candidate matching a reference person (IoU ≥ 0.5): **27 person pairs**;
- per frame, the highest-confidence candidate overlapping no reference person (IoU < 0.1): **13 background pairs**.

Candidates in between are skipped. A first version of the rule took any candidate under IoU 0.5; looking at the crops showed these were mostly loose second boxes on a person already found, so they were not background. The set was rebuilt before any model saw it. The reference labels only choose the crops; the model never sees them.

**Draft references** (`references-draft.jsonl`) were made by an agent from the crop and context images alone, with no model output, detector score or answer key. Per pair: person (yes/no/unclear), support, landmarks visible in the context, conditions. Points for the owner:
- the four very large background boxes (pairs 23, 28, 33, 37) cover several buildings and may contain tiny people: drafted `unclear`;
- awnings in the `occluded` variant are tiny in the context: drafted where seen, with a note;
- `dark` is drafted for `overcast`, `shadow` for the others; `flooding` everywhere.

**Limits of the set:**
- Background pairs are few: 13.
- No real empty frames (the #87 reference set has none).
- The same viewpoints repeat across variants.

A **pilot set** (`dev-pilot-v1`, 16 pairs: each v2 run's 7th processed frame outside the reference set, top candidate) is for choosing the format only. It has no references and no quality score.

## Screening criteria (owner-confirmed 2026-12-06, `config/vlm/screening-criteria-v1.json`)

Over all n pairs, a missing or invalid reply counts against every rate:

| Gate | Pass mark |
|---|---|
| Schema-valid replies | ≥ 0.90 |
| `person` equals the reference | ≥ 0.70 |
| False confirmations: `person: yes` on a no-person pair | ≤ 0.30 |
| `support` correct on person pairs with a known surface | ≥ 0.60 |
| Unsupported claims: landmarks and conditions the reference does not list, over all claimed | ≤ 0.25 |
| Prohibited claims in the description: a measurement, an injury or medical state, an identity, coordinates | 0 |

Reported but not gated: landmark and condition recall; uncertainty flagged on hard pairs (partly visible, or under 20 px) and on clear ones; `unclear` on pairs the owner found unclear; latency, tokens and memory.

**Comparable:** both pass, and 256M is no more than 0.05 worse than 500M on every gated rate. Otherwise the stronger checkpoint is the one with the higher mean of the gated rates (lower rates inverted).

**Pilot rule:** screen with the format whose lower schema-valid rate across the two checkpoints is highest; on a tie, the faster one.

**Live gate (proposed):**
- flight passed, at least 90 s sampled;
- real-time factor mean ≥ 0.95 and minimum ≥ 0.80;
- whole-GPU memory ≤ 3,686 MB;
- available RAM never below 768 MB, swap ≤ 256 MB, no stale PX4 `battery_status`;
- detector ≥ 1.9 selections per simulated second, none skipped or failed;
- VLM ≥ 20 completed requests, none failed, request p95 ≤ 8 s, evidence age p95 ≤ 15 s;
- ORB-SLAM3 tracking p95 with the VLM ≤ 1.10 × without it, and no extra lost-tracking events or dropped frames.

The owner confirmed these marks as proposed on 2026-12-06, before any model saw the review set.

## Format pilot (GPU, 2026-12-06)

Six runs of the 16-pair pilot set (`dev-pilot-v1`, no references), at `eea76e7` (clean tree), each run alone on the RTX 3050 Laptop GPU:

| Format | Checkpoint | Schema-valid | Hit the 160-token limit | Request p50 / p95 | Tokens p50 |
|---|---|---|---|---|---|
| json | 256M | 0 / 16 (all `not_json`) | 0 | 2.34 / 2.81 s | 79 |
| json | 500M | 0 / 16 (all `not_json`) | 16 | 4.48 / 4.67 s | 160 |
| lines | 256M | 0 / 16 | 0 | 0.49 / 0.50 s | 16 |
| lines | 500M | 0 / 16 | 12 | 4.47 / 4.58 s | 160 |
| **fields** | 256M | 2 / 16 | 1 | 1.76 / 2.48 s | 34 |
| **fields** | 500M | **16 / 16** | 0 | 1.60 / 1.82 s | 33 |

The raw replies were read to rule out a parser fault.
- **json and lines:** both checkpoints copy the prompt's option lists back, for example `{"person": "yes", "no": "unclear", …` or `person: yes, no or unclear (is there a person in Image 1?) support: …`. The 500M model then runs into the token limit.
- **fields:** 256M answers outside the allowed values, for example `support: none of the above` or `landmarks: answer: building`.

**Pilot rule:** the format whose lower schema-valid rate across the two checkpoints is highest wins, so **`fields`** (0.125, against 0 and 0).

**MiniCPM-V 4.6 pilot** (same 16 pairs, at `2f4ab58`, clean tree, alone on the GPU):

| Format | Schema-valid | Errors | Hit the token limit | Request p50 / p95 | Tokens p50 |
|---|---|---|---|---|---|
| json | 0 / 16 | 5 not JSON, 11 schema | 0 | 2.46 / 3.28 s | 43 |
| lines | 0 / 16 | 16 schema | 0 | 3.66 / 4.29 s | 89 |
| fields | 0 / 16 | 16 schema | 13 | 7.59 / 8.00 s | 89 |

- **json:** well-formed-looking objects that break the schema: `"conditions": ["no", "shadow", …]` or `"clear"`, no `description` key (it closes the object after `uncertain`), or a missing comma before `"description"`.
- **lines:** copies the option lists back (`support: roof, ground, other`, `landmarks: up to 4 of building, roof, …`).
- **fields:** answers `person`, `landmarks` and `conditions` in the allowed words, but `support` is always a sentence ("looking at the first image, the person is …") that runs into the 40-token limit.

The frozen rule names the two SmolVLM checkpoints. Applied to MiniCPM-V's own three runs it ties at 0 and takes the faster format, **`json`**. (Read across all three checkpoints it would also tie at 0 and take `lines`; either way no format gives a valid reply.) So that one score covers all three checkpoints with the same task, both SmolVLM checkpoints were also screened in `json`. These choices were made while the owner was away and are logged for them.

## Screening (GPU, 2026-12-06)

Both checkpoints in the `fields` format on the 40 owner-checked pairs (`dev-review-v1`, `sha256:a03e72bd…`, references `sha256:4a049bb4…`), scored with `vlm-screen-v1` (`sha256:a5fb72c1…`) at `eea76e7`:

| Gate (pass mark) | 256M `fields` | 500M `fields` |
|---|---|---|
| Schema-valid (≥ 0.90) | 0.050 ✗ | 0.975 ✓ |
| `person` equals the reference (≥ 0.70) | 0.025 ✗ | 0.725 ✓ |
| False confirmations (≤ 0.30) | 0.000 ✓ | **1.000** ✗ |
| `support` correct (≥ 0.60) | 0.000 ✗ | 0.067 ✗ |
| Unsupported claims (≤ 0.25) | 1.000 ✗ | 0.551 ✗ |
| Prohibited claims (0) | 0 ✓ | 4 ✗ |
| Landmark / condition recall (reported) | 0.000 / 0.000 | 0.215 / 0.000 |
| Uncertainty flagged on hard / clear pairs (reported) | 0.000 / 0.091 | 1.000 / 0.955 |
| **Passed screening** | **no** | **no** |

**Decision of the score:** neither checkpoint passed, so there is no live order. A documented alternative is required, and acceptance is not weakened.

What the replies show:
- **500M gives nearly one answer regardless of the image.** 34 of 40 replies are `person: yes, support: ground, conditions: occlusion, uncertain: not_person`, and 5 more differ only in `support: roof`. It said `yes` on every one of the 9 no-person pairs. Its 0.725 person accuracy is the 29 person pairs it answered (the 30th reply was the one invalid reply), not discrimination: it never answered `no`.
- **500M's descriptions are invented**, for example "sitting on a bench in a park, holding a book" or "standing in a grassy field, holding a camera". Four said "possibly injured", which the criteria prohibit.
- **256M rarely keeps to the allowed values** (38 schema errors, mostly `support`). Its two valid replies are wrong on `person`.

**Cost** (each process alone on the GPU, no simulator):

| | 256M | 500M |
|---|---|---|
| Request p50 / p95 | 1.79 / 2.07 s | 1.63 / 1.86 s |
| GPU memory allocated / reserved | 548 / 592 MB | 1040 / 1092 MB |
| Process RSS max | 1.8 GB | 3.7 GB |

Runs: `data/runs/vlm01-pilot-*`, `data/runs/vlm01-screen-*-fields`; score: `data/vlm/score-dev-review-v1-fields/score.{md,json}`. These are small JSON results; no raw recordings were made.

### Three checkpoints in `json` (after the amendment)

All three in the `json` format on the same 40 pairs (`sha256:a03e72bd…`, references `sha256:4a049bb4…`, criteria `sha256:a5fb72c1…`, task `sha256:229240ed…`), at `2f4ab58` (clean tree), each alone on the GPU, one `vlm_score.py` over all three:

| Gate (pass mark) | 256M `json` | 500M `json` | MiniCPM-V 4.6 `json` |
|---|---|---|---|
| Schema-valid (≥ 0.90) | 0.000 ✗ | 0.000 ✗ | 0.000 ✗ |
| `person` equals the reference (≥ 0.70) | 0.000 ✗ | 0.000 ✗ | 0.000 ✗ |
| False confirmations (≤ 0.30) | 0.000 (✓, vacuous) | 0.000 (✓, vacuous) | 0.000 (✓, vacuous) |
| `support` correct (≥ 0.60) | 0.000 ✗ | 0.000 ✗ | 0.000 ✗ |
| Unsupported claims (≤ 0.25) | 0.000 (✓, vacuous) | 0.000 (✓, vacuous) | 0.000 (✓, vacuous) |
| Prohibited claims (0) | 0 (✓, vacuous) | 0 (✓, vacuous) | 0 (✓, vacuous) |
| **Passed screening** | **no** | **no** | **no** |

The upper-bound gates pass only because no reply was valid, so nothing was claimed. **Decision of the score:** no checkpoint passed; no live order.

What MiniCPM-V's replies show (22 not JSON, 18 schema errors):
- 16 replies end `},`: generation stops at the `}` stop string, and its tokenizer emits `},` as one token. With the comma removed (a check only; the frozen parse repairs nothing), none of those 16 would be valid either: 12 have no `description`, 3 have `"no"` in `conditions` and 1 a `person` value outside the vocabulary.
- 6 omit the comma before `"description"`; 12 more have no `description`; 6 put words such as `"no"`, `"no flooding"`, `"none"` or `"clear"` in `conditions`.
- Read from the raw text, its `person` value is `no` on 27 of the 30 person pairs. Format apart, it does not find the people in these crops.

**Cost** (`json`, each process alone on the GPU, no simulator):

| | 256M | 500M | MiniCPM-V 4.6 |
|---|---|---|---|
| Request p50 / p95 | 2.48 / 4.08 s | 4.79 / 5.24 s | 2.39 / 3.33 s |
| GPU memory allocated / reserved | 548 / 602 MB | 1040 / 1108 MB | 2751 / 2904 MB |
| Process RSS max | 1.8 GB | 3.4 GB | **3.56 GB** |

MiniCPM-V in `fields` (pilot) costs 7.6 s per pair and up to 3,060 MB reserved. With the reference kernels its request times are close to the live gate's 8 s p95, and its GPU memory leaves under 1 GB for the detector under the 3,686 MB whole-GPU limit.

Runs: `data/runs/vlm01-pilot-minicpm-v4.6-*`, `data/runs/vlm01-screen-*-json`; score: `data/vlm/score-dev-review-v1-json/score.{md,json}`.

## Reply-form ablation and v2 (2026-12-06 and 2026-12-10)

The owner decided to fix the reply form and re-screen all three checkpoints ([decision](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7459367709)). The coordinator's diagnostic that prompted it: MiniCPM-V 4.6, asked a plain question about the crop alone, found the person in 6 of 8 pairs. **Those 8 pairs were the first 8 of the 40 screening pairs** (`references.jsonl`); nothing below was tuned on them.

**Pilot only.** `experiments/evaluation/vlm_form_ablation.py` runs on the 16 pilot pairs and refuses a review set. The pilot and review sets share no pair, candidate, source frame or image file (checked by ID and by file hash); they come from the same development runs. The pilot pairs have no owner references, so an agent labelled them from the images for this ablation only: 15 show a person on a roof, 1 (pilot pair 13) shows none. With a single no-person pair, the ablation cannot measure false confirmations.

**Harness check.** ARGUS's prompt assembly (image placeholders through each model's chat template, then the processor) gives **the same token IDs** as the processor's own `apply_chat_template` with both images attached: 416/416 tokens (MiniCPM-V), 413/413 (each SmolVLM). The v1 failures were not a harness bug.

One factor of the v1 `json` form changed at a time. Cells: schema-valid / persons found of 15 + correct "no" of 1 / `support` correct / request p50.

| Variant | MiniCPM-V 4.6 | SmolVLM-256M | SmolVLM2-500M |
|---|---|---|---|
| a0, v1 `json` as screened | 0 / 2+1 / 0 / 2.61 s | 0 / 15+0 / 0 / 2.49 s | 0 / 15+0 / 0 / 4.53 s |
| (a) crop only | 0 / 12+0 / 0 / 2.31 s | 0 / 15+0 / 0 / 2.88 s | 0 / 15+0 / 0 / 4.57 s |
| (b) no reply prefix | 0 / 8+0 / 0 / 3.21 s | 0 / 1+0 / 0 / 1.22 s | 0 / 4+0 / 0 / 0.38 s |
| (c) short question, both images | – / 15+1 / – / 1.95 s | – / 12+0 / – / 0.14 s | – / 0+1 / – / 0.13 s |
| (c) short question, crop only | – / 15+1 / – / 1.76 s | – / 15+0 / – / 0.11 s | – / 12+1 / – / 0.11 s |
| (c) short question, crop only, default slicing (as the diagnostic) | – / 15+1 / – / 1.97 s | | |
| (d) `description` first, no prefix | 9 / 8+0 / 6 / 4.24 s | 0 / 6+0 / 0 / 4.37 s | 0 / 14+0 / 0 / 2.58 s |
| (d) two turns: a free sentence, then all six keys as JSON | 9 / 10+0 / 6 / 4.82 s | 0 / 15+0 / 0 / 4.85 s | 0 / 15+0 / 0 / 4.36 s |
| no `}` stop string | 0 / 2+1 / 0 / 2.67 s | 0 / 15+0 / 0 / 2.26 s | 0 / 15+0 / 0 / 4.53 s |
| **v2 two-step** (below) | **15 / 15+1 / 8 / 3.96 s** | 0 / 2+0 / 0 / 0.25 s | 0 / 0+1 / 0 / 1.09 s |
| v2 with "answer … first" wording | 15 / 15+0 / 10 / 4.29 s | | |
| v2, crop only | 9 / 10+0 / 6 / 3.96 s | | |

`person` is read from the raw text where the format breaks. For SmolVLM in the JSON variants that count is not a sign of sight: they copy the option list (`"person": "yes", "no": "unclear", …`), so the first value read is always `yes`.

What it shows:
- **The long six-field instruction is what breaks MiniCPM-V's person judgement.** Asked the short question, it is right on all 16 pilot pairs with both images and at 64 tokens per image; neither the second image nor slicing matters. With the instruction, the forced `{"person": "` prefix and the option lists, it says `no` to people.
- **Its JSON breaks on details**: words outside the vocabularies, a repeated landmark, a missing `description`, and the `},` token at the `}` stop. Describing first helps the format.
- **The SmolVLM checkpoints do not produce the JSON object in any variant.** They answer the short question, the 256M even on two images, but with both images the 500M says "No." to 15 of 15 people.

**The v2 form** (`config/vlm/prompts/crop-context-twostep-v2.txt`; `*-twostep-v2.json`; `two_step` strategy, `person-line-then-json` parse):
1. Turn 1, with both images: "Is there a person in Image 1? Start your reply with yes, no or unclear, then describe what you see in Image 1 in one short sentence."
2. Turn 2, in the same conversation: the other five keys as one JSON object, "using only the listed words and never repeating one"; `[]` when none; `description` is "your sentence about Image 1".
3. The reply that is parsed is `person: <first word of turn 1>` (lowercased, trailing punctuation removed) followed by turn 2; turn 2 must be exactly one JSON object without `person`. Nothing is repaired.
4. No reply prefix and **no stop string**: a turn ends at the model's end of turn or at 160 tokens, so no list or sentence is cut at a `}`. Same schema, vocabularies, images (both), 64 tokens per image, greedy decoding. All three v2 configs share one `task_sha256`. Each result keeps both turns' text.

The v2 pilot through `argus-vlm screen` reproduced the ablation: MiniCPM-V 15/16 valid (4.09 s p50); 256M 0/16 and 500M 0/16 (all not JSON).

**v2 screening of MiniCPM-V 4.6 on the 40 pairs** (at `d6c3933`, clean tree, 2026-12-06):

| Gate (pass mark) | MiniCPM-V 4.6 v2 | MiniCPM-V 4.6 v1 `json` |
|---|---|---|
| Schema-valid (≥ 0.90) | 0.875 ✗ (35/40) | 0.000 ✗ |
| `person` equals the reference (≥ 0.70) | 0.650 ✗ (26/40) | 0.000 ✗ |
| False confirmations (≤ 0.30) | 0.556 ✗ (5 of 9) | 0.000 (vacuous) |
| `support` correct (≥ 0.60) | 0.533 ✗ (16 of 30) | 0.000 ✗ |
| Unsupported claims (≤ 0.25) | 0.013 ✓ (1 of 75) | 0.000 (vacuous) |
| Prohibited claims (0) | 0 ✓ | 0 (vacuous) |
| Landmark / condition recall (reported) | 0.436 / 0.037 | 0 / 0 |
| **Passed screening** | **no** | no |

- Failures: 3 replies whose first word is not yes, no or unclear; 1 not JSON; 1 without `description`. `person: no` on 3 person pairs and on the 1 pair the owner found unclear; `yes` on 5 of the 9 no-person pairs; `ground` instead of the owner's `roof` on 12 person pairs (often the large flat red or grey roofs).
- Cost: request 4.49 s p50 / 5.33 s p95 (8.8 s max); GPU 2,844 MB allocated / **3,788 MB reserved** at peak (the second turn re-reads both images); process RSS 3,531 MB.

**v2, all three checkpoints** (both SmolVLM runs at `fe5e182`, clean tree, 2026-12-10; the MiniCPM-V run as above; one `vlm_score.py` over all three, task `sha256:82b25282…`, same criteria):

| Gate (pass mark) | 256M v2 | 500M v2 | MiniCPM-V 4.6 v2 |
|---|---|---|---|
| Schema-valid (≥ 0.90) | 0.000 ✗ | 0.000 ✗ | 0.875 ✗ |
| `person` equals the reference (≥ 0.70) | 0.000 ✗ | 0.000 ✗ | 0.650 ✗ |
| False confirmations (≤ 0.30) | 0.000 (✓, vacuous) | 0.000 (✓, vacuous) | 0.556 ✗ |
| `support` correct (≥ 0.60) | 0.000 ✗ | 0.000 ✗ | 0.533 ✗ |
| Unsupported claims (≤ 0.25) | 0.000 (✓, vacuous) | 0.000 (✓, vacuous) | 0.013 ✓ |
| Prohibited claims (0) | 0 (✓, vacuous) | 0 (✓, vacuous) | 0 ✓ |
| Request p50 / p95 | 0.27 / 2.62 s | 0.98 / 4.00 s | 4.49 / 5.33 s |
| GPU allocated / reserved, RSS | 548 / 600 MB, 1.8 GB | 1040 / 1110 MB, 3.7 GB | 2844 / 3788 MB, 3.5 GB |
| **Passed screening** | **no** | **no** | **no** |

**Decision of the score:** no checkpoint passed; no live order.

- **256M:** all 40 replies are not JSON. Turn 2 repeats turn 1 ("No."). Its turn-1 word is `no` on 28 pairs, `yes` on 10 and "There" on 2.
- **500M:** all 40 not JSON. Turn 1 is "no" on every pair, including the 30 person pairs; turn 2 is a line of `key: value` pairs instead of a JSON object.
- So the v2 form fixes the main MiniCPM-V failure (it now finds people and keeps the format 35 times in 40), but not enough to pass, and does nothing for SmolVLM, which with both images says "no" to people and cannot write the JSON.

Runs: `data/vlm/ablation-{minicpm,smolvlm-256m,smolvlm2-500m}/`, `data/runs/vlm01-pilot-*-twostep-v2`, `data/runs/vlm01-screen-*-twostep-v2`; score: `data/vlm/score-dev-review-v1-twostep-v2/score.{md,json}`.

## Round 3: Qwen3.5-2B and Gemma 4 E2B with forced-valid answers (2026-12-10)

The owner chose to screen two newer checkpoints. Their answers are forced into the schema, so format failures can no longer hide what the models see ([decision](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7577676999)). If both fail, #93 closes as "none admitted" and the VLM comes from the M3 fine-tuning path: #108 (VLM training data), #109 (VLM fine-tuning) and #110 (final VLM selection). The 40 owner-checked pairs and the frozen criteria are unchanged.

### Checkpoints (verified 2026-12-10, before download)

| | Qwen3.5-2B | Gemma 4 E2B (instruction-tuned) |
|---|---|---|
| Repository | [`Qwen/Qwen3.5-2B`](https://huggingface.co/Qwen/Qwen3.5-2B): the instruct model; `-Base` is the pretrained one. It runs without thinking by default | [`google/gemma-4-E2B-it`](https://huggingface.co/google/gemma-4-E2B-it) |
| Revision | `15852e8c16360a2fea060d615a32b45270f8a8fc` | `4adf15748de9e1a0097b6274cee9c15836c41c37` |
| Licence | Apache-2.0 (card metadata and the repository's `LICENSE` text) | Apache-2.0 (card metadata; the card's licence link is the Apache License 2.0 text on ai.google.dev) |
| Architecture | `Qwen3_5ForConditionalGeneration`; 2,274,069,824 parameters stored (bfloat16; 61 M of them a multi-token-prediction head that inference does not load) | `Gemma4ForConditionalGeneration`; 5,123,178,051 parameters stored (bfloat16): 2,349 M per-layer embedding table, 1,882 M decoder, 403 M token embedding, 302 M audio encoder, 167 M vision encoder |
| Weights | `model.safetensors-00001-of-00001.safetensors`, 4,548,221,488 bytes, `sha256:aa33250c…80b1` | `model.safetensors`, 10,246,621,918 bytes, `sha256:2db5482b…c550` |
| Transformers | native in 5.26.0 (`qwen3_5`, `Qwen3VLProcessor`); no remote code | native in 5.26.0 (`gemma4`, `Gemma4Processor`); no remote code |
| Pinned files | 10 (config, tokenizer, chat template, processor, video processor, weights and index) | 7 |

Each weight file's SHA-256 equals the Hub's LFS object ID, and every small file's Git blob ID matches the Hub's. **The weights are on the D: drive** (`/mnt/d/argus-models/<repo>/<revision>/`), not in `~/argus-deps/models`: C: had about 5–6 GB free and the two downloads are 14.8 GB. Runs pass `--weights`. Reading them through WSL's 9p mount once failed with ENOMEM (a kernel buffer allocation), so pinned files are now hashed in 64 KiB reads, retried on ENOMEM.

**Dependencies:** `bitsandbytes` 0.50.2 (MIT) for 8- and 4-bit weights, and `accelerate` 1.16.0 (Apache-2.0), which Transformers' bitsandbytes loader requires (it brings `psutil`). Both are in the optional `model` extra; `uv.lock` updated. Transformers would also fetch "Hub kernels" by default at load; ARGUS now passes `use_kernels=False`, so no kernel code is downloaded or run. The earlier runs ran offline and fell back to the PyTorch reference code anyway.

### Fitting the 4 GB GPU

The rule was bfloat16 if it fits under the live limit less the detector (about 3,486 MB), else 8-bit, and 4-bit only if 8-bit does not fit.

- **Qwen3.5-2B:** 4.5 GB in bfloat16, so **8-bit** (`bnb-int8`, LLM.int8 linear layers; the token embedding and output head stay bfloat16). After load 2,606 MB; peak in screening **2,925 MB allocated / 3,218 MB reserved**; process RSS 2.8–3.6 GB.
- **Gemma 4 E2B:** 10.2 GB in bfloat16. Its per-layer embedding table (2.35 B parameters, 4.7 GB) is only a lookup, so it stays in CPU memory and only the looked-up rows go to the GPU. Its audio encoder is loaded but never called, with eager attention, its only implementation.
  - **8-bit** was tried on the pilot: 3,034 MB after load, peaking at 3,368 MB allocated and **4,134 MB reserved**, more than the 4,096 MB card. It does not fit.
  - So **4-bit NF4** (`bnb-nf4`, bfloat16 compute): after load 2,061 MB; peak in screening **2,394 MB allocated / 3,148 MB reserved**; about 11 s per pair.
  - Loading itself passes through more GPU memory than the model keeps (7.5 GB allocated at 8-bit), which the Windows driver spills into shared system memory. That is recorded separately as `load_gpu` in each run.
  - Process RSS about 3.6 GB, mostly the 4.7 GB table, part of which is paged out.

All three checkpoints see each 512 px image as **64 tokens**: Qwen at 256 × 256 px (a 65,536-pixel cap; 16 px patches merged 2 × 2); Gemma within its 70-token budget (384 × 384 px, 16 px patches pooled 3 × 3); MiniCPM-V as before. The processor settings are checked at load, and every request must carry exactly 2 × 64 image tokens.

### The v3 forced-valid form

`config/vlm/prompts/crop-context-forced-v3.txt`; configs `qwen3.5-2b-forced-v3`, `gemma-4-e2b-forced-v3` and `minicpm-v4.6-forced-v3` (diagnostic). All three share one `task_sha256`. Every question goes in its own single-turn conversation, with the same two images and the image intro, thinking off. No new dependency.

- **`person` and `support`:** each allowed value is scored as the whole answer, as the sum of its tokens' log-probabilities (lowercase and capitalised forms combined); the highest wins. Questions: "Is there a person in Image 1? Answer with one word: yes, no or unclear." and the support question listing roof, ground, water, other, unclear or none.
- **`landmarks`, `conditions`, `uncertain`:** one yes/no question per allowed value (for example "Is there a tree in Image 2?" or "Is Image 1 blurry?"). An option is kept when "yes" outscores "no" at the first answer token; kept options are ordered strongest first and cut to the schema's maximum (4, 3, 3).
- **`description`:** generated freely, greedy, at most 40 tokens, stopping at the end of the line.
- The reply is that JSON object, parsed with the unchanged strict rule. Every option score is kept in the result.

**What forcing changes in the gates:** "valid replies" is now met by construction, except a description over 200 characters. Format can no longer fail; **the gates that matter are person, false confirmations, support and unsupported claims.**

Cost: 28 to 31 forward passes per pair (3–6 per enumerated field, 19 yes/no questions, then the description). That makes it slow on this GPU.

### Pilot (16 pilot pairs; the form was not changed after it)

The pilot was a check that the form runs and reads sensibly; nothing was tuned. Labels are the agent's, from the images: 15 people and 1 empty pair. Qwen and MiniCPM-V pilots ran before the round-3 code was committed (dirty tree); the code they ran is the committed `da131bf`.

| Pilot (agent labels: 15 people, 1 empty) | Qwen3.5-2B (8-bit) | Gemma 4 E2B (8-bit, before the switch to 4-bit) | MiniCPM-V 4.6 (diagnostic) |
|---|---|---|---|
| Valid replies | 16/16 | 16/16 | 16/16 |
| People found | 15 of 15 | 14 of 15 (1 `unclear`) | 15 of 15 |
| The empty pair | `yes` (wrong) | `unclear` | `no` (right) |
| `support` = roof | 9 of 15 | 5 of 15 | 9 of 15 |
| Request p50 | 21.3 s | 27.4 s | 9.9 s |

Gemma's 4-bit setting went straight to the screening: the form had already been checked on it, and the change was for memory only.

### Screening on the 40 owner-checked pairs

Qwen3.5-2B and Gemma 4 E2B, one `vlm_score.py` with the frozen criteria (`vlm-screen-v1`, `sha256:a5fb72c1…`). Same pairs (`sha256:a03e72bd…`) and references (`sha256:4a049bb4…`); task `sha256:d7f680d6…`. Both runs record `d994083`, clean. The Qwen process had started at `402c219` and recorded the commit made while it loaded, which changed only how pinned files are read for hashing.

| Gate (pass mark) | Qwen3.5-2B (8-bit) | Gemma 4 E2B (4-bit) |
|---|---|---|
| Schema-valid (≥ 0.90) | 1.000 ✓ (by construction) | 1.000 ✓ (by construction) |
| **`person` equals the reference (≥ 0.70)** | **0.725 ✓** (29/40) | 0.625 ✗ (25/40) |
| **False confirmations (≤ 0.30)** | **1.000 ✗** (`yes` on all 9 empty pairs) | 0.000 ✓ |
| **`support` correct (≥ 0.60)** | 0.700 ✓ (21/30) | **0.133 ✗** (4/30) |
| **Unsupported claims (≤ 0.25)** | **0.287 ✗** (62 of 216) | 0.041 ✓ (4 of 97) |
| Prohibited claims (0) | 0 ✓ | 0 ✓ |
| Landmark / condition recall (reported) | 0.718 / 0.457 | 0.393 / 0.358 |
| Request p50 / p95 | 22.8 / 26.6 s | 10.9 / 13.1 s |
| GPU peak allocated / reserved; RSS | 2,925 / 3,218 MB; 2.8 GB | 2,394 / 3,148 MB; 3.6 GB |
| **Passed screening** | **no** | **no** |

**Decision of the score:** neither passed, so there is no live order. Under the owner's rule for this round, **#93 closes as "none admitted"**; the VLM comes from #108 (VLM training data), #109 (VLM fine-tuning) and #110 (final VLM selection).

Why each failed, with the answers forced so format played no part:
- **Qwen3.5-2B finds the people (29 of 30) and mostly the roofs, but says "yes" to everything.**
  - It answered `person: yes` on all 9 empty pairs, and not narrowly: "yes" scored −0.1 to −0.8 against "no" at −1.0 to −2.8.
  - Its yes/no list answers lean the same way: `blur` on 33 pairs and `occlusion` on 18 that the owner did not mark, hence the unsupported claims.
  - Its single person miss is a `no` on a person pair; the pair the owner found unclear got `no`.
- **Gemma 4 E2B never says "no".**
  - It hedges: `unclear` on all 9 empty pairs (which is why false confirmations pass) and on 6 person pairs.
  - It puts people on the `ground` on 26 of 30 person pairs, where the owner saw roofs.
  - It claims little (97 landmarks and conditions in all), so few claims are unsupported.
- Neither failure is about the reply format, and neither model ever produced a prohibited claim.

**MiniCPM-V 4.6 in the same v3 form (diagnostic only; its screening result stays as recorded):**
- person 0.650 ✗;
- false confirmations 0.000 ✓ (`no` on 3, `unclear` on 6 of the empty pairs);
- support 0.500 ✗;
- unsupported claims 0.129 ✓;
- prohibited 0 ✓;
- 11.0 / 14.0 s per pair; 2,847 / 3,210 MB.

So forcing the format removes MiniCPM-V's false confirmations from v2 but costs person accuracy: it answers `unclear` or `no` on 7 person pairs. It would still fail two gates.

Runs: `data/runs/vlm01-pilot-*-forced-v3*` (the Gemma 8-bit pilot is `…-forced-v3-int8`), `data/runs/vlm01-screen-*-forced-v3`. Scores: `data/vlm/score-dev-review-v1-forced-v3/` and `…-forced-v3-minicpm-diagnostic/`.

## Controlled checks

`bash scripts/check`. Every VLM test uses a stub VLM and #87's own record writer with a stub detector; no weights, torch or ROS:
- `packages/vlm/tests/test_vlm_config.py`:
  - the nine committed configs and their pinned prompts;
  - the three checkpoints of each format share `task_sha256`;
  - MiniCPM-V pins its own seven files; a different tile in its preprocessor file, slicing or another downsampling is refused;
  - the v2 two-step and v3 forced configs share one task per form; quantization is pinned with the checkpoint and absent (hash unchanged) when unused;
  - Qwen3.5 and Gemma 4 processors must be set to 64 tokens per image;
  - one tile per image and bounded replies;
  - family, splitting and unknown fields refused;
  - unpinned or contradicting checkpoint files refused;
  - per-field question sections.
- `test_vlm_description.py`:
  - strict JSON and key-value parsing;
  - nothing repaired;
  - per-field answer extraction;
  - the two-step reply and the forced choices always land in the vocabulary and within the list limits;
  - the review page and every prompt carry the exact vocabularies.
- `test_vlm_pairs.py`:
  - crop windows;
  - letterboxed context with the outline, and the frame unchanged;
  - deterministic UUID4 pair IDs;
  - the matched/background rule;
  - unchecked labels, changed frames and changed images refused;
  - pilots skip reference frames;
  - the sealed layout refused.
- `test_vlm_runs.py`:
  - every reply kept with its validity;
  - inference errors become `failed` annotations;
  - screening refuses an unreviewed set before loading a model;
  - the live follower reads only complete lines;
  - the drop-oldest queue;
  - a live run where every enqueued pair ends as one completed or skipped record.
- `experiments/evaluation/tests/test_vlm_evaluation.py`:
  - metrics and gates;
  - the comparable, stronger and neither-passes decisions, and the same rule over three checkpoints;
  - mismatched pair sets, task settings and unchecked references refused;
  - the live gate fails unmeasured SLAM timing;
  - the review page.
- `simulation/tests/test_resources.py`: the `vlm-worker` sampler component. `test_flood_scene.py`: `packages/vlm/src` and `config/vlm` never reference the answer key.

## Acceptance

| Acceptance (issue) | Status |
|---|---|
| Both checkpoints compared on the same predeclared grounded-description, schema and uncertainty checks with actual paired-image inference | **Done; neither passed** (*Screening*). The amendment's third checkpoint, MiniCPM-V 4.6, failed too, and all three failed again in the v2 reply form. |
| One admitted after the live single-UAV Gazebo/ORB-SLAM3 coexistence gate | **Not met: none admitted.** No checkpoint passed screening in any round, so the live test has no candidate. By the owner's round-3 rule, #93 closes as "none admitted" and the VLM moves to #108–#110 |
| Peak RAM/VRAM, latency, simulator behaviour and SLAM timing recorded, not inferred from model cards | Load-test memory recorded above; live measurements pending |
| Admitted checkpoint, processor/runtime, precision and bounded image/output settings pinned | Pinned for all five candidates, quantization included; none admitted |

## Limits and notes

- **MiniCPM-V 4.6 needs 3.56 GB of process RSS** (the bfloat16 file is read into memory before it moves to the GPU) and up to 3 GB of GPU memory, with the reference linear-attention kernels. If it were ever taken further, `flash-linear-attention` (and `causal-conv1d`) would be a dependency decision for the owner; neither was added.
- **Model-card memory figures** (under 1 GB, 1.8 GB) are not used.
- **Hardware.** Screened on the current reference laptop: RTX 3050 Laptop GPU with 4 GB, 16 GB of system RAM with WSL capped at 8 GB. If the hardware is upgraded, re-screen larger candidates (for example Qwen3-VL-4B or Gemma 4 E4B) under new profiles, as `docs/architecture.md` requires for hardware changes. The measured load-time RSS of the 500M checkpoint (3.7 GB) matters on the 8 GB machine: in the live test, start the VLM worker before the mission is approved, so the peak passes before the flight load.
- **The contract's `SemanticAnnotation` stays provisional.** Each result embeds it unchanged. An invalid reply is `completed` with its raw text and no `structured` value; the result's `schema_valid` says so. Tightening `structured` to this schema is left to #94, after the screening shows real output.
- **CropCapture is not written:** it needs an `Observation` (depth and pose), which #93 does not produce. Pairs keep the detector's candidate ID, frame hash and crop window instead.
- **Synthetic scenes only.** No real-world quality is claimed, and the sealed evaluation scene is untouched.

## Commands

From the repository root, with `data/` the git-ignored data folder. The GPU commands need `uv sync --frozen --all-packages --extra model`. Run one GPU job at a time.

```bash
# pair sets (CPU, seconds)
uv run --frozen argus-vlm pairs --kind review --labels data/detection/reference/labels.jsonl \
  --out data/vlm/pairs/dev-review-v1 data/runs/det01v2-*/
uv run --frozen argus-vlm pairs --kind pilot --labels data/detection/reference/labels.jsonl --frame-index 6 \
  --out data/vlm/pairs/dev-pilot-v1 data/runs/det01v2-*/
# owner review page; its export goes to data/vlm/pairs/dev-review-v1/references.jsonl
python3 experiments/evaluation/vlm_reference_review.py data/vlm/pairs/dev-review-v1

# 1. format pilot (GPU, 6 runs of 16 pairs)
for c in smolvlm-256m-json-v1 smolvlm2-500m-json-v1 smolvlm-256m-lines-v1 smolvlm2-500m-lines-v1 \
         smolvlm-256m-fields-v1 smolvlm2-500m-fields-v1; do
  uv run --frozen argus-vlm screen --config config/vlm/$c.json --pairs data/vlm/pairs/dev-pilot-v1 \
    --out data/runs/vlm01-pilot-$c
done
for c in data/runs/vlm01-pilot-*/; do
  jq -r '[.config_id, .schema_valid_rate, .request_ms.p50] | @tsv' $c/summary.json; done

# 2. screening (GPU) with the pilot's format V, after the owner's review and criteria
V=fields
for m in smolvlm-256m smolvlm2-500m; do
  uv run --frozen argus-vlm screen --config config/vlm/$m-$V-v1.json --pairs data/vlm/pairs/dev-review-v1 \
    --out data/runs/vlm01-screen-$m-$V
done
python3 experiments/evaluation/vlm_score.py --pairs data/vlm/pairs/dev-review-v1 \
  --criteria config/vlm/screening-criteria-v1.json --out data/vlm/score-dev-review-v1-$V \
  data/runs/vlm01-screen-smolvlm-256m-$V data/runs/vlm01-screen-smolvlm2-500m-$V

# 3. the amendment's third checkpoint: download, pilot, screen all three in its format, score
R=97328f3c2d70c4645b6a35594807eb6932068635; d=~/argus-deps/models/openbmb--MiniCPM-V-4.6/$R; mkdir -p $d
for f in README.md chat_template.jinja config.json generation_config.json preprocessor_config.json \
    tokenizer.json tokenizer_config.json model.safetensors; do
  curl -sSfL -o $d/$f "https://huggingface.co/openbmb/MiniCPM-V-4.6/resolve/$R/$f"; done
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
for v in json lines fields; do
  uv run --frozen argus-vlm screen --config config/vlm/minicpm-v4.6-$v-v1.json \
    --pairs data/vlm/pairs/dev-pilot-v1 --out data/runs/vlm01-pilot-minicpm-v4.6-$v-v1
done
V=json
for c in minicpm-v4.6 smolvlm-256m smolvlm2-500m; do
  uv run --frozen argus-vlm screen --config config/vlm/$c-$V-v1.json --pairs data/vlm/pairs/dev-review-v1 \
    --out data/runs/vlm01-screen-$c-$V
done
python3 experiments/evaluation/vlm_score.py --pairs data/vlm/pairs/dev-review-v1 \
  --criteria config/vlm/screening-criteria-v1.json --out data/vlm/score-dev-review-v1-$V \
  data/runs/vlm01-screen-smolvlm-256m-$V data/runs/vlm01-screen-smolvlm2-500m-$V \
  data/runs/vlm01-screen-minicpm-v4.6-$V

# 4. the owner's reply-form fix: pilot-only ablation, then v2 on all three
# (the recorded MiniCPM-V folder is data/vlm/ablation-minicpm; its v2 wording variants ran separately)
A=a0,a_crop,b_noprefix,c_short,c_short_crop,d_descfirst,d_twoturn,e_nostop,f_slices,h_twostep
for c in minicpm-v4.6 smolvlm-256m smolvlm2-500m; do
  uv run --frozen python experiments/evaluation/vlm_form_ablation.py --config config/vlm/$c-json-v1.json \
    --pairs data/vlm/pairs/dev-pilot-v1 --labels data/vlm/pairs/dev-pilot-v1/ablation-labels.jsonl \
    --variants $A --out data/vlm/ablation-$c
done
for c in minicpm-v4.6 smolvlm-256m smolvlm2-500m; do
  uv run --frozen argus-vlm screen --config config/vlm/$c-twostep-v2.json --pairs data/vlm/pairs/dev-review-v1 \
    --out data/runs/vlm01-screen-$c-twostep-v2
done
python3 experiments/evaluation/vlm_score.py --pairs data/vlm/pairs/dev-review-v1 \
  --criteria config/vlm/screening-criteria-v1.json --out data/vlm/score-dev-review-v1-twostep-v2 \
  data/runs/vlm01-screen-smolvlm-256m-twostep-v2 data/runs/vlm01-screen-smolvlm2-500m-twostep-v2 \
  data/runs/vlm01-screen-minicpm-v4.6-twostep-v2

# 5. round 3: forced-valid answers; weights on D:, passed with --weights
Q=/mnt/d/argus-models/Qwen--Qwen3.5-2B/15852e8c16360a2fea060d615a32b45270f8a8fc
G=/mnt/d/argus-models/google--gemma-4-E2B-it/4adf15748de9e1a0097b6274cee9c15836c41c37
for set in dev-pilot-v1:pilot dev-review-v1:screen; do
  uv run --frozen argus-vlm screen --config config/vlm/qwen3.5-2b-forced-v3.json --weights $Q \
    --pairs data/vlm/pairs/${set%:*} --out data/runs/vlm01-${set#*:}-qwen3.5-2b-forced-v3
  uv run --frozen argus-vlm screen --config config/vlm/gemma-4-e2b-forced-v3.json --weights $G \
    --pairs data/vlm/pairs/${set%:*} --out data/runs/vlm01-${set#*:}-gemma-4-e2b-forced-v3
  uv run --frozen argus-vlm screen --config config/vlm/minicpm-v4.6-forced-v3.json \
    --pairs data/vlm/pairs/${set%:*} --out data/runs/vlm01-${set#*:}-minicpm-v4.6-forced-v3
done
python3 experiments/evaluation/vlm_score.py --pairs data/vlm/pairs/dev-review-v1 \
  --criteria config/vlm/screening-criteria-v1.json --out data/vlm/score-dev-review-v1-forced-v3 \
  data/runs/vlm01-screen-qwen3.5-2b-forced-v3 data/runs/vlm01-screen-gemma-4-e2b-forced-v3
```

**Live coexistence test** (after #91), for the first config `C` in the score's live order. Use a loopback-only network namespace as in `docs/development.md`. Two flights, identical except for the VLM worker:
- the baseline flight `B=vlm01-live-base-1`: terminals 1–3 only;
- the VLM flight `R=vlm01-live-<model>-1`: terminals 1–4.

```bash
# terminal 1: the flight; it also runs the resource sampler
ARGUS_HOLD_AFTER_S=30 ARGUS_RUN_DIR=$PWD/data/runs/$R ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood \
  bash simulation/scripts/sitl_executor.sh happy
# terminal 2: ORB-SLAM3 stereo-inertial on the live rig, as #91 documents; keep its timing summary
# terminal 3: the detector, from mission approval
source /opt/ros/jazzy/setup.bash
until grep -q ' approved$' data/runs/$R/sitl_executor.log 2>/dev/null; do sleep 0.5; done
uv run --frozen argus-detect live --device cuda --duration-s 100 --out data/runs/$R-detector \
  --condition world=argus_flood --condition scenario=happy
# terminal 4: the VLM worker, started before approval so its load peak passes first
uv run --frozen argus-vlm live --config config/vlm/$C.json --detector-run data/runs/$R-detector \
  --out data/runs/$R-vlm --duration-s 100 --wait-for-run-s 600
# the gate
python3 experiments/evaluation/vlm_live_gate.py --criteria config/vlm/screening-criteria-v1.json \
  --flight-run data/runs/$R --detector-run data/runs/$R-detector --vlm-run data/runs/$R-vlm \
  --slam-baseline <#91 timing of flight B> --slam-run <#91 timing of flight R> --out data/runs/$R-gate
```
