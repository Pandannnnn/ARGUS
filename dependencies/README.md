# External simulation dependencies

The one-UAV integration stack is **verified for M1-SIM01**: Ubuntu 24.04 (WSL2), ROS 2 Jazzy, Gazebo Harmonic, PX4 v1.17.0, Micro-XRCE-DDS-Agent v2.4.3 and `px4_msgs` at the commit matching PX4 v1.17.0. [`simulation-candidate.json`](simulation-candidate.json) pins exact revisions and package versions, and [the evidence](../docs/evidence/m1-sim01.md) records commands, results, deviations and artifact checksums. [ADR 0006](../docs/adr/0006-candidate-simulation-baseline.md) records the rationale.

External checkouts live outside the repository (default `~/argus-deps`, override with `ARGUS_DEPS`). Install host packages with `simulation/scripts/setup_sitl_host.sh` (your user; it prompts for sudo). Gazebo Jetty may coexist; source `simulation/scripts/gz_harmonic_env.sh` to select Harmonic. Keep external repositories, model weights and generated artifacts outside tracked source. Pin rather than using moving `main`/`latest` references.

Verification covers one simulated UAV only. The stereo rig, SLAM wrapper revisions and the three-UAV resource envelope have separate later gates.
