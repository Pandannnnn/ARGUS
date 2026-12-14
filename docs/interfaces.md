# Interface ownership

Read [project terms](../GLOSSARY.md), [operator authority](adr/0003-operator-authority-and-mission-envelopes.md), [OpenClaw boundaries](adr/0004-openclaw-objectives-and-scoped-tools.md) and [durable dispatch](adr/0005-durable-dispatch-and-runtime-boundary.md) for the decisions behind these contracts. M1 implements only the initial supervised one-UAV path; later observation/synchronization interfaces remain planned.

The M1 interfaces below are implemented; their accepted integration evidence is in [M1-QA01](evidence/m1-qa01.md). `GET /api/v1/health` returns `{ "status": "ok", "mode": "scaffold" }` and is unrelated to vehicle readiness. Later pose/observation/synchronization contracts remain planned; use [the SLAM interface](slam-interface.md) and [current revision](decisions/slam-plan-revision.md), not native estimator topics, as their design source.

`argus_contracts.EventMetadata` establishes a required `schema_version`, UUIDv4 event and run identities, producer sequence, an optional nonnegative simulation timestamp and an aware wall-clock timestamp. It confers no mission authority.

## Authentication (M1-AUTH01)

Requests carry `Authorization: Bearer <token>` (OpenAPI security scheme `ArgusBearer`). The backend hashes the token and resolves it to a stored `Principal`; payload or header claims never establish identity. Refusals use `RejectionResult`: 401 `malformed` (no bearer credential) or `wrong_principal` (unknown or revoked token), both with `WWW-Authenticate: Bearer`; 403 `missing_scope` when the principal lacks the route's scope; 403 `wrong_principal` when an executor addresses another UAV. `GET /api/v1/auth/whoami` returns the caller's `Principal` and never the credential. `/api/v1/health` is unauthenticated.

**Dashboard sign-in (M1-UI01).** Operators can also sign in with a name and password:
- `argus-admin principals set-password --name <name> [--principal-id <operator>]` stores a salted `scrypt` hash. Names and passwords are for operators only; passwords need at least 8 characters.
- `POST /api/v1/auth/login {username, password}` returns `LoginResponse{token, name, principal}`.
  - The token starts with `argus_s_`, is stored only as its SHA-256 in `operator_sessions`, and works like the operator's own key.
  - A wrong name or password gets one generic 401, "wrong username or password", after a 0.5 s delay.
- Sessions **never expire** (owner decision: 24/7 supervision) and survive backend restarts.
- `POST /api/v1/auth/logout` revokes the presenting session (409 for a non-session key). Revoking the operator principal ends all of their sessions.
- Agent and executor principals stay token-only.

