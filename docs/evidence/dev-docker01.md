# DEV-DOCKER01 — container development and demo

Issue: [#75](https://github.com/Pandannnnn/ARGUS/issues/75).
Contract: [implementation interview and approval](../decisions/docker-implementation-contract.md).
Architecture: [ADR 0024](../adr/0024-containerized-development-and-demo-stack.md).

Verification in progress on macOS 15 / Apple Silicon, Docker Desktop Engine 29.9.2,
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
| Simulation image with original pins | Build in progress; not yet accepted |
| Real container OpenClaw proposal | Passed: tool check 5.5 s; run `a5f671ad-44bd-4cf1-b06f-59f724993d93`, analysis `7342be1b-e3d2-4cb9-af85-7090120678a4`, mission `510ce7b8-d851-4deb-bee3-66278a33fdf2`. Proposal rejected without dispatch; export retained |
| Mac container flight with noVNC GUI and read-back | Pending |
| Windows/amd64 build and full GUI flight | Pending; requires the Windows acceptance machine |
| Logs/export/ulog/bag on host | App files present; flight artifacts pending |
| CI image checks | Workflow added for amd64/arm64; final CI URL pending |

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
