# M1-SIM01 evidence — one-UAV ROS 2 / PX4 / Gazebo SITL

Issue: [#8](https://github.com/Pandannnnn/ARGUS/issues/8). Recorded 2026-11-03 on the owner's development machine. This is **real simulator integration evidence** for one simulated UAV. It is not physical flight, SLAM-dependent localization, three-UAV operation or authorized ARGUS mission dispatch.

## Result

Two consecutive runs of `simulation/scripts/sitl_smoke.sh` from a clean process state at commit `a05eb19daf1449588e8aa32a975b80f48129c8ed` both **passed**. Each run took off to 5 m, flew the configured 10 m box in `mission_enu`, landed and disarmed. ROS 2 telemetry and the Gazebo clock stayed on one simulation time base.

| | Run A `sim01-20261103T112418Z` | Run B `sim01-20261103T112511Z` |
|---|---|---|
| Result | passed | passed |
| Takeoff reached (sim s) | 16.3 | 15.5 |
| Landed and disarmed (sim s) | 39.9 | 39.1 |
| Maximum altitude (m) | 5.21 | 5.21 |
| PX4 `VehicleLocalPosition` samples | 1586 | 1612 |
| Receipt sim time − PX4 `timestamp`, min / median / max (ms) | 0 / 4 / 8 | −4 / 4 / 12 |
| Non-monotonic PX4 or `/clock` samples | 0 / 0 | 0 / 0 |
| Bag duration / messages | 35.3 s / 10202 | 36.7 s / 10424 |
| Wall time, bringup to teardown | 50 s | 51 s |

Route milestones in `mission_enu` (east, north, up in m; acceptance radius 0.5 m):

| Milestone | Target | Run A position | Run B position |
|---|---|---|---|
| takeoff | 0, 0, 5 | 0.02, −0.01, 4.50 | 0.01, 0.05, 4.50 |
| waypoint 0 | 5, 5, 5 | 4.71, 4.79, 4.89 | 4.65, 4.72, 4.92 |
| waypoint 1 | 5, −5, 5 | 5.06, −4.53, 4.98 | 5.08, −4.60, 4.99 |
| waypoint 2 | −5, −5, 5 | −4.52, −5.09, 5.02 | −4.51, −5.03, 5.03 |
| waypoint 3 | −5, 5, 5 | −5.07, 4.57, 5.04 | −5.04, 4.52, 5.04 |
| waypoint 4 | 0, 0, 5 | −0.17, 0.37, 5.03 | −0.21, 0.38, 5.03 |
| landed and disarmed | — | 1.32, −1.28, −0.08 | 1.38, −1.37, −0.03 |

Timestamp check: with `UXRCE_DDS_SYNCT=0`, PX4 message timestamps stay on PX4 time, which PX4 SITL locks to the Gazebo clock. The smoke node runs with `use_sim_time` on the bridged `/clock`. It compares its receipt time with each `VehicleLocalPosition.timestamp` and accepts the run when every offset is within ±100 ms and both clocks are monotonic. The small negative offsets are the bridged `/clock` lagging PX4 by one or two clock messages.

Observation: PX4 lands at its current position. The vehicle still has route velocity when the land command follows the last waypoint, so it touches down about 1.9 m from that waypoint. This is within the smoke box. Later route validation and execution should account for it.

## Retained artifacts (outside Git)

Each run directory `data/runs/sim01-<UTC>/` is git-ignored. It contains `env.txt` (versions and resources), `px4-params.txt`, `px4.log`, `agent.log`, `sitl_smoke.log`, the PX4 ULog, the MCAP bag (`/clock`, PX4 status, local position, land detection and the commands sent), `route/{telemetry,events}.jsonl`, `route/summary.json` and `SHA256SUMS`.

| File | Run A SHA-256 | Run B SHA-256 |
|---|---|---|
| PX4 ULog | `48436c98cb9f82624bfc173bba891e49a098299add281e25bdf1e6d2a54a734e` (`11_24_31.ulg`) | `fffe17f5304020f91dff2f9fb201677dc7277ede9e1fb76eac79f10ae0b84c72` (`11_25_26.ulg`) |
| `bag/bag_0.mcap` | `77502ea20cd73d07bc2d37119458f6a53d980e4002a9f2e12973b6758378ec4f` | `78e58e104045d6913de2dc3c36aa9a8119b0eafa007a987c2acf776717d1af95` |
| `route/summary.json` | `7733d486d3a345e127fbc8f72ddb9de4feab470873e7049af1693b329337a48e` | `4ef09f0c5d33c335f68e256bf68b4c7f324b855e0a5b5c9d1226fd0210ac5308` |

## Verified stack

| Component | Version / revision |
|---|---|
| Host | Windows WSL2, Ubuntu 24.04.3, kernel 6.18.54.1-microsoft-standard-WSL2, 4 CPUs, 5.9 GB RAM (about 3.0 GB available at start), RTX 3050 Laptop 4 GB (not required; Gazebo ran headless) |
| ROS 2 | Jazzy: `ros-jazzy-ros-base` 0.11.0-1noble.20261006.035407, apt source `ros2-apt-source` 1.3.0 |
| Gazebo | Harmonic: `gz-harmonic` 1.0.0-1~noble, gz-sim 8.15.0, gz-transport 13.6.0 |
| ROS–Gazebo bridge | `ros-jazzy-ros-gz` 1.0.24-1noble.20261006.041805, `ros-jazzy-ros-gz-bridge` 1.0.24-1noble.20260920.234644 |
| Bag storage | `ros-jazzy-rosbag2-storage-mcap` 0.26.11-1noble.20260911.143733 |
| PX4-Autopilot | `v1.17.0`, `d6f12ad1c4f70ad3230afd7d86e971421e02fef4`, SITL target `px4_sitl_default` |
| Micro-XRCE-DDS-Agent | `v2.4.3`, `73622810d984349b80bbac0ef55fc0b694d62222` (bundled Fast-DDS 2.14.7), installed to a local prefix |
| px4_msgs | `86d8239e962f6939e05c3737784f60c02fa884db` (`release/1.17`). Every `.msg` file is byte-identical to PX4 v1.17.0 `msg/` and `msg/versioned/`. |
| Vehicle / world | `gz_x500` (SYS_AUTOSTART 4001), world `default` |
| DDS namespace | `PX4_UXRCE_DDS_NS=uav_1`, UDP 8888; versioned topics such as `/uav_1/fmu/out/vehicle_status_v1` |

## Deviations from defaults, all deliberate

- **Gazebo Jetty is also installed.** The `gz` front end runs the newest library it finds, so `simulation/scripts/gz_harmonic_env.sh` points `GZ_CONFIG_PATH` at the Harmonic CLI configs only, and sets `GZ_DISTRO=harmonic` so PX4's Gazebo plugins link against gz-sim 8 and gz-transport 13. Jetty stays installed and remains the system default.
- **`UXRCE_DDS_SYNCT=0`.** This keeps PX4 message timestamps on simulation time instead of shifting them to the agent's OS clock.
- **`NAV_DLL_ACT=0`.** It replaces the airframe default of 2 (return to launch on MAVLink GCS link loss). ARGUS uses no MAVLink ground-control station; operator supervision is the ARGUS dashboard. The airframe default makes PX4 refuse to arm ("Preflight Fail: No connection to the GCS"). The value is set at runtime with `px4-param` after PX4 reports that startup finished, and is recorded in `px4-params.txt`. An environment override equal to the built-in default is not stored, and the airframe's `set-default` would win. The offboard-link-loss failsafe (`COM_OBL_RC_ACT=0`, default) and all other PX4 failsafes are unchanged.
- **Fresh PX4 working directory per run** (`-w <run>/px4-rootfs`). Each run starts with clean parameters and logs, using the build's `gz_env.sh`.

## Failures found on the way (retained runs)

| Run | Failure | Resolution |
|---|---|---|
| `sim01-20261103T105139Z` | Agent missing `libmicroxrcedds_agent.so.2.4`; Gazebo world `/default.sdf` not found | Agent `lib/` on `LD_LIBRARY_PATH`; copy `gz_env.sh` into the per-run working directory |
| `sim01-20261103T105455Z` | Never ready: "No connection to the GCS" | Grilled with the owner; `NAV_DLL_ACT=0` for SITL |
| `sim01-20261103T110927Z` | Same: the environment override was not stored | Runtime `px4-param set` |
| `sim01-20261103T111127Z` | Flight passed, but the over-broad process pattern killed the launching shell; teardown and checksums never ran (`INTERRUPTED.txt`) | Patterns anchored to the stack's executables |
| `sim01-20261103T111243Z` | Never ready: the override raced the airframe defaults | Override applied only after "Startup script returned successfully" |
| `sim01-20261103T111450Z`, `…111600Z`, `…111745Z`, `…111951Z` | Flights passed; bag lacked `metadata.yaml` because background jobs ignore SIGINT and the recorder was force-killed | Recorder stopped first with SIGTERM; the run fails if bag metadata is missing |
| `sim01-20261103T112211Z`, `…112303Z` | Passed from an uncommitted tree | Repeated at commit `a05eb19` (runs A and B above) |

## Reproduce

```bash
bash simulation/scripts/setup_sitl_host.sh           # once, as your user (sudo prompts); see dependencies/README.md
source simulation/scripts/gz_harmonic_env.sh
make -C ~/argus-deps/PX4-Autopilot px4_sitl j=3      # 3 min 22 s here
(cd ~/argus-deps/ws_px4 && source /opt/ros/jazzy/setup.bash && colcon build --packages-select px4_msgs)  # about 7 min
(cd runtime/ros2_ws && source /opt/ros/jazzy/setup.bash && source ~/argus-deps/ws_px4/install/setup.bash \
  && colcon build --packages-select argus_bringup)
bash simulation/scripts/sitl_smoke.sh                # exit 0 only when the route summary passes
```

## Limits

- The smoke route node is a developer tool with **no ARGUS mission authority**. It bypasses proposal, operator approval and backend validation, and it is not the executor (M1-EXE01).
- Gazebo ran headless. Resource use was not profiled beyond the absence of failures with about 3 GB of RAM available. The three-UAV resource envelope remains a later gate.
- CI only builds and unit-tests `px4_msgs` and `argus_bringup`; it never runs PX4, Gazebo or a flight.
