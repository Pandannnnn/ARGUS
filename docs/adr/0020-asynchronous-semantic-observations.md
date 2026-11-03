---
status: accepted
---

# Append semantic annotations without changing geometry ownership

Capture detector/pose/depth evidence immediately and append validated VLM descriptions asynchronously, preserving image identity, capture time, raw response and model/prompt provenance. Keep pending/completed/failed/skipped states. Pose corrections reproject coordinates without rerunning descriptions; geometric/time/quality rules own association. Semantic conflicts may inform inspection proposals but cannot independently merge hypotheses, move coordinates or alter detector confidence.

Source: [approved revision](../decisions/vlm-plan-revision.md) and [Q1–Q22](../decisions/vlm-grilling-record.md), 2026-11-03.
