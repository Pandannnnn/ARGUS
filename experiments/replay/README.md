# Sensor replay: raw stereo/IMU (M5-REP01, #89)

M5-REP01 moves to M2 while retaining its ID. Early raw stereo/IMU replay preserves calibration, capture keys, clocks, permitted initialization inputs, checksums and pacing/failures. It requires no perception, memory, VLM or fleet completion and cannot dispatch flight.

M3-CON01 later qualifies identical cached image-local detector/depth/VLM evidence through both adapters and the common memory worker. Cache no SLAM-derived world coordinates, poses or associations. Actual interactive inference and resource fit remain separate evidence. Follow [the experiment plan](../../docs/experiment-plan.md).

`raw_replay.py` is the standalone tool. It is independent of the backend Run APIs and the dashboard. Evidence: [M5-REP01](../../docs/evidence/m5-rep01.md).

```bash
python3 experiments/replay/raw_replay.py --help
```

| Command | Needs ROS | What it does |
|---|---|---|
| `record` | yes (`ros2 bag`) | Records the allowlisted inputs of a running `x500_stereo` stack, seals the archive, and writes the attempt result with checks (a)–(c) |
| `assess` | no | Re-runs the checks, for example once the scenario's `summary.json` exists. Earlier results move to `assessments/`. |
| `verify` | no | Checks integrity, completeness and calibration, with explicit refusal codes |
| `inspect` | no | Prints a human-readable summary of an archive and its replays |
| `replay` | only for `--sink ros*` | Replays at 1× to a controlled consumer, through a bounded queue |
| `compare` | no | Compares identities, payload hashes and source stamps across replay attempts |
| `check-ulog` | no | Runs check (a) on PX4 ulogs: the flight outcome and failsafes |
| `derive-fault` | no | Makes a labelled faulty copy (truncated, flipped byte, no calibration, no manifest, dropped stream) to exercise the refusals, or a FAULT TEST copy for the estimators: `camera-blackout`/`camera-dropout` (3–5 s) and `input-gap` (camera and IMU stopped, 0.1–10 s, #151), each `<start_s>:<duration_s>` and replayable only with `--diagnostic` |

Everything except recording and ROS publishing uses only the standard library. That includes the MCAP, CDR and ULog readers, so verification and in-process replay also run in CI and in a plain container. Run the tool with the system Python (`PYTHONNOUSERSITE=1 python3 …`) and source ROS 2 for `record` and the ROS sinks.

## Inputs and isolation

- **Allowlist.** [`inputs-v1.json`](inputs-v1.json) is the explicit list:
  - stereo images and their `camera_info`;
  - the rig IMU;
  - `/clock`;
  - initialization references, on request only (`--with-init-refs`). These are PX4's sensor-derived navigation outputs (ADR 0026). They are replayed under `/uav_1/replay/init_reference/…`, never on a `/fmu/` name.

  A test keeps the stereo/IMU topics equal to the rig's `calibration.json`.
- **Refused topics.** Topics that match flight inputs (`/fmu/in/`) or simulator truth (`groundtruth`, `/world/`, `/model/`, `pose`, `odometry`, `/tf`, `/evaluation`) are refused when the allowlist loads, when a recording is sealed and when it is verified. A replay never publishes on a `/fmu/` topic.
- **Replay isolation.** Replay reads the archive and calls a sink, and nothing else. It starts no simulator, PX4, executor, backend, mission or dispatch; a static test guards this.
  - The ROS sinks publish the recorded serialized bytes unchanged, in ROS domain 89 by default.
  - Domain 0, the live stack's domain, is refused unless `--allow-domain-0` is given.

## Evaluator-only true path (`--with-truth`, M2-EVL01 #100)

`record --with-truth` (a dispatched flight only) also seals the simulator's true path of the vehicle **beside** the archive, never inside it: `<data>/evaluation/truth/<name>/` for an archive in `<data>/replay/<name>` (or `--truth-root`).
- **Source:** the PX4 flight log of the recorded run. PX4 v1.17's Gazebo bridge republishes the vehicle model's world pose there as `vehicle_local_position_groundtruth` and `vehicle_attitude_groundtruth` (~50 Hz, PX4 lockstep time = simulation time). Nothing extra subscribes during the flight, and the truth never reaches ROS, DDS or the bag.
- **Files:** `true-path.jsonl` (world NED position, FRD-in-NED attitude), `px4-reference.jsonl` (PX4's own estimate, labelled reference, not truth) and `true-path.json` (sources, frames, both geodetic references, file hashes). All read-only.
- **Seal:** the archive manifest keeps only the SHA-256 of `true-path.json` (`evaluator_truth.sidecar_sha256`); the attempt result keeps its status and hash, never its path.
- **Isolation:** `argus_replay/truth_sidecar.py` is the only replay module that names it, and only the recorder calls it. Replay, verify, the SLAM adapters and every runtime package never read it; only the #100 scorer (`experiments/evaluation/slam_score.py`) does. Static guard tests check all of this.
- A requested true path that could not be written fails the recording, with the reason.

## Archive layout (outside Git, e.g. `data/replay/<name>`)

| Path | Contents |
|---|---|
| `manifest.json` | The recording ID, kind and label; source run, `env.txt` pins and ARGUS commit; allowlist and its hash; calibration hash and frames; hashes of the rig, bridge and calibration configs; per-stream counts and spans; SHA-256 and size of every sealed file |
| `calibration.json` | The rig calibration in use when recording |
| `bag/` | The rosbag2 MCAP recording, with lossless zstd chunks (`zstd_fast`, ~30–125× smaller for rendered stereo); removed by `prune` |
| `index.jsonl` | One line per message: capture key `<recording_id>/<stream>/<seq>`, source stamp, receive and publish wall times, payload SHA-256, and where the payload lives (file offset, or its compressed chunk and offset inside it) |
| `sentinel/` | A low-rate `/clock` + IMU bag that keeps running for `--post-stop-observe-s` after the stop request, to catch a freeze when the raw recorder disconnects |
| `record-attempt.{json,md}` | The recording attempt result: integrity, checks (a)–(c) with their thresholds, stop reason, storage, free space at start, wall-clock steps seen during capture, and the verdict |
| `pruned.json` | After `prune`: when, why, and every deleted bag file with its sealed size and SHA-256. A pruned archive is refused by `verify` and `replay` (`bag_pruned`). |
| `replays/<attempt>/` | `replay-attempt.{json,md}`, `deliveries.jsonl` and what the consumer received (`consumer-received.jsonl`, or the consumer bag) |
| `assessments/` | Earlier record-attempt results, kept when `assess` re-runs the checks |
| `extensions/` | Reserved for later image-local detector/depth/VLM cache evidence (M3-CON01), keyed by capture key. It is outside the seal, so the raw replay gate never waits for it. |

## Storage, space and retention (owner decision, 2026-12-05)

- Recordings go to disk with lossless zstd chunk compression. Uncompressed raw stereo (~37 MB/s) stalled the reference machine and froze the simulator; RAM capture crashed WSL.
- `record` refuses to start when less than 5 GB would stay free on the archive drive, or on the Windows drive holding the WSL disk image (`/mnt/c`, `--host-free-path`). The default size cap is 2 GB (`--max-gb`).
- Once a recording has been verified, replayed twice and compared, `prune <archive>` deletes its bag and keeps the evidence. Before that, `prune` refuses an accepted recording (`not_replayed`); a failed recording can be pruned once assessed.
- Under WSL mirrored networking, run the stack and recorder in a loopback-only network namespace; see [development.md](../../docs/development.md).

## Recording checks (#89 amendment, 2026-12-05)

- **(a) Flight outcome and failsafes.**
  - **Pass:** no flight was dispatched (`--flight none`: no PX4 flight log written and the vehicle never armed), or, with `--flight dispatched`, the flight's ulog shows no PX4 failsafe and no flight termination, and the executor scenario did not fail.
  - **Evidence:** `vehicle_status.failsafe` while armed, and the `failsafe_flags` set at that time.
- **(b) No simulator freeze in the capture window** (recording start to the stop request).
  - **Pass:** no IMU wall-clock arrival gap above **0.5 s** (including the gap before the stop request), and a mean real-time factor (simulation-stamp span over arrival-time span) of at least **0.9**.
  - A freeze after the stop request is recorded as a diagnostic only.
  - Each gap is attributed either to the publisher (the simulator or bridge stopped) or to a recorder stall, using the DDS publish times.
  - **Wall-clock steps are removed first.** Arrival times are wall-clock times. On WSL2 the time sync steps that clock by about 1.25 s every 32 s, sometimes backward. The recorder logs each step against the monotonic clock (`clock_steps`), and the check removes them from arrivals and the window. A step is not a freeze.
- **(c) Stop after landing, or idle.**
  - **Pass:** `--stop-after-landing` stops once the scenario's `timeline.jsonl` shows the vehicle armed, then landed and disarmed. A no-flight recording needs the vehicle disarmed and landed throughout the window.
  - **Fail:** a stop by time during a flight, or by the size or time cap.

The attempt result records every threshold, including two ARGUS-side bounds that only make the checks stricter:
- `startup_allowance_s` (5 s): recorder start to the first IMU arrival, which covers DDS discovery;
- `max_vehicle_state_age_s` (2 s): how old the vehicle state behind (c) may be.

A recording that fails any check, or fails integrity, is kept with its reasons. Replay refuses it unless `--diagnostic` is given, and such a replay is labelled diagnostic.

## Replay

- **Pacing.** Baseline playback advances 1 s of source simulation time per 1 s of wall time. A rate below 1× needs `--debug-pacing` and is labelled as debugging. A rate above 1× is refused.
- **Order.** Messages go out in source-time order. Ties keep the original arrival order.
- **Buffering.** A pacer releases each message into a bounded queue (`--queue-depth`, default 512, about 1 s of input), and a worker hands it to the sink. The pacer never blocks and never drops a message. The attempt fails explicitly:
  - with `buffer_overflow` when the queue is full;
  - with `pacing_lag` when a release is more than `--max-lateness-s` (default 0.25 s) late.
- **Sinks.**
  - `inprocess`: the controlled consumer, without ROS. It recomputes each payload's hash and stamp itself.
  - `ros`: publish only.
  - `ros-bag-consumer`: publishes, and a C++ `ros2 bag record` in the same domain acts as the consumer.
- **Results.** Each attempt has its own ID and wall timing. `compare` proves that two attempts delivered the same capture identities, payload hashes and source stamps as the archive; timing is reported, not compared.

Raw replay is not evidence of adaptive mission performance or full-inference resource fit.
