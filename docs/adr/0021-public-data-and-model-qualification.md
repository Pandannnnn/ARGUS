---
status: accepted
---

# Qualify public data and fine-tuning before model selection

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Admit dataset releases only after checking task coverage, intended-use terms, provenance, overlap and split integrity. Supplement suitable data with bounded human-reviewed crop/context instruction examples; reserve formal evaluation scenes. Require reproducible tuning, artifact reload and held-out comparison against the pretrained baseline. Choose one qualified artifact for the SLAM study; improvements and laptop feasibility are not assumed.

Source: [approved revision](../decisions/vlm-plan-revision.md) and [Q1–Q22](../decisions/vlm-grilling-record.md), 2026-11-03.
