---
status: accepted
---

# Separate run configuration from mission authority

Owner-approved on 2026-11-04 after the [Run setup interview](../decisions/run-setup-plan-revision.md). Introduce dashboard Run setup in M2 and extend it through M5; M1 development and contracts remain unchanged. Runs owns reusable profiles, resolved run configurations and their immutable evidence; Missions retains proposal, review, authorization and dispatch policy. OpenClaw requests mission limits, deterministic validation enforces restrictions, and the operator approves the exact authorization revision. A saved profile grants no flight authority.

Operators select supported resources and admitted pipelines, prepare configuration and launch instructions, and start the runtime separately. ARGUS must verify matching runtime configuration and readiness before starting the later configured run. A dropdown is not evidence that running processes changed. This keeps process supervision out of the setup feature while requiring actual integration checks.

Readiness follows the mode: interactive runs verify selected live UAVs and the running scenario; replay verifies recording checksums, calibration, recorded UAV/scenario provenance, saved visual evidence and replay adapter configuration. Replay needs no live UAV telemetry or running Gazebo world and cannot dispatch flight commands.

For configured interactive runs, Missions enforces the immutable run participant set at proposal/manual creation, review/authorization changes, adaptations and dispatch. A healthy, available UAV outside that set is ineligible; adding it requires a new run. Missions may use a subset of participants, but neither membership nor a profile replaces operator authorization. This extends later configured runs only and leaves M1 contracts unchanged.

Record the resolved configuration, versions and hashes at run start; subsequent configuration changes require another run. Each participating UAV uses the same selected SLAM pipeline, with PX4 flight localization unchanged. Editable development profiles support exploration; versioned locked experiment profiles preserve frozen comparison controls and distinguish replay from interactive trials. This adds validation and provenance work in exchange for reproducible comparisons and a clear authority boundary. The [approved revision](../decisions/run-setup-plan-revision.md) defines staged acceptance. Planning approval does not authorize implementation or later-issue publication.

## Amended (2026-12-14, #190)

Owner decision of 2026-12-14 on [#190](https://github.com/Pandannnnn/ARGUS/issues/190) (M2-OPT, make SLAM optional for configured runs and live sightings), following [ADR 0029](0029-evidence-grounded-reconnaissance.md), under which the new study needs no SLAM. The separation of run configuration from mission authority above stands.

- **SLAM may be "none".** A run profile selects either an admitted SLAM configuration or no SLAM. No SLAM is the default for new profiles; existing profiles keep their selection. When a run selects SLAM, every participating UAV still uses the same selected pipeline. PX4 flight localization is unchanged either way.
- **A run with no SLAM has no SLAM component.** Resolution skips the SLAM catalog and the snapshot records `"slam": null`. The launch instructions have no SLAM step. Readiness, the start recheck and drift checks expect no SLAM adapter and check none.
- **Its sightings have no position source.** They are recorded and synchronized, live and after the flight, as unresolved with the explicit reason `no_position_source`. None waits for an estimator, and no position is invented. PX4 capture poses for sightings are a separate decision ([#194](https://github.com/Pandannnnn/ARGUS/issues/194), EVD-NAV).
- **The airborne gate reads PX4 local position from the executor.** With no SLAM, the executor journals PX4's local position as its own source. It is used only to decide the airborne window, never as a capture pose. With SLAM, the gate reads the SLAM adapter's references as before.

The ORB-SLAM3 path, its code and its tests stay; this amendment requires no new live ORB-SLAM3 evidence.
