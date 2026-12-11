# M2-CAM01 evidence: synchronized stereo RGB and IMU sensing

Issue: [#86](https://github.com/Pandannnnn/ARGUS/issues/86). The contract was grilled and approved in the owner session on 2026-11-25 ([comment](https://github.com/Pandannnnn/ARGUS/issues/86#issuecomment-7166810234)). Recorded on 2026-12-04 on the M2 reference machine ([M2-RES01](m2-res01.md): 8 WSL2 processors, 8 GB, NVIDIA rendering). Run folders, bags and images stay in the git-ignored `data/runs/`.

## The rig

**One source of truth.** `simulation/rigs/stereo-v1.json` holds the owner-approved starting values. `simulation/scripts/generate_stereo_rig.py` turns it into:
- `simulation/models/x500_stereo/model.sdf`;
- `model.config`;
- `calibration.json`;
- `meshes/frustum.obj` (the vision-cone shape);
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
| Vision cones | the owner's request: each camera's view frustum (a cyan rectangular pyramid, 3 m long, 45° wide and 36.9° tall, generated from the intrinsics) on a **GUI-only visibility layer**, so the cameras never render it |

**Why that mount.** The first mount, (0.15, 0, 0.20) m, put the front propeller in the bottom of every image. The rig now sits just ahead of and below the body plate. The propeller disks (x 0.03–0.31 m, z +0.06 m) and the skids (x ≤ 0.125 m) are then above or behind it. Every view ray points below horizontal: the highest rays, through the top image corners, point 6.3° below, and the top-centre ray 8.1° below (45° pitch minus the 36.9° half vertical field of view). The grill fixed "forward, 45° down", not the exact point.

**Running it:** `ARGUS_VEHICLE=x500_stereo bash simulation/scripts/sitl_executor.sh <scenario>`:
- spawns the model and starts the stereo bridge;
- copies `calibration.json` into the run folder;
- with `ARGUS_RECORD_STEREO=1`, also bags the stereo topics (about 37 MB/s).

Camera runs need a per-run copy of PX4's `server.config` that names the Harmonic OGRE2 plugin. With Gazebo Jetty also installed, `ogre2` otherwise resolves to Jetty's plugin and camera rendering crashes ([M2-RES01](m2-res01.md)). PX4's file stays unchanged.

## Acceptance

| Criterion | Status | Evidence |
|---|---|---|
| Synchronized simulation-time references for the stereo streams and the IMU | **Passed** (real SITL flight) | See *Streams* |
| Intrinsics, baseline, optical/body transforms and units pass calibration checks | **Passed** (real renders) | See *Calibration*. The body/optical transforms are measured: in every view, the board pose in both optical frames is compared with the pose predicted from `calibration.json`. |
| Both later pipelines receive the same sensor streams | **Passed** | One rig and one set of ROS topics for every pipeline, with nothing method-specific. Both pipelines' input needs are checked in *SLAM input requirements*. |
| No stock stereo capability assumed | **Passed** | PX4's x500 has no stereo. The rig is ARGUS's own model, and PX4's models are untouched. |
| Identical calibrated streams, explicit extrinsics, source-time synchronization | **Passed** | `calibration.json` gives every transform; both cameras share one trigger and the simulation clock |
| PX4 initialization and aiding provenance audited; no simulator poses, spawn coordinates or truth topics used | **Passed** | See *Audit* |

## Calibration (`check_stereo_calibration.py`, run `cam01-calibration-r3` at `6eb9278`)

The test world holds the model static and level 2 m up with a 9 × 7 checkerboard (12 cm squares). The board moves through 15 poses and matched left/right frames are grabbed over Gazebo transport. Rendering ran on the NVIDIA GPU. OpenCV calibrated each camera, then the pair.

| | Model (`calibration.json`) | Measured from images | Tolerance |
|---|---|---|---|
| fx, fy (left) | 320.0, 320.0 px | 320.39, 320.36 px | ±1 % |
| cx, cy (left) | 320, 240 px | 320.47, 239.58 px | ±2 px |
| Distortion | none | a pure pinhole fit (distortion fixed at zero) leaves **0.11 px** RMS, the same as a fit with free distortion | ≤ 0.3 px |
| Baseline | 0.250 m | **0.24994 m**, along +x of the left optical frame | ±1 % |
| Rotation between the cameras | 0° | 0.04° | ≤ 0.25° |
| Body → optical transforms (each camera) | `base_link → *_camera_optical` | board centre within **7 mm** and board normal within **0.33°** of the prediction, in all 15 views and both cameras, at 1.8–3.2 m | 20 mm, 1° |
| Reprojection RMS | | 0.11 px (each camera and the pair) | |

All 15 checks passed, using 15 of 15 views.

**How the body/optical transforms are measured.** For every view, `solvePnP` (model intrinsics, no distortion) gives the board's centre and normal in each optical frame. They are compared with a prediction built from three things:
- `calibration.json`'s `base_link → camera` transforms;
- base_link's pose in the test world, resolved from the SDF with sdformat (x500's base_link sits 0.24 m above its model origin);
- the commanded board pose.

