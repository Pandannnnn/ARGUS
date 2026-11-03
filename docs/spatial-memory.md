# Spatial memory — planned contract

This feature is not implemented in the foundation.

This is M2–M3 work beyond the M1 initial implementation. The governing decisions are [metric sensing/projection](adr/0010-flood-sensing-and-metric-projection.md), [historical-pose revisions](adr/0011-historical-poses-and-versioned-memory.md) and [tentative identities/degraded locations](adr/0012-tentative-person-identity-and-degraded-poses.md). See the [glossary](../GLOSSARY.md) for observation, estimate and hypothesis definitions.

Preserve immutable RGB/depth/pixel evidence, calibration, capture time, UAV/run/map-session identity and stable pose references. Store successive derived estimates rather than erasing the evidence. Keep detector confidence separate from depth quality and localization validity.

The common projection uses stereo evidence to obtain a camera-frame point, then the corrected capture-time camera pose and documented map-to-mission alignment to obtain a mission-frame estimate. A latest map-to-odom transform alone cannot generally reconstruct optimized historical poses.

The SLAM adapters must expose consistent historical revision snapshots, handle culled anchors explicitly and report map resets/new sessions. Missing depth, tracking or alignment yields an unresolved location. Revisions affect only dependent observations and preserve prior results.

Tentative person hypotheses use fixed spatial/time/quality rules, retain membership history and preserve conflicts. Online association cannot use simulator person IDs. Capture-time ground-truth IDs/poses are evaluator-only artifacts.

Use independent per-UAV SLAM and one metric mission frame, unique namespaces, calibrated camera extrinsics and explicit ROS/PX4 axis/origin conversions. Initial alignment procedures, error references and projection gates are tasks to resolve before formal trials.

Per-UAV SQLite buffering must survive restarts. Sync uses durable IDs/sequences, contiguous acknowledgements, dependency staging and checksummed artifact receipt. Reconnection does not start a new flight. Freeze the revision procedure across the two SLAM pipelines.

The approved later-milestone [VLM revision](decisions/vlm-plan-revision.md) adds asynchronous crop/context descriptions, annotation status/provenance, local durability and qualified model selection. Geometry owns coordinates/association. Ground-link loss preserves local inference; replay reuses fixed visual outputs. These remain planned contracts, not implemented capabilities.
