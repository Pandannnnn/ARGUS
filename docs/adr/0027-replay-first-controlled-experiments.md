---
status: accepted
---

# Build early localization replay before full-system experiment qualification

Owner-approved on 2026-11-25 through [Q2–Q3, Q7 and Q10–Q15](../decisions/slam-plan-revision.md). This supersedes the late-only replay sequencing in ADR 0015 and supplements ADRs 0019, 0022 and 0023; their frozen-policy, evidence and mission-authority invariants remain.

Move raw stereo/IMU recording/replay and an isolated RQ1 pilot scorer into M2. They must not depend on person detection, depth, memory, VLM training/qualification, UI completion, full fleet or the final protocol. M3 adds shared image-local detector/depth/VLM caches and the same memory worker/association procedure for RQ2. M5 still freezes the full protocol, qualifies complete scoring/profiles and executes repeated formal replay and interactive trials.

Interactive trials contain initial survey and memory-dependent revisits. Keep stationary people/daylight flood scenes with paired bounded texture/visibility/static-occlusion challenges. Standardize operator approval/intervention rules, retain actual delays/model responses and blind the selected method where practical. Different later images and decisions are closed-loop outcomes, not identical replay inputs.

One shared workstation models fleet compute. The 6–8 GB target is provisional, not a fit claim. Inventory CPU/RAM/GPU/rendering and freeze actual hardware, thread allocations, queues, precision and scheduling before formal comparisons. Hardware changes create new profile versions and matching trial blocks. Cached replay excludes live perception costs; measure full coexistence under actual inference separately.

Retain required VLM integration and reproducible fine-tuning/evaluation, with a qualified pretrained artifact allowed to win. Select physical person references, thresholds, repetitions, failure policy and statistical analysis using separate development pilots before formal evaluation. Record causal and final accuracy, coverage/failures, simulation and wall timing separately. Ground truth is evaluator-only, and neither this record nor publication starts runtime work.
