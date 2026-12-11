"""Selectable survey patterns: resolution, geometry, bounds and revision binding (MIS-PAT01).

Controlled checks only. They do not show that OpenClaw chooses sensible patterns or that
PX4 flies them; that evidence is the live SITL record (docs/evidence/mis-pat01.md).
"""

import json
import math
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.fleet.registry import add_uav
from argus_backend.features.missions import readiness
from argus_backend.features.missions.lifecycle import build_envelope
from argus_backend.features.missions.patterns import resolve_survey
from argus_backend.features.missions.routes import compile_route
from argus_backend.features.missions.schemas import MissionSpec
from argus_backend.features.missions.zones import CatalogZone, ZoneCatalog
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import DEFAULT_ZONES_DIR
from argus_contracts import (
    CompiledRoute,
    ExecutionCommand,
    MissionEnvelope,
    PrincipalKind,
    SurveyRequest,
    authorization_hash,
    route_hash,
)
from fastapi.testclient import TestClient
from pydantic import ValidationError
from reports_support import REPORT_ID, seed_report

CATALOG = ZoneCatalog.load(DEFAULT_ZONES_DIR)
DEMO = CATALOG.zones["demo-zone-a"]
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}
T0 = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


def spec(survey=None, **limits) -> MissionSpec:
    return MissionSpec(
        objective="survey",
        zone_id="demo-zone-a",
        uav_ids=("uav-1",),
        task_classes=("zone_survey",),
        limits=LIMITS | limits,
        survey=survey,
    )


def compiled(survey=None, entry: CatalogZone = DEMO, **limits) -> CompiledRoute:
    catalog = ZoneCatalog({entry.zone.zone_id: entry}, "sha256:" + "0" * 64)
    envelope = build_envelope(spec(survey, **limits).model_copy(), catalog)
    return compile_route(envelope, entry)


def points(route: CompiledRoute) -> list[tuple[float, float]]:
    return [(w.position.east_m, w.position.north_m) for w in route.waypoints]


def rejected(call) -> tuple[str, str]:
    with pytest.raises(RejectionError) as error:
        call()
    return error.value.result.reason.value, error.value.result.detail


def entry(polygon=None, patterns=None, **route) -> CatalogZone:
    data = DEMO.model_dump(mode="json")
    if polygon is not None:
        data["zone"]["polygon_m"] = polygon
    if patterns is not None:
        data["survey_patterns"] = patterns
    data["route"] |= route
    return CatalogZone.model_validate(data)


def patterns(**overrides) -> dict:
    return DEMO.model_dump(mode="json")["survey_patterns"] | overrides


# --- geometry --------------------------------------------------------------------------------


def test_expanding_square_spirals_out_from_the_landmark():
    route = compiled({"pattern": "expanding_square", "landmark_id": "staging-pad"})
    # Legs N, E, S, W of 1, 1, 2, 2, 3, 3, 4, 4 × 2 m from the pad, then home.
    assert points(route) == [
        (0, 0),
        (0, 2), (2, 2), (2, -2), (-2, -2), (-2, 4), (4, 4), (4, -4), (-4, -4),
        (0, 0),
    ]  # fmt: skip
    assert route.pattern == "expanding_square" and route.generator_version == "expanding_square/1"
    assert route.track_spacing_m == 2 and route.survey.max_legs == 8
    assert route.survey.landmark.landmark_id == "staging-pad"
    assert route.length_m == pytest.approx(
        2 + 2 + 4 + 4 + 6 + 6 + 8 + 8 + 4 * math.sqrt(2), abs=1e-3
    )


def test_perimeter_sweep_loops_the_inset_boundary_from_the_nearest_corner():
    route = compiled({"pattern": "perimeter_sweep", "inset_m": 3})
    # Counter-clockwise, from the corner nearest the origin (ties: lowest east, then north).
    assert points(route) == [(0, 0), (-7, -7), (7, -7), (7, 7), (-7, 7), (-7, -7), (0, 0)]
    assert route.track_spacing_m is None and route.survey.inset_m == 3
    # The default inset is the edge margin: exactly on the margin, never past it.
    assert points(compiled({"pattern": "perimeter_sweep"}))[1:5] == [
        (-8, -8),
        (8, -8),
        (8, 8),
        (-8, 8),
    ]


