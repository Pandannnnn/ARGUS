# Current research plan and proposed backlog disposition

Owner-approved research direction, 2026-12-13, [#180](https://github.com/Pandannnnn/ARGUS/issues/180).
The [approved contract](../docs/decisions/evidence-research-contract.md),
[ADR 0029](../docs/adr/0029-evidence-grounded-reconnaissance.md) and
[experiment plan](../docs/experiment-plan.md) are the current research layer.
This document is not a publisher input or a replacement `argus-plan/v1` task DAG.
The task boundaries/dispositions below are proposals for later issue-specific
approval. No unrelated GitHub issues, labels, milestones or native links change.

## Historical boundary and current gaps

Retain M0/M1 acceptance, M2 implementations, SLAM findings and their evidence.
`issues.json`, `decision-amendment.json`, `vlm-revision.json`, `slam-revision.json`
and their publication/migration mappings remain historical planning snapshots.
The old issue index describes published work, not the new implementation sequence.
Existing plan scripts still validate/render the SLAM snapshot; they do not know
this research layer. Do not run an old publisher with `--apply` or `--write-index`
to migrate this direction. Any migration tooling/publication needs its own scoped
approval and read-before-write handling of live issue amendments.

Current code has controlled report ingestion, positive person observations and
SLAM-dependent run/pose/projection contracts. It does not yet have atomic report
claims, explicit no-detection inspection coverage, the checking procedure or the
new coordinators/evaluators. Current agent tools expose reports/fleet/missions,
not the operator-only visual memory as decision evidence. Existing PX4 fleet
telemetry is not validated capture-time camera orientation/coverage. CPU/CUDA
workers and CUDA-specific quantization are not qualified Mac inference.

These are dependency gaps, not authorization to implement all of them in #180.

## Disposition proposal for published work

| Existing work | Proposed treatment in the new study | Preserved boundary |
|---|---|---|
| M0/M1; mission/dispatch, authentication, run recording, Docker app/demo | Reuse accepted infrastructure | No reopened acceptance or flight-authority change |
| M2 sensing, detection/depth, observations/sync, run setup and UI | Reuse compatible parts; explicitly adapt capture/site evidence and run requirements | Immutable captures and references; do not pretend all outputs are qualified |
| #160 M2 pipeline in Docker | Needs a new bounded no-SLAM/Mac+Windows contract after model/platform and navigation decisions | No longer assume shipping ORB-SLAM3 is required for new-study acceptance; do not edit/close #160 here |
| #153 live VLM coexistence | Re-scope around qualified perception/workflow on actual platform profiles | Preserve recorded contention/failure and non-admission |
| #102–#104 spatial revision/association and adapter unification | Defer SLAM/person-identity research prerequisites; reuse revision discipline where applicable | Do not delete code or replace observations with fabricated site certainty |
| #105–#106 memory-driven proposals/UI | Needs claim/inspection/assessment and evidence-linked action contract | Preserve supervision; UI must distinguish uncertainty and verification |
| #107–#110 VLM data/fine-tuning/selection | Retain data provenance and empirical model qualification; mandatory training deferred | Existing pretrained models remain non-admitted until qualifying |
| #111–#112 SLAM selection/conditional Kimera | Outside new study's required path; retain historical contracts/results | No automatic replacement, cancellation or ticket closure |
| #113–#120 fleet/source/recovery coordination | Multi-UAV research deferred; real-report provenance remains needed | One-UAV initial scope, safety/recovery invariants retained |
| #121–#124 formal protocol/scoring/profiles/trials | Needs new RQ1–RQ3 scope and gates | Freeze and actual integration evidence remain required |

Ticket numbers identify previously published work, not a claim that their live
status or current body was amended by this proposal. Re-read each live ticket
before selecting or rewriting it; approval here does not approve such writes.

## Proposed bounded next contracts

These identifiers are local planning names, not created GitHub issues. Keep one
implementation issue/branch/PR per selected slice, and grill each bounded contract.

| Candidate | Scope and dependencies | Acceptance evidence / exclusions |
|---|---|---|
| EVD-CON: evidence contracts and fixtures | Atomic claims, site inspections, relations/assessment versions; shared extraction input; build on existing contracts and journals | Known examples include empty/failed/ambiguous/partial/copy/time/count cases and immutable references. No flight or semantic truth inferred from schema validation. |
| EVD-CHECK: enforced checker | EVD-CON; backend comparability/use gates, bounded semantic assessment and versioned aggregation | Real fixed-model cases plus deterministic guard failures; preserve original/invalid outputs. No interactive dispatch. |
| EVD-OFF: offline evaluation and coordinators | EVD-CON, EVD-CHECK; ordinary/ARGUS/rules plus structure-only ablation, shared snapshots and human rubric | Traceable original-output scoring, leakage/family-split checks and per-condition resources; dev data only before protocol freeze. |
| EVD-LOCAL: local model/platform qualification | Model contracts and EVD-CON; develop in parallel with offline plumbing | Real Mac and Windows inference and coexistence measurements, uncertainty/failure behavior and qualified artifacts. No guaranteed MPS/CPU fit, automatic admission or training requirement. |
| EVD-NAV: no-SLAM capture/site integration | EVD-CON and approved local runtime arrangement | Real estimated PX4 capture pose/calibration/time/frame/site/coverage checks, unresolved failure path and an explicit run/observation replacement contract. No simulator truth online or precision-person claim. |
| EVD-INT: checkpointed interactive workflow | EVD-OFF, qualified EVD-LOCAL, EVD-NAV | Actual new images/inference, shared bounded actions and approvals, operator UI/audit, original versus executed output. No midflight agent replanning. |
| EVD-PILOT: corpus and development protocol | Starts with dev-only cases; consumes EVD-OFF/LOCAL/NAV and INT feasibility | Genuine-report provenance/adaptation, split integrity, rubric and empirical thresholds/budgets/sample/analysis choices; owner approval before held-out freeze. No formal findings claimed. |
| EVD-FORMAL: qualified formal evaluation | Approved frozen protocol, real evaluators and EVD-INT | Primary profile trials plus other-platform replication, retained failures and traceable statistics. Publish only findings supported by actual runs. |

EVD-LOCAL and the shared contracts/offline work can proceed independently only
under their own approved issue scopes. Navigation and platform feasibility block
interactive acceptance; offline caches do not satisfy it. A later issue may split
these proposals further when exact live-code boundaries are settled. Next selection
recommended: EVD-CON; publication and implementation remain separate approvals.
