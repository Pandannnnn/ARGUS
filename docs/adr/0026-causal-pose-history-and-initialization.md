---
status: accepted
---

# Normalize causal historical poses and initialization-only alignment

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Owner-approved on 2026-11-25 through [Q6, Q9–Q10 and Q12–Q13](../decisions/slam-plan-revision.md). This supplements ADRs 0008–0012 and makes the [common SLAM interface](../slam-interface.md) the planned adapter contract.

Retain stable capture-pose references namespaced by UAV, estimator instance and map session. A primary adapter supplies consistent corrected historical snapshots, explicit status/reset/merge/rebase behavior and actual pose/correction availability times. Reconstruct intermediate capture poses only by a documented rule using retained relative transforms and corrected native anchors, with validated translation/rotation and induced person-location errors. Native keyframe selection cannot determine which images become observations.

Use a fixed startup motion/window and permitted sensor-derived PX4 navigation reference to establish one metric mission frame. Audit estimator aiding provenance; direct simulator poses, spawn coordinates and truth topics are excluded. Different PX4 local origins need explicit common-reference conversion. For gravity-aligned maps, estimate yaw/translation without scale fitting and preserve the measured initialization error. Freeze external alignment; never refit later SLAM trajectories to PX4 or evaluator truth. *(Amended 2026-12-10: the window and its references are fixed, and corrections inside the window re-fit the alignment as a new linked version; see below.)* This is navigation-assisted initialization, not evidence of GNSS-denied autonomy.

A disconnected reset starts an unresolved session until native relocalization/merging reconnects it; primary trials supply no fresh external anchor. A pure change of coordinate basis may update transforms mathematically with provenance. This must preserve unchanged mission geometry and must not cancel genuine localization corrections.

Apply common projection/revision/association rules. Native covariance is retained diagnostically and unavailable when absent; primary association uses common geometry/time/quality rules. Keep original evidence and prior estimates, publish coherent memory revisions, and identify the revision each agent decision read. Final optimized results remain distinct from the online information actually available.

Tradeoff: adaptation and validated reconstruction are required rather than assuming equivalent native interfaces. See [PX4 local-position fields](https://github.com/PX4/px4_msgs/blob/release/1.17/msg/VehicleLocalPosition.msg), [Gazebo bridge provenance](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/src/modules/simulation/gz_bridge/GZBridge.cpp) and [source assessment](../research/slam-selection.md). These are planned semantics, not tested adapters.

## Amended (2026-12-10, #91 and #99)

Owner decisions on #91 (ORB-SLAM3 integration) and #99 (VINS-Fusion integration), recorded here on 2026-12-11 by #170 (ADR reconciliation). They make the startup window concrete and change what "freeze" means. Everything else above stands.

- **The startup window** is the **10 s starting at the later of the estimator's IMU initialization and takeoff**. If the estimator has not initialized within **30 s of takeoff**, the flight has no alignment and its positions stay unresolved. The fit uses run inputs only (the PX4 local position recorded in the run), yaw and translation only, no scale. Both primary pipelines use the same window.
  - The first rule, from initialization to the end of the takeoff climb, was empty on 5 m flights: ORB-SLAM3 initialized after the climb. The owner changed it to the first 10 s after initialization ([decision, 2026-12-06](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7458696865)).
  - VINS-Fusion initializes on the ground, 22 s before takeoff, so that window held no poses. The start became the later of initialization and takeoff ([decision, 2026-12-10](https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7577919249); [on #91](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7577919842)).
- **Re-fit after corrections inside the window, as new versions.** "Freeze" now applies to the window and its PX4 references, not to the first fit. Whenever a revision batch corrects the poses of captures inside the window, the alignment is re-fitted from the same window and the same references, against the corrected poses.
  - Each re-fit is a new alignment version, linked to the revision that caused it, still from run inputs only, yaw and translation only, no scale.
  - Earlier versions, and projections already made with them, stay recorded as they were. Reprojecting dependent observations is #102.
  - Nothing outside the window is fitted to PX4 or evaluator truth, so later trajectories keep their own corrections, and initialization stays the only external anchor.
  - Why: ORB-SLAM3's inertial BA 2 corrects the window's own poses after the window closes. The alignment frozen from the uncorrected poses put camera heights at 7.7–8.4 m on a 5 m route ([decision](https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7578228022), [same on #99](https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7578227279), [evidence](../evidence/m2-slm01.md)). With the re-fit, #91's two-lap replay wrote 43 versions, and #101's live run 24.

Tradeoff: the alignment is a versioned quantity. Every projection records the version it used, and causal scoring uses the version available at the time (#100).
