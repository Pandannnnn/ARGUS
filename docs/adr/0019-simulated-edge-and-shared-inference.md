---
status: accepted
---

# Model vehicle-local software with shared inference

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Each simulated UAV owns independent identities, observations, storage and queues. A shared local model worker may serve them while remaining outside the modeled ground-link failure. This reduces duplicated model storage while making shared-resource contention part of measured simulation conditions. Physical edge-device latency, power and thermal behavior remain unverified.

Source: [approved revision](../decisions/vlm-plan-revision.md) and [Q1–Q22](../decisions/vlm-grilling-record.md), 2026-11-03.
