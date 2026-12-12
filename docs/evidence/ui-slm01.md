# UI-SLM01 evidence: SLAM's tracking state and estimated path on the mission page

Issue: [#167](https://github.com/Pandannnnn/ARGUS/issues/167). The contract is the issue's "Settled requirements" section (owner, 2026-12-11). It builds on #165 (a mission's flight windows) and reads what #95's live sync received.

**Status: every acceptance criterion is met.**
- The controlled checks pass.
- One real dashboard session over the recorded M2-QA01 run (`qa01-live-2`, ORB-SLAM3 with 8 map resets) passed.
- The combined live run `combo-live-1` (2026-12-11) is this issue's live evidence, by the [owner decision, 2026-12-12](https://github.com/Pandannnnn/ARGUS/issues/167#issuecomment-7645468304). With the mission page open, it showed:
  - Tracking, an aligned session and the path;
  - 10 reset warnings with their unplaced counts;
  - a real stale alert during a simulator stall;
  - "Flight ended";
  - placement equal to the sightings API (`same: true`).

  The run's PX4 failsafe, its four failed #91 pass marks and its other run problems are limits of the 8 GB reference laptop (*Limitations*), as in #101. It is not re-flown.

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
| Updates during the flight | 2 s poll while an execution is open | Vitest: a new reset and state appear without a reload. Live: `combo-live-1` (in flight: Tracking, an aligned session, the path, a real stale alert; after landing: "Flight ended") |
| AC: backend and component tests with controlled SLAM records (tracking, a reset, a degraded stretch), and one live run with screenshots | **Met** | `test_slam_view.py`, `SlamPanel.test.tsx`; live run `combo-live-1` with screenshots in flight, after landing and after the catch-up, accepted by the [owner decision, 2026-12-12](https://github.com/Pandannnnn/ARGUS/issues/167#issuecomment-7645468304) |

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

These are the steps `combo-live-1` followed (*Live run `combo-live-1`*). One combined live run, `combo-live-1`, is the live evidence for both #162 (M2-VLM03 acceptance 4: the in-flight filter and the after-landing catch-up) and this issue (the live mission page). It is #101's script with #162's v2 stand-in settings. Prerequisites are those of [M2-VLM03's live steps](m2-vlm03.md#live-steps) and [M2-QA01's live steps](m2-qa01.md) 1: the builds, scene and Fuel cache, the model extra, the dashboard's modules, the OpenClaw gateway in another terminal, Playwright in `$HOME/folio`, about 8 GB free on `/mnt/c`, and the whole laptop. Only one SITL stack runs at a time. Run it from a checkout that holds #162, #165 and #167: this branch, or `main` once they are merged.

**Terminal 1: the run.** It holds the exclusive heavy lock for the whole run.

```bash
cd /home/pandan/ARGUS-worktrees/167-mission-slam   # or the main checkout after the merges
QA01_VLM_SETTINGS=config/vlm/annotation-live-standin-v2.json QA01_CATCH_UP_S=1800 \
QA01_APPROVE_CHECKED_ROUTE=1 \
  flock /home/pandan/.local/share/argus-watch/heavy.lock bash experiments/memory/qa01_flight.sh combo-live-1
```

The script's backend is on port 8000 and its dashboard on 5173. They stay up through landing and the catch-up wait (up to 1800 s), and stop at the script's end.

**Terminal 2: a sign-in for watching.** The script's own operator password is not printed. Once terminal 1 prints `configured run … started from the dashboard`, add a second operator to the run's principals store. The backend reads the store on every sign-in, so no restart is needed:

```bash
E=data/runs/combo-live-1
export ARGUS_PRINCIPALS_FILE=$PWD/$E/backend/principals.json
ID=$(uv run --frozen argus-admin principals add --kind operator | awk '/^principal_id:/{print $2}')
uv run --frozen argus-admin principals set-password --name watch --principal-id "$ID"   # choose a password
```

**Browser: the mission page.** Once terminal 1 prints `report emitted; waiting for OpenClaw's proposal` and the proposal appears, open http://127.0.0.1:5173 and sign in as `watch`. Open the proposal's mission page; its ID is in `$E/review/proposal.json` under `mission.mission_id`. Keep the page open through the flight. The script approves and dispatches by itself; do not click anything.

**#167 checks, during the flight:**
1. After dispatch, the SLAM section appears. Within a few seconds of the first SLAM records it shows **Initializing**, then **Tracking**, with "SLAM data updated N s ago" and N staying under 10. Map session 1 of 1 becomes aligned once the alignment freezes, about 10 s after initialization. The dashed path then appears on the route sketch and follows the route.
2. At each reset (on this laptop ORB-SLAM3 resets about every 50 s): a warning appears with its time; its unplaced count grows as sightings arrive; the session line says "Not aligned"; the path stops at the last aligned pose, and nothing is drawn for the new session.
3. Screenshots in flight, read-only, as often as useful (for example after the first reset):
   ```bash
   MID=$(python3 -c "import json;print(json.load(open('$E/review/proposal.json'))['mission']['mission_id'])")
   CONSOLE_URL=http://127.0.0.1:5173 USERNAME=watch PASSWORD=… MISSION_ID=$MID \
     OUT=$E/slm01/in-flight-1 PLAYWRIGHT_DIR=$HOME/folio node apps/dashboard/evidence/mission-slam-real.mjs
   ```
4. Optional stale check, which may perturb ORB-SLAM3 timing, so do it at most once and late in the flight: pause the ORB-SLAM3 adapter for 15 s by its PID (`ps -o pid,args -u $USER`, then `kill -STOP <pid>`, wait, then `kill -CONT <pid>`; never a pattern kill). The section shows the stale alert with the age, and clears when records arrive again. Do not touch `$E/slam/stop`: it ends the adapter for good. The stale state is also covered by the controlled tests.

**After landing, while terminal 1 waits for the catch-up:**
5. The section says "Flight ended at t = …" and shows no stale alert. Take the post-landing screenshots (step 3 with `OUT=$E/slm01/after-landing`). `placement-check.json` must say `same: true`: the placement line equals the mission's `GET /api/v1/sightings?mission_id=`.
6. In the same page's Sightings list (#165, #162): in-flight descriptions show "Described"; the catch-up adds "Description pending after landing", then "Described after landing".

**#162 checks (M2-VLM03 acceptance 4), from the same run:**
7. In flight, `$E/vlm/deferred.jsonl` grows with every first sighting below 0.3 (check its `confidence` and `threshold` fields), and `uv run --frozen argus-vlm annotations --run $E/vlm` shows `deferred_in_flight` and the in-flight states. No in-flight request has a detector confidence below 0.3.
8. At landing, `$E/vlm.log` shows `flight ended: PX4 landed and disarmed …` and `after landing: N first sighting(s) …`, then `after landing: done` within 1800 s. Otherwise the rest end `skipped: run_ended`, which is the bound.
9. The after-landing requests in `$E/vlm/annotations.jsonl` (`request.kind == "after_landing"`) are in descending detector confidence. Their candidates are exactly the deferred ones plus the in-flight ones without a completed description (`queue_full`, `stale`, …). The in-flight lines are a prefix of the file.
10. The script's last lines print the requests by kind and state, the reasons, `deferred in flight` and the after-landing summary: these are the counts per state for the acceptance.

**Record** in this file and in M2-VLM03, as one run `combo-live-1`:
- the commit;
- the mission and execution IDs;
- the reset count with times and unplaced counts;
- the placement numbers and `same`;
- the path's drawn and total poses;
- the screenshots;
- #162's counts per kind and state, the deferred count with its confidence range, the order check and whether the catch-up finished within the bound.

Then delete the recording's bag and `.ulg` files (`data/replay/combo-live-1`) once the numbers are taken.

## Live run `combo-live-1` (2026-12-11): this issue's live evidence (owner decision)

Machine tab, at `bdb870f` (#167 with #165 and #162; clean tree). The flight is the combined live evidence for #162 (M2-VLM03 acceptance 4) and #167. It ran the steps of *Live check (machine tab)* in `ui-slm01.md`.
- The command was `QA01_VLM_SETTINGS=config/vlm/annotation-live-standin-v2.json QA01_CATCH_UP_S=1800 QA01_APPROVE_CHECKED_ROUTE=1 flock … qa01_flight.sh combo-live-1`, under the heavy lock, outside the loopback namespace, with the shared OpenClaw gateway.
- **Setup:**
  - the executor was built in the worktree;
  - `flood-dev-a` was generated with the Harmonic render plugin;
  - the pinned Fuel models were copied from the main checkout's `data/fuel`;
  - the #151 ORB-SLAM3 builds are the script's defaults, and the adapter install equals this branch.
- **Mission page:** a second operator, `watch`, kept it open. `mission-slam-real.mjs` took read-only screenshots at three points: in flight (75 s after dispatch), after landing, and after the catch-up was stopped. They are in `data/runs/combo-live-1/slm01/{in-flight-1,after-landing,after-catch-up}/`, desktop and phone. A second in-flight set failed: the backend answered HTTP 500, "database is locked" (see *Findings*).
- **AFK decisions (logged):**
  - the route was approved for the owner;
  - the optional stale check (`kill -STOP`) was skipped;
  - the owner's wrap-up stopped the after-landing catch-up at about 20 min;
  - no re-fly (owner instruction).

**The flight failed with a PX4 failsafe.**
- Configured run `6d1350e1` was started from the dashboard. OpenClaw proposed mission `5dab0196` (`flood-dev-a`, `lawnmower/1`, 26 waypoints, all 12 m), with the route check `as expected`. It was approved at revision 1 (hash `sha256:bf9bfb86…`) and dispatched at 14:52:30 UTC.
- At about 14:56:35 PX4 left offboard: **`offboard_control_signal_lost`**, nav_state 5 (AUTO_RTL). The executor reported `failed: PX4 left offboard (nav_state 5); PX4 failsafe landed it`. The vehicle landed and disarmed at (−0.10, 0.09) m at 14:57:08, about 4.5 min into the roughly 7 min route.
- **Recording verdict: failed.**
  - (a) the PX4 failsafe;
  - (b) a **21.7 s IMU arrival gap**, a simulator stall;
  - (b) mean real-time factor 0.696, under 0.9.
- **#91's pass marks: all four FAIL.**
  - failsafe;
  - mean RTF 0.839 over the armed span;
  - ORB-SLAM3 delay growth 135 ms, with 801 of 7,580 frames dropped;
  - swap growth 1,618 MB (min MemAvailable 1,191 MB). ORB-SLAM3 and the adapter exited 0.
- The journal synchronized: 24,085 entries, acknowledged through 24,085. Read-back: `observations verify` exit 0.

**#167 checks (the mission page):**

| # | Check | Result |
|---|---|---|
| 1 | Initializing → Tracking; "updated N s ago"; session aligned; dashed path | In flight (`in-flight-1`): **Tracking** since t = 178.3 s, map session 2 of 2 **aligned to the mission frame**, the path drawn (562 of 562 poses, 1 segment). "Updated 1 s ago" at capture. |
| 2 | Resets: warning with time, unplaced count, "Not aligned", path stops | **10 map resets**, each a warning with its time and unplaced count: t = 176.9 (0), 220.7 (352), 270.9 (221), 296.4 (0), 296.4 (26), 307.9 (0), 308.7 (18), 313.6 (0), 313.7 (28), 326.0 s (0). The final session 11 of 11 was "Not aligned: its positions stay unresolved". The path stops at the aligned session: **814 of 2,263 SLAM poses drawn**, broken at `unaligned_session`. |
| 3 | Screenshots in flight | `in-flight-1` (desktop and phone); a second set failed on the backend's 500 |
| 4 | Stale alert | Not induced (skipped by decision). But `in-flight-1` shows a **real stale alert**: "No new SLAM data for 20 s: the SLAM adapter or the link may be silent. Last record at t = 207.4 s", during the run's 21.7 s simulator stall. |
| 5 | "Flight ended at t = …", no stale alert; placement equals `GET /sightings?mission_id=` | "**Flight ended at t = 331.7 s**; final SLAM state at landing", no stale alert. `placement-check.json` is **`same: true`** at all three captures: 239/0 placed in flight, 1,182/0 after landing (`depth_pending`), and after the catch-up **1,182 sightings, 260 placed, 922 unplaced** (session reset 681, depth unavailable 204, pose not yet available 36, tracking lost 1). |
| 6 | Sightings list: in flight "Described"; catch-up "Description pending after landing" then "Described after landing" | The after-catch-up page shows the descriptions made after landing beside the in-flight ones (screenshots `after-catch-up/*-page.png`). |

**#162 checks (M2-VLM03 acceptance 4):**

| # | Check | Result |
|---|---|---|
| 7 | Deferred below 0.3; no in-flight request below 0.3 | **73 first sightings deferred**, detector confidence 0.102–0.299 (`in_flight_min_confidence` 0.3). **0 of 332** in-flight first-sighting requests were below 0.3 (lowest 0.301). |
| 8 | "flight ended …", "after landing: N …", then "done" within 1800 s | `flight ended: PX4 landed and disarmed …`; `after landing: 225 first sighting(s) without an in-flight description, highest detector confidence first`. The catch-up **did not finish**: the owner's wrap-up stopped it at about 20 min, before the 1800 s bound. 101 were completed, and **124 ended unstarted as `skipped: run_ended`**, the bound's state (`after_landing.done: false`, `planned` 225, `requested` 101). |
| 9 | After-landing requests in descending confidence; exactly the deferred ones plus the in-flight ones without a description; the in-flight lines are a prefix | **Descending: yes** (0.921 → 0.102). **All 73 deferred** are among the 225. The rest are in-flight first sightings without a completed description (`queue_full`, `stale`, the timeout). **The in-flight lines are a prefix: yes.** |
| 10 | Counts per kind and state | first sighting: 14 completed, 1 failed (`timeout`), 151 skipped; periodic: 6 skipped; after landing: **101 completed, 124 skipped**. Reasons over all kinds: `queue_full` 150, `stale` 7, `run_ended` 124, `failed: timeout` 1. |

**Sightings:** 1,182, of which 260 resolved. Unresolved: `session_reset` 681, `depth_unavailable` 204, `pose_not_yet_available` 36, `tracking_lost` 1.

**Findings:**
- **The flight was not completed.** The PX4 offboard-loss failsafe and the 21.7 s simulator stall came under the heaviest load yet: live sync, detector, ORB-SLAM3, the stand-in VLM in flight, then the after-landing catch-up beside depth. This is the same pattern as `m2run01-live-1` and M2-QA01, so the reference laptop is at its edge. By the [owner decision, 2026-12-12](https://github.com/Pandannnnn/ARGUS/issues/167#issuecomment-7645468304), `combo-live-1` counts as this issue's live evidence, with these problems recorded as the laptop's limits; it is not re-flown.
- **SQLite contention under live sync.** The backend log has 66 `database is locked` errors and 9 HTTP 500 responses during the flight:
  - fleet and mission reads;
  - one `GET /sightings?mission_id=`;
  - one executor `POST /sync`, which the journal retried. The final sync acknowledged every entry.

  The report poller also failed to take the write lock once. The second in-flight screenshot set failed on one of these 500s.

**Kept:** `data/runs/combo-live-1/` (427 MB, with the screenshots) and the recording `data/replay/combo-live-1/` (374 MB). Its bag can be deleted once #162's and this issue's PRs no longer need it.

## Limitations

**Limits of the 8 GB reference laptop seen in `combo-live-1`.** These are recorded as limits, not as failures of this issue, as #101 recorded its own ([owner decision, 2026-12-12](https://github.com/Pandannnnn/ARGUS/issues/167#issuecomment-7645468304)):
- **PX4 failsafe:** `offboard_control_signal_lost` (AUTO_RTL) about 4.5 min into the roughly 7 min route. The vehicle landed and disarmed by itself, and the execution ended `failed`.
- **All four #91 pass marks failed:**
  - the failsafe;
  - mean real-time factor 0.839 over the armed span;
  - ORB-SLAM3 delay growth of 135 ms, with 801 of 7,580 frames dropped;
  - swap growth of 1,618 MB.
- **The recording's verdict failed:** a 21.7 s IMU arrival gap (a simulator stall), and a mean real-time factor of 0.696.
- **ORB-SLAM3 reset its map 10 times in about 2.5 min of tracking.** Only 814 of 2,263 poses were in the aligned session, and 681 of 1,182 sightings stayed unresolved as `session_reset`.
- **SQLite contention under live sync:** 66 `database is locked` errors and 9 HTTP 500 responses during the flight. The affected requests were fleet and mission reads, one `GET /sightings?mission_id=` and one executor sync, which was retried. One in-flight screenshot set failed on one of these responses. The SLAM view itself only reads: its request opens no write transaction.
- **#162 (VLM catch-up):** the after-landing catch-up did not finish. Of 225 owed descriptions, the owner's wrap-up stopped it at 101, and 124 ended unstarted as `skipped: run_ended`.

**Limits of the view:**

- The path is the estimator's pose samples as delivered; later historical corrections are not redrawn (#102/#106). Merges reconnecting a reset session are not applied, like the projection: such a session stays a break.
- The first read after a backend restart parses the UAV's whole SLAM stream (3.5 s for this run); later reads only add new records.
- The page shows the newest flight of a mission; earlier flights are counted only.
