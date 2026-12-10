# M2-DPT02 evidence: stereo matcher v2 (left-border padding and the search-ceiling guard)

Issue: [#147](https://github.com/Pandannnnn/ARGUS/issues/147). The owner approved the contract and its implementation on 2026-12-10 ([grill comment](https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7583630630)). It follows the depth-gap investigation of `obs02-live-1` (#92, `data/investigations/depth-gap/findings.md`).

**Status:** implemented and validated offline, 2026-12-10. Development scenes and recordings only; the sealed `flood-eval-a` was never rendered or read. #88's `sgbm-pilot-v1`, its rule `supported-core-mode/v1` and [its evidence](m2-dpt01.md) are unchanged.

**Owner decisions (2026-12-10, [issue comment](https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7585284049)):**
- the 7 agreement exceptions are accepted as explained;
- the ceiling guard stays at ≥ 47 px;
- the rule id `supported-core-mode/v2` is confirmed.

**Result in short:**
- v2 resolves **1175 regions against v1's 1133**, and at least as many in every data set.
- **1114 of the 1121** regions resolved by both agree within 1 % or 5 cm. All 7 exceptions are on the two recordings and are explained below; the owner accepted them.
- All **12 regions only v1 resolves** are explained: 7 are v1 depths stuck at the 47 px ceiling (1.70 m), 1 sees a second surface in its newly matched band, and 4 are image-wide non-person boxes on a low-texture roof.
- Cost: **+2.0 ms per pair** (median 22.6 → 24.6 ms).

## What changed

| Part | Change |
|---|---|
| `config/depth/sgbm-pilot-v2.json` | `sgbm-pilot-v1` plus `sgbm.left_padding_px: 48`, `sampling.rule: supported-core-mode/v2` and `sampling.ceiling_disparity_px: 47`. `sha256:2532dbd8780e2c6b6d293b3e6125e1ddf9c5cf3c1f5f00e0feb8c0d6d9e565ca`. |
| `argus_depth/disparity.py` | With `left_padding_px`, both grayscale images get that many zero columns on the left before SGBM; the result is cropped back to 640 × 480. |
| `argus_depth/sampling.py`, `records.py` | `supported-core-mode/v2` = v1 plus one range check: a supported sample at or above `ceiling_disparity_px` is unresolved with the new reason `too_near` (no depth, no point; its pixel and disparity are kept). |
| `argus_depth/config.py` | The two new fields are optional and are left out of the canonical JSON when absent, so `sgbm-pilot-v1` keeps its pinned hash `sha256:475e6734…`. A v2 rule needs a ceiling and a v1 rule refuses one. The ceiling may not exceed the search's largest disparity (`min_disparity + num_disparities − 1` = 47). |
| `argus_depth/cli.py` | The default `--config` is `sgbm-pilot-v2`. `--config config/depth/sgbm-pilot-v1.json` reproduces #88's runs. |

`method_version` becomes `supported-core-mode/v2/sgbm-pilot-v2`. The observation contract is unchanged. Spatial Memory (#92) passes the depth reason through as a string, so `too_near` needs no change there.

**Why a new rule id:** the guard adds a step to the frozen `supported-core-mode/v1`. Under the frozen rule's own terms, that change needs a new version. The owner confirmed the id.

## Controlled checks

`bash scripts/check` at the final commit. These are synthetic checks, not simulator evidence.
- `test_depth_pipeline.py`:
  - **v1 stays pinned:** its hash and method version are unchanged.
  - **v2 is the CLI default, and it differs from v1 only in the padding, the rule id and the ceiling.**
  - **The real OpenCV matcher on a synthetic pair with a person at x = 12–32 px:**
    - v1 leaves columns 8–46 all invalid;
    - v2 matches them at the true 4 px, with more than 90 % valid;
    - away from the band the two maps agree;
    - the person resolves to 10 m ± 0.15 m under v2 and stays unresolved under v1.
  - **Configurations that are refused:**
    - a padding of 0;
    - a v1 rule with a ceiling;
    - a v2 rule without one;
    - a ceiling of 48 px (beyond the search);
    - a ceiling below the far limit.
- `test_depth_sampling.py`:
  - v2 gives `too_near` at 47.0 and 47.5 px, keeps the candidate's pixel and disparity, and resolves 46.5 px;
  - v1 still resolves 47 px to `fx·B/47` (1.70 m).

## Runs

`argus-depth bag` under both configurations, at commit `e1c9e0c`. The runs record `dirty: true`, because only `docs/development.md` was edited at the time; the code was identical to `e1c9e0c`. Each pair of runs judged the detector's candidate regions:
- **#88's 16 development frame sets:** `data/detection/frames/<set>/bag` with `det01v2-<set>`, written to `data/runs/dpt02-{v1,v2}-<set>`;
- **the recorded `slm01-perim-1` flight:** `data/replay/slm01-perim-1/bag` with `obs02-det-perim-1`, written to `dpt02-{v1,v2}-perim`;
- **the recorded `rep05-dev-1` flight:** `data/replay/rep05-dev-1/bag` with `obs02-det-rep05-1`, written to `dpt02-{v1,v2}-rep05`.

**Consistency checks:**
- The v1 re-runs reproduce #88's frame-set score exactly (`data/depth/score-dpt02-v1/score.md` against `score-sgbm-pilot-v1/score.md`, apart from the sweep, which was not re-run).
- On the two recordings, the v1 and v2 counts match the investigation's in-memory experiment (perim 20 → 26; rep05 36 → 43 before the guard).

The region-by-region comparison is in `data/runs/dpt02-compare/compare.json`. "Left band" means a region whose sampling core starts left of column 47.

| Set | Regions | v1 resolved | v2 resolved | Both | Agree | v1 only | v2 only (in left band) | Matcher p50 v1 / v2 ms |
|---|---|---|---|---|---|---|---|---|
| perim (`slm01-perim-1`) | 77 | 20 | 26 | 16 | 14 | 4 | 10 (10) | 22.5 / 23.3 |
| rep05 (`rep05-dev-1`) | 107 | 36 | 37 | 28 | 23 | 8 | 9 (7) | 22.9 / 25.5 |
| flood-dev-a-baseline-h12 | 122 | 103 | 103 | 103 | 103 | 0 | 0 | 21.4 / 23.2 |
| flood-dev-a-baseline-h18 | 101 | 75 | 81 | 75 | 75 | 0 | 6 (6) | 21.2 / 23.5 |
| flood-dev-a-low_texture-h12 | 130 | 108 | 112 | 108 | 108 | 0 | 4 (4) | 21.2 / 23.3 |
| flood-dev-a-low_texture-h18 | 77 | 66 | 72 | 66 | 66 | 0 | 6 (6) | 22.0 / 23.7 |
| flood-dev-a-occluded-h12 | 99 | 89 | 93 | 89 | 89 | 0 | 4 (4) | 23.4 / 24.8 |
| flood-dev-a-occluded-h18 | 85 | 71 | 71 | 71 | 71 | 0 | 0 | 23.2 / 25.1 |
| flood-dev-a-overcast-h12 | 115 | 87 | 92 | 87 | 87 | 0 | 5 (5) | 23.6 / 25.6 |
| flood-dev-a-overcast-h18 | 97 | 76 | 77 | 76 | 76 | 0 | 1 (1) | 23.2 / 25.3 |
| flood-dev-b-baseline-h10 | 79 | 59 | 63 | 59 | 59 | 0 | 4 (4) | 21.6 / 23.4 |
| flood-dev-b-baseline-h16 | 70 | 40 | 40 | 40 | 40 | 0 | 0 | 21.9 / 23.3 |
| flood-dev-b-low_texture-h10 | 80 | 60 | 60 | 60 | 60 | 0 | 0 | 21.4 / 24.0 |
| flood-dev-b-low_texture-h16 | 39 | 29 | 29 | 29 | 29 | 0 | 0 | 21.7 / 23.8 |
| flood-dev-b-occluded-h10 | 76 | 57 | 57 | 57 | 57 | 0 | 0 | 23.0 / 24.9 |
| flood-dev-b-occluded-h16 | 52 | 23 | 23 | 23 | 23 | 0 | 0 | 22.9 / 24.8 |
| flood-dev-b-overcast-h10 | 88 | 64 | 69 | 64 | 64 | 0 | 5 (5) | 22.1 / 24.1 |
| flood-dev-b-overcast-h16 | 140 | 70 | 70 | 70 | 70 | 0 | 0 | 23.2 / 25.8 |
| **16 frame sets** | 1450 | 1077 | **1112** | 1077 | **1077** | **0** | 35 (35) | |
| **all** | 1634 | 1133 | **1175** | 1121 | **1114** | **12** | 54 (52) | 22.6 / 24.6 |

Left-band frame-set regions that v2 now matches but does not resolve become `ambiguous_surfaces` or `insufficient_valid_disparity` instead of `no_valid_disparity`. Of the 1077 frame-set regions both resolve:
- 1060 keep the identical pixel and depth;
- 10 more keep the depth with another pixel;
- 7 move by at most 0.09 m (0.85 %).

## The three validation rules

### 1. v2 resolves at least as many regions overall: met

1175 against 1133 (+42), and no data set loses. The frame sets gain 35, all in the left band. On the recordings, the investigation's rooftop family (the only people in `argus_flood`):
- **perim family:** 4 → 11 of 12;
- **rep05 family:** 15 → 9 of 27. The fall comes from the guard: 7 of v1's 15 were the wrong 1.70 m ceiling values.

### 2. Depths resolved by both agree within 1 % or 5 cm: accepted by the owner with the 7 explained exceptions

1114 of 1121 agree. The 7 exceptions are all on the recordings, and the owner accepted them as explained on 2026-12-10 ([decision](https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7585284049)).

Every frame-set region agrees (1077 of 1077). The 7 exceptions:

| Set, t | Box x, y, w, h | Class | v1 → v2 depth | Δ | Core valid v1 → v2 | Cause |
|---|---|---|---|---|---|---|
| perim 85.5 s | 17.6, 0, 69, 35 | family | 9.92 → 9.70 m | −2.3 % | 378 → 612 of 612 | core in the left band: v2 matches the other 38 % of it, so the supported sample moves |
| rep05 56.5 s | 0.3, 0, 137, 79 | family | 5.79 → 5.71 m | −1.3 % | 2198 → 2741 of 2760 | core in the left band, same cause |
| rep05 63.5 s | 0, 91, 114, 386 | non-person | 5.14 → 5.00 m | −2.7 % | 6482 → 10295 of 11001 | core in the left band, same cause |
| rep05 64.5 s | 0, 31, 180, 321 | non-person | 4.05 → 4.10 m | +1.3 % | 12328 → 13217 of 14400 | core in the left band, same cause |
| rep05 85.5 s | 10, 0, 153, 155 | non-person | 7.11 → 7.03 m | −1.1 % | 5718 → 5710 of 5928 | region reaches into the band (core starts at column 48); one 1/8 px step (11.25 → 11.375 px) |
| perim 87.0 s | 0, 134, 639, 345 | non-person | 2.85 → 3.02 m | +5.9 % | 55029 → 42362 of 55040 | image-wide box on a near, low-texture surface: the padding changes SGBM's aggregation there (below) |
| rep05 32.5 s | 0, 214, 640, 265 | non-person | 2.55 → 2.71 m | +6.1 % | 37153 → 23090 of 42240 | same as perim 87.0 s |

"Family" means the investigation's hand-classified rooftop people; "non-person" means its `scene_fp` (trees, roofs, shadows). There is no ground truth on the recordings, so which depth is nearer the truth is not known. In the first five rows, v2 judges more of the region than v1 could. The two family rows move by 0.08 m and 0.22 m.

**Why padding changes pixels outside the band.** SGBM_3WAY aggregates costs along image rows. With padding, the left-to-right path starts in the padded band, where the true match of a left pixel can lie outside the right image. On a strong texture, the image costs soon dominate. On a weak one, the path carries those costs far into the image.

The worst frame is perim 55.5 s, where the roof below fills the view (grey-level std 4.0 in columns 80–400, against 19.4 in columns 480–640):
- columns 80–400 drop from about 96 % valid under v1 to about 40 % under v2;
- with `uniquenessRatio = 0` they recover to about 81 %;
- disabling the left-right check or the speckle filter changes nothing.

So the uniqueness check rejects those pixels: the path's cost minima are less distinct. On the frame sets, flown at 10–18 m with textured scenes, this never changed a resolved region.

### 3. Every v1-only region is explained: met (12 regions)

| Set, t | Box x, y, w, h | Class | v1 | v2 | Explanation |
|---|---|---|---|---|---|
| rep05 66.0 s (4 boxes) | 1, 290, 351, 190 · 0.5, 233, 352, 247 · 0.5, 233, 353, 247 · 0, 373, 108, 107 | family | 47.0 px, 1.70 m | `too_near` | **The ceiling guard.** The search ceiling; the investigation's 128 px re-match puts these heads and roof edges at 0.9–1.6 m. |
| rep05 66.5 s (2 boxes) | 0, 149, 247, 326 · 2.1, 240, 240, 235 | family | 47.0 px, 1.70 m | `too_near` | **The ceiling guard**, as above |
| rep05 85.0 s | 0.4, 334, 244, 146 | family | 47.0 px, 1.70 m | `insufficient_valid_disparity` | **A ceiling value as well.** Its valid core share falls from 51.1 % to 49.5 %, just under the 50 % rule, which applies before the guard. |
| rep05 56.0 s | 9.9, 0, 93, 60 | family | 12.94 px, 6.18 m | `ambiguous_surfaces` | **Core in the left band.** v2 matches 1357 of 1380 core pixels instead of 923. The newly seen part holds a second surface: mode share 0.54 < 0.6, nearer share 0.26. |
| perim 55.5, 56.0, 82.5, 89.5 s | 0, 81, 487, 398 · 0, 61, 411, 417 · 1.4, 152, 517, 326 · 0, 218, 640, 261 | non-person | 29.8–32.0 px, 2.5–2.7 m | `insufficient_valid_disparity` | **Image-wide detector boxes** (411–640 px wide) on the low-texture roof 2.5–2.7 m below the UAV. The padding's path aggregation fails the uniqueness check there (core valid, for example, 47887 → 2513 of 48556). |

### The ceiling guard on the rep05 near-range regions

v1 resolved 8 rep05 family regions at 1.73 m or nearer. Seven sat exactly at 47.0 px (1.70 m):
- v2 marks 6 of them `too_near`;
- the seventh becomes `insufficient_valid_disparity`, as above.

The eighth (66.5 s, box 0, 0, 322 × 332) is at 46.19 px (1.73 m). It is below the 47 px guard and stays resolved under v2. The investigation's 128 px search found no valid match for it either. The owner kept the guard at ≥ 47 px, treating 46.19 px as inside the measurable range, so it stays a resolved depth.

## Person quality on the frame sets (evaluator, offline)

`depth_score.py` with the owner-checked labels, on the v1 and v2 runs (`data/depth/score-dpt02-{v1,v2}/score.md`):

| | v1 | v2 |
|---|---|---|
| Detector person regions resolved | 897 / 1138 | **927 / 1138** |
| Background capture | 13 | 13 |
| Lower-bound error p50 / p90 | 0.13 / 2.16 m | 0.09 / 2.04 m |
| Upper-bound error p50 / p90 | 1.19 / 3.13 m | 1.19 / 3.13 m |
| False-positive regions given depth | 180 / 312 | 185 / 312 |
| Owner-checked boxes resolved | 89 / 116 | **97 / 116** |
| Owner-checked background capture | 5 | 7 |
| Estimates near the water plane | 0 | 0 |

The changes are all new resolutions in the left band:
- **30 new detector person regions:** none is a background capture; lower-bound error p50 0.0 m, max 0.85 m;
- **8 new owner-checked boxes:** 2 are background captures, both at about 21 m (in the 15–35 m range where #88 found captures).

Every person region resolved under v1 is still resolved. The matcher's accuracy on analytic surfaces is about the same:
- `|Δd|` p90 is lower in 13 of 16 groups (for example 0.72 → 0.68 px on `flood-dev-a-baseline-h12`);
- the valid share changes by −0.06 to +0.01.

## Cost per pair

On the same 720 processed pairs (single thread, offline, no simulator running):

| | v1 | v2 |
|---|---|---|
| Matcher p50 / p95 / max | 22.6 / 24.1 / 28.5 ms | 24.6 / 26.8 / 43.1 ms |
| Pair-by-pair difference, median / mean | | **+2.0 / +2.1 ms** |

The matcher time includes the grayscale conversion and, in v2, the padding and the crop. That is about 9 % more matcher time. At #88's live selection of 2 pairs per simulated second, it is about 0.4 % of one core.

## Padding variant probed (not adopted)

The contract specifies blank columns. Edge-replicated padding was re-matched in memory on the same pairs, for information only:
- **frame sets:** 1123 resolved against v2's 1112, and 1077 of 1077 agree with v1;
- **recordings:** 67 resolved against v2's 63, 9 v1-only against 12, and 4 disagreements against 7.

It is not part of v2. It would be a separate owner decision.

## Owner decisions on the outcome

Recorded on #147 on 2026-12-10 ([comment](https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7585284049)):
1. **Agreement:** the 7 exceptions are accepted as explained.
   - 5 are left-band regions, where v1 could not match and v2 measures a slightly different pixel (1.1–2.7 %).
   - 2 are image-wide boxes on a near, low-texture roof (about 6 %).
2. **Ceiling guard:** stays at ≥ 47 px. The region at 46.19 px (1.73 m) is inside the measurable range and stays resolved.
3. **Rule id:** `supported-core-mode/v2` is confirmed.

**Remaining limit:** padding lowers the valid share on near, weakly textured surfaces. That cost 4 non-person regions on the recordings and none on the frame sets. A variant that keeps v1's map outside the band, such as replicated padding, would be a new matcher decision.

## `argus-depth bag` and PyYAML (fixed here)

**The problem.** ROS 2 Jazzy's `rosbag2_py` imports `yaml` when it loads. PyYAML reached the uv environment only through the detector's `model` extra (`huggingface-hub`, `accelerate`). A `.venv` synced without that extra (`uv sync --frozen --all-packages`) failed `argus-depth bag` with `bag needs ROS 2 …: initialization failed`; the underlying error was `No module named 'yaml'`. This also blocks #92's post-flight step. The main checkout's `.venv` had the same problem on 2026-12-10. The validation runs above used a `PYTHONPATH` entry that exposed only the system `yaml` package.

**The fix (`8c47d50`).** `packages/depth/pyproject.toml` now depends on `pyyaml>=6,<7`, and `uv.lock` was updated with `uv lock` (PyYAML 6.0.4, already in the lock).

**Proof in a freshly synced environment:**
- the worktree's `.venv` was deleted and recreated with `uv sync --frozen --all-packages` (no `model` extra; `torch` absent);
- with only `/opt/ros/jazzy/setup.bash` sourced (its own `PYTHONPATH`, no workaround), `import rosbag2_py` succeeds and `argus-depth bag --help` prints its usage;
- `argus-depth bag` on `flood-dev-b-low_texture-h16` at `8c47d50`, clean tree, wrote `data/runs/dpt02-envcheck-b-low_texture-h16`:
  - 25 captures processed, 29 of 39 regions resolved, under `sgbm-pilot-v2`;
  - every region's sample is identical to the validation run `dpt02-v2-flood-dev-b-low_texture-h16`.

## Commands

```bash
source /opt/ros/jazzy/setup.bash
for v in v1 v2; do
  uv run --frozen argus-depth bag --config config/depth/sgbm-pilot-$v.json \
    --bag data/replay/slm01-perim-1/bag --detections data/runs/obs02-det-perim-1 --out data/runs/dpt02-$v-perim
  uv run --frozen argus-depth bag --config config/depth/sgbm-pilot-$v.json \
    --bag data/replay/rep05-dev-1/bag --detections data/runs/obs02-det-rep05-1 --out data/runs/dpt02-$v-rep05
  for d in data/detection/frames/*/; do g=$(basename $d)
    uv run --frozen argus-depth bag --config config/depth/sgbm-pilot-$v.json \
      --bag $d/bag --detections data/runs/det01v2-$g --out data/runs/dpt02-$v-$g
  done
  uv run --frozen python experiments/evaluation/depth_score.py --out data/depth/score-dpt02-$v \
    --labels data/detection/reference/labels.jsonl data/runs/dpt02-$v-flood-dev-*/
done
```

**Kept and deleted:**
- **Kept:** the JSON results (`depth.jsonl`, `frames.jsonl`, summaries, `run.json`) of every `dpt02-*` run, `dpt02-compare/compare.json` and both score folders.
- **Deleted:** the stored stereo pairs and disparity maps, after these numbers were taken.
