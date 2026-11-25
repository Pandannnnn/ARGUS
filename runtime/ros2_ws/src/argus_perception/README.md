# argus_perception

ROS 2 package planned for RGB person detection and a common calibrated stereo-depth procedure.

Status: directory contract only. No package.xml, nodes or working launch are claimed. Create real package/build metadata when implementing the corresponding issue.

The approved later-milestone [VLM revision](../../../../docs/decisions/vlm-plan-revision.md) adds asynchronous crop/context descriptions, annotation status/provenance, local durability and qualified model selection. Geometry owns coordinates/association. Ground-link loss preserves local inference; replay reuses fixed visual outputs. These remain planned contracts, not implemented capabilities.

Choose images under the same frozen sensor-time policy independently of each SLAM keyframe schedule. Keep depth/evidence image-local for controlled replay; actual live inference/resource coexistence is separately measured. See [the current experiment plan](../../../../docs/experiment-plan.md).
