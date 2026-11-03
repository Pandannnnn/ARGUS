# VLM revision interview

Owner-approved on 2026-11-03. These decisions amend the original interview; neither its historical record nor its original approval is rewritten.

- **Q1:** Simulation-only onboard software now; physical edge hardware later.
- **Q2:** Detector candidates, VLM scene descriptions and geometric projection have separate responsibilities.
- **Q3:** VLM training is required later; pretrained models can be used initially.
- **Q4:** OpenClaw stays on the ground; UAVs collect, describe and buffer locally.
- **Q5:** Fine-tune an existing VLM now; training from scratch remains a future possibility.
- **Q6:** Train grounded descriptions of visible support surfaces, landmarks, conditions and uncertainty.
- **Q7:** Separate training compute is allowed; actual machine and expense remain unselected.
- **Q8:** Run bounded asynchronous VLM requests; do not block SLAM, flight or recording.
- **Q9:** Start from existing public datasets rather than requiring a synthetic-only training set.
- **Q10:** Use structured descriptions, landmarks, conditions and uncertainty; retain raw responses.
- **Q11:** Store/sync observations before VLM completion; retain pending/completed/failed/skipped states.
- **Q12:** Pose corrections revise coordinates, not the source image or its recorded VLM description.
- **Q13:** Supplement suitable existing datasets with bounded human-reviewed task annotations.
- **Q14:** Provide one candidate crop and wider context from the same capture per request.
- **Q15:** Describe first usable sightings, reinspections and periodic updates with frozen bounded scheduling.
- **Q16:** Fine-tuning/evaluation is required; admit the best qualified pretrained or fine-tuned artifact.
- **Q17:** Reuse saved detector/VLM outputs across controlled SLAM replays; infer live in interactive trials.
- **Q18:** Allow one local loaded model with isolated per-UAV queues; report shared-resource contention.
- **Q19:** M1 unchanged; pretrained VLM in M2; tuning/qualification in M3; scaling/recovery in M4; study in M5.
- **Q20:** Begin bounded admission with SmolVLM2-500M; smaller SmolVLM-256M is an alternative, not an assured fit.
- **Q21:** Keep association and coordinate revision geometric; semantic conflicts cannot independently merge identities.
- **Q22:** Require actual M2 outputs, reproducible M3 training/qualification, M4 recovery/resource evidence and frozen M5 trials.

The altitude-calibration discussion was parked. Existing flight authorization/validation remains in effect. The owner approved the concrete revised proposal and then requested the DAGDAG-style grill-first workflow. That approval authorizes planning/documentation changes only. See [the complete approved revision](vlm-plan-revision.md).

Owner clarification during publication: initially compare two SLAM pipelines; the count is not a permanent upper limit. Additional pipelines remain future scoped work under the same admission gates.

After approving and publishing this plan, the owner requested only M1 issues for now and agreed to defer M2–M5 rather than delete them. Later contracts remain preserved, closed as not planned rather than completed. This changes active scheduling, not the recorded long-term design.

Final scheduling correction: the owner subsequently requested permanent deletion of M2–M5 GitHub issues because the closed backlog was unwanted. Those records are deleted, not completed; later task specifications remain local and require explicit authorization for republication. M1 remains the only active published implementation scope.
