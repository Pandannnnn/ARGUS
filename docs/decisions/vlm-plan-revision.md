# ARGUS implementation-plan revision: required VLM perception

For the new evidence-grounded study, read [ADR 0029](../adr/0029-evidence-grounded-reconnaissance.md)
for replaced research prerequisites and retained evidence/authority invariants.
This file retains the historical design and existing runtime contract; the new
no-SLAM capture/site path is not yet implemented.


Historical approval record. The [2026-11-25 SLAM revision](slam-plan-revision.md) now governs candidate selection, scheduling and explicitly authorized backlog migration; retain the decisions below where not superseded.

Current scheduling: only M1 issues remain published and active. The owner requested deletion of M2–M5 GitHub issues after this plan was approved; the later task specifications below are retained as unpublished design records, not current GitHub work. See `planning/vlm-published.json` for the live mapping.

Status: approved by the owner on 2026-11-03 after revision interview Q1–Q22. The owner also requested the DAGDAG-style grill-first implementation workflow. This record authorizes documentation/planning publication, not runtime implementation or training.

Later supplement: the [2026-11-04 Run setup revision](run-setup-plan-revision.md) adds six unpublished M2–M5 tasks and configured-run acceptance to the current machine-readable plan. Its authorization is repository planning/docs only; M1 contracts and the live GitHub backlog remain unchanged. The VLM interview, task history and model/research requirements below remain in force.

## Scope and responsibilities

M1 alone remains the initial implementation: synthetic report → real OpenClaw proposal → authenticated operator approval → deterministic validation → one SITL route/landing → dashboard telemetry and an inspectable run. Its acceptance criteria do not acquire VLM, training, SLAM or image-dataset requirements.

M2–M5 now require detector plus VLM perception and a reproducible VLM fine-tuning/evaluation task. Training from scratch is a future possibility. Fine-tuning is required work; deploying a fine-tuned checkpoint is conditional on qualification. A better qualified pretrained checkpoint may be selected for the formal SLAM comparison.

Each simulated UAV has its own logical runtime, identities, observation store and inference queue. Gazebo supplies simulated vehicle/sensor behavior; runtime programs execute actual algorithms on the development machine. A shared local model worker may serve the queues, independently of the modeled coordinator link. This does not demonstrate three physical edge computers or their power/thermal performance.

The detector identifies candidate regions and detection confidence. The VLM describes visible support surfaces, nearby landmarks, scene conditions and uncertainties from a person crop plus wider same-capture context. Calibration, depth and capture-time SLAM poses supply metric coordinates. Fixed geometric/time/quality rules own association and memory revision. VLM claims cannot independently merge hypotheses, move coordinates or overwrite detector confidence. They may flag semantic conflicts and inform ground-side OpenClaw inspection proposals. Operator authorization and PX4 flight-localization boundaries remain unchanged.

## Observation and execution flow

1. Capture synchronized sensor evidence and retain UAV/run/map-session identity and capture-time pose reference.
2. Record detector evidence and geometric estimate without waiting for the VLM. Missing depth/pose/alignment remains explicit.
3. Enqueue selected crop/context pairs: first usable sightings, requested reinspections and periodic updates, under bounded per-UAV rates/queues.
4. Validate short structured responses: description, visible landmarks, scene conditions and uncertainties. Retain raw response and provenance. The description is a model claim, not verified truth.
5. Append annotation status/output to its original observation. Pending, completed, failed and skipped states remain distinguishable. Record capture/enqueue/start/finish times separately; a late result does not refresh capture time.
6. Persist locally and synchronize observations and annotation updates idempotently when the modeled ground link is available. Ground-side snapshots expose available semantics, geometry and conflicts to OpenClaw.
7. Pose corrections create new derived coordinates under the same memory procedure. Preserve the source image and its original VLM output. Later sightings retain their own outputs; conflicting claims remain inspectable.

Ground-link loss does not disable local flight, perception or storage. UAVs continue only approved work within configured limits. Inference and HTTP waits must not block control loops. Buffer limits, skipped requests, failures and recovery remain observable.

## Model and data admission

