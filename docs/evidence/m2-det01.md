# M2-DET01 evidence: pretrained RGB person detection on rendered views

Issue: [#87](https://github.com/Pandannnnn/ARGUS/issues/87). The contract was grilled and confirmed by the owner on 2026-12-02 ([comment](https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7350167047)). The owner instructed implementation, including the weights download, on 2026-12-05 ([comment](https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7433446337)).

**Status:** live results on the owner's reference laptop (RTX 3050 Laptop GPU, 8 GB WSL2), 2026-12-06. All frames are from **development scenes only**; the sealed `flood-eval-a` was never rendered. Runs, frames and labels stay in the git-ignored `data/`.

**Contract amendment (owner, 2026-12-05,** [comment](https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7434293549)**):**
- heights of 12/18 m (`flood-dev-a`) and 10/16 m (`flood-dev-b`);
- frame sets from the rig held at fixed poses;
- thresholds provisional until a reference sweep.

**Owner decisions on 2026-12-06:**
- the reference boxes are drafted by an agent and checked by the owner;
- the candidate threshold is 0.10 (`rtdetr-r18vd-pilot-v2`).

## What was built

| Part | Where | What it does |
|---|---|---|
| Detector package | `packages/detection/` (`argus-detection`, CLI `argus-detect`) | A uv workspace member. Its default install has only NumPy and Pillow. torch and Transformers come with the `model` extra, so CI and the backend never install them. |
| Configuration | `config/detection/rtdetr-r18vd-pilot-v1.json` | Weight pins, runtime, input, preprocessing, post-processing, thresholds, selection period and queue. Each run records its canonical hash. |
| Selection policy | `argus_detection/selection.py` | Fixed sensor-time bins (`sensor-time-bins/v1`) |
| Region records | `argus_detection/records.py` | One `FrameRecord` per selected image, in `detections.jsonl` |
| Sources | `argus_detection/sources.py` | The live ROS 2 topic, a recorded mcap bag, or replay of an earlier run's exact images |
| Annotation | `argus-detect annotate <run>` | Draws the boxes onto copies of the images. The originals stay unchanged. |
| Offline scorer | `experiments/evaluation/detection_score.py` | Compares runs with manually checked reference labels. It reports results by condition, person size and visibility, lists every miss and false positive, and sweeps thresholds. |
| Resource sampler | `simulation/scripts/resource_sampler.py` | Reports the detector as its own `person-detector` component |
| Answer-key guard | `simulation/tests/test_flood_scene.py` | Now also scans `packages/detection/src` and `config/detection` |

**Why a separate package.** The detector needs torch, about 5 GB with CUDA. The backend must not depend on it, and ordinary CI must not install it. So the detector is a workspace member with an optional `model` extra. Its pure parts (selection, post-processing, records, scorer) are tested in CI with a stub model. The live source is a plain `rclpy` subscriber started by the CLI, not a colcon ROS package: the pilot needs only one topic. A later `runtime/ros2_ws/src/argus_perception` can wrap the same package.

**NumPy below 2.** The live and bag sources import ROS 2 Jazzy's Python modules. Those are built against Ubuntu 24.04's NumPy 1.26. On 2026-12-05, `rclpy`, `rosbag2_py`, `sensor_msgs` and an `Image` serialization round-trip worked from the uv environment (NumPy 1.26.4) after `source /opt/ros/jazzy/setup.bash`. That was an import check, not a live subscription.

## Settled decisions and how they are met

| Contract (grill, 2026-12-02) | As built |
|---|---|
| Pretrained `PekingU/rtdetr_r18vd` through Hugging Face Transformers, person only, one fixed stereo RGB stream | The left camera, `/uav_1/stereo/left/image_raw` (`rgb8`, 640 × 480). Person class 0; the adapter refuses the model if class 0 is not `person`. |
| Pin the revision, checksums, processor/configuration, runtime versions and preprocessing. Record the license and provenance. Weights stay outside Git. | See *Pinned checkpoint*. `verify_weights` refuses unpinned files. The loading report must show no missing or mismatched keys. Every run's `run.json` records the config, its hash, the verified file hashes, the torch/CUDA/Transformers versions, the device and the git commit. |
| No hosted inference, paid service or training | Local files only (`local_files_only=True`). There is no training code. |
| Two selected frames per simulation second on a fixed sensor-time schedule, independent of SLAM keyframes. Full-rate streams are kept for recording and SLAM. | `selection.period_ns = 500000000`. The first frame captured in each 0.5 s bin of simulation time is selected, with bins counted from time zero, so a run's start or a subscriber's lag cannot move them. The detector only subscribes to the left topic; the rig, the bridges and any recorder are untouched. Bins with no frame are counted as `missed_bins`, never filled. |
| Favour recall; keep confidences, false positives, misses and zero-detection frames, and their cost | Every region scoring 0.05 or more is retained and ranked. Candidates score 0.25 or more (provisional). Zero-detection, skipped and failed images each get a record. Each record has timing; each run has a `summary.json`. |
| One common, versioned threshold/preprocessing configuration | One file per `config_id`. Changing it means a new file, and `replay` re-runs old images under it. |
| Keep the source capture identity and image-coordinate provenance for later crops and context | Each record has the image as a content-addressed PNG artifact (`frames/<capture_time_ns>.png`, SHA-256), `image_id = uav/camera/capture_time_ns`, the topic, message index and bin. Each region has its pixel box in that exact image and the model's raw normalized box. |
| Boxes must match the source image coordinates after preprocessing | The processor stretches the whole 640 × 480 image to 640 × 640, with no crop and no padding. A normalized box therefore maps to source pixels by multiplying by 640 and 480. The adapter refuses a processor file or loaded processor that pads, normalizes or resizes differently. Boxes are clipped to the image, using the same strict rule as `Observation`. |
| Output satisfies the observation contract | Each region's `detection` is `argus_contracts.observations.Detection` as it is: box, confidence, `detector = PekingU/rtdetr_r18vd`, `detector_version = <revision>/<config_id>`, and `preprocessing_sha256`. A test builds a valid `Observation` from generated regions. |
| The sealed evaluation scene stays out | `argus-detect` refuses conditions or paths that name `flood-eval`. Reference labels are made by hand. No answer key is read. |

## Pinned checkpoint (downloaded 2026-12-05)

| | Value |
|---|---|
| Repository | [`PekingU/rtdetr_r18vd`](https://huggingface.co/PekingU/rtdetr_r18vd) |
| Revision | `ac77a11ff0170a41b771c03264987f8ce2b0d753` (last modified 2024-07-01) |
| License | Apache-2.0, as declared on the model card. Transformers is Apache-2.0 ([LICENSE](https://github.com/huggingface/transformers/blob/main/LICENSE)). |
| Training data | COCO (model card) |
| Location | `~/argus-deps/models/PekingU--rtdetr_r18vd/ac77a11ff0170a41b771c03264987f8ce2b0d753/`, outside Git |
| `model.safetensors` | 80,904,152 bytes, `sha256:fe87a5a30f5daf298d10794c7682a63b6107986f97d6a770ba948d89e4340093` (equal to the Hub's LFS object ID) |
| `config.json` | `sha256:8493be71f51a1c0a741f8f71ec151039227579379de7bcba047c0470d9320c3c` |
| `preprocessor_config.json` | `sha256:ffb4b9461a1dad746be8f0f9c8330ed7743a1ba5fba4f75c232cd281b3d4c64a` |
| `README.md` (model card, not pinned in the config) | `sha256:0d6d6065595011f4897e724f11d2b86494764eba68e3514cc6c70f0a851e539e` |
| Runtime (uv.lock) | Python 3.12.3, torch 2.15.0+cu132, Transformers 5.26.0 (`RTDetrImageProcessorPil`, the PIL backend), safetensors 0.8.0, NumPy 1.26.4, Pillow 12.3.0 |

Download, from a fresh empty folder:

```bash
REV=ac77a11ff0170a41b771c03264987f8ce2b0d753
D=~/argus-deps/models/PekingU--rtdetr_r18vd/$REV
mkdir -p $D
for f in config.json preprocessor_config.json model.safetensors README.md; do
  curl -sSfL -o $D/$f "https://huggingface.co/PekingU/rtdetr_r18vd/resolve/$REV/$f"
done
uv run --frozen argus-detect verify --no-load
```

**Preprocessing as pinned:**
- rgb8 left image, not cropped;
- resized to 640 × 640 with bilinear resampling, aspect ratio not kept;
- rescaled by 1/255;
- no mean/std normalization and no padding;
- float32.

**Post-processing:** the sigmoid of the person logit for each of the 300 queries, with no NMS (RT-DETR has none). Normalized centre/size boxes are mapped to source pixels and clipped.

## Loading smoke test (CPU, 2026-12-05; loading only, not acceptance)

`argus-detect verify --device cpu --image football-match.jpg` was run once, with two threads. The image is the model card's sample [`football-match.jpg`](https://huggingface.co/datasets/mishig/sample_images/resolve/main/football-match.jpg) (800 × 533, `sha256:d65b6f72…b579e07c4`), kept outside the repository.

- All three files matched their pins. The loading report showed no missing, unexpected or mismatched keys.
- Loading plus warm-up took 9.3 s. The single inference took 1.3 s on the CPU. Peak RSS was 1.06 GB.
- It found 10 candidates (0.957, 0.928, 0.884, 0.664, then 0.37 and below). 100 regions scored 0.05 or more, which is the per-image retention limit.

This shows only that the pinned checkpoint loads and runs end to end. A CPU run is debugging evidence, not the GPU demonstration the contract requires.

## Controlled checks

`bash scripts/check`. Every detector test uses a stub model, with no weights, torch or ROS:

- `packages/detection/tests/test_selection.py`:
  - first frame per bin;
  - 20 Hz at the rig's 48/52 ms cadence gives 2 per simulated second;
  - the start point does not change the selection;
  - missed bins are reported, not filled;
  - out-of-order and duplicate frames are never selected twice.
- `test_config.py`:
  - the committed pins;
  - the hashes change only with what they cover;
  - the detector identity fits `Detection`;
  - unknown fields and unpinned files are refused;
  - a padding, normalizing or reshaping processor is refused.
- `test_postprocess.py`:
  - the 640 × 480 stretch mapping;
  - clipping, and dropping boxes that end up empty;
  - 300 random boxes all lie inside the image;
  - floor, threshold, rank and limit;
  - region IDs stay stable;
  - malformed output is refused;
  - each region builds a valid `Observation`.
- `test_pipeline.py`:
  - lossless PNG artifacts with checksums;
  - zero-detection, skipped and failed records;
  - the run folder and its summary;
  - an existing run is never overwritten;
  - replay reproduces identical regions and refuses a changed image;
  - the drop-oldest queue;
  - ROS `Image` decoding with row padding;
  - annotation writes copies only;
  - the CLI refuses the sealed layout;
  - `verify --no-load`.
- `experiments/evaluation/tests/test_detection_score.py`:
  - matches, misses and false positives by group, size and visibility;
  - the threshold sweep;
  - labels must match the exact image checksum;
  - unusable views are counted but not scored.
- `simulation/tests/test_resources.py` covers the `person-detector` component. `test_flood_scene.py` checks that the detector does not reference the answer key.

**One manual check of the live path, not in CI (2026-12-05).** The live path ran with real `rclpy`, the stub model and a fake in-process publisher, on an isolated `ROS_DOMAIN_ID=87`.
- The publisher sent 60 frames of 640 × 480 `rgb8` on `/uav_1/stereo/left/image_raw`, at 20 Hz with the rig's 48/52 ms stamps.
- `run_live` received 58 (the first two came before discovery), at 19.99 messages per simulated second.
- It selected 6 images over 2.85 simulated seconds (2.08 per second) with no missed bins or skips.
- Latency was 4–11 ms.

This checks the subscription, decoding, selection and queue only. It says nothing about the real model or the simulator.

## Acceptance

| Acceptance (issue and grill) | Status | Evidence |
|---|---|---|
| Actual rendered frames give inspectable detections with image IDs, boxes and confidence | **Met** | 16 condition runs, 388 processed frames; `detections.jsonl` and `argus-detect annotate` overlays (*Frame sets and detection*) |
| Misses, false positives and unusable viewpoints are kept and reported, by condition and person size | **Met** | `score-rtdetr-r18vd-pilot-v{1,2}/score.{md,json}`: every miss and false positive listed, by condition, size and visibility (*Scores*) |
| Adjustments use development scenes only and are versioned | **Met** | v2 changes only the candidate threshold, chosen from the development reference sweep. The 16 runs were replayed on the identical images (hash-checked). |
| No training requirement without measured need and a separate approved scope | **Met** | No training. Small-person recall is a measured limit, not a training task here. |
| Stable candidate regions and confidence independent of VLM descriptions; crop/context source identity kept | **Met** | Each region keeps the source bag, topic, message index, image hash and source-image box coordinates |
| Fixed sensor-time selection independent of SLAM keyframes; image-local outputs kept for identical-evidence replay | **Met** | `sensor-time-bins/v1`, 2 per simulated second. v2 replayed v1's exact images. |
| Actual inference on the RTX 3050 alongside the active camera rig: sustained 2 Hz, latency, skips/delays, CPU/RAM/VRAM and simulation speed | **Met** | *GPU coexistence*: 2.01 per simulated second, 0 skipped or missed; latency p95 236 ms; real-time factor 1.00 |
| 16 condition groups: 2 development layouts × 4 variants × 2 safe camera heights | **Met** | *Frame sets and detection* |
| Reference set manually checked, including empty views and partly occluded people | **Partly met; owner-accepted limit** | 32 owner-checked frames with 22 partly visible people, but no empty views, so false alarms on empty views are not measured. The owner accepted this as a limit on 2026-12-06 ([#87](https://github.com/Pandannnnn/ARGUS/issues/87)); they are to be measured in the live spot checks after #97. |

## Frame sets (fixed poses, owner decision Q2)

`simulation/scripts/capture_detection_frames.py`:
- **Gazebo alone, no flight:** it loads a generated development world, adds the `x500_stereo` rig as a static model, and runs Gazebo headless with GPU rendering. No PX4 and no ROS graph.
- **Five poses from the zone polygon only** (never the answer key): the four edge midpoints inset 7 m and facing the centre, plus the centre facing east. The body is level, so the cameras look 45° down, as in flight.
- **Per pose:** 1 s to settle, then a 2 s matched stereo clip (40 pairs) into a zstd MCAP bag.
- **Refusals:** evaluation scenes, and heights below the scene's minimum safe altitude.

The scenes in `data/scenes` were **regenerated first**: the copies on disk predated #83's final generator (11.3 m instead of 12.0 m for `flood-dev-a`). They are regenerated with the merged generator for both development layouts: `flood-dev-a` 12.0 m and `flood-dev-b` 9.7 m, matching the M2-FLD01 evidence.

**Result:** 16 groups × 5 poses × 40 stereo pairs = **3,200 pairs, 325 MB**. Each group's `capture.json` records the world hash, height and rig.

| Layout | Heights (normal / higher) | Variants |
|---|---|---|
| `flood-dev-a` | 12 m / 18 m | `baseline`, `low_texture`, `overcast`, `occluded` |
| `flood-dev-b` | 10 m / 16 m | the same |

## Detection on the frame sets (GPU)

`argus-detect bag --device cuda` on each group: 23–25 selected frames per group (2 per simulated second over the five 2 s clips).
- **Speed:** inference about 24 ms per frame on the GPU, end-to-end latency p95 43–58 ms.
- **Missed bins:** these are the 1 s settle gaps between poses, where no frames were recorded.

## GPU coexistence (live, the active camera rig)

- **Run:** the `x500_stereo` rig flew the `happy` scenario in `argus_flood` (flight passed: landed, disarmed, home within 1.5 m). Meanwhile `argus-detect live --device cuda` ran on the live left camera from mission approval for 100 s. The run used the v1 config; v2 changes only a threshold, not the compute.
- **Isolation:** the run was in a loopback-only network namespace (#134/#135).

| Measure | Result |
|---|---|
| Selection | **152 frames, 2.012 per simulated second**; 0 missed bins, 0 skipped, 0 failed |
| Inference | median 60 ms, p95 203 ms, max 268 ms (GPU shared with Gazebo rendering) |
| End-to-end latency | median 77 ms, **p95 236 ms**, max 404 ms (the budget at 2 Hz is 500 ms) |
| Detector process | 27 % of one core mean (p95 98 % at model load), RSS 1.66 GB |
| Detector GPU memory | 175 MB allocated, 236 MB reserved |
| Whole GPU (Gazebo + detector) | 685 MB peak of 4 GB, utilisation 20 % mean |
| Machine | 28 % mean system CPU, ≥ 3.6 GB RAM free, no swap |
| Simulation speed | real-time factor **1.000 mean, 0.989 minimum** |

The live queue (`max_pending` 2, dropping the oldest) and fp32 never dropped a frame (open question 4).

## Reference set

- **Frames (32):** 2 per condition, chosen by a fixed rule before any scoring: the 1st and the 13th selected frame by capture time (`data/detection/reference/selection.json`).
- **Draft:** boxes were drafted by an agent from zoomed views of the PNGs only. No detector output was used, no answer key, and no scene config (`labels-draft-notes.md`).
- **Owner check:** the owner checked **all 32 frames** on `review.html` (`experiments/evaluation/reference_review.py`). They redrew 2 boxes and confirmed the 4 the agent marked uncertain. The result is **116 people: 94 full, 22 partial**. Every label records `checked_by: owner`.

**Limits of the set:**
- **The same people repeat.** The 32 frames show 8 viewpoints (2 scenes × 2 heights × 2 poses), each seen in all 4 variants, so there are only about 29 distinct people. Variant comparisons are paired.
- **Awnings hide few people:** from this camera angle only 3 are actually covered.
- **No empty or unusable frames**, so false alarms on empty views are not measured. The owner accepted this as a limit on 2026-12-06; the live spot checks after #97 measure it.

## Scores (IoU ≥ 0.5)

**Threshold sweep, chosen before freezing:**

| Candidate threshold | Found | Recall | False positives (32 frames) |
|---|---|---|---|
| 0.05 | 91 | 0.78 | 259 |
| **0.10 (v2, owner's choice)** | **60** | **0.52** | **62** |
| 0.15 | 35 | 0.30 | 22 |
| 0.20 | 27 | 0.23 | 6 |
| 0.25 (v1) | 19 | 0.16 | 3 |
| 0.40 | 7 | 0.06 | 0 |

**v2, replayed on the identical images:**

| Group | Recall | Precision |
|---|---|---|
| `flood-dev-a` 12 m: baseline / low_texture / occluded / overcast | 0.67 / 0.83 / 0.67 / 1.00 | 0.36 / 0.36 / 0.33 / 0.75 |
| `flood-dev-a` 18 m | 0.78 / 0.44 / 0.44 / 0.78 | 0.54 / 0.80 / 0.67 / 0.58 |
| `flood-dev-b` 10 m | 0.17 / 0.17 / 0.33 / 0.50 | 0.20 / 0.20 / 0.33 / 0.60 |
| `flood-dev-b` 16 m | 0.38 / 0.25 / 0.13 / 0.75 | 0.60 / 0.50 / 0.25 / 0.86 |
| **Person height < 20 px / 20–40 px** | **0.39 (27/69) / 0.70 (33/47)** | |
| **Visibility full / partial** | 0.54 (51/94) / 0.41 (9/22) | |

**Findings:**
- The pretrained checkpoint does find rendered people, but **small people (< 20 px) are its main weakness**. At v1's 0.25 it found 6 % of them.
- `overcast` scores best throughout. `flood-dev-b` is harder than `flood-dev-a`, especially at its 10 m height, where the viewpoints cut people at the edges.
- With so few distinct people, these differences are indications, not measured effects.

## Open questions, answered

1. **Heights:** 12/18 m and 10/16 m (owner, 2026-12-05).
2. **Frames:** fixed poses (owner, 2026-12-05). A few live spot checks are to follow once #97 lands.
3. **Thresholds:** candidate 0.10 (v2, owner, 2026-12-06). Record floor 0.05 and at most 100 regions per image are unchanged.
4. **Live queue and fp32:** no frame dropped in the live run (*GPU coexistence*).

## Limits and follow-ups

- **Synthetic rendering only.** No real-world or formal study accuracy is claimed, and the sealed evaluation scene is untouched.
- **Small-person recall** is the measured limit. Flying lower, higher-resolution input or tiling, and a detector fine-tune would each need their own approved scope.
- **People in the water** are not in these scenes: #138 (to be grilled).
- **Live spot checks in the flood scenes** wait on #97.

## Commands

From the repository root (`data/` is git-ignored). The GPU commands need `uv sync --frozen --all-packages --extra model`, ROS 2 sourced, and `gz_harmonic_env.sh` and `gpu_render_env.sh` sourced for capture. Under WSL mirrored networking, capture and live runs used a loopback-only network namespace (see `docs/development.md`).

```bash
# frame sets (per layout/variant/height)
PYTHONNOUSERSITE=1 python3 simulation/scripts/capture_detection_frames.py \
  --scene data/scenes/flood-dev-a/baseline --height-m 12 --out data/detection/frames/flood-dev-a-baseline-h12
# detection on a frame set
uv run --frozen argus-detect bag --device cuda --bag data/detection/frames/flood-dev-a-baseline-h12/bag \
  --out data/runs/det01-flood-dev-a-baseline-h12 \
  --condition layout=flood-dev-a --condition variant=baseline --condition height_m=12
# reference review page, then scoring
python3 experiments/evaluation/reference_review.py data/detection/reference
python3 experiments/evaluation/detection_score.py --labels data/detection/reference/labels.jsonl \
  --out data/detection/reference/score-rtdetr-r18vd-pilot-v2 data/runs/det01v2-*/
# a new threshold on the identical images
uv run --frozen argus-detect replay --run data/runs/<earlier> \
  --config config/detection/rtdetr-r18vd-pilot-v2.json --out data/runs/<new>
```
