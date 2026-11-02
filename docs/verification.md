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

Initial publication read-back verified the private repository, 45 complete issue contracts (39 tasks plus six indices), owner assignments, priority/area/type labels, six milestones, 39 native child relationships and 89 native prerequisite relationships. `planning/published.json` records the actual IDs/URLs; `scripts/verify_publication.py` performs the read-only audit against the publication snapshot.

No actual OpenClaw, ROS 2, PX4, Gazebo, sensor or flight integration was executed. Generated screenshots and local dependency caches remain outside Git.
