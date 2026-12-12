# M2-VLM03 evidence: confident sightings in flight, the rest described after landing

**Status (2026-12-12): implemented; controlled tests, one real-inference replay and the live run done. All four acceptance criteria are met; the live one by `combo-live-1`, by the owner's decision of 2026-12-12 ([comment on #162](https://github.com/Pandannnnn/ARGUS/issues/162#issuecomment-7645467763))** (*Live run `combo-live-1`*). In that run the in-flight filter and the after-landing order held. Its PX4 failsafe (`offboard_control_signal_lost`), its four failed #91 pass marks and its unfinished catch-up (225 owed, `done: false`, 124 ended unstarted as `run_ended`) are recorded as limits of the 8 GB reference laptop, as #101 did (*Limits*); it was not re-flown. The run used #167's branch at `bdb870f`, which carries this branch; the mission-page (#167) checks are recorded in `ui-slm01.md` there. The ADR 0020 amendment ("Amended (2026-12-11, #162)") was approved by the owner as written at `c6d12e1` ([approval comment on #162](https://github.com/Pandannnnn/ARGUS/issues/162#issuecomment-7622656522), 2026-12-11).

Issue #162 (M2-VLM03). On this laptop the stand-in VLM shares the 4 GB GPU with the simulator at half duty (`--gpu-duty 0.5`), so in flight most first sightings ended as `skipped: queue_full` or `stale` and were never described (live run `m2-demo-3`: 121 first sightings, 9 described). The owner's settled requirements of 2026-12-11:
1. **In flight**, only first sightings with detector confidence ≥ 0.3 go to the VLM. The threshold lives in the annotation settings. Every detector candidate and sighting is still recorded exactly as before.
2. **After landing**, the worker describes every first sighting that got no description in flight (filtered out, `queue_full`, `stale`...), highest detector confidence first, until all are done or the run ends. These are new requests with their own IDs and the kind `after_landing`, labelled in the worker's records, the API and the dashboard; the in-flight records stay unchanged; the results bind to the original capture through #94's late binding.

## What exists

- **Settings** `config/vlm/annotation-dev-v2.json` and `annotation-live-standin-v2.json`: the v1 files plus an `after_landing` section (`in_flight_min_confidence: 0.3`, `describe: first_sightings_without_in_flight_description`, `order: detector_confidence_desc`). The v1 files are unchanged and keep #94's behaviour and hash (the section is left out of the canonical form while absent; a test checks the stand-in v1 hash that `m2-demo-3` and `qa01-live-2` recorded).
- **The worker** (`packages/vlm/src/argus_vlm/annotation.py`):
  - `Scheduler.frames`: a first sighting below the threshold creates **no request**; it is written to `deferred.jsonl` in the worker's run folder (candidate, capture time, image, confidence, threshold). At or above it, #94's rules apply unchanged (queue of 4, priorities, `queue_full`, `stale`, 60 s timeout). Periodic frames are unchanged.
  - `FlightEnd`: the flight has ended when the run's own inputs say so, never simulator truth: PX4's landed and disarmed state in the run's `timeline.jsonl` (written from the backend's fleet view of PX4, `--flight-timeline`) after a sample in which it was armed; or every followed detector run having ended (`summary.json`); or, in a replay, every record released.
  - `run_annotation`: at the flight's end it reads what the detector has written so far, waits for the in-flight queues to finish, then plans every first sighting without a **completed** in-flight description (deferred, `queue_full`, `stale`, `timeout`, `malformed_output`, `model_unavailable`), sorted by detector confidence (highest first, then capture time), and requests them **one at a time** as `after_landing` requests: new annotation IDs, the first sighting's own capture ID, crop, context and capture time (`save_once` reuses the in-flight images and never rewrites a file the executor may have journaled). With every one done, a live worker exits by itself. When the run ends first, every first sighting still owed ends as an `after_landing` request `skipped: run_ended` (`run_ended: before the flight ended` if the flight never ended): none is silently dropped.
  - The summary and `argus-vlm annotations` count `deferred_in_flight` and the `after_landing` kind; `run.json` records `flight_ended`.
