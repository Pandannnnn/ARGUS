---
status: accepted
---

# Use one monorepo and a feature-organized application

Use one ARGUS monorepo and one Python/FastAPI backend organized into Reports, Missions, Fleet, Spatial Memory and Runs. Each use case keeps its validation, orchestration, persistence operations and tests together; Missions owns the authoritative mission lifecycle and Spatial Memory owns observation revisions. OpenClaw and per-UAV ROS/PX4 runtimes retain their own process and package structures.

This keeps cross-component contracts and experiments versioned together without the deployment and coordination cost of separate feature services. Shared infrastructure supports the slices; it does not replace them with generic service/repository layers. The local single-operator dashboard uses React, TypeScript and Vite, with an interactive map deferred beyond M1. This accepts a frontend toolchain to support later spatial supervision rather than choosing server-rendered pages for the first screen alone.

Source: [Q6, Q8–Q9, Q25 and Q39](../decisions/grilling-record.md).
