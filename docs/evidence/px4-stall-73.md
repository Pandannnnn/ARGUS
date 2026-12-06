# #73 evidence: PX4 SITL stall, watchdog and root cause

Issue: [#73](https://github.com/Pandannnnn/ARGUS/issues/73). The contract was grilled and approved in the owner session on 2026-12-05 (Q1–Q4, the `argus-grill-approval` comment on the issue). Recorded on 2026-12-05 on the M2 reference machine ([M2-RES01](m2-res01.md): 8 processors, 8 GB, NVIDIA through D3D12). Run folders stay in the git-ignored `data/runs/`.

## Summary

- **Safety net (Q2) — built and verified twice on real stalls.** `simulation/scripts/px4_watchdog.py` restarts a stalled PX4 between flights. The backend, run and dashboard stay up. A forced stall and two natural stalls under full load were each recovered in 12–15 s, and the next flight completed.
- **Investigation (Q3): the cause is found and the upstream fix passes the bar.** Neither logging off nor pinning PX4 to its own cores prevents the stall: each still stalled once in four full-load stacks. PX4's state at the stall points to a lost wake-up in PX4's SITL lockstep scheduler. PX4 fixed this upstream, and the fix ships in v1.18.0; v1.17.0, our pin, does not have it. **v1.17.0 with v1.18.0's lockstep scheduler passed 5 consecutive full-load stacks** with no stall (owner-chosen trial). Adopting it changes PX4 source, which this issue excludes, so it is left for a follow-up ([Upstream fix trial](#upstream-fix-trial)).
- **Logs (Q4).** Logging stays on: turning it off did not help.

## What was built

| File | Change |
|---|---|
| `simulation/scripts/px4_watchdog.py` | New. Polls PX4 every 3 s with `px4-listener`: the age of `battery_status`, whether it is landed, whether it is armed. It also reads whether the executor is idle (last row of `executor-trace.jsonl`). A `battery_status` older than 5 s, or no longer published, on two polls in a row while landed, disarmed and idle triggers a restart. |
| `simulation/scripts/sitl_executor.sh` | PX4's start is now a function, `start_px4`, so it can be called again. `restart_px4` stops PX4's process group (PX4 and the Gazebo server it starts), starts PX4 again with the ARGUS parameters, then asks the scenario to restart the executor. The console scenario runs in the background so the script can serve `control/px4-restart`. The watchdog runs in `console` mode; `ARGUS_PX4_WATCHDOG=0` turns it off. |
| `simulation/scripts/executor_scenario.py` | The console loop serves `control/restart-executor`: stop the executor, start it again, wait for fresh telemetry. |
| `simulation/tests/test_px4_watchdog.py` | Controlled checks: listener parsing, a never-published battery counts as stale, the executor-idle reading (including a half-written row), the restart decision, and strict-JSON records. |
| `README.md`, `docs/development.md` | The manual "restart the stack between flights" note becomes the automatic restart. |

**Each restart leaves** in `<run>/px4-restarts/NN/`:
- `battery_status`, `system_power`, `work_queue status` and `perf` from PX4;
- `threads.json`: every PX4 thread's state, CPU time and kernel wait channel;
- `reason.json`.

`restarts.log` times each restart, and `px4-watchdog.jsonl` records every decision.

### Two changes from the approved contract

1. **The executor is restarted too.** The contract kept the executor running. A restarted Gazebo starts its simulated clock again from zero, and the executor's ROS timers run on that clock, so the executor is restarted after PX4. It resumes from its journal, and the backend accepts its telemetry again because the previous report is stale.
2. **The XRCE agent and the ROS bridges keep running.** The contract listed them for restart. PX4 reconnects to the agent on its own, and the bridges pick up the new Gazebo topics; flights after a restart completed without restarting them.

The watchdog reads PX4's `battery_status` age itself instead of the resource sampler's `battery_stale` field. The signal and the 5 s threshold are the same, but this works with the sampler off and reacts within 3–6 s.

## Verification

### Forced stall (`wd73-live1`)

Console stack, empty world, no GUI:
1. Flight 1 completed.
2. The stall was forced by stopping PX4's battery simulator (`px4-battery_simulator stop`); PX4 then reports `battery_status` as never published.
3. The first watchdog ignored the stall: it read a never-published battery as "unknown". It was fixed, then started again on the same stack.
4. The fixed watchdog requested a restart on its second poll, 6 s after it started. The restart took 12 s, the executor came back with fresh telemetry, and flight 2 completed on the same backend and run.

The test found a second bug, also fixed: the watchdog lacked PX4's library path. Tests cover both fixes.

### Full-load stacks

Each stack had the M2-RES01 full demo load:
- the console stack in `argus_flood`;
- the OpenClaw gateway with real `gpt-6-sol` proposals;
- the dashboard signed in and polling in a headless browser;
- the Gazebo 3D view following the drone, on the NVIDIA GPU.

Two reports were emitted in turn. Each OpenClaw proposal was approved and dispatched through the API, and the two missions flew back to back. A stack passes when both missions complete and neither the watchdog nor the sampler saw a stale `battery_status`. A variant counts as **the fix** only with 5 consecutive passing stacks (Q3).

| Stack | Variant | Flight 1 | Flight 2 | Stall | Min free memory / mean system CPU |
|---|---|---|---|---|---|
| `wd73-logoff-1` | logging off | completed | completed | none | 2.0 GB / 37 % |
| `wd73-logoff-2` | logging off | completed | completed | none | 2.0 GB / 35 % |
| `wd73-logoff-3` | logging off | completed | completed | none | 2.1 GB / 35 % |
| `wd73-logoff-4` | logging off | completed | completed **after a watchdog restart** | **0.2 s after arming for flight 1**; lasted the whole flight (80 stale samples) | 2.4 GB / 37 % |
| `wd73-pin-1` | PX4 pinned to cores 6–7 | completed | completed | none | 2.0 GB / 36 % |
| `wd73-pin-2` | pinned | completed | completed | none | 2.1 GB / 34 % |
| `wd73-pin-3` | pinned | completed | completed | none | 2.3 GB / 34 % |
| `wd73-pin-4` | pinned | completed | completed **after a watchdog restart** | **3.3 s after flight 1 landed** | 2.4 GB / 35 % |

**How the stacks were set up:**
- **Logging off:** `px4-logger stop` after start-up; no ulog was opened at arming.
- **Pinned:** `taskset -a -cp 6,7` on every PX4 thread.
- **Excluded:** an earlier logging-off stack without the 3D view (`wd73-logoff-nogui-1`; both flights completed, no stall) does not count toward the bar.
- **Also running:** during `wd73-logoff-1` a separate agent was installing the #87 detector's Python dependencies; that shows in `other`.

**What the two stalls show:**
- **The vehicle was not starved.** Gazebo ran at a real-time factor of about 1.0, PX4 used its usual ~37 % of one core, and at least 2 GB of memory was free.
- **Flight in a stall.** In `wd73-logoff-4` the stall began at arming, and the flight still completed. PX4 flew on while reporting the battery unhealthy. The watchdog logged `stall_in_flight` and restarted PX4 4 s after the executor went idle (13 s restart).
- **After landing.** In `wd73-pin-4` the stall began about 3 s after landing, the timing in #73's first report. The restart took 15 s.
- **Restarts are recorded.** Both restarts are in `px4-restarts/01/` of their run.

### What PX4's state shows

Both captures show the same thing:
- **What stopped:** every work item scheduled on a fixed interval (battery and power simulators, `load_mon`, `gyro_calibration` and others). Items triggered by uORB data kept running: the EKF, controllers and DDS telemetry.
- **Where it stopped:** those interval items are driven by `hrt_call`s, which one thread serves, the high-resolution-timer worker `wkr_hrt`. In both captures `wkr_hrt` was asleep in a futex wait. In SITL it sleeps through the lockstep scheduler's timed wait (`px4_usleep` → `LockstepScheduler::usleep_until`). The simulated time kept advancing, but the waiting thread was never woken.

### Upstream fix trial

PX4 has fixed this class of bug upstream, in `platforms/posix/src/px4/common/lockstep_scheduler/`:
- `27a21488b2` "fix signal-loss race and ABBA deadlock";
- `1fd3a84780` "stop swallowing wakeups in cond_timedwait";
- an earlier lock-order fix, `162cce35d8`.

They were backported to `release/1.18` in [PX4 #29061](https://github.com/PX4/PX4-Autopilot/pull/29061), whose description reports SITL freezes "usually within 1–2 disarms". They ship in **v1.18.0** (2026-11-24). Our pinned **v1.17.0** has none of them, and the commits do not apply cleanly to it. The v1.18.0 versions of the scheduler's two files, however, differ from v1.17.0 only by these fixes, and its interface is unchanged.

The owner chose to try this on 2026-12-05.

**Build:**
- PX4 was copied to `~/argus-deps/PX4-Autopilot-lockfix`; the pinned checkout is untouched.
- The copy got v1.18.0's `lockstep_scheduler.h` and `lockstep_scheduler.cpp`: 2 files, +62/−17 lines. Each run folder keeps the patch as `px4-lockstep-fix.patch`.
- It was built with `gz_harmonic_env.sh` sourced. Without it, PX4's CMake links its Gazebo plugins against Gazebo Jetty, and Gazebo Harmonic crashes on load. That first build was discarded (`wd73-fix-badbuild`, no flight).
- It ran through `ARGUS_DEPS`, pointing at a folder that links to the patched copy.

**Result:** the same full load and bar as above.

| Stack | Flight 1 | Flight 2 | Stall | Min free memory / mean system CPU | Real-time factor (mean / min) |
|---|---|---|---|---|---|
| `wd73-fix-1` | completed | completed | none | 2.4 GB / 36 % | 1.000 / 0.909 |
| `wd73-fix-2` | completed | completed | none | 2.5 GB / 36 % | 0.999 / 0.991 |
| `wd73-fix-3` | completed | completed | none | 2.5 GB / 36 % | 0.999 / 0.836 |
| `wd73-fix-4` | completed | completed | none | 2.5 GB / 34 % | 0.999 / 0.955 |
| `wd73-fix-5` | completed | completed | none | 2.5 GB / 35 % | 0.996 / 0.040 (one brief dip; no stall) |

**5 consecutive passing stacks: this meets Q3's bar for the fix.** For comparison, the unpatched PX4 stalled in 2 of 8 stacks above, and in 1 of 2 valid stacks in M2-RES01. Ten flights without a stall is strong evidence. It does not prove the stall can no longer happen.

**Recommended follow-up (needs its own issue and grill, because it changes PX4 source or the pin):** adopt the fix in the reference environment. Two options:
- apply v1.18.0's two scheduler files to v1.17.0 as a pinned, checksummed patch in `setup_sitl_host.sh` and the simulator Dockerfile;
- or upgrade the pin to v1.18.0, which also changes `px4_msgs` and needs M1's flights re-verified.

Keep the watchdog either way.

## Limits

- **Not a fix in ARGUS.** The safety net restarts PX4; it does not prevent the stall. A stall during a flight leaves the battery unhealthy until landing. PX4 has flown on in the cases seen so far, but the safety net does not guarantee that.
- **No PX4 source change in this PR.** The fix was trialled in a separate PX4 copy; the reference environment still runs unpatched v1.17.0 until the follow-up adopts it.
- **The 3D view after a restart.** A Gazebo window opened before a restart was not checked; it may need to be reopened.
- **A small sample.** Four stacks per variant show that neither variant is the fix. They do not measure a stall rate.
