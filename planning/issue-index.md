# ARGUS implementation index

GitHub issues are the current work contracts. These links preserve the original publication order; labels do not launch workers.

## M0 — Repository foundation (publication pending)

Approved starter structure, documentation, lockfiles, checks and verified GitHub planning artifacts.

- **P0** M0-F01: Establish and verify the approved repository foundation. Prerequisites: none.



## M1 — Supervised single-UAV integration (publication pending)

Near-term target: synthetic report → real OpenClaw proposal → operator approval → validation → real one-UAV SITL route and inspectable telemetry. No SLAM/training required.

- **P0** M1-SIM01: Prove and pin one-UAV ROS 2/PX4/Gazebo execution. Prerequisites: M0-F01.

- **P0** M1-CON01: Define mission, execution and principal contracts. Prerequisites: M0-F01.

- **P0** M1-DB01: Initialize SQLite persistence and migrations. Prerequisites: M0-F01.

- **P0** M1-AUTH01: Separate operator and executor authority. Prerequisites: M1-CON01.

- **P0** M1-RUN01: Record run manifests and consequential events. Prerequisites: M1-CON01, M1-DB01.

- **P0** M1-FLT01: Track UAV availability and fresh telemetry. Prerequisites: M1-CON01, M1-DB01, M1-AUTH01.

- **P0** M1-MIS01: Persist proposals, manual missions and review revisions. Prerequisites: M1-CON01, M1-DB01.

- **P0** M1-VAL01: Compile and validate bounded deterministic routes. Prerequisites: M1-CON01, M1-FLT01.

- **P0** M1-MIS02: Enforce approval and durable execution dispatch. Prerequisites: M1-MIS01, M1-VAL01, M1-AUTH01, M1-RUN01.

- **P0** M1-REP01: Poll and normalize the controlled report feed. Prerequisites: M1-CON01, M1-DB01, M1-RUN01.

- **P0** M1-AGT01: Integrate real OpenClaw reasoning through scoped tools. Prerequisites: M1-REP01, M1-MIS01, M1-AUTH01, M1-FLT01, M1-RUN01.

- **P0** M1-EXE01: Connect the ROS 2 executor to authorized tasks. Prerequisites: M1-SIM01, M1-MIS02, M1-FLT01.

- **P0** M1-UI01: Build operator review and mission supervision. Prerequisites: M1-MIS02, M1-AGT01, M1-FLT01.

- **P0** M1-QA01: Accept the real supervised single-UAV workflow. Prerequisites: M1-EXE01, M1-UI01, M1-REP01, M1-RUN01.



## M2 — Sensing and first SLAM pipeline (publication pending)

Static flood scene, stereo/IMU calibration, pretrained person detection, common depth projection and RTAB-Map history.

- **P1** M2-FLD01: Create the controlled static flood scenario. Prerequisites: M1-SIM01.

- **P1** M2-CAM01: Configure synchronized stereo RGB and IMU sensing. Prerequisites: M1-SIM01, M1-CON01.

- **P1** M2-OBS01: Define stable observation and pose-history contracts. Prerequisites: M1-CON01.

- **P1** M2-DET01: Validate pretrained RGB person detection on rendered views. Prerequisites: M2-FLD01, M2-CAM01, M2-OBS01.

- **P1** M2-DPT01: Implement the common stereo-depth projection procedure. Prerequisites: M2-CAM01, M2-OBS01, M2-DET01.

- **P1** M2-SLM01: Integrate RTAB-Map tracking and optimized pose history. Prerequisites: M2-CAM01, M2-OBS01.

- **P1** M2-OBS02: Store and project immutable person observations. Prerequisites: M2-DET01, M2-DPT01, M2-SLM01, M1-DB01, M1-RUN01.

- **P1** M2-QA01: Verify first perception and SLAM observation pipeline. Prerequisites: M2-OBS02, M2-FLD01.



## M3 — Spatial memory and second SLAM candidate (publication pending)

Versioned historical-pose revisions, tentative associations and ORB-SLAM3 admission through a common interface.

- **P1** M3-MEM01: Reproject dependent observations after pose corrections. Prerequisites: M2-OBS02, M2-SLM01.

- **P1** M3-ASC01: Maintain tentative person hypotheses and conflicts. Prerequisites: M3-MEM01.

- **P1** M3-ORB01: Admit ORB-SLAM3 through a historical-pose feasibility spike. Prerequisites: M2-CAM01, M2-OBS01.

- **P1** M3-CON01: Verify both SLAM adapters against one revision interface. Prerequisites: M2-SLM01, M3-ORB01, M3-MEM01.

- **P1** M3-AGT01: Use memory snapshots for bounded search and revisit proposals. Prerequisites: M3-ASC01, M1-AGT01, M1-MIS02.

- **P1** M3-UI01: Display observations, revisions and uncertain targets. Prerequisites: M3-ASC01, M1-UI01.



## M4 — Three-UAV coordination and recovery (publication pending)

Concurrent UAVs, common-frame alignment, bounded coordination, real-source monitoring and durable interruption recovery.

- **P1** M4-FRM01: Bring up three UAVs with unique identities and aligned frames. Prerequisites: M2-CAM01, M2-SLM01, M1-EXE01.

- **P1** M4-COO01: Coordinate sectors and bounded multi-UAV task ownership. Prerequisites: M4-FRM01, M3-AGT01.

- **P1** M4-SYN01: Persist observation buffers and idempotent synchronization. Prerequisites: M2-OBS02, M3-MEM01, M1-EXE01.

- **P1** M4-OUT01: Exercise ground-link interruption and recovery. Prerequisites: M4-SYN01, M4-COO01.

- **P1** M4-REP01: Add one real approved disaster-source connector. Prerequisites: M1-REP01, M1-AGT01.

- **P1** M4-QA01: Accept three-UAV reconnaissance and recovery. Prerequisites: M4-OUT01, M3-UI01, M4-REP01.



## M5 — Reproducible experimental preparation (publication pending)

Recorded replay, isolated ground truth, pilot-defined/frozen protocol, scoring and repeated trials; no conclusions before evidence.

- **P1** M5-REP01: Record and replay common sensor inputs. Prerequisites: M2-QA01, M3-CON01.

- **P1** M5-PRO01: Define and freeze the pilot-informed evaluation protocol. Prerequisites: M3-CON01, M4-QA01, M5-REP01.

- **P1** M5-EVL01: Implement isolated ground-truth scoring and exports. Prerequisites: M5-PRO01.

- **P1** M5-TRI01: Run repeated comparisons and report reproducibility limits. Prerequisites: M5-EVL01.
