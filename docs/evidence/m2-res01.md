# M2-RES01 evidence: the shared hardware and compute envelope

Issue: [#85](https://github.com/Pandannnnn/ARGUS/issues/85). The contract was grilled and approved in the owner session on 2026-11-25 ([comment](https://github.com/Pandannnnn/ARGUS/issues/85#issuecomment-7166807473)). Recorded on 2026-11-26 on the reference machine below. These are real measurements of real SITL runs (PX4, Gazebo, the ROS 2 executor and OpenClaw `gpt-6-sol`); they are not formal trial results. Run folders stay in the git-ignored `data/runs/`.

## Reference machine and settings (owner decisions)

| | |
|---|---|
| Machine | the owner's laptop: AMD Ryzen 7 6800H (16 threads), 15.2 GB RAM, NVIDIA GeForce RTX 3050 Laptop (4 GB, driver 595.71) plus AMD Radeon integrated graphics, Windows with WSL2 |
| WSL2 limits | **8 processors, 8 GB memory**, 8 GB swap (`.wslconfig`; raised from 4 / 6 GB; the old file is kept as `.wslconfig.before-m2-res01`). Adjustable later; every run records the limits in force. |
| Where | natively in WSL2. Docker with GPU passthrough comes later (ADR 0024). |
| Rendering | the NVIDIA GPU through D3D12 (`simulation/scripts/gpu_render_env.sh`); AMD integrated is the fallback |
| Conditions | on mains power; heavy apps closed for measurement runs. Discord stayed open in the runs below, and `machine.json` lists it. |
| Not evidence | oiggg's Apple M4 Mac (development only) |

Hardware may still change before the formal trials; a change becomes a new profile. The 6–8 GB VRAM target stays provisional. No downloads, training or paid provisioning were used.

On 2026-11-26, the owner explicitly accepted this provisional baseline in the active review session with Discord left open, as recorded above and in `machine.json`. This accepts the recorded measurement conditions; it does not establish formal resource limits or resolve #73, whose two-flight acceptance condition remains unmet.

## What was built

- **`simulation/scripts/resource_sampler.py`** runs with every `sitl_executor.sh` run and writes `<run>/resources.jsonl` at about 1 Hz:
  - CPU (100 % = one core) and memory per component, including `other`, so components add up to the system;
  - system CPU, available memory and swap;
  - NVIDIA load and memory;
  - Gazebo's real-time factor;
  - the age of PX4's `battery_status` (stale over 5 s is the #73 symptom).

  At teardown it writes `resources-summary.{json,md}`.
- **`simulation/scripts/machine_inventory.py`** writes `<run>/machine.json`:
  - CPU, the visible processors and memory, and the `.wslconfig` limits;
  - the host's processors, memory and GPUs, and mains power;
  - the heavy Windows apps open, and the rendering selection.
- **`simulation/scripts/gpu_render_env.sh`** selects the rendering GPU, and the README's 3D-view command uses it.

## Findings while building it

- **Gazebo rendered on the CPU.** WSL2's default OpenGL is `llvmpipe`: the 3D view had been software-rendering on the CPU, competing with PX4. With `GALLIUM_DRIVER=d3d12` and `MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA`, `~/.gz/rendering/ogre2.log` reports `GL_RENDERER = D3D12 (NVIDIA GeForce RTX 3050 Laptop GPU)`, for both the GUI and headless server rendering. `AMD` gives `D3D12 (AMD Radeon(TM) Graphics)`.
- **Server-side camera rendering crashed (relevant to #86).** `gz sim -s --headless-rendering` with a camera world segfaulted: `ogre2` resolved to Gazebo Jetty's plugin, the same conflict as the GUI. It works with `--render-engine-server "$ARGUS_GZ_RENDER_PLUGIN"` (the Harmonic plugin). #86's camera worlds must select it explicitly.
- **System CPU was undercounted about 4×.** On WSL2, the tick-sampled system figure in `/proc/stat` undercounted PX4's lockstep load: in a scripted flight, 56 % of one core instead of 231 %. WSL2 has no `/proc/schedstat`, so system CPU is the sum of exact per-process scheduler time. A calibration loop confirmed per-process accounting (109 % of one core for one busy process).

## Baseline: today's stack under full demo load

Each stack ran:
- the console stack in the `argus_flood` world;
- the OpenClaw gateway with real `gpt-6-sol` proposals (tool check passed);
- the dashboard, kept open in a signed-in headless browser that polls it;
- the Gazebo 3D view following the drone, on the NVIDIA GPU.

Two reports were emitted in turn. Each OpenClaw proposal was approved and dispatched through the API, so this is a measurement, not an acceptance run, and the two missions flew back-to-back (the #73 retest). Code: `ee1292d`.

| Stack | Run folder | Flight 1 | Flight 2 | #73 symptom |
|---|---|---|---|---|
| 1 | `res01-baseline-1` | completed | completed | none (`battery_status` never older than 0.012 s; 378 samples) |
| 2 | `res01-baseline-2` | *invalid*: a stray second driver, 3D view and browser from a crashed harness ran on the same stack (three flights, two GUIs) | | `Accel #0 fail: TIMEOUT!` during the third, overlapping flight; no failsafe; flight completed |
| 3 | `res01-baseline-3` | completed | **not ready**: "pre-flight checks failing" | `battery_status` stale **from 10 s after the first arming**, for the rest of the run; `Preflight Fail: Battery unhealthy` |

### Resource use (stacks 1 and 3; mean / p95 / max CPU in % of one core, peak memory)

| Component | Stack 1 CPU | Stack 1 RSS | Stack 3 CPU | Stack 3 RSS |
|---|---|---|---|---|
| Gazebo 3D view (NVIDIA) | 88 / 98 / 116 | 2.0 GB | 96 / 99 / 122 | 2.0 GB |
| Gazebo server | 58 / 62 / 68 | 280 MB | 59 / 62 / 67 | 269 MB |
| PX4 | 39 / 42 / 45 | 22 MB | 40 / 42 / 45 | 26 MB |
| ROS 2 executor | 25 / 27 / 33 | 88 MB | 25 / 28 / 31 | 87 MB |
| Clock bridge | 16 / 18 / 20 | 79 MB | 16 / 18 / 20 | 79 MB |
| Bag recorder | 8 / 9 / 10 | 77 MB | 8 / 9 / 10 | 77 MB |
| OpenClaw gateway | 4 / 16 / 141 | 2.2 GB | 4 / 17 / 149 | 1.1 GB |
| Backend | 4 / 7 / 53 | 151 MB | 3 / 6 / 13 | 152 MB |
| Browser and dashboard | 4 / 11 / 41 | 849 MB | 3 / 10 / 29 | 597 MB |
| Everything else (`other`) | 17 / 26 / 117 | 2.8 GB | 16 / 24 / 52 | 1.9 GB |
| **System (8 CPUs)** | **33 % / 37 %** of capacity | min available **1.5 GB** of 7.9 GB | **30 % / 38 %** | min available **2.5 GB**; swap peak 1.5 GB |
| NVIDIA GPU | load 30 % mean, 51 % max | **309 MB** of 4 GB | load 24 % mean, 47 % max | **309 MB** |
| Gazebo real-time factor | mean 0.999, min 0.964 | | mean 0.999, min 0.918 | |

## What this means for M2

- **CPU has headroom.** With 8 processors, the M1 demo uses about 2.5 cores (30–33 %). The 3D view is the largest single consumer, about one core, even with GPU rendering.
- **Memory is the tighter limit.** At the low point only 1.5–2.5 GB of 7.9 GB was free. The 3D view (2 GB) and the OpenClaw gateway (1–2 GB) are the largest. Stack 2, with a duplicate 3D view and browser, fell to 0.5 GB free with 1.5 GB swapped, and Gazebo briefly dropped to a real-time factor of 0.02. SLAM, the detector and the VLM will need more memory. Raise the WSL limit (for example to 10 GB, with heavy apps closed) when those arrive, as agreed.
- **The GPU is mostly free.** The 3D view uses about 0.3 GB of VRAM and a quarter of the GPU, leaving room for the #86 cameras and later the detector and VLM. The issues that add them must measure it.

## #73 retest: more CPU does not fix it

- **Result:** with 8 processors and GPU rendering, the stall reproduced on one of the two valid stacks (stack 3), and stack 2 showed the related `Accel #0 fail: TIMEOUT!`.
- **Not starvation:** at the onset in stack 3 the machine was not starved:
  - system CPU about 35 % of capacity;
  - 3.6 GB free;
  - Gazebo at real time (factor 1.0);
  - PX4 at its usual 40 % of a core.
- **Where it happened:** this time the stall began during the first flight, about 10 s after arming. In #73's first report it began about 3 s after disarm. Both are close to PX4's logger opening or closing its flight log (`SDLOG_MODE 0`: a new file at arming). That is a correlation, not a proven cause.
- **Recorded in [#73](https://github.com/Pandannnnn/ARGUS/issues/73).** The stall is a PX4 SITL defect that host headroom does not prevent. The console stack now restarts a stalled PX4 automatically. The cause and the upstream fix are in [the #73 evidence](px4-stall-73.md).

## Running table for later M2 issues

Each later issue records its own cost with the sampler as part of its acceptance and adds a row here.

| Issue | Component added | Measured on | CPU | Memory | GPU / VRAM | Notes |
|---|---|---|---|---|---|---|
| #85 | baseline: M1 demo stack, 3D view on NVIDIA | stacks 1 and 3 above | about 2.5 cores | min 1.5–2.5 GB free of 7.9 | 24–30 % / 309 MB | #73 still reproduces |
| #86 | stereo cameras and IMU (2 × 640×480 at 20 Hz, 200 Hz IMU) | A/B scripted flights `cam01-ab-*` ([M2-CAM01](m2-cam01.md)) | +0.5 core (Gazebo server +24 %, bridges +24 % of one core) | +480 MB (Gazebo +392 MB, bridges +89 MB) | +29 % load / +216 MB VRAM | real-time factor unaffected |
| #87 | person detector | | | | | |
| #91 / #99 | ORB-SLAM3 / VINS-Fusion | | | | | |
| #93 | pretrained VLM | | | | | |

## Checks

`bash scripts/check`:
- Ruff;
- backend, contract and plan tests, plus the new `simulation/tests/test_resources.py` (sampler component classification, `nvidia-smi` and PX4 listener parsing, summaries including a cut-off last line, `.wslconfig` parsing including malformed files, mains-power detection while charging, and container detection);
- API drift;
- dashboard lint, tests and build.

The unit tests are controlled checks; the measurements above are the real evidence.
