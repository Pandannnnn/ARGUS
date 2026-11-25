---
status: accepted
---

# Normalize causal historical poses and initialization-only alignment

Owner-approved on 2026-11-25 through [Q6, Q9–Q10 and Q12–Q13](../decisions/slam-plan-revision.md). This supplements ADRs 0008–0012 and makes the [common SLAM interface](../slam-interface.md) the planned adapter contract.

Retain stable capture-pose references namespaced by UAV, estimator instance and map session. A primary adapter supplies consistent corrected historical snapshots, explicit status/reset/merge/rebase behavior and actual pose/correction availability times. Reconstruct intermediate capture poses only by a documented rule using retained relative transforms and corrected native anchors, with validated translation/rotation and induced person-location errors. Native keyframe selection cannot determine which images become observations.

Use a fixed startup motion/window and permitted sensor-derived PX4 navigation reference to establish one metric mission frame. Audit estimator aiding provenance; direct simulator poses, spawn coordinates and truth topics are excluded. Different PX4 local origins need explicit common-reference conversion. For gravity-aligned maps, estimate yaw/translation without scale fitting and preserve the measured initialization error. Freeze external alignment; never refit later SLAM trajectories to PX4 or evaluator truth. This is navigation-assisted initialization, not evidence of GNSS-denied autonomy.

A disconnected reset starts an unresolved session until native relocalization/merging reconnects it; primary trials supply no fresh external anchor. A pure change of coordinate basis may update transforms mathematically with provenance. This must preserve unchanged mission geometry and must not cancel genuine localization corrections.

Apply common projection/revision/association rules. Native covariance is retained diagnostically and unavailable when absent; primary association uses common geometry/time/quality rules. Keep original evidence and prior estimates, publish coherent memory revisions, and identify the revision each agent decision read. Final optimized results remain distinct from the online information actually available.

Tradeoff: adaptation and validated reconstruction are required rather than assuming equivalent native interfaces. See [PX4 local-position fields](https://github.com/PX4/px4_msgs/blob/release/1.17/msg/VehicleLocalPosition.msg), [Gazebo bridge provenance](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/src/modules/simulation/gz_bridge/GZBridge.cpp) and [source assessment](../research/slam-selection.md). These are planned semantics, not tested adapters.
