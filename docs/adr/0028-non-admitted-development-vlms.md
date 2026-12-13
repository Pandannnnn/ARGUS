---
status: accepted
---

# Run M2 annotations with labelled, non-admitted development models

> **New-study boundary (2026-12-13):** [ADR 0029](0029-evidence-grounded-reconnaissance.md)
> partially supersedes this record for evidence-grounded reconnaissance. Its
> supersession table identifies replaced research/deployment prerequisites and
> retained invariants. The rationale, historical contracts and acceptance evidence
> below remain preserved; they do not authorize new-study runtime work.


Owner decisions of 2026-12-10 on #94 (bounded asynchronous semantic annotations), recorded here on 2026-12-11 by #170 (ADR reconciliation). This supplements ADRs 0018–0020 and 0022.

#93 admitted no pretrained VLM ([ADR 0018](0018-required-vlm-and-fine-tuning.md), amended). The owner did not leave #94's annotation machinery (queues, timing, states and binding) untested until M3's trained model. M2 runs it with non-admitted models instead, labelled so their answers can never pass as VLM evidence.

- **Development sample: Gemma 4 E2B** (`config/vlm/gemma-4-e2b-forced-v3.json`, 4-bit NF4, forced-valid answers; weights outside Git), for offline and replay use and demos ([decision](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7581088988)). It cannot run live beside the simulator on the 4 GB GPU: `vlm02-live-1` reached 3,914 MB and stalled the machine.
- **Live stand-in: SmolVLM-256M**, in the same forced-valid form (`config/vlm/annotation-live-standin-v1.json`), for live flights ([decision](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7585341608)).
- **Labelling.** Every annotation carries `admitted` (false for both models) and its model provenance. The records, API and dashboard label results "development model, not admitted" or "development stand-in, not admitted". A failed annotation keeps the model's `raw_output` ([decision](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7582959502)). The answers are never evidence of VLM quality and never feed decisions.
- **Sharing the GPU with rendering.** Live, the shared worker runs with a GPU duty cycle (`--gpu-duty 0.5`): it pauses between forward passes so that it uses the GPU at most half the time. Inference stalled Gazebo's camera rendering on the shared GPU ([decision](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7588760065)). #101's full-stack run used the same settings ([grill](https://github.com/Pandannnnn/ARGUS/issues/101#issuecomment-7614064664)).
- **The live "never blocks SLAM and the simulator" criterion is unmet on the reference laptop**, even with the stand-in and the duty cycle (`vlm02-live-3`: RTF minimum 0.082, tracking p95 ratio 1.91). Control and initial observation recording were not blocked. The owner merged #94 with the criterion recorded as unmet; it is revisited with M3's trained model or new hardware, follow-up #153 ([decision](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7588760065), [evidence](../evidence/m2-vlm02.md)).
- **What M3's model must meet.** An admitted VLM must pass #93's live limits on the reference laptop, including GPU memory ≤ 3,686 MB. The development sample's excess is accepted only as its own limit ([decision](https://github.com/Pandannnnn/ARGUS/issues/94#issuecomment-7582959502), decision 2; [#93 closure](https://github.com/Pandannnnn/ARGUS/issues/93#issuecomment-7580676982)).

Tradeoff: the machinery is shown with real inference and real timing, but nothing about description quality is. M3's admitted model replaces both models, and the live gate is run again with it.
