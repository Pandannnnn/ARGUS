# M2-VLM01 evidence: admitting a pretrained crop/context VLM

Issue: [#93](https://github.com/Pandannnnn/ARGUS/issues/93). The contract is the owner-confirmed grilling record of 2026-12-05 in the issue body. The owner's start instruction (2026-12-05, repeated 2026-12-06) covers implementation and the downloads of both checkpoints.

**Status (2026-12-06): the screening ran; neither checkpoint passed.** No checkpoint is admitted, and the live coexistence test has no candidate (see *Screening*). Done so far:
1. the owner checked the 40 review pairs (30 person yes, 9 no, 1 unclear);
2. the owner confirmed the criteria as proposed, frozen in `screening-criteria-v1.json`;
3. the reply-format pilot chose `fields`;
4. the screening of both checkpoints and its score.

A documented alternative is the owner's decision; acceptance is not weakened. The live coexistence test also needs #91's ORB-SLAM3 runtime.

Pair sets, runs and weights stay outside Git (`data/`, `~/argus-deps/`).

## The record, point by point

| Owner-confirmed decision (2026-12-05) | As built | Status |
|---|---|---|
| Screen SmolVLM2-500M-Video-Instruct and SmolVLM-256M-Instruct on the same reviewed development crop/context pairs | Both checkpoints pinned and downloaded. One review set of 40 pairs from the owner-checked #87 reference frames (*Review pairs*). `screen` refuses a review set until every pair has an owner-checked reference, so references are never changed after seeing replies. | Pairs built and drafted; **owner review pending** |
| Score grounded descriptions, schema validity and uncertainty handling with the same criteria | One config per checkpoint and reply format. The two configs of a format share `task_sha256`, everything but the checkpoint, and a test checks it. `vlm_score.py` refuses runs with different pair sets or task settings. Metrics and gates are in *Screening criteria*. | Built; **criteria await the owner** |
| The stronger candidate goes to the live single-UAV Gazebo/ORB-SLAM3 test; 256M first if quality is comparable; the other may follow if the first misses the live gate and it passed screening | `vlm_score.py` decides from the gates: *comparable* means both pass and 256M is within 0.05 of 500M on every gated rate. It writes the live order; a checkpoint that fails screening is never in it. | Built; not run |
| Admit one only after both quality and live resource/timing checks pass; live acceptance uses #91's actual ORB-SLAM3 runtime | `argus-vlm live` and `vlm_live_gate.py`. The gate fails any check it cannot measure, so the SLAM checks fail until #91 supplies its timing. | Built; **blocked on #91** |
| Pin the admitted checkpoint, processor/runtime, precision and bounded input/output settings | Each config pins all 12 checkpoint files, the PIL image processor, bfloat16 on CUDA, one 512 px tile per image (64 tokens), the crop/context construction, the prompt hash, the token limit and the parse rule. Every run records the config hash, the verified file hashes, the torch/Transformers versions and the git commit. | Built; admission pending |
| Later tuning and baseline comparison remain separate | No training code. | Met |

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

**Runtime (uv.lock):** Python 3.12.3, torch 2.15.0+cu132, torchvision 0.29.2, Transformers 5.26.0 (`Idefics3ImageProcessorPil` / `SmolVLMImageProcessorPil`), safetensors 0.8.0, num2words 0.5.14 (LGPL), NumPy 1.26.4, Pillow 12.3.0. torchvision and num2words are there only because SmolVLM2's processor will not load without them, although ARGUS sends no video. The image processor is still the PIL one, chosen explicitly.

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

## Controlled checks

`bash scripts/check`. Every VLM test uses a stub VLM and #87's own record writer with a stub detector; no weights, torch or ROS:
- `packages/vlm/tests/test_vlm_config.py`:
  - the six committed configs and their pinned prompts;
  - the two checkpoints of each format share `task_sha256`;
  - one tile per image and bounded replies;
  - family, splitting and unknown fields refused;
  - unpinned or contradicting checkpoint files refused;
  - per-field question sections.
- `test_vlm_description.py`:
  - strict JSON and key-value parsing;
  - nothing repaired;
  - per-field answer extraction;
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
  - the comparable, stronger and neither-passes decisions;
  - mismatched pair sets, task settings and unchecked references refused;
  - the live gate fails unmeasured SLAM timing;
  - the review page.
- `simulation/tests/test_resources.py`: the `vlm-worker` sampler component. `test_flood_scene.py`: `packages/vlm/src` and `config/vlm` never reference the answer key.

## Acceptance

| Acceptance (issue) | Status |
|---|---|
| Both checkpoints compared on the same predeclared grounded-description, schema and uncertainty checks with actual paired-image inference | **Done; neither passed** (*Screening*) |
| One admitted after the live single-UAV Gazebo/ORB-SLAM3 coexistence gate | **Blocked**: no checkpoint passed screening (an owner decision on an alternative), and #91 is not yet available |
| Peak RAM/VRAM, latency, simulator behaviour and SLAM timing recorded, not inferred from model cards | Load-test memory recorded above; live measurements pending |
| Admitted checkpoint, processor/runtime, precision and bounded image/output settings pinned | Pinned for both candidates; admission pending |

## Limits and notes

- **Model-card memory figures** (under 1 GB, 1.8 GB) are not used. The measured load-time RSS of the 500M checkpoint (3.7 GB) matters on the 8 GB machine: in the live test, start the VLM worker before the mission is approved, so the peak passes before the flight load.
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
