# Historical controlled SLAM experiment plan

Superseded for the new study by [ADR 0029](adr/0029-evidence-grounded-reconnaissance.md). Retained as the former design; no new SLAM work is authorized.

The [2026-11-25 approved revision](decisions/slam-plan-revision.md), [ADRs 0025–0027](adr/README.md) and [current machine-readable plan](../planning/slam-revision.json) govern this design. M1 is accepted; the following evaluators, SLAM and perception integrations are not implemented by these documents.

## Treatment and controls

Compare complete configured ORB-SLAM3 stereo-inertial and VINS-Fusion stereo-inertial with visual loop_fusion. Kimera-VIO/LCD/RPGO is conditional; no required task depends on it. Selection requires actual history/platform/resource admission, not popularity. All UAVs in one run use the same method independently; native collaborative map merging across UAVs is excluded.

Keep calibrated stereo/IMU, detector, independent stereo depth/projection, observation-selection policy, memory revision/association, VLM artifact/processor/precision/prompt, agent tools/context, coordination and written operator rules unchanged. Perception image selection is independent of native SLAM keyframes. Internal native estimation/loop/recovery differences belong to the pipeline treatment.

PX4 flight localization is fixed. Initial mission-frame alignment uses a fixed startup motion/window and audited sensor-derived navigation, with valid common reference/altitude conventions; record its error. The window and its references are then fixed; corrections inside the window re-fit the alignment from them as new linked versions, and nothing outside it is fitted to external references (ADR 0026, amended 2026-12-10). No Gazebo pose, spawn metadata, target IDs or evaluator fit enters operations. Disconnected reset sessions remain unresolved until native recovery. This studies memory/reconnaissance after assisted initialization, not GNSS-denied or SLAM-controlled flight.

## Staged evaluation

| Gate | Inputs | Evidence |
|---|---|---|
| Early M2 RQ1 | Identical raw stereo/IMU recordings, calibration, clocks, configuration and permitted initialization inputs | ATE/RPE with explicit frame/alignment conventions, initialization/tracking coverage/loss/recovery, latency/correction delay and CPU/RAM/GPU observations. No detector/depth/memory/VLM/fleet/full-M2-QA/final-protocol prerequisite. |
| M3 RQ2 | Same raw recordings plus shared cached image-local detections, depth and VLM outputs, through one common memory worker | Person-coordinate error, repeated-observation consistency, duplicates/incorrect associations, correction improvements and harm, revision delay and unresolved coverage. Fleet cross-consistency extends after M4 readiness. |
| M5 RQ3 | Actual frozen inference and shared-compute deployment; paired interactive scenes | Discovery, successful memory-based revisits, unnecessary repeat searches, completion/failure/timeout, mission duration and resource/scheduling consequences. |

M5-REP01 moves to M2 for raw record/replay; M2-EVL01 is a narrow early scorer. M3-CON01 qualifies later visual-cache/common-memory behavior. Full M5-EVL01 still follows frozen M5-PRO01 and validates all RQ1–RQ3 scoring before M5-TRI01 executes formal repeated trials. Development pilots never substitute for the frozen formal comparisons.

Replay inputs preserve checksums/capture keys, source/calibration/clock provenance, original timestamps, delivery/availability times, pacing and failures. A shared image-local cache contains bounding boxes/confidence, local depth evidence and annotations/status, never SLAM poses, world coordinates or associations. Cache generation is fixed once per recording and versioned with its models/configuration. Early raw replay works before caches exist.

Cached replay excludes live visual-compute cost and cannot establish deployment capacity. Measure camera/SLAM/depth/detector/VLM/ROS/rendering coexistence under actual inference in pilot/interactive workloads. Keep simulation time, wall processing/inference/communication time, real-time factor, drop/late observations and correction delay separate. State the replay pacing and overflow policy; do not silently compensate a slow method with different scheduling.

## Memory and time references

Score online estimates using only revisions actually available to that consumer at the decision time. Store the memory revision/availability consumed by every agent request. Later corrections never repair an earlier revisit score retrospectively. Report final optimized trajectories/memory separately. Retain initialization/alignment error, tracking coverage, failed sessions and unresolved observations; favorable surviving segments alone cannot establish reliability.

