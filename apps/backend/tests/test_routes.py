"""Deterministic route compilation and readiness (M1-VAL01)."""

import json
import math
import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.fleet.availability import Assessment, Availability
from argus_backend.features.fleet.registry import add_uav, assign_execution, retire_uav
from argus_backend.features.fleet.snapshot import UavSnapshot
from argus_backend.features.missions import readiness
from argus_backend.features.missions.models import RoutePlan
from argus_backend.features.missions.routes import compile_route
from argus_backend.features.missions.zones import CatalogZone, ScenarioVerification, ZoneCatalog
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import DEFAULT_ZONES_DIR
from argus_contracts import (
    CompiledRoute,
    MissionEnvelope,
    OperatingLimits,
    PrincipalKind,
    Zone,
    route_hash,
)
from fastapi.testclient import TestClient
from pydantic import ValidationError
from reports_support import REPORT_ID, seed_report

DEMO = ZoneCatalog.load(DEFAULT_ZONES_DIR).zones["demo-zone-a"]
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}
VERIFIED = ScenarioVerification(scene="test scene", evidence="tests")


def envelope(polygon=None, **limits) -> MissionEnvelope:
    zone = (
        DEMO.zone
        if polygon is None
        else Zone(zone_id="demo-zone-a", frame_id="mission_enu", polygon_m=polygon)
    )
    return MissionEnvelope(
        objective="survey",
        zone=zone,
        uav_ids=("uav-1",),
        task_classes=("zone_survey",),
        limits=OperatingLimits(**(LIMITS | limits)),
        interruption_policy="return_to_launch",
    )


def entry(polygon=None, **route) -> CatalogZone:
    data = DEMO.model_dump()
    if polygon is not None:
        data["zone"]["polygon_m"] = polygon
        data["survey_patterns"] = None  # the demo's landmarks need not fit another polygon
    data["route"] |= route
    return CatalogZone.model_validate(data)


def points(route: CompiledRoute) -> list[tuple[float, float]]:
    return [(w.position.east_m, w.position.north_m) for w in route.waypoints]


def rejected(call) -> tuple[str, str]:
    with pytest.raises(RejectionError) as error:
        call()
    return error.value.result.reason.value, error.value.result.detail


# --- compilation -------------------------------------------------------------------------


def test_demo_zone_compiles_to_the_analytic_lawnmower():
    route = compile_route(envelope(), DEMO)
    assert points(route) == [
        (0, 0),
        (-8, -8), (8, -8),
        (8, -4), (-8, -4),
        (-8, 0), (8, 0),
        (8, 4), (-8, 4),
        (-8, 8), (8, 8),
        (0, 0),
    ]  # fmt: skip
    assert {w.position.up_m for w in route.waypoints} == {5}
    assert {w.position.frame_id for w in route.waypoints} == {"mission_enu"}
    # Two 8√2 m diagonals, five 16 m passes and four 4 m steps.
    assert route.length_m == pytest.approx(2 * 8 * math.sqrt(2) + 5 * 16 + 4 * 4, abs=1e-3)
    # (length / 2 m/s + 2 × 5 m / 1 m/s) × 1.2
    assert route.estimated_duration_sim_s == round(1.2 * (route.length_m / 2 + 10), 1) == 83.2
    assert (route.pattern, route.generator_version, route.zone_id) == (
        "lawnmower",
        "lawnmower/1",
        "demo-zone-a",
    )
    assert route.zone_digest == DEMO.flight_digest()


def test_equal_inputs_give_the_same_route_and_hash(tmp_path):
    first = compile_route(envelope(), DEMO)
    # The same zone, reformatted and with keys reordered, is the same input.
    raw = json.loads((DEFAULT_ZONES_DIR / "demo-zone-a.json").read_text())
    (tmp_path / "demo-zone-a.json").write_text(json.dumps(dict(reversed(raw.items())), indent=1))
    reloaded = ZoneCatalog.load(tmp_path).zones["demo-zone-a"]
    second = compile_route(envelope(), reloaded)
    assert second == first and route_hash(second) == route_hash(first)
    # Recording a scene check does not change the route.
    verified = DEMO.model_copy(update={"scenario_verification": VERIFIED})
    assert route_hash(compile_route(envelope(), verified)) == route_hash(first)


