# Runs

Status: run identity persisted (M1-DB01). Manifests, consequential events, model requests/responses, artifact metadata and exports are planned (M1-RUN01 and later).

- `models.py`: `runs` table — unique `run_id`, `clock_kind` (`simulation` or `wall`), optional label, UTC `created_at`. A simulation reset starts a new run.
- `repository.py`: `add_run` (rejects a reused ID with `DuplicateRunError`) and `get_run`, using the caller's unit-of-work session.
