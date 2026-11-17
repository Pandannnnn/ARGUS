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
| Windows/amd64 build and full GUI flight | Pending; requires the Windows acceptance machine |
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
build nor the health endpoint proves container flight readiness. Keep #75 open
until the platform flight criteria pass. Generated data remains outside Git in
`data/runs/`, including the isolated `docker75-check` verification environment.

## Required platform flight record

For each platform record the final commit, clean/dirty state, image IDs, host model
and architecture, Docker Desktop version and CPU/RAM allocation, package manifests,
OpenClaw model/tool check, run ID, mission/approval/execution IDs, GUI screenshots,
flight completion/landing, rejection/duplicate read-back, speed and timing, viewer
health and resource-load observations. Retain the run export, executor trace, bag,
ulog, logs and checksums. Preserve failures and #73-style stalls.

Do not attribute automated simulated-operator checks to a human. Model, real PX4
SITL and actual owner approval evidence must be identified separately.