@pytest.mark.parametrize(
    "polygon",
    [
        [(-10, -10), (10, -10), (10, 10), (-10, 10)],
        [(-12, -9), (11, -10), (14, 3), (2, 12), (-9, 8)],  # irregular, clockwise below
        [(-9, 8), (2, 12), (14, 3), (11, -10), (-12, -9)],
        [(0, -14), (13, 8), (-13, 8)],
    ],
)
def test_every_leg_keeps_the_edge_margin(polygon):
    route = compile_route(envelope(polygon), entry(polygon))
    path = points(route)
    edges = list(zip(polygon, polygon[1:] + polygon[:1], strict=True))
    for a, b in zip(path, path[1:], strict=False):
        for step in range(11):
            t = step / 10
            p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            assert min(_distance_to_segment(p, e) for e in edges) >= 2 - 1e-6
            assert _inside(p, polygon)


@pytest.mark.parametrize(
    ("limits", "detail"),
    [
        ({"max_altitude_m": 4}, "route altitude 5 m is outside 3..4 m"),
        ({"min_altitude_m": 6}, "route altitude 5 m is outside 6..6 m"),
        ({"max_speed_m_s": 1.5}, "route speed 2 m/s exceeds 1.5 m/s"),
        ({"max_duration_sim_s": 60}, "about 83.2 s of simulated flight"),
    ],
)
def test_routes_outside_the_mission_limits_are_out_of_envelope(limits, detail):
    reason, message = rejected(lambda: compile_route(envelope(**limits), DEMO))
    assert reason == "out_of_envelope" and detail in message


@pytest.mark.parametrize(
    ("polygon", "detail"),
    [
        ([(-10, -10), (10, -10), (10, 0), (0, 0), (0, 10), (-10, 10)], "convex"),
        ([(1, -10), (10, -10), (10, 10), (1, 10)], "launch origin (0, 0)"),
        ([(-1.5, -10), (10, -10), (10, 10), (-1.5, 10)], "at least 2 m inside"),
    ],
)
def test_unsupported_geometry_is_refused(polygon, detail):
    reason, message = rejected(lambda: compile_route(envelope(polygon), DEMO))
    assert reason == "unsupported_geometry" and detail in message


def test_narrow_zones_get_one_pass_and_zones_without_a_pass_are_refused():
    strip = [(-4, -2), (4, -2), (4, 2), (-4, 2)]
    assert points(compile_route(envelope(strip), entry(strip))) == [(0, 0), (-2, 0), (2, 0), (0, 0)]
    # A south-pointing triangle: the first row (north −8) misses the shrunken apex and the
    # next row (north 5) is past the northern limit (2), so no pass fits.
    triangle = [(0, -10), (10, 4), (-10, 4)]
    reason, message = rejected(
        lambda: compile_route(envelope(triangle), entry(triangle, track_spacing_m=13))
    )
    assert reason == "unsupported_geometry" and "no pass" in message


def test_catalog_refuses_non_convex_lawnmower_zones_and_unsafe_settings():
    with pytest.raises(ValidationError, match="convex"):
        entry([(-10, -10), (10, -10), (10, 0), (0, 0), (0, 10), (-10, 10)])
    with pytest.raises(ValidationError, match="altitude caps"):
        entry(altitude_m=20)
    with pytest.raises(ValidationError, match="max_speed_m_s"):
        entry(cruise_speed_m_s=5)


def test_a_generated_scene_zone_must_fly_above_its_minimum_safe_altitude():
    """M2-FLD01: a scene's tallest object plus margin bounds the route from below."""

    data = DEMO.model_dump()  # demo-zone-a flies at 5 m
    data["min_safe_altitude_m"] = 6.0
    with pytest.raises(ValidationError, match="below the scene's minimum safe altitude 6 m"):
        CatalogZone.model_validate(data)
    data["min_safe_altitude_m"] = 5.0
    safe = CatalogZone.model_validate(data)
    assert safe.flight_digest() != DEMO.flight_digest()  # part of what shapes the route


