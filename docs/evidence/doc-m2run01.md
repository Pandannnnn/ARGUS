# DOC-M2RUN01 evidence: run M2 in simulation (README guide, preflight check and launcher)

Issue: [#164](https://github.com/Pandannnnn/ARGUS/issues/164). The contract is the issue's "Settled requirements", approved by the owner in session on 2026-12-11. The four drift problems in the issue come from the owner's main checkout that day, where two attempts failed before one flew.

**Status:** built and checked in controlled tests and a dry check on the reference laptop. **The live run by the guide was flown on 2026-12-11** (*Live run results*). The first attempt, `m2run01-live-1`, completed its flight but **with a PX4 failsafe** (`offboard_control_signal_lost`; its failsafe and memory marks failed). `m2run01-live-2` never dispatched (OpenClaw's tool check timed out). The re-fly and run of record is `m2run01-live-3`:
- no PX4 failsafe; 3 of #91's 4 pass marks pass. The one that fails is `no_memory_crisis` (swap +2,027 MB against a 1,024 MB limit);
- the alignment froze `aligned`;
- 641 of 2,328 sightings resolved;
- the recording verdict failed on a 1.96 s simulator stall.

## What was built

| Piece | What it does |
|---|---|
| README, [Run M2 in simulation](../../README.md#run-m2-in-simulation) | Structured like the M1 section, which stays and keeps its M1 label. **One-time setup:** the model extra, the executor build, scene generation with the Harmonic environment, the Fuel cache, the ORB-SLAM3 build, the detector and VLM stand-in weights, then the preflight. **Each session:** a terminal table with "wait for" lines. **In the dashboard:** the operator does Run setup (profile, Prepare launch, the launch commands), Start run, the review, Approve and Dispatch. The Gazebo 3D view is optional, with its load warning. |
| `simulation/scripts/m2_preflight.py` (`m2_run.sh preflight`) | Checks the machine and prints `ok` or `FAIL` for each check, with the command that fixes each problem. It exits 0 only when nothing is wrong. Standard library only; it starts and changes nothing. |
| `simulation/scripts/m2_run.sh up <name>` (the launcher) | Runs the preflight and refuses to continue on any problem. Then it holds the heavy-job lock and starts, under `data/runs/<name>/`:<br>• a backend on :8000 with its own database and keys, OpenClaw's agent (after `argus-admin openclaw check-tools`) and uav-1 registered;<br>• the scene's zone added to the reviewed zone catalog, and a report monitor `m2-<zone>` watching that zone (the demo monitor's sources and window, its own feed);<br>• the operator login;<br>• the dashboard on :5173.<br>It prints the next steps to the terminal and to `next-steps.txt`. Ctrl-C stops both by PID. |
| `m2_run.sh stack / slam / perception / report / view <name>` | The guide's other terminals, in #101's proven configuration (`experiments/memory/qa01_flight.sh`):<br>• `stack`: the dashboard's stack command with `<R>` and the token filled in, plus #95's observation journal following the detector, depth, SLAM and annotation folders, the Fuel cache, and the vehicle timeline;<br>• `slam`: the dashboard's ORB-SLAM3 command (`run_adapter.sh live`, #151's guard);<br>• `perception`: waits for the configured run; then the SmolVLM-256M stand-in (`annotation-live-standin-v1`, `--gpu-duty 0.5`), the detector, and the raw recorder (`--with-init-refs --with-truth`). After landing it stops ORB-SLAM3, the detector and the worker, runs depth from the recording's stereo bag while the executor still journals, then the journal sync, the read-back and #91's pass marks;<br>• `report`: the lawnmower report of #126 for the scene's zone;<br>• `view`: the optional 3D view, after the load warning and a y/N prompt. |

Every part mints its own credentials with `argus-admin`. Tokens stay in variables: none is printed or written. The OpenClaw gateway token is read only into the backend's environment. Every process a part starts is stopped by its own PID; no pattern kills. A session's non-secret settings (paths, scene, zone, monitor, the builds and weights the preflight checked) are in `data/runs/<name>/session.env`, which every later terminal reads. Nothing here approves or dispatches.

## The preflight's checks

| Check | Refuses | Fix it names |
|---|---|---|
| `checkout` | no `.venv`, no dashboard `node_modules` | `uv sync --frozen --all-packages`; `npm --prefix apps/dashboard ci` |
| `model extra` | **torch/Transformers not importable** (drift 3); torch without CUDA | `uv sync --frozen --all-packages --extra model`; check `nvidia-smi` |
| `simulator` | no ROS 2 Jazzy, PX4 SITL build, XRCE agent or `px4_msgs` install | the M1 one-time setup, step 2 |
| `executor install` | **an installed `argus_executor`/`argus_bringup` whose modules or launch files differ from the checkout's source** (drift 1) | `colcon build --packages-select argus_bringup argus_executor`, or `ARGUS_ROS_INSTALL` |
| `scene` | **a world whose Sensors system does not name the Harmonic render plugin** (drift 2); no world, manifest or zone; a manifest whose scene config, asset pins or generator version changed; an `--inspect` world; the sealed evaluation scene; no Harmonic plugin on the machine | `generate_flood_scene.py` under `gz_harmonic_env.sh` and `gpu_render_env.sh` |
| `people models` | **a pinned person model missing from the Fuel cache** (drift 4), or Rescue Randy unprepared (its unpinned include still there) | `docker/cache-scene-assets.py --cache-dir data/fuel` under `gz_harmonic_env.sh` |
| `orb-slam3` | no library, vocabulary, node or adapter; ORB-SLAM3 not at the pinned patched tree; a node built before the last commit to its source; an installed adapter whose modules differ from `runtime/ros2_ws/src/argus_slam` | `experiments/slam/orbslam3/scripts/build.sh`, or `ARGUS_ORB_NODE`/`ARGUS_SLAM_INSTALL` |
| `vlm weights`, `detector weights` | a pinned file missing from the weights folder | the download in M2-VLM01/M2-DET01, or `ARGUS_VLM_WEIGHTS`/`ARGUS_DETECTOR_WEIGHTS` |
| `gateway` | no gateway token file; the gateway does not answer | `bash config/openclaw/setup.sh`; `openclaw --profile argus gateway --port 18789` |
| `network` | only loopback (OpenClaw needs the internet) | run outside the loopback-only namespace |
| `ports` | 8000 or 5173 in use | `ss -ltnp 'sport = :<port>'`, then stop that PID |
| `heavy jobs` | PX4, Gazebo (including a 3D view), the XRCE agent, a build, ORB-SLAM3, VINS-Fusion, the detector, depth, the VLM worker or a raw recording running; the heavy-job lock held by anyone but this session | wait, or stop that PID if it is yours |
| `disk` | under 6 GB free in the data folder or on `/mnt/c` (WSL2's disk image) | delete raw recordings no open work needs |

The drift problems of 2026-12-11 are in bold.

## Controlled checks

`simulation/tests/test_m2_preflight.py` builds a controlled checkout and machine under `tmp_path`. It copies in the real scene configs, generator, asset and ORB-SLAM3 pins, VLM and detector configs, and the `argus_executor`, `argus_bringup` and `argus_slam` sources. The installs, builds, Fuel cache, weights and gateway (a local HTTP server) are fakes. `simulation/tests/test_m2_run.py` runs `m2_run.sh` itself against an empty data folder, so nothing starts. Both run in `bash scripts/check`, with no ROS, simulator or GPU.

| Problem | Test | Result |
|---|---|---|
| A correct setup | `test_a_correct_setup_passes`: all 14 checks `ok` | passes |
| **Drift 1:** an installed executor older than its source | `test_an_installed_executor_older_than_its_source_is_refused` (an installed module differs); `…module_missing_from_the_install…`; `…launch_file_change…` | refused; names `colcon build --packages-select argus_bringup argus_executor` |
| **Drift 2:** a scene generated without the Harmonic render plugin | `test_a_scene_generated_without_the_harmonic_plugin_is_refused`: the real generator run without `ARGUS_GZ_RENDER_PLUGIN`, so the world names `ogre2` | refused; names the generator under `gz_harmonic_env.sh` and `gpu_render_env.sh` |
| **Drift 3:** no model extra | `test_a_missing_model_extra_is_refused`; `test_the_model_probe_reports_a_failed_import` (a real failing interpreter); `test_torch_without_cuda_is_refused` | refused; names `uv sync --frozen --all-packages --extra model` |
| **Drift 4:** no people models in the Fuel cache | `test_a_missing_fuel_cache_is_refused` (all five models); `test_an_unprepared_person_model_is_refused` | refused; names `docker/cache-scene-assets.py` |
| Stale, missing or sealed scene | `test_a_stale_scene_is_refused`, `test_a_missing_scene_is_refused`, `test_the_sealed_evaluation_scene_is_refused` | refused |
| ORB-SLAM3 build | `test_a_missing_orbslam3_build_is_refused`, `test_an_orbslam3_node_older_than_its_source_is_refused`, `test_an_adapter_install_that_differs_from_the_source_is_refused` | refused; names `build.sh` |
| VLM and detector weights | `test_missing_weights_are_refused` (a missing file; a missing folder) | refused; names the download and the variable |
| Gateway | `test_a_stopped_gateway_is_refused`, `test_a_missing_gateway_token_is_refused_without_printing_it`, `test_the_token_is_never_printed` | refused; the token never appears in the output |
| Busy ports | `test_busy_ports_are_refused` (a real listener) | refused; names `ss -ltnp` |
| Another heavy job | `test_another_heavy_job_is_refused` (PX4 and a Gazebo GUI in the process list); `test_a_held_heavy_lock_is_refused_unless_this_session_holds_it` (a real `flock` holder; then the same lock inherited by this session) | refused; accepted when the session holds the lock |
| Network, disk, simulator builds | `test_the_loopback_only_namespace_is_refused`, `test_a_full_disk_is_refused`, `test_a_missing_simulator_build_is_refused` | refused |
| Command line | `test_the_command_line_refuses_and_writes_the_resolved_paths` | exit 1; `--env-out` carries `ARGUS_ORB_NODE` and the scene folder |
| The launcher | `test_the_launcher_refuses_when_the_preflight_fails` (exit 2, no session folder, lock not taken); `test_the_launcher_never_reuses_a_session`; `test_the_other_terminals_need_the_launchers_session` (stack, slam, perception, report, view); `test_a_session_name_cannot_leave_the_runs_folder`; `test_the_script_stops_only_its_own_processes_and_prints_no_token` | refused |

`uv run --frozen pytest -q simulation/tests/test_m2_preflight.py simulation/tests/test_m2_run.py`: **37 passed**. `shellcheck -S warning simulation/scripts/m2_run.sh`: clean.

## Dry check on the reference laptop

2026-12-11, under `flock ~/.local/share/argus-watch/heavy.lock`, from this branch's worktree. Nothing flew.

**A. Defaults in a fresh worktree:** no `data/`, no model extra, default builds and weights. The preflight refuses with 12 problems, among them real drift on this machine:

```text
FAIL  model extra: torch/transformers are not importable from .venv (a plain `uv sync` removes them)
      fix: uv sync --frozen --all-packages --extra model
FAIL  executor install: no /home/pandan/ARGUS-worktrees/164-m2-run-guide/runtime/ros2_ws/install/setup.bash
FAIL  scene: data/scenes/flood-dev-a/baseline has no flood_dev_a_baseline.sdf and manifest
FAIL  people models: standing_person: no model.config, model.sdf in data/fuel/fuel.gazebosim.org/openrobotics/models/standing person/3   (and the other four)
FAIL  orb-slam3: the node /home/pandan/argus-deps/orbslam3/node_ws/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe was built before the last change to its source (experiments/slam/orbslam3/ros2_ws/src)
FAIL  orb-slam3: the adapter in /home/pandan/argus-deps/orbslam3/argus_install does not match this checkout's source (argus_slam: argus_slam/common/alignment.py differs from the installed copy; …)
FAIL  vlm weights: HuggingFaceTB/SmolVLM-256M-Instruct@d039ab0d4b93: /home/pandan/argus-deps/models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d4b9311b617e8ffec1d06c8464364aeb3 does not exist
preflight: 12 problem(s); fix them and run it again
```

The default ORB-SLAM3 builds `node_ws` and `argus_install` (2026-12-06) predate #151 (ORB-SLAM3 input-gap guard). #101 flew `node_ws_151` and `argus_install_151`, which match.

**B. This machine's own setup:** `ARGUS_DATA=/home/pandan/ARGUS/data`, the main checkout's executor install, #151's ORB-SLAM3 builds, the SmolVLM weights on D:. After `uv sync --frozen --all-packages --extra model` and `npm --prefix apps/dashboard ci` in the worktree:

```text
M2 preflight: scene flood-dev-a/baseline, checkout /home/pandan/ARGUS-worktrees/164-m2-run-guide
ok    checkout
ok    model extra
ok    simulator
ok    executor install
ok    scene
ok    people models
ok    orb-slam3
ok    vlm weights
ok    detector weights
ok    gateway
ok    network
ok    ports
ok    heavy jobs
ok    disk
preflight: ok
```

**C. The launcher, started briefly** (`m2_run.sh up doc-m2run01-dry-122421`, then `…-122540`, under the same variables):
- the preflight passed; session folder, zone catalog (`demo-zone-a`, `flood-dev-a`) and monitor `m2-flood-dev-a` written;
- `argus-admin openclaw check-tools` passed; backend up in about 17 s (`{"status":"ok"}`); dashboard HTTP 200, and its `/api` proxy reached the backend;
- the next steps printed;
- through the API, as the dashboard does it: the catalog offered monitor `m2-flood-dev-a`, scenes `flood-dev-a`, `flood-dev-b`, `flood-eval-a` and UAV `uav-1`. A profile with those choices was created (201) and prepared (200). Its launch commands were the stack (`sitl_executor.sh external`, `x500_stereo`, `flood_dev_a_baseline`) and ORB-SLAM3 (`run_adapter.sh live`) that `m2_run.sh stack` and `slam` fill in. Verification: `configuration` and `report_monitor` **ok**; `uav-1.fleet`/`runtime` missing and the rest not checked, as expected with no stack running;
- the gateway token appears in no session file or log;
- stopped by the launcher's PID (`kill -TERM`): exit 130, backend and dashboard stopped, ports 8000 and 5173 free again.

The dry sessions are kept in `/home/pandan/ARGUS/data/runs/doc-m2run01-dry-*` (git-ignored, a few kB each).

## Live run (machine tab)

One live run by the guide (flown 2026-12-11, *Live run results*), without the 3D view, on the reference laptop, outside the loopback-only namespace.

1. **Setup.** From the checkout that will fly (the main checkout after merge, or this branch's worktree), `git pull`, then:
   - the README's M2 one-time setup, but **only what the preflight reports**;
   - on this laptop, rather than rebuilding ORB-SLAM3, point at #151's builds. Also point at the SmolVLM weights on D::

   ```bash
   export ARGUS_ORB_NODE=~/argus-deps/orbslam3/node_ws_151/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe
   export ARGUS_SLAM_INSTALL=~/argus-deps/orbslam3/argus_install_151
   export ARGUS_VLM_WEIGHTS=/mnt/d/argus-models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d4b9311b617e8ffec1d06c8464364aeb3
   bash simulation/scripts/m2_run.sh preflight        # must end with "preflight: ok"
   ```

   From a worktree, also export `ARGUS_DATA=/home/pandan/ARGUS/data` and `ARGUS_ROS_INSTALL=/home/pandan/ARGUS/runtime/ros2_ws/install`, unless the worktree has its own scene, Fuel cache and executor build.
2. **Follow the README's [Run M2 in simulation](../../README.md#run-m2-in-simulation)**, session `m2run01-live-1`. Do every dashboard step yourself, and do **not** open the 3D view. The launcher takes the heavy lock; nothing else may run.
3. **Record** here:
   - the commit;
   - whether the checklist turned green and the run started;
   - OpenClaw's proposal (zone, pattern, altitude);
   - landed without PX4 failsafe or not;
   - `data/runs/m2run01-live-1/pass-marks.txt` (#91's four marks);
   - the recording verdict and the sightings count from terminal 5's final printout.
4. **If the flight fails** (a PX4 failsafe, or no landing): fly once more as `m2run01-live-2` and record both.

## Live run results (2026-12-11)

Machine tab, at `7519bde` (this branch, clean tree), from this worktree, on the reference laptop.
- It ran outside the loopback namespace, with **no 3D view**.
- **Environment:** `ARGUS_DATA=/home/pandan/ARGUS/data`, `ARGUS_ROS_INSTALL=/home/pandan/ARGUS/runtime/ros2_ws/install` (main's executor build) and `ARGUS_VLM_WEIGHTS` (the SmolVLM-256M stand-in on D:), as *Live run* step 1 allows from a worktree.
- **No ORB overrides:** main's default ORB-SLAM3 node and adapter were rebuilt first with #151's guard (machine tab, item 15). The preflight then ended **`preflight: ok`** with neither `ARGUS_ORB_NODE` nor `ARGUS_SLAM_INSTALL` set.
- **Gateway:** an OpenClaw gateway was already answering on 18789 (another tab's, `openclaw --profile argus`), so terminal 1 reused it.

**How the guide was followed:**
- Terminals 2–6 ran in the guide's order. Each moved on at the guide's "wait for" line: `M2 session … is up`, `stack ready: uav-1 fresh`, `live: waiting for …`, `>>> NOW`, `report emitted for flood-dev-a`, `>>> DONE`.
- Terminal 2 ran under `flock` on the heavy lock, so the launcher waited its turn.
- **Every dashboard step was done in the real dashboard** by Playwright, as the operator for the AFK owner:
  - **Run setup:** sign in as `operator`; **New profile** (uav-1, `flood-dev-a`/`baseline`, report source `m2-flood-dev-a`, `orbslam3-stereo-inertial-v1`); **Save profile**; **Prepare launch**; then **Start run** once **Ready to start** (`apps/dashboard/evidence/run-setup-real.mjs`).
  - **Mission:** open it under **Needs your review**; check the route; **Approve** and confirm; **Dispatch** and confirm; then **End run** after `>>> DONE`. The script approved only after a read-API check that the proposal was OpenClaw's, over `flood-dev-a`, a lawnmower with every waypoint at 12 m.
- Screenshots of each step are in `data/runs/m2run01-live-N/operator/`.

| | `m2run01-live-1` | `m2run01-live-2` | **`m2run01-live-3` (run of record)** |
|---|---|---|---|
| Checklist green, run started | yes; start HTTP 201, run `8f3c579a` | yes; start HTTP 201 | **yes; start HTTP 201, run `44941873`** |
| OpenClaw's proposal | `flood-dev-a`, `lawnmower/1`, 26 waypoints, all 12 m (mission `cc543e9a`, route `sha256:60e4f0da…`) | **none:** the analysis failed with "tool check failed: timeout: no response within 60 s". Nothing was approved or dispatched. | **`flood-dev-a`, `lawnmower/1`, 26 waypoints, all 12 m** (mission `3c4f7f1e`, the same route hash `sha256:60e4f0da…`) |
| Flight | completed, landed and disarmed, but **PX4 failsafe** `offboard_control_signal_lost` (AUTO_RTL and AUTO_LAND, then back to OFFBOARD; 840 ms of log dropouts) | not flown | **completed, landed and disarmed at (0.49, −0.46) m, no PX4 failsafe.** `offboard_control_signal_lost` was raised once with a brief AUTO_LAND, but no failsafe became active. |
| #91's pass marks | failsafe FAIL; RTF 0.979 PASS; ORB-SLAM3 keeps up PASS (12,060 processed, 897 dropped); memory FAIL (swap +2,296 MB) | — | **failsafe PASS; RTF 0.962 PASS; ORB-SLAM3 keeps up PASS** (12,801 = 11,744 processed + 1,050 dropped + 4 unpaired + 3 pending; delay growth −55 ms); **memory FAIL** (swap +2,027 MB, min MemAvailable 1,125 MB) |
| Alignment | `alignment_missing` (1 paired sample in the window) | — | **aligned** (version 48 after re-fits, residual RMS 0.34 m; initialization 13.7 s after takeoff) |
| Recording verdict | failed: (a) the failsafe; (b) IMU gap 1.26 s | — | **failed: (b) IMU arrival gap 1.96 s > 0.5 s** |
| Sightings | 2,335, 0 resolved (no alignment) | — | **2,328, 641 resolved** |
| Journal sync | acknowledged through entry 44,665 | — | acknowledged through entry 43,688; 43,599 applied, 86 excluded (34 before takeoff, 5 after landing, 47 without a sighting), 3 refused |
| Read-back | consistent, 0 problems, 0 orphans | — | **consistent, 0 problems, 0 orphans** |

**The re-fly.** `m2run01-live-1`'s PX4 failsafe triggered the guide's re-fly. The first re-fly, `m2run01-live-2`, stopped before dispatch: the shared gateway timed out on the tool check, so it never flew. After `argus-admin openclaw check-tools` passed again (13.5 s), `m2run01-live-3` flew as the single re-fly (AFK decision, 2026-12-11).

**Findings:**
- **The memory pass mark fails in every full live run.** Swap grew by 2.0–2.3 GB beside the detector, depth, ORB-SLAM3, the VLM stand-in, the recorder and the stack. The recording's simulator stalls (1.3–2.0 s) and the brief offboard-signal losses come with that pressure. The PX4 flight itself completed in both flown runs. As in M2-QA01, the full M2 pipeline is at the edge of the 8 GB reference laptop even without the 3D view.
- **The shared OpenClaw gateway can time out under load.** One analysis failed its 60 s tool check, then passed 13.5 s later. The guide's terminal 1 runs it in the same session.

**Kept:** `data/runs/m2run01-live-{1,2,3}` and the recordings `data/replay/m2run01-live-{1,3}`, with each run's screenshots, pass marks, read-back and logs.

## Acceptance

| # | Criterion | Evidence | Status |
|---|---|---|---|
| 1 | README has an M2 section a person can follow from a fresh checkout to a flown configured run, with the dashboard steps done by the operator | [Run M2 in simulation](../../README.md#run-m2-in-simulation): one-time setup, the terminal table with "wait for" lines, the dashboard steps; M1's section unchanged and labelled M1 | Written; proven by the live run |
| 2 | The preflight catches each of the four drift problems (controlled fixtures) and passes on a correct setup | *Controlled checks* (drift 1–4 and the correct setup); *Dry check* A and B on this laptop | **Met** |
| 3 | The launcher brings up the backend and dashboard for a generated scene; the guide's remaining terminals bring up the rest, and the checklist turns green | *Dry check* C: backend, dashboard, catalog, profile, prepare and verification for `flood-dev-a`. The stack, ORB-SLAM3 and a green checklist need the live run | **Met**: in all three live sessions the stack and ORB-SLAM3 came up and the checklist turned green |
| 4 | One live run by the guide (without the 3D view), with its result and #91's pass marks | *Live run results*: `m2run01-live-3`, with `-1` (failsafe) and `-2` (no dispatch) recorded | **Met**, with the limits recorded (memory pass mark, recording verdict) |

## Limits

- The full M2 pipeline is at the edge of the 8 GB reference laptop. #91's flight mark passed in M2-QA01 and `m2run01-live-3` but failed in `m2run01-live-1` (a PX4 failsafe), and the memory mark failed in every full live run. The recordings failed their IMU-gap check on simulator stalls. The guide does not change the pipeline stages (a non-goal).
- The 3D view is optional and warned: the owner's `m2-demo-3` run with it open ended in a PX4 failsafe, with all four pass marks failed.
- The executor freshness check compares the installed Python modules and launch files with the source. The ORB-SLAM3 node check compares the binary's time with the last commit to its source; an uncommitted source change is not seen.
