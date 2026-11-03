# M1-SIM01 evidence — one-UAV ROS 2 / PX4 / Gazebo SITL

Issue: [#8](https://github.com/Pandannnnn/ARGUS/issues/8). Recorded 2026-11-03 on the owner's development machine. This is **real simulator integration evidence** for one simulated UAV. It is not physical flight, SLAM-dependent localization, three-UAV operation or authorized ARGUS mission dispatch.

## Result

At commit `0cc90b0d3eda780ab8d33a088e9aa6b100f92331`, three clean-state runs of `simulation/scripts/sitl_smoke.sh` all flew the full route. Each took off to 5 m, flew the configured 10 m box in `mission_enu`, landed and disarmed. **Two passed every check (runs C and D, consecutive).** One, run `sim01-20261103T121241Z`, **failed the strict timestamp check** on a single transient outlier, described below.

| | Run C `sim01-20261103T121333Z` | Run D `sim01-20261103T121535Z` |
|---|---|---|
| Result | passed | passed |
| Takeoff reached (sim s) | 15.1 | 17.0 |
| Landed and disarmed (sim s) | 39.0 | 40.6 |
| Maximum altitude (m) | 5.25 | 5.21 |
| PX4 `VehicleLocalPosition` samples | 1606 | 1614 |
| Receipt sim time − PX4 `timestamp`, min / median / max (ms) | 0 / 4 / 8 | 0 / 4 / 8 |
| Non-monotonic PX4 or `/clock` samples | 0 / 0 | 0 / 0 |
| Bag duration / messages | 36.3 s / 10385 | 36.7 s / 10488 |
| Wall time, bringup to teardown | 49 s | 52 s |

Route milestones in `mission_enu` (east, north, up in m; acceptance radius 0.5 m):

| Milestone | Target | Run C position | Run D position |
|---|---|---|---|
| takeoff | 0, 0, 5 | 0.02, 0.03, 4.54 | 0.00, −0.06, 4.50 |
| waypoint 0 | 5, 5, 5 | 4.69, 4.77, 4.98 | 4.67, 4.78, 4.91 |
| waypoint 1 | 5, −5, 5 | 5.08, −4.59, 5.04 | 5.10, −4.55, 5.00 |
| waypoint 2 | −5, −5, 5 | −4.66, −5.07, 5.06 | −4.54, −5.08, 5.01 |
| waypoint 3 | −5, 5, 5 | −5.08, 4.55, 5.06 | −5.09, 4.59, 5.03 |
| waypoint 4 | 0, 0, 5 | −0.21, 0.40, 5.04 | −0.15, 0.41, 5.01 |
| landed and disarmed | — | 1.39, −1.35, −0.03 | 1.40, −1.38, −0.07 |

Timestamp check: with `UXRCE_DDS_SYNCT=0`, PX4 message timestamps stay on PX4 time, which PX4 SITL locks to the Gazebo clock. The smoke node runs with `use_sim_time` on the bridged `/clock`. It compares its receipt time with each `VehicleLocalPosition.timestamp` and accepts the run only when **every** offset is within ±100 ms and both clocks are monotonic.

**Timestamp finding (run `sim01-20261103T121241Z`, flight completed, check failed).** One sample had PX4 time 316 ms ahead of the bridged ROS `/clock`. All other samples were within 0–8 ms (median 4 ms, p99 8 ms). The bag recorder, a separate process, observed the same −316 ms outlier at the same moment, so it is not an artifact of the smoke node. The bagged `/clock` shows two wall-time delivery stalls of 334 ms and 941 ms, during which simulation time advanced only 4 ms. This 4-CPU WSL2 host briefly stalls the lockstep simulation, and during such a stall the bridged ROS `/clock` can lag PX4's own DDS stream by about 0.3 s. The time base is shared and monotonic, but **ROS `/clock` is not a sub-second freshness reference under load**. M1-EXE01 and M1-FLT01 should judge telemetry freshness from PX4 message timestamps, not from the bridged ROS clock. The strict check was kept unchanged.

Observation: PX4 lands at its current position. The vehicle still has route velocity when the land command follows the last waypoint, so it touches down about 1.9 m from that waypoint. This is within the smoke box. Later route validation and execution should account for it.

Tooling behavior verified after the review fixes (the interrupt run at `d09fc31`, the others at `0cc90b0`; the only change between them is the 6-line process-group check):

| Check | Result |
|---|---|
| Another stack is running (decoy process named `gz sim …`) | The script exits 1 before starting, lists the process and **leaves it running** |
| SIGTERM to the script mid-landing (`sim01-20261103T121149Z`) | Exit 143. `summary.json` written as `failed`, "interrupted in landing before completion", with the milestones reached. Bag finalized with `metadata.yaml`. No leftover processes. |
| Normal teardown | Each component runs in its own process group (verified at start). Only those groups are stopped, and no processes remain after any run. |

### Re-verification after the approval-review nits (`d5e8da2`)

Commit `d5e8da269b2fd1b5e507f35bcf8359a7a579f69c` makes these changes:
- closes the run log before writing `SHA256SUMS`;
- adds a wall-clock limit on the route flight (`ARGUS_SMOKE_TIMEOUT_S`, default 600 s);
- refuses to run unless PX4, the XRCE Agent and `px4_msgs` match the pins in `dependencies/simulation-candidate.json`;
- rejects non-finite route values;
- marks staged changes as dirty.

Three clean-state runs at that commit, all with a clean tree:

| Run | Result | Takeoff → landed and disarmed (sim s) | Timestamp offset min / median / max (ms) | `sha256sum -c SHA256SUMS` |
|---|---|---|---|---|
| `sim01-20261103T131359Z` (E) | passed | 19.7 → 43.3 | 0 / 0 / 8 | all entries verify |
| `sim01-20261103T131505Z` | failed as intended: `ARGUS_SMOKE_TIMEOUT_S=20` stopped the route after waypoint 3 | — | — | all entries verify |
| `sim01-20261103T131557Z` (F) | passed | 15.9 → 39.6 | −4 / 4 / 16 | all entries verify |

The timeout run behaved as intended:
- `WALL_CLOCK_TIMEOUT.txt` was written.
- `summary.json` recorded `failed`, "interrupted in route before completion", with the milestones reached.
- The bag was finalized with `metadata.yaml`, the script exited 1 with `RESULT: failed (wall-clock timeout)`, and no processes remained.

In runs before `d5e8da2`, the `sitl_smoke.log` entry in `SHA256SUMS` is stale, because the log was written after the checksums. The other entries, including the ULogs, bags and summaries quoted here, verify.

| File | Run E SHA-256 | Run F SHA-256 |
|---|---|---|
| PX4 ULog | `32094fe998e12452c57cd5d9783b879000634fe10127f2953c9f4e5365059298` (`13_14_13.ulg`) | `18f5cb0c9d2abc7c387ff263e4d80582dba441ab67e56cac6540a15b98a36645` (`13_16_11.ulg`) |
| `bag/bag_0.mcap` | `107ea0b49f1d171e21edd2255fbf20f85fc7d975821768a77899a31a2d4cf1bf` | `5a7e10fa2728e18c7e2d7dc9eed8f97153c371513fa13d0edce70b3bbc9daa06` |
| `route/summary.json` | `8a673d2fa61b65551f6fd1cf9ca9b3540a2e99b37c8c4673708bb878de1d0209` | `8ee514cf8dcaa3521c3157af89043aba80bf328c08796ba1491def97ba15a74b` |

## Retained artifacts (outside Git)

Each run directory `data/runs/sim01-<UTC>/` is git-ignored. It contains `env.txt` (versions and resources), `px4-params.txt`, `px4.log`, `agent.log`, `launch.log`, `sitl_smoke.log`, the PX4 ULog, the MCAP bag with `metadata.yaml` and `bag-info.txt` (`/clock`, PX4 status, local position, land detection and the commands sent), `route/{telemetry,events}.jsonl`, `route/summary.json` and `SHA256SUMS`.

| File | Run C SHA-256 | Run D SHA-256 |
|---|---|---|
| PX4 ULog | `ae210aca044594d80d0cb0a3c7a44a18d25b90fe99cb4bd251b4675d773d0fa8` (`12_13_47.ulg`) | `6c8b2e5fefd92c9955bca70b8dc71413b6dff18f80de1571fe0a570e65c2cf2c` (`12_15_48.ulg`) |
| `bag/bag_0.mcap` | `220674a9f6ba5714ff534ed924314fd183087f42246a979fa783fa6e02449d9d` | `b64a92c8b0d65e7c95b5530e323648302232c85d6af5b57308547a9fdd16af85` |
| `route/summary.json` | `9132dc14c8010610bd4da660a1bb8b4bb085831c52a70848480f83d7dc48f4c9` | `27af129569985f052a2f61b7081880f07c6b1b75a5ce78999f98c12b6ab9b150` |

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
| `sim01-20261103T112211Z`, `…112303Z` | Passed from an uncommitted tree | Repeated at commit `a05eb19` |
| `sim01-20261103T112418Z`, `…112511Z` | Both passed at `a05eb19` (timestamp offsets 0–8 and −4–12 ms) | Superseded after the PR #57 review changed the node and process handling |
| `sim01-20261103T121135Z` | Deliberate: refused to start beside a decoy `gz sim` process | Expected behavior |
| `sim01-20261103T121149Z` | Deliberate: SIGTERM mid-landing | Failure summary and finalized bag (see above) |
| `sim01-20261103T121241Z` | Flight completed; strict timestamp check failed (−316 ms transient `/clock` lag) | Diagnosed above and kept as a finding; the check was not relaxed |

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
