# Runs

Status: implemented for M1-RUN01 (model exchanges are exercised with controlled data until M1-AGT01 connects OpenClaw).

- `models.py`: `runs` (identity, clock kind, starter, manifest, end time; at most one active), append-only `run_events`, `model_exchanges`, file-backed `artifacts`.
- `api.py`: start, end, read the active run, export (`RunExport`).
- `recording.py`: `record_event`, `record_model_exchange`, `register_artifact`, `require_active_run` for other slices, inside their unit of work.
- `manifest.py`: configuration/version snapshot at run start; `redaction.py`: credential removal before storage.
- `repository.py`: low-level `add_run` / `get_run`.
- M2-CFG01 (#96): `profiles.py`, `profile_schema.py`, `resolution.py`, `scenarios.py`, `slam_catalog.py` and `configuration.py`: run profiles and the immutable configured-run snapshot.
- M2-CFG02 (#97): `launch.py`: prepare a launch configuration (`launch_sha256`, expected runtime, manual instructions), verify the running components (report monitor, Fleet readiness, each participant's runtime report), the run-start recheck under the write lock, and `RuntimeChanged` drift records. ARGUS launches nothing.
- M2-UI01 (#98): `catalog.py`: `GET /api/v1/run-profiles/catalog`, the choices the Run setup dashboard offers, each judged by the same resolution as a save, with the reason for every unavailable one. `launch.py` also returns the per-component readiness checklist (`components`) with each verification.
- M2-OPT (#190): `slam` may be `null`, no SLAM, the default for new profiles and the catalog's first SLAM choice. Resolution then skips the SLAM catalog, and `launch.py` expects, instructs and checks no SLAM adapter (no `uav-<n>.slam` line, no ORB-SLAM3 step, no drift from an adapter that runs anyway); the vehicle is `x500_stereo`.
