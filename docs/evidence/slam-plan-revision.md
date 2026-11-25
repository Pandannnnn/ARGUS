# SLAM planning migration verification — 2026-11-25

Contract: [PLAN-SLAM01 / #78](https://github.com/Pandannnnn/ARGUS/issues/78). Owner approval covers [Q1–Q15 and the complete Phase 2 plan](../decisions/slam-plan-revision.md). This record establishes documentation/planning and GitHub migration results, not runtime SLAM, model, flight or experiment acceptance.

## Source and preservation

Work used `codex/78-slam-plan-revision` in a separate worktree, based on main `3c90690` after the Docker PR merge. The original checkout and unrelated work were preserved. Every new issue reference is pinned to pushed source commit `67957f5cbd97cdd8628bdd70927a393b477ea60c`; remote Git blob identities were compared with approved local document/plan bytes before publication.

Original `issues.json`, `published.json`, `decision-amendment.json`, `vlm-revision.json` and `vlm-published.json` remain unchanged. All 53 existing planning IDs and all 15 M0/M1 task objects are preserved. New required tasks are RES01/VIN01/EVL01; Kimera is conditional, with no mandatory dependants. Only the ORB spike and raw replay move milestones. Native milestone placement follows explicit metadata, not historical ID prefixes.

The final delivery commit and CI results are recorded in the PR for #78; the pinned source commit above identifies the approved scientific documents independently of later publication mappings.

## Local checks

`bash scripts/check` passed on the final code: **416 Python tests**, **16 dashboard tests**, Ruff format/lint, immutable-original/current-plan validation, API/type drift checks, TypeScript/format checks and production dashboard build. This includes **29 planning tests**. Existing dependency warnings remain in the test output and do not establish integration failures or successes.

Planning regressions cover semantic early RQ1 isolation, conditional Kimera independence, completed-contract preservation, canonical rendering, lost creation responses, later owner edits, stale pushed source content, cancelled M1 children, uncertain milestone closure, read-only transport retries and blocking the historical initial publisher from applying an obsolete plan. Current contract references and modified local Markdown links were checked; `git diff --check` passed.

These are controlled checks. No ROS build, real SLAM, detector/VLM inference, model/dataset download, training, flight or scientific comparison was run by this revision. Existing M1 acceptance remains separately evidenced.

## Live publication and read-back

| Check | Verified result |
|---|---|
| Current plan | 57 tasks and six indices; 63 actual mappings in `planning/slam-published.json`. |
| New publication | 42 future tasks and four indices, **46 new issues #79–#124**, with new GitHub identities. Deleted issue numbers were not reused. |
| Milestones | Existing milestone IDs reused; M2–M5 titles/descriptions updated. Index issues are [M2 #79](https://github.com/Pandannnnn/ARGUS/issues/79), [M3 #80](https://github.com/Pandannnnn/ARGUS/issues/80), [M4 #81](https://github.com/Pandannnnn/ARGUS/issues/81), [M5 #82](https://github.com/Pandannnnn/ARGUS/issues/82). |
| Contracts | All 46 new readable/canonical bodies, owner assignments, labels, open planning state, milestone membership and pinned references match the approved renderer. |
| Native relationships | Exact child sets for all six indices, **57 child links**, and exact prerequisite sets for all 57 tasks, **161 links**, read back after writes. |
| Existing records | 17 original mapping identities retained. Preflight captured 21 existing issues; all signatures remain as recorded except the explicitly approved M1 index reconciliation. Existing native M0/M1 relationships remain intact. |
| M1 administration | All 14 child contracts were closed with reason `completed`, required headings/links/native prerequisites were verified, and the accepted owner hands-on QA evidence was read and content-bound. Index #2 criteria were reconciled and it and milestone #2 closed with read-back confirmation. This adds no new flight claim. |
| Unrelated work | #70, #73 and #75 preserve their existing bodies/metadata and remain separate; #78 stays open for PR review/merge. |

Publication stopped on transport failures rather than retrying uncertain writes. The failing #94 dependency request was read back before resume. When WSL GitHub connectivity failed, the same authenticated owner and scoped publisher functions were used through a temporary persistent Windows HTTP transport; no network configuration was changed. The checkpoint mapping prevented duplicate issue creation. After completion, a fresh full read-back verified the contracts, milestones, native relationships and preserved records.

The scoped before-state, approved plan digest, creation intents/signatures and confirmed M1 reconciliation are recorded in [slam-migration.json](../../planning/slam-migration.json) and [slam-published.json](../../planning/slam-published.json). The [issue index](../../planning/issue-index.md) contains actual current links.

Publication and this verification do not authorize runtime implementation, worker dispatch, training or merging. Each future runtime issue still requires its own current contract and explicit owner approval.
