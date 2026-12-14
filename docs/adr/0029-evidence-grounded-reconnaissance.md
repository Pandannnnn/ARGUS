---
status: accepted
---

# Study evidence-grounded reconnaissance decisions

The owner approved [Q1–Q40 and the complete #180 contract](../decisions/evidence-research-contract.md)
on 2026-12-13. The research question now concerns decisions under incomplete or
conflicting public reports and UAV observations, rather than SLAM effects on
person-location memory. Existing code, accepted evidence and earlier rationale remain.

Compare ordinary OpenClaw, evidence-grounded ARGUS and a rule-based coordinator
under shared evidence, perception, action and safety policies. ARGUS combines
explicit evidence records, backend-enforced comparability/use constraints and
semantic assessment; add a structure-only offline ablation. Begin with one UAV,
stationary people at named outdoor flood sites, and qualified fixed existing
models. No SLAM, mandatory fine-tuning or precise person localization is required
by this study. Fixed PX4 estimated navigation is the candidate capture/site basis,
subject to a separately approved replacement contract and actual validation.

This trades localization-method breadth and model development for a bounded test
of evidence reconciliation and decision quality. Both Mac and Windows must support
local perception and the functional workflow; qualify each actual profile, then
freeze one primary formal profile and a smaller replication on the other. This is
a feasibility requirement, not a current performance claim.

## Supersession boundary

For the **new study**, this decision supersedes:

- ADRs 0001, 0008–0012 and 0025: SLAM comparison, multi-UAV study scope and precise
  person-coordinate/association requirements as research prerequisites. Their
  historical implementation contracts and findings remain valid records.
- ADR 0026: initialization-only external anchoring as a constraint on the new
  no-SLAM navigation path. Continuous estimated PX4 state may supply capture
  poses after qualification; it is not simulator truth or a claim of GNSS-denied
  autonomy. Stable references, causal availability and explicit uncertainty remain.
- ADRs 0018 and 0021: mandatory training/fine-tuning before a final artifact can be
  selected. Public-data provenance, split integrity and empirical qualification
  remain required; existing pretrained stand-ins are not automatically admitted.
- ADRs 0015, 0022 and 0027: the old SLAM RQ1–RQ3 treatment, measures and milestone
  sequence. Shared offline snapshots, diverging interactive trajectories, frozen
  policies and evaluator isolation remain applicable.
- ADRs 0019 and 0028: one NVIDIA reference laptop and its numeric resource gate as
  the required deployment/qualification profile for the new study. Their recorded
  limits and prohibition on using non-admitted stand-ins as evidence still stand.

It preserves mission authority (0003–0005), persistence/evidence ownership,
durable synchronization, container development (0024), and actual integration
acceptance (0016). This supersession does not rewrite live implementation issues
or modify existing runtime behavior. The old SLAM interface still governs old
SLAM runs until individually scoped changes are approved.

## Gates and consequences

Follow the [checking protocol](../research/evidence-checking.md) and
[experiment plan](../experiment-plan.md). Preserve original evidence, uncertainty,
lineage and assessment versions; keep evaluator truth out of online decisions.
One independent human annotator uses a frozen rubric, with the resulting
reliability limitation reported. Quantitative thresholds, models, sample sizes,
resource budgets and analysis settings require development pilots and approval
of a frozen protocol before held-out trials. No successful research result is
promised. Issue #180 authorizes documentation/planning only.

## Implementation boundary (#182)

Owner-approved EVD-CON on 2026-12-13 adds [data contracts and fixtures](../evidence-contracts.md) only. Their intrinsic consistency validation does not qualify perception, establish semantic truth or change existing SLAM-dependent runtime runs. Expected fixture labels stay evaluator-only; checker execution and RQ1 measurement belong to separately approved #183. This implements the accepted evidence boundary without widening mission authority or the research scope.

## Development checker boundary (#183)

Owner-approved on 2026-12-13 (Q2/Q3): implement a backend-owned offline pair checker, bounded existing-gateway semantic calls and failure-aware scoring on synthetic structured inputs. Deterministic gates precede semantic inference; unresolved required checks cannot be overridden. The explicit synthetic-development exception treats counts/coverage as stipulated premises and never admits a real unqualified perception model. The scorer separates developer-provisional and declared independently reviewed labels. This operationalizes the existing hybrid decision, without changing flight authorization or replacing the formal qualification/freeze gates.

## Milestones (amended 2026-12-14)

The owner re-planned the milestones for this study on 2026-12-14 ([#206](https://github.com/Pandannnnn/ARGUS/issues/206)): M3 evidence checking (offline RQ1–RQ2), M4 grounded interactive reconnaissance with one UAV on Mac and Windows, and M5 pilot, freeze and formal evaluation. The previous SLAM, multi-UAV and fine-tuning scope moved to a Deferred milestone. This sequences the gates above; it does not change the decision or its supersession boundary.
