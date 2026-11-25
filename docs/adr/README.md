# Architecture decision records

These records were reconstructed on 2026-11-03 from the completed architecture interview and its approved proposal. They document accepted direction and tradeoffs; **accepted does not mean implemented or integration-tested**. The [interview record](../decisions/grilling-record.md) maps all 42 final questions to decisions and preserves open validation gates. Use the [glossary](../../GLOSSARY.md) for project terms.

**M1 alone is the initial implementation.** M2–M5 describe later required work. VLM integration and fine-tuning/evaluation are required later work, not an implicit requirement of any milestone. M5 includes repeated study runs and traceable comparison results.

| ADR | Decision |
|---|---|
| [0001](0001-initial-and-full-study-scope.md) | M1 prototype versus full simulation study |
| [0002](0002-monorepo-and-vertical-slices.md) | Monorepo, capability slices and local dashboard |
| [0003](0003-operator-authority-and-mission-envelopes.md) | Operator authority and versioned authorization |
| [0004](0004-openclaw-objectives-and-scoped-tools.md) | OpenClaw objectives, provider route and tools |
| [0005](0005-durable-dispatch-and-runtime-boundary.md) | Durable dispatch and independent flight loops |
| [0006](0006-candidate-simulation-baseline.md) | Candidate stack and one-UAV validation gate (native-only clause superseded by 0024) |
| [0007](0007-sqlite-and-artifact-storage.md) | Owned SQLite stores and managed artifacts |
| [0008](0008-slam-study-and-flight-localization.md) | Study scope, fixed flight localization and isolated truth |
| [0009](0009-independent-slam-and-bounded-coordination.md) | Independent SLAM, common frame and sector coordination |
| [0010](0010-flood-sensing-and-metric-projection.md) | Static flood scene, stereo sensing and common projection |
| [0011](0011-historical-poses-and-versioned-memory.md) | Historical revisions and provisional SLAM pair |
| [0012](0012-tentative-person-identity-and-degraded-poses.md) | Tentative identities and unresolved locations |
| [0013](0013-pretrained-perception-and-deferred-vlm.md) | Historical: superseded by ADR 0018 |
| [0014](0014-ground-link-recovery-and-durable-sync.md) | Ground-link interruption and durable synchronization |
| [0015](0015-replay-interactive-trials-and-frozen-policy.md) | Replay, interactive trials and frozen external policies |
| [0016](0016-ci-and-real-integration-evidence.md) | Deterministic CI and actual integration acceptance |
| [0017](0017-controlled-reports-before-real-connectors.md) | Synthetic-feed ingestion before real-source connectors |

The original broad [scope record](../decisions/0001-approved-scope.md) remains as a compatibility pointer. New ADRs use sequential numbers in this directory. Record a later change in a new ADR and mark the affected decision superseded; retain its rationale. For implementation, read the selected live GitHub issue and its referenced ADRs. A future explicit issue amendment may refine a contract; resolve contradictions rather than silently overwriting it from an older snapshot.

See [the approved VLM revision](../decisions/vlm-plan-revision.md) for current later-milestone gates, model/data admission and the eight additional tasks.

## Approved VLM revision

- [0018 — Require VLM perception and fine-tuning after M1](0018-required-vlm-and-fine-tuning.md)
- [0019 — Model vehicle-local software with shared inference](0019-simulated-edge-and-shared-inference.md)
- [0020 — Append semantic annotations without changing geometry ownership](0020-asynchronous-semantic-observations.md)
- [0021 — Qualify public data and fine-tuning before model selection](0021-public-data-and-model-qualification.md)
- [0022 — Control visual evidence separately in replay and interactive trials](0022-frozen-visual-evidence-and-policy.md)

## Approved Run setup revision

- [0023 — Separate run configuration from mission authority](0023-run-configuration-and-mission-authority.md)

The [2026-11-04 interview and staged plan](../decisions/run-setup-plan-revision.md) add Run setup in M2–M5. M1 development and contracts remain unchanged; this is planning approval only.

## Approved container revision

- [0024 — Run the development and demo stack in Docker](0024-containerized-development-and-demo-stack.md)

The [#75 grill](https://github.com/Pandannnnn/ARGUS/issues/75) (2026-11-10) moves the stack into Docker for Windows and macOS. It partly supersedes 0006 and cross-references 0004 and 0016. This is architecture approval only: #75 still needs its implementation grill and owner approval.

## Approved RRL-grounded SLAM revision

Owner-approved on 2026-11-25 after [Q1–Q15 and the complete plan](../decisions/slam-plan-revision.md). The current plan is [slam-revision.json](../../planning/slam-revision.json); older records retain their rationale.

- [0025 — Compare complete stereo-inertial pipelines](0025-visual-inertial-pipeline-comparison.md): supersedes 0011's RTAB-first candidate commitment.
- [0026 — Causal pose history and initialization-only alignment](0026-causal-pose-history-and-initialization.md): refines 0008–0012, reconstruction, resets/rebasing and common quality policy.
- [0027 — Early replay and controlled full-system experiments](0027-replay-first-controlled-experiments.md): supersedes late-only replay ordering while retaining 0015/0019/0022/0023 controls.

Planning/GitHub migration is approved; runtime tasks and model/data/training work remain subject to separate issue-specific approval. Actual acceptance evidence, not ADR status, establishes implemented behavior.
