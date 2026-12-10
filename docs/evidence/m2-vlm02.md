# M2-VLM02 evidence: bounded asynchronous semantic annotations

**Status (2026-12-10): ready to merge, with the live "never blocks SLAM and the simulator" criterion UNMET on this laptop** (owner decision of 2026-12-10, *Owner decisions* 6).
- **The machinery is proven** by:
  - the controlled tests (queues, priorities, stale and timeout handling, malformed output, crash, hang and load failure, binding, API, CLI and dashboard);
  - the real-inference replays (Gemma and the SmolVLM stand-in on the GPU, with real completed, skipped and failed states bound to their sightings at ingest);
  - the offline probes (*Stall diagnosis*).
- **Never blocks initial observation recording, control and the flight: met live.** In all three flights every airborne candidate was recorded, and `vlm02-live-3` passed every #91 pass mark with no PX4 failsafe.
- **Never blocks SLAM and the simulator: not met live on this laptop** (RTX 3050 4 GB, 8 GB WSL2). Three flights, with the trend:

  | Flight | Model | Whole GPU | RTF min, run (in flight) | ORB-SLAM3 | Tracking p95 ratio |
  |---|---|---|---|---|---|
  | `vlm02-live-1` | Gemma 4 E2B | 3,914 MB | 0.0 | crashed (exit 139) | 1.46 |
  | `vlm02-live-2` | SmolVLM-256M stand-in | 1,341 MB | 0.004 | crashed (exit 139) | 1.68 |
  | `vlm02-live-3` | stand-in, `--gpu-duty 0.5` | 1,341 MB | 0.082 (0.576) | ran the whole flight | 1.91 |

  - The remaining dip: the run's minimum RTF of 0.082 came 32 s before takeoff, while the worker was busy on the pad; in flight 2 of 67 samples were about 0.58.
  - The tracking ratio compares an 8 m flight with a 5 m baseline without the worker, so it mixes in the height change.
  - The likeliest cause is the GPU shared with Gazebo's camera rendering (*Stall diagnosis*).
- **Revisited** with M3's trained model (#108–#110) or new hardware.
- **ORB-SLAM3's segfault on input gaps** (both crashed flights and an earlier #91 replay) is tracked in #151.

**History:**
- Done: the worker, the queues, the binding at ingest, the API, CLI and dashboard list, and their controlled tests; a **real-inference replay** with Gemma 4 E2B on the GPU over a recorded detector run, with real completed, skipped and failed states bound to their sightings at ingest (*Real-inference replay*).
- **First live flight `vlm02-live-1` with Gemma: gate FAILED** (*Live results: `vlm02-live-1`, the Gemma finding*). The flight completed without a PX4 failsafe and every airborne candidate was recorded (56 of 56), but the machine did not keep up: the GPU reached 3,914 MB, whole-machine stalls brought the real-time factor down to 0.02, ORB-SLAM3 crashed mid-flight (exit 139) and the detector fell below its selection rate. **Finding: Gemma 4 E2B cannot run live beside the simulator on this laptop.**
- **Owner decision (2026-12-10): re-fly the live check once with a tiny stand-in** that fits the GPU budget: SmolVLM-256M in the same forced-valid v3 form (`config/vlm/annotation-live-standin-v1.json`, "development stand-in, not admitted"). #94's acceptance concerns the queue, timing and binding machinery, not answer quality. Gemma stays the development sample for offline and replay use.
- **Stand-in smoke run done** (*Stand-in smoke run*).
- **Re-fly `vlm02-live-2` with the stand-in: gate FAILED again** (*Live results: `vlm02-live-2`*).
  - GPU memory, swap, the detector rate and sighting recording now pass.
  - The simulator still stalled while the worker was inferring: the minimum real-time factor was 0.004, and a 0.45 s PX4 offboard-loss failsafe followed.
  - ORB-SLAM3 crashed mid-flight again (exit 139).
  - The on-pad altitude glitch did not recur: the alignment froze `aligned`.
  - **Finding:** even a 0.7 GB model, while it infers, stalls the simulator on this laptop.
