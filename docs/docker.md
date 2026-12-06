# Development and the M1 demo in Docker

This is the main setup path from [ADR 0024](adr/0024-containerized-development-and-demo-stack.md)
and [issue #75](https://github.com/Pandannnnn/ARGUS/issues/75). Container acceptance
requires actual Windows and Mac flights; see [the evidence record](evidence/dev-docker01.md).
The [native WSL2 path](../README.md#run-the-m1-demo-in-simulation-manual) remains supported.

## Requirements

- Docker Desktop with Compose, running Linux containers; Git and a local checkout.
- On Windows, use a WSL2 terminal and keep the checkout in its Linux filesystem.
- On Apple Silicon, build native `arm64`; do not set `platform: linux/amd64`.
- Start with at least 8 GB allocated to Docker and several GB of free disk. These
  are starting allocations, not a measured flight-performance guarantee. Toolchain
  compilation defaults to two jobs (`ARGUS_BUILD_JOBS`); GUI load must be measured.
- For AI proposals, the separate host OpenClaw profile from [its setup guide](../config/openclaw/README.md).
  No host Python, ROS, Gazebo, Node or uv is needed for the containers.

Run commands from the repository root. The three service names are `backend`,
`dashboard`, and `simulation`. `setup` is an explicit one-off initialization tool.
The default Compose services are app-only; the `demo` profile adds simulation and
the browser viewer ([Compose profiles](https://docs.docker.com/compose/how-tos/profiles/)).

## App only

```bash
docker compose build backend
docker compose run --rm setup
docker compose up -d --wait backend dashboard
```

Open <http://127.0.0.1:5173>. For this local demo, sign in as `operator` / `operator`.
Set `ARGUS_CONSOLE_PASSWORD` before the **first** setup command to choose another
password. Re-running setup explicitly applies migrations and preserves existing
identities/passwords and data; it does not rotate credentials. The backend refuses
uninitialized storage and never migrates automatically at startup.

```bash
docker compose logs -f backend dashboard
docker compose exec backend uv run --frozen --no-sync argus-admin reports emit \
  demo-zone-a "Family stranded on a rooftop near the school; water rising."
```

Start a run in the dashboard before emitting reports. Manual missions and run
exports work without a model or simulator. Without an executor, the UAV correctly
shows stale telemetry and dispatch remains unavailable. An agent without a host
gateway token is off; it is not replaced with a fake model.

Backend/dashboard sources are bind-mounted and reload automatically. After Python
or npm lockfile changes, rebuild the app image and refresh the dependency volumes:

```bash
docker compose build backend
docker compose run --rm --no-deps dashboard npm --prefix apps/dashboard ci
docker compose run --rm --no-deps dashboard npm --prefix apps/dashboard run gen:api:install
docker compose up -d --force-recreate backend dashboard
```

Only development dependencies live in the named volumes; persistent session data
does not. Each Compose project has separate npm volumes, preventing native macOS
dependencies from being loaded into Linux containers.

## Host OpenClaw

Keep your host `argus` gateway running. It must use the embedded OpenClaw runtime,
not the Codex harness; the latter can drop ARGUS's function tools. On this Mac the
gateway was configured on **18790** to coexist with another gateway on 18789.

In the terminal used for Compose:

```bash
export ARGUS_OPENCLAW_TOKEN="$(cat ~/.openclaw-argus/argus-gateway.token)"
export ARGUS_OPENCLAW_MODEL=openai/gpt-6-sol
export ARGUS_OPENCLAW_URL=http://host.docker.internal:18790
docker compose up -d --force-recreate backend
docker compose exec backend uv run --frozen --no-sync argus-admin openclaw check-tools
```

Use port 18789 in the URL if that is where **your ARGUS profile** runs. The setup
tool creates and the backend loads its own agent principal ID; do not paste a host
database's principal ID into a container environment. Each teammate signs in to
their own model account on the host.

The token is passed at runtime to the backend only, never as a build argument.
Do not save `docker compose config` or container environment dumps when it is set:
those can show the token. Host `.env` files are excluded from image builds.

Docker Desktop routes host connections through its VM/backend
([networking reference](https://docs.docker.com/desktop/features/networking/)). If
`check-tools` cannot connect, first verify the port, profile and token. Keep the
gateway on loopback where it works. Do not switch to an all-interface/LAN bind.
Any platform-specific fallback must expose only a Docker-reachable interface with
token authentication, as ADR 0024 permits. Record the actual route with that
platform's acceptance evidence; a hostname alone is not proof of connectivity.

## Full demo with the browser viewer

```bash
docker compose build simulation
docker compose --profile demo up -d
docker compose --profile demo ps
docker compose logs -f simulation
```

Initial compilation/downloads are substantial. The simulator entrypoint rebuilds
the two ARGUS ROS packages outside the source mount on each start; upstream PX4,
XRCE and `px4_msgs` remain in cached toolchain layers. Restart `simulation` after
editing executor sources. The application containers need not be rebuilt.

Open <http://127.0.0.1:6080/vnc.html?autoconnect=true&resize=scale> for Gazebo. The
GUI uses Xvfb, software rendering, x11vnc and noVNC **inside the simulation image**;
there is no host XQuartz/WSLg dependency and no published raw VNC/DDS port. Only
the UI/API/viewer ports are published, on host loopback. They default to
5173/8000/6080; override `ARGUS_DASHBOARD_PORT`, `ARGUS_BACKEND_PORT`, or
`ARGUS_VIEWER_PORT` before Compose starts if they are occupied.

In the ARGUS dashboard: start a run → emit a report → wait for the real proposal →
review the evidence/route → approve → dispatch when ready → observe landing and
completion. Starting containers never creates or approves a mission. PX4 keeps its
flight control/failsafes. The executor's authorization, speed and interruption
policies are unchanged.

An exited GUI/viewer process makes the simulation container `unhealthy` and logs
`DEGRADED`; it does not automatically stop or restart the executor/PX4. The browser
view is required for demo acceptance. After a viewer failure, let the flight finish
or use the operator's existing abort control, then diagnose the viewer log. Do not
restart the entire simulation mid-flight to repair a screen. A running viewer also
does not prove telemetry freshness or flight readiness.

The documented architectural fallback is Gazebo's browser-rendered web viewer.
It is not enabled or accepted by this implementation; if CPU rendering prevents
flight acceptance, record that failure and qualify the fallback before claiming
the demo works. Do not silently accept a headless demo instead.

## Offline raw replay (M5-REP01)

The `replay` profile replays raw stereo/IMU recordings ([#89](https://github.com/Pandannnnn/ARGUS/issues/89)) offline, with no simulator, PX4, executor or backend:
- **Image:** the existing `argus-simulation:local` image, for ROS 2, with an entrypoint that runs only `experiments/replay/raw_replay.py`.
- **No network:** `network_mode: none`. ROS 2 traffic stays in the container's shared memory, in replay domain 89.
- **Mounts:** the source read-only; the recordings from `ARGUS_REPLAY_DATA` (default `./data/replay`) at `/recordings`.

Build the simulation image first if it does not exist (`docker compose build simulation`).

```bash
export ARGUS_REPLAY_DATA=./data/replay
docker image inspect --format '{{.Id}}' argus-simulation:local          # record the image ID
docker compose --profile replay run --rm replay verify /recordings/rep01-dev-1
docker compose --profile replay run --rm replay replay /recordings/rep01-dev-1 \
  --sink inprocess --out /recordings/rep01-dev-1/replays/docker-inproc-1
docker compose --profile replay run --rm replay replay /recordings/rep01-dev-1 \
  --sink inprocess --out /recordings/rep01-dev-1/replays/docker-inproc-2
docker compose --profile replay run --rm replay compare /recordings/rep01-dev-1 \
  /recordings/rep01-dev-1/replays/docker-inproc-1 /recordings/rep01-dev-1/replays/docker-inproc-2
docker compose --profile replay run --rm replay replay /recordings/rep01-dev-1 \
  --sink ros-bag-consumer --out /recordings/rep01-dev-1/replays/docker-ros-1
docker compose --profile replay run --rm replay replay /recordings/rep01-dev-1 \
  --sink ros-bag-consumer --out /recordings/rep01-dev-1/replays/docker-ros-2
docker compose --profile replay run --rm replay compare /recordings/rep01-dev-1 \
  /recordings/rep01-dev-1/replays/docker-ros-1 /recordings/rep01-dev-1/replays/docker-ros-2
docker compose --profile replay run --rm --entrypoint cat replay /proc/net/dev   # only lo
```

- The same archive can be compared across native and Docker attempts: `compare` takes any number of attempt folders.
- Files written into `ARGUS_REPLAY_DATA` are owned by the container user (root), as for the `simulation` service.
- A replay never changes the sealed archive. Attempts go to `replays/`, which `verify` ignores.

## Persistence and a fresh environment

The default bind mount is `data/runs/docker-default/` on your host, mounted at
`/data` in the containers. It contains:

- `backend/`: the database, hashed principal store and private executor token;
- `setup.json`, `console.json`, `monitor.json`, `feed.jsonl`: the persistent demo
  environment and session feed (console.json includes the local demo password);
- `executor/`: durable executor journal and trace, retained across restarts;
- `simulation/<UTC>/`: each simulator boot's logs, bag, PX4 rootfs/ulog and checksums;
- `qa/`: read-back and run export.

All are ignored by Git. Keep the directory private; do not publish its contents
unreviewed. A Docker restart is **not** a new ARGUS run. Use Start/End run in the
dashboard. End the current run before preparing a new independent demo environment:

```bash
docker compose --profile demo down
export ARGUS_DOCKER_DATA=./data/runs/docker-my-next-demo
docker compose run --rm setup
docker compose --profile demo up -d
```

Choose a previously unused directory. This preserves the previous environment
without deleting or resetting it. Always use the same `ARGUS_DOCKER_DATA` for all
commands referring to an environment. `down` removes containers, not bind-mounted
data. Stop only after landing/abort; container shutdown is not a flight abort API.

## Scripted scenarios and verification

The existing controlled-driver SITL scenarios run headless in an isolated
one-off simulation container. They start their own scratch backend, as on the
native path, and never use the demo backend. They do create/approve test missions;
run them only for simulated acceptance, not an operator demo:

```bash
docker compose run --rm --no-deps -e ARGUS_VIEWER=0 \
  -e ARGUS_RUN_DIR=/data/scenarios/happy-01 simulation happy
```

Choose a new scenario directory each time. Supported cases are `happy`,
`duplicate`, `restart`, `backend` and `abort`. DDS, PX4, bridge, recorder and executor
stay within the same container and shared-memory namespace. No host IPC/privileged
container is needed.

After an operator demo, before ending its active run:

```bash
docker compose exec backend uv run --frozen --no-sync python \
  simulation/scripts/qa_readback.py --run-dir /data --redeliver
docker compose run --rm --no-deps backend bash scripts/check
```

Run-export/read-back paths are inside `/data` and map to your selected host
directory. Copy image IDs and nonsecret `docker version`, host architecture,
Docker CPU/RAM allocations and actual GUI load observations into the evidence
record. Copy `/opt/argus-deps/packages.txt` and `python-packages.txt` from the
simulation container for installed transitive package versions, and
`dds-dependencies.txt` for resolved DDS superbuild source revisions. Retain image IDs:
base/upstream pins alone do not freeze every apt/Python transitive dependency.

Run the same operator demo on Windows/amd64 and Mac/arm64 with real OpenClaw,
rejection/duplicate read-back, GUI enabled, landing, ulog and bag present. Preserve
failed runs, including #73-style stalls. Do not claim this is a field or multi-UAV
test. CI builds/checks the app image on both architectures and retains the existing
native `python` and `dashboard` jobs (required checks; the native path stays the
verified baseline) and the ROS controlled build/test job; it neither builds the
heavyweight simulator image nor runs a model or a flight.
