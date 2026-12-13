---
status: accepted
---

# Build early localization replay before full-system experiment qualification

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Owner-approved on 2026-11-25 through [Q2–Q3, Q7 and Q10–Q15](../decisions/slam-plan-revision.md). This supersedes the late-only replay sequencing in ADR 0015 and supplements ADRs 0019, 0022 and 0023; their frozen-policy, evidence and mission-authority invariants remain.

Move raw stereo/IMU recording/replay and an isolated RQ1 pilot scorer into M2. They must not depend on person detection, depth, memory, VLM training/qualification, UI completion, full fleet or the final protocol. M3 adds shared image-local detector/depth/VLM caches and the same memory worker/association procedure for RQ2. M5 still freezes the full protocol, qualifies complete scoring/profiles and executes repeated formal replay and interactive trials.

Interactive trials contain initial survey and memory-dependent revisits. Keep stationary people/daylight flood scenes with paired bounded texture/visibility/static-occlusion challenges. Standardize operator approval/intervention rules, retain actual delays/model responses and blind the selected method where practical. Different later images and decisions are closed-loop outcomes, not identical replay inputs.

One shared workstation models fleet compute. The 6–8 GB target is provisional, not a fit claim. Inventory CPU/RAM/GPU/rendering and freeze actual hardware, thread allocations, queues, precision and scheduling before formal comparisons. Hardware changes create new profile versions and matching trial blocks. Cached replay excludes live perception costs; measure full coexistence under actual inference separately.

Retain required VLM integration and reproducible fine-tuning/evaluation, with a qualified pretrained artifact allowed to win. Select physical person references, thresholds, repetitions, failure policy and statistical analysis using separate development pilots before formal evaluation. Record causal and final accuracy, coverage/failures, simulation and wall timing separately. Ground truth is evaluator-only, and neither this record nor publication starts runtime work.

## Amended (2026-12-05 to 2026-12-10, #89 and #100)

Owner decisions recorded here on 2026-12-11 by #170 (ADR reconciliation). Raw replay and the isolated RQ1 scorer above stand.

- **Raw recordings are working data; their evidence is kept.**
  - Recordings go to disk with lossless zstd chunk compression; RAM capture was removed after it exhausted WSL's memory. Recording is refused if the drive would keep less than 5 GB free.
  - Once a recording is verified, replayed twice through the controlled consumer and compared, its bag may be pruned. The manifest with every message's hash, the index, the attempt and replay results and a `pruned.json` stay. A pruned archive is refused for replay ([decision on #89](https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7439744445), [evidence](../evidence/m5-rep01.md)).
  - The owner's rule of 2026-12-06 extends this to runs: raw bags, PX4 logs and stored frames are deleted once their numbers are recorded and no open work needs them ([M2-DPT01](../evidence/m2-dpt01.md), [MIS-PAT01](../evidence/mis-pat01.md)). Recordings that open work needs are kept: #100's four sealed recordings stay, and the older ones without a true path were deleted once they were accepted ([grill on #100](https://github.com/Pandannnnn/ARGUS/issues/100#issuecomment-7583631373), decision 8).
  - Tradeoff: on the reference laptop's disk, an identical re-replay needs a kept recording; a pruned one can only be recorded again.
- **Evaluator truth for RQ1 is a sealed sidecar.** New recordings may carry the simulator's true path as an evaluator-only sidecar under `data/evaluation/truth/<recording>/`, never inside the replay archive; the archive's manifest stores only its hash. Only the RQ1 scorer reads it, and tests fail if SLAM, replay or runtime code references it. PX4's own estimate is compared too, labelled a reference, not truth ([grill on #100](https://github.com/Pandannnnn/ARGUS/issues/100#issuecomment-7583631373), decision 1; [evidence](../evidence/m2-evl01.md)).
