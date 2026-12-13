---
status: accepted
---

# Compare SLAM effects on memory and planning with fixed flight localization

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


ARGUS studies how configured SLAM pipelines affect person-location memory and reconnaissance while external policies remain fixed. Compared SLAM poses supply observation projection, memory revisions and search/revisit context. PX4 uses a separate fixed flight-localization configuration across comparisons. Integrating compared SLAM output into PX4 would add flight-estimation failure mechanisms and require a different study scope.

Simulator target/pose truth is evaluator-only: it must not supply online detections, person identities, memory corrections or agent decisions. A documented initialization reference and fixed navigation sensors may be used consistently under the approved frame/navigation assumptions. Report this as a simulated pipeline comparison; it does not establish SLAM-dependent or GNSS-denied flight capability, or an agent-versus-rules advantage.

Source: [Q11, Q15, Q19 and Q41](../decisions/grilling-record.md).
