# DEV-DOCKER01 — container development and demo

Issue: [#75](https://github.com/Pandannnnn/ARGUS/issues/75).
Contract: [implementation interview and approval](../decisions/docker-implementation-contract.md).
Architecture: [ADR 0024](../adr/0024-containerized-development-and-demo-stack.md).

Recorded on 2026-11-17/18 on macOS 15.7.4 / Apple M4 MacBook Air (Mac16,12, 16 GB), Docker Desktop Engine 29.9.2,
native linux/arm64 containers, 10 CPUs and approximately 8 GB allocated RAM.
The implementation does not change mission authority or executor/PX4 flight policy.

## Acceptance status

| Criterion | Evidence/status |
|---|---|
| App image builds on Mac/arm64 | Built locally from the digest-pinned Dockerfile |
| App-only initialization and HTTP health | Passed against real container backend; no simulator/model substitute |
| Existing foundation suite inside app image | Passed: `bash scripts/check`, 400 Python tests, 16 dashboard tests, lint/format/types/OpenAPI/plan checks and dashboard build |
| Persistent identities/feed/database after restart | Passed: setup repeated, backend restarted, original operator login, rejected mission and run export retrieved through HTTP |
| Viewer failure and bounded shutdown | Passed with controlled subprocesses: missing Xvfb leaves executor alive and health degraded; six TERM-ignoring children cleaned up in 16.0 s. These are launcher checks, not real flight evidence |
| Simulation image with original pins | Passed ARM build and runtime pin checks: PX4 `d6f12ad1`, XRCE `73622810`, `px4_msgs` `86d8239e`, Gazebo 8.15.0; fresh ROS packages built in 2.68 s |
| Real simulator telemetry and browser viewer | Passed: fresh landed/disarmed UAV in AUTO_LOITER, rendered flood scene screenshot, noVNC HTTP 200 and WebSocket-to-VNC RFB handshake |
| Real container OpenClaw proposal | Passed: tool check 5.5 s; run `a5f671ad-44bd-4cf1-b06f-59f724993d93`, analysis `7342be1b-e3d2-4cb9-af85-7090120678a4`, mission `510ce7b8-d851-4deb-bee3-66278a33fdf2`. Proposal rejected without dispatch; export retained |
| Mac container flight with noVNC GUI and read-back | Passed with an automated operator, real model and real PX4 SITL on `25a876c`: run `2573b86d-63b3-48c8-b5c5-0198028374c0`, mission `08bbd363-a8c0-4eca-aee4-6c9d617c1228`, execution `6cba4892-7b0c-44d0-a244-e498f3a681ab`; seven QA read-back checks passed. Hands-on operator-console acceptance remains separate |
| Windows/amd64 build and full GUI flight | Passed with **owner hands-on approval** in the browser console, real `gpt-6-sol` and real PX4 SITL on `f4ecf04` (clean): run `48d70aae-fd68-4469-8e6f-f14d34f6924f`, mission `1f8a4daa-9373-4cd8-bb92-5765d27d2937`, approval `572ecc01-9c33-46ca-b16b-a2884a3a868e`, execution `63ad8f47-1da9-478e-8437-191d369c8e6d` completed; second proposal `a4745744-092b-41be-b930-9fdfc632016f` rejected by the owner; seven QA read-back checks passed. Required three viewer/simulator fixes found on this machine; see [Windows/amd64 run](#windowsamd64-run) |
| Logs/export/ulog/bag on host | Passed: flight export/read-back and trace under `data/runs/docker75-flight/`; finalized MCAP + metadata, PX4 ulogs, logs and SHA256SUMS under its `simulation/20261117T163347Z/` |
| CI image checks | App amd64, app arm64 and ROS all passed on `25a876c`: [workflow run](https://github.com/Pandannnnn/ARGUS/actions/runs/44125112930) |

The real idle GUI process was terminated deliberately: the executor stayed alive,
the health probe failed, and the supervisor logged `DEGRADED`. Subsequent Compose
shutdown returned exit 143 (TERM), not 137 (forced kill), and finalized recorder
metadata/checksums. This does not demonstrate viewer loss during flight.

## Automated Mac flight

The fresh environment used the host `argus` OpenClaw gateway on 18790 and
`openai/gpt-6-sol`; only the backend received its token. No model or executor was
mocked. The test signed in to the real backend as the local test operator, waited
for a real report-driven proposal and readiness, approved its exact revision/hash,
and dispatched it. It did not click the approval controls in a browser and must
not be described as the owner's hands-on acceptance.

The executor trace records 788 samples through check → prime → arm → fly → land,
max height 5.05 m, max/p95 speed 2.35/2.24 m/s, 76.9 simulated seconds armed, and
final ENU (−0.60, −0.54, −0.06) m, landed/disarmed. There was one execution and 81
claims of its same command. A separate rejected manual mission had no execution;
dispatch on both completed/rejected missions was refused. Redelivering the report
left reports 1→1 and analyses 1→1 after the rejection probe established that the
poller had read it. The export correlated report, model, approval and execution.

The initial disposable harness asserted on the last telemetry snapshot immediately
after receiving `completed`; that snapshot still showed armed and the assertion
failed. A follow-up read confirmed landed/disarmed, then the unchanged QA read-back
passed all seven checks. Both the original log and final result are retained;
this was an asynchronous read-back race, not a change to flight behavior.

The actual GUI rendered the flood scene; noVNC HTTP and the WebSocket/RFB handshake
passed, and process health passed while the flight ran. One resource sample showed
simulation 340% CPU / 1.149 GiB, backend 5% / 158 MiB, dashboard <1% / 105 MiB.
An additional image build and pre-existing local k3d containers were running.
This is a single successful run under that load, not a performance envelope or
resolution of #73. Image source dependencies and the native pin checks were
unchanged. The running simulation image ID was
`sha256:2e5fdbaac5ed7451a1cbbe9e4f1f24f44234df385624c30a3d629e966a31e93d`;
ARGUS sources were mounted at `25a876c` as the development design requires.

Both the idle and flight simulator sessions stopped through TERM cleanup, with
finalized recorder metadata/checksums. The native script's pin checks passed in
both sessions. Generated verification logs, screen captures, QA exports and the
disposable harness are retained under the ignored directories above. No flight
artifacts, credentials or screenshots are committed.

Native [M1-QA01](m1-qa01.md) remains the accepted flight baseline. Neither an image
build nor the health endpoint proves container flight readiness. The Windows/amd64
flight has passed with the owner's hands-on approval. The Mac/arm64 flight passed with
an automated operator; the contract's human-approved Mac flight is still pending, so
keep #75 open until it is recorded. Generated data remains outside Git in
`data/runs/`, including the isolated `docker75-check` verification environment.

## Windows/amd64 run

Recorded 2026-11-24 on an ASUS TUF Gaming A15 (FA507RC, AMD Ryzen 7 6800H), Windows
NT 10.0.26200, Docker Desktop with WSL2 integration, Docker Engine 29.6.2 linux/amd64,
4 CPUs and 6 GB RAM for WSL (shared by the Ubuntu distro and Docker's engine). Images
built locally from this branch: app
`sha256:afdbd68bcc73abb3aa90f4420ed0be3f0229f71d7b4a97c1374dd70e2990e959` (1.19 GB),
simulation `sha256:8ace2c2c381199d1b23d8ec8768be3a80ace51729f92be26fb05195a9038ee9f`
(12 GB); package manifests are in the image under `/opt/argus-deps/`. The runtime pin
checks passed: PX4 `d6f12ad1`, XRCE `73622810`, `px4_msgs` `86d8239e`, Gazebo 8.15.0,
world `argus_flood`.

**Found on this machine and fixed in this PR (before the flight):**

- `cd450e9`: PX4 never produced telemetry in the amd64 image. `ros-jazzy-ros-gz`
  bundles gz-transport 13.6.0 under `/opt/ros/jazzy/opt/gz_*_vendor` and puts it first
  on `LD_LIBRARY_PATH`; the pinned system Gazebo (transport 13.7.0) then failed on an
  undefined symbol in `gz service`, and PX4 timed out waiting for the world. PX4 and the
  Gazebo GUI now run without the bundled copies.
- `f4ecf04`: the Gazebo GUI opened at 1000x845 at an offset on the 1280x720 display.
  `docker/openbox-rc.xml` maximizes it without decorations (1280x720+0+0).
- `0d652f7` (after the flight): the browser view showed partial, stale tiles. x11vnc
  relied on X DAMAGE, which software OpenGL does not report reliably; it now polls the
  framebuffer (`-noxdamage`). This changes only the viewer process.

**Flight (owner hands-on).** The owner started the stack from the documented
commands, signed in to the console and did every console action. OpenClaw
`openai/gpt-6-sol` passed `check-tools` (11.1 s). A synthetic report produced analysis
`4a83e70f-c47a-4c93-bfa6-53d12a534dfb` and mission `1f8a4daa` (one turn); the owner
approved revision 1 at 07:04:49Z and dispatched it at 07:04:58Z. Execution `63ad8f47`
was claimed, accepted, started at 07:05:01Z and completed. Executor trace: 786 samples,
check → prime → arm → fly → land, max height 5.05 m, speed max/p95 2.33/2.23 m/s against
the approved 2 m/s, 76.7 simulated seconds armed, ended at (−0.61, −0.53) m landed and
disarmed; 78 claims of the same command. The simulator session ran on `f4ecf04`
(clean), recorded PX4 ulog `07_05_00.ulg`, a 35 MB MCAP bag and logs, and stopped
through TERM (exit 143) with `SHA256SUMS`.

**Rejection and read-back.** A second report produced analysis
`90a8e718-f23b-4bab-92ed-b07902257660` and mission `a4745744`, which the owner rejected
in the console. `qa_readback.py --redeliver` (in the backend container, simulator
session on `0d652f7`) passed all seven checks: each feed item became exactly one
report; the completed mission has exactly one execution and the rejected one none;
`POST /dispatch` on both → 409 `invalid_transition` with executions unchanged; the
redelivered report was read (probe rejected) with reports and analyses 2→2; the export
correlates the mission with its approval and execution.

**Load.** The simulation container used about 360% of the 4 CPUs and 1.1 GiB during
the session (software-rendered GUI, Gazebo server and PX4); backend and dashboard each
used under 3% CPU and under 170 MiB. The browser view was usable after `0d652f7`, but
the frame rate is limited at this load. No #73-style stall was observed in this single
flight; a second flight on the same stack was not attempted.

**Not covered:** no GUI screenshots were retained for this run (the owner viewed the
live noVNC view). Artifacts stay outside Git under
`data/runs/hands-on-20261124T054708Z/` (`qa/readback.md`, `qa/run-export.json`,
`simulation/20261124T064746Z/`).

## Required platform flight record

For each platform record the final commit, clean/dirty state, image IDs, host model
and architecture, Docker Desktop version and CPU/RAM allocation, package manifests,
OpenClaw model/tool check, run ID, mission/approval/execution IDs, GUI screenshots,
flight completion/landing, rejection/duplicate read-back, speed and timing, viewer
health and resource-load observations. Retain the run export, executor trace, bag,
ulog, logs and checksums. Preserve failures and #73-style stalls.

Do not attribute automated simulated-operator checks to a human. Model, real PX4
SITL and actual owner approval evidence must be identified separately.
