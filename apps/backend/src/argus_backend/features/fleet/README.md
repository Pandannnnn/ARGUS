# Fleet

Status: implemented for M1-FLT01 (controlled telemetry; the real ROS 2 executor reports from M1-EXE01). Backend health is not vehicle readiness.

- `models.py`: `uavs` (registry and the one assigned-execution slot) and `uav_telemetry` (latest report per UAV).
- `registry.py`: add / list / retire, `assign_execution` and `release_execution` (for dispatch).
- `telemetry.py`: executor reports for its own UAV; older sequences ignored; availability changes logged in the active run.
- `availability.py`: explicit freshness, health, flight state and execution → available / busy / unavailable with reasons.
- `runtime.py`: executors report what their UAV's runtime loaded (PX4 namespace, Gazebo world, SLAM adapter identity); the latest per UAV is kept for launch verification (#97).
- `snapshot.py`: a plain-value UAV snapshot (assessment, battery, position) for mission readiness.
- `queries.py`, `views.py`, `schemas.py`: the fleet board with run, UAV and time references.

UAVs are managed with `argus-admin uavs add|list|retire`.