- **Stall diagnosis (offline, no flight):** the stalls are real (PX4 logger dropouts and failsafe), only while the worker infers, and not CPU starvation. Thread caps and `nice` change nothing; the GPU shared with Gazebo's camera rendering is the likely contention. A GPU duty cycle (`--gpu-duty 0.5`) recovers most of the rendering rate offline. ORB-SLAM3 segfaults during the first stall (#91/#99). A further re-fly waits for the owner (*Stall diagnosis after `vlm02-live-2`*).
- **Final re-fly `vlm02-live-3`, the stand-in with `--gpu-duty 0.5` (owner decision, the last #94 flight): gate FAILED on two checks, a large improvement** (*Live results: `vlm02-live-3`*).
  - All four #91 pass marks pass, with no PX4 failsafe.
  - ORB-SLAM3 ran the whole flight (exit 0, 2,917 of 2,917 frames).
  - Mean RTF 0.994, and 0.985 over the armed span.
  - 33 of 62 sightings resolved.
  - The two failing checks: the run's minimum RTF, 0.082, came **32 s before takeoff**, while the worker was busy on the pad; the in-flight minimum was 0.576. ORB-SLAM3's tracking p95 was 1.9× `obs02-live-1`'s, and that baseline flew at 5 m, not 8 m.

Issue: [#94](https://github.com/Pandannnnn/ARGUS/issues/94). Contract: [the owner-approved grill outcome](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7581377936) (2026-12-10). The branch starts from #92 (person observations, `c6b3b9d`, not merged; `3b4fd61` merged in later), which contains `main` with #96 (run profiles) and #93 (VLM screening).

**The models are not admitted.** Every result carries its model, revision, precision and prompt hash, `admitted: false` and its settings' label. The answers are never evidence of VLM quality and are used for no decision. M3's trained model (#108–#110) replaces both.
- **Development sample:** Gemma 4 E2B (`config/vlm/gemma-4-e2b-forced-v3.json`, 4-bit NF4, forced-valid answers), settings `annotation-dev-v1`, label "development model, not admitted": offline, replay and demos.
- **Live stand-in:** SmolVLM-256M (`config/vlm/smolvlm-256m-forced-v3.json`, bfloat16, the same forced-valid v3 task settings: same images, prompt, output and parse rule), settings `annotation-live-standin-v1`, label "development stand-in, not admitted": the live never-blocks check only. The settings differ from `annotation-dev-v1` only in the model and the label (tested). Each run's label is stored with its states (migration 0014 adds `model_label`) and shown by the API, the CLI and the dashboard.

## What exists

- **The worker** (`packages/vlm/src/argus_vlm/annotation.py`, `argus-vlm annotate`), with settings `config/vlm/annotation-dev-v1.json` (they pin the Gemma config by its hash):
  - `Scheduler`: each processed frame's highest-confidence candidate is a **first sighting**; every 30 s of capture time the newest frame (a 240 px centre square and the whole view) is a **periodic** request. **Re-inspection** is a request type (`Scheduler.reinspection`) that nothing calls in M2.
  - `UavQueue`: per UAV, at most 4 waiting; served by priority (first sighting, re-inspection, periodic), oldest first; when full, the oldest request of the lowest priority (possibly the new one) ends as `skipped: queue_full`.
  - `Annotator`: one shared model worker over the UAV queues (UAVs take turns on a tie). It loads the model before following anything. Waiting > 30 s: `skipped: stale`. Inference > 60 s: `failed: timeout`, then the next request. The Transformers adapter checks a request's deadline before every forward pass and bounds generation with `max_time`, so it stops within one forward pass (`InferenceTimeout`). A model that has not returned 30 s after a timeout counts as unavailable. A reply the pinned parse rule refuses: `failed: malformed_output`, raw reply kept. A load failure or a crash: the request in progress and every waiting and new request end as `failed: model_unavailable`; no restart during the run. Requests still waiting at the end: `skipped: run_ended`.
  - `AnnotationLog`: the run folder. `annotations.jsonl` holds, per request, one `pending` line and then exactly one final line. Each line has the request (capture ID, capture time, image, detector candidate or frame, crop window, crop and context images) and the `SemanticAnnotation`.
  - `argus-vlm annotations --run <folder>`: the states so far, while the worker writes.
- **Contract amendment (provisional `SemanticAnnotation`):** `raw_output` is also kept on a `failed` annotation (a malformed reply), and `admitted` (default false) labels the model's admission. New fixtures cover both.
- **Binding** (`apps/backend/.../spatial_memory/annotation_runs.py`): `argus-admin observations ingest … --annotations <folder>` or `bind-annotations`.
  - A first sighting goes to the sighting of its detector candidate, as a `CropCapture` with the worker's own capture ID, crop window and images (managed copies), so a late answer stays on the original image and capture time. A candidate with another capture time, or a changed image file, is refused.
  - A periodic request goes to a **frame capture** only (migration `0014_frame_annotations`: `frame_captures`, `frame_annotations`, both with triggers refusing UPDATE and DELETE). It never creates or changes a sighting.
  - Append-only and idempotent: states already recorded are checked, and a later bind appends only what finished since.
- **Read-only views:** `GET /api/v1/sightings`, `/api/v1/sightings/{id}/picture` and `/api/v1/annotations` (operator only: the descriptions never reach OpenClaw's context); `argus-admin observations annotations [--kind] [--status]`; the dashboard's **Sightings** list per run (picture, mission-frame position or the unresolved reason, the description and its state, the model label; no actions).
- **Evidence helper:** `experiments/memory/vlm02.py` (`replay-bind`, `readback`, `gate`).

## Contract decisions and acceptance

| Contract decision | Where | Status |
|---|---|---|
| Model: the Gemma 4 E2B development sample, labelled, not admitted; for the live check, the SmolVLM-256M stand-in (owner decision of 2026-12-10) | `annotation-dev-v1.json` and `annotation-live-standin-v1.json` (`admitted: false`, `model_label`); every state line, DB row, API view and the dashboard carry the run's label | **Done** (controlled and real) |
| 1. First sightings and periodic frames; re-inspection type, no trigger | `Scheduler` | **Done**; re-inspection controlled only |
| 2. Per-UAV queue of 4, priorities, `skipped: queue_full` | `UavQueue`, `Annotator.submit` | **Done** (controlled; real: 31 of 41) |
| 3. `skipped: stale` after 30 s; `failed: timeout` after 60 s, worker moves on | `Annotator.sweep`, `_serve`; adapter deadline | **Done** (controlled; real stale: 1; real timeout with a 5 s probe limit: 7) |
| 4. One live flight; #93's live limits as the "never blocks" checks (amended: swap growth; GPU-only excess an accepted dev-sample limit); VLM latency recorded, not gated; controlled fault tests | `vlm02.py gate`; *Live steps* (8 m) | Controlled tests **done**; three live flights (`vlm02-live-1` Gemma, `-2` stand-in, `-3` stand-in at 50 % GPU duty), **gate failed in all three**; merged with the criterion unmet on this laptop (*Owner decisions* 6) |
| 5. Best-per-frame first sightings; every skip visible | `Scheduler.frames` | **Done** |
| 6. Periodic every 30 s, newest frame, centre crop and whole view, lowest priority, stored against the frame only | `Scheduler`, frame captures | **Done** (real: 2 periodic requests, 0 sightings from them) |
| 7. Results written to the run folder, bound at #92's post-flight ingest | `AnnotationLog`; `ingest --annotations` | **Done** (real replay) |
| 8. API, CLI and a read-only dashboard Sightings list | `api.py`, `argus-admin`, `SightingsPanel` | **Done** (API, CLI and dashboard over the real replay's store) |
| 9. Load before approval; `failed: model_unavailable`; no restart | `run_annotation` loads first and says `model ready`; `Annotator._unavailable` | **Done** (controlled; real load failure: 41 of 41) |

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Pending, completed, failed and skipped states remain inspectable | **Met (controlled and real replay)** | Every request is `pending`, then one final state, in the run folder, the store, the API and the CLI. Real: 123 annotations in one store, all four states (pending as each one's state 0). |
| Inference waits never block SLAM, control or initial observation recording | **Initial observation recording and control: met live.** **SLAM and the simulator: UNMET live on this laptop** (owner decision of 2026-12-10: merged as unmet; revisit with M3's model or new hardware) | Recording: every airborne candidate became a sighting in all three flights (56, 82, 79). Control: `vlm02-live-3` passed every #91 pass mark with no PX4 failsafe. SLAM and the simulator: real stalls while the worker inferred, in all three flights. Improving with a smaller model and a GPU duty cycle (*Status*), but not removed: run RTF minimum 0.082 and tracking p95 1.91× the 5 m baseline. ORB-SLAM3's gap crash: #151. The worker is its own process and reads only files the detector already wrote. |
| Late responses bind to the original image/capture time; malformed output and queue overload are tested | **Met (controlled and real)** | Real: a completed answer 39.9 s after its request, bound to its sighting at 102.0 s with the worker's crop. Malformed output, overload, crash, hang and load failure: controlled tests. |

## Controlled tests

These use a scripted fake model; they show the machinery, not a real model.

`packages/vlm/tests/test_vlm_annotation.py` (14 tests):
- the committed settings pin the Gemma development sample; a different model config hash and `admitted: true` are refused;
- the queue: priorities, the oldest lowest-priority request skipped when full (including the new one), expiry;
- scheduling: one request per frame for its best candidate; periodic requests at 30 s, 60 s and on a frame with no candidate (95 s), never with a candidate; distinct capture IDs;
- overload: 10 frames at once, a slow model, at most 4 waiting, every request one pending and one final state, `queue_full` counted;
- malformed output: `failed: malformed_output: not_json`, raw reply kept, next request completed;
- a crash on the second request: that request and every later one `failed: model_unavailable`, the model never called again;
- a load failure: every request `failed: model_unavailable`, the run goes on;
- a hung request (stops at its deadline): `failed: timeout`, the next one completed; a model that ignores the deadline: `timeout`, then unavailable;
- stale requests skipped; requests left at a live stop `skipped: run_ended`;
- serving order first sighting, first sighting, re-inspection, periodic;
- `argus-vlm annotations` reading a file whose last line is still being written; the real adapter's deadline check.

`apps/backend/tests/test_annotation_binding.py` (9 tests): the fixture's lines validate against the worker's own record model; binding (completed late answer on its original capture, malformed kept, `queue_full`, still pending, a periodic "person: yes" that creates no sighting, an unknown candidate reported unbound); evidence and estimates unchanged; a later bind appends only the new final state; another capture time or a changed crop refused; frame tables immutable; the CLI binding at ingest and listing; the API (sightings, picture, filters; the agent refused with 403); no truth names in the code.

Dashboard: one component test against the controlled API (`App.test.tsx`: the Sightings list, its states, reasons and labels, no buttons, no writes).

## Real-inference replay

Gemma 4 E2B on the RTX 3050 Laptop GPU (4 GB), 4-bit NF4, under the shared heavy lock, at `877e290` (the timeout probe at `f3b4418`). No simulator ran. Input: #92's recorded detector run `obs02-det-perim-1` (#91's perimeter sweep `slm01-perim-1` in `argus_flood`: 170 frames, 39 with candidates, 77 candidates), released at its capture-time pace (`--replay-speed 1`).

```bash
W=/mnt/d/argus-models/google--gemma-4-E2B-it/4adf15748de9e1a0097b6274cee9c15836c41c37; D=/home/pandan/ARGUS/data
flock ~/.local/share/argus-watch/heavy.lock .venv/bin/argus-vlm annotate --weights $W \
  --detector-run $D/runs/obs02-det-perim-1 --out $D/runs/vlm02-replay-perim-1 --replay-speed 1
.venv/bin/argus-vlm annotate --weights $D/vlm/no-such-weights \
  --detector-run $D/runs/obs02-det-perim-1 --out $D/runs/vlm02-replay-perim-unavailable --replay-speed 4
flock ~/.local/share/argus-watch/heavy.lock .venv/bin/argus-vlm annotate --weights $W \
  --settings $D/vlm/vlm02-timeout-probe/annotation-timeout-probe.json \
  --detector-run $D/runs/obs02-det-perim-1 --out $D/runs/vlm02-replay-perim-timeout5 --replay-speed 4
uv run --frozen python experiments/memory/vlm02.py replay-bind --detections $D/runs/obs02-det-perim-1 \
  --depth $D/runs/obs02-dpt-perim-1 --slam $D/slam/slm01/perim-1 \
  --annotations $D/runs/vlm02-replay-perim-1 --out $D/runs/vlm02-bind-perim-1
# then bind-annotations of the other two runs into the same scratch store, and vlm02.py readback
```

**1. The contract's settings (`vlm02-replay-perim-1`).**
- Model ready in 199 s (verifying the 10 GB of weights on D: and the warm-up); load peak 3,948 MB of the whole GPU, inference steady at 3,256 MB; torch reserved 3,150 MB; process RSS 3.6 GB; available memory never below 4,556 MB (nothing else ran).
- 41 requests: 39 first sightings, 2 periodic frames.
- **9 completed, 31 `skipped: queue_full`, 1 `skipped: stale` (waited 30.0 s), 0 failed.** Both periodic requests were skipped as `queue_full`: as the lowest priority, they lose to first sightings whenever the queue is full.
- Completed request time p50 10.3 s, p95 12.4 s (mean 11.0 s); queue wait p50 4.5 s, max 30.0 s; frame-to-description age p50 19.6 s, max 39.9 s.
- All 9 answers were `person: unclear`, `support: ground`. That is the development sample's known hedging (#93), not a finding about the machinery.

**2. Model unavailable (`vlm02-replay-perim-unavailable`).** The weights folder does not exist: `[vlm] model unavailable: the model failed to load: PinMismatch: … missing`. The run went on: **41 of 41 `failed: model_unavailable`** (39 first sightings, 2 periodic).

**3. A real timeout (`vlm02-replay-perim-timeout5`).** The same settings with `timeout_s: 5` (a probe file outside Git, never used in a flight), so that Gemma's 10–12 s requests exceed it. **7 `failed: timeout`** (34 `queue_full`); every timed-out request returned **within 131 ms** of its timeout (mean 88 ms): the adapter stopped at its deadline and the worker went on with the next request. The model stayed `ready`.

**Binding at ingest (`vlm02-bind-perim-1`, a scratch store).**
- Ingest: 77 sightings, memory revision 1. Binding run 1: 41 requests, **39 bound to sightings and 2 to frame captures, 0 unbound**, 82 states (41 pending + 41 final). Binding again: 0 appended.
- **Estimates unchanged by binding:** the sightings list before and after is identical. Periodic annotations bound to a sighting: 0.
- **A late answer on its original capture** (`late-answer.json`): requested at 09:55:04.1, completed at 09:55:44.0 (39.9 s later). Its sighting and the annotation both have capture time 102.0 s; the crop capture is the worker's (`11956daa…`, crop window 480 px at x 160).
- With runs 2 and 3 bound too: 123 annotations in one store (9 completed; 48 failed: 41 `model_unavailable` and 7 `timeout`; 65 `queue_full`; 1 `stale`; each with its pending state first). `verify`: consistent, 0 problems, 0 orphans, 3 frame captures.
- **The API** over that store (as the dashboard reads it): 77 sightings, 39 with a description, 39 crop pictures and 38 frame pictures, 123 annotations, one label: "development model, not admitted".
- Disk: 11 MB (store) and 3 MB (each worker run).

**The dashboard over this store.** The backend (`uvicorn`) on the scratch store and the dashboard dev server, signed in as a throwaway operator, rendered by headless Chromium: "Sightings (77)", the newest 12 with their crop or frame picture, "Position unresolved: depth unavailable", "Description failed (timeout: no reply within 5 s)" or "Not described (queue full)" and the label "development model, not admitted" on each description; "65 older sighting(s) not shown"; no buttons. (The latest request shown is the timeout probe's, bound last.) The screenshot was not kept in Git.

**Not shown on real data:** a crash during inference and a malformed reply (the forced-valid form cannot produce one); both are controlled tests. Re-inspection has no trigger.

## Stand-in smoke run

SmolVLM-256M (`annotation-live-standin-v1`, `smolvlm-256m-forced-v3`, bfloat16) on the RTX 3050 Laptop GPU, under the shared heavy lock with nothing else heavy running, at `03037b7` (the tree differed only in documentation). Same input and pace as the Gemma replay: `obs02-det-perim-1` at its capture-time pace. No simulator ran.

```bash
W=/mnt/d/argus-models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d4b9311b617e8ffec1d06c8464364aeb3
flock ~/.local/share/argus-watch/heavy.lock .venv/bin/argus-vlm annotate \
  --settings config/vlm/annotation-live-standin-v1.json --weights $W \
  --detector-run $D/runs/obs02-det-perim-1 --out $D/runs/vlm02-standin-replay-1 --replay-speed 1
```

**Weights:** re-downloaded to `/mnt/d/argus-models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d…/` with #93's recipe; `argus-vlm verify --no-load` matched all 12 pinned files.

| Measure | Stand-in (SmolVLM-256M) | Gemma 4 E2B (same replay) |
|---|---|---|
| Model ready | 23.4 s (warm-up 7.9 s) | 199 s |
| Whole-GPU memory, maximum (nvidia-smi, 0.5 s samples) | **782 MB** | 3,948 MB at load, 3,256 MB describing |
| torch allocated / reserved, maximum | 575 / 674 MB | 2,394 / 3,150 MB |
| Process RSS, maximum | 1.88 GB | 3.6 GB |
| Request time, completed, p50 / p95 / max | **4.3 / 5.6 / 6.1 s** | 10.3 / 12.4 s |
| Queue wait p50 / p95; evidence age p50 / p95 | 4.5 / 11.8 s; 9.5 / 18.8 s | 4.5 / 19.4 s; 19.6 / 39.9 s |
| CPU, mean | 76 % of one core | 62 % |
| Requests (41: 39 first sightings, 2 periodic) | **18 completed, 23 `skipped: queue_full`**, 0 failed, 0 stale | 9 completed, 31 `queue_full`, 1 `stale` |

**The GPU budget.** #93's whole-GPU limit is 3,686 MB and the detector held about 560 MB in `obs02-live-1`, leaving about 3,126 MB. The stand-in's 782 MB (with its own CUDA context) is about a quarter of that; with the detector, about 1.35 GB expected.

All 18 replies were schema-valid, as the forced form guarantees: 16 `person: yes`, 2 `no`, all `support: ground`. These are a stand-in's answers, not evidence of quality (most of these candidates are not people, #92's finding).

## Checks

`bash scripts/check` at `03037b7` plus this document's changes (the stand-in settings, the label column and their tests; run under the heavy lock): Ruff format and lint clean; pytest **1,113 passed**; plan and decision checks pass; dashboard API types match `openapi.json`; lint, type check, 20 tests and build pass. (Earlier: 1,111 at `7a5c4eb`; 1,108 at the Gemma replay's code.)

## Live steps

**Status: the re-fly `vlm02-live-2` ran on 2026-12-10 at `b639618`** (*Live results: `vlm02-live-2`*). `vlm02-live-1` ran these steps at `da2b7aa` with Gemma (`annotation-dev-v1`) and failed (*Live results*); by the owner's decision the re-fly uses the SmolVLM-256M stand-in, and nothing else changes. For the machine tab on the reference laptop, holding the shared heavy lock (`~/.local/share/argus-watch/heavy.lock`) for the whole session as the machine tab does, with nothing else heavy running, in one loopback-only namespace shell (M5-REP01). The steps follow #92's revised live steps (at `3b4fd61`) with the annotation worker added.

It is one flight: #126's perimeter sweep of `demo-zone-a` in `argus_flood`, **at 8 m** (owner decision for person-search flights; a flight-only copy of the zone catalog sets the route altitude, as M2-SLM01 did for its speed). Online beside the stack:
- ORB-SLAM3 and its adapter (with the startup alignment from PX4's live local position);
- `argus-detect live` (CUDA);
- `argus-vlm annotate` with the **stand-in** settings `annotation-live-standin-v1` (SmolVLM-256M on CUDA, "development stand-in, not admitted").

**Depth is not live** (#92's owner decision): the stack's bag records both stereo topics (`ARGUS_RECORD_STEREO=1`, about 0.3 GB), `argus-depth bag --detections` judges exactly the detector's captures after the flight, and the bag is then deleted.

**Order** (contract decision 9): the stack and ORB-SLAM3 start; the worker loads the model, and only once it says `model ready` (or `model unavailable`) does the detector start; only then is the mission approved. The load peak is over before takeoff; the stand-in's 0.5 GB of weights load in seconds (*Stand-in smoke run*), so the vehicle waits on the pad far shorter than `vlm02-live-1`'s 5 minutes, during which a PX4 altitude glitch on the pad froze the alignment as `alignment_missing` (*Live results*). That glitch is #91/#99's window rule, not this issue's code; if it recurs, it is reported as found.

After landing: ORB-SLAM3, the detector and the worker stop; the stack stops (the backend exits and the bag closes); depth from the bag, then the bag is deleted; the ingest into the flight's own database with `--run-id`, airborne candidates only, binding the worker's results (`--annotations`); two read-backs in fresh processes, compared; the pass marks and the "never blocks" checks against `obs02-live-1`.

**Setup (once, before entering the namespace).** A plain `uv sync` removes the model extra:

```bash
cd /home/pandan/ARGUS-worktrees/94-vlm-annotation
uv sync --frozen --all-packages --extra model
ps -eo pid,args | grep -E "bin/px4 |gz sim|colcon|cmake|cc1plus|vins|orbslam|argus-detect|argus-depth|argus-vlm" | grep -v grep   # must be empty
df -h /mnt/c | tail -1                        # at least 5.9 GB free (the bag adds about 0.3 GB until deleted)
nvidia-smi --query-gpu=memory.used --format=csv   # about 0 MiB
```

**In the namespace shell.** The stack, the adapter scripts and the backend all come from this branch, so the flight's database is migrated to `0014_frame_annotations` (`0013_frame_annotations` before main was merged in; the three flights ran at that revision):

```bash
cd /home/pandan/ARGUS-worktrees/94-vlm-annotation
unshare --user --map-root-user --net bash -c 'ip link set lo up && exec bash'
source /opt/ros/jazzy/setup.bash
source ~/argus-deps/ws_px4/install/setup.bash
export FASTDDS_BUILTIN_TRANSPORTS=SHM ROS_DOMAIN_ID=0 PYTHONNOUSERSITE=1
export PYTHONUNBUFFERED=1   # else "subscribed" and "model ready" reach the logs only at exit
export ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=argus_flood ARGUS_HOLD_AFTER_S=90
export ARGUS_RECORD_STEREO=1   # the stack's bag records both stereo images and camera_info (zstd_fast)
export ARGUS_SLM01_OUT=/home/pandan/ARGUS/data/slam/slm01
N=vlm02-live-2      # a new name each attempt: run_adapter.sh and the worker refuse an existing folder
D=/home/pandan/ARGUS/data/runs; R=$D/$N; S=$ARGUS_SLM01_OUT/$N; V=$D/$N-vlm
G=/mnt/d/argus-models/HuggingFaceTB--SmolVLM-256M-Instruct/d039ab0d4b9311b617e8ffec1d06c8464364aeb3   # the stand-in
PY=$PWD/.venv/bin/python
# The flight-only zone catalog: demo-zone-a's route at 8 m (person-search height). The backend
# reads ARGUS_ZONES_DIR from the environment.
Z=$D/zones-vlm02-8m
rm -rf $Z && mkdir -p $Z && cp config/zones/*.json $Z/
python3 - $Z/demo-zone-a.json <<'PY'
import json, sys
p = sys.argv[1]; z = json.load(open(p))
z["route"]["altitude_m"] = 8.0
z["note"] = "M2-VLM02 (#94) live flight only: the route at 8 m (owner decision for person-search flights)."
json.dump(z, open(p, "w"), indent=2)
PY
export ARGUS_ZONES_DIR=$Z
# The perimeter-sweep mission at 8 m, approved by the operator through the API (as in M2-OBS02).
perimeter() {
  local R=$1 API TOK H MID HASH
  API=$(python3 -c "import json;print(json.load(open('$R/console.json'))['api_url'])")
  TOK=$(curl -s -X POST -H 'Content-Type: application/json' \
    -d '{"username":"operator","password":"operator"}' "$API/api/v1/auth/login" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
  H="Authorization: Bearer $TOK"
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"label":"m2-vlm02"}' "$API/api/v1/runs" >/dev/null
  read -r MID HASH < <(curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{
      "objective": "M2-VLM02 perimeter sweep at 8 m of demo zone A", "zone_id": "demo-zone-a",
      "uav_ids": ["uav-1"], "task_classes": ["zone_survey"],
      "limits": {"min_altitude_m": 3, "max_altitude_m": 9, "max_speed_m_s": 2, "max_duration_sim_s": 300},
      "interruption_policy": "complete_approved_route", "survey": {"pattern": "perimeter_sweep"}}' \
    "$API/api/v1/missions/manual" \
    | tee "$R/vlm02-mission.json" \
    | python3 -c 'import json,sys;d=json.load(sys.stdin);r=d["revisions"][-1];print(d["mission_id"],r["authorization_hash"])')
  python3 -c "import json;r=json.load(open('$R/vlm02-mission.json'))['revisions'][-1]['route'];print('route', r['generator_version'], r['pattern'], r.get('survey'));[print(' ', w) for w in r.get('waypoints', [])]"
  read -r -p "mission $MID: perimeter_sweep route above. Approve and dispatch? [y/N] " ok
  [ "$ok" = y ] || return 1
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' \
    -d "{\"expected_revision\": 1, \"authorization_hash\": \"$HASH\"}" "$API/api/v1/missions/$MID/approve" >/dev/null
  until curl -s -H "$H" "$API/api/v1/missions/$MID" | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["readiness"]["ready"] else 1)'; do sleep 1; done
  curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"expected_revision": 1}' \
    "$API/api/v1/missions/$MID/dispatch" >/dev/null && echo "dispatched $MID"
}

# 1. Stack, then ORB-SLAM3 and its adapter (job 2).
ARGUS_RUN_DIR=$R bash simulation/scripts/sitl_executor.sh console > $R.out 2>&1 &
until [ -e $R/console.json ]; do sleep 2; done
experiments/slam/orbslam3/scripts/run_adapter.sh live $N --px4-run $R > $S.log 2>&1 &
until grep -q "waiting for" $S.log; do sleep 2; done
# 2. The annotation worker (job 3) loads the model BEFORE approval; then it waits for the detector run.
.venv/bin/argus-vlm annotate --settings config/vlm/annotation-live-standin-v1.json --weights $G \
  --detector-run $D/$N-det --out $V --duration-s 900 \
  > $V.log 2>&1 &
until grep -qE "model ready|model unavailable" $V.log; do sleep 2; done; grep -E "model (ready|unavailable)" $V.log
# 3. Detector (job 4), 240 s of wall time; wait for it to subscribe and for the worker to follow it.
.venv/bin/argus-detect live --device cuda --duration-s 240 --out $D/$N-det \
  --condition world=argus_flood --condition route=perimeter_sweep --condition altitude=8m \
  > $D/$N-det.log 2>&1 &
until grep -q "subscribed" $D/$N-det.log; do sleep 2; done
until grep -q "following" $V.log; do sleep 2; done; echo "worker following the detector"
# 4. Review (the route must show up_m 8), approve and dispatch; wait for takeoff, then landed and disarmed.
perimeter $R
last() { tail -1 $R/timeline.jsonl | python3 -c "import json,sys;r=json.loads(sys.stdin.read());sys.exit(0 if $1 else 1)"; }
until last 'r["armed"]'; do sleep 2; done; echo armed
.venv/bin/argus-vlm annotations --run $V --limit 3   # optional, any time: the states so far
until last 'r["landed"] and r["armed"] is False'; do sleep 2; done; echo "landed and disarmed"
touch $S/stop; wait %2                        # ORB-SLAM3: final histories and alignments
wait %4                                       # the detector stops after its 240 s
touch $V/stop; wait %3                        # the worker ends its current request; the rest: run_ended
# 5. Stop the stack: the backend exits and the bag is closed.
touch $R/control/stop; wait %1
# 6. Depth from the recorded stereo pairs, for exactly the detector's captures; then delete the bag.
.venv/bin/argus-depth bag --bag $R/bag --detections $D/$N-det --out $D/$N-dpt > $D/$N-dpt.log 2>&1
$PY experiments/slam/orbslam3/slm01.py pass-marks $S --px4-run $R   # flight and ORB-SLAM3 pass marks (#91)
du -sh $R/bag; rm -rf $R/bag                   # about 0.3 GB; bag-info.txt stays
# 7. Ingest into the flight's database (airborne candidates only), binding the worker's results;
#    two read-backs (CLI and the read-only API) in fresh processes, compared.
export ARGUS_DATABASE_URL=sqlite:///$R/backend/argus.db ARGUS_DATA_DIR=$R/backend/data
RID=$($PY -c "import sqlite3;print(sqlite3.connect('$R/backend/argus.db').execute('select run_id from runs order by created_at desc limit 1').fetchone()[0])")
.venv/bin/argus-admin observations ingest --run-id $RID --detections $D/$N-det --depth $D/$N-dpt \
  --slam $S --annotations $V | tee $R/vlm02-ingest.json
$PY experiments/memory/vlm02.py readback --run-id $RID --out $R/vlm02-readback-1
$PY experiments/memory/vlm02.py readback --run-id $RID --out $R/vlm02-readback-2
for f in list.json annotations.json; do
  cmp $R/vlm02-readback-1/$f $R/vlm02-readback-2/$f && echo "$f identical"; done
# 8. The "never blocks" checks against obs02-live-1 (the same stack without the worker).
$PY experiments/memory/vlm02.py gate --px4-run $R --slam $S --baseline-slam $ARGUS_SLM01_OUT/obs02-live-1 \
  --detector-run $D/$N-det --annotation-run $V --ingest $R/vlm02-ingest.json --out $R/vlm02-gate
```

If CUDA is unavailable inside the namespace, stop: the worker would run on the CPU and the evidence would not be the contract's. If the worker says `model unavailable`, the flight may continue (that is the contract's behaviour), but it is not the live evidence; record it and re-run.

**What to read:**

| Check | Where |
|---|---|
| The stand-in loaded before approval | `$V.log`: `model ready in … s (development stand-in, not admitted)` precedes `dispatched` in the shell; `$V/run.json`: `settings_id` `annotation-live-standin-v1`, `model_status`, `model_load_s` |
| The flight flew the survey at 8 m | `$R/vlm02-mission.json`: the route's waypoints have `up_m` 8 |
| Never blocks: #93's live limits as amended (flight passed; mean RTF ≥ 0.95, min ≥ 0.8; GPU ≤ 3,686 MB; available memory ≥ 768 MB; **swap growth over the armed span ≤ 256 MB**; no stale battery; detector ≥ 1.9 selections per simulated second, none skipped or failed; ORB-SLAM3 tracking p95 ≤ 1.1 × `obs02-live-1`, no extra lost-tracking events or dropped frames) | `$R/vlm02-gate/gate.md`. Its verdict is `passed`, `failed`, or **`accepted dev-sample limit (GPU memory)`** when only the GPU limit was exceeded (owner amendment; not a plain pass) |
| Never blocks: every airborne candidate is recorded as a sighting | the same table: sightings added + excluded outside the airborne window = the detector's candidates |
| The VLM's own latency (recorded, not gated) | `$R/vlm02-gate/gate.json` `recorded_not_gated`; `$V/summary.json` |
| Pending, completed, failed and skipped states are inspectable | `$R/vlm02-readback-1/annotations.json` and `report.md`; `argus-admin observations annotations`; the API counts in `report.json` `api`. A first sighting excluded by the airborne gate is reported `unbound: no_sighting` in `vlm02-ingest.json` |
| Late answers bind to the original image and capture time | `$R/vlm02-readback-1/late-answer.json`: sighting and annotation capture times equal; the crop capture is the worker's |
| Periodic frames never create a sighting | `report.json` `periodic_with_sighting` = 0 |
| Consistent after restart | `vlm02-readback-2/verify.json`: consistent, 0 orphans; `cmp` identical. Both read-backs run in fresh processes after the backend and the ingest exited |

**Caveat on the baseline.** `obs02-live-1` flew at 5 m (SLAM evidence stays at 5 m); this flight flies at 8 m. The ORB-SLAM3 timing comparison therefore also includes the height change; a ratio above 1.1 with the worker idle (`$V/summary.json`) would point to the height, not the worker, and is reported as found.

Afterwards, keep the small results: `$V/run.json`, `summary.json` and `annotations.jsonl`; the ingest summary, read-backs and gate; the SLAM records and pass marks. The stereo bag is already deleted (step 6). Once the numbers are recorded, delete the other bulky files: the detector frames, the depth run's right images and disparities, the worker's `images/` (the bound crops stay as managed copies under `$R/backend/data/observations/`), the flight ulog and `$Z`.

## Live results: `vlm02-live-3`, the stand-in with a GPU duty cycle (2026-12-10)

Machine tab, at `b5f3ed7` (clean tree), on the reference laptop. It ran under the shared heavy lock, in a loopback-only namespace.
- The steps were the same as `vlm02-live-2`, with `N=vlm02-live-3` and **`--gpu-duty 0.5`** added to `argus-vlm annotate`. `--cpu-threads` and `--nice` were not used: the stall diagnosis found them without effect.
- The shared ORB-SLAM3 adapter install was rebuilt cleanly from this commit inside the lock.

**Order:**
- `model ready in 59.46 s` (development stand-in, not admitted);
- the detector subscribed and the worker followed it;
- dispatched 22:15:41, armed 22:15:45, landed and disarmed 22:16:55 (70 s armed, against 89 s for `vlm02-live-2`);
- then the stop, bag depth (459 MB, deleted), ingest, read-backs and gate.

**Gate (`vlm02-gate/gate.md`): FAILED on two checks.**

| Check | `vlm02-live-3` | Limit | Result | `vlm02-live-2` | `vlm02-live-1` |
|---|---|---|---|---|---|
| Flight passed (#91 pass marks) | **True** | True | pass | False | False |
| Real-time factor mean / minimum | 0.994 / 0.082 | ≥ 0.95 / ≥ 0.8 | FAIL (minimum) | 0.973 / 0.004 | 0.901 / 0.0 |
| GPU memory, whole GPU | 1,341 MB | ≤ 3,686 MB | pass | 1,341 MB | 3,914 MB |
| Memory available (minimum) | 2,379 MB | ≥ 768 MB | pass | 2,538 MB | 1,866 MB |
| Swap growth during the flight | 9 MB | ≤ 256 MB | pass | 6 MB | 114 MB |
| PX4 `battery_status` stale samples | 0 | 0 | pass | 0 | 0 |
| Detector selections per simulated second; skipped; failed | 1.946; 0; 0 | ≥ 1.9; 0; 0 | pass | 1.979; 0; 0 | 1.83; 6; 0 |
| ORB-SLAM3 tracking p95 ratio to `obs02-live-1` | 1.905 (21.1 / 11.1 ms) | ≤ 1.1 | FAIL | 1.681 | 1.462 |
| ORB-SLAM3 extra lost-tracking events; extra dropped frames | 0; −1 | 0; 0 | pass | 0; −1 | 0; 192 |
| Every airborne candidate recorded as a sighting | 79 | = 79 | pass | 82 | 56 |

**The #91 pass marks: all four PASS.**
- **No PX4 failsafe.** The execution completed, landed and disarmed. `offboard_control_signal_lost` was still raised once while armed, with a brief `AUTO_LAND` nav state, but no failsafe became active.
- **Mean RTF over the armed span 0.985.**
- **ORB-SLAM3 keeps up:** 2,917 received = 2,917 processed + 0 + 0 + 0; capture → pose growth −5.9 ms.
- **Memory:** swap growth 283 MB over the run, MemAvailable ≥ 2,379 MB, and **ORB-SLAM3 and the adapter exited 0: no crash** (#151).

**Where the two failing checks come from:**
- **The minimum RTF of 0.082 was outside the flight:** at 22:15:13, 32 s before arming, while the worker was inferring on the pad. In flight, only 2 of 67 one-second samples were below 0.8, both at about 0.58 (22:16:03 and 22:16:49). Two more low samples (0.576 at 22:15:22, 0.551 at 22:21:23) were also outside the flight. The duty cycle shortened and reduced the stalls but did not remove them.
- **ORB-SLAM3's tracking p95 was 21.1 ms, against 11.1 ms in `obs02-live-1`.** That baseline flew at 5 m without the worker, so the ratio mixes the worker's effect with the height change (*Caveat on the baseline*, above). No flight separates the two.

**Alignment:**
- **aligned**, version 15 after re-fits, residual RMS 0.41 m;
- ORB-SLAM3 initialized 6.2 s after takeoff;
- the on-pad altitude glitch did not recur.

**Sightings and annotations:**
- **79 airborne candidates; 62 recorded as sightings.** 17 were excluded by the airborne gate (3 before takeoff, 14 after landing).
- **33 resolved;** 29 `depth_unavailable`.
- **Worker:** 49 requests, from first sightings and periodic frames.
  - 14 completed: 13 `person: yes`, 1 `no`, from the stand-in;
  - 35 skipped: 34 `queue_full`, 1 `stale`; 0 failed, 0 pending;
  - request p50 / p95 10.2 / 12.8 s (the duty cycle lengthens requests, as the diagnosis expected);
  - queue wait p50 / p95 4.3 / 19.1 s; evidence age p50 / p95 15.4 / 29.4 s;
  - process: 36 % of one core, RSS 1.79 GB, GPU allocated / reserved 575 / 674 MB.
- **Binding:**
  - 37 bound to sightings and 7 to frames, 88 states appended;
  - 5 `unbound: no_sighting`: first sightings the airborne gate excluded;
  - periodic frames bound to a sighting: 0.
- **Consistent after restart:** `verify.json` `consistent` (62 observations, 62 estimates, 206 artifacts, 7 frame captures, 0 problems, 0 orphans). `list.json` and `annotations.json` are identical across both read-backs.

**Raw data deleted** after these numbers were taken (owner rule):
- the stereo bag (step 6);
- the detector's frames;
- the depth run's right images and disparities;
- the worker's `images/`;
- the flight ulogs;
- the 8 m zone copy.

## Live results: `vlm02-live-2`, the stand-in re-fly (2026-12-10)

Machine tab, at `b639618` (clean tree), on the reference laptop. It ran under the shared heavy lock, in a loopback-only namespace.
- The steps were *Live steps* with `N=vlm02-live-2`, the SmolVLM-256M weights, and `--settings config/vlm/annotation-live-standin-v1.json`. The approval prompt was replaced by a check that every waypoint is at 8 m.
- The shared ORB-SLAM3 adapter install was rebuilt cleanly from this commit inside the lock.
- Depth from the bag ran as written: this `.venv` has the locked PyYAML through the model extra.

**Order:**
- `model ready in 37.03 s` (development stand-in, not admitted), against 304 s for Gemma;
- the detector subscribed and the worker followed it;
- dispatched 20:59:50, armed 20:59:54, landed and disarmed 21:01:23;
- then the stop, bag depth (378 MB, deleted), ingest, read-backs and gate.

**Gate (`vlm02-gate/gate.md`): FAILED.**

| Check | Value | Limit | Result | `vlm02-live-1` (Gemma) |
|---|---|---|---|---|
| Flight passed (#91 pass marks) | False | True | FAIL | FAIL |
| Real-time factor mean / minimum | 0.973 / **0.004** | ≥ 0.95 / ≥ 0.8 | FAIL (minimum) | 0.901 / 0.0 |
| GPU memory, whole GPU | **1,341 MB** | ≤ 3,686 MB | pass | 3,914 MB |
| Memory available (minimum) | 2,538 MB | ≥ 768 MB | pass | 1,866 MB |
| Swap growth during the flight | 6 MB | ≤ 256 MB | pass | 114 MB |
| PX4 `battery_status` stale samples | 0 | 0 | pass | 0 |
| Detector selections per simulated second; skipped; failed | 1.979; 0; 0 | ≥ 1.9; 0; 0 | pass | 1.83; 6; 0 |
| ORB-SLAM3 tracking p95 ratio to `obs02-live-1` | 1.681 | ≤ 1.1 | FAIL | 1.462 |
| ORB-SLAM3 extra lost-tracking events; extra dropped frames | 0; −1 | 0; 0 | pass | 0; 192 |
| Every airborne candidate recorded as a sighting | 82 | = 82 | pass | 56 |

**The #91 pass marks:**
- **failsafe: FAIL.** The execution completed and landed disarmed. The flight ulog shows a **0.45 s PX4 failsafe** with `offboard_control_signal_lost`: the executor's offboard stream starved during a simulator stall.
- **mean RTF over the armed span 0.897: FAIL.**
- **ORB-SLAM3 keeps up: FAIL.** It processed 1,685 frames, and the node exited **139** again.
- **memory: FAIL**, on the node's exit. Swap grew 141 MB, and MemAvailable stayed ≥ 2,538 MB.

**What happened.**
- **The GPU budget is no longer the problem:** 1,341 MB for the whole GPU (the stand-in reserved 674 MB).
- **The simulator stalled only while the worker was inferring.** From 21:00:11 to 21:01:48 the 1 s real-time factor kept dropping to 0.004–0.05.
  - Unlike `vlm02-live-1`, Gazebo kept using CPU (60–107 % of a core). The machine did not freeze; the simulation stopped advancing.
  - The worker was at about 100 % of a core and inferring on the GPU throughout.
  - Once the worker went idle (from 21:02:17) the real-time factor held at 1.0 for the rest of the run.
  - The likely cause is GPU contention between the worker's inference and Gazebo's camera rendering, which the simulation steps wait on. That is not proven from these samples.
- **ORB-SLAM3 crashed again during those stalls.** Its last output was at 21:00:25, 32 s after arming, as the stalls began. Both worker flights crashed the node mid-flight under stalls; `obs02-live-1`, the same stack without the worker, did not. The crash itself is #91's to diagnose.
- **The on-pad PX4 altitude glitch did not recur.**
  - The model was ready in 37 s, so takeoff came at 90.4 s of simulated time.
  - ORB-SLAM3 initialized 6.3 s later, and the alignment froze **`aligned`**: 201 pairs, version 14 after re-fits, residual RMS 0.46 m.
  - The window rule itself is unchanged: a long wait on the pad could still meet the glitch.

**Sightings and annotations:**
- **82 detector candidates:**
  - 64 recorded as sightings;
  - 18 excluded by the airborne gate (16 before takeoff, 2 after landing);
  - **10 resolved**; unresolved: `depth_unavailable` 38, `pose_not_yet_available` 16 (after the ORB-SLAM3 crash).
- **Worker:** 55 requests, 48 first sightings and 7 periodic.
  - 19 completed: 18 `person: yes`, 1 `no`, from the stand-in;
  - 36 skipped `queue_full`; 0 failed, 0 pending;
  - request p50 / p95 6.7 / 12.9 s; queue wait p50 / p95 3.4 / 22.8 s; evidence age p50 / p95 15.4 / 33.3 s;
  - process: 57 % of one core, RSS 1.83 GB, GPU allocated / reserved 575 / 674 MB.
- **Binding:**
  - 44 bound to sightings and 7 to frames, 102 states appended;
  - 4 `unbound: no_sighting`: first sightings the airborne gate excluded, as designed;
  - periodic frames bound to a sighting: 0.
- **Consistent after restart:** `verify.json` `consistent` (64 observations, 64 estimates, 241 artifacts, 7 frame captures, 0 problems, 0 orphans). `list.json` and `annotations.json` are identical across both read-backs.

**Raw data deleted** after these numbers were taken (owner rule):
- the stereo bag (step 6);
- the detector's frames;
- the depth run's right images and disparities;
- the worker's `images/`;
- the flight ulogs;
- the 8 m zone copy.

## Stall diagnosis after `vlm02-live-2` (offline, no flight)

From the flight's own records (`resources.jsonl`, `timeline.jsonl`, `ulog-assessment.json`, the kernel log) and controlled probes under the heavy lock. Data: `data/investigations/vlm02-stall/` (git-ignored); probes: `experiments/evaluation/vlm02_stall/`.

1. **The stall is real, not a clock artefact.**
   - The gate's real-time factor is Gazebo's own (`/world/<world>/stats`, steady clock), not the sampler's wall clock.
   - The resource sampler's rows do show a 3 s gap about every 34 s. That is WSL's wall-clock step (the sampler stamps rows with `time.time()`). Those gaps continue after landing with a real-time factor of 1.0, and they change neither the RTF values nor the gate's swap growth (both sides use the same wall clock).
   - Independent confirmation: PX4's flight ulog had **10.4 s of logger dropouts** and the `offboard_control_signal_lost` failsafe (the executor's setpoints stopped arriving). The real-time factor fell to 0.004–0.05 several times between 21:00:11 and 21:01:48, inside the 84 s armed span.
2. **It happens only while the worker is describing, and it is not CPU starvation.**
   - Of 405 sampler rows, the 16 with a real-time factor below 0.8 all fall inside inference windows (146 rows). The 259 rows outside inference have none. `obs02-live-1` (the same stack without the worker) had none, and nor had the four accepted #100 recordings (stereo recording, no worker; minimum 0.75–0.99). The rejected #100 recordings' IMU gaps came without any RTF dip, so they are a different problem.
   - During the stalls the machine was **not saturated**: 45–60 % of the 8 vCPUs busy. The worker used about one core (80–115 %), and Gazebo's own CPU *fell* (to 19 % at 21:00:33), so it was waiting, not competing. GPU memory was 1.3 GB.
   - Offline, the worker beside CPU-timer, CPU-throughput and CUDA probes (`contention_probe.py`, 60 s each) barely moved them: timer lateness p99 0.18 ms alone against 0.42 ms with the worker, and the worst 100 ms of compute at 0.82 against 0.68 of the median. Capping torch at 2 threads under `nice 10` changed nothing measurable (0.19 ms, 0.70). **Capping CPU threads is not the fix.**
3. **ORB-SLAM3 crashed during the first stall in both flights** (`journalctl -k`).
   - `vlm02-live-2`: a segfault at 21:00:26 in libc on a bad pointer, 33 s after arming.
   - `vlm02-live-1`: a segfault at 19:06:44 in `ORB_SLAM3::Tracking::PredictStateIMU()` on a null pointer (resolved with `addr2line`).
   - ORB-SLAM3 does not survive the input gap a stall causes. That is #91's/#99's robustness, not this issue's code.
4. **The contention is the GPU shared with Gazebo's camera rendering.** A headless render probe (`make_render_world.py`, `render_probe.sh`) runs `argus_flood` with a static copy of the rig's two 640 × 480, 20 Hz cameras and no PX4, and measures simulated time over wall time in 1 s windows (60 s each):

| Beside the render probe | Mean sim/wall | 1 s windows below 0.8 | Stand-in request time p50 |
|---|---|---|---|
| nothing (three runs) | 0.948, 0.917, 0.942 | 0.5 %, 11.9 %, 0 % | – |
| the stand-in on CUDA, as flown | **0.848** | **22.9 %** | 5.6 s |
| the stand-in on CUDA, `--gpu-duty 0.5` | **0.926** | **6.8 %** | 13.5 s |
| the stand-in on CPU, 2 threads, `nice 10` | 0.799 | 75 % | over 60 s (`failed: timeout`) |

   The GPU worker costs Gazebo's rendering about 10 % of its rate. A 50 % GPU duty cycle (the adapter pauses between forward passes) recovers most of that, at twice the request time. On the CPU it is worse, and too slow for the 60 s limit. The multi-second freezes themselves were **not** reproduced offline: they appear only with the whole stack (PX4, the bridges, ORB-SLAM3, the detector and the bag) near its limits. The likeliest mechanism is GPU time-slicing under WSL between back-to-back CUDA work and Gazebo's rendering. It is not proven.

**Fix (committed `aef09d4`, controlled tests):** `argus-vlm annotate --gpu-duty F` (a GPU duty cycle in the model adapter, never pausing past a request's deadline), `--cpu-threads N` and `--nice N`. The applied limits are recorded in the run's manifest. **Recommended for a re-fly** (owner's decision; no flight was run): the stand-in with `--gpu-duty 0.5` (measured above); `--cpu-threads 2 --nice 10` are harmless but showed no effect. Expect requests of about 13 s and more `queue_full` skips. Even then the freezes may recur, and ORB-SLAM3's crash under an input gap needs its own fix (#91/#99).

## Live results: `vlm02-live-1`, the Gemma finding (2026-12-10)

`vlm02-live-1`, machine tab, at `da2b7aa` (clean tree), on the reference laptop (8 GB WSL2, RTX 3050 4 GB). It ran under the shared heavy lock, in a loopback-only namespace, following *Live steps* with the approval prompt replaced by a check that every waypoint is at 8 m.
- The shared ORB-SLAM3 adapter install was rebuilt cleanly from this commit inside the lock.
- Two attempts stopped before any flight and are not used. The first rebuild failed on a stale CMake cache that pointed at the removed #91 worktree. The second found a leftover executor from the machine tab's #97 session.

**Order:**
- the stack and ORB-SLAM3 started;
- the worker said `model ready in 304.17 s` (development model, not admitted), mostly the 10 GB weight hash from D:;
- the detector subscribed and the worker followed it;
- the 8 m perimeter sweep was dispatched at 19:06:10, armed 19:06:16, and landed and disarmed at 19:08:38;
- then the stop, depth from the 358 MB stereo bag (deleted afterwards), ingest, read-backs and gate.

**Depth from the bag ran without the PyYAML workaround.** `rosbag2_py` needs `yaml`, and #147 adds PyYAML for venvs that lack it. This worktree's `.venv` is synced with `--extra model`, which already installs the locked PyYAML 6.0.4 (required by transformers, accelerate and huggingface-hub). So `argus-depth bag` ran as written: 299 of 299 captures processed, 0 skipped, 1 left image missing from the bag. A venv synced without the model extra needs #147's fix, or the system `yaml` on `PYTHONPATH`.

**Gate (`vlm02-gate/gate.md`): FAILED.**

| Check | Value | Limit | Result |
|---|---|---|---|
| Flight passed (#91 pass marks) | False | True | FAIL |
| Real-time factor mean / minimum | 0.901 / 0.0 | ≥ 0.95 / ≥ 0.8 | FAIL |
| GPU memory, whole GPU | 3,914 MB | ≤ 3,686 MB | FAIL |
| Memory available (minimum) | 1,866 MB | ≥ 768 MB | pass |
| Swap growth during the flight | 114 MB | ≤ 256 MB | pass |
| PX4 `battery_status` stale samples | 0 | 0 | pass |
| Detector selections per simulated second; skipped; failed | 1.83; 6; 0 | ≥ 1.9; 0; 0 | FAIL |
| ORB-SLAM3 tracking p95 ratio to `obs02-live-1` | 1.462 | ≤ 1.1 | FAIL |
| ORB-SLAM3 extra lost-tracking events; extra dropped frames | 0; 192 | 0; 0 | FAIL (frames) |
| Every airborne candidate recorded as a sighting | 56 | = 56 | pass |

**The #91 pass marks** (`slm01.py pass-marks`):
- no PX4 failsafe: **pass**. The execution completed and landed disarmed, and the ulog has no failsafe or termination.
- mean RTF over the armed span 0.727: **fail**.
- ORB-SLAM3 keeps up: **fail**. It processed 6,472 frames and dropped 196, and the node exited **139 (segfault)**.
- memory: **fail**, on the node's exit. Swap grew 632 MB over the run (under 1 GB), and MemAvailable stayed ≥ 1,866 MB.

**What happened.**
- **Whole-machine stalls.** The resource sampler shows two stalls: about 19:06:50–19:07:20 and about 19:08:10–19:08:20.
  - Gazebo, the detector and the worker all fell to near 0 % CPU, and the sampler itself missed rows.
  - The real-time factor dropped to 0.02–0.05.
  - Throughout, the whole GPU was at 3.8 GB of its 4 GB: Gemma reserved 3,150 MB, beside the detector and Gazebo's camera rendering.
  - The stalls began while the worker was describing (about 110 % CPU). GPU memory paging under WSL is the likely cause. It is not proven from these samples.
- **ORB-SLAM3 crashed during the first stall.** Its last output was at 19:06:43, 33 s after dispatch, during the climb. The adapter kept running and exited 0; the node exited 139.
- **The alignment froze `alignment_missing` before the flight.** PX4's local position jumped to 1.36 m up at 172 s simulated time while the vehicle sat disarmed on the pad, and fell back to about 0 m. The shared window rule (#91/#99, `alignment.py`) takes the first reference 0.5 m above the first as takeoff. It took that glitch as takeoff at 169.9 s, the 30 s initialization deadline passed at 199.9 s, and it froze `alignment_missing`. The real takeoff was at about 350 s. The 5-minute model load kept the vehicle on the pad long enough for the glitch to land inside the window. A takeoff from armed state or land detection, not an altitude threshold, would avoid this.

**Never-blocks evidence that held:**
- every airborne detector candidate became a sighting (56 of 56, none excluded);
- PX4 flew the mission without a failsafe;
- the sightings were stored whether or not the VLM answered.

**Sightings and annotations** (`vlm02-ingest.json`, `vlm02-readback-*`):
- **56 sightings, 0 resolved:** `depth_unavailable` 44, `alignment_missing` 9, `pose_not_yet_available` 3.
- **Worker:** 31 requests (26 first sightings, 5 periodic frames).
  - 11 completed, all with `person: unclear` from the development model;
  - 20 skipped: 14 `queue_full`, 6 `stale`; 0 failed, 0 left pending;
  - request p50 / p95 14.2 / 38.3 s; queue wait p50 / p95 7.7 / 34.1 s; evidence age p50 / p95 28.7 / 59.8 s;
  - process: 52 % of one core, RSS 3.07 GB, GPU allocated / reserved 2,394 / 3,150 MB.
- **Binding:** 26 bound to sightings, 5 to frames, 62 states appended. Periodic frames bound to a sighting: 0. Every state is inspectable in `annotations.json` and `report.md`.
- **Consistent after restart:** `verify.json` `consistent` (56 observations, 56 estimates, 145 artifacts, 5 frame captures, 0 problems, 0 orphans). `list.json` and `annotations.json` are identical across both read-backs.

**Raw data deleted** after these numbers were taken (owner rule):
- the stereo bag (step 6);
- the detector's frames;
- the depth run's right images and disparities;
- the worker's `images/`;
- the flight ulog;
- the 8 m zone copy.

The bound crops stay as managed copies under `vlm02-live-1/backend/data/observations/`.

## Owner decisions

The owner decided on 2026-12-10 ([amendment on #94](https://github.com/Pandannnnn/ARGUS/issues/94)):
1. **Swap:** judged as growth during the flight (the armed span), ≤ 256 MB, not absolute use. The laptop holds about 784 MB of idle swap from earlier runs. `vlm02.py gate` reads it from the sampler's `resources.jsonl` against the flight's `timeline.jsonl` (`obs02-live-1`: 5 MB).
2. **GPU memory:** if the flight exceeds #93's 3,686 MB limit and every other check passes, the excess is an **accepted limit of the development-sample model**; the gate reports exactly that verdict, not a pass. M3's trained model must meet the limit. (With Gemma: about 3.26 GB for the worker alone plus about 0.56 GB for the detector; `vlm02-live-1` reached 3,914 MB and failed more than this check. With the stand-in: about 0.78 GB plus 0.56 GB.)
3. **Contract fields (provisional `SemanticAnnotation`):** accepted: a failed annotation keeps `raw_output`, and every annotation carries `admitted`.
4. **Flight height:** the live flight flies the survey at 8 m.
5. **Re-fly with a stand-in** (after `vlm02-live-1` failed; [decision on #94](https://github.com/Pandannnnn/ARGUS/issues/94)): the live never-blocks check is re-flown **once** with SmolVLM-256M in the same forced-valid v3 form, labelled "development stand-in, not admitted". Gemma 4 E2B stays the development sample for offline and replay use and demos; `vlm02-live-1` stays recorded as the finding that Gemma cannot run live beside the simulator on this laptop. Everything else is unchanged: 8 m, the gate limits, swap growth and the GPU-only rule.

6. **Merge with the criterion unmet** (after `vlm02-live-2`'s diagnosis): one re-fly with `--gpu-duty 0.5` (`vlm02-live-3`); if it still failed the gate, #94 merges with the live "never blocks" criterion recorded as **unmet on this laptop**. The machinery is proven by the controlled tests, the real-inference replays and the offline measurements, and it is revisited with M3's trained model or new hardware. ORB-SLAM3's segfault on input gaps goes to a new issue: #151. `vlm02-live-3` failed two checks (RTF minimum 0.082, tracking p95 ratio 1.905), so this applies.

Other notes:
- **Re-base:** #92 moved to `3b4fd61` (post-flight bag depth, airborne-only ingest); it is merged into this branch and the live steps follow it.
- **Migration number:** `0014_frame_annotations`, after #97's `0013_runtime_reports` (main merged in). It was `0013_frame_annotations` when the three live flights ran, so their flight databases are at that revision; the merged code refuses to open them ("unknown revision"), and their JSON read-backs, ingest summaries and gate files are the record.

## Limits

- Controlled checks are not model or flight evidence. The replays show real inference and real states, but on a finished recording without the simulator, SLAM or detector running. **"Never blocks SLAM and the simulator" is unmet live on this laptop:** three flights failed the gate, improving from Gemma to the stand-in at 50 % GPU duty but not passing. It is revisited with M3's trained model or new hardware.
- The ORB-SLAM3 tracking comparison uses `obs02-live-1` (5 m, no worker) as its baseline; no 8 m flight without the worker exists, so the height's share of the 1.91× ratio is unknown.
- ORB-SLAM3 segfaults on an input gap (#151); `vlm02-live-3` did not crash, but nothing here fixes it.
- The development sample's answers are not evaluated and are never evidence of VLM quality.
- Binding is post-flight (#92's ingest). Live attaching during the flight is #95.
- At about 11 s per request, the queue of 4 skips most first sightings when candidates arrive every second or two (31 of 39 in the replay), and periodic frames rarely run. That is the contract's bounded behaviour, recorded, not hidden.
