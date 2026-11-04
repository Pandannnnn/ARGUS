# M1-VAL01 evidence: compiled demo-zone-a route against the smoke scene

Issue: [#15](https://github.com/Pandannnnn/ARGUS/issues/15). Recorded 2026-11-04 on the owner's development machine (the same host and pins as [M1-SIM01](m1-sim01.md)).

This covers two things:
- **Analytical evidence** that the route stays inside the zone and within its limits.
- **One real SITL flight** of the compiled route through the M1-SIM01 developer smoke node.

It is not authorized ARGUS dispatch. The smoke node has no mission authority and is not the executor (M1-EXE01). It does not command speed (see *Findings*).

## Compiled route

`argus-admin routes export-smoke demo-zone-a` at commit `ad40cf1a1192b472d6ebf18fa4ba0d5d7ccb0df0`:

| | |
|---|---|
| Zone | `demo-zone-a`: 20 m square, `mission_enu` (−10…10 m east and north) |
| Settings | `lawnmower`, altitude 5 m, cruise 2 m/s, spacing 4 m, edge margin 2 m |
| Generator | `lawnmower/1` |
| Route hash | `sha256:45f2199823d3d67f87857d2109eede50003dcccbd5e19410199afac1f4053d86` |
| Zone digest | `sha256:448686c9244ba819e13e4283a8ca242fb7afd613206dd14365d0d9757164a3b0` |
| Waypoints (east, north at 5 m) | (0,0) → (−8,−8) → (8,−8) → (8,−4) → (−8,−4) → (−8,0) → (8,0) → (8,4) → (−8,4) → (−8,8) → (8,8) → (0,0) |
| Horizontal length | 118.627 m (2 × 8√2 + 5 × 16 + 4 × 4) |
| Estimated duration | 83.2 simulated s = 1.2 × (118.627 / 2 + 2 × 5 / 1) |

Any mission revision of this zone whose limits contain 5 m and 2 m/s gets this same route and hash. The limits never change the waypoints; they only accept or refuse the route.

## Analytical checks

These are covered by `apps/backend/tests/test_routes.py`:
- **Waypoints:** the expected waypoints are produced exactly, at 5 m in `mission_enu`.
- **Every leg, sampled:** at least 2 m from every zone edge and inside the polygon, for the demo square and three other convex zones (including a clockwise one and a triangle).
- **Determinism:**
  - Equal inputs give the same route and hash, including from a reformatted zone file.
  - Recording scene verification does not change the route.
- **Refusals:**
  - Altitude, speed or duration outside the limits is refused as `out_of_envelope`.
  - Non-convex zones, an origin within the margin, or no fitting pass are refused as `unsupported_geometry`.
  - Non-`mission_enu` frames are refused.

**Scene:** `sitl_smoke.sh` runs PX4 v1.17.0 `gz_x500` in PX4's default Gazebo world (no `PX4_GZ_WORLD` is set). That world is a flat ground plane with no structures, so nothing occupies the zone's airspace at 5 m. The square is the obstacle-free area for this scene only. It is not a geofence, and it says nothing about any other world.

## SITL flight

Run `data/runs/sim01-20261104T092321Z` (git-ignored; its `env.txt` records `argus_commit=ad40cf1`). Command:
```bash
uv run --frozen argus-admin routes export-smoke demo-zone-a --output <route.yaml>
ARGUS_SMOKE_ROUTE=<route.yaml> bash simulation/scripts/sitl_smoke.sh
```

**Result:**
- Smoke result `passed`: flight completed, timestamps consistent (2419 samples, offsets 0 / 0 / 12 ms min / median / max, no non-monotonic samples).
- Flight: armed at 10.3 sim s, reached 5 m at 17.2 s, finished the route at 45.9 s, landed and disarmed at 57.2 s. Maximum altitude 5.22 m.

| Milestone | Target (east, north) | Reached at (east, north, up) |
|---|---|---|
| waypoint 1 | −8, −8 | −7.78, −7.69, 4.95 |
| waypoint 2 | 8, −8 | 7.64, −7.80, 5.05 |
| waypoint 5 | −8, 0 | −7.91, −0.49, 4.99 |
| waypoint 10 | 8, 8 | 7.68, 8.16, 5.07 |
| waypoint 11 (origin) | 0, 0 | 0.22, 0.30, 5.06 |
| landed and disarmed | — | −1.16, −0.83, −0.03 |

**From `route/telemetry.jsonl`:**
- Airborne track: maximum |east| 8.09 m and |north| 8.30 m, so it came no closer than **1.70 m** to the zone edge and never left the zone.
- Route phase: maximum cross-track distance from the compiled path was 0.41 m.
- Touchdown: 1.43 m from the origin, inside the zone. This matches the M1-SIM01 observation that PX4 lands where it is, with the route velocity it still carries.

**Checksums:**
- `route.yaml`: `f92c6854ea7cbc5acfd4f31305ac4fe58cd4f776b70e3a9b4439c83974afe8f4`
- `route/summary.json`: `b1f2e112c0f3baae6871ce3213a5087f824ed06d986ca86d7d72b0cc4b9f139e`
- Every file is listed in the run's `SHA256SUMS`.

## Findings

- **Speed was not enforced in this run.** The smoke node sends position setpoints only, so PX4 used its own velocity limits.
  - Horizontal speed over 1 s windows: median 3.2 m/s, p95 8.6 m/s, max 8.9 m/s. The mean over the route was 4.15 m/s.
  - The route's 2 m/s and the zone's 3 m/s cap were therefore exceeded.
  - The overshoot at corners is why the track came within 1.70 m of the edge rather than 2 m.
  - The executor (M1-EXE01, #19) must command and enforce the route's cruise speed. This run does not show that the speed limits hold in flight.
- **The duration estimate was not tested at the commanded speed.** The flight took 46.9 sim s from arming to disarm, against an estimate of 83.2 s, but it flew about twice the planned speed. At 2 m/s the horizontal route alone takes 59.3 s; the estimate includes climb, descent and a 20% margin.
- The route geometry, its containment in the zone, and PX4's ability to fly the compiled waypoints and land at the origin are verified for this scene. On that basis `config/zones/demo-zone-a.json` records `scenario_verification` pointing here.

## Limits

- One run in one empty simulated world. Any other scene, or obstacles added to this one, needs a new check.
- No proposal, approval or dispatch was involved. Readiness and the route API were exercised by tests with controlled telemetry, not by the real executor.
