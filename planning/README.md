# Implementation plan and publication

**Current research layer:** [evidence-revision.md](evidence-revision.md), approved
2026-12-13 under [#180](https://github.com/Pandannnnn/ARGUS/issues/180). It records
the new direction and the owner-approved milestone layout of 2026-12-14 as applied
on GitHub ([#206](https://github.com/Pandannnnn/ARGUS/issues/206)): M3 evidence
checking, M4 grounded interactive reconnaissance, M5 pilot, freeze and formal
evaluation, and the Deferred and superseded dispositions. It is not a runtime DAG.
The SLAM plan/publication machinery below remains a historical snapshot validator;
its apply/index commands must not migrate the new direction.


The historical 2026-11-25 owner-approved plan is [slam-revision.json](slam-revision.json), documented by [the 2026-11-25 interview and complete approval](../docs/decisions/slam-plan-revision.md). It contains 57 tasks and six milestone indices: all 53 prior task IDs, three required additions and conditional M3-KIM01. Only M3-ORB01 and M5-REP01 move into M2; the explicit milestone field determines current placement rather than the historical ID prefix.

The GitHub issue is the current work contract once published. Issue publication/assignment/labels start no workers and grant no runtime implementation or merge authority. Read [grill-first planning](../docs/workflows/grill.md), the selected live issue and current ADRs; obtain explicit issue-specific owner implementation approval. M1's accepted behavior/contracts and evidence stay preserved.

## Historical layers

- `issues.json` and `published.json`: immutable original publication snapshot.
- `decision-amendment.json`: approved retrospective ADR supplement.
- `vlm-revision.json` and `vlm-published.json`: prior VLM/Run setup layer and its retained M0/M1 mapping. Its deletion/publication restriction is historical and superseded only by the new explicitly approved bounded migration.
- `slam-revision.json` and `slam-published.json`: the 2026-11-25 SLAM plan and its issue/milestone identities as published then (the milestones were re-planned on 2026-12-14; see [evidence-revision.md](evidence-revision.md)). New issues receive new GitHub numbers; deleted URLs are not restored.
- `slam-migration.json`: scoped before-state and approved migration inventory, created by explicit read-only preflight before any publisher write. It preserves existing M0/M1 and unrelated records and makes uncertain writes recoverable by read-back.

Original plans, approvals and earlier publication snapshots are retained. New contracts preserve readable requirements and canonical TicketSpec JSON from the same source. Original M0/M1 task objects and live bodies/comments/completed criteria are not regenerated. M1 index/milestone administration is reconciled separately against actual acceptance evidence.

## Commands

```bash
# Offline plan/DAG/reference/canonical-rendering validation (no GitHub writes)
uv run --frozen python scripts/sync_decisions.py
# Read-only external migration preflight; records the concrete scoped baseline locally
uv run --frozen python scripts/publish_slam_revision.py --preflight
# Apply the already owner-approved Phase 3 inventory using committed document references
uv run --frozen python scripts/publish_slam_revision.py --apply --reference-ref <pushed-commit>
# Read-only external verification of bodies, metadata and native relationships
uv run --frozen python scripts/verify_publication.py
```

`sync_decisions.py --write-index` regenerates [the current issue index](issue-index.md) offline. `--apply` routes to the current scoped publisher. `validate_plan.py` still validates the original immutable snapshot; current validation additionally checks the new plan.

The publisher defaults to offline validation. Explicit preflight reads authenticated owner/repository, milestones, existing issues and known native relationships before mutations. Missing future indices/tasks are created only within the approved M2–M5 inventory; labels, bodies, milestone membership, parent links and prerequisite edges are verified. Existing M0/M1/unrelated issues are preserved, not forced into an exact repository-wide issue count or historical all-open assumption.

Writes stop on unexpected/concurrent edits, mismatched metadata or uncertain responses. Resume by reading target state and adopting only a matching approved creation; never automatically retry an uncertain write or overwrite a later owner amendment. Record mapping progress after each confirmed creation and use pinned pushed document references so new ADR links are reviewable before merge.

## Acceptance and checks

Use `bash scripts/check` from [development](../docs/development.md). Meaningful planning tests cover stable IDs/M1 objects, acyclic semantic prerequisites, early replay/scoring isolation, conditional Kimera independence, rendering, completed-criterion preservation and scoped publisher restart/concurrent-edit behavior. Actual read-back additionally verifies GitHub identities, bodies/metadata/children/blockers and preserved records.

These establish planning consistency, not SLAM builds, model fit, inference, flight or experiment results. Runtime work remains unimplemented until individually selected and approved. The [revision record](../docs/decisions/slam-plan-revision.md) lists retained/revised tasks and actual pilot gates.
