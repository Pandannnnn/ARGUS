# ARGUS implementation index

GitHub issues are the current work contracts. These links preserve the original publication order; labels do not launch workers.

M1 has accepted integration evidence. M2–M5 publication is authorized by the 2026-11-25 SLAM plan revision; each runtime task still requires explicit issue-specific owner implementation approval. Stable IDs may retain their original milestone prefix; headings show current placement.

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



## [M2 — Sensing and early VI-SLAM benchmarking](https://github.com/Pandannnnn/ARGUS/issues/79)

Calibrated stereo/IMU, early raw replay, ORB-SLAM3 and VINS-Fusion history integrations and paired RQ1 pilots. Preserve single-UAV pretrained detector/VLM, common depth, durable observations/sync and verified Run setup; early localization scoring does not wait for those integrations.

- **P1** [M2-FLD01: Create the controlled static flood scenario](https://github.com/Pandannnnn/ARGUS/issues/83). Prerequisites: M1-SIM01.

- **P1** [M2-OBS01: Define stable observation and pose-history contracts](https://github.com/Pandannnnn/ARGUS/issues/84). Prerequisites: M1-CON01.

- **P1** [M2-RES01: Establish the shared hardware and compute envelope](https://github.com/Pandannnnn/ARGUS/issues/85). Prerequisites: M1-SIM01, M1-RUN01.

- **P1** [M2-CAM01: Configure synchronized stereo RGB and IMU sensing](https://github.com/Pandannnnn/ARGUS/issues/86). Prerequisites: M1-SIM01, M1-CON01, M2-RES01.

- **P1** [M2-DET01: Validate pretrained RGB person detection on rendered views](https://github.com/Pandannnnn/ARGUS/issues/87). Prerequisites: M2-FLD01, M2-CAM01, M2-OBS01.

- **P1** [M2-DPT01: Implement the common stereo-depth projection procedure](https://github.com/Pandannnnn/ARGUS/issues/88). Prerequisites: M2-CAM01, M2-OBS01, M2-DET01.

- **P1** [M5-REP01: Record and replay common raw stereo and IMU inputs early](https://github.com/Pandannnnn/ARGUS/issues/89). Prerequisites: M2-CAM01, M2-OBS01.

- **P1** [M3-ORB01: Prove ORB-SLAM3 stereo-inertial build and online history feasibility](https://github.com/Pandannnnn/ARGUS/issues/90). Prerequisites: M2-CAM01, M2-OBS01, M5-REP01, M2-RES01.

- **P1** [M2-SLM01: Integrate ORB-SLAM3 stereo-inertial tracking and corrected history](https://github.com/Pandannnnn/ARGUS/issues/91). Prerequisites: M3-ORB01.

- **P1** [M2-OBS02: Store and project immutable person observations](https://github.com/Pandannnnn/ARGUS/issues/92). Prerequisites: M2-DET01, M2-DPT01, M2-SLM01, M1-DB01, M1-RUN01.

- **P1** [M2-VLM01: Admit a pretrained crop/context VLM](https://github.com/Pandannnnn/ARGUS/issues/93). Prerequisites: M2-CAM01, M2-DET01, M2-OBS01.

- **P1** [M2-VLM02: Implement bounded asynchronous semantic annotations](https://github.com/Pandannnnn/ARGUS/issues/94). Prerequisites: M2-VLM01, M2-OBS02.

- **P1** [M2-SYN01: Persist and synchronize single-UAV semantic observations](https://github.com/Pandannnnn/ARGUS/issues/95). Prerequisites: M2-VLM02, M1-DB01, M1-RUN01.

- **P1** [M2-CFG01: Persist reusable profiles and immutable run configurations](https://github.com/Pandannnnn/ARGUS/issues/96). Prerequisites: M1-RUN01, M1-AUTH01, M1-DB01, M1-REP01, M2-SLM01.

- **P1** [M2-CFG02: Prepare launch configuration and verify runtime matching](https://github.com/Pandannnnn/ARGUS/issues/97). Prerequisites: M2-CFG01, M2-FLD01, M2-SLM01, M1-FLT01, M1-EXE01.

- **P1** [M2-UI01: Build the single-UAV Run setup dashboard](https://github.com/Pandannnnn/ARGUS/issues/98). Prerequisites: M2-CFG02, M1-UI01.

- **P1** [M2-VIN01: Integrate VINS-Fusion stereo-inertial with visual loop fusion](https://github.com/Pandannnnn/ARGUS/issues/99). Prerequisites: M2-CAM01, M2-OBS01, M5-REP01, M2-RES01.

- **P1** [M2-EVL01: Score early paired raw-stream localization pilots](https://github.com/Pandannnnn/ARGUS/issues/100). Prerequisites: M5-REP01, M2-SLM01, M2-VIN01.

- **P1** [M2-QA01: Verify first perception and SLAM observation pipeline](https://github.com/Pandannnnn/ARGUS/issues/101). Prerequisites: M2-OBS02, M2-FLD01, M2-SYN01, M2-UI01, M2-EVL01.



## [M3 — Spatial memory and qualified perception](https://github.com/Pandannnnn/ARGUS/issues/80)

Common historical reprojection/association, identical cached visual-evidence RQ2 replay, memory-driven survey/revisits, reviewed data, reproducible VLM fine-tuning/evaluation and qualified final artifact. Kimera localization is conditional, not a mandatory third condition.

- **P1** [M3-MEM01: Reproject dependent observations after pose corrections](https://github.com/Pandannnnn/ARGUS/issues/102). Prerequisites: M2-OBS02, M2-SLM01.

- **P1** [M3-ASC01: Maintain tentative person hypotheses and conflicts](https://github.com/Pandannnnn/ARGUS/issues/103). Prerequisites: M3-MEM01.

- **P1** [M3-CON01: Verify both SLAM adapters against one revision interface](https://github.com/Pandannnnn/ARGUS/issues/104). Prerequisites: M2-SLM01, M2-VIN01, M3-MEM01, M3-ASC01, M2-EVL01, M5-REP01, M2-VLM02.

- **P1** [M3-AGT01: Use memory snapshots for bounded search and revisit proposals](https://github.com/Pandannnnn/ARGUS/issues/105). Prerequisites: M3-ASC01, M1-AGT01, M1-MIS02, M2-SYN01.

- **P1** [M3-UI01: Display observations, revisions and uncertain targets](https://github.com/Pandannnnn/ARGUS/issues/106). Prerequisites: M3-ASC01, M1-UI01, M2-VLM02.

- **P1** [M3-DAT01: Admit public dataset releases and leakage-controlled splits](https://github.com/Pandannnnn/ARGUS/issues/107). Prerequisites: M2-VLM01, M2-OBS01.

- **P1** [M3-DAT02: Prepare reviewed crop/context instruction examples](https://github.com/Pandannnnn/ARGUS/issues/108). Prerequisites: M3-DAT01.

- **P1** [M3-TRN01: Run reproducible VLM fine-tuning and artifact reload](https://github.com/Pandannnnn/ARGUS/issues/109). Prerequisites: M3-DAT02.

- **P1** [M3-VLM01: Qualify and select the final VLM artifact](https://github.com/Pandannnnn/ARGUS/issues/110). Prerequisites: M3-TRN01, M2-QA01, M3-MEM01, M3-ASC01, M3-AGT01.

- **P1** [M3-CFG01: Select admitted ORB-SLAM3 or VINS-Fusion pipelines for configured runs](https://github.com/Pandannnnn/ARGUS/issues/111). Prerequisites: M2-UI01, M3-CON01.

- **P2** [M3-KIM01: Conditionally admit Kimera-VIO with LCD and RPGO](https://github.com/Pandannnnn/ARGUS/issues/112). Prerequisites: M3-CON01, M5-REP01, M2-RES01.



## [M4 — Three-UAV reconnaissance and recovery](https://github.com/Pandannnnn/ARGUS/issues/81)

Measured shared-workstation capacity, three logical perception/SLAM queues, explicit common-frame initialization, sector/revisit coordination, approved source connector and durable geometry/semantic interruption/restart recovery.

- **P1** [M4-FRM01: Bring up three UAVs with unique identities and aligned frames](https://github.com/Pandannnnn/ARGUS/issues/113). Prerequisites: M2-CAM01, M2-SLM01, M1-EXE01, M2-VIN01, M2-RES01.

- **P1** [M4-COO01: Coordinate sectors and bounded multi-UAV task ownership](https://github.com/Pandannnnn/ARGUS/issues/114). Prerequisites: M4-FRM01, M3-AGT01.

- **P1** [M4-REP01: Add one real approved disaster-source connector](https://github.com/Pandannnnn/ARGUS/issues/115). Prerequisites: M1-REP01, M1-AGT01.

- **P1** [M4-VLM01: Accept three-UAV shared inference and queue isolation](https://github.com/Pandannnnn/ARGUS/issues/116). Prerequisites: M3-VLM01, M4-FRM01, M2-SYN01.

- **P1** [M4-SYN01: Persist observation buffers and idempotent synchronization](https://github.com/Pandannnnn/ARGUS/issues/117). Prerequisites: M2-OBS02, M3-MEM01, M1-EXE01, M2-SYN01, M4-VLM01.

- **P1** [M4-OUT01: Exercise ground-link interruption and recovery](https://github.com/Pandannnnn/ARGUS/issues/118). Prerequisites: M4-SYN01, M4-COO01.

- **P1** [M4-CFG01: Configure validated UAV subsets and approved report monitoring](https://github.com/Pandannnnn/ARGUS/issues/119). Prerequisites: M3-CFG01, M4-FRM01, M4-COO01, M4-REP01.

- **P1** [M4-QA01: Accept three-UAV reconnaissance and recovery](https://github.com/Pandannnnn/ARGUS/issues/120). Prerequisites: M4-OUT01, M3-UI01, M4-REP01, M4-VLM01, M4-CFG01.



## [M5 — Controlled experiments and results](https://github.com/Pandannnnn/ARGUS/issues/82)

Freeze the full protocol, hardware, detector/VLM, projection/memory/association and agent/operator policies; qualify RQ1-RQ3 scoring and locked profiles; execute repeated paired replay and interactive trials with failures, timing and traceable analysis.

- **P1** [M5-PRO01: Define and freeze the pilot-informed evaluation protocol](https://github.com/Pandannnnn/ARGUS/issues/121). Prerequisites: M3-CON01, M4-QA01, M5-REP01, M3-VLM01, M2-EVL01.

- **P1** [M5-EVL01: Implement isolated ground-truth scoring and exports](https://github.com/Pandannnnn/ARGUS/issues/122). Prerequisites: M5-PRO01.

- **P1** [M5-CFG01: Version and lock formal experiment profiles](https://github.com/Pandannnnn/ARGUS/issues/123). Prerequisites: M4-CFG01, M5-PRO01.

- **P1** [M5-TRI01: Run repeated comparisons and report reproducibility limits](https://github.com/Pandannnnn/ARGUS/issues/124). Prerequisites: M5-EVL01, M5-CFG01.
