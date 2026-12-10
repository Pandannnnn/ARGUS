# M2-CFG01 evidence: run profiles, immutable run configurations and participant enforcement

Issue: [#96](https://github.com/Pandannnnn/ARGUS/issues/96). The contract is the owner-confirmed grilling record in the issue body (2026-12-05). On 2026-12-10 the owner approved implementation and accepted the four implementation choices below ([comment](https://github.com/Pandannnnn/ARGUS/issues/96#issuecomment-7578212779)). It follows [ADR 0023](../adr/0023-run-configuration-and-mission-authority.md) and the [run setup plan revision](../decisions/run-setup-plan-revision.md).

**Status: controlled checks pass. There is no real-run evidence, and none is claimed.** Every check below runs on temporary SQLite databases, credential stores and catalogs through the HTTP API and the OpenClaw toolbox. No simulator, PX4, SLAM process or model ran. Whether a configured run's choices match the processes actually running is #97 (launch configuration). The dashboard is #98 (run-setup dashboard).

## What was built

- **Runs** (`apps/backend/src/argus_backend/features/runs/`):
  - `profile_schema.py`:
    - `ProfileSettings` holds `mode`, `uav_ids`, `scenario`, `reports` and `slam`, with `extra="forbid"` at every level.
    - `ProfileDocument` is the portable `argus-run-profile` document, version 1.
    - Credential-named fields and credential-looking values are found with the run redaction rules.
  - `profiles.py`: create, list, read, edit settings, rename, duplicate, export, import and check, all with the `run:manage` scope. Edits and renames are optimistic (`expected_revision`). Names are unique. An import is always a new profile, and a taken name gets the first free `"<name> (n)"` under the write lock.
  - `resolution.py` resolves a profile against this installation, using each capability's own interface. The rules:
    - UAVs: Fleet's registry; in service is enough, offline is fine.
    - M2 accepts exactly one UAV and `interactive` mode.
    - Scenario: `scenarios.py`.
    - Reports: the Reports capability's `selection.py`.
    - SLAM: `slam_catalog.py`.
  - `configuration.py` turns the resolved settings into the run snapshot and stores it with its participant set when a configured run starts. `run_participants()` is what Missions and the OpenClaw toolbox read.
  - `api.py`:
    - `POST /api/v1/runs` takes an optional `profile_id` and `profile_revision`, and records a `RunConfigured` event.
    - `RunView` gains `profile_id` and `participant_uav_ids`.
    - `RunExport` gains `configuration`.
    - `GET /api/v1/runs/{id}/configuration` is new.
  - Migration `0011_run_profiles` adds `run_profiles`, `run_configurations` and `run_participants`. SQLite triggers refuse any UPDATE or DELETE of the last two.
- **Reports** (`features/reports/selection.py`): `ReportSelection` names a monitor config by ID and may narrow its sources, its watched zones and its look-back window, never widen them. The resolved selection pins the monitor file's SHA-256.
- **Scenario** (`features/runs/scenarios.py`): a development flood scene from `simulation/scenes` and one of the generator's four variants. Resolution reads only the scene config and pins its SHA-256. The sealed evaluation scene is `unsupported` here; it is reserved for the M5 locked profiles.
- **SLAM catalog** (`config/slam/`, `features/runs/slam_catalog.py`):
  - A profile names a configuration ID only.
  - The catalog entry pins the advanced files by repository path and SHA-256. For `orbslam3-stereo-inertial-v1` these are the ORB-SLAM3 `pins.json`, the settings generator with its tuning values, and the `stereo-v1` rig. The entry also records the upstream commit and its admission.
  - Resolution refuses a missing file, a changed hash, an unsupported pipeline, or an admission that is not `admitted` with an existing evidence record.
  - The shipped entry was `pending` on #91 (ORB-SLAM3 SLAM integration). #91 merged last and flipped it to `admitted`, citing `docs/evidence/m2-slm01.md`.
- **Missions** (`features/missions/participants.py`): `require_participants()` is called in the paths below, against the active run's participant set. An unconfigured run has none, and nothing changes for it.

  | Path | Refusal |
  |---|---|
  | `create_mission` (agent proposal over HTTP or the OpenClaw tool, and manual missions) | 422 |
  | Review `modify` | 422 |
  | Review `reopen` | 409 |
  | `approve` | 409 |
  | `dispatch` | 409 |

  Every refusal has the new reason `not_run_participant`.
- **OpenClaw context** (`features/agent/tools.py`): in a configured run, `list_zones` (and the opening context) lists only participants in each zone's `uav_ids`, and `get_fleet` lists only participants. The tool schemas and instructions are unchanged.
- **Contracts**: `RejectionReason` gains `unresolved_reference` and `not_run_participant`. The OpenAPI document and dashboard types are regenerated.

## Acceptance criteria

| Criterion | As built | Controlled check (`apps/backend/tests/test_run_profiles.py`) |
|---|---|---|
| Profiles persist across restart; import/export preserves supported settings and rejects invalid schemas, unsupported choices and unresolved references without including credentials | Profiles are rows in the backend database. Export carries `format`, `schema_version`, `name`, `settings` and `exported_from` only. Import validates the format, the version, credentials, the schema, then references, and reports each problem by settings path. | `test_profiles_persist_across_restart`, `test_export_import_round_trip_is_a_separate_profile`, `test_import_rejects_invalid_schemas` (9 cases), `test_profiles_never_carry_credentials`, `test_unresolved_references_are_reported_specifically` (12 cases, then several at once), `test_slam_configuration_must_be_admitted_supported_and_pinned` (6 cases) |
| Mission limits and approval are absent from profiles; loading/importing neither starts processes nor grants flight authority | The settings have no such fields. `limits`, `max_altitude_m`, `approval` or tuning keys in a document are 422 `malformed`. | `test_import_rejects_invalid_schemas`. `test_saving_and_importing_start_nothing_and_authorize_nothing`: `subprocess.Popen` is replaced by a failure, and saving, importing, duplicating and reading still leave no run and no mission. |
| Editing a profile does not alter an earlier run snapshot or export; changing resolved setup requires a new run | The snapshot is a copy written once with the run. Triggers refuse updates and deletes. A run's participants and configuration are read from the snapshot, never from the profile. | `test_a_configured_run_keeps_its_snapshot_after_profile_edits`: edit during the run, rename after it, export unchanged, a second run carries the new setup. `test_snapshot_rows_are_immutable`. `test_configured_run_start_refuses_stale_or_unresolved_profiles`. |
| Report source/location/window, admitted SLAM, UAV identities and scenario are supported settings; advanced files pinned by version/hash | `reports` (monitor and filters), `slam.configuration_id`, `uav_ids` and `scenario` are the settings. The snapshot records the monitor, scene config, SLAM catalog entry and every pinned file by SHA-256. A changed pinned file blocks the run start. | `test_a_configured_run_keeps_its_snapshot_after_profile_edits` (checks each hash against the repository file), `test_configured_run_start_refuses_stale_or_unresolved_profiles`, `test_the_shipped_orbslam3_configuration_is_pinned_and_admitted` (`…_and_pending` until #91 merged) |
| Configured interactive runs: proposals, manual missions, review/authorization changes, adaptations and dispatch reject non-participants; a subset is allowed; adding a participant needs a new run and never bypasses approval | `require_participants` on every existing path (table above). The OpenClaw context is scoped. **Adaptations:** no adaptation endpoint exists yet (`mission:adapt` has no route), so there is nothing to enforce. The module docstring requires the future path to call the same guard. | `test_a_registered_healthy_zone_permitted_outsider_is_refused_everywhere`, `test_participants_remain_eligible_subject_to_normal_authorization`, `test_openclaw_context_is_scoped_to_the_participants`, `test_the_unconfigured_openclaw_context_is_unchanged`, `test_unconfigured_runs_keep_m1_behaviour` |

The outsider check uses `uav-2`, which is in every respect an otherwise valid UAV:
- it is registered;
- it is allowed in the test copy of `demo-zone-a`;
- it reports fresh, healthy telemetry and the fleet shows it `available`.

It is refused on every path:
- proposal and manual creation;
- modify to it;
- reopen of a deferred mission naming it;
- approval of a pending mission naming it;
- dispatch of a mission naming it that an earlier run had already approved.

Rejecting a mission is still possible, and no command reaches `uav-2`. The subset case lifts the M2 one-UAV limit inside the test, as M4 will. A mission on one of two participants is created, a third UAV is refused, and dispatch still requires approval.

## Grilling-record points

| Record point | As built |
|---|---|
| Import a valid JSON profile as a separate profile | Always a new profile ID; the name is suffixed when taken; the original is untouched. Two concurrent imports of one name get `(2)` and `(3)` (`test_concurrent_imports_of_one_name_get_distinct_names`). |
| Every referenced resource resolves locally; report the specific invalid or missing reference | Problems carry a settings path and a code (`missing`, `invalid`, `unsupported`, `not_admitted`). Import refusals list them in the detail; `POST /run-profiles/check` returns them structured; `ProfileView.problems` shows them for saved profiles. |
| A registered UAV may be offline at import | `test_an_offline_registered_uav_imports`: no telemetry at all. Live readiness is left to #97. |
| M2 slice: one registered UAV, a supported flood scenario, the controlled report source and filters, an admitted ORB-SLAM3 configuration | `MAX_PARTICIPANTS = 1`, development flood scenes, `config/monitors` with narrowing filters, `orbslam3_stereo_inertial` as the only selectable pipeline. |
| Preserve the resolved snapshot in the earlier run and its export after a later profile edit | `test_a_configured_run_keeps_its_snapshot_after_profile_edits` |
| Verify persistence, round trips, invalid and missing references, collision-safe imports, participant enforcement across the mission paths | The tests named above. |

## Implementation decisions

These are implementation choices within ADR 0023, not new architecture. The owner accepted the last four on 2026-12-10 ([decisions](https://github.com/Pandannnnn/ARGUS/issues/96#issuecomment-7578212779)).

- **The SLAM catalog lives in `config/slam/` and is read by Runs.** No backend capability owned SLAM configuration. #91's code has no configuration registry. The profile references a configuration by stable ID; the reviewed catalog file pins its files and admission. #91's code is not imported.
- **The shipped ORB-SLAM3 entry was `pending` when #96 merged** (since flipped to `admitted` by #91). #91 was not merged then, so nothing was admitted on `main`, and a real profile naming it was refused `not_admitted`. Whichever of #91 and #96 merges last flips the entry to `admitted`, with `docs/evidence/m2-slm01.md` as its evidence. The tests use an admitted fixture entry with the same pinned files.
- **Report filters are recorded, not yet applied to the poller.** The snapshot records the selected monitor (hash) and its effective filters. The running poller still uses the backend's `ARGUS_REPORT_MONITOR`. #97 (launch configuration) enforces the selection against the running monitor at run start.
- **Two new rejection reasons** (`unresolved_reference`, `not_run_participant`). They are additions only; M1 requests get the same responses as before.
- **Development flood scenes only.** M2 profiles refuse the sealed evaluation scene, which is reserved for the M5 locked profiles.

## Checks

The full `bash scripts/check` passed (exit 0) on 2026-12-10, at the commit that adds this record:
- Ruff format and lint;
- the Python suite: 890 passed, including the replay-recorder tests;
- plan and decision validation;
- API drift (`openapi.json` and `schema.d.ts` regenerated);
- dashboard lint, type check, tests (19) and build.

`test_run_profiles.py` adds 22 tests (30 with the parametrized schema cases); the earlier backend tests pass unchanged apart from two expected lists: the head revision and tables in `test_persistence.py`, and the route list in `test_foundation.py`.

## Limits

- Controlled checks only: no configured run has been started against a live stack.
- Live readiness and runtime-configuration matching (#97) and the dashboard (#98) are later issues.
- No adaptation endpoint exists to test. The guard is ready for it.
- M2 is single-UAV; the multi-participant subset path is exercised only by lifting the limit in a test.
