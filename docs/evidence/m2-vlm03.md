# M2-VLM03 evidence: confident sightings in flight, the rest described after landing

**Status (2026-12-11): implemented; controlled tests and one real-inference replay done; the one live run is prepared for the machine tab (*Live steps*) and not flown yet.** The ADR 0020 amendment ("Amended (2026-12-11, #162)") was approved by the owner as written at `c6d12e1` ([approval comment on #162](https://github.com/Pandannnnn/ARGUS/issues/162#issuecomment-7622656522), 2026-12-11).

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
| One live single-UAV run in a generated scene with people shows the filter and the catch-up, with counts per state | **Not run yet** (machine tab) | *Live steps* |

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

## Limits

- After landing the stand-in keeps `--gpu-duty 0.5`, and in the live run the simulator keeps running until the end, so the catch-up is paced like the flight's inference; a long flight's backlog may not finish within `QA01_CATCH_UP_S`, and the rest is then recorded `skipped: run_ended`.
- First sightings captured on the pad before takeoff are caught up too (the worker does not apply #92's airborne gate); they bind as `no_sighting` and are reported unbound.
- The stand-in remains "development stand-in, not admitted": its answers are never evidence of VLM quality.
- Not changed (non-goals): the detector's 0.10 threshold, the queue of 4, the 60 s timeout, #94's in-flight priorities, #153's never-blocks gate.
