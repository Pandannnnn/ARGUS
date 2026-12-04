# M2-CAM01 evidence: synchronized stereo RGB and IMU sensing

Issue: [#86](https://github.com/Pandannnnn/ARGUS/issues/86). The contract was grilled and approved in the owner session on 2026-11-25 ([comment](https://github.com/Pandannnnn/ARGUS/issues/86#issuecomment-7166810234)). Recorded on 2026-12-04 on the M2 reference machine ([M2-RES01](m2-res01.md): 8 WSL2 processors, 8 GB, NVIDIA rendering). Run folders, bags and images stay in the git-ignored `data/runs/`.

## The rig

**One source of truth.** `simulation/rigs/stereo-v1.json` holds the owner-approved starting values. `simulation/scripts/generate_stereo_rig.py` turns it into:
- `simulation/models/x500_stereo/model.sdf`;
- `model.config`;
- `calibration.json`;
- `simulation/configs/gz_bridge_stereo.yaml`.

A test fails if any of these drift from the rig file.

| Setting | Value |
|---|---|
| Vehicle | `x500_stereo`, which includes PX4's stock `x500` unchanged. PX4 runs the stock x500 airframe 4001, and PX4's files are untouched. |
| Cameras | 2 RGB cameras, 640 × 480 at 20 Hz, 90° horizontal field of view, 25 cm baseline, triggered together on one rig link, with Gaussian image noise σ 0.007 |
| Mount | (0.19, 0, −0.045) m from `base_link`, pitched 45° nose-down |
| IMU | dedicated, on the same rig link, 200 Hz, with gyro and accelerometer noise as PX4's IMU model. PX4's own IMU still serves flight (ADR 0008). |
| Frames | `uav_1/base_link` (FLU), `uav_1/stereo_rig`, `uav_1/stereo_imu`, `uav_1/{left,right}_camera_optical` (z forward, x right, y down) |
| ROS topics | `/uav_1/stereo/{left,right}/image_raw` (`rgb8`), `/uav_1/stereo/{left,right}/camera_info`, `/uav_1/stereo/imu`, stamped with simulation time |
| Vision cones | the owner's request: a cyan cone per camera (3 m) on a **GUI-only visibility layer**, so the cameras never render it |

**Why that mount.** The first mount, (0.15, 0, 0.20) m, put the front propeller in the bottom of every image. The rig now sits just ahead of and below the body plate. The propeller disks (x 0.03–0.31 m, z +0.06 m) and the skids (x ≤ 0.125 m) are then above or behind it: the topmost view ray points 8° below horizontal (45° pitch minus the 36.9° half vertical field of view). The grill fixed "forward, 45° down", not the exact point.

**Running it:** `ARGUS_VEHICLE=x500_stereo bash simulation/scripts/sitl_executor.sh <scenario>`:
- spawns the model and starts the stereo bridge;
- copies `calibration.json` into the run folder;
- with `ARGUS_RECORD_STEREO=1`, also bags the stereo topics (about 37 MB/s).

Camera runs need a per-run copy of PX4's `server.config` that names the Harmonic OGRE2 plugin. With Gazebo Jetty also installed, `ogre2` otherwise resolves to Jetty's plugin and camera rendering crashes ([M2-RES01](m2-res01.md)). PX4's file stays unchanged.

## Acceptance

| Criterion | Status | Evidence |
|---|---|---|
| Synchronized simulation-time references for the stereo streams and the IMU | **Passed** (real SITL flight) | See *Streams* |
| Intrinsics, baseline, optical/body transforms and units pass calibration checks | **Passed** (real renders) | See *Calibration*; frame-geometry tests |
| Both later pipelines receive the same sensor streams | **Passed** | One rig and one set of ROS topics for every pipeline; nothing is method-specific |
| No stock stereo capability assumed | **Passed** | PX4's x500 has no stereo. The rig is ARGUS's own model, and PX4's models are untouched. |
| Identical calibrated streams, explicit extrinsics, source-time synchronization | **Passed** | `calibration.json` gives every transform; both cameras share one trigger and the simulation clock |
| PX4 initialization and aiding provenance audited; no simulator poses, spawn coordinates or truth topics used | **Passed** | See *Audit* |

## Calibration (`check_stereo_calibration.py`, run `cam01-calibration`)

The test world holds the model static and level 2 m up with a 9 × 7 checkerboard (12 cm squares). The board moves through 15 poses and matched left/right frames are grabbed over Gazebo transport. Rendering ran on the NVIDIA GPU. OpenCV calibrated each camera, then the pair.

| | Model (`calibration.json`) | Measured from images | Tolerance |
|---|---|---|---|
| fx, fy (left) | 320.0, 320.0 px | 320.39, 320.36 px | ±1 % |
| cx, cy (left) | 320, 240 px | 320.47, 239.58 px | ±2 px |
| Baseline | 0.250 m | **0.24994 m** | ±1 % |
| Rotation between the cameras | 0° | 0.04° | ≤ 0.25° |
| Reprojection RMS | | 0.11 px (each camera and the pair) | |

All 11 checks passed, using 15 of 15 views. Distortion came out effectively zero, as modelled.

## Streams (`check_stereo_stream.py`, run `cam01-flight2`, during a real flight)

The flight was dispatched through the backend and flew the demo route with the stereo rig to **completed**. Over 60 s of flight, recorded with the C++ `ros2 bag` recorder and analysed after the 2 s subscription warm-up:

| Check | Result |
|---|---|
| Left / right rate | **20.00 / 20.00 Hz** (frames 48 or 52 ms apart) |
| Left/right stamps identical | **985 of 985 pairs** |
| IMU rate | **199.8 Hz** (samples 4 or 8 ms apart) |
| IMU near every image | 985 of 985 images have an IMU sample within 8 ms |
| `camera_info` versus calibration | matches |
| Frame IDs, encoding, size | `uav_1/{left,right}_camera_optical`, `uav_1/stereo_imu`, `rgb8` 640 × 480 |
| Stamps follow `/clock` | yes |

**Timing note.** Gazebo steps physics every 4 ms (250 Hz) and sensors fire on those steps. A 20 Hz camera therefore alternates 48/52 ms and a 200 Hz IMU 4/8 ms, while the averages are exact and every stamp is the true simulation time. SLAM integrates real time gaps, so this is fine. A 250 Hz IMU would make the samples evenly spaced if pilots prefer that (a rig-file change).

**Delivery is lossless once running.** Over the same 12.5 s window, Gazebo produced 251 left frames, 251 right frames and 2,515 IMU samples. The ROS bag held all of them: 0 % missing.

Two things to know:
- **Python consumers cannot keep up with two raw 640 × 480 streams.** A live `rclpy` subscriber saw about 13 Hz. Use C++ or a bag.
- **A recorder that outlived its stop signal** wrote 1.8 GB at about 37 MB/s and saturated the disk. The backend then logged 12 `database is locked` errors (on telemetry and reads). The execution still completed and was recorded: the executor's journal retried its events. The check now stops the whole recorder group with escalating signals and deletes its bag by default. Raw stereo recording at this rate is a concern for #89.

## Resource cost (A/B scripted flight, `cam01-ab-x500` versus `cam01-ab-x500_stereo`, 8 CPUs, no GUI)

| | x500 | x500_stereo | Rig cost |
|---|---|---|---|
| Gazebo server CPU, mean | 61 % | 84 % | **+24 % of one core** |
| Gazebo server memory | 267 MB | 659 MB | **+392 MB** |
| ROS bridges (clock, plus stereo) | 16 %, 79 MB | 41 %, 168 MB | +24 %, +89 MB |
| GPU load / VRAM | 0 % / 7 MB | 29 % (max 51 %) / 223 MB | **+216 MB VRAM** |
| System CPU (of 8) | 22.6 % | 28.6 % | about +0.5 core |
| Gazebo real-time factor | 0.99 | 1.00 | unaffected |

Both flights passed. Added to the [M2-RES01 running table](m2-res01.md#running-table-for-later-m2-issues). The sampler now reports the stereo bridge as its own component.

## Audit: PX4 initialization and aiding, and no simulator truth

- **PX4's estimator uses simulated sensors only.** EKF2 on the stock x500 airframe runs its defaults:
  - GPS position and velocity fusion (`EKF2_GPS_CTRL=7`), with GPS as the height reference (`EKF2_HGT_REF=1`);
  - barometer (`EKF2_BARO_CTRL=1`) and magnetometer;
  - **external vision off** (`EKF2_EV_CTRL=0`), so no Gazebo odometry is fused;
  - optical flow and rangefinder only if such sensors exist, and the x500 has neither.

  Its inputs are the simulated IMU, GPS, barometer and magnetometer.
- **PX4's Gazebo bridge only republishes the world pose as ground truth.** It subscribes to `/world/<w>/pose/info` solely to publish `vehicle_*_groundtruth` uORB topics for logging. They are **not** exported over DDS, so ARGUS's ROS side cannot see them.
- **ARGUS reads no simulator truth.** The executor uses `vehicle_local_position` (the EKF2 output) for the mission frame and reads no ground-truth topic. The bridges carry only `/clock` and the rig's sensors.
- **Enforced by test.** A test fails if a bridge config ever carries pose, odometry or ground-truth topics, or if the executor references ground truth. The spawn pose is PX4's default origin and is never read by ARGUS.
- **Not yet in scope.** SLAM initialization from PX4's sensor-derived navigation (ADR 0026) belongs to #90/#91 and #99. This audit covers what exists now.

## Vision cones

- **Shown in the 3D view:** a cyan cone per camera on visibility layer 2. The cameras render only layer 1 (`<visibility_mask>1</visibility_mask>`).
- **Proven hidden from the cameras:** with the flag, the left camera's frame averaged RGB 188/188/188, plain background. With the flag removed it darkened to about 179, because the camera saw its own cone.
- **Context:** the GUI screenshot is in the static test world. While landed, the cones point into the ground.

## Checks

- `bash scripts/check`.
- `simulation/tests/test_stereo_rig.py`:
  - the committed outputs match the rig file;
  - the approved starting values;
  - the cameras look 45° down with correct optical axes;
  - baseline and intrinsics;
  - cones on a layer the cameras exclude;
  - bridges and executor free of simulator truth.
- `test_resources.py` for the stereo-bridge component.

These tests are controlled checks; the calibration, stream and flight results above are the real evidence.
