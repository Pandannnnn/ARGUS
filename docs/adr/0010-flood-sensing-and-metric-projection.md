---
status: accepted
---

# Use a static flood scene and common stereo geometry

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Begin later perception work with a bounded outdoor flood scene, stationary persons on rooftops or raised dry surfaces and daylight imagery. Defer fluid dynamics and drifting targets. Standardize stereo RGB plus IMU sensing across UAVs and comparisons; RGB-only restricts the person detector, not every localization sensor.

Use one camera's RGB detections and a common calibrated stereo-depth/projection procedure independent of the selected SLAM reconstruction. Retain pixel/depth evidence, timestamps and calibration. Store a 3D observation estimate and use its horizontal component for search/revisit planning. Reject or flag ambiguous depth rather than assuming all persons lie on a single water/ground plane. The depth-selection rule and corresponding evaluation reference must be established in pilots and then frozen.

This trades calibration and compute work for metric geometry that can represent elevated targets. Conclusions remain limited to the configured scene, sensing and visibility conditions.

Source: [Q12–Q14, Q18 and Q37](../decisions/grilling-record.md).

## Amended (2026-12-06 to 2026-12-10, #88, #92, #95 and #147)

Owner decisions recorded here on 2026-12-11 by #170 (ADR reconciliation). The common procedure above stands.

- **The development person reference and depth rule are selected and frozen.**
  - The reference is a *supported visible person-surface point*: the surface seen through one actual left-image pixel at that pixel's own disparity. It is not a foot, support point or body centre. The estimate keeps its height; revisits use its horizontal position ([grill on #88](https://github.com/Pandannnnn/ARGUS/issues/88#issuecomment-7350168717), [evidence](../evidence/m2-dpt01.md), [spatial memory](../spatial-memory.md)).
  - On 2026-12-06 the owner froze `sgbm-pilot-v1` with `supported-core-mode/v1`, before any held-out evaluation. A change needs a new config ID and an owner decision ([decision](https://github.com/Pandannnnn/ARGUS/issues/88#issuecomment-7457666301)).
  - On 2026-12-10 the owner approved, by that route, the successor `sgbm-pilot-v2` with `supported-core-mode/v2`. Left-border padding makes the first 48 columns searchable, and a sample at the search ceiling (≥ 47 px) is unresolved as too near instead of a wrong depth. v2 is the default for new runs; v1 stays pinned to reproduce earlier evidence ([grill on #147](https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7583630630), [outcome](https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7585284049), [evidence](../evidence/m2-dpt02.md)).
  - These are development freezes; M5 still freezes the formal protocol.
- **Live runs compute depth after the flight.**
  - The flight records both stereo topics, and the common procedure runs on that recording after landing. Beside ORB-SLAM3 the live receivers got about 8 of 20 images per second, so 31 of 68 regions had no stereo pair ([decision on #92](https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7582644342)). A complete live pair may still give depth in flight.
  - The sighting is recorded and synchronized at once as *depth pending*. Its depth joins later as a new estimate version, and earlier versions are kept ([grill on #95](https://github.com/Pandannnnn/ARGUS/issues/95#issuecomment-7591334901), decision 5).
  - The stereo images themselves are captured in flight, so [ADR 0020](0020-asynchronous-semantic-observations.md)'s "capture ... depth evidence immediately" still holds for the evidence; only the derived depth arrives later. The stereo recording is deleted once used.
- **Only airborne candidates become sightings.** Detector candidates outside the airborne survey window (on the pad before takeoff or after landing) are counted, not recorded as sightings. The window comes from the PX4 local position recorded in the run, never from simulator truth ([decision on #92](https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7582644342)). This bounds [ADR 0012](0012-tentative-person-identity-and-degraded-poses.md)'s "keep detections" by flight phase only: a sighting without tracking, depth or alignment is still kept, unresolved.
