# Working in ARGUS

Read `GLOSSARY.md` for project terms. Before changing mission authorization, flight integration, frames, spatial memory or research assumptions, read `docs/architecture.md` and the relevant records indexed in `docs/adr/README.md`. Read the selected live GitHub issue as the current work contract; `planning/issues.json` is the original publication snapshot and `planning/decision-amendment.json` records the approved ADR supplement.

M1 alone is the initial implementation. The current research layer is `planning/evidence-revision.md` and ADR 0029, approved under #180; SLAM and mandatory fine-tuning are not prerequisites for the new study. Its milestones (owner-approved 2026-12-14, #206) are M3 evidence checking, M4 grounded interactive reconnaissance and M5 pilot, freeze and formal evaluation; the previous SLAM/multi-UAV/fine-tuning scope is in "Deferred". M2 and `planning/slam-revision.json` retain historical implementation/publication contracts, not the new research roadmap. For SLAM, pose-history/alignment or experiments, read ADRs 0025–0027 and `docs/slam-interface.md`. Documentation and issue updates do not authorize runtime implementation.

- Implement only the selected issue's scope. The repository foundation does not implement its planned operational capabilities.
- Use one implementation issue, one scoped branch and one PR; keep review fixes in that PR. See `CONTRIBUTING.md` for the issue/branch contract.
- Every PR updates `README.md` itself when it changes what the README describes (capabilities, status, run steps, layout). When a grill or PR changes or adds an architecture-level decision, the same PR updates or adds the ADR and the owner approves its text on the PR before merge (`docs/adr/README.md`).
- Every PR gets a posted review before it merges: findings first, then fixes in the same PR. An author does not merge their own unreviewed PR. Retarget a stacked PR to `main` once its base merges; never merge it into the already-merged branch.
- After merge, verify acceptance on `main`, post an evidence comment on the issue (final commit, checks, review, merge) and tick its acceptance boxes. Keep the issue open until acceptance holds. `CONTRIBUTING.md` has the PR rules in full.
- Keep application behavior inside its capability/use-case slice. Missions owns authorization and lifecycle; Spatial Memory owns evidence projection and revisions.
- OpenClaw submits proposals through permitted tools. Operator approval and backend validation precede flight dispatch; PX4 owns flight control/failsafes.
- Preserve observation evidence and stable pose references. Keep evaluator-only ground truth outside online decisions.
- Before completion, run the relevant commands in `docs/development.md` and report the final commit, checks and actual integration evidence. Mocked checks do not establish real flight/model behavior.
- Preserve unrelated work, stage explicit paths, and keep credentials, datasets, model weights and generated run artifacts outside Git.
- Do not add AI attribution (`Co-Authored-By` AI trailers, "Generated with" footers) to commits, merges, PRs or issue comments; see `CONTRIBUTING.md`.
- Issue publication or a planning label does not start agent workers or authorize merging. Follow the user's selected implementation scope and review instructions.
- Parallel agents share this clone, so keep the main checkout on a clean `main` and work in a worktree under `../ARGUS-worktrees/`:
  - Implementation: `git worktree add ../ARGUS-worktrees/<issue>-<summary> -b codex/<issue>-<summary> origin/main`.
  - Review: fetch the head (`git fetch origin pull/<pr>/head`), work on a detached copy, `git worktree add --detach ../ARGUS-worktrees/review-<pr> FETCH_HEAD`, and push fixes with `git push origin HEAD:<pr-branch>`, never `--force`; a fork PR's branch lives in the fork, so push there instead (needs "allow edits by maintainers"). If the push is rejected, fetch and re-check.
  - Once its PR is open, the implementer moves on and pushes to that branch only when asked; review fixes come from the reviewer.
  - Remove the worktree after merge (`git worktree remove`). A new worktree has no `.venv`, dashboard modules, ROS install or `data/`: run `uv sync --frozen --all-packages` and `npm --prefix apps/dashboard ci` (`docs/development.md`), and rebuild the ROS workspace or set `ARGUS_ROS_INSTALL`. Only one SITL stack runs on the machine at a time. Tool-managed worktrees (`.claude/worktrees/`, ignored by Git) are fine.

Before implementing an issue, follow `docs/workflows/grill.md`: record settled requirements and explicit owner approval of the current issue contract. Re-grill material changes; labels and architecture approval do not authorize implementation. Read `planning/evidence-revision.md` for the current research layer; older JSON plans remain historical snapshots. Planning publication does not authorize a future runtime task.
