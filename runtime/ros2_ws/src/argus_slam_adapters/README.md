# argus_slam_adapters

Status: directory contract only; no package metadata, nodes or working launch are claimed.

Future adapters normalize ORB-SLAM3 stereo-inertial and VINS-Fusion stereo-inertial with visual loop_fusion. Kimera-VIO/LCD/RPGO is conditional. Implement only a separately approved issue.

Follow [the common SLAM interface](../../../../docs/slam-interface.md): stable capture poses, causal corrected history, validated reconstruction, explicit status/session/reset/rebase events, optional native uncertainty and actual timing. Keep perception scheduling independent of native keyframes. Adapters translate history; one common ARGUS memory procedure owns projection/association. No evaluator truth or continuous PX4 fitting enters operations.
