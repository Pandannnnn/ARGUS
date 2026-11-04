# Missions

Status: proposal, manual creation and review (M1-MIS01) and route compilation with readiness (M1-VAL01) are implemented. Approval and durable dispatch are planned (M1-MIS02). This module owns the authorization model.

- `zones.py`: the reviewed zone catalog (`config/zones/`) with allowed UAVs, hard caps, route settings and scene verification.
- `routes.py` (with `geometry.py`): the deterministic lawnmower route compiler. It runs for every new revision and refuses the write on failure.
- `readiness.py`: a pure readiness evaluation (zone, catalog, UAV snapshot from `features/fleet/snapshot.py`), shown in the mission view and rechecked at dispatch.
- `smoke_export.py`: `argus-admin routes export-smoke`, a zone's route in the SITL smoke format.
- `proposals.py`: agent proposals (idempotent per `proposal_id`); `manual.py`: operator missions — both create revision 1 via `lifecycle.py`.
- `review.py`: modify (new immutable revision), defer, reopen, reject; optimistic `expected_revision` and a guarded state update.
- `queries.py`: list and full view (revisions, decisions, source-report provenance).
- `models.py`: `missions`, `mission_revisions`, `route_plans`, `review_decisions`, `mission_source_reports`. No command or execution tables.

Every action needs an active run and records its event through `features/runs/recording.py` in the same transaction.
