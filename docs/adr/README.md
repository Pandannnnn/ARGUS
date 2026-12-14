# Architecture decision records

Current research direction is [0029 — Evidence-grounded reconnaissance](0029-evidence-grounded-reconnaissance.md),
owner-approved on 2026-12-13 through [#180 / Q1–Q40](../decisions/evidence-research-contract.md).
It replaces SLAM comparison and required fine-tuning as prerequisites for the new
study. Earlier M1–M5 decisions below retain historical rationale and actual evidence;
the supersession boundary in 0029 takes precedence for new-study planning.

**Milestones re-planned (owner, 2026-12-14, [#206](https://github.com/Pandannnnn/ARGUS/issues/206)):**
the new study runs as M3 evidence checking (offline RQ1–RQ2), M4 grounded interactive
reconnaissance (one UAV, Mac and Windows) and M5 pilot, freeze and formal evaluation;
the previous SLAM, multi-UAV and fine-tuning scope moved to a Deferred milestone.
This is a planning change inside 0029's supersession boundary; it is recorded in [ADR 0029](0029-evidence-grounded-reconnaissance.md#milestones-amended-2026-12-14) as "Milestones (amended 2026-12-14)", with the owner's approval of that text on PR #208.
In the records below, M3–M5 mean the previous plan's milestones. The
[current plan](../../planning/evidence-revision.md) lists the issues and dispositions.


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
- [0028 — Run M2 annotations with labelled, non-admitted development models](0028-non-admitted-development-vlms.md): supplements 0018–0020 and 0022 (M2 owner decisions, 2026-12-10)

## Approved Run setup revision

- [0023 — Separate run configuration from mission authority](0023-run-configuration-and-mission-authority.md). Amended 2026-12-14 ([#190](https://github.com/Pandannnnn/ARGUS/issues/190)): a run may select no SLAM, the default for new profiles; its sightings are recorded unplaced (`no_position_source`), and the executor's PX4 local position decides only the airborne gate.

The [2026-11-04 interview and staged plan](../decisions/run-setup-plan-revision.md) add Run setup in M2–M5. M1 development and contracts remain unchanged; this is planning approval only.

## Approved container revision

- [0024 — Run the development and demo stack in Docker](0024-containerized-development-and-demo-stack.md)

The [#75 grill](https://github.com/Pandannnnn/ARGUS/issues/75) (2026-11-10) moves the stack into Docker for Windows and macOS. It partly supersedes 0006 and cross-references 0004 and 0016. This is architecture approval only: #75 still needs its implementation grill and owner approval.

## Approved RRL-grounded SLAM revision

Owner-approved on 2026-11-25 after [Q1–Q15 and the complete plan](../decisions/slam-plan-revision.md). The historical SLAM plan is [slam-revision.json](../../planning/slam-revision.json); older records retain their rationale.

- [0025 — Compare complete stereo-inertial pipelines](0025-visual-inertial-pipeline-comparison.md): supersedes 0011's RTAB-first candidate commitment.
- [0026 — Causal pose history and initialization-only alignment](0026-causal-pose-history-and-initialization.md): refines 0008–0012, reconstruction, resets/rebasing and common quality policy. Amended 2026-12-10: the startup window, and re-fitted alignment versions after corrections inside it.
- [0027 — Early replay and controlled full-system experiments](0027-replay-first-controlled-experiments.md): supersedes late-only replay ordering while retaining 0015/0019/0022/0023 controls.

Planning/GitHub migration is approved; runtime tasks and model/data/training work remain subject to separate issue-specific approval. Actual acceptance evidence, not ADR status, establishes implemented behavior.

## M2 owner decisions (recorded 2026-12-11)

M2's owner decisions are inventoried in [m2-decision-inventory.md](../decisions/m2-decision-inventory.md) ([#170](https://github.com/Pandannnnn/ARGUS/issues/170)). The architecture-level ones are recorded as dated *Amended* sections, which refine an accepted decision without replacing it, and in one new ADR:

- [0010](0010-flood-sensing-and-metric-projection.md): the frozen person reference and depth rule (v1, then v2), depth after the flight, airborne-only sightings;
- [0018](0018-required-vlm-and-fine-tuning.md): no pretrained VLM admitted in M2; quantization and forced-valid decoding allowed;
- [0025](0025-visual-inertial-pipeline-comparison.md): ORB-SLAM3 admitted, VINS-Fusion not admitted as primary history in this scene;
- [0026](0026-causal-pose-history-and-initialization.md): the startup window, and alignment re-fits as linked versions;
- [0027](0027-replay-first-controlled-experiments.md): raw-recording retention and the sealed true-path sidecar;
- [0028](0028-non-admitted-development-vlms.md) (new): the development sample, live stand-in and their limits.

**Standing rule (owner, 2026-12-11):** when a grill or a PR changes or adds an architecture-level decision, that same PR updates or adds the ADR, with the owner's approval. Reviews treat a missing ADR update as blocking.

## Repository license (recorded 2026-12-12)

- [0030 — License ARGUS under MIT and its SLAM-derived parts under GPL-3.0](0030-repository-licensing.md): the owner's decision on [#178](https://github.com/Pandannnnn/ARGUS/issues/178) (license the repository), the GPL-3.0 folders and the boundary for adapters that talk to an estimator over ROS 2. [NOTICE](../../NOTICE) lists the paths.