That covers the mount offset, the 45° pitch, the optical axis convention and the camera offsets, from rendered images rather than from the generator's own math.

**The check catches realistic errors.** Re-running it on the same images against deliberately wrong calibrations:

| Calibration | Worst board-centre error | Verdict |
|---|---|---|
| As committed | 7 mm | pass |
| Pitch 44° instead of 45° | 61 mm (normal 1.3°) | fail |
| Mount x +2 cm | 25 mm | fail |
| Mount z +2 cm | 26 mm | fail |
| base_link offset ignored | 237 mm | fail |

## Streams (`check_stereo_stream.py`, during real flights)

Run `cam01-flight5` at `6eb9278`: the scripted backend-authorized flight (`happy` scenario, `argus_flood` world) with the stereo rig. The check recorded 45 s of flight with the C++ `ros2 bag` recorder and analysed it after the 2 s subscription warm-up. All 10 checks passed:

| Check | Result |
|---|---|
| Left / right rate | **20.00 / 20.00 Hz** (frames 48 or 52 ms apart) |
| Left/right stamps identical | **809 of 809 pairs** |
| IMU rate | **199.9 Hz** (samples 4 to 28 ms apart) |
| IMU on both sides of every image | **809 of 809** images have an IMU sample at or before them and one at or after them, each within 10 ms (two IMU periods) |
| `camera_info` versus calibration | matches |
| Frame IDs, encoding, size | `uav_1/{left,right}_camera_optical`, `uav_1/stereo_imu`, `rgb8` 640 × 480 |
| Stamps follow `/clock` | yes |

The earlier run `cam01-flight2` (before the review fixes) gave the same rates over 60 s: 985 of 985 identical pairs, IMU at 199.8 Hz. Its IMU check then asked only for the *nearest* sample within 8 ms. Run on a bag with dropped IMU messages, the first flight's `stereo-check-bag`, the new two-sided check fails as it should (753 of 774 images bracketed).

**Timing note.** Gazebo steps physics every 4 ms (250 Hz) and sensors fire on those steps. A 20 Hz camera therefore alternates 48/52 ms and a 200 Hz IMU 4/8 ms, while the averages are exact and every stamp is the true simulation time. SLAM integrates real time gaps, so this is fine. A 250 Hz IMU would make the samples evenly spaced if pilots prefer that (a rig-file change).

**Delivery is lossless once running.** Over the same 12.5 s window, Gazebo produced 251 left frames, 251 right frames and 2,515 IMU samples. The ROS bag held all of them: 0 % missing.

**Recording raw stereo during a flight disturbs the flight on this machine.** This is a test-procedure limit, not a rig defect, but it matters for #89.

