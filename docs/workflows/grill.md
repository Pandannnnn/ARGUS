# Grill before implementing an issue

Invoke `$grill-me <issue URL or idea>` (or select the skill through the client). If unavailable, read the [repo-local entry](../../.agents/skills/grill-me/SKILL.md), then [grilling](../../.agents/skills/grilling/SKILL.md) when it requests that skill. Follow its dependency-ordered rounds. Reuse settled ADR decisions; ask about unresolved or changed requirements rather than repeating the entire architecture interview.

Keep the interview conversational. After shared understanding and authorization to publish, record the agreed scope, exclusions, acceptance, dependencies, verification and ADR changes in the issue. The owner must explicitly approve that current implementation contract before coding. Link an owner approval comment when available; an explicit approval in the active session also establishes authorization and may be recorded as such without impersonating a human comment. Existing session authorization persists. A populated template, assignment or readiness label is not approval.

Architecture/backlog approval authorizes planning only. Current open implementation tasks still require issue-specific scope confirmation and implementation authorization. Re-grill material changes and obtain renewed approval for affected scope; resolve routine implementation choices autonomously.

After approval, follow [the one-issue/one-branch/one-PR rule](../../CONTRIBUTING.md). Split oversized work into agreed issue contracts before coding; each implementation PR targets exactly one issue, with review fixes kept in that PR.

After implementation, record final commit, exact checks, real-integration limits, review and merge/acceptance evidence. Keep the issue open until merged work satisfies acceptance. Neither this process nor CI starts workers or automatically merges. GitHub Actions checks code/contracts; it does not automatically verify that a human interview occurred.

For later SLAM work, read the current `planning/slam-revision.json`, ADRs 0025–0027 and `docs/slam-interface.md`. The approved 2026-11-25 planning migration does not authorize future runtime tasks. Stable task IDs may retain an older milestone prefix; use their explicit milestone and live prerequisites.
