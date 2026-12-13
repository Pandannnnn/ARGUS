---
status: accepted
---

# Compare complete stereo-inertial SLAM pipelines

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Owner-approved on 2026-11-25 through [Q1–Q8 and the complete plan](../decisions/slam-plan-revision.md). This supersedes ADR 0011's RTAB-Map-first/ORB-second candidate commitment; its evidence-preserving memory direction remains.

Select ORB-SLAM3 stereo-inertial first and VINS-Fusion stereo-inertial with visual `loop_fusion` second. Kimera-VIO with LCD/RPGO is a conditional third; no required task depends on it. All primary candidates consume the same calibrated stereo/IMU inputs, expose operational corrected historical poses and pass actual platform, reset, reconstruction and resource gates. Versions and any wrapper/port patches must be pinned from demonstrated builds. Selection is not admission.

The independent variable is the complete configured pipeline, including native global correction/recovery. A common-back-end front-end comparison, collaborative SLAM, different sensor families or method-specific person-depth reconstruction would change the scientific treatment. Keep perception, independent depth, memory, agent, mission policy and PX4 flight localization fixed. A run selects one pipeline for all participating UAVs.

The pair supports a bounded completed study; a third adds scientific value only after the same admission gates and before protocol freezing. These candidates are primarily feature/optimization based, so do not claim category-wide coverage. Odometry-only/direct/learned alternatives may be separately scoped but cannot inherit global correction capabilities by naming convention.

Evidence: [ORB-SLAM3](https://arxiv.org/abs/2007.11898), [VINS-Fusion upstream](https://github.com/HKUST-Aerial-Robotics/VINS-Fusion), [Kimera-VIO](https://github.com/MIT-SPARK/Kimera-VIO), [COVINS-G](https://arxiv.org/abs/2301.07147), and [source assessment](../research/slam-selection.md). No ARGUS SLAM integration has been demonstrated by this ADR.

## Amended (2026-12-10, #91, #96 and #99)

Admission outcomes of M2, decided by the owner and recorded here on 2026-12-11 by #170 (ADR reconciliation). The selection and treatment above stand.

- **ORB-SLAM3 stereo-inertial is admitted** as a primary history source: `config/slam/orbslam3-stereo-inertial-v1.json`, with [M2-SLM01](../evidence/m2-slm01.md) as its evidence. Under the owner's rule the entry stayed `pending` until #91 merged, and #91's merge made it `admitted` ([decision on #96](https://github.com/Pandannnnn/ARGUS/issues/96#issuecomment-7578212779)).
- **VINS-Fusion stereo-inertial with `loop_fusion` is not admitted** as a primary history source in this scene. `loop_fusion` closed no loop on any recording, including a slower two-lap flight recorded for it, so no native optimization corrected history. The owner had decided beforehand that this outcome is recorded as a finding, never faked ([decision](https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7577919249), [evidence](../evidence/m2-vin01.md)). Its odometry-only output is refused as well; the incomplete odometry-only replay is an accepted limit ([decision](https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7581161324)).
  - It still runs "as configured" in the developmental RQ1 pilot (#100), and Run setup shows it as unavailable, with this reason (#98).
- The pair this ADR plans is therefore not yet admitted. As the [SLAM interface](../slam-interface.md) says, missing historical capability returns the candidate choice to the owner; choosing between admitted pipelines in configured runs is #111 (pipeline selection).
