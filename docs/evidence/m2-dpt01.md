# M2-DPT01 evidence: the common stereo-depth projection procedure

Issue: [#88](https://github.com/Pandannnnn/ARGUS/issues/88). The owner confirmed the contract on 2026-12-02 (the grill record comment on the issue) and instructed implementation on 2026-12-06.

**Status:** procedure, controlled checks and offline development evidence on #87's fixed-pose frame sets, 2026-12-06. Development scenes only; the sealed `flood-eval-a` was never rendered or read. Runs and scores stay in the git-ignored `data/`. The resource cost with the live cameras and detector active was measured on one SITL flight (*Live cost*): the flight passed, and depth costs about 12 % of one core and 130 MB. **Finding:** the Python subscribers receive about 16–17 of the cameras' 20 Hz, so 16 % of selected pairs lack their right image.

**Owner decisions (2026-12-06, [issue comment](https://github.com/Pandannnnn/ARGUS/issues/88#issuecomment-7457666301)):** `sgbm-pilot-v1` (`sha256:475e67343f201960e0916ee5d47f1bbd4f49c495145c07da68de5fd49d994310`) and `supported-core-mode/v1` are **frozen**, before any held-out evaluation; a change needs a new config id and an owner decision. The lost live pairs are **accepted for now** and stay `missing_stereo_pair`; revisit only if #92 (Spatial Memory) shows the coverage matters.

## What was built

| Part | Where | What it does |
|---|---|---|
| Depth package | `packages/depth/` (`argus-depth`) | A uv workspace member: NumPy, Pillow and OpenCV (`opencv-python-headless` 4.11, below 4.12 so NumPy stays at 1.26 for ROS 2 Jazzy). No torch. |
| Calibration | `argus_depth/calibration.py` | Reads the rig's `calibration.json` and refuses any pair it cannot treat as rectified |
| Geometry | `argus_depth/geometry.py` | `Z = fx · baseline / d`, back-projection into the left optical frame, and the calibrated body transform |
| Matcher | `argus_depth/disparity.py` | OpenCV CPU `StereoSGBM`, grayscale, left as reference, one thread. The raw 1/16 px map is kept as evidence. |
| Sampling rule | `argus_depth/sampling.py` | `supported-core-mode/v1`: one actual supported pixel with its own disparity, or an explicit unresolved reason |
| Records | `argus_depth/records.py` | `StereoFrameRecord` per capture, `DepthRegionRecord` per detector region, with the contract's `DepthEvidence` unchanged |
| Configuration | `config/depth/sgbm-pilot-v1.json` | Matcher, sampling, selection and queue. Each run records its hash. |
| Sources and CLI | `sources.py`, `pipeline.py`, `cli.py` | `bag` (a detector run's captures from its stereo bag), `live` (both camera topics), `regions` (judge a detector run on stored disparity), `sample` (one box) |
| Evaluator | `experiments/evaluation/depth_reference.py`, `depth_score.py` | Evaluator-only. Analytic scene surfaces, person envelopes, scores and sweeps. |
| Resource sampler | `simulation/scripts/resource_sampler.py` | Reports `argus-depth` as its own `stereo-depth` component |
| Answer-key guard | `simulation/tests/test_flood_scene.py` | Now also scans `packages/depth/src` and `config/depth` |

## Settled requirements and how they are met

| Grill record (2026-12-02) | As built |
|---|---|
| The physical reference is a supported visible person-surface point, not a foot, support point or body centre. Keep the pixel, disparity/depth, calibration and camera-frame 3D evidence. Preserve height; revisits use horizontal coordinates. | See *The reference*. Each region record keeps the selected pixel, its disparity, depth, left optical-frame point, body-frame point, the calibration hash, the stereo pair and the raw disparity map. Nothing projects onto a plane. |
| One common procedure independent of the SLAM pipeline. No person depth from an estimator's map, no flattening onto water/ground, no fabricated uncertainty. | The package reads only the stereo pair, the calibration, the detector's regions and its configuration. It has no pose, map or estimator input. No uncertainty field is produced; the measured error by range is reported here, not attached to observations. |
| Start with CPU OpenCV StereoSGBM on the calibrated images. Tune and record parameters on development evidence. Measure quality and CPU/resource cost with cameras and detector active. | SGBM on the rig's rectified pair. Parameters tuned on the development frame sets (*Tuning*). Quality is measured offline below. The live cost is under *Live cost*: 12 % of one core and 130 MB beside the detector, and the flight passed. |
| A fixed, versioned rule identifies an actual supported sample in the region; no pixel with an unrelated median depth. Ambiguous, contaminated, invalid or missing depth stays unresolved; consistency alone does not prove a person surface. | `supported-core-mode/v1` (*The procedure*). The selected disparity is always the selected pixel's own (tested). Seven closed unresolved reasons. Every resolved sample carries `surface_attribution: "unverified"`. |
| A learned stereo model needs a separately agreed scope. | None added. SGBM's measured limits are reported below for the owner's decision. |
| Validate analytic camera/disparity/extrinsic cases against exact 3D points; cover invalid disparity, missing evidence, multi-surface contamination, rooftops and partial occlusion; keep failures and inputs. | *Controlled checks*. Unresolved region records keep their candidate sample and statistics; the stereo pair and disparity are kept for every capture. |
| Validate the sampling rule on rendered development evidence; report supported-point error and unresolved coverage, and resource cost with the other components active. | *Results on the development frame sets* (offline). Resource cost with the other components active: *Live cost*. |
| The evaluator uses the same physical reference. `targets.json` actor placements are not visible-surface truth. Keep actor/support references separate; truth never enters projection or sample selection. | *The reference* and *Evaluator*. The actor support point is reported only as a separate horizontal reference. |
| Choose tolerances from development evidence before freezing; report unresolved coverage and contamination, not only a small error on survivors. | *Tuning* and *Results*: coverage, every unresolved reason and background capture are reported beside the errors. |
| Deliver image-local camera-frame depth/evidence and validation support; mission-frame projection, revisions and associations are later (#92). No detector/SLAM-specific depth, learned depth, formal scorer or sealed-scene tuning. | As scoped. The scorer is a development tool, not the formal experiment scorer. |

## The reference (documented before evaluation)

**Estimate: a supported visible person-surface point.** It is the surface seen through one actual left-image pixel inside the detector's box, at that pixel's own SGBM disparity:
- the camera-frame point `(x, y, z)` in `uav_1/left_camera_optical` (z forward, x right, y down);
- the body-frame point through the calibrated `base_link → left_camera_optical` transform.

It is not a foot, a support point or a body centre. On a standing person it is usually on the torso or legs; on a sitting person, wherever the body faces the camera.

**Horizontal revisit representation.** Spatial Memory (#92) will carry the camera-frame point into the mission frame with the capture pose and alignment (`docs/spatial-memory.md`). The full 3D point is kept, including its height. Revisit planning uses its east/north components only; its height is never replaced by a water or ground plane.

**Matching evaluator reference.** The visible person-surface point seen through the *same* selected pixel lies on that pixel's ray. The evaluator bounds it with an evaluator-only person envelope (below). The visible part of the ray inside the envelope is the interval the true surface point must lie in.
- An estimate inside the interval has a lower error bound of 0, and an upper bound of the interval's far end.
- An estimate outside it is at least its distance to the interval away.
- An estimate closer to the background surface behind the person than to the interval is counted as **background capture**.

The actor support point from the answer key is a different reference. It is reported only as a separate horizontal offset, never as surface truth.

## The procedure (`supported-core-mode/v1`, `sgbm-pilot-v1`)

**Matcher.** OpenCV 4.11 `StereoSGBM`, `MODE_SGBM_3WAY`:

| Parameter | Value |
|---|---|
| minDisparity, numDisparities | 0, 48 (down to 1.67 m) |
| blockSize | 5 |
| P1, P2 | 50, 200 (tuned) |
| disp12MaxDiff, uniquenessRatio | 1, 10 |
| speckleWindowSize, speckleRange, preFilterCap | 50, 1, 31 |

Grayscale is OpenCV's RGB→gray. Pixels without a valid match are NaN, never zero. That includes the 48-px left border band the search cannot reach.

**Sampling rule.**
1. **Region:** the pixels whose centres lie in the box. **Core:** its centred 50 % × 50 %. Fewer than 4 core pixels: `region_too_small`.
2. **Valid samples:** core pixels with a finite positive disparity. None: `no_valid_disparity`. Under 50 % of the core: `insufficient_valid_disparity`.
3. **One surface:** a window of `± max(0.25 px, d² · 0.6 m / (fx · baseline))`, a ±0.6 m depth window that never narrows below 0.25 px, the measured median matcher error (*Results*). The **mode** is the valid sample with the most samples in its window. Under 60 % of the valid core samples in it: `ambiguous_surfaces`.
4. **Supported sample:** the mode member whose disparity is closest to the members' median. Its own pixel and own disparity are the result.
5. **Far limit:** a disparity below 2.3 px (beyond 34.8 m): `out_of_range`.
6. **Nothing nearer:** more than 20 % of the whole box's valid samples nearer than the sample by more than its window: `nearer_surface_in_region`. Either background was selected behind the person, or something in front covers them; depth cannot tell which.

A capture without a stereo pair or disparity gives `missing_stereo_pair`. Ties are broken deterministically (core centre, then nearer surface, then row and column). A resolved sample is consistent, not proven a person surface. The share of a 3-px ring around the box on the same surface is kept for information only.

**Selection and pairing.** Depth uses the detector's captures:
- **bag:** exactly the detector run's capture times, with the left image checked pixel-identical to the detector's;
- **live:** the same fixed `sensor-time-bins/v1` policy, 0.5 s, on the left stamps.

Left and right pair only on identical stamps. The live subscriber reads only the CDR header stamp of each serialized message and decodes just the selected pairs.

## Controlled checks

`bash scripts/check` at the final commit. These are controlled checks with exact synthetic inputs, not simulator evidence.

- `packages/depth/tests/test_depth_geometry.py`, analytic cases with exact expected points:
  - `Z = fx·B/d` over 1–160 m; zero, negative, NaN and infinite disparities are refused;
  - projection and back-projection reconstruct five points exactly;
  - the principal-point convention;
  - quaternion rotation and transforms;
  - the calibrated optical axis is forward and 45° down from `(0.19, 0.125, −0.045)` m in the body;
  - **rooftop:** a person surface on a 4 m roof seen from a 12 m hover is recovered at 4 m through disparity, extrinsics and pose, while the same pixel's ray would meet the water plane more than 3 m further on;
  - five kinds of non-rectified calibration are refused.
- `test_depth_sampling.py`, the rule on exact disparity maps:
  - a person in front of background resolves to the exact point;
  - the selected disparity is the selected pixel's own on a sloping surface;
  - all-invalid gives `no_valid_disparity`; mostly invalid gives `insufficient_valid_disparity`;
  - half person and half background in the core gives `ambiguous_surfaces`;
  - background seen through the core of a nearer person gives `nearer_surface_in_region` (**background contamination**);
  - a nearer occluder over the top of the person gives `nearer_surface_in_region` (**partial occlusion**);
  - a head 0.2 m nearer than the torso is one surface;
  - far gives `out_of_range`; outside or tiny gives `region_too_small`; the left border band gives `no_valid_disparity`;
  - two people in one row at different depths keep their own depths (**not flattened**).
- `test_depth_pipeline.py`:
  - the **real OpenCV matcher** recovers a synthetic textured pair with exact 4 px and 8 px shifts within 0.1 px, and the rule resolves the person to 10 m ± 0.15 m;
  - the raw disparity round-trips losslessly;
  - run folders keep checksummed pairs and disparity; a missing right image is a failed capture; its regions become `missing_stereo_pair` (**missing evidence**);
  - a different left image, another configuration or an existing run is refused;
  - the region evidence builds a valid `Observation` unchanged;
  - the committed configuration selects the same captures as the detector;
  - the CDR stamp reader and the live left/right pairing (selection, right-first, missing right, drain).
- `experiments/evaluation/tests/test_depth_score.py`: world parsing (people excluded), the camera pose, exact ray-cast depths, envelope intervals, point scoring and background capture, envelope matching, and the sealed-layout refusal.
- `simulation/tests/test_flood_scene.py` checks that `packages/depth/src` and `config/depth` never reference the answer key. `test_resources.py` covers the `stereo-depth` component.

## Evaluator (offline, evaluator-only)

`depth_score.py` reads things the procedure never reads:
- the rendered world SDF, whose hash must match the frame set's `capture.json`;
- the frame set's commanded fixed poses: model origin, level body, `base_link` 0.24 m above the origin, then the calibrated extrinsics;
- the answer key.

**Analytic surfaces.** It ray-casts the world's own primitives: walls and roof slabs, windows and doors, water boxes, pad, awnings, tree trunks and canopies, ground plane. That gives the exact depth of every pixel with no person in front. The pose chain is confirmed by those residuals: median disparity errors are 0.2–0.3 px across all 16 groups.

**Person envelopes.** People are rigged meshes, so the evaluator bounds each person with a vertical cylinder:
- from the support point up to the asset height + 0.1 m;
- radius 0.40 m standing and 0.75 m sitting;
- `Male visitor` only: centred 1.05 m to the side of its model origin, where its mesh actually stands.

That offset and the envelopes were checked against the **116 owner-checked reference boxes** of #87: every box is matched to an envelope, with at least 84 % of each box inside the projected envelope box (median 100 %). Without the offset, 16 `Male visitor` boxes matched only partly (23 % inside at worst, 56 % median) and 16 more owner boxes matched no envelope at all.

**Matching regions to people.** A detector region belongs to the person whose projected envelope box covers at least half of it. The rest are false-positive regions.

## Tuning (development evidence only)

**Matcher** (`sgbm-pilot-v1`). The tuning used:
- the 32 owner-checked reference frames (116 people), whose stored pairs were re-matched in memory under alternatives;
- the analytic-surface accuracy.

| SGBM variant | People resolved | Background capture | Lower-bound error p50 / p90 | Surface \|Δd\| p50 / p90 |
|---|---|---|---|---|
| OpenCV-style P1/P2 = 200/800 | 102/116 | 16 | 0.81 / 2.68 m | 0.243 / 0.850 px |
| **P1/P2 = 50/200 (chosen)** | 101/116 | 15 | **0.54 / 2.17 m** | **0.224 / 0.688 px** |
| P1/P2 = 25/100 | 101/116 | 11 | 0.34 / 1.79 m | 0.222 / 0.715 px |
| blockSize 3 | 95/116 | 16 | 0.85 / 2.62 m | 0.241 / 0.863 px |
| blockSize 7 | 103/116 | 17 | 0.88 / 3.62 m | 0.243 / 0.843 px |
| mode HH | 103/116 | 14 | 0.75 / 2.62 m | 0.276 / 1.091 px |

Uniqueness 5/15, no speckle filter and no left-right check changed nothing on these boxes. P1/P2 = 50/200 improved the person and surface errors together; 25/100 was not clearly better with about 29 distinct people, so the less extreme value was kept. These rows predate the far limit (it was then 1 px).

**Sampling.** One parameter at a time on the stored disparity, with all others at their configured values (`score.md`, *Sampling sweep*):
- core size, surface depth window, mode share and valid share hardly change coverage or error;
- the noise floor and the nearer-share limit trade coverage for little error change;
- the a-priori values were kept.

**Far limit.** The one parameter that clearly matters. On the 940 resolved person regions before the limit:
- **beyond 35 m**, a third (14 of 43) were captured by the background behind the person;
- there, one 1/16 px disparity step is about 1 m.

| Far limit | Owner boxes resolved | Background capture (owner boxes) |
|---|---|---|
| 1.0 px (80 m) | 101/116 | 15 |
| 2.25 px (35.6 m) | 92/116 | 7 |
| **2.3 px (34.8 m, chosen)** | **89/116** | **5** |
| 2.5 px (32 m) | 83/116 | 5 |
| 3.0 px (26.7 m) | 69/116 | 5 |

**Error tolerance by range.** These are the measured tolerances the frozen rule implies. From the 892 resolved detector person regions whose ray meets the envelope, lower-bound error:

| Estimated depth | Resolved | Lower-bound error p50 / p90 / max | Background capture |
|---|---|---|---|
| < 15 m | 233 | 0.00 / 0.08 / 0.38 m | 0 |
| 15–25 m | 395 | 0.19 / 1.06 / 2.04 m | 9 |
| 25–34.8 m | 264 | 1.63 / 2.97 / 3.71 m | 4 |

Until the owner freezes the policy, use these as the depth-dependent tolerances: about 0.1 m below 15 m, 1 m to 25 m, 3 m to the 34.8 m limit (p90).

## Results on the development frame sets

**Runs.** `argus-depth bag` on all 16 condition groups (`data/runs/dpt01-<group>`, commit `2575aeb`, clean tree):
- 388 captures, all processed;
- the detector's v2 candidate regions judged on them;
- scored into `data/depth/score-sgbm-pilot-v1/score.{md,json}`.

**Matcher on analytic surfaces** (every 4th pixel with exact depth, all captures):

| | Range over the 16 groups |
|---|---|
| Valid matches | 59–70 % of known pixels |
| \|Δd\| median / p90 | 0.20–0.30 px / 0.56–1.86 px |
| Relative depth error median / p90 | 3.8–5.8 % / 15.5–28.2 % |

`overcast` is worst, especially at the lower height; 18 m/16 m views are better in pixels but worse in metres.

**Detector candidate regions** (v2 threshold 0.10):

| | Value |
|---|---|
| Person regions resolved | **897 / 1138 (79 %)** |
| Unresolved: `out_of_range` | 120 |
| Unresolved: `no_valid_disparity` / `insufficient_valid_disparity` | 58 / 17, all in the left 48-px band the matcher cannot search |
| Unresolved: `nearer_surface_in_region` | 44 |
| Unresolved: `ambiguous_surfaces` | 2 |
| Selected pixel's ray meets the person envelope | 892 / 897 (the other 5 are one standing person at 20.6 m) |
| **Background capture** | **13 / 897 (1.4 %)** |
| Lower-bound error p50 / p90 | 0.13 / 2.16 m |
| Upper-bound error p50 / p90 | 1.19 / 3.13 m |
| Estimate inside the envelope interval | 413 / 892 |
| Height above the support point | p50 0.71 m, range −0.6 to +2.2 m (people are 0.8–1.8 m tall; 63 estimates fall up to 0.6 m below the roof top, 14 up to 0.4 m above a standing head) |
| Height above the 0.6 m water | p50 4.2 m, minimum 1.9 m; **0 estimates within 0.5 m of the water plane** |
| Horizontal offset to the actor support point (separate reference) | p50 0.93 m, p90 2.50 m |
| False-positive regions given depth | 180 / 312. Depth does not judge whether a region is a person. |

**Owner-checked reference boxes** (the same frozen rule on the same stored disparity, without detector misses):
- 89 / 116 resolved. Unresolved: `out_of_range` 13, `no_valid_disparity` 4, `insufficient_valid_disparity` 4, `nearer_surface_in_region` 3.
- Background capture 5 / 89.
- Lower-bound error p50 / p90 0.32 / 1.84 m.
- Height above support p50 / p90 0.78 / 1.35 m.
- None near the water plane.

**Rooftops are not flattened.** Every person is on a roof 3–7 m up. Every resolved estimate lies within 0.6 m of its person's vertical extent (support plane to head), and none is within 1.9 m of the water level. The procedure has no plane to flatten onto.

**Failures were inspected.**
- `no_valid_disparity` and `insufficient_valid_disparity` are all boxes at x < 48 px: the matcher's search band. A larger search range would move it, not remove it.
- `out_of_range` is the far half of the 16/18 m views.
- `nearer_surface_in_region` is mostly larger boxes whose edges hold a nearer roof edge or wall.
- Background capture concentrates at 15–35 m, where the person and the roof behind them differ by under a pixel of disparity.

Every unresolved region keeps its candidate pixel, disparity and statistics in `depth.jsonl`; the stereo pair and raw disparity of every capture are in the run.

**Offline cost** (no simulator running; not the required live measurement):
- matcher 23–24 ms median, p95 ≤ 32 ms, max 40 ms per 640 × 480 pair, single thread;
- writing the pair and the compressed disparity: 17–21 ms median, up to 39 ms;
- process RSS ≤ 154 MB;
- the region pass: about 0.1 s for a run's 100–140 regions;
- at 2 selected pairs per simulated second this is about 5 % of one core for matching, before ROS deserialization;
- storage: 61 MB for all 16 groups.

## Acceptance

| Acceptance (issue and grill) | Status | Evidence |
|---|---|---|
| Known analytical camera/depth fixtures reconstruct expected 3D points | **Met** | `test_depth_geometry.py`, exact points; synthetic SGBM pair to 0.1 px |
| Rooftop observations are not flattened onto a single water/ground plane | **Met** | Analytic rooftop test; 0 of 897 development estimates near the water plane, heights kept |
| Invalid disparity, background contamination and missing depth give explicit unresolved results | **Met** | Seven closed reasons, tested; on development frames 241 unresolved person regions, each with its reason and kept inputs |
| The target reference and horizontal revisit representation are documented before evaluation | **Met** | *The reference*; `docs/spatial-memory.md` |
| Select a physical reference and matching depth-selection/scoring rule on development evidence; freeze before held-out evaluation | **Met; frozen by the owner on 2026-12-06** | `sgbm-pilot-v1` (`sha256:475e6734…`) and `supported-core-mode/v1`, with the evaluator's matching envelope reference, selected on development evidence. No held-out scene was touched. |
| Projection and quality rules identical for both pipelines; native pose covariance diagnostic only | **Met for this stage** | The procedure has no pipeline or pose input, so both pipelines get identical image-local evidence. Mission-frame use of covariance is #92's. |
| Measure CPU/resource cost with cameras and detector active | **Met; receive-rate finding accepted by the owner** | *Live cost*: stereo-depth 12.2 % of one core, 130 MB, RTF mean 1.005, flight passed. 16 % of selected pairs had no right image, because the Python subscribers receive about 16–17 Hz of 20 Hz. |

## Live cost with cameras and detector active (`dpt01-live-1`)

Recorded 2026-12-06 at `b812417` (clean tree) on the owner's laptop: WSL2, 8 CPUs, 7.8 GiB RAM, RTX 3050 Laptop (4 GB). The arrangement was the same as #87's coexistence run:
- the `x500_stereo` rig flying `happy` in `argus_flood`;
- a loopback-only network namespace (*Network* in `docs/development.md`);
- `FASTDDS_BUILTIN_TRANSPORTS=SHM`;
- `argus-detect live --device cuda` and `argus-depth live`, both launched at mission approval for 100 s. The detector's first selected capture came 13.2 simulated seconds after depth's (31.05 s against 17.85 s), presumably because it loads its model first, so the two runs overlap on 174 of the detector's 200 captures.

Run from the repository root at this branch, after `uv sync --frozen --all-packages --extra model`, with `D` the main checkout's `data/runs`:

```bash
# terminal 1: the stack (the resource sampler runs with it)
ARGUS_HOLD_AFTER_S=30 ARGUS_RUN_DIR=$D/dpt01-live-1 ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood \
  bash simulation/scripts/sitl_executor.sh happy
# terminals 2 and 3, from the ' approved' line in $D/dpt01-live-1/sitl_executor.log
.venv/bin/argus-detect live --device cuda --duration-s 100 --out $D/det01-live-dpt01-1 \
  --condition world=argus_flood --condition scenario=happy
.venv/bin/argus-depth live --duration-s 100 --out $D/dpt01-live-1-stereo
# afterwards
.venv/bin/argus-depth regions --run $D/dpt01-live-1-stereo --detections $D/det01-live-dpt01-1
```

**The flight passed.** Every check of the `happy` scenario held:
- one execution, completed;
- landed and disarmed 0.79 m from home;
- speed within cruise + 0.5 m/s;
- the UAV released.

**Resource cost** (`resources-summary.md`, 124 samples over 123 s, 8 CPUs; CPU in % of one core):

| Component | CPU mean | CPU p95 | CPU max | RSS max |
|---|---|---|---|---|
| **stereo-depth** | **12.2** | **15** | 50 | **130 MiB** |
| person-detector | 27.2 | 83 | 96 | 1657 MiB |
| gz-server | 70.8 | 77 | 105 | 689 MiB |
| stereo-bridge | 15.0 | 19 | 39 | 89 MiB |
| clock-bridge | 12.9 | 15 | 20 | 80 MiB |
| px4 | 35.2 | 38 | 47 | 21 MiB |
| executor | 21.6 | 25 | 47 | 91 MiB |
| bag-recorder | 6.6 | 8 | 15 | 82 MiB |
| backend | 3.7 | 5 | 44 | 118 MiB |

- System CPU: mean 28.1 %, p95 38.0 % of capacity. Minimum memory available: 3798 MiB. Swap: 1 MiB.
- GPU (the detector): load mean 22 %, max 100 %; memory max 685 of 4096 MiB.
- #87's run without depth had system CPU mean 27.7 %, p95 36.3 %. Depth adds about one-eighth of a core.

**Real-time factor.** Mean 1.005, p5 0.997. There was one 1 s sample at 0.459, at 20:27:41, during the 30 s hold after landing while both subscribers were still running. Every other sample was at or above 0.997. The flight was not affected. One sample gives no cause; #87's run without depth had a minimum of 0.989.

**Depth subscriber** (`dpt01-live-1-stereo/summary.json`):

| | Value |
|---|---|
| Selected captures | 201 over 99.6 simulated s: **2.01 per simulated second** |
| Processed | 169 |
| Skipped: missing right image | **32 (16 %)** |
| Skipped: matcher busy (`queue_full`) | 0 |
| Missed 0.5 s bins | 0 |
| Matcher time p50 / p95 / max | 25.0 / 30.7 / 39.3 ms (offline: 23–24 ms p50) |
| Writing pair and disparity p50 / p95 / max | 21.2 / 24.6 / 45.8 ms |
| Latency from receipt to written p50 / p95 / max | 55.3 / 65.4 / 104.4 ms |
| Process CPU / RSS | 12.2 % of one core / 129.7 MB |

**Finding: the Python subscribers do not receive every frame.** The rig publishes both cameras at 20 Hz (M2-CAM01: 20.00 / 20.00 Hz in the bag), about 1990 frames each over this window. The depth subscriber received:
- 1617 left frames (about 16.2 Hz);
- 1714 right frames (about 17.2 Hz).

The detector, subscribed to the left stream alone, received 1615 (16.2 Hz). In #87's run without depth it received 14.4 Hz.

The 0.5 s selection tolerates this: neither process missed a bin. Depth also needs the right frame with the identical stamp, so a frame lost on either side loses the pair. The 32 missing pairs are spread across the flight, not bunched at start or end. No pair was lost to matcher load. This is the receive limit #86 reported (M2-CAM01: "Python consumers cannot keep up with two raw 640 × 480 streams"), not a matcher cost. It was not tuned around.

The two processes lose different frames, yet the shared policy still chose the **same captures**: across the 174 detector captures both runs covered, every one was also depth's selection. All 31 `missing_stereo_pair` regions below fall on captures whose right image did not arrive; none comes from the two processes choosing different frames.

Possible responses (the owner chose the first, for now):
- accept about 16 % missing pairs, recorded as `missing_stereo_pair`;
- a C++ receiver;
- pair from the recorded stereo bag;
- select a left frame only when its right partner has arrived. This keeps 2 per second but changes the fixed selection policy shared with the detector.

**Regions** (`argus-depth regions`, 0.4 s for the run):
- 98 detector candidate regions, in 47 of 200 images; 33 resolved;
- unresolved: `missing_stereo_pair` 31, `nearer_surface_in_region` 15, `insufficient_valid_disparity` 11, `ambiguous_surfaces` 4, `no_valid_disparity` 4;
- resolved depth p50 4.8 m, max 16.0 m;
- excluding the missing pairs, 33 of 67 regions resolved.

The happy flight is a 5 m lawnmower whose candidates include many non-person regions. `argus_flood`'s people have no envelope reference, so this quality is not scored. It shows only that the live path produces region records end to end.

**Raw data deleted** after these numbers were taken (owner rule, 2026-12-06):
- the run's MCAP bag;
- PX4 logs;
- the stored stereo pairs and disparity maps;
- the detector's frames.

The JSON and log results stay in `data/runs/dpt01-live-1*` and `data/runs/det01-live-dpt01-1`.

## Limits and open points

- **Synthetic rendering only**, and only two development layouts with about 29 distinct people seen from 8 viewpoints. The by-range tolerances are development indications, not study results.
- **The person reference is bounded, not exact.** Rigged meshes were not ray-cast. The envelope makes the lower bound optimistic and the upper bound pessimistic. An isolated depth render of each asset would tighten it; that needs Gazebo and a separate decision.
- **Beyond 34.8 m** (the far half of the 16/18 m views), people stay unresolved. Flying lower, a longer baseline, higher resolution or learned stereo would each be a separate scope (grill record).
- **The left 48-px band** has no disparity by construction of a left-reference matcher.
- **Live pairing loses about 16 % of pairs** to the Python subscribers' receive rate (*Live cost*). One flight only; accepted by the owner for now, to revisit if #92 needs the coverage.
- **Depth does not decide person-ness.** False-positive regions get depth too; `surface_attribution` stays `unverified`.
- **The observation contract is unchanged.** `DepthEvidence` carries the method version, disparity, depth and valid fraction. The selected pixel and the camera-frame point live in the depth region record, because the M2 observation contract is final (#84). Whether `Observation` should carry them is for #92.
- **Frozen** by the owner on 2026-12-06: `sgbm-pilot-v1` and `supported-core-mode/v1` may not be retuned on held-out results; a change is a new config id.

## Commands

```bash
source /opt/ros/jazzy/setup.bash
for d in data/detection/frames/*/; do g=$(basename $d)
  uv run --frozen argus-depth bag --bag $d/bag --detections data/runs/det01v2-$g --out data/runs/dpt01-$g
done
uv run --frozen python experiments/evaluation/depth_score.py --out data/depth/score-sgbm-pilot-v1 \
  --labels data/detection/reference/labels.jsonl --sweep data/runs/dpt01-flood-dev-*/
uv run --frozen argus-depth sample --run data/runs/dpt01-<group> --capture-time-ns <t> --box X Y W H
```
