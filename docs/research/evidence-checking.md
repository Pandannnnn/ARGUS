# Evidence-checking procedure — approved design, not implemented

The [owner-approved #180 contract](../decisions/evidence-research-contract.md) and
[ADR 0029](../adr/0029-evidence-grounded-reconnaissance.md) govern this procedure.
Exact transport schemas, persistence migrations, endpoints and quantitative
thresholds belong to separately approved implementation/pilot issues.

## Records and ownership

| Concept | Required meaning and retained evidence | Owner |
|---|---|---|
| Public report | Original text, source/item identity, publication/event-time uncertainty, receipt/availability, provenance and retained source snapshot reference | Reports |
| Atomic claim | One assessable presence/count assertion, original text span, extraction version, named-site interpretation/ambiguity, relevant time and count qualifier | Reports |
| Site inspection | Attempted/observed site, captures and stable pose references, calibration, time/availability, viewed area and visibility, sensor/processing status, image and model references, including no-detection and failed inspections | Spatial Memory evidence use cases |
| Evidence relation | Claim and evidence references, supports/contradicts/insufficient, comparability outcomes, permitted use, uncertainty reasons and brief semantic justification | Backend checking use case |
| Claim assessment | Versioned supported/contradicted/disputed/unresolved state linked to all relevant relations, unresolved limits and availability cutoff | Backend checking use case |
| Recommendation | Original action/site, rationale, referenced evidence and assessment versions where applicable, request/response/configuration and resource timing | Coordinator through permitted tools; Missions owns authorization |

Keep checking behavior in an explicit capability/use-case slice; final module and
wire boundaries are an implementation decision. It must not move authorization
out of Missions or projection/revision out of Spatial Memory. Do not introduce a
new service simply for this research procedure. These records supplement person
sightings: an empty sighting list is neither an inspection nor proof of absence.

## Procedure at each decision checkpoint

1. **Freeze available inputs.** Resolve the run/checkpoint and availability cutoff.
   The shared extraction pipeline retains the report and atomic claim, including
   ambiguous site/time/count qualifiers and extraction errors. Retrieval and
   history selection use the same policy across conditions. Inspection outputs
   are from the same fixed qualified perception pipeline; original images remain
   auditable. Online inputs exclude evaluator labels and answer-revealing mapping.
2. **Retrieve candidate evidence and lineage.** Link reports, inspections and image
   derivations without assuming independence. Copies and crops of the same capture
   do not multiply corroboration. Unknown lineage remains unknown. Agreement among
   reports can prioritize inspection but cannot visually verify a target.
3. **Run deterministic comparability/use checks.** Resolve references and availability;
   check site match or ambiguity, capture/event-time compatibility, qualified model
   and sensor/processing status, field of view/coverage and visibility, and count
   scope. Return passed, failed or unresolved checks with reasons. Positive
   presence/minimum count requires less coverage than absence/exact total.
   Non-admitted, missing, stale, failed or ambiguous inputs cannot be promoted to
   stronger evidence simply because a semantic model supplies a confident answer.
   Numeric freshness, coverage and quality rules are pilot outputs, shared wherever
   the same policy is used, then frozen by protocol version.
4. **Assess semantics within the allowed use.** ARGUS's model labels each candidate
   claim–evidence relation supports, contradicts or insufficient, citing evidence
   and a concise justification. A failed/unresolved required gate yields insufficient
   for that use; failed evidence remains recorded. The backend rejects outputs that
   override use constraints, invent references or exceed the output contract. A
   bounded retry retains the first output and error; exhaustion remains failure,
   not absence or a forced answer. Reference validity does not prove semantic truth.
5. **Aggregate without erasing conflict.** Use eligible relations: supporting only →
   supported; contradicting only → contradicted; both → disputed; neither → unresolved.
   Retain insufficient relations and uncertainty alongside any supported state.
   Support from reports is distinguishable from qualifying UAV verification; a
   supported presence claim does not settle exact count. Never treat disputed as
   verified. Each update creates a linked assessment version and preserves what
   the original recommendation could see. Detailed target-verification policy must
   distinguish presence, minimum count and total count.
6. **Recommend a bounded next action.** Inspect a site, obtain another view/revisit,
   defer, escalate or recommend ending. Cite relevant evidence and unresolved gaps.
   Missing information can warrant another view or escalation; low expected gain
   can warrant deferral. End recommendation is separate from objective success.
7. **Preserve original output, then validate and supervise.** Score the original
   recommendation before backend/operator repair. Log checking refusals, mission
   validation, operator approval/rejection, executed tasks and consequences
   separately. ARGUS checking is the treatment, not a shared baseline repair path.
   All conditions retain the same flight authorization and safety checks; PX4
   controls flight. Queue reports arriving during a task for its next completed-task
   checkpoint. No agent-driven midflight replanning in this study.

## Evidence-use rubric and worked cases

These are conceptual fixtures, not measurements or numeric qualification criteria.
Assume relevant time/site and qualified processing unless a row says otherwise.
Assess each atomic claim separately; evaluator world truth is not a model input.

| Claim and available evidence | Relation/use and resulting interpretation | Reasonable recommendation(s) |
|---|---|---|
| “People are at school A”; two visible people in a partial view of A | Supports presence and minimum two; says nothing conclusive about total | Record presence verification within scope; inspect remaining area if count matters |
| “Exactly five at A”; only two visible, roof partly occluded | Insufficient for exact five; two visible is a lower bound, not a contradiction of five | Another view or escalation; do not mark five refuted |
| “At least five at A”; five separately visible in one qualifying view | Supports the lower bound; does not establish exact total | Verify minimum-five objective if that is the scenario objective |
| “Nobody at A”; a qualifying image shows one person | Contradicts absence; presence is supported | Preserve conflict and recommend a relevant follow-up |
| “People at A now”; an empty fully qualifying contemporaneous inspection | Can contradict presence within the frozen negative-evidence scope; remains fallible | Record scope/limits; resolve or escalate according to objective, not claim certainty |
| “People at A”; detector timed out and no boxes were returned | Insufficient, processing failed; not an empty qualified inspection | Bounded retry, another view or escalation |
| “People at A at 10:00”; empty view at 12:00 | Insufficient to refute the earlier event unless additional temporal premises justify comparison | Seek current verification; preserve original time |
| Report refers to “the school”; two catalog sites match | Insufficient site comparability, even with clear people at one school | Resolve site or escalate |
| Five reposts repeat the original claim; no UAV view exists | Record agreement/lineage but no independent visual verification | Prioritize investigation; do not count five independent confirmations |
| Two overlapping frames show two people each, identity unknown | Presence/minimum supported within each frame; cannot infer four distinct people | Obtain a suitable count view if total matters |
| Qualifying evidence both supports and contradicts the same claim at comparable time/scope | Disputed; retain both relations and versions | Another informative view or escalation |
| A report says “three injured/trapped”; image shows three people | Presence/minimum may be supported; injury/entrapment is outside initial claim scope | Do not infer medical urgency; escalate unsupported aspects |

Uncertainty reasons include site ambiguity, temporal mismatch, partial coverage,
occlusion, uncertain lineage, count ambiguity, unavailable pose/calibration,
non-admitted model, processing failure and unsupported semantic inference. Retain
multiple reasons; do not collapse them into an invented numerical trust score.

## Boundaries between configurations

All configurations receive the same reports, extracted claims, visual outputs,
operational metadata and availability policy. No condition receives ARGUS's
conclusions as shared input. The common minimum action interface contains an
action/site and rationale sufficient for validation and scoring; it does not
require every baseline to complete ARGUS's worksheet.

- Ordinary OpenClaw reasons normally with no mandatory reconciliation procedure.
- ARGUS uses the record/check/semantic/aggregation procedure and enforced use limits.
- Rules use frozen matching, abstention and action rules of their own; no hidden
  semantic ARGUS answer or evaluator truth.
- Offline structure-only uses a comparable structured response shape without the
  mandatory checking procedure or enforcement. Structure validity and semantic
  decision quality are scored separately.

Pin the same LLM artifact/version and total per-decision ceilings for LLM conditions;
log actual calls/tokens/time. Rule execution has no artificial inference work.
The pilot must freeze rule logic, prompts, tool contracts and retry behavior, not
only model names. RQ1 tests the checker directly; RQ2/RQ3 test coordinator outcomes.

## Research positioning

[Ji et al.'s LLM-CRF](https://arxiv.org/html/2511.04042v1) addresses translation of
operator intent into swarm tasks with perceptual grounding and closed-loop
verification. Human confirmation and structured plans alone are not ARGUS novelty.
[SocialDrone](https://www3.nd.edu/~sslab/pdf/infocom20.pdf) already combines public
reports, UAV verification and source reliability. ARGUS proposes to study explicit
claim reconciliation and decision quality when UAV evidence itself is incomplete
or fallible. The [evaluation protocol](../experiment-plan.md) tests this proposal;
comparison with these two papers does not establish a globally novel contribution.
A broader related-work review remains required before making that claim.

[FEVER](https://aclanthology.org/N18-1074/) supplies precedent for three-way
claim/evidence verification; its textual benchmark is not a ready-made UAV rubric.
Neither three labels nor a provenance record alone establishes research novelty.
