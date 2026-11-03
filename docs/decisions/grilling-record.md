# Recovered architecture interview

Reconstructed on 2026-11-03 from the original ARGUS architecture conversation, the approved proposal and the published issue contracts. This is a retrospective decision record, not a new interview or a claim that the proposed system has been built. The owner approved the proposal and repository/issue setup after the interview. The current conversation reaffirmed that the initial implementation is **M1 only**.

The first draft round was interrupted and reframed after the owner clarified the initial-deliverable scope. The table follows the final Q1–Q42 numbering used in the subsequent rounds. Q35–Q38 received an abbreviated response that the original session treated as acceptance; the subsequent architecture approval also included those directions. It did not turn the SLAM shortlist or unmeasured parameters into verified facts.

## Decisions and rationale

| Question | Recorded outcome | Decision record |
|---|---|---|
| Q1 — Binding commitments | OpenClaw, three concurrent simulated UAVs, interruption recovery and automatic approved-source monitoring are required in the final system. | [0001](../adr/0001-initial-and-full-study-scope.md), [0017](../adr/0017-controlled-reports-before-real-connectors.md) |
| Q2 — Initial deliverable | Build the complete supervised report → proposal → approval → one-UAV execution → dashboard path first; defer SLAM/perception. | [0001](../adr/0001-initial-and-full-study-scope.md) |
| Q3 — Capacity and timing | Solo AI-assisted initial implementation targeted for that week; final deadlines and hours were not supplied. | [0001](../adr/0001-initial-and-full-study-scope.md) |
| Q4 — Execution environment | One development machine and one simulated UAV first; prove resource feasibility. | [0006](../adr/0006-candidate-simulation-baseline.md) |
| Q5 — Model access | Use existing supported model access rather than requiring local inference; provider functionality still needs testing. | [0004](../adr/0004-openclaw-objectives-and-scoped-tools.md) |
| Q6 — Dashboard depth | Local single-operator report/proposal review, mission status and telemetry; map deferred. | [0002](../adr/0002-monorepo-and-vertical-slices.md) |
| Q7 — Provider connection | One supported configurable provider initially; actual access type/integration was resolved through the following choice and implementation gate. | [0004](../adr/0004-openclaw-objectives-and-scoped-tools.md) |
| Q8 — Repository | One monorepo for application, runtime, simulation and experiments. | [0002](../adr/0002-monorepo-and-vertical-slices.md) |
| Q9 — VSA deployment | One FastAPI application with use-case ownership; separate robotics processes as needed, not feature microservices. | [0002](../adr/0002-monorepo-and-vertical-slices.md) |
| Q10 — Initial provider | Start with the existing Codex/ChatGPT authentication route through OpenClaw; verify it rather than inferring from CLI login. | [0004](../adr/0004-openclaw-objectives-and-scoped-tools.md) |
| Q11 — SLAM and flight | Compared SLAM supplies memory/planning poses; keep PX4 flight localization fixed and evaluator truth isolated. | [0008](../adr/0008-slam-study-and-flight-localization.md) |
| Q12 — Disaster setting | A bounded outdoor flood scenario initially. | [0010](../adr/0010-flood-sensing-and-metric-projection.md) |
| Q13 — RGB restriction | RGB-only applies to person detection; localization and ranging can use the fixed additional sensors. | [0010](../adr/0010-flood-sensing-and-metric-projection.md) |
| Q14 — Flood realism | Static flood scene, daylight and stationary persons on elevated/dry surfaces; dynamic flooding deferred. | [0010](../adr/0010-flood-sensing-and-metric-projection.md) |
| Q15 — Collaborative SLAM | Independent SLAM per UAV with explicit common-frame alignment; share observations, defer map merging. | [0009](../adr/0009-independent-slam-and-bounded-coordination.md) |
| Q16 — Adaptation authority | Approve a versioned operating envelope; validate bounded adaptations and require approval for expansion. | [0003](../adr/0003-operator-authority-and-mission-envelopes.md) |
| Q17 — Interruption scope | Coordinator/executor ground-link loss while the local PX4 connection remains operational; control-link failures are separate. | [0014](../adr/0014-ground-link-recovery-and-durable-sync.md) |
| Q18 — Sensing | Fixed stereo RGB + IMU; one RGB detector stream and common depth procedure. | [0010](../adr/0010-flood-sensing-and-metric-projection.md) |
| Q19 — Comparison breadth | Two admitted SLAM methods later, with repeated trials; no conclusions required during M1. | [0008](../adr/0008-slam-study-and-flight-localization.md), [0015](../adr/0015-replay-interactive-trials-and-frozen-policy.md) |
| Q20 — Memory updates | Immutable evidence and stable capture-time pose references; retain versioned revised locations. | [0011](../adr/0011-historical-poses-and-versioned-memory.md) |
| Q21 — Detector development | Test pretrained RGB detection on rendered views; freeze configuration before formal comparisons. | [0013](../adr/0013-pretrained-perception-and-deferred-vlm.md) |
| Q22 — VLM in M1 | Defer image reasoning and training; use reports and structured mission state first. | [0013](../adr/0013-pretrained-perception-and-deferred-vlm.md) |
| Q23 — Report ingestion | Automatically poll a controlled synthetic feed with known zones first; real-source connector later. | [0017](../adr/0017-controlled-reports-before-real-connectors.md) |
| Q24 — Agent permissions | Narrow context/proposal tools plus explicit native-tool restrictions; backend retains authority. | [0004](../adr/0004-openclaw-objectives-and-scoped-tools.md) |
| Q25 — Frontend | React + TypeScript + Vite, accepting a separate frontend toolchain for later spatial UI. | [0002](../adr/0002-monorepo-and-vertical-slices.md) |
| Q26 — Storage | Backend-owned SQLite with migrations and file-backed media; no vector database requirement. | [0007](../adr/0007-sqlite-and-artifact-storage.md) |
| Q27 — Model/execution boundary | Structured objectives; deterministic route compilation and validation; manual missions use the same authorization flow. | [0003](../adr/0003-operator-authority-and-mission-envelopes.md), [0004](../adr/0004-openclaw-objectives-and-scoped-tools.md) |
| Q28 — Lost acknowledgement | Durable execution identity, duplicate suppression, explicit uncertainty and reconciliation. | [0005](../adr/0005-durable-dispatch-and-runtime-boundary.md) |
| Q29 — Communication | REST/polling for application traffic; ROS 2/PX4 loops local to the executor. | [0005](../adr/0005-durable-dispatch-and-runtime-boundary.md) |
| Q30 — Simulation baseline | Native WSL2/Jazzy/Harmonic/PX4 candidate, with matching DDS/message pins proved by a real one-UAV gate. | [0006](../adr/0006-candidate-simulation-baseline.md) |
| Q31 — Person identity | Independent sightings and tentative hypotheses with conflicts; appearance re-identification deferred. | [0012](../adr/0012-tentative-person-identity-and-degraded-poses.md) |
| Q32 — Tracking loss/reset | Preserve sightings with unresolved locations; map resets create new sessions requiring alignment. | [0012](../adr/0012-tentative-person-identity-and-degraded-poses.md) |
| Q33 — Restart durability | Per-executor SQLite buffer, stable identities/sequences and idempotent batch synchronization. | [0007](../adr/0007-sqlite-and-artifact-storage.md), [0014](../adr/0014-ground-link-recovery-and-durable-sync.md) |
| Q34 — Recording | Begin run manifests, model calls, approval and execution records with M1; add sensor/pose evidence later. | [0015](../adr/0015-replay-interactive-trials-and-frozen-policy.md), [0016](../adr/0016-ci-and-real-integration-evidence.md) |
| Q35 — SLAM shortlist | RTAB-Map first and ORB-SLAM3 second, provisional until historical-pose and common-interface gates pass. | [0011](../adr/0011-historical-poses-and-versioned-memory.md) |
| Q36 — Coordination depth | Central ownership, deterministic sectors and verified separation rules; bounded agent priorities/revisits later. | [0009](../adr/0009-independent-slam-and-bounded-coordination.md) |
| Q37 — Location meaning | Evidence-backed 3D estimate, horizontal revisit location, fixed depth-selection rule and ambiguity rejection. | [0010](../adr/0010-flood-sensing-and-metric-projection.md), [0012](../adr/0012-tentative-person-identity-and-degraded-poses.md) |
| Q38 — Automated checks | Deterministic contract tests in CI, with separate real model/simulator acceptance evidence. | [0016](../adr/0016-ci-and-real-integration-evidence.md) |
| Q39 — Capability ownership | Reports, Missions, Fleet, Spatial Memory and Runs, with use cases inside each. | [0002](../adr/0002-monorepo-and-vertical-slices.md) |
| Q40 — Human authority | Authenticated local operator identity distinct from agent/executor permissions, bound to the exact revision. | [0003](../adr/0003-operator-authority-and-mission-envelopes.md) |
| Q41 — Experimental modes | Controlled sensor replay plus interactive missions; frozen policies after pilots; preserve model/operator variability. | [0015](../adr/0015-replay-interactive-trials-and-frozen-policy.md) |
| Q42 — M1 acceptance | Real report-to-flight/landing path, visible telemetry, inspectable run, rejection and duplicate-delivery cases. | [0001](../adr/0001-initial-and-full-study-scope.md), [0016](../adr/0016-ci-and-real-integration-evidence.md) |

