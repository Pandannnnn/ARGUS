# M5-REP01 evidence: record and replay common raw stereo and IMU inputs

Issue: [#89](https://github.com/Pandannnnn/ARGUS/issues/89). The contract is the owner-approved grill outcome of 2026-12-02 and its amendment of 2026-12-05 (*recording during flight*). The owner gave the start instruction on 2026-12-05. Recordings, archives and replay results stay in the git-ignored `data/`.

**Status:** live recordings, replays and refusals are done on the owner's reference laptop (8 GB WSL2, NVIDIA through D3D12, PX4 v1.17.0, Gazebo Harmonic 8.15.0) at `e0cfe72`. The Docker offline replay passed with the in-process consumer; the ROS consumer inside Docker is a follow-up, [#136](https://github.com/Pandannnnn/ARGUS/issues/136). The archives' evidence stays in the git-ignored `data/replay/`.

**The contract changed once during the work.** The owner decided storage and retention on 2026-12-05 ([comment](https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7439744445)). Recordings are written to disk with lossless zstd compression; RAM capture was removed. Each recording's bag is pruned after it has been verified, replayed twice and compared, and its evidence is kept.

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
| A small calibration/development recording replays independently with stable capture identities, timestamps, frame/calibration provenance and configuration hashes | **Met** | Native: `rep04-cal-1` and `rep04-dev-1`, each replayed twice in-process and twice through ROS. Every attempt matched every capture identity, payload hash and source stamp, and every pair compared identical. Docker, offline: both recordings twice in-process, identical. See *Replays* and *Docker offline replay*; ROS inside Docker is #136. |
| The raw replay gate needs no detector, depth, person storage, memory, VLM, full M2 acceptance, fleet or final protocol | **Met by construction** | The tool reads only the allowlisted raw inputs and the rig calibration |
| Evaluator truth is segregated from replay inputs, and no flight dispatch is possible | **Met** (controlled and live) | The allowlist refuses truth and flight-input topics. Replay publishes only allowlisted replay topics, never on `/fmu/`, in domain 89 (domain 0 is refused by default). A static test finds no simulator, executor, backend or dispatch entry point in the replay code. |
| Incomplete or corrupt recordings and missing calibration are refused explicitly; replay failures and pacing are retained | **Met** (controlled and live) | Five faulty copies of `rep04-cal-1` were refused with the right codes. The overflow attempt failed with `buffer_overflow`. Pacing and lateness are in every attempt result. See *Refusals*. |
| Raw replay is not claimed as adaptive mission or full-inference resource evidence | **Met** | Stated in every attempt result (`limits`) and here |
| Both later estimator integrations consume the same raw input contract without waiting for visual caches (verification) | By design; actual consumption **PENDING** in #91/#99 | Replay publishes the live rig's topics, types and recorded bytes. These are the inputs the #86 *SLAM input requirements* section checked for ORB-SLAM3 and VINS-Fusion. Cache evidence has a reserved, unsealed `extensions/` hook keyed by capture key (M3-CON01). |
| Each actual Gazebo recording records its flight outcome and PX4 failsafe flags, or that no flight was dispatched | **Met** | `rep04-dev-1`: flight without PX4 failsafe, armed 76.9 s, from its ulog. The no-flight recordings say so. See also *Check (a) on the #86 ulogs*. |
| No simulator freeze in the capture window (IMU arrival gap ≤ 0.5 s, mean real-time factor ≥ 0.9, thresholds recorded) | **Met** | Accepted recordings: largest gap 38–58 ms, mean real-time factor 1.0. The paused world fails as it must: a 5.31 s gap. Arrival times are corrected for WSL wall-clock steps; see *Freeze investigation*. |
| The recorder stops only after landing or with the vehicle idle; failed recordings are retained and marked | **Met** | `rep04-dev-1` stopped after landing and disarming, and the no-flight recordings with the vehicle idle. Failed recordings keep their evidence and are refused for replay. |
| If the freeze cannot be avoided during capture, work stops and returns to the owner | **Done** | The owner decided storage after the investigation (see above). With compression, the clock-step correction and network isolation, capture runs without freezes. |

## Check (a) on the #86 ulogs (actual PX4 ulogs, read-only)

`python3 experiments/replay/raw_replay.py check-ulog data/runs/<run>/ulog/*.ulg` was run on the owner's existing runs at `cfb964b`. Each run has a boot log (no flight) and one flight log.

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

## Freeze investigation (amendment decision 3)

All runs are a static `argus_flood` stack with the stereo rig and no flight, unless stated.

**1. Raw recorder started and stopped, 45 s per cycle, 3 cycles per configuration.** A probe logged `/clock` and IMU arrivals.

| Configuration | In the capture windows | Around and after the stops | PX4 |
|---|---|---|---|
| Uncompressed bag to disk, pinned PX4 | gaps up to **11.8 s** (machine-wide disk stall) | many 0.3–2.8 s gaps while the recorder flushed | `Accel #0 fail: TIMEOUT!` ×7 |
| Uncompressed bag to disk, PX4 with the #73 lockstep fix | 1.06–1.10 s | up to 2.77 s | 6 timeouts |
| Bag in RAM (`/dev/shm`), pinned PX4, another agent's tests running | 1.23–1.52 s (cycles 2–3) | ~1.2 s gaps every ~34 s, also between recordings | none |
| Bag in RAM, PX4 with the lockstep fix | ≤ 12 ms | 0.95 s and 1.36 s | none |

- **#86's 25 s freeze did not reproduce.**
- **Uncompressed disk capture really froze the simulator.** PX4 logged accel timeouts.
- **RAM capture worked on an idle machine, and was then removed.** One landed flight is about 3 GB in `/dev/shm`, and on 2026-12-05 that exhausted WSL's memory and crashed the VM (`rep01-dev-3`).

**2. Compressed to disk (`zstd_fast`, ~0.4 MB/s instead of ~37 MB/s).** Gaps of 0.5–1.9 s remained. So the remaining gaps were not caused by disk writes.

**3. Isolation: Gazebo alone, no PX4, no drone.** Each run is 5 minutes, with a monotonic ticker in a separate process.

| Run | Gaps > 0.5 s | Ticker stalls |
|---|---|---|
| Stack, no camera subscriber / raw image subscriber writing nothing | 3 / 4 | — |
| Stack, plain x500 (no cameras) | 10: **1.3 s every 31.6 s** | 0 |
| Same, `GZ_IP=127.0.0.1` for every process | same pattern | 0 |
| Gazebo alone, `argus_flood` / PX4's empty `default` world | same pattern | 0 |

**4. `strace` during one gap: no thread made a single system call.** Comparing `time.time()` with `time.monotonic()` **with no simulator running** showed the wall clock jumping +1.24 s every ~30 s.
- `systemd-timesyncd` polls every 32 s and reported an offset of +1.25 s at each poll.
- The VM's clock source (`tsc`) drifts ~4 % slow, and the time sync steps the wall clock to catch up, sometimes backward.

**What that means:** the periodic 1–1.5 s "freezes" were **wall-clock steps**, not simulator freezes. The recorder's arrival times are wall-clock times, so an uncorrected step looks like a stall. One step backward also made IMU stamps look out of order (`rep02-unpaused-1`). The multi-second stalls with uncompressed disk capture were real.

**What was changed:**
1. **Clock-step correction.** The recorder logs every wall-clock step against the monotonic clock (`clock_steps` in `record-attempt.json`). Check (b) removes the steps from arrivals, in receive order, in both directions, and from the capture window (via its monotonic times). The contract thresholds are unchanged. A real freeze still fails: the paused world gives a 5.31 s gap.
2. **Storage:** disk with lossless zstd chunk compression (owner decision). The tool refuses to record when less than 5 GB would stay free on the archive drive or on the Windows drive holding the WSL disk image.
3. **Network isolation.** Under WSL mirrored networking, a raw-stereo stack disconnected the laptop's Wi-Fi on 2026-12-05, through Gazebo discovery traffic from the ROS↔Gazebo bridges. #134/#135 pin Gazebo transport to loopback for the whole stack. All live runs below also ran in a loopback-only network namespace (`unshare --user --map-root-user --net`), so nothing could reach the Wi-Fi.

**Optional, not done:** the clock drift itself could probably be removed on the Windows side, for example with the Hyper-V clock source `hyperv_clocksource_tsc_page`. The correction makes that unnecessary for #89.

## Recordings

Recorded at `e0cfe72`'s recorder (the clock-step correction landed in `0ec03cd`), compressed to disk, in the isolated namespace, on the pinned reference PX4 v1.17.0.

| Archive | Kind | Flight | Bag | Messages / window | (a) | (b) max gap / mean RTF (clock steps corrected) | (c) | Verdict |
|---|---|---|---|---|---|---|---|---|
| `rep04-static-1` | freeze repro | none | 22.0 MB | 23,614 / 46.8 s | no flight | 50 ms / 1.000 (6 steps, +4.9 s) | idle | **accepted** |
| `rep04-cal-1` | calibration / low motion (idle on the ground) | none | 14.6 MB | 15,672 / 31.7 s | no flight | 38 ms / 1.000 (4 steps) | idle | **accepted** |
| `rep04-dev-1` | development: demo-zone-a route, translation and turns | dispatched | 137.4 MB | 44,839 / 88.8 s | flight without PX4 failsafe, armed 76.9 s | 58 ms / 1.000 (8 steps, +6.6 s) | stopped after landing and disarming | **accepted** |
| `rep04-paused-1` | world paused 5 s mid-capture | none | 16.9 MB | 21,683 / 43.2 s | no flight | **5.31 s** / 0.863 | idle | **failed (b), as required** |
| `rep04-unpaused-1` | unpaused control | none | 19.2 MB | 20,593 / 41.8 s | no flight | 51 ms / 1.000 | idle | **accepted, as required** |

`rep04-dev-1`'s streams: left and right images 20.00 Hz with identical stamps on all 1,692 pairs, IMU 199.99 Hz, clock 250 Hz, and every image bracketed by IMU samples. After every stop request the sentinel saw no freeze.

**Earlier attempts (diagnostic history).** Their bags were deleted to free disk space; their attempt results are kept.
- `rep01-*`: RAM capture. One accepted flight (`rep01-dev-4`); one stopped by the old RAM size cap; one crashed WSL.
- `rep02-*`: compressed, before the clock-step correction. They failed on uncorrected clock steps.

## Replays

Every attempt is 1× baseline pacing with a bounded queue of 512 messages, and no stack was running.

| Archive | Sink | Attempts | vs archive (matched / missing / unexpected) | Achieved rate, max lateness | Pair compared |
|---|---|---|---|---|---|
| `rep04-cal-1` | in-process | 2 | 15,672 / 0 / 0, both | 1.0, ≤ 3 ms | identical |
| `rep04-cal-1` | ROS publish + C++ bag consumer (domain 89) | 2 | 15,672 / 0 / 0, both | 1.0, ≤ 5 ms | identical |
| `rep04-dev-1` | in-process | 2 | 44,839 / 0 / 0, both | 1.0, ≤ 5 ms | identical |
| `rep04-dev-1` | ROS publish + C++ bag consumer (domain 89) | 2 | 44,839 / 0 / 0, both | 1.0, ≤ 6 ms | identical |

**An earlier ROS replay pair failed, and the cause was fixed** (comparison `20261205T163212Z`, kept).
- All 44,839 messages were published on time, but the consumer missed 1,420 of them: exactly 2.7 s of every stream.
- The consumer's own recorder was writing uncompressed raw stereo, fell behind on the disk, and was stopped after a fixed 3 s wait.
- Now the consumer records with `zstd_fast` and is stopped only after its bag has not grown for 3 s (at most 60 s). The drain is reported in each attempt.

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

**On the live recordings** (copies of `rep04-cal-1` made with `derive-fault`):

| Fault | `verify` / `replay` | Refusal |
|---|---|---|
| `truncate-bag` | exit 2 / exit 2 | `file_incomplete` |
| `flip-byte` | exit 2 / exit 2 | `file_hash_mismatch` |
| `drop-calibration` | exit 2 / exit 2 | `calibration_missing`, `file_missing` |
| `drop-manifest` | exit 2 / exit 2 | `manifest_missing` |
| `drop-stream:imu` | exit 2 / exit 2 | `missing_required_input` |
| Overflow (`--queue-depth 4 --consumer-delay-ms 50`) | exit 1 | `buffer_overflow`; released messages delivered, none dropped |
| Replay of the failed `rep04-paused-1` | exit 2 | refused (not accepted; needs `--diagnostic`) |

## Docker offline replay

The compose `replay` profile reuses the existing `argus-simulation:local` image (`sha256:8ace2c2c381199d1b23d8ec8768be3a80ace51729f92be26fb05195a9038ee9f`, Docker Desktop 29.6.2 on the same laptop), so no image change is needed:
- `network_mode: none`;
- the source mounted read-only;
- the same recordings, mounted from `ARGUS_REPLAY_DATA`;
- an entrypoint that runs only `raw_replay.py`.

`docker compose --profile replay config` validates, and in the container `/proc/net/dev` lists only `lo`.

| Recording | `verify` | In-process ×2 (matched / missing) | Compare | ROS + bag consumer ×2 | Compare |
|---|---|---|---|---|---|
| `rep04-cal-1` | passed | 15,672 / 0, both | identical | 15,672 / 0, both | identical |
| `rep04-dev-1` | passed | 44,839 / 0, both | identical | **4 attempts failed explicitly** (see below) | — |

**Owner decision, 2026-12-06:** #89's Docker evidence is the in-process consumer: both recordings, twice each, compared identical. The ROS consumer on the long flight recording inside Docker is tracked in [#136](https://github.com/Pandannnnn/ARGUS/issues/136).

**The four failed attempts** (kept in `replays/failed-docker-ros/` and `replays/docker-ros-bag-consumer-*`):
- three failed on `pacing_lag`: 0.37–3.7 s late;
- one completed with 25 of 44,839 messages lost (the consumer reported "lost on the transport layer").

The same replay passes natively, every time. Every failure was explicit; none reported a false success.

## Design choices made during implementation

- **Standard-library MCAP/CDR/ULog readers** rather than new dependencies (`mcap`, `pyulog` and their `numpy`):
  - verification and replay then run in CI, in any container and under the system Python;
  - the readers are cross-checked against `rosbag2_py` and pyulog above;
  - zstd-compressed chunks (the `zstd_fast` preset) are read through the system `libzstd` via `ctypes`; any other compression is refused explicitly.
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
  - The queue holds 512 messages, about 1 s of input. Overflow still fails the attempt explicitly.

- **Recording storage and retention** (owner decision): disk only, lossless zstd chunks, and a free-space guard (5 GB host reserve, 2 GB default cap). `prune` deletes a checked recording's bag and keeps its manifest (every message's hash), index, attempt and replay results, plus `pruned.json`. Verify and replay then refuse it (`bag_pruned`).
- **Clock-step correction:** see *Freeze investigation*.

## Checks

- `bash scripts/check` at `e0cfe72`: ruff clean, **664 Python tests passed**, plan and decision checks OK, and the dashboard's 16 tests passed.
- Controlled tests in `experiments/replay/tests/` cover:
  - the formats;
  - the allowlist and isolation;
  - archive sealing and refusals;
  - checks (a)–(c);
  - 1× replay, overflow and comparison;
  - the recorder end to end, with a fake `ros2 bag record` subprocess: accepted, compressed, paused, flight, failsafe, timed stop in flight, escalation, SIGINT from a background job, dead recorder, refused RAM storage, free-space refusal, clock steps, prune and topic wait;
  - the command line.

  They are controlled checks. The live results above are the real evidence.

## Live commands

Run these only when no other PX4/Gazebo stack is running; `sitl_executor.sh` refuses otherwise. The exact commands are in [development.md](../development.md#raw-stereoimu-record-and-replay-m5-rep01-manual) and [docker.md](../docker.md#offline-raw-replay-m5-rep01).
