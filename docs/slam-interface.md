# SLAM integration interface — planned

For the new evidence-grounded study, read [ADR 0029](adr/0029-evidence-grounded-reconnaissance.md)
for replaced research prerequisites and retained evidence/authority invariants.
This file retains the historical design and existing runtime contract; the new
no-SLAM capture/site path is not yet implemented.


Status: owner-approved design. The normalized records below exist as versioned contracts in `packages/contracts/src/argus_contracts/observations.py` (M2-OBS01, #84). Their transport and the first adapter exist since M2-VIN01 (#99); see *Transport* below. Spatial Memory reads them from an adapter's run folder since M2-OBS02 (#92), and the per-UAV observation journal synchronizes them live since M2-SYN01 (#95). [ADR 0025](adr/0025-visual-inertial-pipeline-comparison.md) selects the treatment; [ADR 0026](adr/0026-causal-pose-history-and-initialization.md) defines history/alignment semantics. The requirements below are the source for those contracts and their transport.

SLAM is optional for configured runs since #190 (M2-OPT; [ADR 0023](adr/0023-run-configuration-and-mission-authority.md), amended): a run profile may select no SLAM, the default for new profiles. Such a run has no adapter and none of these records. Its sightings have no position source and are recorded unplaced (`no_position_source`), and the executor journals PX4's local position for the airborne gate only, never as a capture pose. When a run selects a SLAM configuration, everything below applies unchanged.

## Small adapter interface

Each adapter declares capabilities/configuration and produces pose samples, coherent historical revision batches and session/status events. Runtime instrumentation records performance. Spatial Memory consumes only these normalized records and immutable observations; it does not branch on ORB/VINS/Kimera names.

| Record | Required information |
|---|---|
| Metadata/configuration | Schema/run/UAV/producer/estimator-instance IDs, event ID, durable sequence, pipeline/upstream/wrapper/config hashes, clock identity, simulation capture time and aware wall receipt time. |
| Pose sample | Stable capture-pose ID, map-session ID, timestamp, translation/orientation, units and transform direction, parent/child frames, camera/body convention/extrinsics, validity/tracking status, pose revision and availability time. |
| Historical revision | Session, monotonic revision/predecessor, coherent snapshot/batch ID, affected stable poses/anchors, corrected transforms, correction availability time, cause/provenance and reconstruction references. |
| Tracking/session event | Initializing/tracking/degraded/lost/unavailable state with mapped native reason; reset, disconnect, reconnect/merge and exact coordinate-rebase information. |
| Capabilities | Operational historical corrections required for primary admission; native keyframe/loop/covariance support separately declared as native, adapter-derived or unavailable. |
| Measurements | Wall processing time, capture-to-pose availability, correction delay, queue/drop/late status and CPU/RAM/GPU/VRAM observations with measurement method. |

An unsupported optional field is unavailable, never a fabricated zero covariance, synthetic loop closure or implied confidence. Native keyframe IDs supplement ARGUS identities; indices/timestamps alone cannot survive ID reuse and resets. A loop event is diagnostic; revision batches specify what geometry changed. Distinguish uncertainty of the latest local estimate from uncertainty of globally corrected historical states.

### Transport (M2-VIN01, #99; shared with #91)

Owner decision for #91, which #99 shares: ROS 2 topics through a small ARGUS message package, plus an append-only JSON-lines log of the same records in each run folder.

- `runtime/ros2_ws/src/argus_slam_msgs`: `SlamRecord` carries one record as the JSON of its contract model (the JSON Schemas in `packages/contracts/schemas/` stay the only schema), with routing copies of its type, durable sequence, UAV, estimator instance, map session and simulation time. Topics: `/<uav>/slam/records` (reliable, every record in sequence order) and `/<uav>/slam/declaration` (latched).
- `records.jsonl` in the run folder: one envelope per line with the same fields and the record itself, opened append-only.
- `runtime/ros2_ws/src/argus_slam`: `argus_slam.common` builds the records, writes the log and publishes them, and holds the estimator-neutral reconstruction rule (`anchor_relative_odometry/v1`), startup alignment and history-admission check. Estimator adapters live beside it (`argus_slam.vins_fusion`, `argus_slam.orbslam3`); nothing in `common`, the contracts or the message names an estimator.
- An estimator whose map changes basis (ORB-SLAM3's inertial initialization rotates the whole map) publishes each basis as its own map frame (`…/map_s<session>_b<basis>`) and a `rebase` event with the exact transform. Admission and the online startup alignment (`argus_slam.common.aligner`, #91) compare poses through those links, so a pure rebase is never counted as a correction.

## Pose history and observations

Choose detector/depth/VLM inputs using the common frozen sensor-time/image policy independently of native keyframes. Retain the capture pose's native-anchor associations, frame-relative transforms, calibration and reconstructive evidence. Prefer native corrected capture poses. If only corrected anchors are available, use a pinned reconstruction rule; nearest-keyframe substitution or one latest map-to-odom transform is insufficient.

Admission tests compare reconstructed poses to available native histories and quantify translation, rotation, induced person-location error at relevant ranges and unresolved coverage. Establish common tolerances on development data, then freeze them. Handle culled anchors via retained ancestry or mark dependent poses unresolved. An adapter may not drop inconvenient observations or use evaluator truth to repair history.

Revision batches must be consistent under optimization; publish one complete memory revision after dependent estimates and associations are ready. Durable sequence/idempotence and dependency staging prevent repeated/out-of-order batches from replacing newer geometry. Keep capture, production, receipt and correction-availability clocks separate; a final trajectory export does not establish that a correction existed during flight.

## Frames, initialization and continuity

Use metric mission ENU plus explicit native map/odom/body/camera frames and calibrated extrinsics. Audit NED/ENU and FRD/camera conversions. Stereo supplies scale, not a common origin or heading.

During one fixed startup motion/window, derive initial transforms from audited sensor-based PX4 navigation and common estimated geodetic references with valid altitude convention. The window is the 10 s starting at the later of the estimator's IMU initialization and takeoff; without initialization within 30 s of takeoff there is no alignment, and positions stay unresolved (ADR 0026, amended 2026-12-10). Record reference sources/timestamps, validity/reset counters and initialization error. No direct Gazebo pose, spawn metadata, ground-truth topic or evaluator fitting is operational input. Initialization failure at the fixed gate remains a failure.

The window and its references are fixed once it closes; genuine historical corrections must change derived mission coordinates. When a revision batch corrects poses of captures inside the window, re-fit the alignment from the same window and references against the corrected poses, as a new alignment version linked to that revision. Earlier versions, and projections made with them, stay as recorded. Nothing outside the window is fitted to PX4 or evaluator truth. On a disconnected SLAM reset, preserve old evidence and keep new-session positions unresolved until native relocalization/merging establishes continuity. A declared pure native change of basis may update alignment exactly, without new measurements or scale fitting that hides error. Test a rebase preserving geometry separately from a nonuniform correction changing geometry.

PX4 navigation/flight remains independent of compared SLAM. Do not interpret flight telemetry's local zero as the same origin on all UAVs or treat PX4 frame resets as SLAM correction events.

## Native capability evidence and acceptance

| Pipeline | Source-backed adaptation material | Unproven work |
|---|---|---|
| ORB-SLAM3 stereo-inertial | Tracking state, timestamped tracking return, native map/keyframe IDs and optimized trajectory/ancestry reconstruction. | Versioned online coherent history, reset/culling normalization and actual Jazzy wrapper/build; no public equivalent calibrated covariance assumed. |
| VINS-Fusion stereo-inertial + loop_fusion | Timestamped odometry and rebuilt optimized keyframe path in native pose graph. | Stable durable anchor/session identities, causal capture-pose reconstruction, typed correction/status/reset events and actual platform build; message covariance fields do not prove populated covariance. |
| Kimera-VIO + LCD/RPGO | LCD output with optimized states, timestamp map and loop information; latest backend covariance. | Conditional build/integration and equivalent historical-state semantics; latest local covariance is not every corrected pose's uncertainty. |

See [source links and limitations](research/slam-selection.md). The ORB-SLAM3 feasibility spike (pinned Jazzy build, live history export, reset/culling/snapshot cases) is recorded in [M3-ORB01](evidence/m3-orb01.md). Pin actual commits and patches during implementation rather than assuming these current source interfaces are already ARGUS integrations.

Required evidence includes actual raw-stream execution, at least one genuine historical optimization, nonuniform history updates, pose reconstruction, tracking loss/reset, removed anchors, pure rebasing, duplicate/stale/out-of-order revision delivery and one unchanged memory worker across both methods. Fakes verify deterministic contracts; real estimator runs establish admission. Missing historical capability blocks primary admission and returns the candidate choice to the owner.
