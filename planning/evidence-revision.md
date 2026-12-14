# Current research plan and milestones

Owner-approved research direction, 2026-12-13, [#180](https://github.com/Pandannnnn/ARGUS/issues/180).
The [approved contract](../docs/decisions/evidence-research-contract.md),
[ADR 0029](../docs/adr/0029-evidence-grounded-reconnaissance.md) and
[experiment plan](../docs/experiment-plan.md) are the current research layer.
On 2026-12-14 the owner approved the milestone layout below; it was applied on
GitHub and announced in [#206](https://github.com/Pandannnnn/ARGUS/issues/206)
(milestones re-planned for the evidence-grounded study). This document records
that layout as applied. It is not a publisher input or a replacement
`argus-plan/v1` task DAG, and the live GitHub issue stays the work contract.

Every planned issue below still needs its own grill and the owner's explicit
approval of its contract before implementation (`docs/workflows/grill.md`).
Publication, milestones and labels start no work and authorize no merge.

## Milestones

| Milestone | Meaning | Index | Issues |
|---|---|---|---|
| M0 | Repository foundation (done) | — | History |
| M1 | Supervised single-UAV workflow (accepted) | [#2](https://github.com/Pandannnnn/ARGUS/issues/2) | History |
| M2 | Sensing and early VI-SLAM benchmarking (history) | [#79](https://github.com/Pandannnnn/ARGUS/issues/79) | Tasks merged. M2 closes after [#190](https://github.com/Pandannnnn/ARGUS/issues/190) (M2-OPT: SLAM optional) and [#175](https://github.com/Pandannnnn/ARGUS/issues/175) (SQLite "database is locked" fix) |
| **M3** | **Evidence checking (offline RQ1–RQ2)** | [#203](https://github.com/Pandannnnn/ARGUS/issues/203) | #180 (research contract), #182 (EVD-CON), #183 (EVD-RQ1), #192 (EVD-CHECK), #193 (EVD-OFF) |
| **M4** | **Grounded interactive reconnaissance (one UAV, Mac and Windows)** | [#204](https://github.com/Pandannnnn/ARGUS/issues/204) | #194 (EVD-NAV, first), #195 (PX4 v1.18), #196 (EVD-LOCAL), #197 (EVD-INT), #198 (no-SLAM Docker) |
| **M5** | **Pilot, freeze and formal evaluation** | [#205](https://github.com/Pandannnnn/ARGUS/issues/205) | #199 (EVD-SRC), #200 (EVD-PILOT), #202 (EVD-FORMAL) |
| Deferred | Previous SLAM, multi-UAV and fine-tuning scope, kept open for possible future work; not scheduled | — | 19 open issues, [listed below](#deferred-kept-open-not-scheduled) |

The old M3–M5 indexes, #80 to #82, were closed as superseded by #203 to #205.
M3 replaces the previous SLAM-study M3 scope, and M4 the previous three-UAV M4.

## Issues by milestone

### M3: evidence checking (offline RQ1–RQ2)

| Issue | Scope and dependencies | Status (2026-12-14) |
|---|---|---|
| #180 (RES-EVD01: research contract) | Evidence-grounded protocol and checking procedure; ADR 0029 | Closed, completed |
| #182 (EVD-CON: evidence contracts) | Atomic claims, site inspections, relations and assessment versions with controlled fixtures | Closed, completed |
| #183 (EVD-RQ1: developmental checker pilot) | Guarded offline pair checker and failure-aware scoring on synthetic structured cases | Merged; close-out pending |
| #192 (EVD-CHECK: enforced checker) | Builds on #182 and #183: backend comparability and use gates, bounded semantic assessment, versioned aggregation across inspections. Real fixed-model cases plus deterministic guard failures; no interactive dispatch | Planned |
| #193 (EVD-OFF: offline evaluation, RQ2) | Depends on #182 and #192: ordinary OpenClaw, evidence-grounded ARGUS and a rule-based coordinator, plus the structure-only ablation, on shared fixed snapshots with the human rubric. Development data only before the protocol freeze | Planned |

### M4: grounded interactive reconnaissance (one UAV, Mac and Windows)

| Issue | Scope and dependencies | Status (2026-12-14) |
|---|---|---|
| #194 (EVD-NAV: no-SLAM capture positions), first | Depends on #182 and #190 (M2-OPT). Capture poses from PX4's estimated navigation state, with calibration, time, frame, site and coverage checks, an unresolved failure path and an explicit run/observation replacement contract. No simulator truth online, no precise-person claim | Planned |
| #195 (SIM-PX4-118: PX4 v1.18 upgrade) | Move PX4 SITL, `px4_msgs` and the XRCE agent from v1.17 to v1.18 to fix the lockstep stall failsafes traced in #73 (PX4 tasks stalled after a landing); re-prove the M1 and M2 flights | Planned |
| #196 (EVD-LOCAL: local model qualification) | Model contracts and #182. Real Mac and Windows inference and coexistence measurements, uncertainty and failure behaviour, qualified artifacts. No guaranteed MPS/CPU fit, automatic admission or training requirement | Planned |
| #197 (EVD-INT: interactive workflow, RQ3) | Depends on #193, a qualified #196 and #194. Actual new images and inference, shared bounded actions and approvals, operator UI and audit, original against executed output. No mid-flight agent replanning | Planned |
| #198 (DEV-DOCKER03: no-SLAM pipeline in Docker) | After #196 and #194: a bounded no-SLAM container contract for Mac/arm64 and Windows/amd64; ORB-SLAM3 not required | Planned |

### M5: pilot, freeze and formal evaluation

| Issue | Scope and dependencies | Status (2026-12-14) |
|---|---|---|
| #199 (EVD-SRC: real report source) | One real approved disaster-report source: genuine-report provenance and adaptation for the pilot corpus, with allowlisting and recorded rejections | Planned |
| #200 (EVD-PILOT: corpus, rubric, protocol and freeze) | Starts with development-only cases; uses #193, #196, #194 and #197 feasibility and #199. Split integrity, the rubric (one independent human annotator), empirical thresholds, budgets, sample and analysis choices. The owner approves the freeze before any held-out data; no formal findings | Planned |
| #202 (EVD-FORMAL: formal evaluation) | The approved frozen protocol (#200), real evaluators and #197. Primary-profile trials plus a replication on the other platform; failures retained, statistics traceable | Planned |

### Not yet placed

#201 (EVD-VIS: connect saved VLM outputs to the evidence checker) has no
milestone yet; its milestone is to be confirmed (#206 asks whether it belongs in
M3). Its contract, an offline adapter from saved detector/VLM outputs to the
existing checker with no SLAM dependency, was owner-approved on 2026-12-14.

#207 (EVD-DEMO: real detector and VLM sightings in the dashboard without SLAM)
is open with no milestone yet; its milestone is to be confirmed.

Outside the milestones, #70 (console design pass) and #75 (DEV-DOCKER01: Docker
development and demo stack, container flight acceptance) remain open.

## SLAM status

SLAM becomes optional with #190 (M2-OPT), the last M2 item: "no SLAM" becomes
the default profile choice, and sightings record as unplaced
(`no_position_source`) until #194 (EVD-NAV) supplies PX4-based capture positions.
ORB-SLAM3 stays selectable as historical, best-effort code. Until #190 merges,
the current runtime keeps its SLAM-dependent run and pose contracts.

## Dispositions of previous work

### Deferred (kept open, not scheduled)

The "Deferred — previous SLAM-study scope" milestone holds work from the
previous SLAM, multi-UAV and fine-tuning plan that the evidence-grounded study
does not require. The issues keep their original contracts.

| Issues | Previous scope |
|---|---|
| #102, #103, #104 | Reprojection after pose corrections, tentative person hypotheses, one revision interface for both SLAM adapters |
| #107, #108, #109, #110 | Public dataset admission, instruction examples, VLM fine-tuning and final VLM selection |
| #111, #112 | SLAM pipeline selection for configured runs, conditional Kimera-VIO |
| #113, #114, #116, #117, #118, #119, #120 | Three UAVs with aligned frames, sector coordination, shared inference, observation buffers, ground-link recovery, UAV subsets and source monitoring, three-UAV acceptance |
| #136, #138, #156 | Docker long-replay message loss, people in the water, VINS-Fusion divergence after input gaps |

### Superseded and closed

Closed as not planned on 2026-12-14, each with a comment linking its successor.
Their original contracts stay as history.

| Closed issue | Superseded by |
|---|---|
| #105 (memory-driven proposals), #106 (observation display) | #197 (EVD-INT) |
| #115 (real disaster-source connector) | #199 (EVD-SRC) |
| #121 (frozen protocol), #123 (locked experiment profiles) | #200 (EVD-PILOT) |
| #122 (isolated scoring and exports), #124 (repeated comparisons) | #202 (EVD-FORMAL) |
| #153 (VLM worker beside the live stack) | #196 (EVD-LOCAL) |
| #160 (DEV-DOCKER02: M2 pipeline in Docker) | #198 (DEV-DOCKER03) |
| #80, #81, #82 (old M3–M5 indexes) | #203, #204, #205 |

Superseded issues that had a milestone keep it after closing (now titled M3, M4
or M5), so those milestones' closed counts include them; #153 and #160 have none.

### Reused as history

M0/M1 acceptance and M2's implementations, SLAM findings and evidence are kept.
Mission authority, dispatch, authentication, run recording, the Docker app/demo,
sensing, detection/depth, immutable observations, synchronization and Run setup
are reused where compatible; the new study adapts capture/site evidence and run
requirements explicitly rather than assuming earlier outputs are qualified.

## Historical boundary and current gaps

`issues.json`, `decision-amendment.json`, `vlm-revision.json`, `slam-revision.json`
and their publication/migration mappings remain historical planning snapshots.
The old issue index describes published work, not the new implementation sequence.
Existing plan scripts still validate/render the SLAM snapshot; they do not know
this research layer. Do not run an old publisher with `--apply` or `--write-index`
to migrate this direction. Any migration tooling/publication needs its own scoped
approval and read-before-write handling of live issue amendments.

Merged so far for the new study: the evidence and inspection record contracts
with controlled fixtures (#182) and the developmental offline checker pilot (#183).
Still missing: the enforced checker (#192), the offline coordinators and
evaluation (#193), PX4-based capture positions (#194), qualified local models on
Mac and Windows (#196) and the interactive workflow (#197). Current agent tools
expose reports/fleet/missions, not the operator-only visual memory as decision
evidence. Existing PX4 fleet telemetry is not validated capture-time camera
orientation/coverage. CPU/CUDA workers and CUDA-specific quantization are not
qualified Mac inference.

Navigation and platform feasibility block interactive acceptance; offline caches
do not satisfy it. A later issue may split these contracts further when exact
live-code boundaries are settled.
