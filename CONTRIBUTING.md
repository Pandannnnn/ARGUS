# Contributing to ARGUS

Use [grill-first issue planning](docs/workflows/grill.md) before implementation. Read AGENTS.md, the live issue, glossary and relevant ADRs. Record the grilling result and explicit owner approval of the current issue contract. Work on a scoped branch, preserve unrelated changes, and verify dependencies by their accepted outputs.

Implement the approved slice only. Run the relevant documented checks and retain real model/simulator evidence separately from fakes. Provide a PR with issue link, approved contract, final commit, acceptance evidence and limitations. Obtain review and merge authorization; keep the issue open until merged work passes acceptance. Material requirement changes return to grilling; routine implementation choices do not require a fresh interview.
