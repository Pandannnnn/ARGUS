# Foundation verification

Verified locally on 2026-11-03 with Python 3.12.3, Node 24.16.0 and uv 0.12.21.

- Ruff formatting/lint passed.
- 14 pytest cases passed: health-only API surface, metadata validity and publication-plan integrity.
- One upstream Starlette TestClient/httpx deprecation warning remains; it is not suppressed.
- All 39 task contracts and six milestone indices rendered with resolved dependency targets and valid expandable JSON; the largest body was below GitHub's issue-body limit.
- TypeScript and Prettier checks passed; the Vite production build passed.
- Chromium smoke checks at 1440x1000 and 390x844 verified the real local backend proxy, honest empty states, no operational controls and no horizontal overflow. A failed health request displayed the explicit unavailable state.
- Independent scaffold visual review: ship at the deliberately narrow foundation scope, with no material fixes. Final branding and operational layout remain deferred.

The initial published commit `80cad2d` passed both jobs in [GitHub Actions run 41514570272](https://github.com/Pandannnnn/ARGUS/actions/runs/41514570272). This is remote foundation evidence; later commits have their own CI runs.

Initial publication read-back verified the private repository, 45 complete issue contracts (39 tasks plus six indices), owner assignments, priority/area/type labels, six milestones, 39 native child relationships and 89 native prerequisite relationships. `planning/published.json` records the actual IDs/URLs; `scripts/verify_publication.py` now audits that publication plus the approved decision-record supplement.

No actual OpenClaw, ROS 2, PX4, Gazebo, sensor or flight integration was executed. Generated screenshots and local dependency caches remain outside Git.

## Decision-record supplement — 2026-11-03

Recovered the completed interview into 17 ADRs, all 42 final question outcomes, a project glossary and explicit unresolved validation gates. M1 remains the sole initial implementation target; M5's name now reflects its existing repeated-trial/results requirements.

Local `bash scripts/check` passed with 18 tests, including four amendment checks covering preservation of completed criteria, idempotent rendering and rejection of later title/body edits or removed completed criteria. Ruff, both plan validators, TypeScript/Prettier and the dashboard build passed. The existing Starlette/httpx warning remains. No application behavior changed, so browser and real flight/model checks were not repeated.

Additional offline review checked 127 local Markdown links, all 42 question mappings and previews of all 45 live-body amendments. Readable references match canonical TicketSpec JSON, checked criteria and dependency IDs are preserved, and the original `planning/issues.json` and `planning/published.json` remain unchanged. The [planning workflow](../planning/README.md) provides the external read-back command for amended bodies, six milestones and native relationships; offline validation alone does not establish that a GitHub write succeeded.

## Approved VLM/workflow revision — 2026-11-03

Local full checks passed with 21 tests, both plan layers validated, Python/frontend checks and dashboard build. Three new tests preserve M1 scope/dependencies, validate eight new tasks without backward M2 training blockers, and compare readable grilling/approval fields with TicketSpec source. A local scan verified 154 Markdown references. No model, dataset, training or simulator acceptance is claimed by these checks. The issue publisher retains original snapshots and uses an additional current mapping.

## Final publication and M1-only GitHub scope

The VLM revision was published and read back as 53 issue contracts and 116 native prerequisite links. The owner then requested only M1 and ultimately permanent deletion of M2–M5 issues. Final read-back verified 17 retained contracts, two published indices and 35 prerequisite links: 15 M1 issues open, two completed M0 issues, and all 36 later issues absent. Every retained body and TicketSpec retains ADR references and grilling/approval records. Later task specifications remain unpublished locally; current publication scope prevents accidental recreation. Original publication snapshots are historical.

Final local checks pass with 22 tests, including deleted-link/index scope coverage, both plan validators, Python/frontend checks and build. No runtime, model, dataset download, training or flight behavior was implemented or accepted by this documentation/planning work. The README now says initially two SLAM pipelines, with additional methods subject to the same future admission gates.
