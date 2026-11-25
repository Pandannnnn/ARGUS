# Run setup plan revision

Historical approval record. The [2026-11-25 SLAM revision](slam-plan-revision.md) now governs candidate selection, scheduling and explicitly authorized backlog migration; retain the decisions below where not superseded.

Owner-approved on 2026-11-04 after the interview below and explicit confirmation of the complete proposal. This authorizes repository planning, documentation and decision-record updates only. No runtime implementation, GitHub issue publication, merge or deployment is authorized. M1 is in development and remains unchanged, including its code, task contracts, milestone description and prerequisites. M2–M5 remain unpublished repository specifications; `publication_scope` remains M0/M1.

This supplements the [VLM plan revision](vlm-plan-revision.md), preserving its required perception, fine-tuning and evaluation work. The machine-readable current plan remains `planning/vlm-revision.json`; earlier publication snapshots remain historical.

## Operator workflow and ownership

Choose or load a profile → prepare runtime configuration and launch instructions → launch the runtime manually → ARGUS verifies matching configuration and readiness → start the recorded run. The dashboard does not supervise or launch processes. Backend validation is authoritative; a saved selection or connected backend is not proof of runtime readiness. Missing, stale, incompatible or mismatched runtime evidence prevents the configured run from starting and explains what needs correction. Recheck applicable runtime conditions before dispatch through existing mission validation.

Readiness is specific to the run mode. Interactive simulation requires fresh readiness and matching configuration from the selected live UAVs and running scenario. Controlled replay instead validates the selected recording, checksums, calibration, recorded UAV identities and scenario provenance, common saved visual evidence and the actual replay adapter/configuration. Replay does not require live UAV registration/telemetry, flight readiness or a running Gazebo world, and cannot dispatch flight commands. Missing or mismatched replay inputs still prevent replay start.

Runs owns profile persistence and resolved configuration snapshots through capability-local use cases. Reports owns source/location/window validation, Fleet supplies registered resource/readiness evidence, and runtime adapters report their actual configuration. Reuse these explicit boundaries; no generic settings framework or separate configuration service is required.

Run setup exposes report source/location/window, an admitted SLAM pipeline, specific participating UAV identities, a supported scenario and saved profiles as each capability becomes available. The UAV count is derived from selected identities within validated capacity. M2–M3 remain single-UAV; M4 targets up to three after the relevant subsets and resource limits are verified. All participating UAVs use the same selected pipeline; installation alone does not establish admission. PX4 flight localization remains fixed and independent of that selection.

Technical SLAM parameters, sensor calibration and ROS namespaces stay in validated versioned configuration files. Prepared launch configuration must resolve those files without silently changing their settings. Configuration references, versions and hashes make advanced settings inspectable without exposing every parameter as a dashboard control.

Mission altitude, speed, duration and other authorization limits are not Run setup fields or profile defaults. OpenClaw proposes them with the objective, zone and eligible UAVs; the operator reviews/modifies/approves them after deterministic validation against zone restrictions, vehicle capabilities and safety constraints. Manual missions use the same model. Mission approval, authorized adaptations and abort/return remain independent of profile selection. Run configuration does not replace the mission envelope.

For configured interactive runs, Missions restricts mission resource eligibility to the immutable run participant set. OpenClaw receives that eligible set; proposals, manual missions, review/authorization changes, adaptations and dispatch must reject any UAV outside it even if that UAV is registered, zone-permitted, healthy and available. A mission may use a subset of the run participants; using any additional UAV requires a new run. Human approval cannot override run membership, and membership alone never authorizes flight. These are later configured-run requirements, not changes to M1 contracts.

Configuration is fixed at run start. Changing source/location/window, SLAM, participating fleet, scenario or other resolved setup requires a new run; mission lifecycle actions retain their existing authorization rules. Evidence of runtime drift or lost readiness must be visible and handled by existing mission/executor validation and failsafes, never silently rewrite the run snapshot.

## Profiles and research controls

Profiles persist locally through the backend and support create, duplicate, rename and edit, plus versioned JSON export/import. Imports validate schema, supported/admitted choices and resolvable configuration references; credentials are excluded. A profile imported on another installation must pass that installation's resource and compatibility checks. Loading or importing never launches processes or approves a mission.

At run start, persist an immutable resolved configuration snapshot including profile revision, selected resources, scenario and configuration/model/adapter versions and hashes. Preserve it in run export. Editing a profile does not alter earlier runs, and a frozen snapshot is provenance rather than a claim that live resources stayed healthy throughout execution.

