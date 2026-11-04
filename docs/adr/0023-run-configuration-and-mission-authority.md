---
status: accepted
---

# Separate run configuration from mission authority

Owner-approved on 2026-11-04 after the [Run setup interview](../decisions/run-setup-plan-revision.md). Introduce dashboard Run setup in M2 and extend it through M5; M1 development and contracts remain unchanged. Runs owns reusable profiles, resolved run configurations and their immutable evidence; Missions retains proposal, review, authorization and dispatch policy. OpenClaw requests mission limits, deterministic validation enforces restrictions, and the operator approves the exact authorization revision. A saved profile grants no flight authority.

Operators select supported resources and admitted pipelines, prepare configuration and launch instructions, and start the runtime separately. ARGUS must verify matching runtime configuration and readiness before starting the later configured run. A dropdown is not evidence that running processes changed. This keeps process supervision out of the setup feature while requiring actual integration checks.

Record the resolved configuration, versions and hashes at run start; subsequent configuration changes require another run. Each participating UAV uses the same selected SLAM pipeline, with PX4 flight localization unchanged. Editable development profiles support exploration; versioned locked experiment profiles preserve frozen comparison controls and distinguish replay from interactive trials. This adds validation and provenance work in exchange for reproducible comparisons and a clear authority boundary. The [approved revision](../decisions/run-setup-plan-revision.md) defines staged acceptance. Planning approval does not authorize implementation or later-issue publication.