After Q42 the owner also confirmed that no image-training dataset preprocessing is needed now. Synthetic report fixtures and predefined zones are still needed for M1. Later calibration, sensor synchronization and image preparation belong to perception integration, not an implicit VLM-training requirement.

Historical later-milestone issue links below were retired at the owner’s request; their task specifications remain in the local plan. M1 links remain live.

## Open validation gates

| Unresolved evidence or parameter | Where it must be resolved |
|---|---|
| Working simulation versions, route/landing, telemetry and commands | [M1-SIM01, #8](https://github.com/Pandannnnn/ARGUS/issues/8) |
| Real OpenClaw provider access and effective tool restrictions | [M1-AGT01, #18](https://github.com/Pandannnnn/ARGUS/issues/18) |
| Stereo calibration/timing and rendered-person detector adequacy | [#23](https://github.com/Pandannnnn/ARGUS/issues/23), [#25](https://github.com/Pandannnnn/ARGUS/issues/25) |
| Common depth-selection/rejection rules and person reference point | [#26](https://github.com/Pandannnnn/ARGUS/issues/26), [#43](https://github.com/Pandannnnn/ARGUS/issues/43) |
| Both candidates' historical-pose export and common revision interface | [#27](https://github.com/Pandannnnn/ARGUS/issues/27), [#32](https://github.com/Pandannnnn/ARGUS/issues/32), [#33](https://github.com/Pandannnnn/ARGUS/issues/33) |
| Common-frame accuracy and three-UAV compute/coordination feasibility | [#36](https://github.com/Pandannnnn/ARGUS/issues/36), [#41](https://github.com/Pandannnnn/ARGUS/issues/41) |
| Buffer bounds, storage-full handling and interruption/restart evidence | [#38](https://github.com/Pandannnnn/ARGUS/issues/38), [#39](https://github.com/Pandannnnn/ARGUS/issues/39) |
| Evaluation scenes/seeds, repetitions, thresholds, approval policy and analysis | Pilot-informed protocol [#43](https://github.com/Pandannnnn/ARGUS/issues/43), then scoring/trials [#44–#45](https://github.com/Pandannnnn/ARGUS/issues/45) |
| Final thesis deadlines and available development hours | Owner scheduling decision; no dates or effort estimates invented here |

The GitHub issue is the current implementation contract. The [ADR index](../adr/README.md) records why the decisions were made; [the planning amendment](../../planning/decision-amendment.json) connects those records to all published contracts without replacing the original publication snapshot.
