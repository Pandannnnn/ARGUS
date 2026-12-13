---
status: accepted
---

# Use replay and interactive trials for distinct research questions

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Compare two admitted SLAM pipelines using both identical recorded sensor inputs for localization/memory evaluation and interactive simulation for search, discovery, revisits and mission completion. Replay alone does not show adaptive mission performance. Record versions, scenes, seeds, sensor settings, actual model inputs/outputs, operator actions and failures; distinguish simulation time from wall processing/inference time.

Use separate development and evaluation scenes/seeds. After pilots, freeze the detector, projection, memory revision/association, agent context/configuration, coordination, scoring references, tolerances, failure handling and repetitions before formal runs. Unchanged agent code or temperature does not guarantee identical decisions. M5 must execute repeated comparisons and preserve traceable, appropriately qualified results, including failures and model/operator variability. Trial counts, thresholds and findings remain open until their evidence gates; training and conclusions are not M1 deliverables.

Source: [Q19, Q21, Q34 and Q41](../decisions/grilling-record.md); [experiment plan](../experiment-plan.md).

[ADR 0027](0027-replay-first-controlled-experiments.md) supersedes late-only replay sequencing: raw replay/RQ1 pilots start in M2; M3 qualifies cached-evidence memory replay; M5 still freezes and executes the full study. Existing frozen-policy and truth-isolation requirements remain.
