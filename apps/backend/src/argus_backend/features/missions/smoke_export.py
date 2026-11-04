"""Write a zone's compiled route in the M1-SIM01 smoke-route format, to fly it in SITL.

This is a developer verification aid (`argus-admin routes export-smoke`), not dispatch: the
smoke node has no ARGUS mission authority. The envelope uses the zone's own caps, so the
route is the one any mission within those caps receives (same waypoints and route hash).
"""

from argus_backend.features.missions.routes import compile_route
from argus_backend.features.missions.zones import ZoneCatalog
from argus_contracts import MissionEnvelope, OperatingLimits, TaskClass, route_hash

ACCEPTANCE_RADIUS_M = 0.5
PHASE_TIMEOUT_S = 60.0


def smoke_route_yaml(zones: ZoneCatalog, zone_id: str) -> str:
    entry = zones.zones.get(zone_id)
    if entry is None:
        raise ValueError(f"unknown zone {zone_id}")
    caps = entry.caps
    envelope = MissionEnvelope(
        objective=f"SITL route check for {zone_id}",
        zone=entry.zone,
        uav_ids=entry.uav_ids[:1],
        task_classes=(TaskClass.ZONE_SURVEY,),
        limits=OperatingLimits(
            min_altitude_m=caps.min_altitude_m,
            max_altitude_m=caps.max_altitude_m,
            max_speed_m_s=caps.max_speed_m_s,
            max_duration_sim_s=caps.max_duration_sim_s,
        ),
        interruption_policy="return_to_launch",
    )
    route = compile_route(envelope, entry)
    lines = [
        f"# {zone_id} route compiled by `argus-admin routes export-smoke` (developer smoke run;",
        "# no ARGUS mission authority). Frame: mission_enu, origin at the PX4 local origin.",
        f"# generator: {route.generator_version}",
        f"# route_hash: {route_hash(route)}",
        f"# zone_digest: {route.zone_digest}",
        f"# length_m: {route.length_m:g}  estimated_duration_sim_s: "
        f"{route.estimated_duration_sim_s:g}  cruise_speed_m_s: {route.cruise_speed_m_s:g}",
        "frame_id: mission_enu",
        f"takeoff_altitude_m: {route.altitude_m:g}",
        f"acceptance_radius_m: {ACCEPTANCE_RADIUS_M:g}",
        f"phase_timeout_s: {PHASE_TIMEOUT_S:g}",
        "waypoints:",
    ]
    lines += [
        f"  - [{w.position.east_m:g}, {w.position.north_m:g}, {w.position.up_m:g}]"
        for w in route.waypoints
    ]
    return "\n".join(lines) + "\n"
