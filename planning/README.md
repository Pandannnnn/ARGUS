# Implementation plan

`issues.json` preserves the original approved issue-publication snapshot. Each task has a stable planning ID, milestone, priority, area, explicit prerequisite IDs, acceptance criteria and verification. The GitHub issue becomes the current contract after publication; do not automatically overwrite later amendments from this snapshot.

The publication tool generates the readable contract and expandable `ticket-spec/v1` JSON from the same source. It creates milestone indices, native child relationships and native blocked-by dependencies, with no agent dispatcher or automatic merging.

```bash
uv run --frozen python scripts/validate_plan.py
uv run --frozen python scripts/publish_plan.py
```

The second command defaults to offline validation. `--apply` is an explicit initial publication operation using the authenticated GitHub CLI. It reads target state first and stops on uncertain writes; inspect GitHub state before resuming. It does not amend existing task bodies.

After initial publication, `published.json` records actual issue/milestone URLs and IDs. An index of those links is generated in `issue-index.md`. No future implementation or agent worker is authorized merely by publishing this plan.