Development profiles are editable. M5 experiment profiles freeze the agreed scenario, participating fleet, sensors, detector/VLM, projection, memory, agent/coordination policies and other controls from the evaluation protocol. The selected SLAM condition and prescribed trial seed come from the fixed trial matrix; they are not arbitrary overrides. Changing a locked control creates a new experiment-profile version. Advanced file changes must also be detected through resolved versions/hashes.

Controlled replay uses common recorded sensor and detector/VLM evidence. Interactive trials execute actual inference under frozen policies. Preserve the mode in the profile/snapshot and retain failures and timing. Real-source monitoring is available only after the M4 connector gate and is not a substitute for controlled formal experiment stimuli. Evaluator truth remains outside online decisions.

## Staged task contracts

Each task is a separate future implementation issue/branch/PR after issue-level grilling and owner authorization. These are unpublished planning IDs, not GitHub issue numbers.

| Milestone | Planning ID | Acceptance focus |
|---|---|---|
| M2 | M2-CFG01 | Backend profiles, JSON portability, immutable resolved snapshots/export and Missions enforcement of selected run participants; no mission authorization fields. |
| M2 | M2-CFG02 | Prepare runtime configuration/instructions; verify actual single-UAV, scenario and admitted RTAB-Map configuration before configured run start. |
| M2 | M2-UI01 | Run setup dashboard, supported synthetic report filters, profile management and actionable readiness/mismatch states. |
| M3 | M3-CFG01 | Select admitted RTAB-Map or ORB-SLAM3 only after common-interface admission; prove the selected method actually runs. |
| M4 | M4-CFG01 | Select validated UAV subsets, derive count and configure the allowlisted source/location/window; enforce participant eligibility and one pipeline across the fleet. |
| M5 | M5-CFG01 | Locked experiment profiles, fixed trial choices, mode-specific readiness, configuration-drift rejection and traceable exports for both evaluation modes. |

M2-QA01 and M4-QA01 gain actual configured-run acceptance with their new setup dependencies. M5-TRI01 requires M5-CFG01; locked profiles consume M5-PRO01's frozen protocol, not the reverse. Retain all existing prerequisites and research gates. Deterministic tests cover schema, persistence, import/export, locks and mismatches; actual runtime evidence is separately required for selected SLAM, fleet, scenario and source integration. A configured run or screenshot does not prove a mission flew or establish thesis results.

## Settled interview

- **Q1:** The initial suggestion to add basic setup in M1 was withdrawn at the owner's request because M1 is in development. Owner approved starting in M2 and extending later.
- **Q2:** Runtime startup/shutdown stays manual; the dashboard selects and validates supported resources.
- **Q3:** Expose supported system choices and saved profiles; advanced technical tuning stays in versioned files. The proposed inclusion of mission limits was subsequently corrected by Q9.
- **Q4:** Freeze resolved setup per run; changes require a new run. Existing mission review and abort remain available.
- **Q5:** Select UAV identities and derive count, within validated capacity; one UAV in M2–M3 and multi-UAV selection in M4.
- **Q6:** Use one selected SLAM pipeline across the participating fleet.
- **Q7:** Reusable editable profiles cannot change prior run snapshots; loading does not bypass readiness or approval.
- **Q8:** Editable development profiles coexist with versioned locked formal experiment profiles and prescribed trial choices.
- **Q9:** Owner corrected the initial recommendation: mission limits belong to OpenClaw proposals and operator mission review, not Run setup. Backend constraints continue to apply.
- **Q10:** Persist profiles locally and support credential-free versioned JSON export/import, with immutable actual settings recorded per run.
- **Q11:** Revise repository plan/docs without changing M1 or the GitHub implementation backlog. Repository records may later be committed and reviewed; no publication is authorized here.
- **Q12:** Prepare configuration and launch instructions, launch manually, verify actual runtime matches, then start the configured recorded run. A mismatched running SLAM method blocks start.

The owner explicitly confirmed the complete summary and authorized this repository planning revision. Runtime implementation remains pending issue-specific approval.

## PR review clarifications

The owner authorized these documentation corrections after the PR review: earlier VLM publication approval is historical and does not authorize republishing M2–M5; replay readiness is based on recorded evidence and the replay runtime rather than live flight resources; and selected run participants constrain every mission resource path through Missions. The later request to create PR #65 authorizes publishing this documentation PR, not future implementation issues. These corrections retain M1's contracts and the M0/M1 publication filter unchanged.
