# Runs

Status: implemented for M1-RUN01 (model exchanges are exercised with controlled data until M1-AGT01 connects OpenClaw).

- `models.py`: `runs` (identity, clock kind, starter, manifest, end time; at most one active), append-only `run_events`, `model_exchanges`, file-backed `artifacts`.
- `api.py`: start, end, read the active run, export (`RunExport`).
- `recording.py`: `record_event`, `record_model_exchange`, `register_artifact`, `require_active_run` for other slices, inside their unit of work.
- `manifest.py`: configuration/version snapshot at run start; `redaction.py`: credential removal before storage.
- `repository.py`: low-level `add_run` / `get_run`.
