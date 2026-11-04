# Zone catalog

Known search zones for mission proposals and manual missions (M1-MIS01). Each file is one zone: its `mission_enu` polygon (metres, origin at the UAV's PX4 local origin), the UAVs allowed to fly it, and hard `caps` on altitude, speed and simulated duration. The backend validates every file at startup and refuses proposals or edits that name an unknown zone, a UAV outside `uav_ids`, or limits beyond the caps (`out_of_envelope`).

Each zone also has a reviewed `route` block, so proposals cannot choose setpoints. It holds `pattern` (`lawnmower`, which needs a convex polygon), `altitude_m` and `cruise_speed_m_s` (within the caps), `track_spacing_m` and `edge_margin_m`. Every mission revision compiles its route from these (M1-VAL01). A route whose altitude or speed falls outside the mission's limits, or whose estimated duration exceeds them, is refused.

A polygon says nothing about obstacles. A zone is only flyable (`readiness` passes) once `scenario_verification: {scene, evidence}` records a check of its compiled route against the simulated scene, with `evidence` the repository path of that record. Recording it does not change existing routes. Changing the polygon, UAVs, caps or route settings marks routes compiled earlier as `zone_changed`.

Changing a zone is a reviewed code change. `fixtures/zones/` holds illustrative examples only.
