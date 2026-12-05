# M5-REP01 evidence: record and replay common raw stereo and IMU inputs

Issue: [#89](https://github.com/Pandannnnn/ARGUS/issues/89). The contract is the owner-approved grill outcome of 2026-12-02 and its amendment of 2026-12-05 (*recording during flight*). The owner gave the start instruction on 2026-12-05. Recordings, archives and replay results stay in the git-ignored `data/`.

**Status: DRAFT.** The tool and its controlled tests are implemented. Check (a) has been run on the real #86 ulogs, and the MCAP reader on a real rosbag2 bag. **Every live Gazebo, replay and Docker result below is PENDING.** No live stack was started for this draft, because #73 measurements were running on the reference machine.

## What exists

`experiments/replay/raw_replay.py` (package `experiments/replay/argus_replay/`; see [its README](../../experiments/replay/README.md)) is a standalone tool, independent of the backend Run APIs and the dashboard:

- `record`:
  - attaches to a separately launched `x500_stereo` stack;
  - records the explicit allowlist ([`inputs-v1.json`](../../experiments/replay/inputs-v1.json)) with the C++ `ros2 bag record` (MCAP);
  - seals the archive: a capture index and a checksummed manifest;
  - writes the recording attempt result, with integrity and checks (a)–(c), as JSON and Markdown.
- `assess`, `verify`, `inspect`, `check-ulog` and `derive-fault`.
- `replay`, at 1× through a bounded queue, to a controlled consumer. The consumer is either in-process, or ROS publishing with a C++ bag consumer in replay domain 89.
- `compare`: capture identities, payload hashes and source stamps across replay attempts.

Recording and ROS publishing import ROS lazily. Everything else uses only the standard library, including the MCAP, CDR and ULog readers. Its tests therefore run in `bash scripts/check` without ROS or a simulator.

## Acceptance

| Criterion | Status | Evidence |
|---|---|---|
| A small calibration/development recording replays independently with stable capture identities, timestamps, frame/calibration provenance and configuration hashes | **PENDING** (live) | Controlled: `test_raw_replay_replay.py`, `test_raw_replay_archive.py`. Live: *Recordings* and *Replays* below. |
| The raw replay gate needs no detector, depth, person storage, memory, VLM, full M2 acceptance, fleet or final protocol | **Met by construction** | The tool reads only the allowlisted raw inputs and the rig calibration |
| Evaluator truth is segregated from replay inputs, and no flight dispatch is possible | Controlled **passed**; live **PENDING** | The allowlist refuses truth and flight-input topics. Replay publishes only allowlisted replay topics, never on `/fmu/`, in domain 89 (domain 0 is refused by default). A static test finds no simulator, executor, backend or dispatch entry point in the replay code. |
| Incomplete or corrupt recordings and missing calibration are refused explicitly; replay failures and pacing are retained | Controlled **passed**; live **PENDING** | Refusal codes, an overflow failure and pacing are in every attempt result. See *Refusals*. |
| Raw replay is not claimed as adaptive mission or full-inference resource evidence | **Met** | Stated in every attempt result (`limits`) and here |
| Both later estimator integrations consume the same raw input contract without waiting for visual caches (verification) | By design; actual consumption **PENDING** in #91/#99 | Replay publishes the live rig's topics, types and recorded bytes. These are the inputs the #86 *SLAM input requirements* section checked for ORB-SLAM3 and VINS-Fusion. Cache evidence has a reserved, unsealed `extensions/` hook keyed by capture key (M3-CON01). |
| Each actual Gazebo recording records its flight outcome and PX4 failsafe flags, or that no flight was dispatched | Check implemented; ulog part **verified on real ulogs**; live **PENDING** | See *Check (a) on the #86 ulogs* |
| No simulator freeze in the capture window (IMU arrival gap ≤ 0.5 s, mean real-time factor ≥ 0.9, thresholds recorded) | Controlled **passed**; live **PENDING** | See *Freeze investigation* and *Paused world* |
| The recorder stops only after landing or with the vehicle idle; failed recordings are retained and marked | Controlled **passed**; live **PENDING** | `test_raw_replay_record.py` |
| If the freeze cannot be avoided during capture, work stops and returns to the owner | **PENDING** | Decided by the freeze investigation |

## Check (a) on the #86 ulogs (actual PX4 ulogs, read-only)

`python3 experiments/replay/raw_replay.py check-ulog data/runs/<run>/ulog/*.ulg` was run on the owner's existing runs at this branch's first commit. Each run has a boot log (no flight) and one flight log.

| Run | Flight log | PX4 failsafe | Flight termination | Flags set during the failsafe | Navigation states | Check (a) |
|---|---|---|---|---|---|---|
| `cam01-flight3` (no recording) | `13_28_39.ulg`, armed 76.8 s | no | no | none | OFFBOARD → AUTO_LAND → OFFBOARD → AUTO_LOITER | **passes** (exit 0) |
| `cam01-flight5` (45 s recording to disk) | `13_38_35.ulg`, armed 50.8 s | **yes** | no | `offboard_control_signal_lost` | OFFBOARD → AUTO_RTL → OFFBOARD | **fails** (exit 1) |
| `cam01-flight6` (45 s recording to RAM) | `05_45_24.ulg`, armed 481.3 s | **yes**, 432.6 s | **yes** | `angular_velocity_invalid`, `attitude_invalid`, `battery_unhealthy`, `fd_esc_arming_failure`, `global_position_invalid(_relaxed)`, `local_altitude_invalid`, `local_position_invalid(_relaxed)`, `local_velocity_invalid`, `offboard_control_signal_lost` | OFFBOARD → AUTO_RTL → TERMINATION | **fails** (exit 1) |

This matches the #86 finding: offboard loss in flight5, and in flight6 the IMU/attitude timeouts, ESC failure and termination.
- **Flags already set at arming are excluded:** `auto_mission_missing`, `gcs_connection_lost` and `manual_control_signal_lost` (no RC or GCS in SITL).
- **A raised flag alone does not fail the check.** In the passing flight3, `offboard_control_signal_lost` rises when the executor hands over to AUTO_LAND, without a failsafe. So the verdict uses `vehicle_status.failsafe` and flight termination, and the flags are the explanation.
- **Cross-check:** pyulog 1.3.0 (from the user site, not a repository dependency) reads the same sample counts, failsafe samples (0, 1 and 812 while armed) and termination samples (809 in flight6).

## MCAP reader on a real rosbag2 bag

The standard-library reader was run on `cam01-flight3/bag` (rosbag2 0.26.11, libmcap 1.3.1, uncompressed chunks). It reads the same 31,879 messages as `rosbag2_py.SequentialReader`, with the same topics, receive times and payload SHA-256 values. Message order differs: the reader keeps file order, while `rosbag2_py` sorts by receive time.

The bag's `publish_time` holds the publisher's send time, distinct from the receive time. Check (b) uses it to tell a publisher stop (simulator or bridge) from a recorder stall.

## Freeze investigation (amendment decision 3): PENDING

Reproduce #86's simulation-clock freeze without a flight, before the recording mode is chosen:
- a static `argus_flood` stack with the stereo rig;
- a raw recorder started and stopped;
- the sentinel recorder (`/clock` + IMU) and the resource sampler kept running after the stop.

Do this once with the bag on disk and once in RAM. See *Live commands*, step 1.

| Run | Storage | (b) in the window | After the stop request: max IMU arrival gap, freeze seen | PX4 `battery_status` age (sampler) | Result |
|---|---|---|---|---|---|
| PENDING | disk | | | | |
| PENDING | ram | | | | |

**Decision on the storage mode:** PENDING, from these measurements (amendment decision 5).
- **If the freeze reproduces:** fix it only if the cause is a small ARGUS-side one. Otherwise document it and work around it; the recorder already stops only after landing.
- **If it cannot be avoided during capture:** stop and return to the owner with the evidence and options (decision 6).

## Recordings: PENDING

| Archive | Kind | Flight | Storage | Messages / span | (a) | (b) max gap / mean RTF | (c) | Verdict |
|---|---|---|---|---|---|---|---|---|
| `rep01-cal-1` | calibration / low motion | none | | | | | | PENDING |
| `rep01-dev-1` | development (demo-zone-a route: translation and turns) | dispatched | | | | | | PENDING |
| `rep01-paused-1` | deliberately paused world | none | | | | | | PENDING: must **fail** (b) |
| `rep01-unpaused-1` | unpaused control | none | | | | | | PENDING: must **pass** (b) |

## Replays: PENDING

Each accepted recording is replayed twice through the in-process consumer and twice through the ROS bag consumer, then compared.

| Archive | Sink | Attempts | Identity digest equal | vs archive (matched / missing / unexpected) | Achieved rate, max lateness | Result |
|---|---|---|---|---|---|---|
| `rep01-cal-1` | inprocess | 2 | | | | PENDING |
| `rep01-cal-1` | ros-bag-consumer | 2 | | | | PENDING |
| `rep01-dev-1` | inprocess | 2 | | | | PENDING |
| `rep01-dev-1` | ros-bag-consumer | 2 | | | | PENDING |

## Refusals and overflow

**Controlled (passed):**

| Case | Refusal code |
|---|---|
| Truncated bag | `file_incomplete` / `bag_corrupt` |
| Flipped byte | `file_hash_mismatch` / MCAP CRC |
| No closing magic | `bag_corrupt` |
| No `metadata.yaml` | `bag_incomplete` |
| Missing calibration | `calibration_missing` |
| `camera_info` that disagrees with the calibration | `calibration_mismatch` |
| Missing IMU, `camera_info`, image or clock | `missing_required_input` |
| A flight-input topic in the bag | `unexpected_topic` |
| Missing or corrupt manifest | `manifest_missing` / `manifest_corrupt` |
| An index that does not describe the bag | `index_mismatch` |
| An unlisted file | `unexpected_file` |
| A recording that is not accepted | `recording_not_accepted` (replay needs `--diagnostic`) |
| Rate above 1×, or below 1× without `--debug-pacing` | `rate_refused` |
| Slow consumer | `buffer_overflow`: the attempt fails, and released messages are delivered, not dropped |

**On the live recordings:** PENDING (`derive-fault` copies of `rep01-dev-1`, and an overflow replay).

## Docker offline replay: PENDING

The compose `replay` profile reuses the existing `argus-simulation:local` image, so no image change is needed:
- `network_mode: none`;
- the source mounted read-only;
- recordings from `ARGUS_REPLAY_DATA`;
- an entrypoint that runs only `raw_replay.py`.

| Step | Result |
|---|---|
| Image ID, `docker version` | PENDING |
| `verify` in the container | PENDING |
| Two in-process replays and `compare` | PENDING |
| Two ROS bag-consumer replays and `compare` | PENDING |
| Container has no network (only `lo`) | PENDING |

Docker Desktop's WSL integration was off in this distro when the draft was written (`docker` not found), so the compose file was not validated with `docker compose config`.

## Design choices made during implementation

- **Standard-library MCAP/CDR/ULog readers** rather than new dependencies (`mcap`, `pyulog` and their `numpy`):
  - verification and replay then run in CI, in any container and under the system Python;
  - the readers are cross-checked against `rosbag2_py` and pyulog above;
  - compressed MCAP chunks are refused explicitly; `ros2 bag record -s mcap` writes none by default.
- **Capture key:** `<recording_id>/<stream>/<seq>`, assigned once at sealing and stored with the source stamp and payload SHA-256. The ROS consumer cannot see keys, so they are recovered by content (stream, stamp, hash).
- **Calibration/low-motion recording:** the vehicle idle on the ground (no flight), as the conservative low-motion case. A slow hover would be a flight recording, with checks (a) and (c) for a flight.
- **Initialization references:** opt-in (`--with-init-refs`). The candidates are PX4's sensor-derived `vehicle_local_position_v1`, `vehicle_global_position` and `vehicle_attitude` (ADR 0026).
  - They are replayed under `/uav_1/replay/init_reference/…`, never on `/fmu/` names that a live executor reads.
  - Their stamp is PX4's microsecond timestamp. That it equals simulation time in lockstep is unverified until a live recording.
  - #90/#91/#99 decide which references are actually used.
- **Sentinel recorder:** a second, low-rate C++ recorder of `/clock` and the IMU. It keeps running for `--post-stop-observe-s` after the stop request, so a freeze when the raw recorder disconnects is measured; it is a diagnostic only.
- **Gap attribution:** the DDS publish time attributes each arrival gap to the publisher or to a recorder stall. Both fail (b).
- **ARGUS-side bounds:** two bounds that only make the checks stricter are recorded with the contract thresholds:
  - `startup_allowance_s` = 5 s, for DDS discovery to the first IMU arrival;
  - `max_vehicle_state_age_s` = 2 s, for the vehicle state behind (c).

  `--wait-for-topics-s` starts the capture window only once every rig topic is visible.
- **`ARGUS_HOLD_AFTER_S`** in `sitl_executor.sh` (default 2, unchanged behaviour): keeps a scripted scenario's stack up after landing. The external recorder can then stop after landing and observe the simulator before teardown.
- **Replay domain 89 and pacing:**
  - Replay runs in ROS domain 89, and domain 0 needs `--allow-domain-0`.
  - Lateness above 0.25 s fails the attempt (`pacing_lag`), so baseline playback is never silently slowed.
  - The queue holds 64 messages, about 58 MB with raw images.

## Checks

- `bash scripts/check`: PENDING (see the PR).
- Controlled tests in `experiments/replay/tests/` cover:
  - the formats;
  - the allowlist and isolation;
  - archive sealing and refusals;
  - checks (a)–(c);
  - 1× replay, overflow and comparison;
  - the recorder end to end, with a fake `ros2 bag record` subprocess: accepted, paused, flight, failsafe, timed stop in flight, escalation, dead recorder, RAM storage and topic wait;
  - the command line.

  They are controlled checks. The live results above are the real evidence.

## Live commands

Run these only when no other PX4/Gazebo stack is running; `sitl_executor.sh` refuses otherwise. The exact commands are in [development.md](../development.md#raw-stereoimu-record-and-replay-m5-rep01-manual) and [docker.md](../docker.md#offline-raw-replay-m5-rep01).
