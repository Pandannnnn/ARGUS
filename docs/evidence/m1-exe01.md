# M1-EXE01 evidence: backend-authorized flight through the ROS 2 executor

Issue: [#19](https://github.com/Pandannnnn/ARGUS/issues/19). Recorded 2026-11-06 on the owner's development machine: WSL2, 4 CPUs, the same pins as [M1-SIM01](m1-sim01.md).

| Pin | Version |
|---|---|
| PX4 | v1.17.0 `d6f12ad1` |
| Micro-XRCE-DDS Agent | `73622810` |
| `px4_msgs` | `86d8239e` |
| Gazebo Harmonic | gz-sim 8.15.0, `gz_x500`, default empty world, headless |

These are real SITL flights. A real PX4 flies the compiled `demo-zone-a` route under ARGUS authority: the operator approves, the backend dispatches, and the executor claims, journals and flies the command. They are not a field test or a multi-UAV run. Gazebo ground truth was not used.

## How it was run

Each scenario was run with `bash simulation/scripts/sitl_executor.sh <scenario>`, which:
1. starts the agent, PX4 SITL, the `/clock` bridge and a bag recorder;
2. hands over to `simulation/scripts/executor_scenario.py`, which starts a scratch backend (its database and keys stay inside the run directory);
3. creates a manual `demo-zone-a` mission with limits 3–6 m, 2 m/s and 300 s, and the `complete_approved_route` policy, then approves and dispatches it as the operator;
4. starts the executor through a TCP relay, so the ground link can be cut;
5. applies the scenario and checks the result.

Every run used the same mission and route: `lawnmower/1` at 5 m and 2 m/s, about 118.6 m. The route hash and zone digest are those in [M1-VAL01](m1-val01.md).

Artifacts are in the git-ignored `data/runs/exe01-<scenario>-<UTC>/` and are not committed:
- `summary.json`, `timeline.jsonl` (2–5 Hz backend view) and `run-export.json`;
- the executor's `executor-trace.jsonl` (10 Hz) and logs;
- the backend log, the MCAP bag, the PX4 ulog, `px4-params.txt` and `SHA256SUMS`.

The code under test is this PR's branch. Runs record `argus_commit=5a33cab…-dirty` because they ran from the uncommitted working tree, which matches the PR's executor, backend and scenario code. Two harness-only fixes came after the `happy` and `restart` runs:
- the duplicate check counts first-time receipts only;
- a process-group start race was fixed.

Neither changes the executor.

Review fixes made after these runs, none of which touch what was flown:
- `a069351`: `sync.py` keeps an event queued on a 401/403 and no longer counts that reply as ground-link contact. No scenario received a 401/403.
- `a069351`: the backend refuses to change a `land_here` abort to `return_home`. The `abort` run only requested `return_home`.
- The launch file's argument typing and git-ignored default paths. The scenario runner passes explicit journal and trace paths and keeps the numeric limits at their defaults, which were already decimals.
- The migration is renumbered to `0008_execution_abort` after #67, with the same columns.

Each run checks:
- the expected terminal state and reason;
- exactly one execution for the mission;
- landed and disarmed within 1.5 m of the launch origin;
- the UAV slot released;
- horizontal speed ≤ cruise + 0.5 m/s.

Speed is measured from PX4 local position at 10 Hz while the executor commanded the flight (`fly` and `return` phases).

## Results (all passed)

| Scenario | Run | Execution | Result | Home | Max / p95 speed |
|---|---|---|---|---|---|
| happy | `exe01-happy-20261106T095554Z` | `78796ca2` | `completed` | 0.84 m | 2.38 / 2.25 m/s |
| duplicate | `exe01-duplicate-20261106T101757Z` | `89994742` | `completed` | 0.79 m | 2.37 / 2.24 m/s |
| restart | `exe01-restart-20261106T100925Z` | `9677772d` | `failed` "executor restarted mid-flight; returned to launch" | 0.83 m | 2.20 / 2.18 m/s |
| backend | `exe01-backend-20261106T102042Z` | `02816b28` | `completed` | 0.78 m | 2.35 / 2.24 m/s |
| abort | `exe01-abort-20261106T102636Z` | `452f2262` | `aborted` | 0.72 m | 2.44 / 2.31 m/s |

Execution events recorded by the backend (after `Queued → Claimed`):

```text
happy      Accepted → Started → Completed
duplicate  Accepted → Uncertain (telemetry stale) → Accepted (reconciled) → Uncertain → Accepted (reconciled) → Started → Completed
restart    Accepted → Started → Uncertain (telemetry stale) → Started (reconciled) → Uncertain → Started (reconciled)
           → Failed "executor restarted mid-flight; returned to launch"
backend    Accepted → Started → Uncertain (telemetry stale) → Started (reconciled) → Completed
abort      Accepted → Started → AbortRequested → Aborted
```

- **happy:**
  1. The executor checked, primed, armed and flew (`check → prime → arm → fly → land`).
  2. It flew the whole route and landed back at the origin.
  3. `received`, `started` and `completed` arrived as separate events.
- **duplicate:**
  1. The executor was killed (SIGKILL) 0 s after the backend saw `received`, while the UAV was still disarmed, then restarted on the same journal.
  2. The restarted executor got the same command on every claim (77 in total) and recognized it from the journal, so it did not report a second first-time receipt.
  3. When the backend showed `uncertain`, the executor re-stated its state, ran the local checks again, and flew the same execution to completion.
  4. The run had exactly one execution and one first-time `ExecutionAccepted`; the others were reconciliations.
- **restart:**
  1. The executor was killed mid-flight, about 7.8 m from the origin. PX4 kept the vehicle at 5 m (offboard-loss defaults `COM_OF_LOSS_T=1`, `COM_OBL_RC_ACT=0`).
  2. The backend marked the execution `uncertain` once telemetry went stale.
  3. The restarted executor found `fly` in its journal and went `recover → retake → return → land`: it re-entered offboard at the current position, flew home at cruise speed and landed.
  4. It reported `failed` and never resumed the survey or started a second flight.
- **backend:**
  1. Mid-flight, the relay cut the ground link. 8 s later the backend showed `uncertain` (telemetry stale).
  2. The backend process was stopped and restarted while the link stayed cut.
  3. After 12 s more the link came back. Under `complete_approved_route` the UAV had kept flying the approved route throughout.
  4. Fresh telemetry restored `started`, the queued events arrived in order, and the execution `completed`.
- **abort:**
  1. The operator requested `return_home` mid-flight, on the first diagonal leg heading away from home.
  2. The executor received it on its next claim, reversed, flew home and landed.
  3. It reported `aborted`, and the mission returned to `approved`.

## Findings during the runs

- **The moving setpoint holds the approved speed.**
  - The M1-VAL01 smoke flight of the same route reached 8.9 m/s. Here the maximum was 2.44 m/s against the 2 m/s cruise speed.
  - PX4's position controller trails the setpoint by about 2.1 m at 2 m/s. An earlier abort run reached 2.56 m/s: while the vehicle reversed, the home-bound setpoint ran ahead and PX4 sprinted to catch up.
  - A leash now pauses the setpoint when it is more than 1.15 s × cruise + 0.2 m (2.5 m) ahead. That run is not counted; the run above is after the fix.
- **A just-started executor must wait for PX4's 1 Hz battery message.** An earlier `duplicate` run failed its local check with "battery None", because the restarted node checked before the first battery message. The check now waits for every PX4 input, up to 10 s.
- **DDS discovery on this host:**
  - With WSL mirrored networking on the current Wi-Fi network, UDP multicast discovery found none of PX4's topics, and `ros2 topic list` with the daemon hung.
  - `sitl_executor.sh` therefore sets `FASTDDS_BUILTIN_TRANSPORTS=SHM` for the agent and every ROS 2 process (all run on one host), and uses bounded, daemon-free topic checks.
  - The M1-SIM01 smoke script is unchanged.

## Not shown here

- **Not run in SITL:**
  - the `return_to_launch` interruption policy;
  - `land_here` abort;
  - a failing local check;
  - a PX4 failsafe in flight.

  These are covered only by the controlled-adapter tests in `runtime/ros2_ws/src/argus_executor/test/`.
- **No exactly-once guarantee.** This is duplicate suppression with a durable journal and explicit reconciliation, not exactly-once actuator effects.
- **Control-link loss is out of scope.** A broken executor-to-PX4 link remains PX4's failsafe (ADR 0014).
- **One UAV only.** There is no SLAM, perception or three-UAV operation.
