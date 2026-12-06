"""The fixed sensor-time image selection policy (M2-DET01, #87).

Perception images are chosen by their capture time alone, never by SLAM keyframes, arrival
order or detector load (ADR 0026, ``docs/slam-interface.md``). Sensor time is cut into fixed
bins of ``period_ns`` counted from simulation time zero, and the **first frame captured in
each bin** is selected. The bins do not depend on when a run or subscriber started, so the
same recording always yields the same images.

Only this module decides which images are perceived. Everything is plain Python so the
system-Python ROS tools can import it too.
"""

from dataclasses import dataclass

POLICY_ID = "sensor-time-bins/v1"


@dataclass(frozen=True)
class Selected:
    bin_index: int
    """``capture_time_ns // period_ns``."""
    offset_ns: int
    """Capture time minus the bin's start: how late in its bin the selected frame was taken."""
    missed_bins: tuple[int, ...]
    """Bins since the previous selection in which no frame arrived at all."""


class SensorTimeSelector:
    """Selects the first frame of each sensor-time bin, in capture-time order.

    Frames must be offered in non-decreasing capture time. A frame from an earlier bin than the
    last selection (out of order or duplicated) is refused, never selected twice.
    """

    def __init__(self, period_ns: int) -> None:
        if period_ns <= 0:
            raise ValueError("period_ns must be positive")
        self.period_ns = period_ns
        self._last_bin: int | None = None
        self._last_time: int | None = None
        self.offered = 0
        self.out_of_order = 0

    def offer(self, capture_time_ns: int) -> Selected | None:
        """Return the selection for this frame, or None when its bin is already selected."""

        if capture_time_ns < 0:
            raise ValueError("capture_time_ns must be non-negative")
        self.offered += 1
        if self._last_time is not None and capture_time_ns < self._last_time:
            self.out_of_order += 1
            return None
        self._last_time = capture_time_ns
        bin_index = capture_time_ns // self.period_ns
        if self._last_bin is not None and bin_index <= self._last_bin:
            return None
        missed = () if self._last_bin is None else tuple(range(self._last_bin + 1, bin_index))
        self._last_bin = bin_index
        return Selected(bin_index, capture_time_ns - bin_index * self.period_ns, missed)


def select(capture_times_ns: list[int], period_ns: int) -> list[tuple[int, Selected]]:
    """Apply the policy to a whole stream: ``(index into the stream, selection)`` pairs."""

    selector = SensorTimeSelector(period_ns)
    chosen = []
    for index, stamp in enumerate(capture_times_ns):
        selection = selector.offer(stamp)
        if selection is not None:
            chosen.append((index, selection))
    return chosen