def test_a_catalog_can_fly_the_perimeter_twice_without_changing_other_digests():
    """M2-SLM01 (#91): a loop-closure recording's zone copy sets laps (catalog only)."""

    patterns = DEMO.survey_patterns
    sweep = patterns.perimeter_sweep.model_copy(update={"laps": 2})
    twice = DEMO.model_copy(
        update={"survey_patterns": patterns.model_copy(update={"perimeter_sweep": sweep})}
    )
    once = points(compiled({"pattern": "perimeter_sweep"}))
    route = compiled({"pattern": "perimeter_sweep"}, entry=twice, max_duration_sim_s=600)
    ring = once[1:-2]  # the four corners, without the start's repeat and the return home
    assert points(route) == [once[0], *ring, *ring, ring[0], once[-1]]
    assert route.length_m > 1.9 * compiled({"pattern": "perimeter_sweep"}).length_m - 23
    assert twice.flight_digest() != DEMO.flight_digest()
    assert "laps" not in DEMO.model_dump(mode="json")["survey_patterns"]["perimeter_sweep"]


def test_sector_search_flies_three_triangles_through_the_landmark():
    route = compiled({"pattern": "sector_search", "landmark_id": "staging-pad", "radius_m": 6})
    h = round(6 * math.sqrt(3) / 2, 3)
    assert points(route) == [
        (0, 0),  # launch: the landmark is the origin
        (0, 6), (h, 3),  # out north, across to 60°
        (0, 0), (-h, -3), (-h, 3),  # back through the landmark to 240°, across to 300°
        (0, 0), (h, -3), (0, -6),  # through to 120°, across to 180°
        (0, 0),  # back to the landmark, which is also the landing point
    ]  # fmt: skip
    # Every corner is exactly the radius from the landmark, and every chord is the radius.
    corners = [p for p in points(route) if p != (0, 0)]
    assert all(math.hypot(*p) == pytest.approx(6, abs=1e-3) for p in corners)


def test_corridor_scan_flies_lanes_along_the_corridor():
    route = compiled({"pattern": "corridor_scan", "corridor_id": "school-axis", "width_m": 12})
    # 12 m at most 4 m apart: three lanes, right first, alternating direction.
    assert points(route) == [
        (0, 0), (4, -6), (4, 6), (0, 6), (0, -6), (-4, -6), (-4, 6), (0, 0),
    ]  # fmt: skip
    assert route.track_spacing_m == 4
    one_lane = compiled({"pattern": "corridor_scan", "corridor_id": "school-axis"})
    assert points(one_lane) == [(0, 0), (0, -6), (0, 6), (0, 0)]  # 4 m: the centre line


def test_corridor_lanes_keep_their_offset_around_a_bend():
    bent = patterns(
        corridors=[{"corridor_id": "bend", "label": "L", "path_m": [[-6, -6], [6, -6], [6, 6]]}]
    )
    route = compiled(
        {"pattern": "corridor_scan", "corridor_id": "bend", "width_m": 4},
        entry(patterns=bent, track_spacing_m=2),
    )
    lanes = points(route)[1:-1]
    # Lane offsets −1 m (right, flown along) and +1 m (left, flown back); the mitred corner
    # keeps both lanes 1 m off each leg.
    assert lanes == [(-6, -7), (7, -7), (7, 6), (5, 6), (5, -5), (-6, -5)]


@pytest.mark.parametrize(
    "polygon",
    [
        [(-12, -9), (11, -10), (14, 3), (2, 12), (-9, 8)],
        [(-9, 8), (2, 12), (14, 3), (11, -10), (-12, -9)],  # the same, clockwise
        [(0, -14), (13, 8), (-13, 8)],
    ],
)
@pytest.mark.parametrize(
    "survey",
    [
        {"pattern": "expanding_square", "landmark_id": "staging-pad", "max_legs": 4},
        {"pattern": "perimeter_sweep", "inset_m": 2},
        {"pattern": "perimeter_sweep", "inset_m": 3.3},
        {"pattern": "sector_search", "landmark_id": "staging-pad", "radius_m": 2},
        {"pattern": "corridor_scan", "corridor_id": "short", "width_m": 2},
        None,
    ],
)
def test_every_leg_of_every_pattern_keeps_the_edge_margin(polygon, survey):
    short = [{"corridor_id": "short", "label": "s", "path_m": [[-1, -1], [1, 1]]}]
    zone = entry(
        polygon,
        patterns(
            landmarks=[{"landmark_id": "staging-pad", "label": "pad", "position_m": [0, 0]}],
            corridors=short,
        ),
    )
    path = points(compiled(survey, zone))
    edges = list(zip(polygon, polygon[1:] + polygon[:1], strict=True))
    for a, b in zip(path, path[1:], strict=False):
        for step in range(11):
            t = step / 10
            p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            assert min(_distance_to_segment(p, e) for e in edges) >= 2 - 1e-6


