---
status: accepted
---

# Share mission-frame observations without collaborative SLAM

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Each UAV runs independent SLAM with unique vehicle, namespace and map-session identities. Use an explicit, documented initialization/alignment procedure to express observations in one metric mission frame; record its error and handle camera extrinsics and ROS/PX4 frame conversions. Continuous alignment to evaluator truth and collaborative map merging are outside this design.

Later three-UAV coordination uses central task ownership, predefined sectors and verified route/altitude separation rules. OpenClaw may request priorities, revisits or reassignment within authorization; deterministic coordination checks them. This retains shared reconnaissance without adding collaborative optimization, learned swarms or general collision avoidance. Three concurrent UAVs still require measured resource and integration acceptance.

Source: [Q15 and Q36](../decisions/grilling-record.md).
