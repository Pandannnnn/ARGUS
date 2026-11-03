# argus_bringup

ROS 2 (Jazzy, ament_python) bringup package.

- `sitl_smoke_route`: **developer smoke tool for M1-SIM01 (#8)**. It arms one PX4 SITL vehicle in offboard mode over uXRCE-DDS, flies the `mission_enu` route in `simulation/configs/sitl_smoke_route.yaml`, lands, and writes `telemetry.jsonl`, `events.jsonl` and `summary.json`, including the PX4/ROS simulation-timestamp consistency check. It has **no ARGUS mission authority**: it bypasses proposal, operator approval and backend validation and must never be used as application dispatch. Authorized execution belongs to M1-EXE01.
- `launch/sitl_smoke.launch.py`: Gazebo `/clock` bridge plus the smoke node on simulation time; it shuts down when the node exits.
- `argus_bringup/route.py`: ENU↔NED conversion and smoke-route bounds (≤ 20 m altitude, ±50 m box), with unit tests in `test/`.

Unique UAV namespaces/frames for three UAVs, calibration and stereo configuration remain later work.