## Runs (M1-RUN01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/runs` | `run:manage` | Starts the single active run (201) and records its manifest and a `RunStarted` event; 409 `invalid_transition` if one is active |
| `POST /api/v1/runs/{id}/end` | `run:manage` | Ends the run (`RunEnded`); 409 if already ended; 404 `not_found` |
| `GET /api/v1/runs` | `context:read` | Every run, newest first (the console's run picker) |
| `GET /api/v1/runs/active` | `context:read` | The active run, or 404 `no_active_run` |
| `GET /api/v1/runs/{id}/export` | `run:manage` | `RunExport`: manifest, events, model exchanges, artifacts and mission correlation |

Slices record through `features/runs/recording.py` (`record_event`, `record_model_exchange`, `register_artifact`) inside their own unit of work, so a state change and its event commit together. Without an active run these refuse with 409 `no_active_run`. Events are append-only with a per-run `sequence`. Recorded payloads, model requests/responses and errors pass through credential redaction (credential field names, bearer values, `argus_…` and `sk-…` keys).

## Run profiles and configured runs (M2-CFG01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `GET /api/v1/run-profiles`, `GET /api/v1/run-profiles/{id}` | `run:manage` | `ProfileView`: name, `revision`, `settings`, `settings_sha256`, origin, and the `problems` that keep it from resolving on this installation now |
| `POST /api/v1/run-profiles` | `run:manage` | `{name, settings}` → a new profile (201). A taken name is 409 `duplicate`; an unresolved reference is 422 `unresolved_reference` |
| `PUT /api/v1/run-profiles/{id}/settings` | `run:manage` | `{expected_revision, settings}` → the next revision. A moved revision is 409 `stale_revision`; no change is 409 `invalid_transition` |
| `POST /api/v1/run-profiles/{id}/rename` | `run:manage` | `{expected_revision, name}` → the next revision |
| `POST /api/v1/run-profiles/{id}/duplicate` | `run:manage` | Optional `{name}` → a new profile with the same settings (default name `"<name> (copy)"`) |
| `GET /api/v1/run-profiles/{id}/export` | `run:manage` | `ProfileDocument` (`format: argus-run-profile`, `schema_version: 1`, `name`, `settings`, `exported_from`) |
| `POST /api/v1/run-profiles/import` | `run:manage` | A `ProfileDocument` → always a new, separate profile (201); a taken name becomes the first free `"<name> (n)"`. Not a document → 422 `malformed`; another version → 422 `unsupported_version`; extra fields (mission limits, approval, tuning) or credential-like values → 422 `malformed`; unresolved references → 422 `unresolved_reference` |
| `POST /api/v1/run-profiles/check` | `run:manage` | The same checks as import, returned as `{valid, problems: [{path, code, detail}]}`; saves nothing |
| `GET /api/v1/run-profiles/catalog` | `run:manage` | `RunProfileCatalog` (#98): every choice a profile may name here (modes, fleet sizes, registered UAVs, flood scenes and variants, report monitors with their sources, zones and shorter windows, SLAM configurations), each with `available` and, when not, the `reason`. Judged by the same resolution a save uses; listing grants nothing. The first SLAM choice is "No SLAM" (`pipeline: none`, `configuration_id: null`, #190), saved as `"slam": null`. Known pipelines without a selectable entry (VINS-Fusion, Kimera-VIO) are listed unavailable |
| `POST /api/v1/runs` with `profile_id`, `launch_sha256` (and optionally `profile_revision`) | `run:manage` | Starts a configured run: resolves the profile now, rechecks the running components against the prepared launch configuration (M2-CFG02, below) and stores the snapshot and participant set with the run (`RunConfigured` and `RuntimeVerified` events). Unresolved → 422 `unresolved_reference`, no run; another current revision → 409 `stale_revision`; no `launch_sha256` or a runtime problem → 409 `not_ready`; a profile that no longer resolves to `launch_sha256` → 409 `hash_mismatch` |
| `GET /api/v1/runs/{id}/configuration` | `context:read` | The immutable snapshot (404 for an unconfigured run). `RunView.participant_uav_ids` and `RunExport.configuration` carry it too |

Settings hold supported system choices only: `mode` (`interactive`), `uav_ids` (M2: one registered UAV; it may be offline), `scenario` (`scene_id` of a development flood scene in `simulation/scenes`, and a `variant`), `reports` (a monitor in `config/monitors` by `monitor_id`, optionally narrowed to a subset of its `sources` and `zone_ids` and a shorter `max_age_s`) and `slam`: `null` or absent for no SLAM (#190, the default for new profiles), or `{configuration_id}` in [`config/slam`](../config/slam/README.md), which pins the advanced files by hash and must be admitted. Problem codes are `missing`, `invalid` (malformed, or a pinned hash differs), `unsupported`, `not_admitted`, plus `malformed`, `unsupported_version` and `credential` for documents.

The snapshot holds the profile ID, revision, settings and their hash; the participants (`uav_id`, model, namespace); the scenario config hash and world name; the monitor hash and effective filters; the SLAM configuration with every pinned file's hash (`null` with no SLAM); and the zone catalog hash. Its rows are never updated or deleted (database triggers refuse both), so a profile edit never reaches an earlier run or its export, and a different setup needs a new run.

In a configured run, Missions refuses any UAV outside the participant set with `not_run_participant`: proposal and manual creation and review `modify` (422), and review `reopen`, approval and dispatch (409), even when that UAV is registered, zone-permitted, healthy and available. Reject and defer remain possible. A mission may use a subset of the participants; membership never replaces approval. The OpenClaw context lists only participants in each zone's `uav_ids` and in the fleet. An unconfigured run (no `profile_id`) behaves as in M1. Starting a configured run starts no process.

## Launch configuration and runtime matching (M2-CFG02)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/run-profiles/{id}/launch-configuration` | `run:manage` | Optional `{expected_revision}` → `PreparedLaunchView`: `launch_sha256` (the resolved configuration without its time), the `configuration`, the `expected_runtime` and manual `instructions`. Stores and starts nothing |
| `POST /api/v1/run-profiles/{id}/launch-verification` | `run:manage` | `{launch_sha256, expected_revision?}` → `LaunchVerificationView{verified, problems[{component, code, detail}], components, observed}`; writes nothing. `components` is the readiness checklist (#98): each component in checking order with `status` `ok`, `missing`, `stale`, `unavailable`, `mismatch` or `not_checked` (its report has not arrived; `waiting_for` names it) and its problems. A changed configuration is the problem `configuration: mismatch` |
| `POST /api/v1/executors/{uav_id}/runtime` | `execution:report`, executor bound to `uav_id` | `RuntimeReport{executor_instance_id, sequence, px4_namespace, world{names, age_s, error}, slam}` → `RuntimeAck`. The latest report per UAV is kept; a sequence that is not newer from the same executor instance is ignored |
| `GET /api/v1/fleet/{uav_id}/runtime` | `context:read` | `RuntimeReportView`: the latest report as received, with its age |
| `GET /api/v1/runs/{id}/runtime` | `context:read` | `RunRuntimeView{matches, problems, observed}`: the running components now against a configured run's fixed configuration (Fleet availability left out) |

The checks, each a problem with code `missing`, `stale`, `unavailable` or `mismatch`:
- **`report_monitor`:** the backend's running monitor has the profile's `sources`, `zone_ids`, `max_age_s` and `future_tolerance_s`.
- **`<uav>.fleet`:** registered, telemetry fresh (`ARGUS_TELEMETRY_STALE_S`) and `available`.
- **`<uav>.runtime`:** a runtime report no older than `ARGUS_TELEMETRY_STALE_S`.
- **`<uav>.executor`:** the reported PX4 namespace is the participant's.
- **`<uav>.scenario`:** Gazebo transport serves exactly the scenario's world, read within 30 s.
- **`<uav>.slam`** (only when the profile selects SLAM; with no SLAM, #190, there is no such line, no SLAM launch step, and an adapter that runs anyway is neither checked nor drift):** the adapter identity (`/<uav>/slam/runtime`, forwarded within 5 s) reports the catalog's declared pipeline, the patched native tree, the hashes of the `pins` and `calibration` files it loaded, the settings hash the pinned generator gives for that calibration, `historical_corrections: native`, the initialization reference `/<namespace>/fmu/out/vehicle_local_position_v1`, and native output within 5 s.

The run start repeats every check while holding the database write lock, which runtime reports also take. A report therefore lands either before the check (and is checked) or after the run started. During a configured run, a participant report that changes how it compares (a restart, another loaded configuration, lost liveness) is appended once as `RuntimeChanged{uav_id, matches, problems, executor_instance_id, slam_instance_id}`. The snapshot never changes, and dispatch keeps its own readiness checks.

## Mission review (M1-MIS01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/missions/proposals` | `mission:propose` (agent) | `MissionProposal` → mission at revision 1, `pending_review` (201). Exact repeat of a `proposal_id` returns it (200); same ID with different content 409 `duplicate` |
| `POST /api/v1/missions/manual` | `mission:manual` (operator) | `ManualMissionRequest` → the same lifecycle (201) |
| `POST /api/v1/missions/{id}/review` | `mission:review` (operator) | `ReviewRequest{action, expected_revision, mission?, note?}`; returns `MissionView` |
| `GET /api/v1/missions`, `GET /api/v1/missions/{id}` | `context:read` | Summaries (each with its `run_id`; `?run_id=` filters to one run); full view with every revision, decision and source report |
| `GET /api/v1/zones` | `context:read` | `ZoneView[]`: the zone catalog (polygon, allowed UAVs, caps, route altitude and speed, scene-verified flag) for the manual mission form and Modify. Since MIS-PAT02 also `survey_patterns` (every permitted pattern, the lawnmower first, with its `reference` kind, its `settings` as `{name, default, min, max, integer}`, and a perimeter sweep's catalog `laps`), `landmarks` and `corridors` |

The backend resolves `zone_id` from the reviewed catalog in `config/zones/` and refuses (422 `out_of_envelope`) an unknown zone, a UAV the zone does not allow, or limits beyond the zone's caps. Agent proposals default to the `complete_approved_route` interruption policy; the operator can change it.

Proposals (`MissionProposal.survey`) and operator specs (`MissionSpec.survey`, for manual missions and `modify`) may name a survey pattern ([MIS-PAT01](#survey-patterns-mis-pat01)). Null, or `lawnmower` without settings, flies the zone's lawnmower.

Review transitions: `pending_review --modify--> pending_review` (new immutable revision n+1 with its own authorization hash; earlier revisions unchanged), `pending_review --defer--> deferred --reopen--> pending_review`, and `pending_review | deferred --reject--> rejected` (final; a retry is a new proposal). A different `expected_revision` returns 409 `stale_revision` with expected and actual revisions; any other transition is 409 `invalid_transition`; `modify` with no change is refused; the same envelope counts as a change when its recompiled route differs from the current revision's (or that revision has no route), so an operator can refresh a `zone_changed` or `no_route` revision. All mission actions need an active run (409 `no_active_run`) and are recorded as `MissionProposed`, `MissionRevised`, `MissionDeferred`, `MissionReopened` or `MissionRejected` in the same transaction. An approved mission can also be modified (back to `pending_review`), deferred or rejected; each withdraws its approval. Dispatched and completed missions cannot be reviewed.

## Routes and readiness (M1-VAL01)

Every revision (proposal, manual mission or `modify`) compiles a deterministic route before it is stored; if compilation fails, nothing is written. `RevisionView.route` is the `CompiledRoute` contract and `route_hash` is `sha256:` + SHA-256 of its JCS canonical JSON (like the authorization hash). The route is stored per revision (`route_plans`) and kept separate from the envelope. Approval binds the authorization hash; the envelope holds the resolved survey pattern, and the route is a deterministic function of the envelope and the zone's catalog entry, whose change makes the route `zone_changed` at dispatch. Approval therefore binds the exact reviewed route. `MissionProposed`/`MissionRevised`/`MissionApproved` events carry the `route_hash`.

- **Pattern:** `lawnmower/1` unless the envelope has a survey pattern (next section). The route takes off at the `mission_enu` origin and climbs to the zone's `route.altitude_m`. It then flies east–west passes `track_spacing_m` apart, from the southern row (`min north + edge_margin_m`) northwards, alternating direction and starting at the western end. It returns to the origin and lands. Every waypoint lies at least `edge_margin_m` inside the zone; the zone must be convex, so every leg does too. Coordinates are rounded to the millimetre, towards the interior.
- **Duration:** `1.2 × (horizontal length ÷ cruise speed + 2 × altitude ÷ 1 m/s)` simulated seconds.
- **Refusals (422):**
  - `out_of_envelope`: route altitude outside the mission's altitude limits or below the scene's minimum safe altitude, cruise speed above `max_speed_m_s`, or estimated duration above `max_duration_sim_s`.
  - `unsupported_geometry`: a non-convex zone, an origin closer than `edge_margin_m` to the boundary, no pass fitting, or more than 200 waypoints.

## Survey patterns (MIS-PAT01)

A zone's catalog entry may permit survey patterns besides the lawnmower in `survey_patterns` ([config/zones](../config/zones/README.md)). OpenClaw chooses one through `submit_proposal`; an operator can keep it, choose any other permitted pattern, landmark or corridor and settings, or drop it with `modify` (MIS-PAT02: the console's picker is filled from `GET /zones`). ARGUS resolves the request (`SurveyRequest{pattern, landmark_id?, corridor_id?, track_spacing_m?, max_legs?, inset_m?, radius_m?, width_m?}`) against the catalog and stores the result in the envelope as `MissionEnvelope.survey`: every setting explicit and each landmark or corridor with its geometry. The authorization hash therefore binds the pattern. A revised pattern is a new revision that needs a new approval. An envelope or route without a survey serializes exactly as before, so earlier hashes are unchanged.

| Pattern (`generator_version`) | Settings | Route between take-off and landing at the origin |
|---|---|---|
| `expanding_square/1` | `landmark_id`, `track_spacing_m`, `max_legs` | From the landmark: legs north, east, south, west, … of 1, 1, 2, 2, 3, 3, … × spacing |
| `perimeter_sweep/1` | `inset_m` (≥ the edge margin) | One counter-clockwise loop of the zone boundary moved `inset_m` inwards, from its corner nearest the origin |
| `sector_search/1` | `landmark_id`, `radius_m` | Three triangles through the landmark: corners at bearings 0°, 60°, (landmark), 240°, 300°, (landmark), 120°, 180°, back to the landmark |
| `corridor_scan/1` | `corridor_id`, `width_m` | Lanes along the corridor's centre line covering `width_m`, at most the zone's `track_spacing_m` apart, alternating direction, right lane first |

Every pattern flies at the zone's route altitude and speed, keeps every waypoint `edge_margin_m` inside the convex zone, uses the lawnmower's duration formula, and is rounded to the millimetre. `CompiledRoute.survey` repeats the selection; `track_spacing_m` is null for `perimeter_sweep` and `sector_search`.

**Refusals (422), with an actionable `detail`:**
- `malformed`: a reference the pattern needs is missing, or a setting it does not take is given (including any setting for `lawnmower`); an unknown pattern fails contract validation.
- `out_of_envelope`: the zone does not permit the pattern, an unknown landmark or corridor (the detail lists the known ones), a setting outside the catalog's bounds (the detail gives them), a pattern that would leave the edge margin (the detail gives the most legs, radius or width that fits, and names the setting to change), a duration above the mission's limit, or a selection the zone's catalog no longer resolves to the same references.

Through OpenClaw, every refused `submit_proposal` is also recorded in the run as `AgentProposalRefused{reason, detail, zone_id, survey}`.

`MissionView.readiness` is evaluated for the current revision whenever the view is generated. It never blocks review; dispatch (M1-MIS02) must re-evaluate it. `ready` is true only with no `problems`:

| Code | Meaning |
|---|---|
| `no_route` | The revision predates route compilation |
| `zone_unknown` / `zone_changed` | The zone left the catalog, or its polygon, UAVs, caps, route settings or survey patterns changed after compilation |
| `zone_not_scenario_verified` | The zone file has no `scenario_verification` evidence |
| `uav_unregistered` / `uav_retired` | The envelope's UAV is not in service |
| `telemetry_stale` | No telemetry, or older than `ARGUS_TELEMETRY_STALE_S` |
| `uav_unavailable` | Fleet availability is not `available` for another reason (health, pre-flight, not landed and disarmed, busy) |
| `battery_low` | Battery below `ARGUS_MIN_BATTERY_PCT` (default 50) |
| `outside_zone` | The UAV's reported east/north position is outside the zone |

Equal route, catalog entry and fleet state give an equal result. `argus-admin routes export-smoke <zone_id>` writes a zone's route in the SITL smoke-route format (developer verification only).

## Approval, dispatch and the execution ledger (M1-MIS02)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/missions/{id}/approve` | `mission:approve` (operator) | `ApproveRequest{expected_revision, authorization_hash, note?}`. Records an approval of exactly that revision and hash, and the mission becomes `approved`. A moved revision → 409 `stale_revision`; another hash → 409 `hash_mismatch`; not `pending_review` → 409 `invalid_transition`. Never dispatches. |
| `POST /api/v1/missions/{id}/dispatch` | `mission:approve` (operator) | `DispatchRequest{expected_revision}`. Rechecks the approval of the current revision and the [readiness](#routes-and-readiness-m1-val01), and that no execution is open (409 `not_ready` lists the problems; an open execution → 409 naming it). Then, in one transaction, it persists one `queued` execution with a new `execution_id`, the `ExecutionCommand` (`TaskPlan` v1 from the revision's compiled route, `expires_at = issued_at + ARGUS_COMMAND_TTL_S`, default 600 s) and the UAV's execution slot. The mission becomes `dispatched`. |
| `POST /api/v1/executors/{uav_id}/commands/claim` | `execution:claim`, executor bound to `uav_id` | `ClaimResponse{command, state, run_id, claim_count}`: the UAV's open execution, or `command: null`. Every claim returns the same command and execution ID; a restarted executor gets its open execution back. A command never received is not handed out after `expires_at`. |
| `POST /api/v1/executions/{id}/events` | `execution:report`, the assigned UAV's executor | `ExecutionEvent` (`received`, `started`, `completed`, `failed`, `aborted`) → `ExecutionView`. Transitions follow `ALLOWED_TRANSITIONS`; otherwise 409 `invalid_transition`. A repeated `event_id` is applied once (the same ID with other content → 409 `duplicate`), and re-stating the current state is accepted without change. `metadata.run_id` must be the execution's run. |
| `POST /api/v1/executions/{id}/resolve` | `mission:approve` (operator) | `ResolveRequest{state: failed\|aborted, note}` for a `queued` or `uncertain` execution. Allowed only while the UAV's telemetry is fresh, landed, disarmed and reports no execution; otherwise 409 `not_ready`. Recorded as `ExecutionReconciled` with that evidence. |

Execution states:
- **Time-based:** these are derived whenever executions are read, claimed or dispatched (there is no timer) and recorded as run events. Evaluating readiness (mission view, dispatch) first refreshes every open execution of the UAV, whichever mission it belongs to, and the mission list and fleet board refresh open executions too, so an expired command never holds the UAV slot or shows a stale status:
  - `queued` and unclaimed past `expires_at` → `failed` "expired before claim" (`ExecutionExpired`);
  - `queued` with no `received` within `ARGUS_ACK_TIMEOUT_S` (default 30 s) of the first claim → `uncertain`;
  - `received`/`started` while the UAV's telemetry is stale → `uncertain`;
  - `uncertain` from `received`/`started` returns to that state when fresh telemetry reports the execution (`ExecutionRestored`).
- **Resolving `uncertain`:** any executor event moves it to the reported state, except that a late `received` after `started` restores `started` instead of undoing progress.
- **Terminal states:** `completed`, `failed` and `aborted` release the UAV slot. `completed` makes the mission `completed` (final). `failed` and `aborted` return it to `approved`, so the operator may dispatch again, which creates a new execution ID; this never happens automatically. An open execution, including an `uncertain` one, blocks dispatch.

`GET /api/v1/missions/{id}` adds the standing `approval` and every execution (newest first). A run cannot end while one of its executions is open (409 naming them). Events recorded in the execution's run:
- mission: `MissionApproved`;
- execution: `ExecutionQueued`, `ExecutionClaimed` (first claim), `ExecutionAccepted`, `ExecutionStarted`, `ExecutionCompleted`, `ExecutionFailed`, `ExecutionAborted`;
- recovery: `ExecutionExpired`, `ExecutionUncertain`, `ExecutionRestored`, `ExecutionReconciled`.

This is duplicate suppression and explicit uncertainty, not exactly-once physical execution.

## Executor and operator abort (M1-EXE01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/executions/{id}/abort` | `execution:abort` (operator) | `AbortRequest{action: return_home (default) \| land_here, note?}` → `ExecutionView`. A command that no executor has claimed is `aborted` at once and its UAV slot freed (`ExecutionAborted`, `delivered: false`). Otherwise the request is stored (`ExecutionAbortRequested`) and returned as `abort` on every claim and in `ExecutionView`. A later request may change `return_home` to `land_here`; the first request time is kept. Changing `land_here` back to `return_home` → 409 `invalid_transition`, because the landing has already begun. A terminal execution → 409 `invalid_transition`. |

- **`ExecutionCommand.interruption_policy`:** each command carries the approved envelope's `interruption_policy`, so the executor can honour it while the backend is unreachable.
- **`aborted` events:** an executor may report `aborted` only after an operator abort was requested; otherwise → 409 `invalid_transition` (it reports `failed` instead).

The ROS 2 executor (`runtime/ros2_ws/src/argus_executor`) is one node with two threads, one for flight and one for HTTP, joined only by a per-UAV SQLite journal:
- **Claiming:** it claims every 2 s while idle and every 1 s while an execution is open.
- **Receipt:** a new command is journaled, and only then is `received` queued. A repeated delivery is recognized from the journal; if the backend still shows an older state, the current one is queued again with a new event ID.
- **Ordered delivery:** events wait in the journal's outbox and are sent in order once the backend is reachable. A refused event is logged and skipped. A 401/403 is treated like an unreachable backend: the event stays queued and the reply does not count as ground-link contact.
- **Telemetry:** posted at 1 Hz from PX4 topics, including the current `execution_id`.
- **Flight thread:** the 10 Hz offboard heartbeat on simulation time never waits on HTTP.

Before arming, the executor checks:
- the command has not expired and names this UAV;
- PX4 pre-flight passes and there is no failsafe;
- the UAV is landed and disarmed, with battery ≥ 50%, within 3 m of the launch origin;
- the plan is within this vehicle's limits (default 5 m/s and 30 m).

If any check fails, it reports `failed` without arming. A moving setpoint advances along the compiled route at `cruise_speed_m_s`, so the vehicle never flies faster than approved. `started` is reported once it is armed in offboard, and `completed` once it is landed and disarmed back at the origin.

| Situation | Executor behavior | Reported |
|---|---|---|
| Abort `return_home` / `land_here` | Fly home at cruise speed and land / land in place | `aborted` |
| No backend contact for 10 s, `return_to_launch` | Fly home and land | `failed` "ground link lost; returned to launch" |
| No backend contact, `complete_approved_route` | Finish the route; deliver events later | as flown |
| PX4 leaves offboard (failsafe) | Stop commanding; wait until PX4 has landed and disarmed | `failed` with the PX4 mode |
| Restart before takeoff | Check again and continue the same execution | as flown |
| Restart mid-flight | Re-enter offboard, fly home, land (only `failed` if PX4 already landed it) | `failed` "executor restarted mid-flight; …" |
| Idle, landed and disarmed while PX4 is still in OFFBOARD | Request PX4's Hold mode (once a second until it switches), so its pre-flight checks pass for the next mission | — |

The executor never starts a second flight for an execution. PX4's own Return mode is not used, because it climbs to its own altitude.

## Reports (M1-REP01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `GET /api/v1/reports` | `context:read` | `ReportView[]`, the accepted reports of the active run (or `?run_id=`), newest published first. Each carries its source and item ID, UTC `published_at`, `ingested_at`, catalog `zone_id`, text, and its provenance: the feed path, the feed file's SHA-256 when read, and the line number. Empty when no run is active or selected. |
| `GET /api/v1/reports/rejections` | `context:read` | `ReportRejectionView[]`: what the poller refused, why, and from which feed line. |

There is no write endpoint. Reports enter only through the backend's poller, which reads the controlled feed named by the [monitor config](../config/monitors/README.md) (`ARGUS_REPORT_MONITOR`) every `poll_interval_s`. With no monitor the poller is off; with no active run it idles. Each feed line is checked in a fixed order:
1. **Malformed:** not a JSON object with exactly `source_id`, `item_id`, `published_at`, `zone_id` and `text`; a time without a timezone; empty text. A final line without a newline that does not parse is treated as still being written and is checked again on the next poll instead.
2. **Duplicate:** the run already accepted that source and item ID. An exact repeat (after normalizing) is ignored. Different content is `changed_duplicate`, and the first version is kept.
3. **Source:** not in the allowlist → `source_not_allowed`.
4. **Zone:** the trimmed, lowercased ID is not a catalog zone → `unknown_zone` (never guessed); a catalog zone that is not watched → `zone_not_monitored`.
5. **Window:** published more than `max_age_s` ago → `outside_window`. More than `future_tolerance_s` ahead is not yet eligible and is re-checked on later polls.

Accepted items become reports of the active run. A unique (run, source, item) key makes repeated polls and restarts idempotent, and a new run ingests items still in the window as its own copies. A rejected line is recorded once per run (by its content hash); an edited line is assessed again. Run events:
- `ReportIngested` (report ID, source, item, zone, published time, feed hash, line);
- `ReportRejected`;
- `ReportFeedFailed` and `ReportFeedRecovered`, once per outage of an unreadable or missing feed.

The run manifest records the monitor file's SHA-256. Nothing here creates a mission. A proposal or manual mission may cite only accepted reports of the active run; any other ID → 409 `unknown_report`.

## Agent proposals (M1-AGT01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/agent/analyze` | `mission:review` (operator) | Analyzes the unanalyzed reports of the active run now, without the settle wait → 202 `AnalyzeAccepted{report_ids}`. Refused with 409 if the agent is not configured, no run is active, an analysis is running, or every report was already analyzed. |
| `GET /api/v1/agent/status` | `context:read` | `AgentStatus{configured, busy, model, openclaw_agent, pending_report_ids, tool_check}` for the console's status strip; `tool_check{ok, checked_at, detail}` is the last tool-passthrough check (null before the first) |
| `GET /api/v1/agent/analyses` | `context:read` | `AnalysisView[]` for the active run (or `?run_id=`), newest first. Each holds the trigger, status (`running`, `proposed`, `no_proposal`, `failed`), report IDs, reason or `failure_kind`, mission and proposal IDs, model, instructions hash, turns and refused proposals. |

The backend runs OpenClaw analyses through the gateway's OpenResponses API (`/v1/responses`, dedicated `argus` agent, pinned model; see [config/openclaw](../config/openclaw/README.md)). It is off unless `ARGUS_OPENCLAW_TOKEN`, `ARGUS_AGENT_PRINCIPAL_ID` and `ARGUS_OPENCLAW_MODEL` (the pinned model, recorded on every call) are set; the principal must be an active `agent`. A run cannot end while one of its analyses is running (409 naming it).

**When an analysis starts:**
- Automatically, when at least one report has never been offered to any analysis, and the newest such report is `ARGUS_AGENT_SETTLE_S` (30 s) old.
- When the operator requests one.

Each analysis takes every report of the run that no running or successful analysis took. Reports of a failed analysis carry forward, but are never retried on their own. Only one analysis runs at a time.

**The tool loop:**
- The first message holds the new reports in full plus a snapshot: zones, fleet and open missions.
- The model may call `get_report`, `list_reports`, `list_zones`, `get_fleet` and `list_missions`. ARGUS executes them with the agent principal's scopes and returns the results.
- It must finish with `submit_proposal` (a `MissionProposal` validated by Missions, with `zone_survey`, the default `complete_approved_route` policy and an optional `survey` pattern from the zone's `survey_patterns`) or `no_proposal(reason)`. `list_zones` and the snapshot list each zone's permitted patterns, landmark and corridor IDs and labels (no coordinates), defaults and bounds.

**Limits and failures:**
- At most `ARGUS_AGENT_MAX_TURNS` (8) model turns within `ARGUS_AGENT_TIMEOUT_S` (120 s).
- A refused proposal (for example `unknown_report` or `out_of_envelope`) is returned to the model once; a second refusal fails the analysis.
- Before an analysis ARGUS checks that OpenClaw forwards its tools (canary `argus_tool_check` with a nonce; a pass is reused for 15 min, a `no_tool_call` clears it). The check counts against the analysis time limit, a timed-out check fails as `timeout`, and its exchange is recorded with the analysis.
- Failures are recorded and never executable: `tools_not_forwarded` (the check failed), `no_tool_call`, `refusal`, `malformed`, `unknown_tool` (any tool ARGUS does not offer), `timeout`, `too_many_turns`, `provider_error`, `invalid_proposal`, `configuration`, and `interrupted` (cut off by a backend restart).

**What the run records:**
- events: `AgentAnalysisStarted`, `AgentProposed`, `AgentNoProposal`, `AgentAnalysisFailed`, and `AgentProposalRefused` for every refused `submit_proposal` (also one the model then corrected);
- every request and response or error, as a `ModelExchange` with credentials redacted;
- in the manifest: the model, the instructions hash and the OpenClaw agent.

The agent has no operator credential, approval or dispatch tool, PX4 interface, or native OpenClaw tools.

## Fleet (M1-FLT01)

| Endpoint | Scope | Behavior |
|---|---|---|
| `POST /api/v1/executors/{uav_id}/telemetry` | `execution:report`, executor bound to `uav_id` | `TelemetryReport` summary → `TelemetryAck{accepted, detail, availability}`; other UAVs 403 `wrong_principal`; unknown/retired UAV 404 |
| `GET /api/v1/fleet` | `context:read` | `FleetView{run_id, generated_at, stale_after_s, uavs[]}` |
| `GET /api/v1/fleet/{uav_id}` | `context:read` | `UavStatusView` |

UAVs are registered with `argus-admin uavs add/list/retire`; adding a retired UAV returns it to service. Only each UAV's latest report is kept; a report whose `sequence` is not newer than the stored one is acknowledged with `accepted: false` and ignored while the stored report is fresh. Once the stored report is stale, a lower `sequence` is accepted as a restarted executor's new baseline. Freshness is explicit: `age_s` is wall-clock time since the backend received the report and `fresh` is `age_s ≤ ARGUS_TELEMETRY_STALE_S` (default 5 s); HTTP success never implies freshness. The PX4 timestamp is kept alongside.

Availability is `available` only when the report is fresh, health and pre-flight checks pass, the UAV is landed and disarmed, and no execution is assigned or reported. Otherwise it is `busy` (running an execution) or `unavailable`, always with `reasons` (stale, health, pre-flight, not landed and disarmed, or an assigned/reported execution mismatch). Each UAV has one assigned-execution slot (`assign_execution`/`release_execution` in `features/fleet/registry.py`, used by dispatch); a second assignment, or one execution on two UAVs, is refused. Reports are accepted with or without an active run; during a run, availability changes are recorded as `UavAvailabilityChanged` (PX4 time as `sim_time_ns`). Staleness reached without a new report is computed when read, not logged.

## Mission, execution and principal contracts (M1-CON01)

`argus_contracts` defines versioned transport contracts. They are published as backend OpenAPI components without routes; the endpoints that use them belong to later issues. Serialized valid/invalid examples live in `fixtures/contracts/`.

| Contract | Producer | Consumer | Invariants |
|---|---|---|---|
| `MissionProposal` | Agent-tool handler | Missions | No authority, approval, revision, plan or execution fields; unknown fields are rejected. Requires source report IDs, rationale and an aware timestamp. Never dispatches. |
| `MissionEnvelope` / `MissionRevision` | Missions | Operator review, validation | Immutable revision with its own `revision_id` and order `revision` ≥ 1. M1 envelopes name exactly one UAV and a simple (non-self-intersecting) zone polygon. `authorization_hash` = `sha256:` + SHA-256 of the envelope's [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) (JCS) canonical JSON: UTF-16-ordered keys, no whitespace, ECMAScript number text (`10.0` → `10`), UTF-8; set-valued fields sorted. Any JCS implementation reproduces the hash. A hash that does not match the content is rejected. The optional `survey` (MIS-PAT01) is omitted while null, so envelopes without it keep their hash. |
| `ApprovalRecord` | Missions (operator session) | Dispatch | Binds mission ID, exact revision, authorization hash and operator principal. Editing the envelope creates a new revision that needs new approval. |
| `TaskPlan` | Missions | Executor | Separate `plan_id`/`plan_version`; binds authorization revision and hash; every waypoint carries its frame. Envelope containment is validated by M1-VAL01. |
| `CompiledRoute` | Missions route compiler (M1-VAL01, MIS-PAT01) | Operator review, dispatch | Deterministic route of one revision: pattern and its resolved `survey` (omitted for the lawnmower), generator version, zone digest, altitude, speed, spacing (omitted when the pattern has none), margin, waypoints in `mission_enu`, length and estimated simulated duration. Carries no authority. |
| `ExecutionCommand` | Missions dispatch | Assigned executor | Persisted `execution_id` reused on retry. Plan mission, UAV and authorization must match the command. Wall-clock `expires_at` after `issued_at`. Contains the full plan so execution never contacts the agent. |
| `ExecutionEvent` | Assigned executor | Missions/Fleet | `EventMetadata` with a required simulation timestamp; producer is the reporting UAV. Executors report only `received`, `started`, `completed`, `failed` (with reason) or `aborted`. |
| `Principal` | Backend authentication (M1-AUTH01) | All handlers | Kind-limited scopes: only operators hold `mission:approve`/`execution:abort`/`run:manage`; executors are bound to exactly one UAV. Payload claims never establish a principal. |
| `RejectionResult` | Backend | Any caller | Enumerated reason code; `stale_revision` names the expected and actual revisions. A rejection never creates an executable command. |

Execution states: `queued → received → started → completed | failed | aborted`. `uncertain` is entered from `queued`, `received` or `started` when an acknowledgement or progress cannot be confirmed, and leaves only through reconciliation to an executor-reported state. Terminal states have no exits and nothing re-enters `queued`; `queued` and `uncertain` are backend-derived.

Frames and clocks: M1 accepts only `mission_enu` (x east, y north, z up, metres; origin at the single UAV's PX4 local-position origin). Executors convert to PX4 NED. Simulation time uses `*_sim_ns`/`*_sim_s` fields (and `EventMetadata.simulation_time_ns`) scoped by `run_id`; wall-clock values are timezone-aware datetimes or `*_wall_s` durations. Missing frame or time references are validation errors, as are missing or unsupported `schema_version` values.

The remaining report/executor endpoints and events in docs/architecture.md are planned interfaces. Their implementation issues must specify schema versions, principal permissions, expected mission revisions, rejection reasons, acknowledgement meaning and idempotency behavior before exposing them.

Use HTTP and low-rate polling for application traffic. The executor's ROS/PX4 control loop remains independent of network/model waits. Slow inference belongs to supervised work with persistent status.

Mission approval binds the immutable authorization revision; bounded adaptations (later) have separately versioned plans. New authorization scope requires new approval. Duplicate execution delivery reuses one execution ID; uncertain acknowledgements require reconciliation.

Backend OpenAPI is the source for frontend transport types. Native ROS messages are translated by runtime adapters, with contract tests for frame, timestamp and identity fields.

The approved later-milestone [VLM revision](decisions/vlm-plan-revision.md) adds asynchronous crop/context descriptions, annotation status/provenance, local durability and qualified model selection. Geometry owns coordinates/association. Ground-link loss preserves local inference; replay reuses fixed visual outputs. These remain planned contracts, not implemented capabilities.

## Mission SLAM view (UI-SLM01)

`GET /api/v1/missions/{id}/slam` (operator, `run:manage`; 404 for an unknown mission) returns one `SlamView` per flight of the mission, newest first. A flight is an execution's window from #165 (`flight_windows.py`: its first executor event to its landing report, on the simulation clock); the list is empty until the UAV acknowledges a dispatch. Each view, for that UAV and window:
- `tracking` (`initializing`, `tracking`, `degraded`, `lost`, `unavailable`), `tracking_since_ns` and the native reason at the window's end, the current `session` and every session current during the window (`started_by` `start` or `reset`, `aligned`), and the alignment's latest version;
- `resets`: each reset's time, new and previous session, native reason and `unplaced_sightings` (captured in its session, unresolved as `session_reset`);
- `freshness`: `live`, `stale` (flying, and no SLAM record received for `stale_after_s` = 10 s), `ended` or `no_data`, with `updated_at` and `age_s`;
- `placement`: the window's sightings, `placed`, `unplaced` and unplaced counts by reason, from the latest estimates `GET /sightings` shows;
- `path`: SLAM's estimated path in the mission frame, aligned poses only, as `segments` of `{t_ns, east_m, north_m, up_m}` (at most 600 points) and `breaks` with a reason (`awaiting_alignment`, `alignment_missing`, `unaligned_session`, `initializing`, `no_poses`).

It reads only the SLAM records and alignment versions received by live sync (#95) and the stored sighting estimates, never a file, simulator pose or evaluator label, and it changes nothing.

## Observation and pose-history contracts (M2-OBS01)

`argus_contracts.observations` defines the records SLAM adapters and perception hand to Spatial Memory (`docs/slam-interface.md`, ADRs 0011, 0012, 0020, 0026). They carry no estimator names, so one common memory worker handles every pipeline. Fixtures are in `fixtures/contracts/observations/` and JSON Schemas in `packages/contracts/schemas/`.

| Record | Purpose |
|---|---|
| `EstimatorDeclaration` | estimator identity, upstream/config/wrapper hashes and declared capabilities. Historical corrections must not be `unavailable` for primary admission; `correction_batches` is `none` exactly when they are. |
| `PoseSample` | the pose at one capture, with tracking state, pose revision and the time it actually became available |
| `PoseRevisionBatch` | one coherent historical correction. `complete` replaces the session's earlier poses; `incremental` names its `predecessor_revision` and is staged until that revision is applied. Reconstructed poses name their anchor and rule, and culled anchors are listed. A pose cannot be both corrected and culled in one batch, and a reconstructed pose cannot use an anchor culled in the same batch or itself. |
| `SessionEvent` | tracking status, resets, disconnects, reconnects or merges (linked to the previous session) and pure rebases (a transform that moves no geometry) |
| `EstimatorMeasurement` | processing and correction delays, queue, drops and late inputs, and resource use with its measurement method |
| `Observation` | immutable sighting evidence: stereo image artifacts, detection box and confidence, common depth evidence, calibration hash, optical camera frame and the capture pose (or none yet) |
| `ObservationEstimate` | one estimate under one memory revision: `resolved` with a mission-frame position and its supporting capture pose, pose and alignment revisions, or `unresolved` with a reason from a closed list; it may supersede an earlier estimate |
| `CropCapture`, `SemanticAnnotation` | **provisional** until #93/#94: VLM inputs and asynchronous `pending`/`completed`/`failed`/`skipped` descriptions with model, prompt and raw output. Annotations never move coordinates. |

Conventions:
- **Frames:** ROS REP-103/105. The world frame is `mission_enu` (x east, y north, z up), bodies are FLU and cameras use optical frames (z forward, x right, y down). A frame whose last path segment has a `ned` or `frd` token (split on `_`, e.g. `px4_local_ned`, `uav_1/body_frd`) is rejected, while `uav_1/aligned` is fine; camera frames must end in an `optical` token. PX4 frames are converted at the adapter.
- **Transforms:** a `Transform` is the pose of `child_frame` in `parent_frame` (`T_parent_child`). Quaternions are `x, y, z, w` and unit length.
- **Units:** metres, radians and simulation time in nanoseconds.
- **Covariance:** a full 6×6 upper triangle or `"unavailable"`; an all-zero covariance is rejected.
- **References:** capture-pose references are structured (UAV, estimator instance, map session, sequence), never parsed from strings.
- **Clocks:** capture time, availability time and wall receipt (`metadata.recorded_at`) stay separate. A pose, a correction (each corrected pose carries its `capture_time_ns`) or an observation estimate cannot be available before its capture.
- **Closed lists:** `UnresolvedReason` is pose not yet available, awaiting predecessor revision, session reset, anchor culled, alignment missing, depth unavailable, depth pending, tracking lost or no position source. `BatchDisposition` is applied, awaiting predecessor, duplicate or stale. Unknown values are rejected.

  How the grill's single list of error states maps onto these values. The owner approved the split, the two additions and covariance represented as a value in the active session on 2026-11-26 for #84:

  | #84 grill error state | Represented as |
  |---|---|
  | pose not yet available | `UnresolvedReason.pose_not_yet_available` |
  | waiting for predecessor | `UnresolvedReason.awaiting_predecessor_revision` and `BatchDisposition.awaiting_predecessor_revision` |
  | session reset | `UnresolvedReason.session_reset` |
  | anchor culled | `UnresolvedReason.anchor_culled` |
  | alignment missing | `UnresolvedReason.alignment_missing` |
  | covariance unavailable | the covariance value `"unavailable"` (not a reason a location is unresolved) |
  | stale or out-of-order batch | `BatchDisposition.stale` or `duplicate` |
  | *(added)* no stereo depth at the detection | `UnresolvedReason.depth_unavailable` |
  | *(added)* tracking lost at capture | `UnresolvedReason.tracking_lost` |
  | *(added, #190)* the run has no position source (no SLAM selected) | `UnresolvedReason.no_position_source` |
