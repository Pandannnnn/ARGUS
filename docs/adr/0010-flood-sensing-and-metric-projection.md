---
status: accepted
---

# Use a static flood scene and common stereo geometry

Begin later perception work with a bounded outdoor flood scene, stationary persons on rooftops or raised dry surfaces and daylight imagery. Defer fluid dynamics and drifting targets. Standardize stereo RGB plus IMU sensing across UAVs and comparisons; RGB-only restricts the person detector, not every localization sensor.

Use one camera's RGB detections and a common calibrated stereo-depth/projection procedure independent of the selected SLAM reconstruction. Retain pixel/depth evidence, timestamps and calibration. Store a 3D observation estimate and use its horizontal component for search/revisit planning. Reject or flag ambiguous depth rather than assuming all persons lie on a single water/ground plane. The depth-selection rule and corresponding evaluation reference must be established in pilots and then frozen.

This trades calibration and compute work for metric geometry that can represent elevated targets. Conclusions remain limited to the configured scene, sensing and visibility conditions.

Source: [Q12–Q14, Q18 and Q37](../decisions/grilling-record.md).
