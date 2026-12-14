---
status: accepted
---

# Require VLM perception and fine-tuning after M1

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


M2–M5 require VLM descriptions and reproducible fine-tuning/evaluation. M1 remains unchanged. Training from scratch is future scope; a qualified pretrained artifact may win the before/after evaluation and be selected for formal SLAM trials. This supersedes ADR 0013’s optional-VLM direction without expanding M1. Start model admission with SmolVLM2-500M and retain SmolVLM-256M as a smaller alternative; adopt neither without task and coexistence evidence.

Source: [approved revision](../decisions/vlm-plan-revision.md) and [Q1–Q22](../decisions/vlm-grilling-record.md), 2026-11-03.

## Amended (2026-12-10, #93)

Owner decisions on #93 (pretrained VLM admission), recorded here on 2026-12-11 by #170 (ADR reconciliation). The requirement above stands.

- **No pretrained checkpoint was admitted in M2.** SmolVLM2-500M and SmolVLM-256M (the start pair above), MiniCPM-V 4.6, Qwen3.5-2B and Gemma 4 E2B all failed the owner's frozen screening criteria on the 40 owner-checked pairs, across three reply forms. Under the owner's rule of 2026-12-10, #93 closed as "none admitted". The admitted VLM now comes from the M3 path: #108 (VLM training data), #109 (VLM fine-tuning) and #110 (final VLM selection) ([decision](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7577676999), [closure](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7580676982), [evidence](../evidence/m2-vlm01.md)). A qualified pretrained artifact may still win in #110.
- **Fitting the reference laptop.** A checkpoint may be quantized (8-bit or 4-bit) to fit the 4 GB GPU, recorded as part of its configuration, and its answers may be constrained to the schema's vocabulary (forced-valid decoding) ([decision](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7577676999)).
- Until a model is admitted, M2 runs the labelled, non-admitted development models of [ADR 0028](0028-non-admitted-development-vlms.md).
