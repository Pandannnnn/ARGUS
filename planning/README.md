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

`vlm-revision.json` is the current 53-task plan, including the six later Run setup tasks approved on 2026-11-04. Original `issues.json`, `published.json`, and the first ADR supplement remain historical snapshots. `vlm-published.json` records the combined current issue mapping after publication. Use `sync_decisions.py` for offline validation; external publication requires explicit authorization and respect for the current publication scope. Read `docs/workflows/grill.md` before implementation; approval of this backlog is not implementation approval.

## Approved Run setup supplement

The [Run setup revision and Q1–Q12 interview](../docs/decisions/run-setup-plan-revision.md) and [ADR 0023](../docs/adr/0023-run-configuration-and-mission-authority.md) supplement the VLM plan without replacing its research/model requirements. New planning IDs are M2-CFG01, M2-CFG02, M2-UI01, M3-CFG01, M4-CFG01 and M5-CFG01. The M2/M4 acceptance tasks and M5 repeated-trial task gain the corresponding dependencies. All M0/M1 task and milestone contracts remain unchanged.

This approval covers repository planning/docs only. M2–M5 task specifications remain unpublished, with no new GitHub issue numbers or changes to the live backlog. `run_setup_revision` identifies the supplement in the machine-readable plan. Each future implementation task still needs its own reviewed contract, issue-specific owner authorization, branch and PR. Profile selection cannot grant mission authorization or claim that external runtime processes have been reconfigured.

## Active scope

The owner selected M1 only and explicitly requested permanent deletion of M2–M5 GitHub issues. `vlm-revision.json.publication_scope` prevents the publisher from recreating those issues; their task specifications remain unpublished local roadmap data. `vlm-published.json` contains only current M0/M1 issue mappings, and the issue index contains no deleted later-issue URLs. Earlier publication snapshots are historical and may contain retired URLs. The verifier checks the retained 17 issues, with only 15 M1 issues open.
