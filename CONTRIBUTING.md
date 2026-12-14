# Contributing to ARGUS

Use [grill-first issue planning](docs/workflows/grill.md) before implementation. Read AGENTS.md, the live issue, glossary and relevant ADRs. Record the grilling result and explicit owner approval of the current issue contract. Work on a scoped branch, preserve unrelated changes, and verify dependencies by their accepted outputs.

For implementation work, use **one issue, one scoped branch, one PR**. Name the branch `codex/<issue-number>-<summary>` and identify exactly one implementation issue in the PR. Related prerequisites may be referenced, but each issue's implementation belongs in its own PR. Keep review fixes on that same branch and PR. If an issue is too large, agree on smaller issue contracts before implementation and give each its own PR. A PR stacked on another PR's branch is retargeted to `main` once its base merges; never merge it into the already-merged branch.

Implement the approved slice only. Run the relevant documented checks and retain real model/simulator evidence separately from fakes. If the change alters anything `README.md` describes (capabilities, status, run steps, layout), the same PR updates the README. If a grill or the PR changes or adds an architecture-level decision, the same PR updates or adds the ADR, and the owner approves the ADR text on the PR before merge (see the standing rule in the [ADR index](docs/adr/README.md)). Provide a PR with issue link, approved contract, final commit, acceptance evidence and limitations. Material requirement changes return to grilling; routine implementation choices do not require a fresh interview.

Every PR gets a posted review before it merges: post the findings first, then make the fixes in the same PR. An author does not merge their own unreviewed PR; obtain review and merge authorization. After merge, verify acceptance on `main`, post an evidence comment on the issue (final commit, checks, review, merge) and tick its acceptance boxes. Keep the issue open until merged work passes acceptance.

## Commit and PR attribution

Commit messages, merge and squash commits, PR titles and descriptions, and issue comments must not contain AI-assistant attribution: no `Co-Authored-By` trailers naming an AI model or assistant, and no "Generated with" footers or similar tool credits. Authorship is the human Git identity that commits the change. This rule applies to agent-prepared work as well; it overrides any default attribution an assistant tool would add. Upstream license attribution (for example the MIT notice in `.agents/skills/UPSTREAM.md`) is unaffected.
