# Implementation plan

`issues.json` preserves the original approved issue-publication snapshot. Each task has a stable planning ID, milestone, priority, area, explicit prerequisite IDs, acceptance criteria and verification. The GitHub issue becomes the current contract after publication; do not automatically overwrite later amendments from this snapshot.

`decision-amendment.json` supplements that snapshot with the owner-requested retrospective ADRs, glossary, per-issue decision references and scope notes. It covers all 39 tasks and six indices. M1 alone is the initial implementation; M2–M5 remain later work. It also clarifies the existing M5 trial/results scope by renaming the milestone **Reproducible experiments and SLAM comparison**, without adding new runtime work or marking anything complete.

The publication tool generates the readable contract and expandable `ticket-spec/v1` JSON from the same source. It creates milestone indices, native child relationships and native blocked-by dependencies, with no agent dispatcher or automatic merging.

```bash
uv run --frozen python scripts/validate_plan.py
uv run --frozen python scripts/publish_plan.py
```

The second command defaults to offline validation. `--apply` is an explicit initial publication operation using the authenticated GitHub CLI. It reads target state first and stops on uncertain writes; inspect GitHub state before resuming. It does not amend existing task bodies.

After initial publication, `published.json` records actual issue/milestone URLs and IDs. An index of those links is generated in `issue-index.md`. No future implementation or agent worker is authorized merely by publishing this plan.

## Historical initial decision-record amendment

```bash
# Offline: validate every amended reference and render all current contracts.
uv run --frozen python scripts/sync_decisions.py
# Offline: regenerate the current milestone/task index.
uv run --frozen python scripts/sync_decisions.py --write-index
# External write: apply this explicitly approved supplement to existing contracts.
uv run --frozen python scripts/sync_decisions.py --apply
# External read only: audit current contracts, metadata and native relationships.
uv run --frozen python scripts/verify_publication.py
```

The initial ADR supplement implementation preflighted the entire batch, accepts only original or already-amended bodies, preserves checked acceptance items, and rechecks each target immediately before writing. That first supplement changed only issue titles/bodies and milestone titles/descriptions. The current VLM publisher additionally creates the eight approved tasks and their native relationships. State, assignments, labels, milestone membership and native child/blocker relationships remain intact. Unexpected edits, uncertain writes or read-back mismatches stop the command; inspect live state before resuming. Future human issue amendments must be reconciled explicitly rather than overwritten by this dated supplement.

The readable contract and expandable TicketSpec JSON use the same amended context and references. The [interview record](../docs/decisions/grilling-record.md) identifies original decisions and unresolved gates, while [the ADR index](../docs/adr/README.md) records rationale.

## Approved VLM plan layer

`vlm-revision.json` is the current 47-task plan. Original `issues.json`, `published.json`, and the first ADR supplement remain historical snapshots. `vlm-published.json` records the combined current issue mapping after publication. Use `sync_decisions.py` for offline validation and `publish_vlm_revision.py --apply` for the explicitly approved revision. Read `docs/workflows/grill.md` before implementation; approval of this backlog is not implementation approval.

## Active scope

The owner selected M1 only and explicitly requested permanent deletion of M2–M5 GitHub issues. `vlm-revision.json.publication_scope` prevents the publisher from recreating those issues; their task specifications remain unpublished local roadmap data. `vlm-published.json` contains only current M0/M1 issue mappings, and the issue index contains no deleted later-issue URLs. Earlier publication snapshots are historical and may contain retired URLs. The verifier checks the retained 17 issues, with only 15 M1 issues open.
