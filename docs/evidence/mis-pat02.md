# MIS-PAT02 evidence: choose the survey pattern and its settings on Modify

Issue: [#163](https://github.com/Pandannnnn/ARGUS/issues/163). The contract is the owner-approved "Settled requirements" section of the issue (2026-12-11).

**Status: the controlled checks pass, and one real dashboard session against a running backend passed (no flight).** The live flight of a modified mission is still open; its steps are under [Live check](#live-check-machine-tab).

## What was built

- **Backend (`GET /api/v1/zones`):** each `ZoneView` now carries what the picker needs.
  - `survey_patterns`: every pattern the zone permits, the lawnmower first. Each entry has its `reference` kind (`landmark`, `corridor` or none), its `settings` as `{name, default, min, max, integer}`, and, for a perimeter sweep, the catalog's `laps`. `laps` is shown for information only; no request can set it (#91).
  - `landmarks` and `corridors`: the catalog entries.
  - These come from the same catalog blocks `resolve_survey` checks a request against, so the form offers exactly what the backend accepts.
  - Two geometry refusals now name the setting to change, like the others already did: "… at most 4 m fits there: choose a smaller radius_m" and "… choose a smaller width_m".
  - Modify itself is unchanged. It already accepted an operator `SurveyRequest` and validated, resolved and compiled it into a new revision (#126).
- **Dashboard (`SurveyFields` in `MissionFields`, used by Modify and the manual mission page):**
  - a **Pattern** select with only the zone's permitted patterns, shown for every mission, including a lawnmower mission;
  - a **Landmark** or **Corridor** select from the zone's catalog, shown when the pattern needs one;
  - number inputs for the pattern's settings. Each has the catalog's `min`, `max` and step (whole numbers for legs) and shows its bounds and default.
  - On Modify the revision's own pattern and settings are kept by default. Choosing another pattern starts it at the catalog defaults, keeping the landmark when it still applies. Choosing the revision's pattern again restores its reviewed settings. **Use the catalog defaults** resets them.
  - Choosing the lawnmower sends no survey, which clears it.
  - A backend refusal that names a survey setting, a landmark or corridor, or the pattern is shown beside that field. The field gets `aria-invalid` and is described by the refusal. Other refusals stay where they were.
  - The route preview is the backend's. Saving creates the new revision, and its page shows the compiled route, the sketch with the landmark or corridor, the waypoints, the generator and the route hash. The approve dialog names that route, as before. Nothing in the console computes or edits waypoints.

## How each requirement and acceptance criterion is met

| Contract point | As built | Check |
|---|---|---|
| Any pattern the zone permits: lawnmower, expanding square, perimeter sweep, sector search, corridor scan | Pattern select filled from `ZoneView.survey_patterns` | Vitest: the options of a lawnmower mission. pytest: the zone view lists the catalog, and a zone without `survey_patterns` offers only the lawnmower. Real session: the five options |
| Its landmark or corridor from the zone's catalog | Landmark or Corridor select from `ZoneView.landmarks` / `corridors` | Vitest, real session |
| Settings within the catalog bounds, defaulting to the catalog defaults | `min`/`max`/`step` on each input, bounds and default shown beside it, defaults on choosing a pattern; the backend checks again | Vitest: defaults, bounds, accessible description, an out-of-bounds value is not sent. pytest: refusals |
| The backend recompiles the route; the operator approves the new revision as today | Unchanged `POST /missions/{id}/review` (`modify`) and `approve` | pytest: a lawnmower mission modified to each pattern and back. Real session: 6 revisions, the last approved by its hash |
| No hand-drawn waypoints | Only `SurveyRequest` fields are sent | — |
| AC: Modify shows the picker for every mission, including a lawnmower mission, with only permitted patterns, references and bounded settings | As above | Vitest, real session `01-modify-lawnmower` |
| AC: saving creates a new revision with the chosen pattern; route, hash and sketch update; out-of-bounds or non-fitting values are refused with the backend's reason shown | New revision page from the backend. Refusals beside the field | Vitest; real session `03-*-revision`, `04-refused-radius` |
| AC: choosing the lawnmower clears the survey; keeping the current pattern is the default | No `survey` sent for the lawnmower; the kept pattern selected on open | Vitest; real session revision 6 |
| AC: Vitest and one real dashboard session (screenshots) | `App.test.tsx`; `apps/dashboard/evidence/modify-pattern-real.mjs` | Below |

**Out-of-bounds values.** The inputs carry the catalog's `min` and `max`. The arrow keys and spinner stay inside them, and the browser itself refuses to submit a typed value outside them, naming the bound. Such a value therefore reaches the backend only if the catalog changed after the page loaded, and the backend's refusal is then shown beside the setting. A value inside the bounds that does not fit the zone (for example a 6 m sector search around `school-side`) is refused by the backend, with the largest value that fits.

## Controlled checks

- `apps/backend/tests/test_patterns.py` (MIS-PAT02 section):
  - the zone view lists each permitted pattern with its reference, bounds and defaults, and the landmarks and corridors;
  - a zone without `survey_patterns` offers only the lawnmower, and a catalog `laps` is shown;
  - a lawnmower proposal is modified to each permitted pattern at the defaults the view lists. Each is a new revision with that pattern, its generator and exactly the compiled waypoints, and every route hash differs. Back to the lawnmower clears the survey and gives the original route hash again;
  - seven refused modifies (out-of-bounds and non-fitting settings, unknown landmark and corridor). Each is 422 `out_of_envelope`, names the field, and creates no revision.
- `apps/dashboard/src/app/App.test.tsx`, against the controlled fake API:
  - the kept pattern is the default and is sent unchanged;
  - choosing the lawnmower sends no survey;
  - a lawnmower mission offers all five patterns, the catalog landmarks, and bounded inputs at their defaults with their bounds as accessible descriptions. Saving sends the choice, and the new revision shows the pattern, generator, route hash and sketch landmark;
  - each pattern starts at its defaults, and choosing the kept pattern again restores its reviewed settings;
  - an out-of-bounds value is not sent;
  - the backend's refusal is shown beside the setting it names, once, and the form stays open;
  - the manual mission form sends a chosen corridor scan.

## Real dashboard session

Recorded 2026-12-11 on the owner's laptop (WSL2) with the branch's backend and dashboard:
- a separate backend on port 8163 with its own database and principals store, the shipped `demo-zone-a` catalog and a registered `uav-1`;
- the Vite dev server on port 5263 pointed at it;
- `apps/dashboard/evidence/modify-pattern-real.mjs` driving Chromium (Playwright) at 1440×1000 and at 390×844 (mobile, touch).

No PX4 or simulator ran, and nothing was dispatched. The owner's demo stack on ports 8000/5173 was left alone.

Mission `9a9d0b99`, created as a manual lawnmower mission:

| Revision | Chosen in the console | Backend generator | Waypoints, length | Route hash |
|---|---|---|---|---|
| 1 | (created: lawnmower) | `lawnmower/1` | 12, 118.6 m | `9ab78c5c…` |
| 2 | Expanding square, `staging-pad`, defaults (2 m, 8 legs) | `expanding_square/1` | 10, 45.7 m | `723ed8df…` |
| 3 | Perimeter sweep, default inset 2 m | `perimeter_sweep/1` | 7, 86.6 m | `e2172acb…` |
| 4 | Sector search, `school-side`, default radius 4 m | `sector_search/1` | 11, 44.0 m | `32a5a789…` |
| 5 | Corridor scan, `school-axis`, default width 4 m | `corridor_scan/1` | 4, 24.0 m | `bc99944e…` |
| — | Sector search, `school-side`, radius 6 m | refused 422 | — | — |
| 6 | Lawnmower (survey cleared) | `lawnmower/1` | 12, 118.6 m | `9ab78c5c…` |
| 7 | Sector search, `staging-pad`, default radius 4 m; **approved** | `sector_search/1` | 10, 36.0 m | `fbf51215…` |

- Revisions 2–6 have the same route hashes as the routes PX4 flew in [MIS-PAT01](mis-pat01.md)'s live run. The same choices give the same reviewed routes.
- The refused radius showed the backend's reason beside the Radius field ("… at most 4 m fits there: choose a smaller radius_m"), with `aria-invalid="true"`. The mission stayed at 5 revisions.
- The approve dialog named revision 7, its authorization hash and its route (sector search around `staging-pad`, 10 waypoints, route hash `fbf51215…`). The backend's approval recorded revision 7 with that hash.
- On the phone, by keyboard only, the operator opened Modify, changed the pattern with the arrow keys (sector search → corridor scan) and stepped the width from 4 to 5 m. The picker fits the 390 px width; long landmark labels are cut with an ellipsis.

The screenshots, `summary.json` (every revision's survey, route and hashes, the refusal and the approval), `zone.json` and `session.log` are in `data/pat02/real` (git-ignored).

## Live check (machine tab)

Still open: modify an **OpenClaw** proposal to each pattern, approve one and fly it in SITL. It needs the M1 demo stack. Only one SITL stack runs at a time; this check is for the machine tab.

1. Start the stack as in [MIS-PAT01's "How it was run"](mis-pat01.md#how-it-was-run) (`PX4_GZ_WORLD=argus_flood`, `sitl_executor.sh console`), then **Start run** in the console.
2. Emit the lawnmower report so OpenClaw proposes a lawnmower mission:
   `uv run --frozen argus-admin reports emit demo-zone-a "Flooding everywhere in the zone; families could be anywhere."`
3. Open the proposal in the console and click **Modify**. Check that the Survey pattern section says the revision flies the zone's lawnmower, and that the Pattern list holds exactly the five patterns.
4. For each of Expanding square, Perimeter sweep, Sector search and Corridor scan in turn, choose it (catalog defaults), **Save as a new revision**, and check the new revision's pattern, sketch, generator and route hash. Then **Modify** again.
5. Try Sector search around `school-side` with radius 6. The refusal must appear beside Radius, and no revision is added.
6. Choose **Expanding square** from `staging-pad` at its defaults, save, **Approve** (the dialog names the route hash), then **Dispatch**.
7. Record: the mission and execution IDs; that the route hash is equal across the reviewed revision, `MissionApproved` and `ExecutionQueued`; that the dispatched waypoints equal the reviewed ones; and the executor trace against the reviewed path (as in MIS-PAT01). Delete the bag and `.ulg` files once the numbers are taken.
