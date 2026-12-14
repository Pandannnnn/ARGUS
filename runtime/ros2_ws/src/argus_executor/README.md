# argus_executor

Status: implemented for one PX4 SITL UAV (M1-EXE01). It claims backend-authorized commands, journals them locally and flies them through PX4 offboard control. Since #95 (M2-SYN01) it also journals the vehicle's perception outputs and synchronizes them to Spatial Memory.

| Module | Responsibility |
|---|---|
| `executor_node.py` | ROS 2 node: PX4 topics in, offboard heartbeat, setpoints and commands out (10 Hz, simulation time); 1 Hz telemetry snapshot; `executor-trace.jsonl` |
| `flight.py` | Pure flight logic: local checks, prime and arm, route, return, land, PX4-failsafe wait, restart recovery, abort and link-loss policy |
| `carrot.py` | The moving setpoint paced at the approved cruise speed |
| `journal.py` | SQLite journal: commands, phase, last reported state, ordered event outbox |
| `sync.py` | HTTP thread: claim, event delivery, telemetry, runtime identity, link state; never touches PX4 |
| `observations.py` | #95: the observation journal (SQLite, one stream per run, 2 GB buffer with visible `buffer_full` refusals) and the follower of the detector, depth, SLAM-adapter and annotation run folders |
| `observation_sync.py` | #95: uploads journal batches to `POST /api/v1/executors/{id}/sync` on its own thread; contiguous acknowledgement frees the buffer |
| `runtime.py` | #97: the runtime identity sent every 2 s: the SLAM adapter's `/<ns>/slam/runtime` and the Gazebo world read with `gz topic -l` every 10 s, off the flight thread |

`ARGUS_EXECUTOR_KEY` supplies the executor token, from the environment and never as a ROS parameter. The other settings are launch arguments; see `launch/executor.launch.py`. Behavior and guarantees are described in [interfaces](../../../../docs/interfaces.md#executor-and-operator-abort-m1-exe01).

The observation journal starts when any of `detector_run`, `depth_run`, `slam_run` or `annotation_run` is set (with `calibration`, `observation_journal_path`, `observation_buffer_gb`, `airborne_gate`). Use a new journal file per run. With no `slam_run` (#190), the executor logs PX4's local position itself to `<run_dir>/px4-local-position.jsonl` (at most 10 rows a second, the row format of the SLAM adapter's `init-references.jsonl`) and journals it as `local_position` entries: the ground's airborne gate reads them, never as a capture pose. Evidence: [M2-SYN01](../../../../docs/evidence/m2-syn01.md). With `sitl_executor.sh external`, pass these as `ARGUS_EXECUTOR_LAUNCH_ARGS="detector_run:=… slam_run:=… …"` ([M2-QA01](../../../../docs/evidence/m2-qa01.md)).

The [approved later-milestone VLM revision](../../../../docs/decisions/vlm-plan-revision.md) adds the following:
- asynchronous crop/context descriptions;
- annotation status and provenance;
- local durability;
- qualified model selection.

These are planned contracts, not implemented capabilities.