def test_invalid_frames_are_refused(tmp_path):
    with pytest.raises(ValidationError):
        Zone(zone_id="z", frame_id="map", polygon_m=[(0, 0), (1, 0), (0, 1)])
    raw = json.loads((DEFAULT_ZONES_DIR / "demo-zone-a.json").read_text())
    raw["zone"]["frame_id"] = "local_ned"
    (tmp_path / "demo-zone-a.json").write_text(json.dumps(raw))
    with pytest.raises(ValidationError):
        ZoneCatalog.load(tmp_path)
    route = compile_route(envelope(), DEMO).model_dump(mode="json")
    route["waypoints"][0]["position"]["frame_id"] = "map"
    with pytest.raises(ValidationError):
        CompiledRoute.model_validate(route)


def test_example_fixture_geometry_is_not_a_flyable_catalog_zone():
    fixture = Path(DEFAULT_ZONES_DIR).parents[1] / "fixtures" / "zones" / "demo-zone-a.json"
    with pytest.raises(ValidationError):
        CatalogZone.model_validate_json(fixture.read_text())
    assert (
        DEMO.scenario_verification is None
        or Path(DEFAULT_ZONES_DIR.parents[1] / DEMO.scenario_verification.evidence).is_file()
    )


# --- readiness ---------------------------------------------------------------------------


def snapshot(**overrides) -> UavSnapshot:
    values = {
        "uav_id": "uav-1",
        "retired": False,
        "assessment": Assessment(Availability.AVAILABLE, (), True, 0.5),
        "battery_pct": 90.0,
        "east_m": 0.1,
        "north_m": -0.2,
    }
    return UavSnapshot(**(values | overrides))


def codes(route=..., zone=..., uav=...) -> list[str]:
    result = readiness.evaluate(
        compile_route(envelope(), DEMO) if route is ... else route,
        envelope(),
        DEMO.model_copy(update={"scenario_verification": VERIFIED}) if zone is ... else zone,
        snapshot() if uav is ... else uav,
        min_battery_pct=50,
    )
    assert result.ready == (not result.problems)
    return [p.code.value for p in result.problems]


def test_a_verified_zone_with_a_fresh_available_uav_is_ready():
    assert codes() == []
    first = readiness.evaluate(
        compile_route(envelope(), DEMO), envelope(), DEMO, snapshot(), min_battery_pct=50
    )
    again = readiness.evaluate(
        compile_route(envelope(), DEMO), envelope(), DEMO, snapshot(), min_battery_pct=50
    )
    assert first == again


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"route": None}, ["no_route"]),
        ({"zone": None}, ["zone_unknown"]),
        (
            {"zone": DEMO.model_copy(update={"scenario_verification": None})},
            ["zone_not_scenario_verified"],
        ),
        (
            {
                "zone": entry(track_spacing_m=3).model_copy(
                    update={"scenario_verification": VERIFIED}
                )
            },
            ["zone_changed"],
        ),
        ({"uav": None}, ["uav_unregistered"]),
        ({"uav": snapshot(retired=True)}, ["uav_retired"]),
        (
            {
                "uav": snapshot(
                    assessment=Assessment(
                        Availability.UNAVAILABLE, ("stale: no telemetry for 6 s",), False, 6.0
                    )
                )
            },
            ["telemetry_stale"],
        ),
        (
            {
                "uav": snapshot(
                    assessment=Assessment(
                        Availability.UNAVAILABLE, ("no telemetry received",), False, None
                    ),
                    battery_pct=None,
                    east_m=None,
                    north_m=None,
                )
            },
            ["telemetry_stale"],
        ),
        (
            {
                "uav": snapshot(
                    assessment=Assessment(
                        Availability.UNAVAILABLE, ("autopilot health check failing",), True, 0.5
                    )
                )
            },
            ["uav_unavailable"],
        ),
        (
            {
                "uav": snapshot(
                    assessment=Assessment(Availability.BUSY, ("running execution x",), True, 0.5)
                )
            },
            ["uav_unavailable"],
        ),
        ({"uav": snapshot(battery_pct=49.9)}, ["battery_low"]),
        ({"uav": snapshot(east_m=10.5)}, ["outside_zone"]),
    ],
)
def test_each_unready_condition_is_reported(kwargs, expected):
    assert codes(**kwargs) == expected


