# RRL-grounded SLAM plan revision

For the new evidence-grounded study, read [ADR 0029](../adr/0029-evidence-grounded-reconnaissance.md)
for replaced research prerequisites and retained evidence/authority invariants.
This file retains the historical design and existing runtime contract; the new
no-SLAM capture/site path is not yet implemented.


Owner-approved on 2026-11-25 after interview Q1–Q15, the complete Phase 2 proposal and the M1–M5 summary. [PLAN-SLAM01 / #78](https://github.com/Pandannnnn/ARGUS/issues/78) is the Phase 3 work contract. Approval covers documentation, planning tooling and GitHub task/milestone migration. Runtime implementation, model/dataset downloads, training, paid compute and merging require separate authorization.

The current plan is [planning/slam-revision.json](../../planning/slam-revision.json). It supersedes the scheduling and candidate commitments of `vlm-revision.json`; original plans, publication snapshots and interview records remain historical evidence. All 53 existing task IDs are retained. Three required tasks and one conditional task make 57 tasks plus six milestone indices. An ID's original milestone prefix is historical; its explicit `milestone` field determines current placement.

## Research contract

How do different SLAM methods affect spatial-memory accuracy and reconnaissance performance in ARGUS when the agentic components and memory-revision procedure are kept unchanged? The treatment is the complete configured SLAM pipeline, not an isolated front end, a sensor family, or the agent. Compared poses supply observation geometry, memory and search/revisit context. PX4 flight localization remains fixed. Evaluator truth stays outside operational decisions and initialization.

Preserve accepted M1 behavior, its 15 M0/M1 task contracts and actual evidence. Future work uses the existing monorepo, application capability/use-case slices and per-UAV runtime. One implementation issue, branch and PR remains the runtime workflow.

## Settled interview

| Question | Owner-approved decision |
|---|---|
| Q1 — Comparison unit | Compare complete configured VI-SLAM pipelines, retaining native declared global back ends. Independent per-UAV SLAM remains; a common collaborative back end is outside the primary study. |
| Q2 — VLM scope | Retain VLM integration and reproducible fine-tuning/evaluation. A qualified pretrained checkpoint may win. Freeze one artifact before formal SLAM trials. |
| Q3 — Hardware | One shared workstation/GPU serves the simulated fleet. The 6–8 GB VRAM target is provisional and hardware can change during development; freeze actual hardware and scheduling before formal comparisons. |
| Q4 — Sensors | Identical calibrated stereo RGB and IMU inputs; common independent stereo depth for person geometry. Use VINS-Fusion stereo-inertial rather than VINS-Mono. |
| Q5 — Breadth | Two required admitted pipelines; third only if scientifically useful and admitted through the same gates. |
| Q6 — History | Primary admission requires operational corrected historical poses. Odometry-only methods are supplementary; adding an optimizer defines a different configured pipeline. |
| Q7 — Order | Build raw sensor replay and RQ1 scoring early, independently of perception, memory, VLM training and fleet completion. |
| Q8 — Candidates | ORB-SLAM3 stereo-inertial first; VINS-Fusion stereo-inertial with loop_fusion second; Kimera-VIO with LCD/RPGO conditional. Retire the RTAB-Map-first commitment. |
| Q9 — Uncertainty | Common geometry/time/quality association rules; retain native covariance as diagnostic evidence, unavailable when absent. |
| Q10 — Causality | Evaluate online information as actually available at each decision; final optimized accuracy is a separate result. |
| Q11 — Operator | Same written approval/intervention rules; record delays/interventions and hide SLAM condition where practical. Preserve operator approval and abort. |
| Q12 — Alignment | Fixed startup motion/window, sensor-derived PX4 navigation reference and explicit shared-origin conversion; freeze external alignment. No new external anchors after disconnected resets in primary trials. |
| Q13 — Reconstruction | Permit validated capture-pose reconstruction from corrected anchors and retained relative transforms. Image selection is independent of native keyframes. |
| Q14 — Task | Initial survey followed by memory-dependent person-hypothesis revisits; fixed agent chooses priorities from the current memory revision. |
| Q15 — Conditions | Stationary people, daylight flood scenes and a bounded paired set of texture, visibility/static-occlusion challenges. Moving-person tracking and nighttime/severe-weather scope remain excluded. |

Clarifications: stereo means synchronized left/right camera images with known baseline; Q5 concerns SLAM pipelines, not VLM count; Hugging Face checkpoint selection and qualification can proceed alongside early localization replay. Incremental approvals settled these decisions; the subsequent explicit complete-plan approval authorizes this migration.

## Milestones and prerequisites

| Milestone | Exit gate |
|---|---|
| M1 | Preserve accepted supervised report-to-flight/landing/export workflow; reconcile the remaining index administration against evidence. |
| M2 — Sensing and early VI-SLAM benchmarking | Calibrated stereo/IMU, raw replay, actual ORB/VINS history integrations and paired RQ1 pilots; retain one-UAV pretrained perception, storage/sync and setup acceptance. Early RQ1 does not wait for that broader acceptance. |
| M3 — Spatial memory and qualified perception | Same projection/revision/association worker for both methods, fixed cached visual-evidence replay, memory-driven revisits, VLM data/tuning/qualification and conditional Kimera decision. |
| M4 — Three-UAV reconnaissance and recovery | Measured fleet/shared-inference capacity, common frames, coordination, approved source connector and durable interruption/restart recovery. |
| M5 — Controlled experiments and results | Frozen full protocol/profiles, qualified RQ1–RQ3 scoring, repeated paired replay/interactive comparisons and traceable analysis including failures. |

Move only `M3-ORB01` (ORB feasibility) and `M5-REP01` (raw recording/replay) to M2. Keep `M3-MEM01`, `M3-ASC01`, `M3-CON01` in M3 and full `M5-EVL01` in M5. `M2-SLM01` becomes full ORB integration after the feasibility spike. Raw replay later gains fixed detector/depth/VLM cache qualification through `M3-CON01`.

| New ID | Acceptance and prerequisites |
|---|---|
| M2-RES01 | Shared CPU/RAM/GPU topology and rendering/scheduling measurement; depends on M1-SIM01 and M1-RUN01. |
| M2-VIN01 | Actual stereo-inertial VINS plus visual loop_fusion, history/reconstruction/reset evidence; depends on CAM01, OBS01, raw replay and RES01. |
| M2-EVL01 | Isolated paired RQ1 pilots, causal/final trajectories and resource/latency evidence; depends on raw replay and both primary integrations, without detector/depth/memory/VLM/fleet prerequisites. |
| M3-KIM01 | Conditional Kimera-VIO/LCD/RPGO admission after the primary common-interface gate; no mandatory task depends on it. Third-method decision precedes formal protocol freezing. |

All other tasks are preserved with current acceptance and reference amendments. Configuration verifies the actual selected admitted runtime; profile selection never launches processes or grants mission authority. Formal PRO01/EVL01/CFG01/TRI01 remain the final protocol → scoring/profile → executed-trial chain.

## Evidence gates, not assumed results

Actual estimator builds/ports, upstream commits, calibration, person detection/depth quality, capture-pose reconstruction error, physical person reference point, alignment accuracy, queue limits, repetitions, tolerances and timeouts require development/pilot evidence. Fix these before held-out/formal evaluation. No wrapper, model fit, three-UAV capacity or scientific result is established by plan publication.

SmolVLM2-500M remains the first Hugging Face VLM admission candidate. Florence-2 is an alternative only after demonstrating the same crop/context annotation contract; parameter count is not a coexistence measurement. Retain baseline-versus-fine-tuned qualification and separate compute if needed; no particular training machine or expense is approved here.

## Repository and GitHub migration

Preserve original JSON and approved historical records. Add the new plan/publication layer, [ADRs 0025–0027](../adr/README.md), [SLAM contract](../slam-interface.md), [literature evidence](../research/slam-selection.md) and current references. Update only documentation/planning tooling and tests; existing runtime directories remain planned contracts.

The new explicit approval supersedes the old M0/M1-only publication filter for this bounded migration. Create the 42 future tasks and four M2–M5 indices with new GitHub numbers, using the surviving milestones. Preserve existing M0/M1 issue bodies, completed criteria, comments and unrelated #70/#73/#75 work. Reconcile #2 and M1 milestone state only after verifying its child contracts, links, native relationships and acceptance evidence. Keep #78 open through PR review/merge.

Publication preflights live state, records an explicit scoped migration inventory, stops on unexpected/concurrent edits or uncertain writes, and recovers by read-back rather than blind retry. Verify actual task bodies, canonical TicketSpec, assignment/labels, milestone membership, child links and prerequisite edges. A private repository can contain unrelated issues; plan verification is scoped, not an assertion that every repository issue belongs to this plan.

Run documented checks, preserve immutable/M1 comparisons, publish read-back evidence and identify final commit/PR. Planning approval does not authorize agents, runtime tasks or merges.