Begin the bounded feasibility spike with [SmolVLM2-500M](https://huggingface.co/HuggingFaceTB/SmolVLM2-500M-Video-Instruct); retain [SmolVLM-256M](https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct) as a smaller alternative. Documented multi-image/fine-tuning support is not evidence of aerial-description quality or coexistence with Gazebo/SLAM. Adopt a checkpoint only after crop/context grounding, schema, tuning and resource tests. A failed candidate gate requires a documented alternative, not weakened acceptance.

Start with existing public datasets. [FloodNet](https://github.com/BinaLab/FloodNet-Challenge-EARTHVISION2021), [RescueNet-VQA](https://github.com/BinaLab/RescueNet-VQA) and [VisDrone](https://github.com/VisDrone/VisDrone-Dataset) are candidates with different annotation types; none is an admitted complete ARGUS dataset. Check the selected release's access/usage terms, annotation coverage and source overlap. Public download access alone does not establish permission for the intended adaptation/release.

Supplement suitable data with bounded human-reviewed instruction/response examples where needed. Keep crop/context pairs and all questions derived from one image together. Respect source splits, audit duplicates/shared releases and separate scenes/layouts where provenance supports doing so. Validate on separate Gazebo development scenes; reserve formal SLAM evaluation scenes/seeds. Unknown pretraining exposure remains a reported limitation.

Fine-tuning may use separate compute. No training machine, cloud expense, dataset release or final checkpoint is selected by this proposal. Record dataset revisions/splits, prompts/schema, processor/runtime, training configuration, seeds, artifacts and reload procedure. Assess supported visual statements, unsupported claims, uncertainty handling, schema validity and runtime behavior against the pretrained baseline. Exact thresholds come from development pilots and are fixed before acceptance evaluations.

## Revised milestones

| Milestone | Exit evidence |
|---|---|
| M1 — supervised single-UAV integration | Existing report-to-approved-flight/landing workflow; unchanged scope. |
| M2 — sensing, pretrained VLM and first SLAM | Actual detector/crop/context inference, calibrated projection, local records, single-UAV synchronization and inspectable structured outputs. |
| M3 — spatial memory, second SLAM and VLM qualification | Historical corrections and fixed association rules, second SLAM admission, reviewed training data, reproducible fine-tuning, held-out baseline comparison and final model selection. |
| M4 — three-UAV semantic reconnaissance and recovery | Three logical pipelines, shared-worker measurements, per-UAV isolation, semantic/geometry synchronization and ground-link/restart recovery. |
| M5 — reproducible experiments and SLAM comparison | Frozen configuration and repeated replay/interactive comparisons with traceable results, including missing descriptions and failures. |

M3 adds substantial work. These are dependency and exit gates, not effort estimates or promised dates. Resource/quality failures may require revising compute/model choices before proceeding.

## Eight proposed new task contracts

The IDs below are proposed planning IDs, not existing GitHub issue numbers. Each published task will have goal, scope/non-goals, observable acceptance, verification, risks, references and native blockers.

| ID | Task and acceptance focus | Prerequisites |
|---|---|---|
| M2-VLM01 | Admit a pretrained crop/context VLM: grounding, structured output and one-UAV coexistence benchmarks; pin actual candidate/runtime. | M2-CAM01, M2-DET01, M2-OBS01 |
| M2-VLM02 | Implement bounded asynchronous annotations with statuses, provenance, capture-time binding and explicit overload/failure behavior. | M2-VLM01, M2-OBS02 |
| M2-SYN01 | Persist and synchronize one-UAV evidence and late annotation updates; restart durability, dependencies, repeated/reordered upload and durable acknowledgements. | M2-VLM02, M1-DB01, M1-RUN01 |
| M3-DAT01 | Admit dataset releases and splits: terms, task coverage, provenance, duplicate/source-overlap audit and reserved evaluation inputs. | M2-VLM01, M2-OBS01 |
| M3-DAT02 | Prepare human-reviewed crop/context instruction examples in the deployed schema; include unclear/false-positive cases and annotation quality checks. | M3-DAT01 |
| M3-TRN01 | Run reproducible fine-tuning on selected compute; save configuration, artifact, logs and successful reload evidence. | M3-DAT02 |
| M3-VLM01 | Compare baseline/fine-tuned outputs on held-out data using predeclared checks; select qualified final artifact and verify memory/OpenClaw integration. | M3-TRN01, M2-QA01, M3-MEM01, M3-ASC01, M3-AGT01 |
| M4-VLM01 | Benchmark the selected model across three isolated logical queues with fixed scheduling, contention/latency measurements and local inference during modeled ground outages. | M3-VLM01, M4-FRM01, M2-SYN01 |

Proposed additional blockers: M2-QA01 requires M2-SYN01; M4-SYN01 requires M2-SYN01 and M4-VLM01; M4-QA01 requires M4-VLM01; M5-PRO01 explicitly requires M3-VLM01 and the full M4 acceptance. Retain existing prerequisites unless a reviewed contract amendment explicitly changes them. No backward dependency from M2 to a M3 training task is introduced.

## Existing GitHub amendments

| Existing issue | Amendment |
|---|---|
| #3–#6 | Update M2–M5 index scope, child links and milestone acceptance. |
| #24 | Add source crop/context identities, description schema/status and model/prompt/timing provenance. |
| #25 | Keep person detection separate; provide stable candidate evidence for VLM requests. |
| #28–#29 | Add append-only annotations, local persistence/sync and actual pretrained-VLM acceptance. |
| #30–#31, #33 | Assert pose-only reprojection preserves descriptions; keep association geometric and semantic conflicts separate. |
| #34–#35 | Ground-side OpenClaw and dashboard consume inspectable, timestamped descriptions and incomplete/conflicting states. |
| #36 | Declare logical per-UAV ownership and shared-host inference/resource assumptions. |
| #38–#39, #41 | Extend synchronization/recovery/three-UAV acceptance to annotation updates, model-worker availability and resource failure evidence. |
| #42 | Cache visual outputs once per recording for controlled replay; preserve capture identities, hashes, versions and failure states. |
| #43–#45 | Freeze VLM/data-processing/scheduling choices; score/report missing descriptions, failures, timing and reproducibility limits without changing the SLAM research question. |

M1 implementation criteria and native blockers remain unchanged. All existing contracts containing the obsolete global statement that VLM training is optional receive corrected later-scope context and current ADR references, including M1 bodies whose actual scope stays unchanged. Preserve states, checked criteria, ownership, labels and unrelated amendments. Eight new tasks would make 53 total issues, including the existing six indices, if the live inventory remains unchanged at publication.

## Research controls

Controlled replay reuses the same saved detector/VLM outputs with each SLAM pipeline's distinct poses and the common projection/revision procedure. This evaluates SLAM/memory behavior on fixed visual evidence; it does not measure full live visual-inference cost or adaptive mission success.

Interactive trials run actual detector/VLM inference with identical chosen configurations and policies. Different SLAM conditions can change later camera views, queue pressure, descriptions and agent decisions. Record rather than conceal those differences. Use one selected VLM artifact across SLAM methods; the training qualification is not a second formal VLM-comparison study.

Freeze model revision/weights or adapter, processor/runtime/precision, prompt/schema, preprocessing, detector settings, crop/context construction, selection/rate/queue rules, projection, memory/association, coordination and agent policy before formal trials. Preserve simulation time, wall processing times, resource conditions, actual model outputs, operator actions and failed/missing intervals. Ground-truth coordinates/identities remain evaluator-only.

## ADR/document changes after approval

Add five ADRs:

- 0018: required VLM integration and fine-tuning with conditional final-model admission; supersedes ADR 0013's optional-VLM direction while retaining M1 exclusions.
- 0019: simulated vehicle-local perception with shared local inference and per-UAV isolation.
- 0020: asynchronous semantic annotations, immutable evidence and geometry-owned revisions/association.
- 0021: public-data admission, reviewed task examples and reproducible fine-tuning qualification.
- 0022: fixed visual evidence in replay and frozen VLM policies in interactive SLAM comparisons.

Retain historical ADRs and the original 42-question interview. Add the 22-question revision record, glossary terms and cross-references; update README, architecture/diagram, interfaces, spatial-memory/experiment documents, runtime directory contracts, agent guidance and issue template. Preserve original planning/publication snapshots and record this revision as an additional explicit plan layer. Extend rendering/validation/synchronization tooling so readable issues, TicketSpec JSON, indices and native relationships agree and later human edits are not overwritten.

After publication, verify document links, contract rendering, the acyclic graph, checked-item preservation and all live bodies/metadata/relationships; run the relevant local checks and final-commit CI. Report actual evidence separately from future integration tests.

## Approved authorization boundary

Approval of this proposal authorizes repository documentation/planning/tooling updates and publication/amendment of GitHub issues, labels/references and dependencies needed for this revision. It does not authorize runtime implementation, dataset/model downloads, training jobs, paid compute or physical deployment. Altitude-specific redesign remains parked; existing mission authorization and flight validation continue to apply.

The initial SLAM comparison targets two admitted pipelines; this is a starting scope, not a permanent limit. Additional methods may be planned later through the same sensor, historical-pose and evaluation admission gates, with the same fixed external components. No additional method is committed by this revision.