- **Binding** (`annotation_runs.py`, live through #95's journal unchanged): an `after_landing` request binds to its first sighting's crop capture (the in-flight one when there was a request; otherwise a new one with `selection: first_sighting`). Each state row stores its request kind (migration `0016_annotation_request_kind`, a nullable `semantic_annotations.request_kind`), because the shared capture's `selection` alone cannot tell in flight from after landing.
- **Views:** the API's `AnnotationView.kind` and `GET /api/v1/annotations?kind=` accept `after_landing`; `argus-admin observations annotations --kind after_landing`; the dashboard's Sightings list shows "Described after landing", "Description pending after landing" or "Not described after landing (run ended)" next to in-flight "Described".
- **The live run** (`experiments/memory/qa01_flight.sh`): `QA01_VLM_SETTINGS=config/vlm/annotation-live-standin-v2.json` passes the v2 settings and the timeline to the worker and waits up to `QA01_CATCH_UP_S` (default 1800 s) for the catch-up after landing, while depth runs; the end prints the counts per kind and state. Without the variable it behaves as for #101.

## Acceptance

| Acceptance criterion | Status | Evidence |
|---|---|---|
| In flight, candidates below the threshold create no VLM request and are recorded as deferred; at or above it, as in #94 | **Met (controlled and real replay)** | Replay: 42 first sightings; the 2 at 0.394 and 0.309 were requested in flight, the 40 below 0.3 (0.101–0.273) created no request and are the 40 lines of `deferred.jsonl`. Controlled: 0.3 itself is requested, 0.29 deferred. |
| After the flight, every first sighting without an in-flight description gets an after-landing request, by detector confidence, and completes, fails or is skipped with a reason; nothing silently dropped | **Met (controlled and real replay)** | Replay: after the flight ended, 40 `after_landing` requests, exactly the deferred candidates, requested in strictly descending confidence (0.273 first, 0.101 last), all 40 `completed`. Controlled: `queue_full` sightings are caught up too; a run that ends first leaves every owed one `skipped: run_ended` (with "before the flight ended" when it never ended); no model: `failed: model_unavailable`. |
| After-landing results bind to the original captures and are labelled as after landing in the API and the dashboard; in-flight records unchanged | **Met (controlled and real replay)** | Replay, bound in a scratch store: 39 after-landing descriptions on their sightings' crop captures at the sighting's own capture time (for example 104.0 s and 104.0 s), labelled `after_landing` in `/api/v1/annotations` and as each sighting's latest annotation in `/api/v1/sightings`; the in-flight lines are a prefix of `annotations.jsonl`, never rewritten. Controlled: a `queue_full` sighting keeps its in-flight `pending` → `skipped` chain and gains the after-landing chain on the same capture; live through the journal; the dashboard shows "Described after landing". |
| One live single-UAV run in a generated scene with people shows the filter and the catch-up, with counts per state | **Met by `combo-live-1`** (owner decision of 2026-12-12, [comment on #162](https://github.com/Pandannnnn/ARGUS/issues/162#issuecomment-7645467763)), with this laptop's limits | `flood-dev-a` at 12 m: 73 first sightings deferred below 0.3 and none requested in flight below 0.3; after landing 225 owed, requested in descending confidence (0.921 → 0.102), all 73 deferred among them, in-flight lines a prefix. Counts: first sighting 14 completed, 1 failed (`timeout`), 151 skipped; periodic 6 skipped; after landing 101 completed, 124 `skipped: run_ended`. Limits: a PX4 failsafe, four failed #91 pass marks and the catch-up stopped before it finished (*Live run `combo-live-1`*, *Limits*). |

## Controlled tests

These use a scripted fake model and controlled detector runs; they show the machinery, not a real model.

`packages/vlm/tests/test_vlm_annotation.py` (8 new tests):
- the v2 settings differ from v1 only in their ID, status and `after_landing`; v1 keeps its recorded hash; a threshold above 1 is refused;
- the filter: confidences 0.9, 0.2, 0.3, 0.29, 0.5, 0.12 request 0.9, 0.3 and 0.5 (0.3 is "at or above") and defer 0.2, 0.29 and 0.12 to `deferred.jsonl`, with no request line;
- the catch-up in a replay with an overflowing in-flight queue: every first sighting without a completed in-flight description (2 deferred and every `queue_full`) has exactly one `after_landing` request, requested by descending confidence, all completed, on the in-flight request's capture ID and images, with new annotation IDs; the described ones are not asked again;
- in-flight records unchanged: the `annotations.jsonl` lines written before landing are a prefix of the final file, everything after is `after_landing`, and no image file is rewritten (same modification times);
- a live worker: "landed and disarmed" on the pad before arming does not end the flight; after an armed sample (and an error sample), landed and disarmed does; the worker catches up and exits by itself;
- without a timeline, the detector run's end ends the flight;
- the run ends during the flight: both owed first sightings end `skipped: run_ended: before the flight ended`; the run ends during the catch-up: the running request completes and the rest end `skipped: run_ended`;
- no model: the owed first sightings fail after landing as `model_unavailable`.

`apps/backend/tests/test_annotation_binding.py` (1 new test): after-landing states for a `queue_full` sighting (on its in-flight capture), a deferred one (new capture) and one skipped `run_ended` validate against the worker's record model, bind (and re-bind adds nothing); the `queue_full` sighting keeps one crop capture with both chains on it, its in-flight `pending` → `skipped` unchanged, then `after_landing` `pending` → `completed`; the API lists the sighting's latest annotation as `after_landing` with 2 requests, filters `kind=after_landing`, and keeps the model label. `test_observation_sync.py` (1 new test): an after-landing request reaches the run live through the executor's journal and binds to its sighting's capture. `test_persistence.py`: the head is `0016_annotation_request_kind`.

Dashboard (`App.test.tsx`, 1 new test): "Described" next to "Described after landing" and "Not described after landing (run ended)".

## Real-inference replay

SmolVLM-256M stand-in (`annotation-live-standin-v2`, "development stand-in, not admitted", bfloat16) on the RTX 3050 Laptop GPU with `--gpu-duty 0.5`, under the exclusive heavy lock, worker code at `d5aa48c`. No simulator ran. Input: #95's recorded detector run `syn01-e2e-1/det` (180 frames over 89 s, 42 with a candidate), released at its capture-time pace (`--replay-speed 1`).

```bash
D=/home/pandan/ARGUS/data/runs; W=/mnt/d/argus-models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d4b9311b617e8ffec1d06c8464364aeb3
flock ~/.local/share/argus-watch/heavy.lock .venv/bin/argus-vlm annotate \
  --settings config/vlm/annotation-live-standin-v2.json --weights $W --gpu-duty 0.5 \
  --detector-run $D/syn01-e2e-1/det --out $D/vlm03-replay-2/vlm --replay-speed 1
uv run --frozen python experiments/memory/vlm02.py replay-bind --detections $D/syn01-e2e-1/det \
  --depth $D/syn01-e2e-1/dpt --slam $D/syn01-e2e-1/slam/orb \
  --annotations $D/vlm03-replay-2/vlm --out $D/vlm03-replay-2/bind
```

**The worker** (`vlm03-replay-2/vlm`):
- Model ready in 21.3 s; GPU allocated at most 575 MB (674 MB reserved); process RSS 1.9 GB; 567 s wall.
- **In flight:** 2 first sightings requested (0.394 at 51.0 s, 0.309 at 112.5 s), **40 deferred** (`deferred.jsonl`, confidence 0.101–0.273), 2 periodic frames. The detector run's confidences are low (an earlier scene), so the filter deferred most of them; no in-flight request overflowed the queue here.
- `[vlm] flight ended: every replayed detector record released`, then `[vlm] after landing: 40 first sighting(s) without an in-flight description, highest detector confidence first`, then `done (40 requested)`; the worker exited by itself.
- **44 requests, 44 completed** (2 first sighting, 2 periodic, **40 after landing**), 0 failed, 0 skipped. The after-landing requests were made in strictly descending detector confidence; their candidates are exactly the deferred ones. Every after-landing line comes after every in-flight line.
- Completed request time p50 10.0 s, p95 13.7 s; after-landing requests waited p50 0.6 ms (one at a time).
- Answers: `person` "yes" 35, "no" 9. The stand-in's answers are not evidence of quality.

**Binding** (`vlm03-replay-2/bind`, a scratch store): ingest 66 sightings; 44 requests: **39 after-landing results bound to their sightings**, 2 periodic to frame captures, 3 unbound as `no_sighting` (both in-flight first sightings and one deferred one: candidates outside #92's airborne window at ingest). 82 states appended; binding again appended 0; estimates unchanged by binding; `verify`: consistent, 0 problems, 0 orphans. The API: 66 sightings, 39 with a crop picture and an annotation whose `kind` is `after_landing` and whose capture time is the sighting's; one label, "development stand-in, not admitted".

**A first attempt (`vlm03-replay-1`, deleted) over `m2-demo-3/det` found its frames removed by the recordings clean-up** after the replay was planned: the 121 first sightings (79 at or above 0.3, 42 deferred) were planned after landing, but none could be built, and all 207 request errors (in flight and after landing) were recorded in the summary's `request_errors`. A request needs the frame it describes, so the catch-up depends on the detector's frames staying until it ends.

Disk: 18 MB (`vlm03-replay-2`).

## Live steps

One live single-UAV run in the generated `flood-dev-a` scene (people on roofs and in water), with #101's script and the v2 stand-in settings. It needs the same prerequisites as [the M2-QA01 live steps](m2-qa01.md) 1 (builds, scene and Fuel cache, the model extra, the dashboard's modules, the OpenClaw gateway in another terminal), about 2 GB free beyond the usual on `/mnt/c`, and the whole laptop.

```bash
cd /home/pandan/ARGUS   # on this branch, or main after the merge
QA01_VLM_SETTINGS=config/vlm/annotation-live-standin-v2.json QA01_CATCH_UP_S=1800 \
QA01_APPROVE_CHECKED_ROUTE=1 \
  flock /home/pandan/.local/share/argus-watch/heavy.lock bash experiments/memory/qa01_flight.sh vlm03-live-1
```

What to expect:
- In flight, `data/runs/vlm03-live-1/vlm/deferred.jsonl` grows with every first sighting below 0.3; `argus-vlm annotations --run data/runs/vlm03-live-1/vlm` shows `deferred_in_flight` and the in-flight states.
- At landing, `vlm.log` shows `flight ended: PX4 landed and disarmed (timeline sample at wall …)` and `after landing: N first sighting(s) …`; the script prints these and waits up to 1800 s for `after landing: done`, while depth runs; past the limit it stops the worker and the rest end `skipped: run_ended`.
- The end of the script prints the annotation requests by kind and state, the reasons, `deferred in flight` and the after-landing summary (the acceptance's counts per state). The dashboard's Sightings list shows "Described" for in-flight descriptions and "Described after landing" for the rest.
- Afterwards: the recording `data/replay/vlm03-live-1` is only needed for depth; delete its bag once the evidence is written.

The owner's interactive copy (`~/.local/share/argus-watch/m2_demo.sh`, outside Git) still passes the v1 settings; to use #162 there, give the worker `--settings config/vlm/annotation-live-standin-v2.json --flight-timeline "$R/timeline.jsonl"` and do not touch `$E/vlm/stop` right after landing.

## Live run `combo-live-1` (2026-12-11): flown; PX4 failsafe; counts as the live evidence (owner decision of 2026-12-12)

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
- **The flight was not completed.** The PX4 offboard-loss failsafe and the 21.7 s simulator stall came under the heaviest load yet: live sync, detector, ORB-SLAM3, the stand-in VLM in flight, then the after-landing catch-up beside depth. This is the same pattern as `m2run01-live-1` and M2-QA01, so the reference laptop is at its edge. **Owner decision (2026-12-12, [comment on #162](https://github.com/Pandannnnn/ARGUS/issues/162#issuecomment-7645467763)): `combo-live-1` counts as #162's live evidence**, with the failsafe, the four failed pass marks and the unfinished catch-up recorded as limits of the 8 GB reference laptop, as #101 did. No re-fly.
- **SQLite contention under live sync.** The backend log has 66 `database is locked` errors and 9 HTTP 500 responses during the flight:
  - fleet and mission reads;
  - one `GET /sightings?mission_id=`;
  - one executor `POST /sync`, which the journal retried. The final sync acknowledged every entry.

  The report poller also failed to take the write lock once. The second in-flight screenshot set failed on one of these 500s.

**Kept:** `data/runs/combo-live-1/` (427 MB) and the recording `data/replay/combo-live-1/` (374 MB), until no open work needs them.

## Limits

- **Limits of the 8 GB reference laptop in the live run `combo-live-1`** (recorded, not hidden; owner decision of 2026-12-12):
  - **PX4 failsafe:** `offboard_control_signal_lost` about 4.5 min into the roughly 7 min route; PX4 returned and landed the vehicle, and the execution ended `failed`.
  - **All four #91 pass marks failed:** the failsafe; mean RTF 0.839 over the armed span (a 21.7 s simulator stall); ORB-SLAM3 delay growth 135 ms with 801 of 7,580 frames dropped; swap growth 1,618 MB.
  - **The after-landing catch-up did not finish:** 225 owed, 101 completed, **124 ended unstarted** as `skipped: run_ended` when the wrap-up stopped the worker at about 20 min (`after_landing.done: false`). Every owed sighting still has a request and a final state; none was dropped.
- After landing the stand-in keeps `--gpu-duty 0.5`, and in the live run the simulator keeps running until the end, so the catch-up is paced like the flight's inference; a long flight's backlog may not finish within `QA01_CATCH_UP_S`, and the rest is then recorded `skipped: run_ended`.
- First sightings captured on the pad before takeoff are caught up too (the worker does not apply #92's airborne gate); they bind as `no_sighting` and are reported unbound.
- The stand-in remains "development stand-in, not admitted": its answers are never evidence of VLM quality.
- Not changed (non-goals): the detector's 0.10 threshold, the queue of 4, the 60 s timeout, #94's in-flight priorities, #153's never-blocks gate.
