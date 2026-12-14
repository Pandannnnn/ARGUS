# Evidence-grounded reconnaissance experiment plan

Owner-approved design for [#180](https://github.com/Pandannnnn/ARGUS/issues/180),
2026-12-13. Read the [full Q1–Q40 contract](decisions/evidence-research-contract.md),
[checking procedure](research/evidence-checking.md) and
[ADR 0029](adr/0029-evidence-grounded-reconnaissance.md). This defines planned
experiments, not implemented evaluators or demonstrated results. The previous
[SLAM protocol](slam-experiment-plan-historical.md) remains historical.

## Questions, comparisons and primary outcomes

The question is how evidence-grounded integration of public disaster reports and
UAV observations affects reliable and effective agentic reconnaissance decisions.
The full research questions retain the owner's wording in the contract.

| Question | Experiment | Primary outcome | Required supporting outcomes |
|---|---|---|---|
| RQ1: agreements, contradictions and uncertainty | Direct checker benchmark on frozen claim–evidence cases | Macro-F1 across supports / contradicts / insufficient | Per-label confusion, reference correctness, coverage, uncertainty reasons and extraction errors |
| RQ2: decision accuracy and appropriateness | Offline paired fixed snapshots, three main coordinators plus structure-only ablation | Proportion of original recommendations acceptable under the frozen rubric | False verification, unjustified assertions, validation failures, escalation, latency/calls/tokens |
| RQ3: target verification, revisits and time | Interactive matched starting scenarios, three main coordinators | Scenario-objective success within fixed mission budget | Target verification/false verification, coverage, unnecessary revisits, unresolved targets, escalation, completion/timeouts/failures and resources |

Three main coordinators are ordinary OpenClaw, evidence-grounded ARGUS and rules.
The offline ablation separates comparable response structure from mandatory
checking/enforcement. Do not force ordinary coordinators through the checker to
obtain RQ1 labels. No weighted composite may hide quality/cost tradeoffs.

## Corpus, conditions and leakage control

Use synthetic development fixtures and a genuine frozen public-report collection
for formal evaluation. Retain original text/source provenance and explicitly label
adapted sites, times, counts and scenario mappings. Constructed simulator truth is
not a finding about the historical disaster. Collect source/use permissions and
record transformations before freezing; no dataset download is authorized by #180.

Begin with one UAV, daylight flood scenes, stationary people at named outdoor
sites. Include agreement/conflict, partial/occluded views, incomplete counts,
staleness, site ambiguity, copied reports and processing failures. These are bounded
information-quality tests, not a moving-target or all-disaster performance claim.
Split by case family: copies, paraphrases and near-duplicate captures stay together.
Held-out cases cannot select models, prompts, rules or thresholds. Repeated calls
measure variability, not additional independent cases.

Shared report extraction retains mistakes and original text; no oracle parser.
Use the same frozen perception pipeline, availability/retrieval/history selection,
action menu, deterministic route machinery, safety checks and operator protocol.
Pin model/version and common total per-decision LLM resource ceilings, recording
actual expenditure. Rules have their own logic and no artificial LLM calls/delay.
ARGUS's mandatory evidence guards apply to ARGUS alone; common flight safeguards
cannot repair baseline semantic reasoning before scoring.

Offline comparisons share fixed evidence snapshots; caches omit live inference
cost and must say so. Interactive trials start from matched scenarios/seeds but
later actions and images can diverge. Use actual newly captured images and real
fixed perception, preserving errors, delays, failures and non-decisions. Queue
new reports until the next completed-inspection checkpoint. No agent-driven
midflight replanning. Randomize/counterbalance condition order under the frozen
schedule, standardize operator responses, and retain interventions/waiting time.

Online components cannot read simulator labels, person IDs, intended correct
actions, injected-error labels or answer-revealing adaptation metadata. Keep these
in evaluator-only sidecars with access/isolation checks. Operational capture/time,
site/visibility and provenance metadata remain available under shared rules.

## Human rubric and units of analysis

One independent human annotator uses a prespecified rubric; hide condition identity
where practical and record unavoidable disclosure. No required LLM judge. Report
the single-annotator limitation and do not claim inter-annotator agreement.

| Rubric | Judgment based on information available at the checkpoint |
|---|---|
| Pair relation | Does this evidence support, contradict or fail to settle this atomic claim at its site/time/scope? Verify cited references and uncertainty separately. |
| Acceptable original recommendation | Is the action within the shared menu, justified by available evidence and uncertainty, and consistent with the stated objective? Allow multiple reasonable actions. Missing/invalid outputs are retained under a frozen failure rule. |
| Target verification | Is the relevant presence/minimum/total claim backed by qualifying UAV inspection? Report agreement alone is insufficient. Premature confirmation and a correct guess without sufficient evidence are not rewarded as grounded verification. |
| Revisit justification | Was there an apparent gap and reasonable expected information gain when recommended? Score separately from whether it happened to discover anything. |
| Mission outcome | Apply the prescenario objective rubric; distinguish ending from success. Proper escalation/unresolved outcomes may be acceptable when specified, without rewarding false verification. |

Ground truth scores world outcomes separately from evidence-based judgments.
A reasonable decision can have an unlucky outcome; an unsupported decision can
be lucky. Retain the original recommendation before validation/operator repair,
then validation, human response and executed action as distinct stages. Define
RQ2 denominator and missing-output handling before formal evaluation so failures
cannot disappear from the acceptable-recommendation proportion.

For RQ1 retain atomic claim–evidence units nested in case families; for RQ2 retain
snapshot recommendations nested in cases; for RQ3 retain paired scenario trials.
Freeze aggregation, confidence intervals/statistical comparisons and repeated-call
handling from the pilot; do not treat correlated frames or repeated calls as
independent trials. Record numerator/denominator, per-case results and failure
counts as well as aggregate metrics. Report successful completion time alongside
timeouts/failures and success rate, never successful runs alone. Separate simulated
mission duration, inference/communication wall time and operator waiting time.

## Pilot and freeze gates

| Gate | Required evidence before advancing |
|---|---|
| Contract/fixtures | Typed record proposals, worked edge cases, comparability/use rules, label/action rubrics, baseline/ablation separation and truth-isolation checks |
| Perception/platform feasibility | Actual qualified existing model artifacts and processing failure behavior; local inference plus full workflow on both Mac and Windows, including coexistence with simulator/rendering |
| No-SLAM localization | Capture-time PX4 estimated position/orientation, calibration/extrinsics, time/frame/origin conversion, site matching and coverage validation; missing/ambiguous data remains unresolved |
| Development pilot | Empirical quality/negative-coverage/freshness thresholds, rules/prompts, decision/mission budgets, bounded retries/timeouts, model settings, sample/repeat counts and analysis plan |
| Owner-approved formal freeze | Versioned corpus/splits/mappings, rubrics, model/configuration hashes, hardware/runtime/resource settings, operator rules, order/seeds, primary metrics, missing/failure handling and analysis settings |
| Formal run qualification | Real scorer/isolation checks; fixed-snapshot comparability; actual-image interactive trials with original outputs, interventions and traceable manifests |

Native platform workers and qualified CPU fallback are allowed. Remote perception
is optional and cannot silently substitute for local Mac support. Current CPU/CUDA
flags and CUDA-placed quantized configurations do not establish Mac compatibility;
MPS is not currently implemented. Functional acceptance is required on both OSes,
with one primary formal hardware/model profile chosen after feasibility and a
smaller replication on the other. Report profiles separately, not pooled claims of
equivalent performance. If no existing model/profile qualifies, return scope/model
choices to the owner; do not lower gates until a preferred model passes.

No numerical thresholds or sample sizes are invented here. Material changes after
freezing need a new protocol version and appropriate paired reruns. Null effects,
failed trials and cost/quality tradeoffs remain valid findings. Keep datasets,
weights and generated media/results outside Git; retain required original evidence
for the experiment's declared audit needs and respect existing historical retention
records. This issue neither prunes old artifacts nor authorizes collecting new ones.
