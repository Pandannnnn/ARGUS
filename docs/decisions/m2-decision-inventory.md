# M2 owner-decision inventory

Compiled on 2026-12-11 for [#170 (ADR reconciliation)](https://github.com/Pandannnnn/ARGUS/issues/170). It lists every owner decision recorded for the M2 work, and, kept distinct, the choices agents took under the owner's AFK rule (take the Recommended option and log it):
- issues #83–#101, #126 (survey patterns), #147 (stereo matcher v2) and #151 (ORB-SLAM3 input gaps): grill outcomes, approvals, amendments and owner notes, in the issue bodies and comments;
- their evidence files in [`docs/evidence/`](../evidence/);
- the agents' AFK decision log, quoted in [AFK decision log](#afk-decision-log) below.

This records decisions; it re-decides none. Each decision has one row, under the issue that made it. A decision repeated in several places (an issue comment, its evidence file and the AFK log) keeps one row, with the other places named.

## Classification

- **Architecture:** the decision changes or adds a rule that an ADR, [`docs/architecture.md`](../architecture.md) or [`docs/slam-interface.md`](../slam-interface.md) states, or leaves wrong or silent where later work must follow it. Each one is now recorded in an ADR (see [ADR changes](#adr-changes)).
- **Implementation:** a value, tool, evidence step, process or scope choice inside an issue, which the existing architecture already permits. It stays in its issue and evidence; the *Notes* column names the ADR it works within where that is useful.

## Counts

| | Decisions |
|---|---|
| **Total** | **169** |
| Architecture | 20 |
| Implementation | 149 |
| of which AFK choices (agents, under the owner's rule; not owner decisions) | 17: D134–D138, D158–D169 (all implementation) |

The 169 count every settled grill item, amendment, owner note and AFK choice. The 17 AFK choices were made by agents under the owner's rule, not by the owner; none is architecture-level, so every ADR change below rests on an owner decision. Rows that also cite the AFK log because the owner answered a logged question (D039, D040, D045, D107, D112, D117) are owner decisions. #170's own description counted 43 decisions in the evidence files' *owner decisions* sections; all of them are included here. Rows marked "superseded" are kept to show the history.

## ADR changes

| Decisions | Recorded in |
|---|---|
| D054, D057, D059 (the startup window and the alignment re-fit) | [ADR 0026](../adr/0026-causal-pose-history-and-initialization.md), *Amended (2026-12-10)*; [SLAM interface](../slam-interface.md), [architecture](../architecture.md), [spatial memory](../spatial-memory.md) and [experiment plan](../experiment-plan.md) wording |
| D102, D116 (ORB-SLAM3 admitted, VINS-Fusion not admitted in this scene) | [ADR 0025](../adr/0025-visual-inertial-pipeline-comparison.md), *Amended (2026-12-10)*; [architecture](../architecture.md) |
| D035, D039, D148 (the person reference and the frozen depth rule, v1 then v2) | [ADR 0010](../adr/0010-flood-sensing-and-metric-projection.md), *Amended (2026-12-06 to 2026-12-10)* |
| D066, D097 (depth after the flight, joining later as a new estimate version) | [ADR 0010](../adr/0010-flood-sensing-and-metric-projection.md), same section; [architecture](../architecture.md) |
| D067 (only airborne candidates become sightings) | [ADR 0010](../adr/0010-flood-sensing-and-metric-projection.md), same section |
| D044, D157 (raw recordings pruned after checks; raw data deleted when done) | [ADR 0027](../adr/0027-replay-first-controlled-experiments.md), *Amended (2026-12-05 to 2026-12-10)* |
| D118 (sealed evaluator-only true-path sidecar) | [ADR 0027](../adr/0027-replay-first-controlled-experiments.md), same section |
| D076 (none admitted; quantization and constrained decoding allowed) | [ADR 0018](../adr/0018-required-vlm-and-fine-tuning.md), *Amended (2026-12-10)* |
| D077, D088, D089, D091, D092 (the non-admitted development sample and live stand-in, labelling, GPU duty cycle, unmet live criterion, admission limit) | new [ADR 0028](../adr/0028-non-admitted-development-vlms.md); [architecture](../architecture.md) |

ADR 0020 is not changed here: #162 (after-landing VLM catch-up) amends it in its own PR. Depth timing is recorded in ADR 0010 instead, with a note on ADR 0020's "capture ... depth evidence immediately".

## Inventory

### #83 (M2-FLD01, flood scenario)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D001 | A new versioned flood-scene generator; the M1 world `argus_flood` stays as it is | 2026-11-25 | [grill][83-grill] | Implementation | |
| D002 | Buildings, trees and people are solid; water is a visual surface, no fluid physics | 2026-11-25 | [grill][83-grill] | Implementation | within ADR 0010 |
| D003 | Each scene declares a minimum safe altitude (tallest object + about 3 m), enforced by Missions' route validation | 2026-11-25 | [grill][83-grill] | Implementation | within ADR 0003 |
| D004 | Openly licensed Gazebo Fuel people, pinned, downloaded at build time, not committed | 2026-11-25 | [grill][83-grill] | Implementation | |
| D005 | Two development layouts with paired texture/visibility/occlusion variants, plus one sealed evaluation layout | 2026-11-25 | [grill][83-grill] | Implementation | within ADR 0015/0027 |
| D006 | Answer keys in an evaluator-only folder, CI-guarded, never given to runs | 2026-11-25 | [grill][83-grill] | Implementation | within ADR 0008 |
| D007 | Search areas of about 50 × 50 m | 2026-11-25 | [grill][83-grill] | Implementation | |
| D008 | The visibility variant is overcast/low light instead of haze (Gazebo Harmonic has no fog) | 2026-11-26 | [amendment][83-amend], [M2-FLD01](../evidence/m2-fld01.md) | Implementation | ADR 0027 names only a visibility challenge |
| D009 | Pinned Fuel assets are prepared at Docker image build time; the unpinned SubT include is removed | 2026-11-26 | [M2-FLD01](../evidence/m2-fld01.md) (owner-confirmed review decision) | Implementation | within ADR 0024 |

### #84 (M2-OBS01, observation and pose-history contracts)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D010 | One canonical strict Pydantic definition in `packages/contracts/`, with JSON Schema and fixtures; ROS types, if needed, are 1:1 mirrors | 2026-11-25 | [grill][84-grill] | Implementation | |
| D011 | Correction batches are `complete` or `incremental`; an incremental batch without its predecessor is held, never applied | 2026-11-25 | [grill][84-grill] | Implementation | detail of the SLAM interface's revision/predecessor rule |
| D012 | Pose and observation contracts are final; VLM annotation contracts provisional until #93/#94 | 2026-11-25 | [grill][84-grill] | Implementation | |
| D013 | Conventions: ENU/FLU/optical frames, `x, y, z, w` quaternions, nanosecond simulation time, PX4 NED/FRD converted at the adapter; structured capture-pose IDs; one closed list of error states | 2026-11-25 | [grill][84-grill] | Implementation | within the SLAM interface |

### #85 (M2-RES01, hardware and compute envelope)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D014 | The owner's laptop (Ryzen 7 6800H, 15.2 GB, RTX 3050 Laptop 4 GB) is the M2 reference machine; the Mac is development only; a hardware change is a new profile | 2026-11-25 | [grill][85-grill], [M2-RES01](../evidence/m2-res01.md) | Implementation | within ADR 0027 |
| D015 | WSL2 limits raised to 8 processors / 8 GB; every measurement records them; heavy apps closed | 2026-11-25 | [grill][85-grill] | Implementation | |
| D016 | Measure natively in WSL first; Docker with GPU passthrough later | 2026-11-25 | [grill][85-grill] | Implementation | within ADR 0024 |
| D017 | Gazebo rendering pinned to the NVIDIA GPU; the AMD iGPU is the fallback | 2026-11-25 | [grill][85-grill] | Implementation | |
| D018 | An ARGUS resource sampler writes `resources.jsonl` at about 1 Hz on every SITL run | 2026-11-25 | [grill][85-grill] | Implementation | |
| D019 | The provisional baseline is accepted with Discord left open, as recorded | 2026-11-26 | [M2-RES01](../evidence/m2-res01.md) | Implementation | |

### #86 (M2-CAM01, stereo and IMU sensing)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D020 | Starting rig: two RGB cameras, 640 × 480, 20 fps, 90° HFOV, 25 cm baseline, forward and 45° down, mild noise; provisional until frozen | 2026-11-25 | [grill][86-grill] | Implementation | within ADR 0010 |
| D021 | A dedicated 200 Hz Gazebo IMU on the camera mount; PX4's IMU stays for flight only | 2026-11-25 | [grill][86-grill] | Implementation | within ADR 0008/0010 |
| D022 | Calibration taken from the model, then verified with a checkerboard scene and OpenCV | 2026-11-25 | [grill][86-grill] | Implementation | |
| D023 | A new repository model `x500_stereo`; PX4's pinned files untouched | 2026-11-25 | [grill][86-grill] | Implementation | |
| D024 | Vision cones on a GUI-only visibility layer (owner request) | 2026-11-25 | [grill][86-grill] | Implementation | |

### #87 (M2-DET01, pretrained person detection)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D025 | Pilot the pretrained `PekingU/rtdetr_r18vd`, person-only, pinned, no hosted inference or training | 2026-12-02 | [grill][87-grill] | Implementation | within ADR 0018 |
| D026 | Two selected frames per simulated second on a fixed sensor-time schedule, independent of SLAM keyframes | 2026-12-02 | [grill][87-grill] | Implementation | applies the SLAM interface's sensor-time policy |
| D027 | Favour recall in the first pilot; select one common versioned threshold configuration | 2026-12-02 | [grill][87-grill] | Implementation | |
| D028 | Heights: each layout's minimum safe altitude (12 / 10 m) and 6 m above it (18 / 16 m) | 2026-12-05 | [amendment][87-amend] Q1 | Implementation | |
| D029 | Frame sets from the rig at fixed poses; live spot checks after #97 | 2026-12-05 | [amendment][87-amend] Q2 | Implementation | |
| D030 | Hand-label a development reference set, sweep thresholds once, freeze one config; `flood-eval-a` never used for tuning | 2026-12-05 | [amendment][87-amend] Q3 | Implementation | |
| D031 | Reference labels: 32 frames by a fixed rule, drafted by an agent from the images only, checked by the owner | 2026-12-06 | [decisions][87-dec] | Implementation | |
| D032 | Candidate threshold 0.10 (`rtdetr-r18vd-pilot-v2`) | 2026-12-06 | [decisions][87-dec], [M2-DET01](../evidence/m2-det01.md) | Implementation | |
| D033 | People in the water are outside #87; tracked in #138 | 2026-12-06 | [decisions][87-dec] | Implementation | |
| D034 | No empty views in the reference set: accepted as a limit, measured in later live spot checks | 2026-12-06 | [decision][87-empty] | Implementation | |

### #88 (M2-DPT01, common stereo depth)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D035 | The person reference is a supported visible person-surface point, not a foot, support point or body centre; height kept, horizontal used for revisits | 2026-12-02 | [grill][88-grill], [M2-DPT01](../evidence/m2-dpt01.md) | **Architecture** | closes ADR 0010's pilot gate: ADR 0010 amended |
| D036 | One common CPU OpenCV StereoSGBM procedure, independent of SLAM; no depth from an estimator's map | 2026-12-02 | [grill][88-grill] | Implementation | applies ADR 0010 |
| D037 | A fixed versioned rule picks an actual supported sample; ambiguous, invalid or missing depth stays unresolved | 2026-12-02 | [grill][88-grill] | Implementation | applies ADR 0010 |
| D038 | A learned stereo model needs a separately agreed scope | 2026-12-02 | [grill][88-grill] | Implementation | |
| D039 | `sgbm-pilot-v1` and `supported-core-mode/v1` frozen before held-out evaluation; a change needs a new config ID and an owner decision | 2026-12-06 | [decision][88-review], [M2-DPT01](../evidence/m2-dpt01.md), AFK log 2026-12-06 | **Architecture** | ADR 0010 amended |
| D040 | About 16 % of live pairs lost to the Python receive rate: accepted for now | 2026-12-06 | [decision][88-review], AFK log 2026-12-06 | Implementation | |

### #89 (M5-REP01, raw recording and replay)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D041 | Standalone record/verify/replay CLI; allowlisted inputs; 1× baseline playback; bounded buffering that fails explicitly | 2026-12-02 | [grill][89-grill] | Implementation | within ADR 0027 |
| D042 | Acceptance checks for every recording: (a) PX4 failsafes, (b) no freeze (gap ≤ 0.5 s, mean RTF ≥ 0.9), (c) stop after landing; the capture window; failed recordings kept; stop-and-return | 2026-12-05 | [amendment][89-amend] | Implementation | |
| D043 | Storage on disk only, lossless zstd chunks; RAM capture removed; a 5 GB free-space guard and 2 GB default cap | 2026-12-05 | [decision][89-storage], [M5-REP01](../evidence/m5-rep01.md) | Implementation | supersedes the AFK RAM-capture choices (D158, D159) |
| D044 | Retention: once verified, replayed twice and compared, a recording's bag is pruned; the manifest with every message's hash, the index and the results stay; pruned archives are refused | 2026-12-05 | [decision][89-storage], [M5-REP01](../evidence/m5-rep01.md) | **Architecture** | ADR 0027 amended |
| D045 | Check (b) measures against a step-corrected wall clock; thresholds unchanged | 2026-12-06 | [decision][89-clock], AFK log 2026-12-06 | Implementation | |
| D046 | Docker evidence is the in-process consumer; the ROS consumer in Docker is #136 | 2026-12-06 | [decision][89-clock] | Implementation | |

### #90 (M3-ORB01, ORB-SLAM3 feasibility)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D047 | ROS 2 Jazzy, pinned headless build, small patches; a change to the ROS distribution, sensor inputs or pose contract returns to the owner | 2026-12-05 | [issue body][90] | Implementation | within ADR 0025 |
| D048 | Start with a #89 recording; one extra development recording allowed; record the blocker if no correction is shown | 2026-12-05 | [issue body][90] | Implementation | |

### #91 (M2-SLM01, ORB-SLAM3 integration)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D049 | Inputs: #89 recordings and one live SITL flight | 2026-12-06 | [grill][91-grill] | Implementation | |
| D050 | The loop example flies #126's perimeter sweep; no loop closure is faked | 2026-12-06 | [grill][91-grill] | Implementation | |
| D051 | Transport: ROS 2 topics through an ARGUS message package plus an append-only JSON-lines log per run | 2026-12-06 | [grill][91-grill] | Implementation | already in the SLAM interface (*Transport*) |
| D052 | Live pass marks (no failsafe, RTF ≥ 0.9, keeps up, no memory crisis), with limits: delay growth < 50 ms, swap growth < 1 GB, ≥ 256 MB available, clean exits | 2026-12-06 | [grill][91-grill], [amendment][91-a1206], [M2-SLM01](../evidence/m2-slm01.md) | Implementation | |
| D053 | Tracking loss shown with a derived 3–5 s camera-blackout replay, labelled as a fault test | 2026-12-06 | [grill][91-grill] | Implementation | |
| D054 | Startup alignment window: the first 10 s after the estimator's IMU initialization; no alignment if not initialized within 30 s of takeoff (replaces "initialization to the end of the climb") | 2026-12-06 | [amendment][91-a1206], [#99][99-a1206], [M2-SLM01](../evidence/m2-slm01.md) | **Architecture** | superseded in part by D057; ADR 0026 amended |
| D055 | A 3–5 s blackout is reported as a loss, bridged by the IMU, and recovers in the same map: accepted | 2026-12-06 | [amendment][91-a1206] | Implementation | consistent with ADR 0026 |
| D056 | Live evidence from two flights: a recording flight, then a live one | 2026-12-06 | [amendment][91-a1206] | Implementation | |
| D057 | The window starts at the later of IMU initialization and takeoff (10 s, 30 s deadline) | 2026-12-10 | [#91][91-a1210], [#99][99-a1210], [M2-VIN01](../evidence/m2-vin01.md) | **Architecture** | ADR 0026 amended |
| D058 | One loop-friendly two-lap recording, replayed by both estimators; no loop closure is a finding | 2026-12-10 | [#91][91-a1210], [#99][99-a1210] | Implementation | |
| D059 | Whenever a revision batch corrects poses inside the startup window, the alignment is re-fitted from the same window and references as a new version linked to that revision; earlier projections stay | 2026-12-10 | [#91][91-refit], [#99][99-refit], [M2-SLM01](../evidence/m2-slm01.md) | **Architecture** | ADR 0026 amended; SLAM interface, architecture, spatial memory, experiment plan |

### #92 (M2-OBS02, person observations)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D060 | One live run traced from box through depth and pose to the estimate; analytical and controlled failure tests; store immediately, attach a controlled late annotation | 2026-12-05 | [issue body][92] | Implementation | |
| D061 | `Observation.right_image` may be absent only when depth is unavailable | 2026-12-10 | [decisions][92-impl], [M2-OBS02](../evidence/m2-obs02.md) | Implementation | |
| D062 | The live run flies `argus_flood` rather than waiting for #97 | 2026-12-10 | [decisions][92-impl] | Implementation | |
| D063 | Sightings ingested from run folders after the flight; live streaming is #95 | 2026-12-10 | [decisions][92-impl] | Implementation | live sync added by #95 (D093) |
| D064 | One unresolved reason, in the order depth, pose/tracking/session, alignment; initializing poses unresolved, degraded poses resolve with their quality | 2026-12-10 | [decisions][92-impl] | Implementation | within ADR 0012 |
| D065 | The BA 2 alignment drift is fixed in #91/#99 by the re-fit; #92 uses it once it lands | 2026-12-10 | [decisions][92-impl] | Implementation | the rule itself is D059 |
| D066 | Live-run depth is computed after the flight from a recording of both stereo topics; the recording is deleted after use | 2026-12-10 | [decisions][92-depth], [M2-OBS02](../evidence/m2-obs02.md) | **Architecture** | ADR 0010 amended |
| D067 | Only airborne candidates become sightings; the window comes from PX4 local position | 2026-12-10 | [decisions][92-depth], [M2-OBS02](../evidence/m2-obs02.md) | **Architecture** | ADR 0010 amended (refines ADR 0012) |
| D068 | The detector threshold stays 0.10; false positives are filtered later (#103) | 2026-12-10 | [decisions][92-depth] | Implementation | |
| D069 | Person-search flights fly at 8 m; SLAM evidence flights stay at 5 m | 2026-12-10 | [#92][92-depth], [#94][94-8m], [#101][101-8m] | Implementation | |
| D070 | Left-band padding and the search-ceiling guard go to a new issue (#147) | 2026-12-10 | [decisions][92-depth] | Implementation | |

### #93 (M2-VLM01, pretrained VLM admission)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D071 | Screen SmolVLM2-500M and SmolVLM-256M on the same reviewed pairs; 256M first if comparable; admit one only after quality and live gates | 2026-12-05 | [issue body][93] | Implementation | applies ADR 0018 |
| D072 | The owner-checked 40 pairs are the references; screening criteria frozen as proposed, including 0 prohibited claims | 2026-12-06 | [decisions][93-crit], [M2-VLM01](../evidence/m2-vlm01.md) | Implementation | |
| D073 | The live coexistence test waits for #91 | 2026-12-06 | [decisions][93-crit] | Implementation | |
| D074 | Screen one stronger checkpoint, MiniCPM-V 4.6, on the same pairs and criteria | 2026-12-06 | [decision][93-minicpm] | Implementation | |
| D075 | Fix the reply form with a pilot-only ablation, then re-screen all three | 2026-12-06 | [decision][93-form] | Implementation | |
| D076 | Screen Qwen3.5-2B and Gemma 4 E2B with quantization allowed to fit 4 GB and constrained decoding; if both fail, #93 closes "none admitted" and the VLM comes from M3 (#108–#110) | 2026-12-10 | [decision][93-r3], [closure][93-close], [M2-VLM01](../evidence/m2-vlm01.md) | **Architecture** | ADR 0018 amended |

### #94 (M2-VLM02, bounded asynchronous annotations)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D077 | Gemma 4 E2B (4-bit NF4, forced-valid) is a non-admitted development sample; outputs labelled, never evidence of quality or used for decisions | 2026-12-10 | [owner note][94-dev], [grill][94-grill] | **Architecture** | new ADR 0028 |
| D078 | Request kinds: first sightings and periodic frames; a re-inspection kind exists with no M2 trigger | 2026-12-10 | [grill][94-grill] | Implementation | |
| D079 | Per-UAV queue of at most 4 waiting; priority first sighting, re-inspection, periodic; a full queue skips the oldest lowest-priority request as `queue_full` | 2026-12-10 | [grill][94-grill] | Implementation | within ADR 0019/0020 |
| D080 | Waited > 30 s: `skipped: stale`; inference > 60 s: `failed: timeout` | 2026-12-10 | [grill][94-grill] | Implementation | |
| D081 | The live "never blocks" gate reuses #93's limits; the VLM's own latency is recorded, not gated | 2026-12-10 | [grill][94-grill] | Implementation | |
| D082 | Each frame's highest-confidence candidate becomes a first-sighting request; no identity guessing before M3 | 2026-12-10 | [grill][94-grill] | Implementation | |
| D083 | A periodic frame every 30 s is stored against the frame only and never creates a sighting | 2026-12-10 | [grill][94-grill] | Implementation | consistent with ADR 0020 |
| D084 | Results written to the run folder, bound to sightings at ingest; live binding is #95 | 2026-12-10 | [grill][94-grill] | Implementation | |
| D085 | States through the API and CLI, plus a read-only dashboard Sightings list labelled "development model" | 2026-12-10 | [grill][94-grill] | Implementation | |
| D086 | The model loads before mission approval; a load failure or crash makes requests `failed: model_unavailable`, with no restart in flight | 2026-12-10 | [grill][94-grill] | Implementation | |
| D087 | Swap is judged as growth during the flight, ≤ 256 MB | 2026-12-10 | [decisions][94-live], [M2-VLM02](../evidence/m2-vlm02.md) | Implementation | |
| D088 | A GPU excess with every other check passing is an accepted limit of the development sample; M3's trained model must meet the limit to be admitted | 2026-12-10 | [decisions][94-live], [M2-VLM02](../evidence/m2-vlm02.md) | **Architecture** | new ADR 0028 |
| D089 | Every annotation carries `admitted`; a failed one keeps `raw_output` | 2026-12-10 | [decisions][94-live], [M2-VLM02](../evidence/m2-vlm02.md) | **Architecture** | new ADR 0028 |
| D090 | The live flight flies the survey at 8 m | 2026-12-10 | [decisions][94-live] | Implementation | instance of D069 |
| D091 | Re-fly the live check with the SmolVLM-256M stand-in (forced-valid v3), "development stand-in, not admitted"; Gemma stays the sample for offline, replay and demos | 2026-12-10 | [decision][94-standin], [M2-VLM02](../evidence/m2-vlm02.md) | **Architecture** | new ADR 0028 |
| D092 | One re-fly with `--gpu-duty 0.5`; if it still fails, merge with the live criterion unmet on this laptop; the ORB-SLAM3 segfault goes to a new issue (#151) | 2026-12-10 | [decision][94-duty], [M2-VLM02](../evidence/m2-vlm02.md) | **Architecture** | new ADR 0028 |

### #95 (M2-SYN01, single-UAV synchronization)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D093 | An observation journal in the existing per-UAV executor, uploading sequence-numbered idempotent batches with durable contiguous acknowledgements; #92's ingest stays as a backup | 2026-12-10 | [grill][95-grill], [M2-SYN01](../evidence/m2-syn01.md) | Implementation | applies architecture §6 and ADR 0014 |
| D094 | 2 GB buffer per UAV; when full, unacknowledged evidence is kept and new sightings refused as `buffer_full` | 2026-12-10 | [grill][95-grill] | Implementation | value within ADR 0014 |
| D095 | Ground-link loss shown with one 60 s upload cut | 2026-12-10 | [grill][95-grill] | Implementation | |
| D096 | Recording-based end-to-end evidence plus controlled tests; no live flight | 2026-12-10 | [grill][95-grill] | Implementation | |
| D097 | A sighting syncs immediately as depth pending; its depth joins later as a new estimate version, earlier versions kept | 2026-12-10 | [grill][95-grill] decision 5 | **Architecture** | ADR 0010 amended |
| D098 | The same checksummed artifacts as #92; a sighting is received only with its required files | 2026-12-10 | [grill][95-grill] | Implementation | |
| D099 | The Sightings list refreshes every 5 s during an active run | 2026-12-10 | [grill][95-grill] | Implementation | |
| D100 | Live sync and the after-flight ingest share IDs, so a second arrival is a repeat | 2026-12-10 | [grill][95-grill] | Implementation | within ADR 0014 |

### #96 (M2-CFG01, run profiles)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D101 | Import as a separate profile; every reference resolves locally; the M2 slice is one UAV, a flood scenario, the controlled report source and an admitted ORB-SLAM3 configuration | 2026-12-05 | [issue body][96] | Implementation | within ADR 0023 |
| D102 | The ORB-SLAM3 catalog entry stays `pending` until #91 merges; the last of #91/#96 to merge flips it to `admitted` with M2-SLM01 as evidence | 2026-12-10 | [decisions][96-impl], [M2-CFG01](../evidence/m2-cfg01.md), [M2-CFG02](../evidence/m2-cfg02.md) | **Architecture** | ADR 0025 amended (admission outcome) |
| D103 | Report filters are recorded with the snapshot now and enforced at run start by #97 | 2026-12-10 | [decisions][96-impl] | Implementation | |
| D104 | Two additive rejection reasons: `unresolved_reference`, `not_run_participant` | 2026-12-10 | [decisions][96-impl] | Implementation | |
| D105 | M2 profiles accept development scenes only; the sealed scene is for M5's locked profiles | 2026-12-10 | [decisions][96-impl] | Implementation | within ADR 0023 |

### #97 (M2-CFG02, launch configuration)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D106 | Prepare configuration and instructions; the operator launches by hand; verify reported identities, configuration and fresh readiness; recheck at Start Run | 2026-12-05 | [issue body][97] | Implementation | applies ADR 0023 |
| D107 | The additive, reporting-only runtime report in the M1 executor is accepted despite the "no M1 code" non-goal | 2026-12-10 | [decision][97-exec], [M2-CFG02](../evidence/m2-cfg02.md), AFK log 2026-12-10 | Implementation | ADR 0023 already has runtime adapters report their configuration; flight behaviour unchanged |
| D108 | The evidence runs in the generated `flood-dev-a`/`baseline` scene | 2026-12-10 | [M2-CFG02](../evidence/m2-cfg02.md) | Implementation | |
| D109 | Migration renumbered `0013`; the old session database is kept as written and its JSON files are the readable record | 2026-12-10 | [M2-CFG02](../evidence/m2-cfg02.md) | Implementation | |

### #98 (M2-UI01, Run setup dashboard)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D110 | A guided Run setup page; readiness refreshes every 5 s; unavailable choices disabled with the reason; a catalog-filled profile editor; phone and keyboard use; one real session, no flight | 2026-12-10 | [grill][98-grill], [M2-UI01](../evidence/m2-ui01.md) | Implementation | applies ADR 0023 |
| D111 | The M1 top-bar "Start run" is renamed "Quick run (unconfigured)" | 2026-12-10 | [decision][98-rename] | Implementation | |
| D112 | A catalog endpoint and a `components` checklist field; a fixed list of report windows; VINS/Kimera reasons kept as a constant until #111 | 2026-12-10 | [decisions][98-impl], AFK log 2026-12-10 | Implementation | |

### #99 (M2-VIN01, VINS-Fusion integration)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D113 | A pinned community ROS 2 port with `loop_fusion` on Jazzy; fallback ROS 1 Noetic in Docker; no `global_fusion` | 2026-12-06 | [grill][99-grill] | Implementation | within ADR 0025 |
| D114 | The same rules as #91 (recordings, window, transport, blackout replay) for a fair comparison | 2026-12-06 | [grill][99-grill] | Implementation | |
| D115 | Recordings only, no live VINS flight | 2026-12-06 | [grill][99-grill] | Implementation | |
| D116 | If neither estimator closes a loop on the loop-friendly recording, VINS-Fusion is not admitted as primary history in this scene; recorded as a finding | 2026-12-10 | [decision][99-a1210], [limit][99-odom], [M2-VIN01](../evidence/m2-vin01.md) | **Architecture** | ADR 0025 amended |
| D117 | The incomplete odometry-only replay is accepted as a limit; the pacing fix belongs to #89's replay sink | 2026-12-10 | [decision][99-odom], AFK log 2026-12-10 | Implementation | |

The window and re-fit decisions shared with #91 are D054, D057 and D059.

### #100 (M2-EVL01, early localization scoring)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D118 | New recordings carry the simulator's true path as a sealed evaluator-only sidecar outside the archive, with only its hash in the manifest; only the scorer reads it; PX4's estimate is a labelled reference | 2026-12-10 | [grill][100-grill], [M2-EVL01](../evidence/m2-evl01.md) | **Architecture** | ADR 0027 amended |
| D119 | Four new recordings: lawnmower, one-lap perimeter and two-lap loop at 5 m, one-lap perimeter at 8 m | 2026-12-10 | [grill][100-grill] | Implementation | |
| D120 | Three replays per estimator per recording, spread reported | 2026-12-10 | [grill][100-grill] | Implementation | |
| D121 | Causal and final accuracy reported separately; best-fit rotation and translation, never scale; lost periods are failures; RPE over 1 m and 5 m | 2026-12-10 | [grill][100-grill] | Implementation | applies ADR 0027 |
| D122 | Latency, correction delay, resources, pacing and alignment evidence traceable to versions and clocks | 2026-12-10 | [grill][100-grill] | Implementation | |
| D123 | VINS-Fusion compared as configured (every second frame, `multiple_thread: 1`) | 2026-12-10 | [grill][100-grill] | Implementation | |
| D124 | No pass/fail thresholds and no winner; pipeline selection is #111 | 2026-12-10 | [grill][100-grill] | Implementation | |
| D125 | The old recordings without truth are deleted once the new ones are accepted (done 2026-12-11) | 2026-12-10 | [grill][100-grill], [M2-EVL01](../evidence/m2-evl01.md) | Implementation | instance of D044/D157 |

### #101 (M2-QA01, first pipeline check)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D126 | One live configured run with everything: Run setup, a mission, an 8 m flight with detector, ORB-SLAM3, journal and sync, the stand-in VLM and a raw recording | 2026-12-11 | [grill][101-grill] | Implementation | |
| D127 | Scene `flood-dev-a` baseline | 2026-12-11 | [grill][101-grill] | Implementation | |
| D128 | Truth check after the run, report only, never fed online, no pass mark | 2026-12-11 | [grill][101-grill] | Implementation | within ADR 0008 |
| D129 | The mission is proposed by OpenClaw and approved by the operator; the run is outside the loopback-only namespace | 2026-12-11 | [grill][101-grill] | Implementation | |
| D130 | Reproduction: replay the recording, match sightings by image fingerprint, verify the identity hashes | 2026-12-11 | [grill][101-grill] | Implementation | |
| D131 | The route is the lawnmower | 2026-12-11 | [grill][101-grill] | Implementation | |
| D132 | Passing: all 7 items shown; known limits recorded; no PX4 failsafe, else re-fly once, then stop and report | 2026-12-11 | [grill][101-grill] | Implementation | |
| D133 | Fly flood-dev-a's own zone at its 12 m minimum safe altitude, overriding 8 m for this run only | 2026-12-11 | [decision][101-afk], [M2-QA01](../evidence/m2-qa01.md) | Implementation | |
| D134 | Depth from the run's raw recording right after landing, joined through the journal; no second stereo bag | 2026-12-11 | [AFK 1][101-afk], AFK log | Implementation | instance of D066/D097 |
| D135 | ORB-SLAM3 from #151's guarded builds | 2026-12-11 | [AFK 2][101-afk], AFK log | Implementation | |
| D136 | Seed `data/fuel` from `~/.gz/fuel` at the pinned versions (Fuel answered 503) | 2026-12-11 | [AFK 3][101-afk], AFK log | Implementation | |
| D137 | Reproduction tolerance: detections, depth and outcomes exact; ORB-SLAM3 pose differences reported with their size | 2026-12-11 | [AFK 4][101-afk], AFK log | Implementation | |
| D138 | Close #101 with item 4 unticked as partly met; no re-fly | 2026-12-11 | [AFK decision][101-item4], AFK log | Implementation | |

AFK-only choices on #101 are D165–D168 below.

### #126 (MIS-PAT01, survey patterns)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D139 | Add expanding square, perimeter sweep, sector search and corridor scan beside the lawnmower | 2026-12-05 | [issue body][126] | Implementation | |
| D140 | OpenClaw selects a pattern and bounded settings from the scenario catalog; the backend resolves references and compiles deterministic waypoints | 2026-12-05 | [issue body][126] | Implementation | within ADR 0004 |
| D141 | Invalid or out-of-bounds requests are refused with a reason; approval binds the exact compiled route revision | 2026-12-05 | [issue body][126] | Implementation | within ADR 0003 |
| D142 | One real OpenClaw-to-PX4 run per new pattern, plus a lawnmower regression | 2026-12-05 | [issue body][126] | Implementation | |

### #147 (stereo matcher v2)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D143 | The search range stays at 48 px; left-border padding makes the first 48 columns searchable (about +2 ms per pair) | 2026-12-10 | [grill][147-grill], [M2-DPT02](../evidence/m2-dpt02.md) | Implementation | part of the rule in D148 |
| D144 | Offline validation: v2 resolves at least as many regions; shared regions agree within 1 % or 5 cm; every v1-only region explained | 2026-12-10 | [grill][147-grill] | Implementation | |
| D145 | The 7 agreement exceptions are accepted as explained | 2026-12-10 | [outcome][147-out] | Implementation | |
| D146 | The guard stays at ≥ 47 px; the 46.19 px region stays resolved | 2026-12-10 | [outcome][147-out] | Implementation | |
| D147 | The depth package depends on PyYAML so `argus-depth bag` works after `uv sync` | 2026-12-10 | [outcome][147-out] | Implementation | |
| D148 | Through the owner route D039 requires, the successor `sgbm-pilot-v2` with `supported-core-mode/v2` (padding, and a ceiling guard: a sample at ≥ 47 px is unresolved "too near") becomes the default for new runs; v1 stays pinned and selectable | 2026-12-10 | [grill][147-grill], [outcome][147-out] | **Architecture** | ADR 0010 amended |

### #151 (ORB-SLAM3 input gaps)

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D149 | Reproduce with derived input-gap copies (2, 5, 10 s), replayed only as diagnostics | 2026-12-10 | [grill][151-grill], [M2-SLM02](../evidence/m2-slm02.md) | Implementation | |
| D150 | Root cause first; prefer an input guard in the ARGUS node to an ORB-SLAM3 patch | 2026-12-10 | [grill][151-grill] | Implementation | |
| D151 | Across a gap: report lost; an IMU gap ≤ 0.5 s continues in the same map; a longer gap starts a new, unresolved session | 2026-12-10 | [grill][151-grill] | Implementation | applies ADR 0026's reset rule |
| D152 | Evidence from replays only; VINS-Fusion run on the same copies | 2026-12-10 | [grill][151-grill] | Implementation | |
| D153 | The IMU-lead variant (IMU stops 0.2 s before the camera) reproduces the crash; both variants stay in the evidence | 2026-12-11 | [amendment][151-lead] | Implementation | |

### Rules across the M2 issues

| ID | Decision | Date | Source | Class | Notes |
|---|---|---|---|---|---|
| D154 | Heavy GPU/CPU runs wait until the shared machine is not measuring other stacks; one SITL stack at a time | 2026-12-05 | [#87 amendment][87-amend], [#99 grill][99-grill] | Implementation | |
| D155 | Owner start instructions for #87, #88, #89 and #126 (implementation authorized in session) | 2026-12-05 to 2026-12-06 | [#87][87-start], [#88][88-start], [#89][89-start], [#126][126-start] | Implementation | approvals, not design |
| D156 | Implementation approvals for #92, #96 and #97 under their 2026-12-05 grill records | 2026-12-10 | [#92][92-appr], [#96][96-appr], [#97][97-appr] | Implementation | approvals, not design |
| D157 | Raw bags, PX4 logs, stored stereo pairs and frames are deleted once their numbers are recorded and no open work needs them | 2026-12-06 | [M2-DPT01](../evidence/m2-dpt01.md), [MIS-PAT01](../evidence/mis-pat01.md), [M3-ORB01](../evidence/m3-orb01.md) (owner rule) | **Architecture** | ADR 0027 amended |

**Was open, decided after M2:** the licence of ORB-SLAM3, its patches and the ARGUS node, left open by [M3-ORB01](../evidence/m3-orb01.md) and [M2-SLM01](../evidence/m2-slm01.md). The owner decided it on 2026-12-12 in [#178](https://github.com/Pandannnnn/ARGUS/issues/178) (license the repository): MIT for ARGUS, GPL-3.0 for the SLAM-derived folders ([ADR 0029](../adr/0029-repository-licensing.md), [NOTICE](../../NOTICE)).

## AFK decision log

Agents append to the owner's AFK decision log (kept outside the repository) instead of stopping to ask; they take the Recommended option. Entries for the issues in scope, quoted. Entries already listed above (D039, D040, D045, D107, D112, D117, D134–D138) are not repeated. Entries for #73, PR #133, #161, #163, #165 and #167 are outside M2's issue range and not inventoried.

| ID | Decision (quoted) | Date | Class | Notes |
|---|---|---|---|---|
| D158 | #89: "Choice: RAM (/dev/shm) during capture, moved to disk after the stop." | 2026-12-05 | Implementation | **superseded** by the owner's D043: "RAM capture exhausted WSL memory and crashed the VM" |
| D159 | #89: "cap RAM recordings at free /dev/shm minus a 512 MB reserve, and start the recorder at dispatch rather than at stack start." | 2026-12-05 | Implementation | **superseded** by D043 |
| D160 | #89: "the pinned reference v1.17.0 (not the #73 lockstep-patched copy)." | 2026-12-05 | Implementation | |
| D161 | #89: "accept a final sample that is terminal + landed + disarmed at any age; any other sample must still be fresh." | 2026-12-05 | Implementation | check (c) |
| D162 | #93: "keep task_sha256's definition and every task value unchanged … MiniCPM-V's 448 px tile, 14 px patch and "16x" downsampling are family constants checked against its pinned preprocessor file" | 2026-12-06 | Implementation | |
| D163 | #93: the frozen pilot rule applied to MiniCPM-V's own runs, and "with three, only passing ones are ordered"; "no new dependency for screening" (flash-linear-attention); screen all three in `json` so one score shares one task | 2026-12-06 | Implementation | four related choices in one log entry |
| D164 | #95: "use #151's fixed node build … If #155 merges first, merge main and use main's build instead." Update: #155 had merged, so main's build was used | 2026-12-11 | Implementation | |
| D165 | #101: "approve for the owner via `QA01_APPROVE_CHECKED_ROUTE=1`. The script's printed route check … approves only if the proposal is zone `flood-dev-a`, `lawnmower/1`, 26 waypoints, every height 12.00, with the reviewed revision and hash." | 2026-12-11 | Implementation | operator approval for the absent owner, under the owner's instruction; ADR 0003 unchanged |
| D166 | #101: "fix the check … `route_check` and the review printout read the zone from `envelope.zone.zone_id`" and retry as `qa01-live-2` | 2026-12-11 | Implementation | |
| D167 | #101: "no re-fly. Keep `qa01-live-2` (run and recording) as the run of record and report." | 2026-12-11 | Implementation | |
| D168 | #101: delete the qa01 raw recordings: "the owner allowed the deletion, and the listed qa01 raw recordings were deleted (about 1.2 GB). The result files are kept." | 2026-12-11 | Implementation | instance of D157 |
| D169 | #151: "open a follow-up issue (not grilled, not started). Issue #156 (VINS-Fusion reports divergence after input gaps)." | 2026-12-11 | Implementation | |

[83-grill]: https://github.com/Pandannnnn/ARGUS/issues/83#issuecomment-7166808326
[83-amend]: https://github.com/Pandannnnn/ARGUS/issues/83#issuecomment-7184517237
[84-grill]: https://github.com/Pandannnnn/ARGUS/issues/84#issuecomment-7166809224
[85-grill]: https://github.com/Pandannnnn/ARGUS/issues/85#issuecomment-7166807473
[86-grill]: https://github.com/Pandannnnn/ARGUS/issues/86#issuecomment-7166810234
[87-grill]: https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7350167047
[87-start]: https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7433446337
[87-amend]: https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7434293549
[87-dec]: https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7455443862
[87-empty]: https://github.com/Pandannnnn/ARGUS/issues/87#issuecomment-7455612766
[88-grill]: https://github.com/Pandannnnn/ARGUS/issues/88#issuecomment-7350168717
[88-start]: https://github.com/Pandannnnn/ARGUS/issues/88#issuecomment-7455721040
[88-review]: https://github.com/Pandannnnn/ARGUS/issues/88#issuecomment-7457666301
[89-grill]: https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7350165377
[89-amend]: https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7433313406
[89-start]: https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7433446732
[89-storage]: https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7439744445
[89-clock]: https://github.com/Pandannnnn/ARGUS/issues/89#issuecomment-7454770057
[90]: https://github.com/Pandannnnn/ARGUS/issues/90
[91-grill]: https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7456374896
[91-a1206]: https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7458696865
[91-a1210]: https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7577919842
[91-refit]: https://github.com/Pandannnnn/ARGUS/issues/91#issuecomment-7578228022
[92]: https://github.com/Pandannnnn/ARGUS/issues/92
[92-appr]: https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7578212170
[92-impl]: https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7578228603
[92-depth]: https://github.com/Pandannnnn/ARGUS/issues/92#issuecomment-7582644342
[93]: https://github.com/Pandannnnn/ARGUS/issues/93
[93-crit]: https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7456644095
[93-minicpm]: https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7458738511
[93-form]: https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7459367709
[93-r3]: https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7577676999
[93-close]: https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7580676982
[94-dev]: https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7581088988
[94-grill]: https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7581377936
[94-8m]: https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7582653405
[94-live]: https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7582959502
[94-standin]: https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7585341608
[94-duty]: https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7588760065
[95-grill]: https://github.com/Pandannnnn/ARGUS/issues/95#issuecomment-7591334901
[96]: https://github.com/Pandannnnn/ARGUS/issues/96
[96-appr]: https://github.com/Pandannnnn/ARGUS/issues/96#issuecomment-7578211592
[96-impl]: https://github.com/Pandannnnn/ARGUS/issues/96#issuecomment-7578212779
[97]: https://github.com/Pandannnnn/ARGUS/issues/97
[97-appr]: https://github.com/Pandannnnn/ARGUS/issues/97#issuecomment-7579102159
[97-exec]: https://github.com/Pandannnnn/ARGUS/issues/97#issuecomment-7586636731
[98-grill]: https://github.com/Pandannnnn/ARGUS/issues/98#issuecomment-7587557792
[98-rename]: https://github.com/Pandannnnn/ARGUS/issues/98#issuecomment-7588687502
[98-impl]: https://github.com/Pandannnnn/ARGUS/issues/98#issuecomment-7591692095
[99-grill]: https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7456375310
[99-a1206]: https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7458697433
[99-a1210]: https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7577919249
[99-refit]: https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7578227279
[99-odom]: https://github.com/Pandannnnn/ARGUS/issues/99#issuecomment-7581161324
[100-grill]: https://github.com/Pandannnnn/ARGUS/issues/100#issuecomment-7583631373
[101-8m]: https://github.com/Pandannnnn/ARGUS/issues/101#issuecomment-7582654265
[101-grill]: https://github.com/Pandannnnn/ARGUS/issues/101#issuecomment-7614064664
[101-afk]: https://github.com/Pandannnnn/ARGUS/issues/101#issuecomment-7615954205
[101-item4]: https://github.com/Pandannnnn/ARGUS/issues/101#issuecomment-7617162135
[126]: https://github.com/Pandannnnn/ARGUS/issues/126
[126-start]: https://github.com/Pandannnnn/ARGUS/issues/126#issuecomment-7458174540
[147-grill]: https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7583630630
[147-out]: https://github.com/Pandannnnn/ARGUS/issues/147#issuecomment-7585284049
[151-grill]: https://github.com/Pandannnnn/ARGUS/issues/151#issuecomment-7588887607
[151-lead]: https://github.com/Pandannnnn/ARGUS/issues/151#issuecomment-7611211070