Calibrated stereo is metric: specify any offline rigid gauge alignment and report mission-frame error separately; do not fit scale to hide estimator scale error. Reconstructed historical poses need common development-derived translation/rotation and induced target-location limits under the [SLAM contract](slam-interface.md). Online correction availability is measured independently of final file export.

Before RQ2 acceptance, define the physical reference meant by a person's coordinates and validate the projection/evaluator against that same point. An actor origin, visible-body point and support/foot point are not interchangeable. Retain 3D estimates and report horizontal search/revisit performance. Select depth/rejection, association and uncertainty-quality rules on development scenes and freeze them before held-out evaluation. Native covariance remains diagnostic, unavailable when absent.

## Interactive task and operator policy

Each standard task first surveys, then the fixed agent prioritizes revisits to observed person hypotheses from current valid memory. Use the same operating limits, approved task classes, completion rules, sector/coordination policy and model configuration across methods. Person truth identities/coordinates and hidden target counts cannot guide online search or association. Different subsequent images, inference outputs and decisions are closed-loop outcomes; they are not identical replay evidence.

Use stationary people in daylight flood scenes and bounded paired texture, visibility/static-occlusion challenges. Moving-person tracking, crowds, nighttime and severe weather are outside the primary study. Reserve separate scene layouts/seeds for development/training and formal evaluation. The real disaster-source connector remains a product capability, not an uncontrolled formal trial stimulus.

The operator follows written common approval/intervention rules, with discretionary search advice excluded from scored trials. Preserve approval/abort authority, record actual delays/reasons/interventions and hide the selected SLAM condition where practical. Record real model requests/responses/errors; fixed code and temperature do not guarantee identical agent behavior. Isolate run context and prohibit silent provider/model fallback.

## Hardware, models and protocol freeze

One shared workstation/GPU models the fleet. The current observed laptop has 4 GB VRAM; 6–8 GB is a provisional target and hardware may change during development. Inventory actual CPU/RAM/GPU/VRAM, process/device placement, rendering and measurement methods in M2-RES01. Existing [container flight load](evidence/dev-docker01.md) does not establish later sensor/inference capacity. Measure one UAV, then the actual three-UAV workload; no per-UAV dedicated GPU claim is implied.

Retain pretrained Hugging Face model admission and required reproducible VLM fine-tuning/evaluation. Select the qualified baseline or tuned artifact on held-out development criteria; train on separate compute only when authorized. Freeze one final artifact, detector and all preprocessing/rate/queue/scheduling policies for formal SLAM comparisons. No model-weight-size estimate proves coexistence.

M5-PRO01 fixes physical/scoring references, reconstruction bounds, tracking/failure definitions, discovery/revisit tolerance, completion/timeouts, repetitions, paired scene realizations, randomized/counterbalanced method order and run-level statistical analysis. Avoid treating correlated observations from one flight as independent trials. Declare primary measures, confidence intervals and missing/failure handling before examining held-out outcomes; choose numeric values from development evidence rather than inventing them here.

M5-CFG01 then locks actual hardware, software/sensor/model hashes, rendering, thread/queue/inference policies and prescribed method/seed choices. Hardware, frozen-control or third-method changes create a new protocol/profile version and matching comparison trials. Each export identifies its protocol/profile/runtime versions, raw/cache evidence, decisions and failures. M5 is complete only after actual repeated trials and traceable appropriately qualified results; thesis writing/defense and physical deployment remain separate.

## Readiness and evaluator isolation

Replay checks recordings, calibration, provenance, saved evidence when applicable and replay runtime configuration. It needs no live UAV/Gazebo/flight readiness and cannot dispatch. Interactive trials need matching live selected-UAV/scenario configuration and existing mission validation. Run profiles cannot authorize flight or add an unselected UAV to an approved run.

Evaluator code alone can read simulator truth. Online modules have no truth interface/import; use controlled known-error fixtures and explicit negative isolation checks. Reference-only fitting and IDs remain in evaluation artifacts. Keep ignored recordings, images, model weights and truth outside Git.
