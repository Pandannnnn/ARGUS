# Missions

Status: proposal, manual creation and review (M1-MIS01), route compilation with readiness (M1-VAL01), approval with durable dispatch (M1-MIS02) and selectable survey patterns (MIS-PAT01) are implemented. Operator abort arrives with the executor (M1-EXE01). This module owns the authorization model.

- `zones.py`: the reviewed zone catalog (`config/zones/`) with allowed UAVs, hard caps, route settings and scene verification.
- `routes.py` (with `geometry.py`): the deterministic route compiler. It runs for every new revision and refuses the write on failure.
- `patterns.py`: survey patterns besides the lawnmower (MIS-PAT01): resolving a requested pattern against the zone's `survey_patterns` (references, defaults, bounds) into the envelope's `survey`, and the expanding-square, perimeter, sector and corridor geometry.
- `readiness.py`: a pure readiness evaluation (zone, catalog, UAV snapshot from `features/fleet/snapshot.py`), shown in the mission view and rechecked at dispatch.
- `smoke_export.py`: `argus-admin routes export-smoke`, a zone's route in the SITL smoke format.
- `proposals.py`: agent proposals (idempotent per `proposal_id`); `manual.py`: operator missions — both create revision 1 via `lifecycle.py`.
- `review.py`: modify (new immutable revision), defer, reopen, reject; optimistic `expected_revision` and a guarded state update.
- `approve.py`: operator approval of the exact revision and authorization hash; never dispatches.
- `dispatch.py`: rechecks approval and readiness, then persists one execution (command, `TaskPlan`, UAV slot) in one transaction.
- `executions.py`: the execution ledger. It holds claim (the same command every time), executor events (idempotent per `event_id`), derived expiry and uncertainty, and guarded operator `resolve`.
- `flight_windows.py` (#165): each acknowledged execution's flight window in simulation time, from its executor events (first event to the terminal one, reported once landed and disarmed). Spatial Memory reads it to list a mission's sightings.
- `queries.py`: list and full view (revisions, decisions, source-report provenance, approval, executions).
- `models.py`: `missions`, `mission_revisions`, `route_plans`, `review_decisions`, `mission_source_reports`, `approvals`, `executions`, `execution_events`.

Every action needs an active run and records its event through `features/runs/recording.py` in the same transaction.
