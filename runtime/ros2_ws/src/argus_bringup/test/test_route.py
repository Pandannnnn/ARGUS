import math
from pathlib import Path

import pytest
from argus_bringup.route import Enu, distance_m, enu_to_ned, load_route, ned_to_enu

REPOSITORY_ROOT = Path(__file__).resolve().parents[5]
SMOKE_ROUTE = REPOSITORY_ROOT / "simulation" / "configs" / "sitl_smoke_route.yaml"


def test_enu_and_ned_axes_are_swapped_and_up_is_negated():
    assert enu_to_ned(Enu(east_m=1.0, north_m=2.0, up_m=5.0)) == (2.0, 1.0, -5.0)
    assert ned_to_enu(2.0, 1.0, -5.0) == Enu(east_m=1.0, north_m=2.0, up_m=5.0)


def test_round_trip_and_distance():
    point = Enu(3.0, -4.0, 5.0)
    assert ned_to_enu(*enu_to_ned(point)) == point
    assert math.isclose(distance_m(Enu(0, 0, 0), Enu(3, 4, 0)), 5.0)


def test_committed_smoke_route_is_a_low_safe_box():
    route = load_route(SMOKE_ROUTE)
    assert route.takeoff_altitude_m == 5.0
    assert len(route.waypoints) >= 4
    assert all(w.up_m == 5.0 for w in route.waypoints)
    assert max(max(abs(w.east_m), abs(w.north_m)) for w in route.waypoints) <= 10.0


@pytest.mark.parametrize(
    "body",
    [
        "frame_id: map\ntakeoff_altitude_m: 5\nwaypoints: [[0, 0, 5]]\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 50\nwaypoints: [[0, 0, 5]]\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 5\nwaypoints: [[0, 0, 30]]\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 5\nwaypoints: [[100, 0, 5]]\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 5\nwaypoints: []\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 5\nwaypoints: [[.nan, 0, 5]]\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 5\nwaypoints: [[0, 0, 5]]\nphase_timeout_s: .nan\n",
        "frame_id: mission_enu\ntakeoff_altitude_m: 5\nwaypoints: [[0, 0, 5]]\nphase_timeout_s: .inf\n",
    ],
)
def test_unsafe_or_malformed_routes_are_rejected(tmp_path, body):
    path = tmp_path / "route.yaml"
    path.write_text(body)
    with pytest.raises(ValueError):
        load_route(path)
