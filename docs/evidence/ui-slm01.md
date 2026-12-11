# UI-SLM01 evidence: SLAM's tracking state and estimated path on the mission page

Issue: [#167](https://github.com/Pandannnnn/ARGUS/issues/167). The contract is the issue's "Settled requirements" section (owner, 2026-12-11). It builds on #165 (a mission's flight windows) and reads what #95's live sync received.

**Status: the controlled checks pass, and one real dashboard session over the recorded M2-QA01 run (`qa01-live-2`, ORB-SLAM3 with 8 map resets) passed.** A live flight with the page open is still to do; its steps are under [Live check](#live-check-machine-tab).

## What was built

- **Backend (`slam_view.py`, `GET /api/v1/missions/{id}/slam`):** one view per flight of the mission, newest first. A flight is an execution's window from #165 (`flight_windows.py`: its first executor event to its landing report, simulation clock). For that UAV and window:
  - the tracking state at the window's end (`initializing`, `tracking`, `degraded`, `lost`, `unavailable`), since when and the native reason; the current map session and every session current during the flight, aligned or not;
  - each reset in the window: time, new and previous session, native reason and the sightings it left unplaced (captured in its session until the next reset, unresolved as `session_reset`);
  - freshness: `live`, `stale` (flying and no SLAM record received for 10 s), `ended` or `no_data`, with the receipt time and age of the last SLAM record;
  - placement: the window's sightings, placed and unplaced, by unresolved reason, from the same latest estimates `GET /sightings` shows;
  - SLAM's path: each pose sample placed in the mission frame exactly as a sighting would be (the alignment version in effect when the pose became available, through the declared rebase links), in segments. A pose of a session the alignment does not cover, an initializing pose, a pose before any alignment and a gap of more than 3 s are **breaks**, never drawn. At most 600 points (0.5 m spacing, then every n-th).
  - Inputs: only the SLAM records and alignment versions received by live sync (`sync_entries`, applied ones) and the stored sighting estimates. It opens no file and writes nothing. Per stream, the parsed records are kept in process memory and only extended.
- **Dashboard:**
  - `SlamPanel` on `MissionPage`, once the mission has an execution, polled every 2 s while it flies (15 s otherwise). It shows the state, "SLAM data updated N s ago" or a stale alert, "no SLAM data", "flight ended", the map session ("Map session 9 of 9 … Not aligned: its positions stay unresolved"), one warning per reset with its time and unplaced sightings, the placement counts with reasons, and the path's breaks. Earlier flights of the mission are counted, not shown.
  - `RouteSketch` draws SLAM's aligned path as one dashed line per segment next to the planned route, so a break stays a gap; the caption and the image's label say so.

## How each requirement and acceptance criterion is met

| Contract point | As built | Check |
|---|---|---|
| Tracking state and map session, per mission's drone and flight window | `tracking`, `session`, `sessions` over #165's window | pytest `test_state_session_and_reset_warnings_follow_the_estimators_records`, `test_the_mission_route_shows_each_flight_newest_first`; Vitest; real session |
| A warning per reset with its time and unplaced sightings | `resets[].time_ns`, `unplaced_sightings`; one warning each | pytest (2 unplaced by the reset, the lost one before it not counted); Vitest; real session: 8 resets, 0 + 314 + 380 + 342 + 264 + 117 + 129 + 0 = 1546 = the `session_reset` count |
| "Updated N s ago", stale or "no SLAM data" | `freshness`, `updated_at`, `age_s` | pytest `test_freshness_shows_live_stale_ended_and_no_data`, `test_no_slam_data_at_all`; Vitest (stale alert, no data, ended) |
| Placement: placed versus unplaced, with reasons, matching the sightings API | one query of each sighting's latest estimate | pytest `test_placement_counts_match_the_sightings_api`; real session: 328 of 2371 placed, reasons equal to `GET /sightings?mission_id=` (`placement-check.json`, `same: true`) |
| SLAM's path next to the planned route: aligned mission-frame positions only; an unaligned new session is a break | `path.segments` / `path.breaks`; `RouteSketch` | pytest `test_the_path_is_aligned_mission_positions_with_breaks` (exact mission points through a 90° alignment and a rebase; initializing and unaligned-session breaks), `test_a_gap_in_poses_breaks_the_line_and_the_path_is_downsampled`; Vitest (one line per segment); real session |
| Online data only; no evaluator-only data (tested) | reads `sync_entries` and estimates only | pytest `test_the_view_reads_no_file_and_changes_nothing` (every file open refused during the call, cache cleared first), `test_the_slam_view_names_no_truth_or_simulator_source_and_no_decision`, and the existing `test_spatial_memory_code_reads_no_evaluation_or_simulator_truth` (globs every Spatial Memory module, now this one too) |
| Display only | GET route; no writes | pytest: no new, dirty or deleted rows, no run event, sync entry states unchanged |
| Updates during the flight | 2 s poll while an execution is open | Vitest: a new reset and state appear without a reload. Live flight: [Live check](#live-check-machine-tab) |

## Controlled checks

- `apps/backend/tests/test_slam_view.py`: a controlled estimator run (initializing, tracking, a pure rebase, a degraded stretch, a loss, a reset into an unaligned session) and five sightings go through the real executor journal and live sync (#95), then the view and route are read. 10 tests.
- `apps/dashboard/src/features/spatial-memory/SlamPanel.test.tsx`: the panel (state, session, resets, placement, breaks, stale, no data, ended, earlier flights), the route sketch's segments, and the mission page polling the SLAM view during a flight and not before one. Against the controlled fake API, not evidence of the real backend.

## Real dashboard session

Recorded 2026-12-11 on the owner's laptop (WSL2) with this branch:
- a copy of `data/runs/qa01-live-2/backend/argus.db` (M2-QA01's live run: one lawnmower mission over `flood-dev-a`, uav-1, ORB-SLAM3 stereo-inertial, 6788 SLAM records and 53 alignment versions received by live sync, 2371 sightings) and a copy of its principals store with a dashboard password, on a separate backend (port 8167);
- the Vite dev server on port 5267 pointed at it;
- `apps/dashboard/evidence/mission-slam-real.mjs` driving Chromium (Playwright) at 1440×1000 and 390×844 (mobile, touch).

Nothing was flown, approved or changed; the run's own folders are untouched.

Mission `9d0491e9`, flight window 149.5–512.4 s (execution `91a56138`, landed):
- **State at landing:** Initializing since t = 511.7 s (ORB-SLAM3 `RECENTLY_LOST -> NO_IMAGES_YET`), map session 9 of 9, started by a reset, not aligned. Flight ended, so no stale alert.
- **Resets:** 8 warnings, at 217.8, 217.9, 259.0, 308.7, 358.7, 408.5, 457.0 and 511.7 s, leaving 0, 314, 380, 342, 264, 117, 129 and 0 sightings unplaced. (The first two are ORB-SLAM3's `new_map` and `map_cleared` 36 ms apart; the last is at landing.)
- **Placement:** 328 of 2371 placed; unplaced: session reset 1546, depth unavailable 421, pose not yet available 56, tracking lost 20. The same counts as the mission's `GET /sightings`.
- **Path:** 960 of 5026 poses drawn, 172 points, one segment from 166 s (alignment frozen in the first session) to 215.7 s; it follows the planned lawnmower's first legs: the diagonal from the launch point to (−23, −23), the southern pass and the turn into the next pass. One break from 215.7 s to the end: a new map session with no alignment (4066 poses not drawn). Nothing of the eight later sessions is drawn.
- **Timing:** the first read after the backend started took 3.5 s (all 6788 records parsed once); later reads took 81 ms.

The screenshots (`desktop-slam.png`, `desktop-route.png`, the phone ones and full pages), `slam.json`, `placement-check.json`, the panels' text and `session.log` are in `data/slm01/real` (git-ignored).

Reproduce:

```bash
mkdir -p data/slm01
python3 -c "import sqlite3; s=sqlite3.connect('file:data/runs/qa01-live-2/backend/argus.db?mode=ro', uri=True); d=sqlite3.connect('data/slm01/argus.db'); s.backup(d)"
cp data/runs/qa01-live-2/backend/principals.json data/slm01/ && chmod 600 data/slm01/principals.json
ARGUS_PRINCIPALS_FILE=data/slm01/principals.json uv run --frozen argus-admin principals set-password \
  --name slm01 --principal-id 728c5b36-5889-47fe-a668-96fd5262eb6c
ARGUS_DATABASE_URL=sqlite:///$PWD/data/slm01/argus.db ARGUS_PRINCIPALS_FILE=$PWD/data/slm01/principals.json \
  ARGUS_DATA_DIR=$PWD/data/runs/qa01-live-2/backend/data \
  uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8167 &
(cd apps/dashboard && ARGUS_API_URL=http://127.0.0.1:8167 npx vite --port 5267 --strictPort) &
CONSOLE_URL=http://127.0.0.1:5267 USERNAME=slm01 PASSWORD=… MISSION_ID=9d0491e9-89ef-4796-a9d4-298db8ab34d7 \
  OUT=data/slm01/real PLAYWRIGHT_DIR=$HOME/folio node apps/dashboard/evidence/mission-slam-real.mjs
```

## Live check (machine tab)

Still open: watch the section update during a real flight. It needs the M2 stack with live sync (as in [M2-QA01](m2-qa01.md)); only one SITL stack runs at a time.

1. Start the configured M2 stack and a run as in M2-QA01's "How it was run" (ORB-SLAM3, live sync on), then dispatch a lawnmower mission.
2. Open the mission page. Within a few seconds of the first SLAM records: the SLAM section shows **Initializing**, then **Tracking**, "SLAM data updated N s ago" with N staying under 10, and map session 1 of 1, aligned once the alignment freezes. The dashed path appears on the route sketch after the alignment and follows the route.
3. On a reset (load makes ORB-SLAM3 reset often): a warning appears with its time; its unplaced count grows as sightings arrive; the session line says "Not aligned"; the path stops at the last aligned pose (a break), and nothing is drawn for the new session.
4. Stale check: pause the SLAM adapter for 15 s by its PID (`kill -STOP <pid>`, then `kill -CONT <pid>`; find the PID with `ps`, never a pattern kill). The section shows the stale alert with the age, and recovers when records arrive again. (`<run>/slam/stop` ends the adapter for good; do not use it here.)
5. After landing: "Flight ended at t = …", no stale alert. Compare the placement line with the mission's sightings (`GET /api/v1/sightings?mission_id=<id>`), and take desktop screenshots of the section and the sketch.
6. Record the mission and execution IDs, the reset count and times, and the placement numbers. Delete the bags and `.ulg` files once the numbers are taken.

## Limitations

- The path is the estimator's pose samples as delivered; later historical corrections are not redrawn (#102/#106). Merges reconnecting a reset session are not applied, like the projection: such a session stays a break.
- The first read after a backend restart parses the UAV's whole SLAM stream (3.5 s for this run); later reads only add new records.
- The page shows the newest flight of a mission; earlier flights are counted only.
