---
status: superseded by ADR-0018
---

# Validate pretrained detection and defer VLM development

M1 uses reports and structured mission state: it requires no person detector, VLM image reasoning, image annotation, training-dataset preprocessing or model training. Later M2 validates a pretrained RGB person detector on rendered aerial flood views before assuming adequacy. Detector inference, optional VLM image interpretation and SLAM-based coordinate estimation are separate responsibilities.

Any later image preparation or fine-tuning needs measured development-scene evidence and a separately approved scope. Freeze the detector's weights, preprocessing, thresholds and configuration before formal SLAM comparisons. Optional VLM interpretation may describe selected images; it is not an approved training deliverable or a substitute for metric coordinates. This protects the SLAM research question from an unnecessary second model-development project while keeping poor rendered-person detection an explicit feasibility risk.

Source: [Q21–Q22 and the dataset clarification after Q42](../decisions/grilling-record.md).

Historical decision retained. [ADR 0018](0018-required-vlm-and-fine-tuning.md) now requires later VLM integration and tuning; M1 exclusions remain unchanged.
