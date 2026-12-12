---
status: accepted
---

# Append semantic annotations without changing geometry ownership

Capture detector/pose/depth evidence immediately and append validated VLM descriptions asynchronously, preserving image identity, capture time, raw response and model/prompt provenance. Keep pending/completed/failed/skipped states. Pose corrections reproject coordinates without rerunning descriptions; geometric/time/quality rules own association. Semantic conflicts may inform inspection proposals but cannot independently merge hypotheses, move coordinates or alter detector confidence.

Source: [approved revision](../decisions/vlm-plan-revision.md) and [Q1–Q22](../decisions/vlm-grilling-record.md), 2026-11-03.

## Amended (2026-12-11, #162)

- **In-flight confidence filter.** During the flight, only first sightings whose detector confidence is at least a threshold set in the annotation settings (0.3) are sent to the VLM. Every detector candidate and sighting is still recorded exactly as before; the filter only decides what the VLM spends its in-flight time on.
- **After-landing catch-up.** Once the flight has ended, every first sighting that got no description in flight (filtered out, `queue_full`, `stale`) is described, highest detector confidence first, until all are done or the run ends. These are new requests with their own IDs and a distinct kind (`after_landing`), labelled as such in the worker's records, the API and the dashboard. In-flight records are not rewritten, and the results bind to the original capture through the late binding above, so the description is of the picture taken in flight.

Source: the settled requirements of [#162](https://github.com/Pandannnnn/ARGUS/issues/162), owner decisions of 2026-12-11.
