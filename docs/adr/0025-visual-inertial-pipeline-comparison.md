---
status: accepted
---

# Compare complete stereo-inertial SLAM pipelines

Owner-approved on 2026-11-25 through [Q1–Q8 and the complete plan](../decisions/slam-plan-revision.md). This supersedes ADR 0011's RTAB-Map-first/ORB-second candidate commitment; its evidence-preserving memory direction remains.

Select ORB-SLAM3 stereo-inertial first and VINS-Fusion stereo-inertial with visual `loop_fusion` second. Kimera-VIO with LCD/RPGO is a conditional third; no required task depends on it. All primary candidates consume the same calibrated stereo/IMU inputs, expose operational corrected historical poses and pass actual platform, reset, reconstruction and resource gates. Versions and any wrapper/port patches must be pinned from demonstrated builds. Selection is not admission.

The independent variable is the complete configured pipeline, including native global correction/recovery. A common-back-end front-end comparison, collaborative SLAM, different sensor families or method-specific person-depth reconstruction would change the scientific treatment. Keep perception, independent depth, memory, agent, mission policy and PX4 flight localization fixed. A run selects one pipeline for all participating UAVs.

The pair supports a bounded completed study; a third adds scientific value only after the same admission gates and before protocol freezing. These candidates are primarily feature/optimization based, so do not claim category-wide coverage. Odometry-only/direct/learned alternatives may be separately scoped but cannot inherit global correction capabilities by naming convention.

Evidence: [ORB-SLAM3](https://arxiv.org/abs/2007.11898), [VINS-Fusion upstream](https://github.com/HKUST-Aerial-Robotics/VINS-Fusion), [Kimera-VIO](https://github.com/MIT-SPARK/Kimera-VIO), [COVINS-G](https://arxiv.org/abs/2301.07147), and [source assessment](../research/slam-selection.md). No ARGUS SLAM integration has been demonstrated by this ADR.
