# M2-SYN01 evidence: persist and synchronize single-UAV semantic observations

**Status (2026-12-11): implemented and replayed (PR #157).** Built; controlled tests pass; `bash scripts/check` passes; two recording-based end-to-end runs, each with one 60 s upload cut:
- `syn01-e2e-2` (`evl01-perim5-1`), the main run: **25 of 50 sightings resolved**, the cut 35 s after the first detector frame, everything uploaded once and in order after reconnection, and the after-flight ingest found only repeats. ORB-SLAM3 node from #151 (PR #155, merged to `main` 10 minutes before the run; the run used the build of that same code, see below).
- `syn01-e2e-1` (`evl01-perim8-1`), the first run: the sync chain held through the cut, but ORB-SLAM3 crashed (exit 139, the input-gap crash fixed by #151 (ORB-SLAM3 input gaps)), so no position resolved.

**AFK decision (2026-12-11, logged by the coordinator in `~/.local/share/argus-watch/afk-decisions.md`):** use #151's fixed ORB-SLAM3 node for the second run so positions resolve. PR #155 had merged by then, so the branch merged `origin/main` (`9de4f3f`) and ran `main`'s ORB-SLAM3 code. The shared default build (`~/argus-deps/orbslam3/node_ws`, `argus_install`, from 2026-12-06) predates the fix, so the run used `node_ws_151` and `argus_install_151`, built by #151 at `2754368`; the SLAM code is identical between `2754368` and `main`'s merge `9de4f3f` (`git diff 2754368 9de4f3f -- experiments/slam runtime/ros2_ws/src/argus_slam` is empty).

Issue: [#95](https://github.com/Pandannnnn/ARGUS/issues/95). Contract: [the owner-approved grill outcome](https://github.com/Pandannnnn/ARGUS/issues/95#issuecomment-7591334901). Branch `codex/95-observation-sync` from `main` `0610761`, with `main` `f848f62` (#98) and then `9de4f3f` (#151) merged in.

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
| 1. Journal in the executor; sequenced idempotent batches; contiguous durable acknowledgement; #92's ingest stays | **Done (controlled and real replay)** | `syn01-e2e-2`: 5,894 entries, sequences 1–5,894 contiguous, none sent twice (`-1`: 4,843) |
| 2. 2 GB per UAV, visible `buffer_full`, unacknowledged evidence kept | **Done (controlled only)** | `test_a_full_buffer_…` (backend) and `test_a_full_buffer_refuses_…` (executor). The real runs peaked at 18.2 MB and 7.6 MB |
| 3. One 60 s upload cut; vehicle keeps working; everything once, in order | **Done (real replay)** | *Link cut* below |
| 4. Recording-based end-to-end run with the real components; controlled tests | **Done** | `syn01-e2e-2`: every stage exited 0, 25 of 50 resolved. `syn01-e2e-1`: ORB-SLAM3 crashed (#151), none resolved |
| 5. Depth pending, joined later as a new estimate version | **Done (controlled and real)** | `syn01-e2e-2`: all 50 sightings first `depth_pending`; all 50 depths joined after the flight from the bag, 25 resolving the position as a new version (`-1`: 66 of 66 joined) |
| 6. Artifacts as #92, checksummed; received only with its files | **Done (controlled and real)** | `test_an_entry_is_acknowledged_only_once_its_files…`; `verify` of `syn01-e2e-2`: 172 artifacts, 0 problems, 0 orphans (`-1`: 202) |
| 7. Sightings list refreshes every 5 s during an active run, pending states | **Done (controlled)** | `App.test.tsx` (depth and description pending, the sync line). Not shown on the real run's store |
| 8. Shared IDs; a repeat is never a duplicate (tested) | **Done (controlled and real)** | `syn01-e2e-2`: #92's ingest after sync: 50 already recorded, 0 added, 0 depth joined; binding 70 states already recorded, 0 appended; an ingest-only run of the same folders gives identical status, reason and position for all 50 (`-1`: 66 of 66) |

| Acceptance criterion | Status |
|---|---|
| Observations synchronize before descriptions are ready; later updates join the correct record | **Met (controlled); real: synchronization well ahead of description time, and late updates on the right records.** Controlled: every airborne sighting recorded on the first pass with depth and description pending, then joined to its own capture. `syn01-e2e-2`: the 7 sightings whose frames were written outside the cut reached the ground 0.4–5.3 s after the detector wrote them (p50 1.2 s), while completed descriptions took 15.4 s p50 (max 36.9 s) from their request; none of those 7 happened to get a completed description (the queue skipped them, `queue_full`), so no single real sighting shows both. All 50 depths and all 7 completed descriptions joined their own sightings and captures. |
| Restart, repeated/reordered uploads and missing pose/artifact dependencies preserve consistent evidence | **Met (controlled)** |
| Acknowledgements and buffer limits preserve unacknowledged evidence; ground loss does not block local inference | **Met** (buffer controlled; ground loss real in both runs) |

## Controlled tests

`apps/backend/tests/test_observation_sync.py` (12 tests): the executor's own journal, follower and uploader against the real application through a cuttable link, on `memory_support` stage folders. First pass before depth and descriptions, later joins (superseding estimate kept); a link cut (sent once, in order; the buffer empties); executor and backend restarts; repeated and reordered batches, a changed repeat refused (409), another UAV refused (403); a file missing or corrupted; a sighting waiting for its estimator; a full buffer; ingest after live and live after ingest (all repeats, identical locations); immutability; no active run refused. `runtime/ros2_ws/src/argus_executor/test/test_observations.py` (5 tests, no ROS) and a launch test. These are controlled adapters, not model or simulator evidence.

## Recording-based end-to-end run `syn01-e2e-2` (main run)

At `a5fe769` (the readback summary rebuilt at the final commit with `syn01.py report`; its first readback stopped on a variable-name bug in the report code after #92's ingest had already run, so that ingest ran twice, both times finding only repeats). Under the heavy lock, after `bash scripts/check`, with nothing else heavy running. #100's accepted `evl01-perim5-1` (5 m perimeter, 85 s) replayed at 1× in domain 89 by `run_adapter.sh replay` into ORB-SLAM3 (#151's node, above) and its adapter; `argus-detect live` (CUDA); `argus-vlm annotate` with `annotation-live-standin-v1` (SmolVLM-256M, `--gpu-duty 0.5`); the executor node with its journal, through a TCP relay to a scratch backend; after the replay, `argus-depth bag` on the archive's bag. Output: `data/runs/syn01-e2e-2/` (120 MB, outside Git).

```bash
N=~/argus-deps/orbslam3/node_ws_151/install/argus_orbslam3_probe/lib/argus_orbslam3_probe/history_probe
flock ~/.local/share/argus-watch/heavy.lock .venv/bin/python experiments/memory/syn01.py run \
  --archive data/replay/evl01-perim5-1 --vlm-weights $SMOLVLM --out data/runs/syn01-e2e-2 \
  --cut-after-s 35 --orb-node $N --slam-install ~/argus-deps/orbslam3/argus_install_151
.venv/bin/python experiments/memory/syn01.py report --out data/runs/syn01-e2e-2
```

**Link cut** (relay refusing every connection, from 35 s after the first detector frame, about 11 s after takeoff):
- 65.8 s long (60 s plus the journal reads); 58 upload attempts failed, 0 succeeded;
- the vehicle kept detecting, describing, tracking and journaling: the journal grew from 2,043 to 5,811 entries while acknowledgement stayed at 1,982; up to 3,829 unacknowledged entries and 18.2 MB buffered;
- after reconnection the ground caught up in 5.3 s; final acknowledgement 5,894 = last sequence; 0 entries sent twice; 108 successful uploads in all; buffer back to 0 bytes;
- every stage exited 0: ORB-SLAM3 and its adapter (`run-end.json`: result 0, ORB-SLAM3 exit 0), the detector, the worker and depth.

**Received:** 5,894 entries: 4,257 PX4 reference samples, 1,415 SLAM records, 18 alignment versions, 60 sightings, 60 depth records, 74 annotation states and bookkeeping. 5,870 applied; 24 excluded: 10 regions before takeoff (#92's gate decided live) and 14 depth records and descriptions of those regions. None refused, no vehicle refusals.

**Sightings:** 50. First estimate `depth_pending` for all 50; after the depth joined, **25 resolved** and 25 `depth_unavailable`; 119 estimates in all (pending, depth joined, and re-estimates when the first alignment version arrived). Synchronization lag from the detector writing the frame to the ground recording the sighting: outside the cut p50 1.2 s, range 0.4–5.3 s (7 sightings; the 5.3 s one waited for its capture pose); 4 frames written in the second before the cut were recorded after reconnection (66–67 s); during the cut p50 49.0 s, max 66.0 s (39). Annotations: 7 completed and 26 skipped first sightings (25 `queue_full`, 1 `stale`), 2 periodic `queue_full`; completed request time p50 15.4 s, max 36.9 s.

**Read-back and shared IDs:** `verify` consistent before and after #92's ingest (50 sightings, 119 estimates, 50 depth updates, 172 artifacts, 0 orphans; 10 received files of excluded regions counted, not orphans). #92's ingest of the same folders: 50 already recorded, 0 added, 0 depth joined, 10 excluded before takeoff; binding: 70 states already recorded, 0 appended, 2 unbound (`no_sighting`, the pad); `list` identical before and after. An ingest-only run of the same folders in the same store: identical status, reason and position for all 50.

## Recording-based end-to-end run `syn01-e2e-1` (first run)

At `2f394a0` (the report additions came later), under the heavy lock, nothing else heavy running. #100's accepted `evl01-perim8-1` (8 m perimeter, about 90 s) replayed at 1× in domain 89 by `run_adapter.sh replay` into ORB-SLAM3 and its adapter; `argus-detect live` (CUDA); `argus-vlm annotate` with `annotation-live-standin-v1` (SmolVLM-256M, `--gpu-duty 0.5`); the executor node with its journal, through a TCP relay to a scratch backend; after the replay, `argus-depth bag` on the archive's bag. Output: `data/runs/syn01-e2e-1/` (72 MB, outside Git).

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

- **`syn01-e2e-1`: ORB-SLAM3 crashed** (exit 139) at 58.75 s sim time, 3 s after initializing, with the detector and the VLM stand-in on the GPU beside it; the adapter reported tracking `unavailable` and the alignment `alignment_missing` (1 paired sample), so no sighting resolved. That run used the shared pre-#151 build; it is the input-gap crash #151 (ORB-SLAM3 input gaps, PR #155) fixed, and `syn01-e2e-2` with the fixed node ran to the end. Synchronization did not cause it: the journal only reads files.
- In `syn01-e2e-1` the cut started at takeoff and covered the whole airborne window, so every sighting was recorded after reconnection (2–14 s after it, after 7 of the 9 completed descriptions). `syn01-e2e-2` moved the cut 10 s later.
- The stand-in's queue skips most first sightings (`queue_full`, #94's bound), so few sightings get a completed description at all; in `syn01-e2e-2` none of the 7 synchronized outside the cut did.

## Checks

`bash scripts/check` at `a5fe769` (with `main` `9de4f3f` merged), under the heavy lock: Ruff format and lint clean; pytest **1,199 passed**; plan and decision checks pass; dashboard API types match `openapi.json`; lint, type check, 43 tests and build pass. The executor tests (system Python with ROS 2 Jazzy and `px4_msgs`, as the CI `ros` job): 50 passed. Later commits change only this file and `experiments/memory/syn01.py` (Ruff clean).