# --- over HTTP ---------------------------------------------------------------------------

T0 = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    return {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": store.add(PrincipalKind.AGENT)[1],
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
    }


@pytest.fixture
def verified_zones(tmp_path):
    zones = tmp_path / "zones"
    zones.mkdir()
    shutil.copy(DEFAULT_ZONES_DIR / "demo-zone-a.json", zones)
    raw = json.loads((zones / "demo-zone-a.json").read_text())
    raw["scenario_verification"] = {"scene": "test scene", "evidence": "tests"}
    (zones / "demo-zone-a.json").write_text(json.dumps(raw))
    return zones


@pytest.fixture
def client(settings, tokens, verified_zones):
    now = [T0]
    app = create_app(replace(settings, zones_dir=verified_zones))
    with TestClient(app) as test_client:
        test_client.app.state.clock = lambda: now[0]
        test_client.now = now
        test_client.post("/api/v1/runs", json={}, headers=auth(tokens, "operator"))
        seed_report(test_client.app)
        yield test_client


def auth(tokens, who):
    return {"Authorization": f"Bearer {tokens[who]}"}


def proposal(**limits):
    return {
        "schema_version": 1,
        "proposal_id": str(uuid4()),
        "objective": "Search demo zone A",
        "zone_id": "demo-zone-a",
        "eligible_uav_ids": ["uav-1"],
        "requested_task_classes": ["zone_survey"],
        "requested_limits": LIMITS | limits,
        "source_report_ids": [str(REPORT_ID)],
        "rationale": "Synthetic report.",
        "proposed_at": "2026-11-04T08:00:00Z",
    }


def telemetry(client, tokens, sequence=1, **overrides):
    body = {
        "sequence": sequence,
        "px4_timestamp_us": sequence * 1_000_000,
        "position": {"frame_id": "mission_enu", "east_m": 0.1, "north_m": -0.2, "up_m": 0.0},
        "speed_m_s": 0.0,
        "battery_pct": 97.5,
        "armed": False,
        "landed": True,
        "flight_mode": "POSCTL",
        "health_ok": True,
        "preflight_ok": True,
        "execution_id": None,
    } | overrides
    response = client.post(
        "/api/v1/executors/uav-1/telemetry", json=body, headers=auth(tokens, "uav-1")
    )
    assert response.status_code == 200, response.text


def read(client, tokens, mission):
    response = client.get(
        f"/api/v1/missions/{mission['mission_id']}", headers=auth(tokens, "agent")
    )
    assert response.status_code == 200, response.text
    return response.json()


def problems(view):
    return [p["code"] for p in view["readiness"]["problems"]]


def test_the_route_and_limits_are_visible_before_approval(client, tokens):
    response = client.post(
        "/api/v1/missions/proposals", json=proposal(), headers=auth(tokens, "agent")
    )
    assert response.status_code == 201, response.text
    mission = response.json()
    revision = mission["revisions"][0]
    route = CompiledRoute.model_validate(revision["route"])
    assert route == compile_route(
        MissionEnvelope.model_validate(revision["envelope"]),
        ZoneCatalog.load(client.app.state.settings.zones_dir).zones["demo-zone-a"],
    )
    assert revision["route_hash"] == route_hash(route)
    assert revision["envelope"]["limits"] == LIMITS
    assert mission["status"] == "pending_review"
    assert mission["readiness"]["ready"] is False
    assert problems(mission) == ["uav_unregistered"]


