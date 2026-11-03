# ARGUS implementation index

GitHub issues are the current work contracts. These links preserve the original publication order; labels do not launch workers.

## [M0 — Repository foundation](https://github.com/Pandannnnn/ARGUS/issues/1)

Completed repository foundation: approved scaffold, documentation, lockfiles, checks and verified planning artifacts. ADR documentation is a supplement, not a new runtime deliverable.

- **P0** [M0-F01: Establish and verify the approved repository foundation](https://github.com/Pandannnnn/ARGUS/issues/7). Prerequisites: none.



## [M1 — Supervised single-UAV integration](https://github.com/Pandannnnn/ARGUS/issues/2)

Initial implementation only: synthetic report → real OpenClaw proposal → operator approval → validation → one real SITL UAV route/landing → dashboard telemetry and an inspectable run. No SLAM, person detection, VLM or model-training dataset is required.

- **P0** [M1-SIM01: Prove and pin one-UAV ROS 2/PX4/Gazebo execution](https://github.com/Pandannnnn/ARGUS/issues/8). Prerequisites: M0-F01.

- **P0** [M1-CON01: Define mission, execution and principal contracts](https://github.com/Pandannnnn/ARGUS/issues/9). Prerequisites: M0-F01.

- **P0** [M1-DB01: Initialize SQLite persistence and migrations](https://github.com/Pandannnnn/ARGUS/issues/10). Prerequisites: M0-F01.

- **P0** [M1-AUTH01: Separate operator and executor authority](https://github.com/Pandannnnn/ARGUS/issues/11). Prerequisites: M1-CON01.

- **P0** [M1-RUN01: Record run manifests and consequential events](https://github.com/Pandannnnn/ARGUS/issues/12). Prerequisites: M1-CON01, M1-DB01.

- **P0** [M1-FLT01: Track UAV availability and fresh telemetry](https://github.com/Pandannnnn/ARGUS/issues/13). Prerequisites: M1-CON01, M1-DB01, M1-AUTH01.

- **P0** [M1-MIS01: Persist proposals, manual missions and review revisions](https://github.com/Pandannnnn/ARGUS/issues/14). Prerequisites: M1-CON01, M1-DB01.

- **P0** [M1-VAL01: Compile and validate bounded deterministic routes](https://github.com/Pandannnnn/ARGUS/issues/15). Prerequisites: M1-CON01, M1-FLT01.

- **P0** [M1-MIS02: Enforce approval and durable execution dispatch](https://github.com/Pandannnnn/ARGUS/issues/16). Prerequisites: M1-MIS01, M1-VAL01, M1-AUTH01, M1-RUN01.

- **P0** [M1-REP01: Poll and normalize the controlled report feed](https://github.com/Pandannnnn/ARGUS/issues/17). Prerequisites: M1-CON01, M1-DB01, M1-RUN01.

- **P0** [M1-AGT01: Integrate real OpenClaw reasoning through scoped tools](https://github.com/Pandannnnn/ARGUS/issues/18). Prerequisites: M1-REP01, M1-MIS01, M1-AUTH01, M1-FLT01, M1-RUN01.

- **P0** [M1-EXE01: Connect the ROS 2 executor to authorized tasks](https://github.com/Pandannnnn/ARGUS/issues/19). Prerequisites: M1-SIM01, M1-MIS02, M1-FLT01.

- **P0** [M1-UI01: Build operator review and mission supervision](https://github.com/Pandannnnn/ARGUS/issues/20). Prerequisites: M1-MIS02, M1-AGT01, M1-FLT01.

- **P0** [M1-QA01: Accept the real supervised single-UAV workflow](https://github.com/Pandannnnn/ARGUS/issues/21). Prerequisites: M1-EXE01, M1-UI01, M1-REP01, M1-RUN01.



## [M2 — Sensing and first SLAM pipeline](https://github.com/Pandannnnn/ARGUS/issues/3)

Later roadmap, beyond the M1 initial implementation. Static flood scene, stereo/IMU calibration, pretrained person detection, common depth projection and RTAB-Map history.

- **P1** [M2-FLD01: Create the controlled static flood scenario](https://github.com/Pandannnnn/ARGUS/issues/22). Prerequisites: M1-SIM01.

- **P1** [M2-CAM01: Configure synchronized stereo RGB and IMU sensing](https://github.com/Pandannnnn/ARGUS/issues/23). Prerequisites: M1-SIM01, M1-CON01.

- **P1** [M2-OBS01: Define stable observation and pose-history contracts](https://github.com/Pandannnnn/ARGUS/issues/24). Prerequisites: M1-CON01.

- **P1** [M2-DET01: Validate pretrained RGB person detection on rendered views](https://github.com/Pandannnnn/ARGUS/issues/25). Prerequisites: M2-FLD01, M2-CAM01, M2-OBS01.

- **P1** [M2-DPT01: Implement the common stereo-depth projection procedure](https://github.com/Pandannnnn/ARGUS/issues/26). Prerequisites: M2-CAM01, M2-OBS01, M2-DET01.

- **P1** [M2-SLM01: Integrate RTAB-Map tracking and optimized pose history](https://github.com/Pandannnnn/ARGUS/issues/27). Prerequisites: M2-CAM01, M2-OBS01.

- **P1** [M2-OBS02: Store and project immutable person observations](https://github.com/Pandannnnn/ARGUS/issues/28). Prerequisites: M2-DET01, M2-DPT01, M2-SLM01, M1-DB01, M1-RUN01.

- **P1** [M2-QA01: Verify first perception and SLAM observation pipeline](https://github.com/Pandannnnn/ARGUS/issues/29). Prerequisites: M2-OBS02, M2-FLD01.



## [M3 — Spatial memory and second SLAM candidate](https://github.com/Pandannnnn/ARGUS/issues/4)

Later roadmap, beyond the M1 initial implementation. Versioned historical-pose revisions, tentative associations and ORB-SLAM3 admission through a common interface.

- **P1** [M3-MEM01: Reproject dependent observations after pose corrections](https://github.com/Pandannnnn/ARGUS/issues/30). Prerequisites: M2-OBS02, M2-SLM01.

- **P1** [M3-ASC01: Maintain tentative person hypotheses and conflicts](https://github.com/Pandannnnn/ARGUS/issues/31). Prerequisites: M3-MEM01.

- **P1** [M3-ORB01: Admit ORB-SLAM3 through a historical-pose feasibility spike](https://github.com/Pandannnnn/ARGUS/issues/32). Prerequisites: M2-CAM01, M2-OBS01.

- **P1** [M3-CON01: Verify both SLAM adapters against one revision interface](https://github.com/Pandannnnn/ARGUS/issues/33). Prerequisites: M2-SLM01, M3-ORB01, M3-MEM01.

- **P1** [M3-AGT01: Use memory snapshots for bounded search and revisit proposals](https://github.com/Pandannnnn/ARGUS/issues/34). Prerequisites: M3-ASC01, M1-AGT01, M1-MIS02.

- **P1** [M3-UI01: Display observations, revisions and uncertain targets](https://github.com/Pandannnnn/ARGUS/issues/35). Prerequisites: M3-ASC01, M1-UI01.



## [M4 — Three-UAV coordination and recovery](https://github.com/Pandannnnn/ARGUS/issues/5)

Later roadmap, beyond the M1 initial implementation. Concurrent UAVs, common-frame alignment, bounded coordination, real-source monitoring and durable interruption recovery.

- **P1** [M4-FRM01: Bring up three UAVs with unique identities and aligned frames](https://github.com/Pandannnnn/ARGUS/issues/36). Prerequisites: M2-CAM01, M2-SLM01, M1-EXE01.

- **P1** [M4-COO01: Coordinate sectors and bounded multi-UAV task ownership](https://github.com/Pandannnnn/ARGUS/issues/37). Prerequisites: M4-FRM01, M3-AGT01.

- **P1** [M4-SYN01: Persist observation buffers and idempotent synchronization](https://github.com/Pandannnnn/ARGUS/issues/38). Prerequisites: M2-OBS02, M3-MEM01, M1-EXE01.

- **P1** [M4-OUT01: Exercise ground-link interruption and recovery](https://github.com/Pandannnnn/ARGUS/issues/39). Prerequisites: M4-SYN01, M4-COO01.

- **P1** [M4-REP01: Add one real approved disaster-source connector](https://github.com/Pandannnnn/ARGUS/issues/40). Prerequisites: M1-REP01, M1-AGT01.

- **P1** [M4-QA01: Accept three-UAV reconnaissance and recovery](https://github.com/Pandannnnn/ARGUS/issues/41). Prerequisites: M4-OUT01, M3-UI01, M4-REP01.



## [M5 — Reproducible experiments and SLAM comparison](https://github.com/Pandannnnn/ARGUS/issues/6)

Later study work: common sensor replay, pilot-informed frozen protocol, isolated scoring and repeated interactive comparisons with traceable results and failures. Completion includes experimental evidence; thesis writing, defense and physical flight validation are separate.

- **P1** [M5-REP01: Record and replay common sensor inputs](https://github.com/Pandannnnn/ARGUS/issues/42). Prerequisites: M2-QA01, M3-CON01.

- **P1** [M5-PRO01: Define and freeze the pilot-informed evaluation protocol](https://github.com/Pandannnnn/ARGUS/issues/43). Prerequisites: M3-CON01, M4-QA01, M5-REP01.

- **P1** [M5-EVL01: Implement isolated ground-truth scoring and exports](https://github.com/Pandannnnn/ARGUS/issues/44). Prerequisites: M5-PRO01.

- **P1** [M5-TRI01: Run repeated comparisons and report reproducibility limits](https://github.com/Pandannnnn/ARGUS/issues/45). Prerequisites: M5-EVL01.
