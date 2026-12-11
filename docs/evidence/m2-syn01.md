# M2-SYN01 evidence: persist and synchronize single-UAV semantic observations

**Status (2026-12-11): built; controlled tests pass; one recording-based end-to-end run done (`syn01-e2e-1`) with the 60 s upload cut. Not yet reviewed.** A second end-to-end run on `evl01-perim5-1` (to show resolved positions and sightings synchronized outside the cut) was started and stopped unfinished at the hand-back; its partial output was deleted. The full `bash scripts/check` has not been run at the final commit (see *Checks*).

Issue: [#95](https://github.com/Pandannnnn/ARGUS/issues/95). Contract: [the owner-approved grill outcome](https://github.com/Pandannnnn/ARGUS/issues/95#issuecomment-7591334901). Branch `codex/95-observation-sync` from `main` `0610761`, with `main` `f848f62` (#98) merged in.

## What exists

- **Executor** (`runtime/ros2_ws/src/argus_executor`, stdlib only):
  - `observations.py`: `ObservationJournal` (SQLite, `synchronous=FULL`, one stream per journal file, contiguous sequences) and `ObservationFollower`, which tails the detector (`detections.jsonl`), depth (`depth.jsonl`), SLAM adapter (`records.jsonl`, `alignments.jsonl`, `init-references.jsonl`) and annotation worker (`annotations.jsonl`) folders. Files go into the journal's buffer (hard link or copy, checksum checked). End markers become `source_end` entries.
  - The 2 GB buffer: a new sighting that does not fit is refused with `buffer_full` (a refusal entry, synchronized and shown); its depth and descriptions are refused with it; smaller updates may use a 64 MB reserve, past which following pauses (the source lines stay unread, nothing is dropped). Acknowledged files are deleted and acknowledged bodies dropped.
  - `observation_sync.py`: `ObservationUploader`, its own thread; batches with their files (base64), contiguous acknowledgement, resend of missing files, a JSONL trace.
  - `executor_node.py` and the launch file: `detector_run`, `depth_run`, `slam_run`, `annotation_run`, `calibration`, `observation_journal_path`, `observation_buffer_gb` (2.0), `airborne_gate`. Off unless a folder is given.
- **Backend (Spatial Memory)**:
  - Migration `0015_observation_sync`: `sync_streams`, `sync_entries`, `sync_artifacts`, `observation_depth_updates` (immutable triggers).
  - `live_sync.py`: `POST /api/v1/executors/{id}/sync` (that UAV's executor only). Files first, then entries; acknowledgement is the highest contiguous sequence durably received with its files; a repeat is recognised, a repeat with other content refused (409); entries after a gap are kept but not acknowledged; missing files are named. Application stages a sighting until the calibration, the live airborne window (#92's gate from PX4's local position) and its capture pose are known, then records it depth pending; depth joins as an update; annotation states bind through #94's binder; vehicle refusals are recorded. One memory revision per round. `GET /api/v1/sync` shows each stream.
  - Shared identity (`observation_identity(run, candidate)`) for live sync and #92's ingest; `depth_updates.join_depth` used by both; the ingest joins depth to live sightings still pending.
  - Contract amendment: `UnresolvedReason.depth_pending`.
- **Dashboard**: the Sightings list refreshes every 5 s while its run is active (15 s otherwise), shows "Depth pending" and "Description pending", and one line per journal stream: acknowledged entry, waiting entries, vehicle buffer use and `buffer_full` refusals.
- **Evidence helper**: `experiments/memory/syn01.py run` (below).

## Decisions and acceptance

| Decision | Status | Evidence |
|---|---|---|
| 1. Journal in the executor; sequenced idempotent batches; contiguous durable acknowledgement; #92's ingest stays | **Done (controlled and real replay)** | `syn01-e2e-1`: 4,843 entries, sequences 1–4,843 contiguous, none sent twice |
| 2. 2 GB per UAV, visible `buffer_full`, unacknowledged evidence kept | **Done (controlled only)** | `test_a_full_buffer_…` (backend) and `test_a_full_buffer_refuses_…` (executor). The real run peaked at 7.6 MB |
| 3. One 60 s upload cut; vehicle keeps working; everything once, in order | **Done (real replay)** | *Link cut* below |
| 4. Recording-based end-to-end run with the real components; controlled tests | **Done, with a finding** | `syn01-e2e-1`; ORB-SLAM3 crashed (exit 139) 3 s after initializing, so no position resolved (*Findings*) |
| 5. Depth pending, joined later as a new estimate version | **Done (controlled and real)** | Real: all 66 sightings first `depth_pending`, all 66 depth joined after the flight from the bag |
| 6. Artifacts as #92, checksummed; received only with its files | **Done (controlled and real)** | `test_an_entry_is_acknowledged_only_once_its_files…`; real `verify`: 202 artifacts, 0 problems, 0 orphans |
| 7. Sightings list refreshes every 5 s during an active run, pending states | **Done (controlled)** | `App.test.tsx` (depth and description pending, the sync line). Not shown on the real run's store |
| 8. Shared IDs; a repeat is never a duplicate (tested) | **Done (controlled and real)** | Real: #92's ingest after sync: 66 already recorded, 0 added, 0 depth joined; binding 82 states already recorded, 0 appended; an ingest-only run of the same folders gives identical locations for all 66 |

| Acceptance criterion | Status |
|---|---|
| Observations synchronize before descriptions are ready; later updates join the correct record | **Met (controlled); real run only during the cut.** Controlled: every airborne sighting recorded on the first pass, depth and description pending, then joined to its own capture. Real: every sighting's frame fell inside the cut (takeoff came 25 s after replay start, when the cut began), so sightings reached the ground 2–14 s after reconnection, after 7 of their 9 completed descriptions; the depth and the descriptions still joined the right records. The unfinished `evl01-perim5-1` run (cut 35 s after the first frame) was meant to show live sync before descriptions. |
| Restart, repeated/reordered uploads and missing pose/artifact dependencies preserve consistent evidence | **Met (controlled)** |
| Acknowledgements and buffer limits preserve unacknowledged evidence; ground loss does not block local inference | **Met** (buffer controlled; ground loss real) |

## Controlled tests

`apps/backend/tests/test_observation_sync.py` (12 tests): the executor's own journal, follower and uploader against the real application through a cuttable link, on `memory_support` stage folders. First pass before depth and descriptions, later joins (superseding estimate kept); a link cut (sent once, in order; the buffer empties); executor and backend restarts; repeated and reordered batches, a changed repeat refused (409), another UAV refused (403); a file missing or corrupted; a sighting waiting for its estimator; a full buffer; ingest after live and live after ingest (all repeats, identical locations); immutability; no active run refused. `runtime/ros2_ws/src/argus_executor/test/test_observations.py` (5 tests, no ROS) and a launch test. These are controlled adapters, not model or simulator evidence.

## Recording-based end-to-end run `syn01-e2e-1`

At `2f394a0` (plus the harness change in this commit), under the heavy lock, nothing else heavy running. #100's accepted `evl01-perim8-1` (8 m perimeter, about 90 s) replayed at 1× in domain 89 by `run_adapter.sh replay` into ORB-SLAM3 and its adapter; `argus-detect live` (CUDA); `argus-vlm annotate` with `annotation-live-standin-v1` (SmolVLM-256M, `--gpu-duty 0.5`); the executor node with its journal, through a TCP relay to a scratch backend; after the replay, `argus-depth bag` on the archive's bag. Output: `data/runs/syn01-e2e-1/` (72 MB, outside Git).

```bash
flock ~/.local/share/argus-watch/heavy.lock .venv/bin/python experiments/memory/syn01.py run \
  --archive data/replay/evl01-perim8-1 --vlm-weights $SMOLVLM --out data/runs/syn01-e2e-1
```

**Link cut** (relay refusing every connection, started 25 s after the first detector frame):
- 65.8 s long (60 s plus the journal reads); 59 upload attempts failed, 0 succeeded;
- the vehicle kept detecting, describing and journaling: the journal went from 1,291 to 4,423 entries while acknowledgement stayed at 1,248; up to 3,160 unacknowledged entries and 7.6 MB buffered;
- after reconnection the ground caught up in 13.6 s; final acknowledgement 4,843 = last sequence; 0 entries sent twice; buffer back to 0 bytes;
- every stage exited 0 except ORB-SLAM3 (below).

**Received:** 4,843 entries (4,477 PX4 reference samples, 103 SLAM records, 1 alignment, 82 sightings, 82 depth records, 88 annotation states, bookkeeping), 4,805 applied, 38 excluded: 8 before takeoff, 8 after landing (#92's gate decided live), 22 depth records and descriptions of those regions. None refused.

**Sightings:** 66. First estimate `depth_pending` for all 66; latest: 37 `pose_not_yet_available`, 26 `depth_unavailable`, 3 `alignment_missing`; 137 estimates (pending, depth joined, and 5 re-estimated when the alignment version arrived). Annotations: 9 completed and 30 `queue_full` first sightings, 2 periodic skipped. Completed description time p50 19.4 s, max 40.5 s.

**Read-back and shared IDs:** `verify` consistent before and after #92's ingest (66 sightings, 137 estimates, 66 depth updates, 202 artifacts, 0 orphans; 15 received files of excluded regions counted, not orphans). #92's ingest of the same folders: 66 already recorded, 0 added; binding: 82 already recorded, 0 appended, 3 unbound (`no_sighting`); `list` identical before and after. A separate ingest-only run of the same folders: identical status, reason and position for all 66.

## Findings

- **ORB-SLAM3 crashed** (exit 139) at 58.75 s sim time, 3 s after initializing, with the detector and the VLM stand-in on the GPU beside it; the adapter reported tracking `unavailable` and the alignment `alignment_missing` (1 paired sample). So no sighting resolved in this run. This looks like #151 (ORB-SLAM3 input gaps); it is not caused by synchronization (the follower only reads files).
- The cut covered the whole airborne window of `evl01-perim8-1`; a later cut is needed to show sightings synchronizing before their descriptions with real data.

## Checks

At the final commit: `ruff format --check` and `ruff check` clean; `test_observation_sync.py`, `test_spatial_memory.py`, `test_annotation_binding.py` 47 passed; the executor tests (system Python with ROS) 50 passed; the dashboard type check and lint pass and the Sightings tests pass. The full backend suite passed before the last changes (462 passed, the OpenAPI document since regenerated). **The full `bash scripts/check` was not run at the final commit.**

## Remaining

1. `bash scripts/check` under the heavy lock.
2. A second end-to-end run (`evl01-perim5-1`, `--cut-after-s 35`) for resolved positions and live sync before descriptions, if ORB-SLAM3 survives (#151).
