# M2-DET01 evidence: pretrained RGB person detection on rendered views (draft)

Issue: [#87](https://github.com/Pandannnnn/ARGUS/issues/87). The contract was grilled and confirmed by the owner on 2026-12-02 ([comment](https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7350167047)). The owner instructed implementation, including the weights download, on 2026-12-05 ([comment](https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7433446337)).

**Status: draft.** The code, the controlled tests, the pinned weights and a CPU loading smoke test are below. **The real-render detection results and the GPU coexistence measurements are PENDING.** No rendered flood frame has been run through the detector yet, and nothing here shows that the detector is useful on synthetic persons.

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

## Real-render detection results: PENDING

Not run. The commands are below. On 2026-12-05 the 8 GB reference machine was measuring #73 and the other heavy runs were held back. Nothing in this section is evidence yet.

| Acceptance (issue and grill) | Status |
|---|---|
| Actual rendered frames give inspectable detections with image IDs, boxes and confidence | PENDING |
| Misses, false positives and unusable viewpoints are kept and reported, by condition and person size | PENDING (scorer ready) |
| Adjustments use development scenes only and are versioned | PENDING (config and replay ready) |
| No training requirement without measured need and a separate approved scope | No training is introduced |
| Stable candidate regions and confidence independent of VLM descriptions; crop/context source identity kept | Built; PENDING on real frames |
| Fixed sensor-time selection independent of SLAM keyframes; image-local outputs kept for identical-evidence replay | Built; PENDING on real frames |
| Actual inference on the RTX 3050 alongside the active camera rig: sustained 2 Hz, latency, skips/delays, CPU/RAM/VRAM and simulation speed | PENDING |
| 16 condition groups: 2 development layouts × 4 variants × 2 safe camera heights | PENDING (see open questions) |

### Commands for the pending runs

Run them from the repository root. Runs go to the git-ignored `data/`.

**1. Install the model and load it on the GPU** (one inference):

```bash
uv sync --frozen --all-packages --extra model
uv run --frozen argus-detect verify --image <any image>
```

**2. GPU coexistence with the active camera rig.**

Terminal 1 starts a flight with the stereo rig. It must not record stereo: a flight that records stereo is a sensor run, not flight evidence (M2-CAM01).

```bash
ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood bash simulation/scripts/sitl_executor.sh happy
```

Terminal 2 starts the detector once `/uav_1/stereo/left/image_raw` publishes:

```bash
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=0 FASTDDS_BUILTIN_TRANSPORTS=SHM
uv run --frozen argus-detect live --duration-s 240 \
  --out data/runs/det01-live-argus_flood-$(date -u +%Y%m%dT%H%M%SZ) \
  --condition world=argus_flood --condition scenario=happy
uv run --frozen argus-detect annotate data/runs/det01-live-argus_flood-<UTC>
```

Where each measurement comes from:
- **2 Hz rate, missed bins, skips (`queue_full`) and latency:** the detector's `summary.json` (`selected_per_sim_s`, `processed_per_wall_s`, `missed_bins`, `status`, `latency_ms`, `inference_ms`).
- **Detector VRAM:** `run.json` → `model.gpu_max_memory_*`.
- **CPU and RAM:** the SITL run's `resources-summary.md`, where the `person-detector` component appears.
- **System GPU load/VRAM and real-time factor:** the same sampler file.
- **Comparison:** the M2-CAM01 A/B flight without the detector.

**3. The 16 condition frame sets.** The commands depend on the open question below about how the frames are produced. With a recorded stereo sensor run (`ARGUS_RECORD_STEREO=1`, development layouts only), run once per condition:

```bash
source /opt/ros/jazzy/setup.bash
uv run --frozen argus-detect bag --bag data/runs/<sensor-run>/bag \
  --out data/runs/det01-flood-dev-a-baseline-h<H>-<UTC> \
  --condition layout=flood-dev-a --condition variant=baseline --condition height_m=<H>
```

The 16 combinations are layout `flood-dev-a`/`flood-dev-b`, variant `baseline`/`low_texture`/`occluded`/`overcast`, and two heights. With a live flight per condition, use `live` with the same `--condition` labels.

**4. Reference labels and scoring.**

Choose the reference frames before any tuning. Label them by hand into `data/detection/reference/labels.jsonl`; the format is in the scorer's docstring. Then:

```bash
python3 experiments/evaluation/detection_score.py \
  --labels data/detection/reference/labels.jsonl \
  --out data/detection/reference/score-rtdetr-r18vd-pilot-v1 data/runs/det01-flood-*
```

**5. Changing a threshold** (identical evidence, versioned):

```bash
uv run --frozen argus-detect replay --run data/runs/<earlier> \
  --config config/detection/<new-config>.json --out data/runs/<earlier>-replay-<config_id>
```

## Open questions for the owner (not decided here)

1. **The two camera heights.** The grill names the normal survey height and one higher height chosen with #86's camera pilot. The M2-CAM01 evidence fixes the rig but no survey height. M2-FLD01 caps heights between each layout's minimum safe altitude (12.0 m for `flood-dev-a`, 9.7 m for `flood-dev-b`) and that altitude plus 12 m.
2. **How the condition frames are produced.** Flights in the generated scenes need the generated zone wired into the stack (#97, open). The scripted scenarios fly `demo-zone-a` at 5 m, which is unsafe in these scenes. The options include a stereo sensor run per layout/variant once #97 lands, or a static posed rig in each development world, as the calibration check does.
3. **The starting thresholds** (record floor 0.05, candidate 0.25, at most 100 retained regions per image) are an implementation starting point, to be re-chosen from the reference-set sweep. The grill asks to measure before freezing.
4. **The live queue size** (`max_pending` 2, dropping the oldest) and running in fp32 are untested on the GPU.
