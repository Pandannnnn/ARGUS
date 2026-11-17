---
status: accepted
---

# Run the development and demo stack in Docker

Owner-approved on 2026-11-10 in the grill for [#75](https://github.com/Pandannnnn/ARGUS/issues/75). Bringing ARGUS up today means a long native install in WSL2:
- ROS 2 Jazzy, Gazebo Harmonic and the Jetty-conflict workaround;
- PX4 v1.17.0, the XRCE Agent and `px4_msgs` built under `~/argus-deps`;
- uv and Node.

That install only exists on one Windows machine. The stack must also run for teammates on Windows and macOS, so it moves into Docker. This supersedes only the clause of [ADR 0006](0006-candidate-simulation-baseline.md) that began natively "rather than containerizing the entire simulator". 0006's pinned versions, DDS/`ros_gz_bridge` design and validation gates stay in force.

**Accepted direction is not evidence.** Like 0006, this records a direction. The container path counts as working only after the real-integration evidence below.

## Decisions

- **What runs in containers:**
  - the app: backend and dashboard;
  - the simulation stack: PX4 SITL, Gazebo, the XRCE Agent, the `/clock` bridge, the bag recorder and the ROS 2 executor.

  **OpenClaw stays on each person's own computer**, signed in to their own provider account ([ADR 0004](0004-openclaw-objectives-and-scoped-tools.md)). Its sign-in is interactive and its profile is personal, and ARGUS reaches it over HTTP anyway. Each run records the model it used.
- **Container layout:**
  - **One simulation container** holds the simulation processes that `sitl_executor.sh` runs together today, so their shared-memory DDS transport keeps working.
  - **The backend and the dashboard** each get their own container.
  - **Networking:** the containers share a private Docker network and reach each other by service name. Only the dashboard, the backend and the 3D view are published to the host. OpenClaw is reached at `host.docker.internal:18789`.
  - **Rejected:** one container per process, because DDS would have to cross containers over UDP, adding work and timing risk on top of [#73](https://github.com/Pandannnnn/ARGUS/issues/73); and host networking, which is limited and opt-in on Docker Desktop for Windows and macOS.
- **OpenClaw access stays loopback-only where containers can reach it.** If a platform's containers cannot, the gateway may additionally listen on the Docker network only, never on the LAN, Wi-Fi or internet, and its token stays required. The gateway uses the owner's own model account, so wider exposure would spend that account for no benefit.
- **3D view:**
  - **The demo/console stack requires a 3D view.** Gazebo's own GUI runs in a container and is shown in the browser through noVNC at a published local port, identically on Windows, macOS and Linux.
  - **Scripted SITL scenarios and CI stay headless.**
  - **CPU load:** the GUI renders on the CPU, so acceptance must show flights stay stable with it running.
  - **Fallback and rejected options:** Gazebo's web viewer (rendered by the browser's GPU) is the documented fallback if the load is too high. WSLg-only windows and macOS XQuartz were rejected: WSLg exists only on Windows, and Gazebo's rendering does not work usefully through XQuartz.
- **Runtime and platforms:**
  - **Runtime:** Docker Desktop on Windows, macOS and Linux.
  - **Architectures:** images are built for both `amd64` and `arm64`, so Apple Silicon Macs run them natively. Emulating `amd64` on ARM was rejected because it is slow and would likely worsen SITL timing.
  - **Verification:** real flights on a Windows machine and on a Mac.
- **Images:**
  - built locally from Dockerfiles in the repository;
  - base images pinned by digest; PX4, the XRCE Agent and `px4_msgs` pinned by the same commits as `dependencies/simulation-candidate.json`;
  - layers ordered so ARGUS code changes never rebuild the toolchain;
  - nothing published to a registry for now (GHCR can be added later if build time hurts).
- **Development:** the repository is mounted into the containers. The backend reloads and the dashboard hot-reloads as now, and the executor restarts to rebuild its ROS package. Copying code into images for releases can come later.
- **CI ([ADR 0016](0016-ci-and-real-integration-evidence.md)):** CI builds the app image and runs the checks in it. The simulation images are too heavy for every PR, especially `arm64`. They are built and verified by hand, with real-integration evidence as 0016 requires.
- **Native setup:**
  - **Containers become the main documented path.**
  - **The native WSL2 setup stays supported** as the verified baseline until the container path passes an acceptance equivalent to [M1-QA01](../evidence/m1-qa01.md) on both platforms:
    - a real report;
    - a real OpenClaw proposal;
    - operator approval and dispatch;
    - a real SITL flight;
    - read-back.
  - **Then the owner decides** whether to retire the native setup.

## Consequences

- **Implementation still needs its own approval.** Issue #75 needs its implementation grill and explicit owner approval before coding (`docs/workflows/grill.md`). This record settles the architecture only.
- **Two moving parts must be verified on both platforms:**
  - containers reaching a host gateway that listens on loopback;
  - noVNC CPU load against the SITL timing problems tracked in #73.
- **Building PX4 and Gazebo for `arm64`** is new territory for this repository. Any version or build deviation must be recorded explicitly, not hidden by following moving upstream branches (0006).
- **No change to flight authority:** the operator still approves before dispatch, the backend still validates, and PX4 still owns flight control and failsafes.

Source: [#75 grill outcome](https://github.com/Pandannnnn/ARGUS/issues/75).

Implementation supplement: the [2026-11-17 contract](../decisions/docker-implementation-contract.md)
records approval for app-only startup, persistent environments and viewer degradation
without changing flight behavior. See the [Docker guide](../docker.md) and
[separate container acceptance evidence](../evidence/dev-docker01.md). The original
architecture approval above must not be mistaken for verified container flights.
