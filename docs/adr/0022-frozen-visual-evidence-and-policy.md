---
status: accepted
---

# Control visual evidence separately in replay and interactive trials

Generate and save detector/VLM outputs once per recording for controlled SLAM replay. Reuse those visual outputs with each pipeline’s own poses and the common projection/revision procedure. Interactive missions run actual inference under fixed model, prompt, preprocessing and queue/selection policies. Record timing, missing outputs, failures and resource contention. Replay excludes live visual-compute cost and does not prove adaptive mission performance.

Source: [approved revision](../decisions/vlm-plan-revision.md) and [Q1–Q22](../decisions/vlm-grilling-record.md), 2026-11-03.
