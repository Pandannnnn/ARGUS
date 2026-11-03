# Architecture decision records

These records were reconstructed on 2026-11-03 from the completed architecture interview and its approved proposal. They document accepted direction and tradeoffs; **accepted does not mean implemented or integration-tested**. The [interview record](../decisions/grilling-record.md) maps all 42 final questions to decisions and preserves open validation gates. Use the [glossary](../../GLOSSARY.md) for project terms.

**M1 alone is the initial implementation.** M2–M5 describe later required work. VLM reasoning/training is optional future scope, not an implicit requirement of any milestone. M5 includes repeated study runs and traceable comparison results.

| ADR | Decision |
|---|---|
| [0001](0001-initial-and-full-study-scope.md) | M1 prototype versus full simulation study |
| [0002](0002-monorepo-and-vertical-slices.md) | Monorepo, capability slices and local dashboard |
| [0003](0003-operator-authority-and-mission-envelopes.md) | Operator authority and versioned authorization |
| [0004](0004-openclaw-objectives-and-scoped-tools.md) | OpenClaw objectives, provider route and tools |
| [0005](0005-durable-dispatch-and-runtime-boundary.md) | Durable dispatch and independent flight loops |
| [0006](0006-candidate-simulation-baseline.md) | Candidate stack and one-UAV validation gate |
| [0007](0007-sqlite-and-artifact-storage.md) | Owned SQLite stores and managed artifacts |
| [0008](0008-slam-study-and-flight-localization.md) | Study scope, fixed flight localization and isolated truth |
| [0009](0009-independent-slam-and-bounded-coordination.md) | Independent SLAM, common frame and sector coordination |
| [0010](0010-flood-sensing-and-metric-projection.md) | Static flood scene, stereo sensing and common projection |
| [0011](0011-historical-poses-and-versioned-memory.md) | Historical revisions and provisional SLAM pair |
| [0012](0012-tentative-person-identity-and-degraded-poses.md) | Tentative identities and unresolved locations |
| [0013](0013-pretrained-perception-and-deferred-vlm.md) | Pretrained detection and deferred VLM/training work |
| [0014](0014-ground-link-recovery-and-durable-sync.md) | Ground-link interruption and durable synchronization |
| [0015](0015-replay-interactive-trials-and-frozen-policy.md) | Replay, interactive trials and frozen external policies |
| [0016](0016-ci-and-real-integration-evidence.md) | Deterministic CI and actual integration acceptance |
| [0017](0017-controlled-reports-before-real-connectors.md) | Synthetic-feed ingestion before real-source connectors |

The original broad [scope record](../decisions/0001-approved-scope.md) remains as a compatibility pointer. New ADRs use sequential numbers in this directory. Record a later change in a new ADR and mark the affected decision superseded; retain its rationale. For implementation, read the selected live GitHub issue and its referenced ADRs. A future explicit issue amendment may refine a contract; resolve contradictions rather than silently overwriting it from an older snapshot.
