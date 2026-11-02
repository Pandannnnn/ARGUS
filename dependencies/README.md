# External dependency candidate

The approved integration candidate is Ubuntu 24.04 / ROS 2 Jazzy / Gazebo Harmonic / PX4 v1.17.0 / Micro-XRCE-DDS-Agent v2.4.3 with matching `px4_msgs`.

The JSON manifest records candidates, not a verified installation. The first SITL issue must record actual source commits/package versions, vehicle and scene, build/launch commands, bridge settings and flight evidence. Resolve the versioned PX4 general-guide/DDS-guide differences through that integration gate.

Keep external repositories, model weights and generated artifacts outside tracked application source. Pin rather than using moving `main`/`latest` references. The later stereo rig and SLAM wrapper revisions have separate feasibility gates.
