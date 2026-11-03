---
status: accepted
---

# Verify one native simulation baseline before expanding

Adopt Ubuntu 24.04 in WSL2, ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0 SITL, Micro-XRCE-DDS-Agent v2.4.3 and matching pinned `px4_msgs` as the **integration candidate**. Use the DDS connection for PX4/ROS and `ros_gz_bridge` for Gazebo sensors/clock. Begin natively in the Linux filesystem rather than containerizing the entire simulator immediately or selecting the already-installed Gazebo Jetty by convenience.

Acceptance of this direction is not evidence of a working combination. M1-SIM01 must prove takeoff, route, landing and telemetry, then record exact working revisions and launch commands. The stereo rig and three-UAV resource envelope need separate later gates. Version incompatibility or insufficient resources must be recorded and resolved explicitly; silently following moving upstream branches would undermine reproducibility.

Source: [Q3–Q4 and Q30](../decisions/grilling-record.md); [candidate dependency record](../../dependencies/README.md).
