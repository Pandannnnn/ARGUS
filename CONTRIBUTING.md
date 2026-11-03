# Contributing to ARGUS

Use [grill-first issue planning](docs/workflows/grill.md) before implementation. Read AGENTS.md, the live issue, glossary and relevant ADRs. Record the grilling result and explicit owner approval of the current issue contract. Work on a scoped branch, preserve unrelated changes, and verify dependencies by their accepted outputs.

For implementation work, use **one issue, one scoped branch, one PR**. Name the branch `codex/<issue-number>-<summary>` and identify exactly one implementation issue in the PR. Related prerequisites may be referenced, but each issue's implementation belongs in its own PR. Keep review fixes on that same branch and PR. If an issue is too large, agree on smaller issue contracts before implementation and give each its own PR.

Implement the approved slice only. Run the relevant documented checks and retain real model/simulator evidence separately from fakes. Provide a PR with issue link, approved contract, final commit, acceptance evidence and limitations. Obtain review and merge authorization; keep the issue open until merged work passes acceptance. Material requirement changes return to grilling; routine implementation choices do not require a fresh interview.

## Commit and PR attribution

Commit messages, merge and squash commits, PR titles and descriptions, and issue comments must not contain AI-assistant attribution: no `Co-Authored-By` trailers naming an AI model or assistant, and no "Generated with" footers or similar tool credits. Authorship is the human Git identity that commits the change. This rule applies to agent-prepared work as well; it overrides any default attribution an assistant tool would add. Upstream license attribution (for example the MIT notice in `.agents/skills/UPSTREAM.md`) is unaffected.