def test_equal_inputs_give_equal_routes_and_hashes(tmp_path):
    surveys = [
        {"pattern": "expanding_square", "landmark_id": "school-side", "max_legs": 6},
        {"pattern": "perimeter_sweep", "inset_m": 4.5},
        {"pattern": "sector_search", "landmark_id": "staging-pad", "radius_m": 7.25},
        {"pattern": "corridor_scan", "corridor_id": "school-axis", "width_m": 7},
    ]
    raw = json.loads((DEFAULT_ZONES_DIR / "demo-zone-a.json").read_text())
    (tmp_path / "demo-zone-a.json").write_text(json.dumps(dict(reversed(raw.items())), indent=1))
    reloaded = ZoneCatalog.load(tmp_path).zones["demo-zone-a"]
    for survey in surveys:
        first, again, other = compiled(survey), compiled(survey), compiled(survey, reloaded)
        assert first == again == other
        assert route_hash(first) == route_hash(again) == route_hash(other)
    hashes = {route_hash(compiled(s)) for s in surveys}
    assert len(hashes) == len(surveys)


def test_defaults_come_from_the_catalog_and_are_explicit_in_the_envelope():
    envelope = build_envelope(
        spec({"pattern": "sector_search", "landmark_id": "school-side"}), CATALOG
    )
    assert envelope.survey.radius_m == 4  # the catalog default
    assert envelope.survey.landmark.position_m == (0, 4)  # resolved with its geometry
    explicit = build_envelope(
        spec({"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 4}), CATALOG
    )
    assert authorization_hash(explicit) == authorization_hash(envelope)


def test_the_lawnmower_is_unchanged_and_needs_no_survey():
    lawnmower = compiled()
    assert compiled({"pattern": "lawnmower"}) == lawnmower
    assert build_envelope(spec({"pattern": "lawnmower"}), CATALOG).survey is None
    assert points(lawnmower) == [
        (0, 0),
        (-8, -8), (8, -8), (8, -4), (-8, -4), (-8, 0), (8, 0), (8, 4), (-8, 4), (-8, 8), (8, 8),
        (0, 0),
    ]  # fmt: skip
    assert (lawnmower.pattern, lawnmower.generator_version) == ("lawnmower", "lawnmower/1")
    # An envelope or route without a survey serializes exactly as before MIS-PAT01, so
    # earlier authorization and route hashes are unchanged.
    assert "survey" not in lawnmower.model_dump(mode="json")
    envelope = build_envelope(spec(), CATALOG)
    assert "survey" not in envelope.model_dump(mode="json")


def test_every_route_flies_at_the_zone_altitude_above_the_minimum_safe_altitude():
    data = DEMO.model_dump(mode="json") | {"min_safe_altitude_m": 5.0}
    safe = CatalogZone.model_validate(data)
    for survey in (
        None,
        {"pattern": "expanding_square", "landmark_id": "staging-pad"},
        {"pattern": "perimeter_sweep"},
        {"pattern": "sector_search", "landmark_id": "school-side"},
        {"pattern": "corridor_scan", "corridor_id": "school-axis"},
    ):
        route = compiled(survey, safe)
        assert {w.position.up_m for w in route.waypoints} == {5}
    with pytest.raises(ValidationError, match="minimum safe altitude"):
        CatalogZone.model_validate(data | {"min_safe_altitude_m": 6.0})


# --- refusals ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("survey", "reason", "detail"),
    [
        (
            {"pattern": "sector_search", "landmark_id": "bridge"},
            "out_of_envelope",
            "unknown landmark 'bridge' in demo-zone-a; known: staging-pad, school-side",
        ),
        (
            {"pattern": "corridor_scan", "corridor_id": "river"},
            "out_of_envelope",
            "unknown corridor 'river' in demo-zone-a; known: school-axis",
        ),
        (
            {"pattern": "expanding_square"},
            "malformed",
            "expanding_square needs landmark_id, one of staging-pad, school-side",
        ),
        ({"pattern": "corridor_scan"}, "malformed", "corridor_scan needs corridor_id"),
        (
            {"pattern": "sector_search", "landmark_id": "school-side", "max_legs": 4},
            "malformed",
            "sector_search takes only landmark_id, radius_m; remove max_legs",
        ),
        (
            {"pattern": "lawnmower", "track_spacing_m": 2},
            "malformed",
            "lawnmower takes no settings",
        ),
        (
            {"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 9},
            "out_of_envelope",
            "radius_m 9 m is outside demo-zone-a's bounds 2..8 m (default 4)",
        ),
        (
            {"pattern": "expanding_square", "landmark_id": "staging-pad", "max_legs": 17},
            "out_of_envelope",
            "max_legs 17 is outside demo-zone-a's bounds 4..16 (default 8)",
        ),
        (
            {"pattern": "expanding_square", "landmark_id": "staging-pad", "track_spacing_m": 1},
            "out_of_envelope",
            "track_spacing_m 1 m is outside demo-zone-a's bounds 1.5..4 m",
        ),
        (
            {"pattern": "perimeter_sweep", "inset_m": 1},
            "out_of_envelope",
            "inset_m 1 m is outside demo-zone-a's bounds 2..6 m",
        ),
        (
            {"pattern": "corridor_scan", "corridor_id": "school-axis", "width_m": 13},
            "out_of_envelope",
            "width_m 13 m is outside demo-zone-a's bounds 2..12 m",
        ),
    ],
)
def test_unknown_references_and_invalid_settings_are_refused(survey, reason, detail):
    got_reason, message = rejected(lambda: build_envelope(spec(survey), CATALOG))
    assert (got_reason, detail in message) == (reason, True), message


def test_a_pattern_the_zone_does_not_permit_is_refused():
    only_sectors = patterns(expanding_square=None, perimeter_sweep=None, corridor_scan=None)
    zone = entry(patterns=only_sectors)
    reason, message = rejected(
        lambda: resolve_survey(SurveyRequest(pattern="perimeter_sweep"), zone)
    )
    assert reason == "out_of_envelope"
    assert (
        message
        == "demo-zone-a does not permit perimeter_sweep; it permits lawnmower, sector_search"
    )
    bare = CatalogZone.model_validate(DEMO.model_dump(mode="json") | {"survey_patterns": None})
    reason, message = rejected(
        lambda: resolve_survey(SurveyRequest(pattern="sector_search", landmark_id="x"), bare)
    )
    assert message == "demo-zone-a does not permit sector_search; it permits lawnmower"


@pytest.mark.parametrize(
    ("survey", "detail"),
    [
        (
            {"pattern": "expanding_square", "landmark_id": "school-side", "max_legs": 12},
            "the expanding square around school-side leaves demo-zone-a's 2 m edge margin on "
            "leg 9: at 2 m spacing at most 8 legs fit",
        ),
        (
            {"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 6},
            "a sector search of radius 6 m around school-side leaves demo-zone-a's 2 m edge "
            "margin; at most 4 m fits there: choose a smaller radius_m",
        ),
    ],
)
def test_a_pattern_reaching_outside_the_zone_is_refused_with_what_fits(survey, detail):
    reason, message = rejected(lambda: compiled(survey))
    assert reason == "out_of_envelope" and detail in message
    # The suggested setting fits.
    fitted = dict(survey) | ({"max_legs": 8} if "max_legs" in survey else {"radius_m": 4})
    assert compiled(fitted).waypoints


def test_a_corridor_scan_wider_than_the_zone_is_refused_with_what_fits():
    edge = patterns(corridors=[{"corridor_id": "edge", "label": "e", "path_m": [[5, -6], [5, 6]]}])
    zone = entry(patterns=edge)
    reason, message = rejected(
        lambda: compiled({"pattern": "corridor_scan", "corridor_id": "edge", "width_m": 12}, zone)
    )
    # Lanes may reach 3 m east of x = 5 (the margin is at 8): with 4 m spacing, two lanes
    # 8 m wide put the outer lanes 2 m off; three lanes 9 m wide put them 3 m off.
    assert reason == "out_of_envelope"
    assert "corridor scan 12 m wide along edge leaves demo-zone-a's 2 m edge margin" in message
    assert message.endswith("at most 9 m fits there: choose a smaller width_m")
    assert compiled({"pattern": "corridor_scan", "corridor_id": "edge", "width_m": 9}, zone)


def test_a_pattern_route_longer_than_the_mission_allows_is_refused():
    reason, message = rejected(
        lambda: compiled({"pattern": "perimeter_sweep"}, max_duration_sim_s=60)
    )
    assert reason == "out_of_envelope"
    assert message == (
        "the perimeter_sweep route needs about 64 s of simulated flight; max_duration_sim_s is 60"
    )


def test_a_selection_the_catalog_no_longer_resolves_is_refused_and_the_route_goes_stale():
    envelope = build_envelope(
        spec({"pattern": "sector_search", "landmark_id": "school-side"}), CATALOG
    )
    route = compile_route(envelope, DEMO)
    moved = patterns(
        landmarks=[
            {"landmark_id": "staging-pad", "label": "pad", "position_m": [0, 0]},
            {"landmark_id": "school-side", "label": "moved", "position_m": [0, 3]},
        ]
    )
    changed = entry(patterns=moved)
    reason, message = rejected(lambda: compile_route(envelope, changed))
    assert reason == "out_of_envelope" and "catalog changed" in message
    # A route compiled earlier cannot be dispatched against the changed catalog.
    problem = readiness.evaluate(route, envelope, changed, None, min_battery_pct=50).problems[0]
    assert problem.code is readiness.ReadinessCode.ZONE_CHANGED


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (
            {"landmarks": [{"landmark_id": "far", "label": "f", "position_m": [9, 0]}]},
            "landmark far must lie at least 2 m inside the zone",
        ),
        (
            {"corridors": [{"corridor_id": "c", "label": "c", "path_m": [[0, 0], [0, 9]]}]},
            "corridor c must lie at least 2 m inside the zone",
        ),
        (
            {
                "landmarks": [
                    {"landmark_id": "a", "label": "a", "position_m": [0, 0]},
                    {"landmark_id": "a", "label": "b", "position_m": [1, 0]},
                ]
            },
            "landmark IDs must be unique",
        ),
        (
            {"corridors": [{"corridor_id": "z", "label": "z", "path_m": [[0, 0], [5, 0], [0, 1]]}]},
            "corridor z turns",
        ),
        ({"landmarks": []}, "need at least one landmark"),
        ({"perimeter_sweep": {"inset_m": {"default": 2, "min": 1, "max": 6}}}, "edge margin"),
        ({"perimeter_sweep": {"inset_m": {"default": 2, "min": 2, "max": 10}}}, "no perimeter"),
        ({"sector_search": {"radius_m": {"default": 9, "min": 2, "max": 8}}}, "min <= default"),
        ({"corridor_scan": {"width_m": {"default": 9, "min": 2, "max": 300}}}, "exceed 200"),
    ],
)
def test_the_catalog_refuses_unsafe_or_inconsistent_survey_patterns(change, error):
    with pytest.raises(ValidationError, match=error):
        entry(patterns=patterns(**change))


def test_a_zone_route_block_names_only_the_lawnmower():
    data = DEMO.model_dump(mode="json")
    data["route"]["pattern"] = "sector_search"
    with pytest.raises(ValidationError, match="lawnmower"):
        CatalogZone.model_validate(data)


# --- over HTTP: review, approval binding and dispatch ---------------------------------------------


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    return {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": store.add(PrincipalKind.AGENT)[1],
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
    }


@pytest.fixture
def client(settings, tokens):
    with TestClient(create_app(settings)) as test_client:
        test_client.app.state.clock = lambda: T0
        with test_client.app.state.database.unit_of_work() as session:
            add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
        call(test_client, tokens, "operator", "/api/v1/runs", {"label": "patterns"})
        seed_report(test_client.app)
        yield test_client


def call(client, tokens, who, path, body=None, status=None):
    reply = client.post(path, json=body or {}, headers={"Authorization": f"Bearer {tokens[who]}"})
    if status is not None:
        assert reply.status_code == status, reply.text
    return reply


def proposal(survey=None) -> dict:
    body = {
        "schema_version": 1,
        "proposal_id": str(uuid4()),
        "objective": "Search near the school",
        "zone_id": "demo-zone-a",
        "eligible_uav_ids": ["uav-1"],
        "requested_task_classes": ["zone_survey"],
        "requested_limits": LIMITS,
        "source_report_ids": [str(REPORT_ID)],
        "rationale": "A report places people near the school.",
        "proposed_at": "2026-12-06T09:00:00Z",
    }
    return body | ({"survey": survey} if survey is not None else {})


def mission_spec(survey=None) -> dict:
    body = {
        "objective": "Search near the school",
        "zone_id": "demo-zone-a",
        "uav_ids": ["uav-1"],
        "task_classes": ["zone_survey"],
        "limits": LIMITS,
    }
    return body | ({"survey": survey} if survey is not None else {})


SECTOR = {"pattern": "sector_search", "landmark_id": "school-side"}
SQUARE = {"pattern": "expanding_square", "landmark_id": "school-side", "max_legs": 6}


def test_a_proposed_pattern_is_shown_resolved_with_its_exact_route(client, tokens):
    mission = call(
        client, tokens, "agent", "/api/v1/missions/proposals", proposal(SECTOR), 201
    ).json()
    (revision,) = mission["revisions"]
    assert revision["envelope"]["survey"] == {
        "pattern": "sector_search",
        "landmark": {
            "landmark_id": "school-side",
            "label": DEMO.survey_patterns.landmark("school-side").label,
            "position_m": [0, 4],
        },
        "radius_m": 4,
    }
    route = revision["route"]
    assert route["pattern"] == "sector_search" and route["survey"] == revision["envelope"]["survey"]
    assert route["waypoints"] == json.loads(compiled(SECTOR).model_dump_json())["waypoints"]
    assert revision["route_hash"] == route_hash(compiled(SECTOR))
    lawnmower = call(client, tokens, "agent", "/api/v1/missions/proposals", proposal(), 201).json()
    assert "survey" not in lawnmower["revisions"][0]["envelope"]
    assert lawnmower["revisions"][0]["authorization_hash"] != revision["authorization_hash"]


def test_an_invalid_pattern_proposal_creates_nothing(client, tokens):
    reply = call(
        client,
        tokens,
        "agent",
        "/api/v1/missions/proposals",
        proposal({"pattern": "sector_search", "landmark_id": "bridge"}),
        422,
    )
    assert reply.json()["reason"] == "out_of_envelope"
    assert "unknown landmark 'bridge'" in reply.json()["detail"]
    unknown = call(
        client, tokens, "agent", "/api/v1/missions/proposals", proposal({"pattern": "spiral"})
    )
    assert unknown.status_code == 422  # contract validation: not a RoutePattern
    missions = client.get(
        "/api/v1/missions", headers={"Authorization": f"Bearer {tokens['operator']}"}
    ).json()
    assert missions == []


def test_approval_binds_the_reviewed_pattern_revision_and_dispatch_flies_it(client, tokens):
    mission = call(
        client, tokens, "agent", "/api/v1/missions/proposals", proposal(SECTOR), 201
    ).json()
    base = f"/api/v1/missions/{mission['mission_id']}"
    first = mission["revisions"][0]
    approve = {"expected_revision": 1, "authorization_hash": first["authorization_hash"]}
    call(client, tokens, "operator", f"{base}/approve", approve, 200)

    # The operator revises the pattern: a new revision, and the approval is withdrawn.
    revised = call(
        client,
        tokens,
        "operator",
        f"{base}/review",
        {"action": "modify", "expected_revision": 1, "mission": mission_spec(SQUARE)},
        200,
    ).json()
    second = revised["revisions"][1]
    assert revised["status"] == "pending_review" and revised["approval"] is None
    assert second["envelope"]["survey"]["pattern"] == "expanding_square"
    assert second["authorization_hash"] != first["authorization_hash"]
    assert second["route_hash"] != first["route_hash"]
    assert revised["revisions"][0] == first  # the earlier revision is unchanged

    # Neither the old revision nor the old hash can be approved any more.
    stale = call(client, tokens, "operator", f"{base}/approve", approve)
    assert (stale.status_code, stale.json()["reason"]) == (409, "stale_revision")
    old_hash = approve | {"expected_revision": 2}
    mismatch = call(client, tokens, "operator", f"{base}/approve", old_hash)
    assert (mismatch.status_code, mismatch.json()["reason"]) == (409, "hash_mismatch")
    # Submitting the same pattern again changes nothing.
    same = call(
        client,
        tokens,
        "operator",
        f"{base}/review",
        {"action": "modify", "expected_revision": 2, "mission": mission_spec(SQUARE)},
    )
    assert (same.status_code, same.json()["reason"]) == (409, "invalid_transition")

    approved = call(
        client,
        tokens,
        "operator",
        f"{base}/approve",
        {"expected_revision": 2, "authorization_hash": second["authorization_hash"]},
        200,
    ).json()
    assert approved["approval"]["authorization_hash"] == second["authorization_hash"]
    _fresh_telemetry(client, tokens)
    call(client, tokens, "operator", f"{base}/dispatch", {"expected_revision": 2}, 200)
    claimed = call(client, tokens, "uav-1", "/api/v1/executors/uav-1/commands/claim", None, 200)
    command = ExecutionCommand.model_validate(claimed.json()["command"])
    assert command.authorization_hash == second["authorization_hash"]
    assert command.authorization_revision == 2
    route = CompiledRoute.model_validate(second["route"])
    assert command.plan.waypoints == route.waypoints  # exactly the reviewed square


def test_operators_can_choose_a_pattern_for_a_manual_mission(client, tokens):
    mission = call(
        client,
        tokens,
        "operator",
        "/api/v1/missions/manual",
        mission_spec({"pattern": "perimeter_sweep", "inset_m": 3}),
        201,
    ).json()
    assert mission["revisions"][0]["route"]["pattern"] == "perimeter_sweep"
    refused = call(
        client,
        tokens,
        "operator",
        "/api/v1/missions/manual",
        mission_spec({"pattern": "perimeter_sweep", "inset_m": 30}),
    )
    assert refused.status_code == 422 and "inset_m 30 m is outside" in refused.json()["detail"]


# --- MIS-PAT02: the operator chooses any permitted pattern on Modify -----------------------------


def test_the_zone_view_lists_each_permitted_pattern_with_its_references_and_bounds(client, tokens):
    reply = client.get("/api/v1/zones", headers={"Authorization": f"Bearer {tokens['operator']}"})
    (zone,) = reply.json()
    assert zone["survey_patterns"] == [
        {"pattern": "lawnmower", "reference": None, "settings": [], "laps": None},
        {
            "pattern": "expanding_square",
            "reference": "landmark",
            "settings": [
                {"name": "track_spacing_m", "default": 2, "min": 1.5, "max": 4, "integer": False},
                {"name": "max_legs", "default": 8, "min": 4, "max": 16, "integer": True},
            ],
            "laps": None,
        },
        {
            "pattern": "perimeter_sweep",
            "reference": None,
            "settings": [{"name": "inset_m", "default": 2, "min": 2, "max": 6, "integer": False}],
            "laps": None,
        },
        {
            "pattern": "sector_search",
            "reference": "landmark",
            "settings": [{"name": "radius_m", "default": 4, "min": 2, "max": 8, "integer": False}],
            "laps": None,
        },
        {
            "pattern": "corridor_scan",
            "reference": "corridor",
            "settings": [{"name": "width_m", "default": 4, "min": 2, "max": 12, "integer": False}],
            "laps": None,
        },
    ]
    assert [m["landmark_id"] for m in zone["landmarks"]] == ["staging-pad", "school-side"]
    assert zone["landmarks"][1]["position_m"] == [0, 4]
    assert [c["corridor_id"] for c in zone["corridors"]] == ["school-axis"]


def test_the_zone_view_offers_only_what_the_catalog_permits_and_shows_laps():
    from argus_backend.features.missions.queries import survey_choices

    bare = CatalogZone.model_validate(DEMO.model_dump(mode="json") | {"survey_patterns": None})
    assert [c.pattern.value for c in survey_choices(bare)] == ["lawnmower"]
    two_laps = patterns(
        expanding_square=None,
        sector_search=None,
        corridor_scan=None,
        perimeter_sweep={"inset_m": {"default": 2, "min": 2, "max": 6}, "laps": 2},
    )
    (lawnmower, perimeter) = survey_choices(entry(patterns=two_laps))
    assert (lawnmower.pattern.value, perimeter.pattern.value) == ("lawnmower", "perimeter_sweep")
    assert perimeter.laps == 2 and [s.name for s in perimeter.settings] == ["inset_m"]


def _defaults(choice: dict, zone: dict) -> dict:
    """The request the Modify form sends for ``choice`` with its catalog defaults."""

    request = {"pattern": choice["pattern"]}
    if choice["reference"] == "landmark":
        request["landmark_id"] = zone["landmarks"][0]["landmark_id"]
    if choice["reference"] == "corridor":
        request["corridor_id"] = zone["corridors"][0]["corridor_id"]
    return request | {s["name"]: s["default"] for s in choice["settings"]}


def test_modify_turns_a_lawnmower_mission_into_each_permitted_pattern_and_back(client, tokens):
    operator = {"Authorization": f"Bearer {tokens['operator']}"}
    (zone,) = client.get("/api/v1/zones", headers=operator).json()
    mission = call(client, tokens, "agent", "/api/v1/missions/proposals", proposal(), 201).json()
    base = f"/api/v1/missions/{mission['mission_id']}"
    assert "survey" not in mission["revisions"][0]["envelope"]
    revision = 1
    hashes = {mission["revisions"][0]["route_hash"]}
    for choice in zone["survey_patterns"][1:]:
        request = _defaults(choice, zone)
        body = {"action": "modify", "expected_revision": revision, "mission": mission_spec(request)}
        view = call(client, tokens, "operator", f"{base}/review", body, 200).json()
        revision += 1
        current = view["revisions"][-1]
        assert view["current_revision"] == revision and view["status"] == "pending_review"
        assert current["envelope"]["survey"]["pattern"] == choice["pattern"]
        assert current["route"]["pattern"] == choice["pattern"]
        assert current["route"]["generator_version"] == f"{choice['pattern']}/1"
        assert (
            current["route"]["waypoints"]
            == json.loads(compiled(request).model_dump_json())["waypoints"]
        )
        hashes.add(current["route_hash"])
    assert len(hashes) == len(zone["survey_patterns"])  # every pattern is a different route

    # Choosing the lawnmower again clears the survey.
    body = {"action": "modify", "expected_revision": revision, "mission": mission_spec()}
    view = call(client, tokens, "operator", f"{base}/review", body, 200).json()
    assert "survey" not in view["revisions"][-1]["envelope"]
    assert view["revisions"][-1]["route"]["pattern"] == "lawnmower"
    assert view["revisions"][-1]["route_hash"] == mission["revisions"][0]["route_hash"]


@pytest.mark.parametrize(
    ("survey", "field"),
    [
        ({"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 9}, "radius_m"),
        ({"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 6}, "radius_m"),
        ({"pattern": "expanding_square", "landmark_id": "school-side", "max_legs": 12}, "max_legs"),
        ({"pattern": "perimeter_sweep", "inset_m": 1}, "inset_m"),
        ({"pattern": "corridor_scan", "corridor_id": "school-axis", "width_m": 13}, "width_m"),
        ({"pattern": "sector_search", "landmark_id": "bridge"}, "landmark"),
        ({"pattern": "corridor_scan", "corridor_id": "river"}, "corridor"),
    ],
)
def test_a_refused_modify_names_the_field_and_creates_no_revision(client, tokens, survey, field):
    mission = call(client, tokens, "agent", "/api/v1/missions/proposals", proposal(), 201).json()
    base = f"/api/v1/missions/{mission['mission_id']}"
    body = {"action": "modify", "expected_revision": 1, "mission": mission_spec(survey)}
    reply = call(client, tokens, "operator", f"{base}/review", body, 422)
    assert reply.json()["reason"] == "out_of_envelope"
    assert field in reply.json()["detail"]
    after = client.get(base, headers={"Authorization": f"Bearer {tokens['operator']}"}).json()
    assert after["current_revision"] == 1 and len(after["revisions"]) == 1


def test_the_envelope_survey_round_trips_through_the_contract():
    envelope = build_envelope(spec(SQUARE), CATALOG)
    again = MissionEnvelope.model_validate_json(envelope.model_dump_json())
    assert again == envelope and authorization_hash(again) == authorization_hash(envelope)


def _fresh_telemetry(client, tokens):
    body = {
        "sequence": 1,
        "px4_timestamp_us": 1_000_000,
        "position": {"frame_id": "mission_enu", "east_m": 0.1, "north_m": -0.2, "up_m": 0.0},
        "speed_m_s": 0.0,
        "battery_pct": 97.5,
        "armed": False,
        "landed": True,
        "flight_mode": "POSCTL",
        "health_ok": True,
        "preflight_ok": True,
        "execution_id": None,
    }
    call(client, tokens, "uav-1", "/api/v1/executors/uav-1/telemetry", body, 200)


def _distance_to_segment(p, segment):
    (ax, ay), (bx, by) = segment
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))
