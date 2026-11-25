# Sensor replay — planned

M5-REP01 moves to M2 while retaining its ID. Early raw stereo/IMU replay preserves calibration, capture keys, clocks, permitted initialization inputs, checksums and pacing/failures. It requires no perception, memory, VLM or fleet completion and cannot dispatch flight.

M3-CON01 later qualifies identical cached image-local detector/depth/VLM evidence through both adapters and the common memory worker. Cache no SLAM-derived world coordinates, poses or associations. Actual interactive inference and resource fit remain separate evidence. Follow [the experiment plan](../../docs/experiment-plan.md).
