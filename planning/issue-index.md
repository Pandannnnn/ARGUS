# ARGUS implementation index

GitHub issues are the current work contracts. These links preserve the original publication order; labels do not launch workers.

Only M1 is active/open. M2–M5 GitHub issues were deleted at the owner’s request; their unpublished task specifications remain in the local plan. Do not recreate them without explicit authorization.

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