def test_readiness_follows_live_fleet_state_without_changing_the_route(client, tokens):
    with client.app.state.database.unit_of_work() as session:
        add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
    mission = client.post(
        "/api/v1/missions/proposals", json=proposal(), headers=auth(tokens, "agent")
    ).json()
    assert problems(read(client, tokens, mission)) == ["telemetry_stale"]

    telemetry(client, tokens)
    view = read(client, tokens, mission)
    assert view["readiness"]["ready"] is True and problems(view) == []
    assert view["readiness"]["evaluated_at"] == "2026-11-04T08:00:00Z"
    assert read(client, tokens, mission)["readiness"] == view["readiness"]  # same state

    client.now[0] = T0 + timedelta(seconds=6)
    stale = read(client, tokens, mission)
    assert problems(stale) == ["telemetry_stale"]
    assert stale["revisions"] == view["revisions"]  # the route itself never changes

    telemetry(client, tokens, sequence=2, battery_pct=30.0)
    assert problems(read(client, tokens, mission)) == ["battery_low"]
    telemetry(client, tokens, sequence=3, position={
        "frame_id": "mission_enu", "east_m": 12.0, "north_m": 0.0, "up_m": 0.0
    })  # fmt: skip
    assert problems(read(client, tokens, mission)) == ["outside_zone"]
    telemetry(client, tokens, sequence=4)
    with client.app.state.database.unit_of_work() as session:
        assign_execution(session, "uav-1", uuid4())
    assert problems(read(client, tokens, mission)) == ["uav_unavailable"]


def test_retired_uav_and_unverified_zone_are_not_ready(settings, tokens):
    with TestClient(create_app(settings)) as client:  # the real, unverified catalog
        client.post("/api/v1/runs", json={}, headers=auth(tokens, "operator"))
        seed_report(client.app)
        with client.app.state.database.unit_of_work() as session:
            add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
            retire_uav(session, "uav-1")
        mission = client.post(
            "/api/v1/missions/proposals", json=proposal(), headers=auth(tokens, "agent")
        ).json()
        view = read(client, tokens, mission)
    unverified = ["zone_not_scenario_verified"] if DEMO.scenario_verification is None else []
    assert problems(view) == [*unverified, "uav_retired"]


def test_a_route_that_cannot_compile_creates_no_mission(client, tokens):
    response = client.post(
        "/api/v1/missions/proposals",
        json=proposal(max_duration_sim_s=60),
        headers=auth(tokens, "agent"),
    )
    assert response.status_code == 422
    assert response.json()["reason"] == "out_of_envelope"
    assert "simulated flight" in response.json()["detail"]
    manual = client.post(
        "/api/v1/missions/manual",
        json={
            "objective": "low pass",
            "zone_id": "demo-zone-a",
            "uav_ids": ["uav-1"],
            "task_classes": ["zone_survey"],
            "limits": LIMITS | {"max_altitude_m": 4},
        },
        headers=auth(tokens, "operator"),
    )
    assert manual.status_code == 422 and "route altitude" in manual.json()["detail"]
    assert client.get("/api/v1/missions", headers=auth(tokens, "operator")).json() == []


def test_each_revision_keeps_its_own_route_and_events_carry_the_hash(client, tokens):
    mission = client.post(
        "/api/v1/missions/proposals", json=proposal(), headers=auth(tokens, "agent")
    ).json()
    spec = {
        "objective": "revised",
        "zone_id": "demo-zone-a",
        "uav_ids": ["uav-1"],
        "task_classes": ["zone_survey"],
        "limits": LIMITS | {"max_altitude_m": 5},
    }
    refused = client.post(
        f"/api/v1/missions/{mission['mission_id']}/review",
        json={"action": "modify", "expected_revision": 1, "mission": spec | {
            "limits": LIMITS | {"max_duration_sim_s": 60}
        }},
        headers=auth(tokens, "operator"),
    )  # fmt: skip
    assert refused.status_code == 422 and refused.json()["reason"] == "out_of_envelope"
    assert read(client, tokens, mission)["current_revision"] == 1

    modified = client.post(
        f"/api/v1/missions/{mission['mission_id']}/review",
        json={"action": "modify", "expected_revision": 1, "mission": spec},
        headers=auth(tokens, "operator"),
    )
    assert modified.status_code == 200, modified.text
    first, second = modified.json()["revisions"]
    assert first["route"] is not None and second["route"] is not None
    assert first["route_hash"] == second["route_hash"]  # same zone settings, same route
    assert first["revision_id"] != second["revision_id"]

    run_id = mission["run_id"]
    events = client.get(f"/api/v1/runs/{run_id}/export", headers=auth(tokens, "operator")).json()
    hashes = {
        e["event_type"]: e["payload"].get("route_hash")
        for e in events["events"]
        if e["event_type"] in {"MissionProposed", "MissionRevised"}
    }
    assert hashes == {"MissionProposed": first["route_hash"], "MissionRevised": first["route_hash"]}


