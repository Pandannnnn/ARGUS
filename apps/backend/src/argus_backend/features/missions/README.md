# Missions

Status: proposal, manual creation and review implemented (M1-MIS01). Approval, route validation and durable dispatch are planned (M1-VAL01, M1-MIS02). This module owns the authorization model.

- `zones.py`: the reviewed zone catalog (`config/zones/`) with allowed UAVs and hard caps.
- `proposals.py`: agent proposals (idempotent per `proposal_id`); `manual.py`: operator missions — both create revision 1 via `lifecycle.py`.
- `review.py`: modify (new immutable revision), defer, reopen, reject; optimistic `expected_revision` and a guarded state update.
- `queries.py`: list and full view (revisions, decisions, source-report provenance).
- `models.py`: `missions`, `mission_revisions`, `review_decisions`, `mission_source_reports`. No command or execution tables.

Every action needs an active run and records its event through `features/runs/recording.py` in the same transaction.
