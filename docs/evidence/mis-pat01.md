# MIS-PAT01 evidence: selectable survey patterns chosen by OpenClaw within bounds

Issue: [#126](https://github.com/Pandannnnn/ARGUS/issues/126). The contract is the owner-confirmed grilling record in the issue body (2026-12-05).

**Status: controlled checks pass; the live OpenClaw-to-PX4 runs are still to be recorded** (see [Live verification](#live-verification-pending)). Mocked checks do not show that OpenClaw chooses sensible patterns or that PX4 flies them.

## What was built

- **Contracts (`argus_contracts.missions`):**
  - `RoutePattern` gains `expanding_square`, `perimeter_sweep`, `sector_search` and `corridor_scan`.
  - `SurveyRequest` is what OpenClaw or an operator asks for: a pattern, catalog references and optional settings.
  - `SurveySelection` (`ExpandingSquare | PerimeterSweep | SectorSearch | CorridorScan`) is the resolved choice. Every setting is explicit, and each landmark or corridor carries its geometry.
  - `MissionProposal.survey`, `MissionEnvelope.survey` and `CompiledRoute.survey` are new. They are omitted from the serialization while null, so envelopes, proposals and routes without a survey keep their earlier hashes. `CompiledRoute.track_spacing_m` is null for patterns without passes.
- **Zone catalog:** `survey_patterns` holds landmarks, corridors and one `{default, min, max}` block per permitted pattern. It is validated at startup: every reference lies inside the edge margin, IDs are unique, corridor turns are at most 90°, a perimeter inset is at least the margin and still leaves a perimeter, and bounds stay inside the contract limits.
  - `demo-zone-a` permits all four patterns.
  - `generate_flood_scene.py` (generator version 2) gives each generated zone the launch pad and the school as landmarks, and a pad-to-school corridor. People never place a landmark.
- **Missions (`patterns.py`, `routes.py`):** `build_envelope` resolves the request for every entry point (proposal, manual, modify).
  - It refuses unknown references, missing or extra settings, settings outside the bounds, and patterns the zone does not permit.
  - The compiler builds deterministic waypoints and refuses a pattern that would leave the edge margin. Its refusal gives the most legs, the largest radius or the largest width that fits.
  - It also refuses a route over the mission's duration limit, and a selection the catalog no longer resolves to the same references. The minimum safe altitude is rechecked.
- **Agent (`features/agent/tools.py`):**
  - `submit_proposal` takes an optional `survey`.
  - `list_zones` and the opening snapshot list each zone's permitted patterns, landmark and corridor IDs and labels (no coordinates), defaults and bounds.
  - Every refused proposal is recorded as `AgentProposalRefused{reason, detail, zone_id, survey}`, as well as being returned to the model.
  - The instructions say when each pattern fits.
- **Console:**
  - The mission page shows the survey pattern and its settings, the landmark or corridor on the route sketch, the waypoints, the generator and the route hash.
  - The approve dialog names the route that approval covers.
  - Modify keeps the revision's pattern unless the operator chooses the zone's lawnmower.

## How each decision of the record is met

| Record point | As built |
|---|---|
| Keep the lawnmower; add expanding square, perimeter sweep, sector search and corridor scan in one PR | All five compile in `routes.py`/`patterns.py`. The lawnmower is unchanged: same waypoints, `lawnmower/1`, and an envelope or route without a survey serializes as before. |
| OpenClaw selects a pattern and its bounded settings from the scenario catalog | `submit_proposal.survey`, whose choices are listed per zone from `survey_patterns`. OpenClaw never sends coordinates or waypoints. |
| The backend resolves landmarks and corridors, applies defaults and bounds, and computes deterministic waypoints | `resolve_survey` puts the resolved selection, defaults applied, into the envelope. `compile_route` is a pure function of the envelope and the catalog entry. |
| Reject and record unknown references, invalid settings, or routes beyond zone or flight limits, with an actionable reason | 422 `malformed` / `out_of_envelope` with the known IDs, the bounds, or what fits. OpenClaw refusals are recorded as `AgentProposalRefused`, counted on the analysis and returned to the model once. A refused request creates nothing. |
| Show the pattern, settings and compiled route to the operator | Mission page: survey pattern, settings, sketch, waypoints, generator and route hash; also in the approve dialog. |
| Approval binds the exact reviewed route revision; revised proposals go through review again | The resolved selection is part of the envelope, so the authorization hash binds it. The route is a deterministic function of the envelope and catalog entry, and any catalog change makes it `zone_changed` at dispatch. Changing the pattern is a new revision: it withdraws an approval, and the old revision or hash is refused (`stale_revision` / `hash_mismatch`). |
| Test deterministic compilation, invalid requests, route bounds and revision binding | See [Controlled checks](#controlled-checks). |
| One real OpenClaw-to-PX4 SITL run per new pattern, plus a lawnmower regression check | **Pending.** See below. |

## Controlled checks

- `apps/backend/tests/test_patterns.py`:
  - **Geometry:** the analytic waypoints of each pattern, including a mitred corridor bend.
  - **Edge margin:** every leg of every pattern stays 2 m inside three irregular convex zones.
  - **Determinism:** equal inputs give equal routes and hashes, also after reformatting the catalog.
  - **Defaults:** omitted settings take the catalog defaults, and the defaults are explicit in the envelope hash.
  - **Altitude:** every route flies at the zone altitude, above the minimum safe altitude.
  - **Refusals:** each unknown reference, missing or extra setting and out-of-bounds setting, a pattern the zone does not permit, a route reaching outside the zone (the refusal's suggested setting then fits), a route over the duration limit, and a catalog change after compilation.
  - **Catalog validation.**
  - **Over HTTP:** the proposed pattern is shown resolved with its route, and an invalid one creates nothing. Approval binding: the pattern revised on an approved mission withdraws the approval, the old revision and hash are refused, and the dispatched command carries exactly the reviewed waypoints. Manual missions can also choose a pattern.
- `apps/backend/tests/test_agent.py`, with the scripted OpenClaw:
  - a pattern chosen through `submit_proposal`, with the tool schema and zone snapshot checked;
  - an unknown landmark refused, recorded as `AgentProposalRefused` and corrected once;
  - out-of-bounds or unknown patterns never becoming missions.
- `packages/contracts/tests/test_mission_contracts.py` and fixtures:
  - earlier hashes are unchanged;
  - the survey changes the authorization hash;
  - request validation;
  - the route's pattern must match its survey.
- `simulation/tests/test_flood_scene.py`: every generated zone compiles every pattern with its defaults above its minimum safe altitude, and landmarks do not depend on where people are.
- `apps/dashboard/src/app/App.test.tsx`: the console shows the pattern, the approve dialog names the route, and Modify keeps or drops the pattern.

## Live verification (pending)

Live verification needs one OpenClaw proposal, approval, dispatch and PX4 SITL flight for each of the four new patterns, plus one lawnmower flight.

- Follow the README section "Run the M1 demo in simulation", with `PX4_GZ_WORLD=argus_flood`. Its zone is `demo-zone-a`, which permits every pattern.
- The model chooses the pattern, so each report is worded to suggest one.
- One flight per stack is the safe assumption ([#73](https://github.com/Pandannnnn/ARGUS/issues/73)). The PX4 watchdog restarts a stalled PX4 between flights. If a dispatch is refused for pre-flight, stop and restart the stack.

Terminal 2, after the OpenClaw gateway is ready:

```bash
export PX4_GZ_WORLD=argus_flood
export ARGUS_OPENCLAW_TOKEN="$(cat ~/.openclaw-argus/argus-gateway.token)" ARGUS_OPENCLAW_MODEL=openai/gpt-6-sol ARGUS_EXECUTOR_TIMEOUT_S=7200
uv run --frozen argus-admin openclaw check-tools
bash simulation/scripts/sitl_executor.sh console
```

Terminal 5, after **Start run** in the console. Emit one report, then review, approve and dispatch the proposal and wait for it to land before the next:

```bash
R=$(ls -td data/runs/exe01-console-* | head -1)
eval "$(python3 -c "import json, shlex; d=json.load(open('$R/console.json'))['env']; print('\n'.join(f'export {k}={shlex.quote(str(v))}' for k,v in d.items()))")"
# expanding square (expected: expanding_square from staging-pad)
uv run --frozen argus-admin reports emit demo-zone-a "Shouting heard somewhere close to the dry staging pad; exact spot unknown, search outward from the pad."
# sector search (expected: sector_search around school-side)
uv run --frozen argus-admin reports emit demo-zone-a "A person keeps appearing and disappearing on the school side of the zone; search that spot repeatedly."
# perimeter sweep (expected: perimeter_sweep)
uv run --frozen argus-admin reports emit demo-zone-a "Debris piled along the edges of the zone; people may be trapped along its boundary."
# corridor scan (expected: corridor_scan along school-axis)
uv run --frozen argus-admin reports emit demo-zone-a "Residents wading along the line from the staging pad towards the school."
# lawnmower regression (expected: no survey, lawnmower/1)
uv run --frozen argus-admin reports emit demo-zone-a "Flooding everywhere in the zone; families could be anywhere."
```

Before each run ends, read the run back:

```bash
python3 simulation/scripts/qa_readback.py --run-dir "$R" --redeliver
```

**Expected evidence, per flight:**
- `AgentProposed` with zero refused proposals, or `AgentProposalRefused` followed by a corrected proposal.
- The revision's `envelope.survey` names the expected pattern and catalog reference.
- The route shows the matching `generator_version` and waypoints, with a hash equal to `MissionApproved.payload.route_hash` and `ExecutionQueued.payload.route_hash`.
- One execution: claimed, accepted, started, completed; landed and disarmed near the origin.
- The executor trace follows the reviewed waypoints at the zone altitude, within the approved speed.
- For the lawnmower flight: no `survey`, `lawnmower/1`, and the same waypoints as [M1-VAL01](m1-val01.md).

If the model picks a different pattern for a report, record it, reject the mission, and re-word the report or end the run and start another.
