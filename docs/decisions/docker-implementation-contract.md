# Docker implementation contract — issue #75

Status: implementation authorized in the owner session on 2026-11-17, after the
2026-11-10 architecture interview recorded in [ADR 0024](../adr/0024-containerized-development-and-demo-stack.md).
The owner requested implementation of #75 and explicitly accepted Q1–Q3 below.
This record does not assert that container flight acceptance has passed.

- Q1: backend/dashboard can run without simulation; the full demo adds simulation
  and the required browser Gazebo viewer.
- Q2: restart preserves the database, identities, feeds, executor journal and run
  artifacts. A fresh environment uses an explicitly chosen new storage directory.
- Q3: viewer failure marks the demo degraded and prevents demo acceptance, but
  does not stop an active flight or change executor/PX4 policies.

Implement the three-service layout from ADR 0024, local digest-pinned images for
amd64/arm64, mounted development sources, host OpenClaw with configurable port,
explicit initialization/migrations, loopback-published UI/API/viewer ports, persistent
host artifacts, container checks in CI, and setup/acceptance documentation. Keep
native launch commands supported. Reuse the existing pin checks, executor, mission
authorization and QA read-back. No perception, model training, multi-UAV work,
production deployment, image publication or automatic flight authorization.

Verification: app image builds and existing automated checks; real container HTTP
sign-in/report/manual-mission/persistence checks; simulation build and pin checks;
then human-approved flights with real OpenClaw and the GUI on both Windows/amd64
and Mac/arm64. Keep missing platform evidence explicit and issue #75 open until
all acceptance criteria are met. CI does not run flights. Exact service names,
entrypoint organization and build commands are implementation choices.
