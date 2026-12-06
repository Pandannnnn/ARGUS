# Zone catalog

Known search zones for mission proposals and manual missions (M1-MIS01). Each file is one zone: its `mission_enu` polygon (metres, origin at the UAV's PX4 local origin), the UAVs allowed to fly it, and hard `caps` on altitude, speed and simulated duration. The backend validates every file at startup and refuses proposals or edits that name an unknown zone, a UAV outside `uav_ids`, or limits beyond the caps (`out_of_envelope`).

Each zone also has a reviewed `route` block, so proposals cannot choose setpoints. It holds `pattern` (always `lawnmower`, the default survey, which needs a convex polygon), `altitude_m` and `cruise_speed_m_s` (within the caps), `track_spacing_m` and `edge_margin_m`. Every mission revision compiles its route from these (M1-VAL01). A route whose altitude or speed falls outside the mission's limits, or whose estimated duration exceeds them, is refused.

An optional `survey_patterns` block (MIS-PAT01, #126) lists what a proposal may choose instead of the lawnmower. ARGUS resolves the choice and compiles the waypoints; see [Survey patterns](../../docs/interfaces.md#survey-patterns-mis-pat01).

- `landmarks`: `{landmark_id, label, position_m: [east, north]}` that a report can refer to ("near the school"). Each must lie `edge_margin_m` inside the zone.
- `corridors`: `{corridor_id, label, path_m: [[east, north], …]}` centre lines (2 to 16 vertices, turns of at most 90°), also inside the edge margin.
- One block per permitted pattern, each setting as `{default, min, max}`:
  - `expanding_square`: `track_spacing_m`, `max_legs`;
  - `perimeter_sweep`: `inset_m`. `min` must not be below `edge_margin_m`, and `max` must leave a perimeter;
  - `sector_search`: `radius_m`;
  - `corridor_scan`: `width_m`. Its lanes are at most `route.track_spacing_m` apart.

  A pattern without a block is refused for this zone. Every pattern flies at the route's altitude and speed.

Landmarks and corridors come from reviewed scene structure, never from evaluator truth (the answer key), so a pattern's start point cannot leak where people are. `demo-zone-a` names the staging pad, a point facing the school north of the zone (the school itself is outside the zone in `argus_flood`) and a north–south corridor through the pad. Zones generated for flood scenes name the launch pad, the school and a corridor between them.

A polygon says nothing about obstacles. A zone is only flyable (`readiness` passes) once `scenario_verification: {scene, evidence}` records a check of its compiled route against the simulated scene, with `evidence` the repository path of that record. Recording it does not change existing routes. Changing the polygon, UAVs, caps, route settings or survey patterns marks routes compiled earlier as `zone_changed`.

Changing a zone is a reviewed code change. `fixtures/zones/` holds illustrative examples only.
