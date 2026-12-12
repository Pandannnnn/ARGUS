# UI-SGT01 evidence: each mission's sightings on its mission page

Issue: [#165](https://github.com/Pandannnnn/ARGUS/issues/165). The contract is the issue's "Settled requirements", approved by the owner in session on 2026-12-11. This branch is stacked on #163 (Modify pattern picker, merged as PR #166) and #162 (VLM after-landing label), whose sighting cards it moves.

**Status: controlled checks pass, and the real dashboard session passed** (machine tab, 2026-12-11, *Real results* below).

## What was built

- **Backend: a mission filter on the sightings API.** `GET /api/v1/sightings?mission_id=<id>` lists the sightings the mission's drone captured during its flight. The view is the same as the run's list, newest first. No storage or ingest change.
  - `features/missions/flight_windows.py` derives each execution's **flight window** from its executor events, on the simulation clock that `capture_time_ns` also uses:
    - it opens at the first event (`received`: the executor journaled the dispatched command);
    - it closes at the terminal event (`completed`, `failed` or `aborted`), which the executor reports only once the vehicle is landed and disarmed.
  - A sighting belongs to the mission when its UAV is the execution's UAV and its capture time is inside the window (both ends included). A mission dispatched several times (a failed flight, then another) has several windows.
  - **No terminal event:**
    - while the execution is open (flying), the window has no end, so the list grows during the flight;
    - when the backend closed it without a landing report (operator reconciliation, expiry after receipt), the window ends just before that UAV's next execution opens. Otherwise it has no end.
  - An execution no executor acknowledged has no window. A mission never flown lists none.
  - The run defaults to the mission's run. `run_id` of another run gives `[]`, and an unknown mission gives 404 `not_found`. Operators only (`run:manage`), as before.
  - Spatial Memory (`spatial_memory/api.py`, `queries.sighting_views(keep=…)`) applies the windows. Missions owns them; nothing about the match is stored.
  - `GET /sightings` without `mission_id` is unchanged: every sighting of the run, including those outside every window.
- **Dashboard.**
  - **Mission page** (`MissionPage`): a **Sightings (N)** section after the route and limits.
    - The cards are #94's and #162's: picture (crop, else frame), time, UAV and detector confidence, position or why it is unresolved (or "Depth pending"), and the description with its state ("after landing" for the catch-up) and the "development model, not admitted" label.
    - Above them is the live sync line of each of the mission's UAVs only.
    - It shows the newest 12 and a count of older ones, as the home panel did.
    - It refreshes every 5 s while the mission flies or its run is active (the home panel's rate), else every 15 s.
  - **Home page:** the Sightings panel is gone. One line replaces it (`SightingsSummary`): "N sightings in this run · each mission's page lists what its drone saw", with a link to **Flying now: <objective>** during a flight, else **Latest mission: <objective>** (the newest dispatched or completed mission of the run). It reads the count every 15 s and loads no pictures.
- Docs: `apps/dashboard/src/features/spatial-memory/README.md`, `apps/dashboard/src/features/missions/README.md`, `apps/backend/.../missions/README.md`, `.../spatial_memory/README.md`, `docs/development.md`, and the README: an "Added in M2" row for #165, the #95 row (the Sightings list is on each mission page) and the planned M2 follow-ups. The OpenAPI document and dashboard types are regenerated (the new query parameter).

## Requirements and acceptance criteria

| Requirement / criterion | As built | Check |
|---|---|---|
| 1. The mission page shows the sightings from its own drone, captured from dispatch to landing (execution events), matched by UAV and capture time | `?mission_id=` and `flight_windows.py` | pytest `test_each_mission_lists_only_what_its_drone_saw_between_dispatch_and_landing`, `test_a_window_matches_its_uav_and_includes_dispatch_and_landing` |
| With several missions in a run, each page shows only its own | Each mission's windows only | pytest: two missions on uav-1 (9.5–12.5 s and 13.5–15.5 s) list `[10, 11, 12, 12]` and `[14, 15]`. Vitest: "shows only this mission's sightings…" |
| A sighting outside every window still appears in the run's API and the summary count | The run's list is unchanged | pytest: 13 s and 16 s are in no mission and in the run's 8. Vitest: the home count includes one outside every window |
| Cards as on today's home panel, with the not-admitted label | The same `Sighting` card component | Vitest: "lists the mission's sightings read-only on its page…", "labels descriptions made after landing…", "shows live-synchronized sightings…" (now on the mission page) |
| The sync line for that UAV | `/sync` filtered to the mission's UAVs | Vitest: uav-1's line shown, uav-2's not |
| The list updates during the flight | An open execution's window has no end; polling every 5 s | pytest: a third mission in flight lists the 16 s sighting. Vitest: "refreshes the mission's sightings every 5 s during the flight" |
| 2. The home panel moves; the home keeps a summary line with a link to the active or latest mission | `SightingsSummary` | Vitest: "keeps only a sightings count and a link to the latest mission…" (no Sightings region, no picture request, the link opens the mission page), "links the home summary to the flying mission…" |
| A flight closed without a landing report | Its window ends where that UAV's next one starts | pytest `test_a_flight_closed_without_a_landing_report_ends_where_the_next_one_starts` |
| A mission never flown; other runs and unknown missions; the agent | `[]`; `[]`; 404; 403 | pytest `test_a_mission_never_flown_has_none_and_other_runs_or_missions_are_refused`. Vitest: "says a mission that was never dispatched has not flown yet" |
| One real session against a run with sightings (screenshots) | **Met**: *Real results* | Machine tab |

## Controlled checks

- **Backend:** `apps/backend/tests/test_mission_sightings.py`, 4 tests. HTTP calls stand in for the executor, as in `test_dispatch.py`. The sightings are `test_spatial_memory.py`'s controlled flight: uav-1 captures at 10, 11, 12, 12, 13, 14, 15 and 16 s.
- **Dashboard (Vitest, controlled API):** `apps/dashboard/src/app/App.test.tsx`. The three sightings tests now open the mission page, and five tests are new. `src/test/fakeApi.ts` answers `?mission_id=` from a per-sighting mission map (`sightingMission`).
- **`bash scripts/check`** (2026-12-11, on this branch with #163 and #162 merged in): Ruff, plan and decision checks, API drift, oxlint, type check and build pass. pytest: 1,269 passed. Vitest: 54 passed in 2 files (`App.test.tsx`: 32).

A read-only check of `data/runs/qa01-live-2/backend/argus.db` (#101's evidence database, opened with `mode=ro`) with `run_flight_windows` found one execution of mission `9d0491e9…` on uav-1. Its window is 149.5 s (`received`) to 512.4 s (`completed`), and all 2,371 sightings (156.7–507.0 s) fall in it. So the real session below should show 2,371 on the mission page and 2,371 in the home count.

## Real dashboard session (machine tab)

It reuses #101's recorded run `qa01-live-2`: one configured run, one OpenClaw lawnmower mission, 2,371 live-synchronized sightings with pictures and stand-in descriptions. **The original folder stays untouched** (it is #101's evidence). The backend runs on a migrated copy of its database and reads the pictures from its data directory. No simulator, no flight, nothing approved or dispatched. It doesn't need the heavy lock. A browser and a Vite server are light.

From the worktree (`/home/pandan/ARGUS-worktrees/165-mission-sightings`, at this branch's commit, after `uv sync --frozen --all-packages` and `npm --prefix apps/dashboard ci`):

```bash
R=/home/pandan/ARGUS/data/runs/qa01-live-2/backend          # #101's evidence: read only
S=$PWD/data/runs/ui-sgt01; mkdir -p "$S"
cp "$R/argus.db" "$S/argus.db"                               # a copy (157 MB); the original is never opened for writing
export ARGUS_DATABASE_URL="sqlite:///$S/argus.db" ARGUS_DATA_DIR="$R/data" ARGUS_PRINCIPALS_FILE="$S/principals.json"
uv run --frozen alembic -c apps/backend/alembic.ini upgrade head   # 0015 → head, on the copy
uv run --frozen argus-admin principals add --kind operator          # note the principal_id
echo -n 'ui-sgt01-session' | uv run --frozen argus-admin principals set-password --name operator --principal-id <principal_id> --password-stdin
uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8019 > "$S/backend.log" 2>&1 &
ARGUS_API_URL=http://127.0.0.1:8019 npm --prefix apps/dashboard run dev -- --port 5179 > "$S/vite.log" 2>&1 &
CONSOLE_URL=http://127.0.0.1:5179 USERNAME=operator PASSWORD=ui-sgt01-session OUT=data/runs/ui-sgt01/real \
  PLAYWRIGHT_DIR=$HOME/folio node apps/dashboard/evidence/mission-sightings-real.mjs
```

Then stop the two servers by their PIDs (`jobs -p`, then `kill <pid>`; no pattern kills).

`mission-sightings-real.mjs` reads back the run's and each mission's counts from the API (`summary.json`). On a 1440×1000 page it chooses the run in the run bar ("Show run") and checks the home page. It records the summary line, that no Sightings region is there and that no picture was loaded (`01-home-summary-desktop.png`). It follows the line's link to the mission page and records the section's title, cards, pictures, model labels, the sync line and the "older not shown" line (`02-mission-sightings-desktop.png`, `03-mission-sightings-section-desktop.png`). It then opens the same mission page at a 390×844 phone size (`04-mission-sightings-section-phone.png`).

**Pass:**
- the home page shows "2371 sightings in this run" with "Latest mission: …" and no Sightings panel or picture;
- the link opens mission `9d0491e9…`, whose section is "Sightings (2371)", with 12 cards, each with a picture and the stand-in's not-admitted label, and "2359 older sighting(s) not shown";
- uav-1's sync line reads "received through entry 41470";
- the API counts in `summary.json` agree (2,371 for the run and the mission).

Afterwards: `data/runs/ui-sgt01/` holds the copy (157 MB) and the screenshots. Delete the copy (`argus.db`, `principals.json`) once the screenshots are recorded here; keep `real/` until the PR merges.

## Real results (2026-12-11)

Machine tab, at `beaf716` (clean tree), with the steps above as one script. There was no heavy lock, no simulator and no flight.
- The backend ran on a migrated copy of `qa01-live-2`'s database: `0015_observation_sync` → `0016_annotation_request_kind`.
- #101's original `argus.db` had the same SHA-256 before and after the session: **unchanged**.

`mission-sightings-real.mjs` exited 0. From `data/runs/ui-sgt01/real/summary.json`:

| Check | Result |
|---|---|
| API counts | run `cbbd35ca` "m2-qa01 live configured run": **2,371**; mission `9d0491e9…` (completed, one execution on uav-1, captures 156.7–507.0 s): **2,371**. They agree. |
| Home page | "**2371 sightings in this run** · each mission's page lists what its drone saw. Latest mission: Survey flood-dev-a for families affected by widespread flooding and identify areas needing assistance." It has **no** Sightings panel and **no** picture, and links to `#/missions/9d0491e9…`. |
| Mission page, desktop | "**Sightings (2371)**", **12 cards with 12 pictures**, "**2359 older sighting(s) not shown**" |
| Sync line | "Live sync from uav-1: **received through entry 41470** · vehicle buffer 0.0 % of 2.0 GB" |
| Model label | **7 of the 12 cards** carry "development stand-in, not admitted": every card with a description state (3 described, 3 not described because the queue was full, 1 stale). The other 5 read "**No description requested.**": no VLM request was made for those sightings, so there is no state to label. The section text also says the descriptions come from a development model that is not admitted. |
| Phone (390×844) | the same section: "Sightings (2371)", 12 cards, 12 pictures, 7 labels, the same sync line |

The pass line's "12 cards with the not-admitted label" holds for every description shown. A card without a request correctly carries no model label. That reading was taken as a pass (AFK decision, 2026-12-11).

Screenshots: `01-home-summary-desktop.png`, `02-mission-sightings-desktop.png`, `03-mission-sightings-section-desktop.png`, `04-mission-sightings-section-phone.png`. All positions on the visible cards are unresolved (`depth_unavailable`, `session_reset`), as in #101's run.

**Rerun at `38fc52f` (2026-12-12, after #162 was merged into this branch): same result.**
- It used the same script on a new migrated copy (`0015` → `0016_annotation_request_kind`). #101's `argus.db` was unchanged (same SHA-256 before and after).
- API: 2,371 for the run and for mission `9d0491e9…`.
- Home: "2371 sightings in this run", no Sightings panel, no picture.
- Mission page: desktop and phone each show "Sightings (2371)", 12 cards, 12 pictures, 7 not-admitted labels (every card with a description state) and "2359 older sighting(s) not shown".
- Sync line: "Live sync from uav-1: received through entry 41470 · vehicle buffer 0.0 % of 2.0 GB".
- Screenshots: `data/runs/ui-sgt01/real-38fc52f/`.

**Cleanup:** both servers were stopped by PID. The database copy (`argus.db`, 150 MB) and `principals.json` were deleted; `real/` is kept until the PR merges.

## Limits

- Matching uses simulation time on both sides. A run whose simulator restarted (the clock starting again) between two flights of the same UAV could put one flight's sightings in the other's window; no current run does this.
- The real session has one mission. The split between several missions in one run is shown by the controlled tests only.
- The home count reads the run's full sightings list every 15 s (the old panel read it every 5 s while the run was active). No count endpoint was added.
- Mocked checks don't establish real flight or model behaviour; the real session shows real recorded data, not a new flight.
