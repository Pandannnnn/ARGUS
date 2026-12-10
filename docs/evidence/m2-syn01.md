# M2-SYN01 evidence: persist and synchronize single-UAV semantic observations

**Status (2026-12-10): IN PROGRESS — work stopped at a safe point by the owner's wrap-up instruction.** Nothing here is accepted yet. No end-to-end run, no heavy job and no flight ran for this issue.

Issue: [#95](https://github.com/Pandannnnn/ARGUS/issues/95). Contract: [the owner-approved grill outcome](https://github.com/Pandannnnn/ARGUS/issues/95#issuecomment-7591334901). Branch `codex/95-observation-sync` from `main` at `0610761`.

## Built so far (code, not yet tested end to end)

**Contract amendment:** `UnresolvedReason.depth_pending` (a live sighting recorded before its depth); schemas re-exported.

**Backend (Spatial Memory slice):**
- Migration `0015_observation_sync`: `sync_streams`, `sync_entries`, `sync_artifacts` (bookkeeping) and `observation_depth_updates` (immutable, UPDATE/DELETE triggers).
- `sources.py`: `SlamBuilder` (incremental estimator view, also used by the folder reader), `make_sighting` shared by both paths, `normalize_alignment_versions`, `airborne_window(samples)`.
- `ingest.py`: shared identity `observation_identity(run_id, candidate_id)` (deterministic, version-4 layout) used by the after-flight ingest and live sync (decision 8); `write_estimate` with supersession; the ingest joins depth to live sightings still pending.
- `depth_updates.py`: `join_depth` (decision 5): depth joins as an update and a new estimate version; a repeat is recognised, a different depth refused.
- `live_sync.py`: `receive` (files first, then entries; contiguous acknowledgement including files; repeats; reordered entries kept unacknowledged; missing files named) and `apply_stream` (staged sightings wait for calibration, the live airborne window, and their capture pose; depth joins; annotation states bind through #94's `bind_sighting`/`bind_frame`; vehicle `buffer_full` refusals recorded; one memory revision per round; re-estimate on the first alignment version).
- API: `POST /api/v1/executors/{uav_id}/sync` (that UAV's executor only) and `GET /api/v1/sync` (operator); `SightingView` gains `depth` and `source`; trace and `verify` include depth updates.
- `annotation_runs.py`: binding takes a file resolver (folder after the flight, received files live).

**Executor (stdlib only):**
- `observations.py`: `ObservationJournal` (SQLite, one stream per journal file, 2 GB limit plus a 64 MB reserve for updates; `buffer_full` refusal entries; acknowledged files deleted and bodies dropped) and `ObservationFollower` (tails detector, depth, SLAM-adapter and annotation run folders; end markers become `source_end`).
- `observation_sync.py`: `ObservationUploader` thread (batches with base64 files, acknowledgement, resend of missing files, optional trace JSONL).

## Checks so far

- Existing backend tests pass after the refactor (462 passed). One expected failure: `test_committed_dashboard_openapi_document_is_current` (the dashboard `openapi.json` and types are not regenerated yet).
- `bash scripts/check` not run. No new tests written yet.

## Remaining (exact next steps)

1. Regenerate the dashboard OpenAPI document and types; `bash scripts/check`.
2. Wire the journal into `executor_node.py` (parameters `detector_run`, `depth_run`, `slam_run`, `annotation_run`, `calibration`, `observation_journal_path`, `observation_buffer_gb`, `airborne_gate`; a separate `Backend` with a longer timeout), the launch file and the README.
3. Dashboard (decision 7): Sightings poll every 5 s only while the run is active; show depth pending and description pending; a live-sync line from `GET /sync` (acknowledged sequence, waiting, `buffer_full` refusals).
4. Controlled tests: backend `test_observation_sync.py` (restart, repeated and reordered batches, missing pose and file dependencies, conflict refusal, depth join as a new version, live-then-ingest and ingest-then-live convergence with the same IDs); executor `test_observations.py` (journal restart, follower idempotence, buffer full refusal and pause, uploader against a fake backend with a link cut). A cross test running the executor journal against the real FastAPI app on `memory_support` folders.
5. Recording-based end-to-end run under the heavy lock (#100's `evl01-*-1` through the replay, detector, ORB-SLAM3 adapter, SmolVLM stand-in with `--gpu-duty 0.5`, post-run bag depth), with one 60 s upload cut through a TCP relay, then reconnect and read-back; a helper `experiments/memory/syn01.py`.
6. Fill this evidence file against the 8 decisions and 3 acceptance criteria.