| Run | Stereo recorded during the flight | PX4 failsafe | Result |
|---|---|---|---|
| `cam01-ab-x500_stereo` | no | none | passed |
| `cam01-flight3` (at `6eb9278`) | no | none | passed |
| `cam01-flight2` | yes, 60 s | `offboard_control_signal_lost` and `fd_critical_failure`, then RTL during landing; a 6.6 s gap in PX4's `battery_status` | the executor recorded *completed*, because the failsafe came during landing |
| `cam01-flight5` (at `6eb9278`) | yes, 45 s | `offboard_control_signal_lost` at the moment the recorder stopped and flushed about 1.7 GB; the sampler shows 2–3 s machine-wide stalls there, and the backend logged `database is locked` | **failed**: PX4 flew RTL and landed it |
| `cam01-flight6` (trial: the check's bag in RAM, `/dev/shm`) | yes, 45 s | no disk stall and no `database is locked`, but Gazebo's simulation clock froze for about 25 s when the recorder stopped. PX4, in lockstep, then reported accel/IMU timeouts, an ESC failure and flight termination. | **failed** |

The failsafe flags come from the PX4 ulogs. The "battery warning" lines in `px4.log` are PX4's failsafe tone; the battery was at 50 % or more with no warning.

The rig's own streams were complete in every run. With the bag in RAM, the IMU gap fell to at most 8 ms (824 of 824 pairs, 200.0 Hz). Keeping the bag in RAM removed the disk stall but not the failure, so that trial was not kept. A heavy subscriber to the raw streams, and in particular one disconnecting mid-flight, can disturb this 8 GB WSL2 machine in more than one way.

That matters beyond this check. Later SLAM nodes subscribe to the same streams, so #89 and #91/#99 should measure it under their own load. Until then, run the stream check on flights that are sensor runs, not flight evidence; flights without it pass.

Two more things to know:
- **Python consumers cannot keep up with two raw 640 × 480 streams.** A live `rclpy` subscriber saw about 13 Hz. Use C++ or a bag.
- **A recorder that outlived its stop signal** wrote 1.8 GB at about 37 MB/s and saturated the disk. The backend then logged 12 `database is locked` errors (on telemetry and reads). The execution still completed and was recorded: the executor's journal retried its events. The check now stops the whole recorder group with escalating signals and deletes its bag by default. Raw stereo recording at this rate is a concern for #89.

## SLAM input requirements (ORB-SLAM3 and VINS-Fusion)

The grill left this check to implementation. Both stereo-inertial pipelines (ADR 0025) are built later, in #91 and #99, with their wrappers pinned from demonstrated builds. This section records what their inputs need and how the rig meets it, so neither needs a method-specific stream.

| Need | ORB-SLAM3 settings | VINS-Fusion config | This rig |
|---|---|---|---|
| Rectification | pinhole cameras plus `Stereo.T_c1_c2`, or a rectified pair | pinhole camera files; it undistorts each image | **Already rectified.** Distortion is zero (a pure pinhole fit leaves 0.11 px RMS), both cameras have identical K, the rotation between them is 0.04°, and the baseline lies along optical x. Configure pinhole, zero distortion and no rectification step. |
| Image encoding | grayscale | grayscale | `rgb8`; convert to mono on input (the usual ROS front ends do it with `cv_bridge`). Check this in the chosen wrapper. |
| Rates | camera FPS and `IMU.Frequency` | IMU at least as fast as the images | 20 Hz stereo and 200 Hz IMU, the same rates as EuRoC MAV, the stereo-inertial dataset both projects ship reference configs for |
| Stereo sync | one stamp per pair | pairs matched within a few ms | identical left/right stamps (see *Streams*) |
| IMU around each frame | integrated between frames | integrated between frames | an IMU sample at or before **and** at or after every image, within two IMU periods (see *Streams*) |
| IMU → camera extrinsics | `IMU.T_b_c1` | `body_T_cam0`, `body_T_cam1` | `calibration.json`, `stereo_imu → {left,right}_camera_optical`: translation (0, ±0.125, 0) m, rotation R = [[0, 0, 1], [−1, 0, 0], [0, −1, 0]] (quaternion xyzw −0.5, 0.5, −0.5, 0.5). The IMU frame is the rig link. |
| IMU noise (continuous time) | `IMU.NoiseGyro`, `IMU.NoiseAcc` | `gyr_n`, `acc_n` | `calibration.json` `noise`: gyro 6.17e−5 rad/s/√Hz and accelerometer 4.50e−4 m/s²/√Hz (per-sample σ over √200 Hz) |
| IMU bias random walk | `IMU.GyroWalk`, `IMU.AccWalk` | `gyr_w`, `acc_w` | none modelled (zero bias). The pipelines need small positive values: a tuning choice for #91/#99, recorded with their configs. |
| Camera–IMU time offset | — | `td`, `estimate_td` | 0: the cameras and the IMU stamp on the same simulation clock |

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

- **Shape** (length since changed to 20 m by #161, so the cones reach the ground at flight altitude; this record keeps the 3 m it was made with): each camera's view frustum, a rectangular pyramid 3 m long, 45° wide, 36.9° tall and 51.3° to the corners. The generator writes it as `meshes/frustum.obj` from the intrinsics. It replaces the first version's circular cone, which overstated the vertical coverage. The mesh needs normals: without them Gazebo drew it opaque white.
- **Shown in the 3D view:** cyan, on visibility layer 2. The cameras render only layer 1 (`<visibility_mask>1</visibility_mask>`).
- **Proven hidden from the cameras:**
  - In a test world, an observer camera that renders every layer shows the translucent cyan frustum on the drone. In the same render, the left stereo camera has **0** cyan pixels.
  - In the first version, removing the flag darkened the left frame from RGB 188 to about 179, because the camera saw its own cone.
- **Context:** while landed, the frustums point into the ground.

## Checks

- `bash scripts/check`.
- `simulation/tests/test_stereo_rig.py`:
  - the committed outputs match the rig file;
  - the approved starting values;
  - the cameras look 45° down with correct optical axes;
  - baseline and intrinsics;
  - the IMU → camera extrinsics compose to the body → camera ones;
  - the IMU noise densities are σ/√rate;
  - the vision cones are the rectangular frustum, on a layer the cameras exclude;
  - the stream check's IMU bracketing and its failed verdict on an empty bag (seen for real in `cam01-flight4`, whose flight never dispatched);
  - bridges and executor free of simulator truth.
- `test_resources.py` for the stereo-bridge component.

These tests are controlled checks; the calibration, stream and flight results above are the real evidence.
