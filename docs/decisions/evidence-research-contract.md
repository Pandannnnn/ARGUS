# Evidence-grounded reconnaissance — approved research contract

Status: owner-approved planning/documentation contract, 2026-12-13, for
[issue #180](https://github.com/Pandannnnn/ARGUS/issues/180). The active-session
interview settled Q1–Q40, including the amended single-annotator and Mac/Windows
requirements. The owner accepted the complete contract with “Yes, this captures
our shared understanding.” This records session approval, not a comment posted by
the owner. It authorizes the documentation PR and recording this contract in #180;
it does not authorize runtime implementation or merging.

The operational procedure is in [the checking protocol](../research/evidence-checking.md),
with [evaluation](../experiment-plan.md), [ADR 0029](../adr/0029-evidence-grounded-reconnaissance.md)
and [the current plan/disposition proposal](../../planning/evidence-revision.md).

## Research objective

How does evidence-grounded integration of publicly available disaster reports and
UAV visual observations affect the reliability and effectiveness of decision-making
in agentic disaster reconnaissance?

1. How accurately can ARGUS identify agreements, contradictions, and uncertainties
   between publicly available disaster reports and UAV visual observations?
2. To what extent does evidence-grounded reasoning improve the accuracy and
   appropriateness of reconnaissance decisions compared with conventional,
   unstructured agentic reasoning?
3. How does evidence-grounded decision-making affect target verification,
   unnecessary revisits, and mission completion time under incomplete or
   conflicting information?

The proposed contribution is the explicit hybrid checking procedure and its measured
effects. Distinction from Ji et al. LLM-CRF and SocialDrone must be grounded in their
actual methods; comparison with two papers does not establish global novelty.
Positive results are not an acceptance requirement: null effects, failures and
quality/cost tradeoffs remain valid findings.

## Initial scope and supporting infrastructure

- **Q1:** SLAM is not required in the new experiments. Retain existing code/results
  as historical work; removal from the new study does not authorize deleting them.
- **Q2, provisional initial scope:** one UAV, person presence, reported counts and
  named-site verification. No inferred injury, medical urgency or inability to
  escape based on person detection alone.
- **Q3:** the intervention is a hybrid procedure: explicit evidence records,
  deterministic comparability/evidence-use checks, semantic assessment and
  evidence-linked recommendations. It is more than an advisory prompt checklist.
- **Q4:** use qualified, fixed existing models. No training from scratch or mandatory
  fine-tuning. Model development is not the experimental contribution.
- **Q5:** named-site granularity, without a research requirement for precise
  individual-person coordinates.
- **Q30:** fixed PX4 estimated navigation state, capture-time synchronization,
  camera calibration and a predefined site catalog are the candidate operational
  localization basis. Validate coordinate conventions and site matching; retain
  unresolved matches and uncertainty. Simulator truth stays evaluator-only.
  Existing fleet telemetry is not itself a validated camera-pose/coverage solution;
  the SLAM-dependent run/observation contracts need an explicit replacement.
- **Q36:** daylight flood scenarios with stationary people at named outdoor sites.
  Vary information quality: conflict, occlusion, incomplete counts, stale reports,
  ambiguous sites, copied reports and perception failures. Do not generalize the
  results to untested moving-target, weather, rescue-operation or GNSS-denied cases.

## Inputs, corpus and availability

- **Q6:** synthetic development cases; a frozen genuine public-report collection
  in formal evaluation, with adaptations explicitly distinguished.
- **Q7:** all coordinators receive equivalent visual evidence from the same fixed
  perception pipeline; retain the original images for inspection/evaluation.
- **Q11:** shared report-claim extraction supplies the original report and extracted
  fields to every configuration. Extraction does not verify the report. Preserve
  extraction mistakes and measure them rather than providing oracle claims.
- **Q14:** track source lineage, copied reports and common image/capture derivation.
  Unknown independence remains unknown. No learned source reputations or invented
  numerical trust scores in the initial study.
- **Q20:** retain event time, capture time, receipt/availability time and temporal
  uncertainty. Use shared prespecified comparability/freshness rules. A later
  observation does not automatically contradict an earlier event assertion.
- **Q28:** separate development/held-out data by case family, including copies,
  paraphrases and near-duplicate captures. Repeated model calls are not additional
  independent cases. Record source origins and transformations.
- **Q37:** preserve original public-report text/provenance and scenario mappings.
  Adapted scenarios are constructed tests, not verification of historical events.
  Freeze mappings before evaluation and avoid transformations favoring a condition.
- **Q40:** use the same evidence availability, retrieval and history-selection policy
  across conditions. No privileged observations, human labels, intended correct
  actions, injected-error labels or answer-revealing transformation metadata enter
  coordinator inputs. Keep the full transformation trail separately for auditing.
  Different interactive trajectories can legitimately yield different later views.

## Checking procedure and evidence semantics

- **Q8:** assess person presence and reported count separately. Visible counts
  establish a supported minimum unless stronger evidence establishes the total.
  Do not sum frames without evidence of distinct people; person identity tracking
  is not an initial research requirement.
- **Q9:** explicit site-inspection records exist even without detections, retaining
  capture time, viewed area, visibility, sensor and processing status. Keep them
  distinct from person sightings. Missing sightings alone do not establish absence.
- **Q10:** claim–evidence relationships are supports / contradicts / insufficient,
  with evidence references, brief justifications and separate uncertainty reasons.
- **Q12:** target verification needs relevant qualifying UAV inspection evidence.
  Report agreement can justify investigation but not replace visual verification.
  The original claim's assertion is not independent corroboration of itself.
- **Q13:** backend-owned tools enforce claim-specific comparability and permitted
  evidence-use constraints for ARGUS. The LLM performs semantic assessment within
  those constraints, retaining failed/unresolved checks. Valid references and
  structured output do not establish semantic truth.
- **Q15:** aggregate claim states are supported / contradicted / disputed /
  unresolved. Preserve simultaneous supporting/conflicting evidence. New evidence
  creates a new assessment version; retain earlier assessments and the versions
  used by recommendations. These states are evidence assessments, not guaranteed
  world truth.
- **Q19:** absence and exact-total-count assessments require stronger coverage,
  visibility and processing-quality evidence than positive presence/minimum count.
  Partial views leave stronger claims unresolved; even qualifying negative evidence
  remains fallible. Select quantitative criteria through the pilot.
- **Q32:** uncertain, unsupported, invalid and failed perception results are explicit.
  Do not turn model failure into absence or force a confident semantic answer.
  Log bounded retries and actual outputs. Existing non-admitted stand-ins remain
  excluded from decisions until an approved qualification contract is satisfied.

## Experimental conditions and action control

Three main conditions:

1. Ordinary OpenClaw coordinator, allowed to reason normally but without mandatory
   reconciliation; do not instruct it to ignore contradictions.
2. Evidence-grounded OpenClaw / ARGUS with the specified procedure and enforcement.
3. Rule-based coordinator using its own predefined matching and decision rules,
   without ARGUS's semantic conclusions or evaluator answers.

- **Q17:** add an offline structure-only ablation with a comparable response format,
  omitting the mandatory checking procedure/enforcement. Keep the three main
  conditions for interactive trials initially.
- **Q18:** equal bounded actions: inspect a site, obtain another view/revisit, defer,
  escalate to the operator, recommend ending. Deterministic mission machinery
  constructs and validates routes; no unrestricted model flight commands.
- **Q26:** same model/version and common total per-decision resource ceilings for
  LLM conditions, with actual calls, tokens and latency recorded. Equal ceilings
  are not equal expenditure. Rule-based execution has no artificial delay/calls.
- **Q29:** one prespecified operator approval/intervention protocol, common flight
  safety and authorization, no condition-specific coaching or tactical repair.
  Retain rejected requests, interventions, delays and technical failures.
- **Q34:** decisions at discrete checkpoints between completed inspection tasks.
  Queue information arriving during a task for the next checkpoint. The active
  flight follows its approved task and existing operator/PX4 safeguards. No
  agent-driven midflight replanning in the initial experiment.
- **Q39:** mandatory reconciliation guards are the ARGUS treatment, not a shared
  repair mechanism for baseline outputs. Shared flight authorization, safety and
  minimum action interface remain common. Retain poor recommendations and their
  consequences. Rule-based logic remains its own condition.

## Evaluation and success

- **Q16:** score original recommendations before operator correction/backend
  intervention; separately retain validation, operator response and executed action.
- **Q21:** mission ending and objective success are distinct. Prespecified scenario
  criteria can accept warranted escalation/unresolved outcomes but cannot reward
  premature false verification. Record resolved/unresolved targets, escalation,
  budget exhaustion and technical failure separately.
- **Q22:** judge revisit justification using the apparent information gap and
  reasonable expected information gain at decision time, not lucky discovery or
  lack of a discovery. Score justification and eventual outcome separately.
- **Q23, amended:** one independent human annotator with a predefined rubric and
  condition identities hidden where practical. No required LLM judge and no claim
  of inter-annotator agreement. Report the single-annotator limitation. Simulator
  truth scores world outcomes separately from evidence/decision judgments based
  only on available information. Allow multiple reasonable actions.
- **Q24:** RQ1 directly benchmarks the checker; do not force ordinary coordinators
  through its worksheet to obtain labels. RQ2/RQ3 compare coordinator conditions.
- **Q25:** fixed evidence snapshots for offline RQ1/RQ2; matched starting scenarios
  for interactive RQ3, whose later trajectories/evidence may diverge.
- **Q27:** primary RQ1 metric is macro-F1 over supports / contradicts / insufficient;
  primary RQ2 metric is acceptable original-recommendation proportion; primary RQ3
  metric is scenario-objective success within a fixed mission budget. Required
  supporting measures include evidence-reference correctness, false verification,
  coverage, unnecessary revisits, escalation and completion time. No opaque weighted
  aggregate that conceals tradeoffs. Separate mission/simulation, inference and
  operator waiting time, retaining unsuccessful runs.
- **Q33:** interactive trials use actual newly captured images and fixed real
  perception inference. No simulator labels/prewritten detections substitute for
  perception. Preserve errors/delays/failures. Cached visual outputs are for offline
  experiments.

## Platform feasibility and pilot gates

- **Q31, revised:** local perception and the functional workflow must be supported
  on Mac and Windows. Platform-specific native workers and qualified CPU fallback
  are allowed; remote perception is optional, not a hidden substitution for local
  support. Current CPU/CUDA workers and quantized configurations are not validated
  Mac support; MPS adaptation, model compatibility and workload fit require testing.
- **Q35:** full functional acceptance on both platforms. Choose one primary formal
  profile after feasibility testing and a smaller replication on the other. Report
  models, artifacts, backends, resources and timing by platform; do not pool unlike
  profiles or claim equivalent platform performance without evidence.
- **Q38:** a separate development pilot determines model qualification, platform
  feasibility, quantitative quality/coverage/freshness thresholds, decision and
  mission budgets, sample sizes, repeats, failures/timeouts and analysis settings.
  Obtain approval of the frozen protocol before held-out evaluation. Do not tune
  thresholds simply to make the preferred model pass. If no existing model or local
  platform arrangement meets requirements, return model/scope choices to the owner.

These empirical decisions are explicit future gates, not silently settled numbers
or performance guarantees. Any material change after protocol freezing requires a
new version and appropriate paired reruns.

## Deliverables for issue #180

Deliver one documentation/planning PR from current main:

1. A research-revision ADR and corresponding architecture/experiment-plan updates,
   documenting superseded assumptions while retaining historical decisions/results.
2. Glossary updates for settled claim, inspection and assessment concepts, without
   implementation details in definitions.
3. The evidence-checking contract, baseline/ablation interfaces, decision/evaluation
   rubrics, worked cases and pilot-to-formal protocol gates.
4. A current-plan/backlog disposition proposal, including #160 and affected SLAM,
   memory, model-training and evaluation work. Preserve older planning snapshots.
   Approval of this contract does not itself close or rewrite unrelated tickets.
5. A proposed sequence of bounded implementation issues: evidence/inspection
   contracts and fixtures; checker and offline evaluation; model qualification and
   local-platform feasibility; no-SLAM capture/site matching; interactive integration
   and formal evaluation. Refine boundaries against current code before publication.

Record this approved contract in #180 without impersonating a human approval
comment. Follow one issue/one scoped branch/one PR. The documentation PR updates
affected ADRs together as required by the standing ADR rule.

No runtime code, schema migrations, model/data downloads, training, flights,
deployment, destructive cleanup, automatic issue closures or merging is authorized
by this planning contract. Each subsequent implementation issue requires approval
of its bounded contract and relevant real integration checks.
