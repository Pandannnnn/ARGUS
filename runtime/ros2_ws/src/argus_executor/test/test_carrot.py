import math

import pytest
from argus_executor.carrot import Carrot, Leg, home_legs, route_legs


def test_moves_at_the_leg_speed_and_stops_at_the_end():
    carrot = Carrot([Leg((0, 0, 5), (10, 0, 5), 2.0)])
    assert carrot.step(1.0) == (2.0, 0.0, 5.0)
    for _ in range(10):
        carrot.step(1.0)
    assert carrot.position == (10.0, 0.0, 5.0) and carrot.done


def test_turns_corners_without_losing_distance():
    carrot = Carrot([Leg((0, 0, 5), (1, 0, 5), 2.0), Leg((1, 0, 5), (1, 5, 5), 2.0)])
    assert carrot.step(1.0) == pytest.approx((1.0, 1.0, 5.0))


def test_holds_pause_the_carrot():
    carrot = Carrot([Leg((0, 0, 5), (2, 0, 5), 2.0, hold_s=3.0), Leg((2, 0, 5), (4, 0, 5), 2.0)])
    carrot.step(1.0)
    carrot.step(2.0)
    assert carrot.position == (2.0, 0.0, 5.0)
    carrot.step(2.0)
    assert carrot.position == (4.0, 0.0, 5.0)


def test_route_climbs_vertically_then_flies_the_waypoints():
    legs = route_legs((0.4, -0.3, 0.0), [((0, 0, 5), 0.0), ((10, 0, 5), 0.0)], 2.0, 1.0)
    assert legs[0].start == (0.4, -0.3, 0.0) and legs[0].end == (0.4, -0.3, 5)
    assert legs[0].speed_m_s == 1.0 and legs[1].speed_m_s == 2.0
    assert legs[-1].end == (10, 0, 5)


def test_home_keeps_the_altitude():
    (leg,) = home_legs((8, 3, 5), (0, 0, 0), 2.0)
    assert leg.end == (0, 0, 5) and math.isclose(leg.length_m, math.hypot(8, 3))


def test_rejects_no_legs_and_bad_speed():
    with pytest.raises(ValueError):
        Carrot([])
    with pytest.raises(ValueError):
        Carrot([Leg((0, 0, 0), (1, 0, 0), 0.0)])
