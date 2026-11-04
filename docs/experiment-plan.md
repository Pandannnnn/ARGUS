# Experiment preparation — later milestones

M1 alone is the initial implementation. The later study is governed by [fixed flight localization and isolated truth](adr/0008-slam-study-and-flight-localization.md), [required later VLM integration and fine-tuning](adr/0018-required-vlm-and-fine-tuning.md), and [the two evaluation modes/frozen policies](adr/0015-replay-interactive-trials-and-frozen-policy.md).

The first implementation needs no experimental conclusions or training dataset. It needs one inspectable supervised mission.

The later question is how SLAM pipelines affect localization, pose-linked person memory and reconnaissance while external policies remain fixed. RTAB-Map and ORB-SLAM3 are provisional candidates, conditional on reliable historical-pose access. Their internal IMU processing is not identical and must be described as part of the pipeline comparison.

Two modes are planned: sensor replay for controlled localization/memory comparisons, and interactive simulation for decisions that change later observations and mission behavior. Simulator ground truth belongs only to evaluation; fixed sensor-based PX4 navigation is independent of the compared SLAM.

Before formal trials, complete pilot gates for stereo/IMU calibration, rendered-person detector performance, depth rejection, both pose-history adapters, common-frame alignment and three-UAV resources. Select exact configurations and freeze detector, projection, memory, agent and task policies using development scenes, then use separate evaluation scenes/seeds.

Record versions, assets, calibration, seeds/noise, timestamps, hardware use, actual model inputs/outputs, operator actions, failed runs and tracking losses. Specify person reference point, discovery/revisit tolerances, completion/timeout rules, approval timing and repetitions before evaluation. Preserve simulation time separately from wall processing/inference time. No trial counts, statistical conclusions or GNSS-denied flight claims are established by the scaffold.

M5 is **Reproducible experiments and SLAM comparison**. Its completion includes executing the frozen repeated replay/interactive trial matrix, exporting traceable results and reporting failures and reproducibility limits. A prepared runner alone does not complete it. Thesis writing and defense, and any physical UAV deployment, are separate from these milestone contracts.

See [the approved VLM revision](decisions/vlm-plan-revision.md) for current later-milestone gates, model/data admission and the eight additional tasks.

Controlled replay reuses recorded detector/VLM outputs for both SLAM methods. Interactive missions run actual inference with fixed weights, prompts, schema, precision and queue/selection policies. Preserve missing descriptions, processing/capture times and shared-compute effects. Dataset releases and model checkpoints remain conditional admission choices; qualification precedes formal evaluation.

The initial SLAM comparison targets two admitted pipelines; this is a starting scope, not a permanent limit. Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. No additional method is committed by this revision.

## Run configuration and experiment profiles

The [approved Run setup revision](decisions/run-setup-plan-revision.md) starts in M2 and leaves M1 unchanged. Reusable development profiles select supported system resources; they do not contain mission authorization limits. Before a configured run, prepare configuration/instructions, manually launch the appropriate runtime, and verify its mode-specific inputs and versioned configuration files. Interactive runs require fresh selected-UAV readiness and a matching running scenario. Replay validates recording checksums, calibration, recorded UAV/scenario provenance, common saved visual evidence and replay adapter configuration; it requires no live UAV telemetry or running Gazebo world and cannot dispatch flight commands. Freeze and export the resolved run configuration; profile edits never alter past run evidence. Each participating UAV uses the same selected SLAM pipeline, independently of fixed PX4 flight localization.

In configured interactive runs, mission proposals, manual missions, review/authorization changes, adaptations and dispatch must stay within the immutable run participant set. A mission may use fewer participants, but an available unselected UAV cannot be added through mission approval; it requires a new run. This resource restriction is separate from mission flight authorization.

M5-CFG01 consumes M5-PRO01's frozen protocol to produce versioned locked experiment profiles. Fix the agreed scenario, fleet, sensors, detector/VLM, projection, memory, coordination/agent policies and other comparison controls. Select only the prescribed SLAM condition and trial seed from the fixed matrix. Changing a locked control requires a new profile version, including changes to advanced configuration file hashes. Validate actual runtime matching before trial start; keep readiness/drift evidence visible during the run.

Profiles distinguish controlled replay with shared recorded visual evidence from interactive trials with actual inference. Real-source monitoring does not replace frozen experimental stimuli, and evaluator truth stays isolated. Each trial export records protocol/profile versions, configuration hashes, actual choices, timing and failures. M5-TRI01 depends on locked-profile acceptance and still requires actual repeated comparisons and traceable results.
