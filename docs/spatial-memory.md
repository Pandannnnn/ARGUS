# Spatial memory — planned contract

For the new evidence-grounded study, read [ADR 0029](adr/0029-evidence-grounded-reconnaissance.md)
for replaced research prerequisites and retained evidence/authority invariants.
This file retains the historical design and existing runtime contract; the new
no-SLAM capture/site path is not yet implemented.


Status: M2-OBS02 (#92) implements the evidence store and first estimates ([evidence](evidence/m2-obs02.md)); M2-VLM02 (#94) binds the annotation worker's results to sightings and periodic frames after the flight ([evidence](evidence/m2-vlm02.md)); M2-SYN01 (#95) synchronizes sightings, depth, pose records and annotations live from each UAV's observation journal ([evidence](evidence/m2-syn01.md)); revision and association (#102, #103) are still planned. Since #190 a run may have no SLAM: its sightings are recorded, live and after the flight, as unresolved `no_position_source` (with the depth's own reason after it when the depth is missing), never given an invented position, and its airborne gate reads the executor's own PX4 local-position samples, which are never a capture pose. Follow [the approved revision](decisions/slam-plan-revision.md), [SLAM interface](slam-interface.md), ADRs 0010–0012/0020 and [ADR 0026](adr/0026-causal-pose-history-and-initialization.md). One common worker handles both primary pipelines without method-name branches in projection or association.

## Evidence and successive estimates

Preserve immutable observation/run/UAV identities, capture time/clock, original RGB/crop/context artifacts/checksums, bounding box/confidence and detector/preprocessing version, local stereo depth/disparity evidence, calibration/extrinsics and stable capture-pose/anchor/session references. Observation selection follows a frozen sensor-time/image policy independent of SLAM keyframes.

Store successive estimated coordinates, validity/depth/tracking quality, supporting pose/projection/alignment revisions, supersession reason and actual availability time. Native uncertainty remains diagnostic and unavailable when absent. Retain tentative membership, association revisions, splits/merges and unresolved conflicts separately from original evidence. Keep detector confidence, depth quality and localization validity distinct.

The common geometry is:

```text
camera_point = common_stereo_projection(pixel/depth evidence, calibration)
mission_point(revision) = mission_alignment(version)
                          × corrected_capture_camera_pose(revision)
                          × camera_point
```

The alignment comes from the startup window only. It can change by an exact recorded native coordinate rebase, without adding external measurements or cancelling genuine corrections, and by a re-fit when a revision batch corrects poses inside the window: the same window and references against the corrected poses give a new alignment version, linked to that revision. Each estimate records the version it used, and earlier versions stay ([ADR 0026](adr/0026-causal-pose-history-and-initialization.md), amended 2026-12-10). A latest map-to-odom transform alone cannot reconstruct arbitrary historical corrections. Capture-pose reconstruction from corrected anchors is permitted only with retained relative evidence and validated error limits.

Before acceptance/evaluation, pilots define the physical person reference point and matching depth/evaluator rule. Retain 3D geometry and height; horizontal location supports revisits. Reject or mark ambiguous depth unresolved; roofs/raised surfaces cannot be projected onto a single water/ground plane.

M2-DPT01 (#88) selected the development reference: a *supported visible person-surface point*, the surface seen through one actual left-image pixel at that pixel's own disparity (`supported-core-mode/v1`, `config/depth/`). It is not a claimed foot, support point or body centre. The camera-frame point keeps its full 3D position; the mission-frame estimate keeps its height, and revisit planning uses its east/north components. The evaluator scores it against the same reference: the visible part of the selected pixel's ray inside an evaluator-only person envelope, with the actor support point reported separately. See [the M2-DPT01 evidence](evidence/m2-dpt01.md).

## Common revision and association procedure

1. Retain selected detection/local depth evidence even if pose, tracking or alignment is unavailable.
2. Project only with a valid capture pose/session, calibration and permitted alignment; otherwise publish an unresolved location without reusing stale coordinates.
3. On a coherent pose revision, recompute affected estimates under the same common rules and version their supporting references.
4. Reconsider affected tentative memberships using the fixed geometry/time/quality policy. Keep ambiguous overlaps and correction-induced splits/merges inspectable.
5. Publish a complete new memory snapshot transactionally, retaining old estimates/memberships and the revision reason.
6. Return the latest valid snapshot to scoped agent/dashboard consumers with revision and availability. Record the snapshot each decision consumed.

Native covariance cannot silently change primary association. VLM annotations remain image-linked asynchronous claims; corrections do not regenerate text, move coordinates through language, overwrite confidence or merge identities. Preserve pending/late/skipped/failed semantic states and conflicting descriptions.

Tracking loss and disconnected map resets retain evidence but invalidate unavailable mission geometry. Namespace reused native IDs by estimator/UAV/session. Native relocalization/merging may reconnect sessions with a documented revision transaction; primary trials provide no new external reset alignment. Pure frame rebasing must preserve unchanged geometry, while nonuniform native corrections must revise it.

## Durability, causality and tests

Per-UAV SQLite buffers preserve unacknowledged observations, pose dependencies and annotation updates through restart/link loss. Sync uses stable IDs/sequences, contiguous durable acknowledgements, artifact checksums and dependency staging. Duplicate/stale/out-of-order batches cannot duplicate evidence or replace a newer revision. Reconnection does not start a new flight.

Test different corrections for two historical poses, removed anchors, reconstructed captures, pure rebasing, tracking/reset/native reconnect, snapshot atomicity, idempotence/restart and out-of-order dependencies. Run the same worker and fixed image-local cache through actual ORB/VINS traces in M3-CON01. Native keyframes must not choose which evidence exists. Fakes establish deterministic behavior; real estimator history establishes admission.

Online evaluation uses information actually available at the decision. Final optimized memory is a separate result and cannot be backdated. Ground-truth poses/identities belong only to the isolated evaluator. This geometry procedure does not implement P-PoseMem's stored-conditionals posterior guarantees.
