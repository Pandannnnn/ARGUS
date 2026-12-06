# Detector configurations

Each file is one versioned person-detector configuration for `argus-detect` (M2-DET01, #87). It holds:
- the pinned checkpoint: repository, revision, license and SHA-256 of every file;
- the runtime device and precision;
- the input image;
- the preprocessing and post-processing steps;
- the thresholds;
- the sensor-time selection period;
- the live queue policy.

Every run records the file's canonical hash. The preprocessing section's hash goes into each `Detection.preprocessing_sha256`.

`rtdetr-r18vd-pilot-v1.json` is the first development pilot. Its thresholds favour recall, as the #87 grill asked:
- every region scoring 0.05 or more is retained;
- regions scoring 0.25 or more are candidates.

Thresholds can therefore be re-chosen offline from the same runs. These values were a provisional start, not a measured choice.

`rtdetr-r18vd-pilot-v2.json` is the current default. It changes only the candidate threshold, to **0.10**, which the owner chose on 2026-12-06 from the reference-set sweep. The sweep used 32 owner-checked frames from the development scenes, with 116 people, at IoU ≥ 0.5:

| Candidate threshold | People found | False positives (32 frames) |
|---|---|---|
| 0.05 | 91 (78 %) | 259 |
| **0.10** | **60 (52 %)** | **62** |
| 0.25 (v1) | 19 (16 %) | 3 |

Most misses are people under 20 px tall. See [the M2-DET01 evidence](../../docs/evidence/m2-det01.md).

Rules:
- Never edit a configuration that has been used for a run. Copy it under a new `config_id` and replay earlier runs' images with `argus-detect replay --config <new file>`.
- Tune only on development scenes.
- Freeze one common configuration before formal SLAM comparisons.

The weights stay outside Git, by default in `~/argus-deps/models/PekingU--rtdetr_r18vd/<revision>/`. `argus-detect verify` checks them against the pins.
