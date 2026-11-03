---
status: accepted
---

# Preserve tentative identities and unresolved locations

Every sighting has its own observation identity. Fixed spatial/time/quality rules may associate observations into tentative person hypotheses, retaining membership history and conflicts and reconsidering associations after pose revisions. Appearance re-identification and simulator person IDs are outside online association. A possible person is not a confirmed unique survivor.

Keep detections when tracking, depth or alignment is unavailable, but expose their locations as unresolved; never silently reuse a stale pose. Map resets create new sessions requiring explicit mission-frame alignment. Location-dependent adaptations must respect degraded memory. This preserves useful evidence while keeping failures and ambiguity visible instead of inventing confident coordinates or identities.

Source: [Q31–Q32 and Q37](../decisions/grilling-record.md).
