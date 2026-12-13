---
status: accepted
---

# Separate the M1 prototype from the full simulation study

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


The owner needs an initial OpenClaw/UAV integration before the complete thesis system. **M1 alone is the initial implementation**: automatic synthetic report ingestion → real OpenClaw proposal → authenticated operator approval → validation → one Gazebo/PX4 SITL UAV route and landing → dashboard telemetry and an inspectable run. Rejection must prevent dispatch and duplicate delivery must not create another execution.

The final simulation scope still requires OpenClaw, automatic approved-source monitoring, three concurrent UAVs, communication recovery, person observations, SLAM-linked memory revision and a two-pipeline comparison. M2–M5 contain that later work. Moving it later preserves the required deliverables while keeping the first integration testable. Physical deployment remains future work.

The one-week prototype goal was an owner target, not a verified estimate. Final thesis dates, available hours and formal trial counts were not supplied. Repository publication, this documentation amendment and milestone completion do not independently authorize implementation of the remaining backlog. M5 includes actual repeated comparisons and qualified results; thesis writing and defense remain separate.

Source: [recovered interview, Q1–Q4, Q19, Q22 and Q42](../decisions/grilling-record.md).