def test_modify_with_the_same_envelope_recompiles_a_stale_or_missing_route(
    client, tokens, verified_zones
):
    mission = client.post(
        "/api/v1/missions/proposals", json=proposal(), headers=auth(tokens, "agent")
    ).json()
    same = {
        "objective": "Search demo zone A",
        "zone_id": "demo-zone-a",
        "uav_ids": ["uav-1"],
        "task_classes": ["zone_survey"],
        "limits": LIMITS,
    }

    def modify(expected):
        return client.post(
            f"/api/v1/missions/{mission['mission_id']}/review",
            json={"action": "modify", "expected_revision": expected, "mission": same},
            headers=auth(tokens, "operator"),
        )

    unchanged = modify(1)
    assert unchanged.status_code == 409 and "changes nothing" in unchanged.json()["detail"]

    raw = json.loads((verified_zones / "demo-zone-a.json").read_text())
    raw["route"]["altitude_m"] = 4
    (verified_zones / "demo-zone-a.json").write_text(json.dumps(raw))
    client.app.state.zones = ZoneCatalog.load(verified_zones)  # a reviewed zone change
    assert "zone_changed" in problems(read(client, tokens, mission))

    recompiled = modify(1)
    assert recompiled.status_code == 200, recompiled.text
    view = recompiled.json()
    first, second = view["revisions"]
    assert first["envelope"] == second["envelope"]
    assert first["route"]["altitude_m"] == 5 and second["route"]["altitude_m"] == 4
    assert "zone_changed" not in problems(view)
    assert modify(2).status_code == 409  # nothing changed since

    with client.app.state.database.unit_of_work() as session:  # a pre-M1-VAL01 revision
        session.execute(
            RoutePlan.__table__.delete().where(RoutePlan.revision_id == UUID(second["revision_id"]))
        )
    assert "no_route" in problems(read(client, tokens, mission))
    restored = modify(2)
    assert restored.status_code == 200, restored.text
    assert restored.json()["revisions"][2]["route_hash"] == second["route_hash"]
    assert "no_route" not in problems(restored.json())


# --- helpers -----------------------------------------------------------------------------


def _distance_to_segment(p, edge):
    (ax, ay), (bx, by) = edge
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def _inside(p, polygon):
    crossings = 0
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
        if (ay > p[1]) != (by > p[1]):
            x = ax + (p[1] - ay) * (bx - ax) / (by - ay)
            crossings += p[0] < x
    return crossings % 2 == 1


def test_export_smoke_writes_the_compiled_route_for_sitl(tmp_path, capsys):
    from argus_backend.cli import main as admin

    output = tmp_path / "route.yaml"
    assert admin(["routes", "export-smoke", "demo-zone-a", "--output", str(output)]) == 0
    text = output.read_text()
    route = compile_route(envelope(), DEMO)
    assert f"# route_hash: {route_hash(route)}" in text
    assert "frame_id: mission_enu\ntakeoff_altitude_m: 5\n" in text
    rows = [line for line in text.splitlines() if line.startswith("  - [")]
    assert rows == [f"  - [{e:g}, {n:g}, 5]" for e, n in points(route)]
    assert admin(["routes", "export-smoke", "no-such-zone"]) == 2
    assert "unknown zone" in capsys.readouterr().err
