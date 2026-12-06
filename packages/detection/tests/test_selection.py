"""The fixed sensor-time selection policy: capture time alone decides (#87)."""

import pytest
from argus_detection import selection
from argus_detection.config import Selection
from argus_detection.selection import SensorTimeSelector, select

PERIOD = 500_000_000  # 2 Hz


def rig_stamps(start_ns: int, seconds: float) -> list[int]:
    """The stereo rig's real cadence: Gazebo's 4 ms steps make 20 Hz alternate 48/52 ms."""

    stamps, t, gaps = [], start_ns, (48_000_000, 52_000_000)
    while t < start_ns + seconds * 1e9:
        stamps.append(t)
        t += gaps[len(stamps) % 2]
    return stamps


def test_selects_the_first_frame_of_each_bin():
    chosen = select([0, 100, 499_999_999, 500_000_000, 700_000_000, 1_000_000_001], PERIOD)
    assert [index for index, _ in chosen] == [0, 3, 5]
    assert [s.bin_index for _, s in chosen] == [0, 1, 2]
    assert chosen[2][1].offset_ns == 1


def test_a_20_hz_stream_yields_two_images_per_simulated_second():
    stamps = rig_stamps(3_016_000_000, 10)
    chosen = select(stamps, PERIOD)
    assert len(chosen) == 20
    assert all(s.offset_ns < 52_000_000 for _, s in chosen)  # within one frame of the tick
    assert all(not s.missed_bins for _, s in chosen)


def test_selection_does_not_depend_on_where_reading_started():
    """Same stream, read from two different start points: the overlap selects identically."""

    stamps = rig_stamps(1_000_000_000, 6)
    full = {stamps[i] for i, _ in select(stamps, PERIOD)}
    late = {stamps[17:][i] for i, _ in select(stamps[17:], PERIOD)}
    overlap_start = stamps[17] // PERIOD * PERIOD + PERIOD  # first complete bin of the late read
    assert {t for t in full if t >= overlap_start} == {t for t in late if t >= overlap_start}


def test_gaps_are_reported_as_missed_bins_not_filled():
    selector = SensorTimeSelector(PERIOD)
    assert selector.offer(100).missed_bins == ()
    later = selector.offer(3 * PERIOD + 5)
    assert later.bin_index == 3 and later.missed_bins == (1, 2)


def test_out_of_order_and_repeated_frames_are_never_selected_twice():
    selector = SensorTimeSelector(PERIOD)
    assert selector.offer(PERIOD + 10) is not None
    assert selector.offer(10) is None  # older than the last frame
    assert selector.offer(PERIOD + 10) is None  # same bin again
    assert selector.out_of_order == 1
    assert selector.offered == 3


def test_invalid_input_is_refused():
    with pytest.raises(ValueError):
        SensorTimeSelector(0)
    with pytest.raises(ValueError):
        SensorTimeSelector(PERIOD).offer(-1)


def test_the_config_names_this_policy():
    assert Selection.model_fields["policy"].annotation.__args__ == (selection.POLICY_ID,)
