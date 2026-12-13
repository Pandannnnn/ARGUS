---
status: partially-superseded
superseded_by: 0025-visual-inertial-pipeline-comparison.md
---

# Revise derived locations from corrected historical poses

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Keep observation evidence immutable, including capture-time pose references and map-session identity. Corrected historical poses create versioned location estimates and membership changes; retain prior results and the reason for revision. One common memory-revision procedure handles every admitted SLAM pipeline. This auditability is needed to measure correction behavior without introducing a full event-sourcing framework.

Adapters must expose consistent corrected historical-pose snapshots and explicit anchor culling/reset behavior. A latest `map → odom` transform alone cannot represent arbitrary historical pose-graph corrections. Target RTAB-Map first and ORB-SLAM3 second, with reliable history export and common-contract verification as admission gates. **The pair is provisional** until both gates pass; differences in internal IMU use must remain visible in the pipeline comparison.

Source: [Q19–Q20 and Q35](../decisions/grilling-record.md); [spatial-memory contract](../spatial-memory.md).

Owner clarification during publication, 2026-11-03: the two-method target is the initial comparison scope, not a permanent upper limit. Additional pipelines require the same admission gates and an explicit later task scope.

The candidate order above is historical: [ADR 0025](0025-visual-inertial-pipeline-comparison.md) supersedes it. [ADR 0026](0026-causal-pose-history-and-initialization.md) refines historical reconstruction, causal availability, covariance and initialization/reset semantics. Evidence preservation and one common memory procedure remain accepted.
