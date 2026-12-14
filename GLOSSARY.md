# ARGUS reconnaissance

ARGUS describes supervised disaster reconnaissance and the evidence used to revise possible-person locations. These terms distinguish authority, execution and uncertain observations.

## Missions and supervision

**Operator**:
The human who reviews missions, grants authorization and supervises reconnaissance.
_Avoid_: Agent approver

**Mission proposal**:
A suggested reconnaissance objective and requested limits that have not yet been authorized for execution.
_Avoid_: Flight command

**Mission envelope**:
The approved area, vehicles, task classes and operating limits within which reconnaissance may proceed.

**Authorization revision**:
The exact version of a mission envelope to which an operator's approval applies.

**Survey pattern**:
The deterministic route shape a mission flies inside its zone (lawnmower, expanding square, perimeter sweep, sector search or corridor scan), chosen with bounded settings from the zone's catalog and part of the authorized envelope.
_Avoid_: Agent-drawn route

**Task plan**:
A particular arrangement of work inside a mission envelope, subject to validation against that authorization.

**Execution**:
One identified attempt by an assigned UAV to carry out an authorized task plan.
_Avoid_: Proposal

**Ground-link interruption**:
Loss of communication between the ground coordinator and a UAV executor while its local flight-controller connection remains available.

## Person evidence and location

**Observation**:
One captured sighting of a possible person, together with the evidence and circumstances of capture.
_Avoid_: Confirmed survivor

**Observation estimate**:
A derived person-location estimate for an observation under a particular pose and projection revision.

**Person hypothesis**:
A tentative grouping of observations believed to concern the same person, with uncertainty and conflicts retained.
_Avoid_: Confirmed identity

**Spatial memory**:
The accumulated person observations, location estimates, tentative associations and their revision history.
_Avoid_: Vector memory

**Mission frame**:
The common metric coordinate reference in which the fleet's observation locations can be compared.

**Map session**:
One period of SLAM map continuity, whose connection to the mission frame must be established explicitly.

**Pose revision**:
A corrected estimate of a UAV's position and orientation at an earlier observation time.

**Unresolved location**:
An observation whose available depth, pose or alignment evidence does not support a usable mission-frame location. In a run with no SLAM the observation has no position source (`no_position_source`) and stays unresolved; no position is invented.

## Study scope

**Run configuration**:
The resolved system setup used for one recorded reconnaissance or evaluation run, distinct from a mission's authorization.

**Run profile**:
A reusable template for preparing a run configuration. Changing the template does not change earlier runs.

**Experiment profile**:
A versioned comparison specification that fixes external conditions, coordinator or estimator conditions, and the trial schedule.

**Initial implementation**:
The M1 supervised single-UAV report-to-execution workflow, distinct from the later full study.

**SLAM pipeline**:
A configured localization/mapping method and its input/adaptation choices admitted to the ARGUS comparison.

**Sensor replay**:
Evaluation of different SLAM pipelines using the same previously recorded sensor inputs.

**Interactive trial**:
A simulated reconnaissance run in which decisions affect later movement and observations.

**Evaluation truth**:
Simulator reference information reserved for measuring results independently of online reconnaissance decisions.

**Semantic annotation**:
An image-linked model description of visible surroundings and uncertainty, distinct from a measured location or confirmed identity.

**Context image**:
A wider view from the same capture as a candidate-person crop, showing the surroundings relevant to its description.

**Model qualification**:
Evaluation establishing whether a particular model artifact meets the declared task and operating requirements.


**Capture-pose reference**:
A stable observation-time pose identity that remains resolvable through historical corrections, native anchor removal and session events.

**Correction availability time**:
When a revised pose becomes usable by the online consumer, distinct from the earlier measurement time it corrects.

**Coordinate rebasing**:
An exact change of coordinate convention that preserves the mission geometry of unchanged evidence, distinct from a localization correction.

**Pipeline admission**:
Actual evidence that a configured estimator satisfies the required sensor, historical-pose, reset/reconstruction, common-memory and resource gates. Selection or installation is insufficient.

## Claims and inspection evidence

**Atomic claim**:
One assessable assertion about a site and relevant time, with presence and count assertions distinguished.
_Avoid_: Verified report

**Site inspection**:
A recorded attempt to observe a named site, including what was viewed, visibility, timing and processing state even when no person was detected.
_Avoid_: Sighting

**Evidence relation**:
An assessment that particular evidence supports, contradicts or is insufficient to settle a claim within its site, time and scope.
_Avoid_: Ground truth

**Claim assessment**:
The versioned supported, contradicted, disputed or unresolved state of a claim under its available evidence, with opposing evidence and uncertainty retained.
_Avoid_: Truth label

**Evidence lineage**:
The origin and derivation relationships among reports and observations, including copies and views from a common capture.

**Target verification**:
A claim-specific determination backed by relevant qualifying UAV inspection evidence, distinct from agreement among reports.
_Avoid_: Guaranteed truth

**Decision checkpoint**:
The boundary after an inspection task completes at which available evidence can inform the next reconnaissance recommendation.

**Original recommendation**:
The coordinator's proposed action and rationale before validation, operator correction or execution.

**Unnecessary revisit**:
A repeat inspection without a reasonable expected information gain given the information available when it was recommended.
