"""Stereo sources: a recorded mcap bag (for a detector run's captures) or the live topics.

The ROS modules are imported inside the functions: they need ROS 2 Jazzy's Python path
(``source /opt/ros/jazzy/setup.bash``). Both sources pair a left and a right image only when
their capture stamps are identical (the rig triggers both cameras together, M2-CAM01).
"""

import struct
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
from argus_detection.pipeline import DropOldestQueue
from argus_detection.selection import SensorTimeSelector
from argus_detection.sources import image_from_msg, stamp_ns

from argus_depth.disparity import StereoMatcher
from argus_depth.pipeline import StereoPair, StereoRun

LEFT_TOPIC = "/uav_1/stereo/left/image_raw"
RIGHT_TOPIC = "/uav_1/stereo/right/image_raw"


def bag_pairs(bag: Path, wanted: dict[int, Path | None], left: str, right: str) -> Iterator:
    """The stereo pairs at the wanted capture times, in capture order.

    ``wanted`` maps each capture time to the detector's lossless left PNG, if any. A capture
    whose right image is not in the bag is yielded with ``right=None``.
    """

    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Image as ImageMsg

    reader = rosbag2_py.SequentialReader()
    reader.open(
        rosbag2_py.StorageOptions(uri=str(bag), storage_id="mcap"),
        rosbag2_py.ConverterOptions("cdr", "cdr"),
    )
    reader.set_filter(rosbag2_py.StorageFilter(topics=[left, right]))
    found: dict[tuple[str, int], np.ndarray] = {}
    while reader.has_next():
        name, data, _ = reader.read_next()
        capture = cdr_stamp(data)
        if capture not in wanted:
            continue
        msg = deserialize_message(data, ImageMsg)
        if stamp_ns(msg.header.stamp) != capture:
            raise ValueError(f"{name}: unexpected CDR layout at {capture}")
        found[(name, capture)] = image_from_msg(msg)
    for capture in sorted(wanted):
        if (left, capture) not in found:
            continue
        yield StereoPair(
            left=found[(left, capture)],
            right=found.get((right, capture)),
            capture_time_ns=capture,
            received_wall_ns=time.time_ns(),
            left_source=wanted[capture],
        )


def run_bag(
    run: StereoRun, matcher: StereoMatcher, bag: Path, wanted: dict, left: str, right: str
) -> dict:
    seen = 0
    for pair in bag_pairs(bag, wanted, left, right):
        seen += 1
        run.process(pair, matcher)
    return {
        "kind": "bag",
        "bag": str(bag),
        "wanted_captures": len(wanted),
        "left_found": seen,
        "missing_left": len(wanted) - seen,
    }


def cdr_stamp(data: bytes) -> int:
    """The header stamp of a serialized ``sensor_msgs/Image`` (little-endian CDR), in ns.

    ``std_msgs/Header`` comes first, and its stamp first in it, right after the 4-byte
    encapsulation header, so the stamp is read without deserializing the image.
    """

    if len(data) < 12 or data[1] != 0x01:
        raise ValueError("not a little-endian CDR message")
    sec, nanosec = struct.unpack_from("<iI", data, 4)
    return sec * 1_000_000_000 + nanosec


class StereoPairer:
    """Pairs selected left captures with the right image of the identical stamp.

    Selection is the detector's fixed sensor-time policy on the left stamps. A selected left
    waits for its right; a right that arrives first is kept briefly. A selected left whose right
    has not come once the left stream is one selection period further on is given up as
    missing. Messages stay opaque here (raw bytes), so only paired captures are decoded.
    """

    def __init__(self, period_ns: int, keep_rights: int = 8) -> None:
        self.period_ns = period_ns
        self.selector = SensorTimeSelector(period_ns)
        self.keep_rights = keep_rights
        self.waiting: OrderedDict[int, tuple[object, int]] = OrderedDict()
        self.rights: OrderedDict[int, object] = OrderedDict()
        self.counts = {"left": 0, "right": 0, "selected": 0, "missing_right": 0, "missed_bins": 0}

    def on_left(self, capture: int, left, received: int):
        """``(pairs, missing)``: completed ``(capture, left, right, received)`` pairs and
        ``(capture, received)`` captures given up for lack of a right image."""

        self.counts["left"] += 1
        pairs = []
        selection = self.selector.offer(capture)
        if selection is not None:
            self.counts["selected"] += 1
            self.counts["missed_bins"] += len(selection.missed_bins)
            if capture in self.rights:
                pairs.append((capture, left, self.rights.pop(capture), received))
            else:
                self.waiting[capture] = (left, received)
        missing = [
            (c, self.waiting.pop(c)[1]) for c in list(self.waiting) if c < capture - self.period_ns
        ]
        self.counts["missing_right"] += len(missing)
        return pairs, missing

    def on_right(self, capture: int, right):
        """The completed pair, if this right image completes a waiting capture."""

        self.counts["right"] += 1
        if capture in self.waiting:
            left, received = self.waiting.pop(capture)
            return (capture, left, right, received)
        self.rights[capture] = right
        while len(self.rights) > self.keep_rights:
            self.rights.popitem(last=False)
        return None

    def drain(self) -> list[tuple[int, int]]:
        """Captures still waiting when the run ends."""

        missing = [(c, received) for c, (_, received) in self.waiting.items()]
        self.counts["missing_right"] += len(missing)
        self.waiting.clear()
        return missing


def run_live(
    run: StereoRun,
    matcher: StereoMatcher,
    left_topic: str,
    right_topic: str,
    duration_s: float,
    log: Callable[[str], None] = print,
) -> dict:
    """Subscribe to both cameras and match the selected captures as they arrive.

    The callbacks receive serialized messages and read only the stamp (:func:`cdr_stamp`);
    just the paired, selected captures are deserialized. :class:`StereoPairer` applies the
    detector's selection policy, so the same captures are chosen. One worker runs the matcher;
    when it falls behind, the oldest pending pair is dropped and recorded as skipped.
    """

    import rclpy
    from rclpy.executors import ExternalShutdownException
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Image as ImageMsg

    pairer = StereoPairer(run.config.selection.period_ns)
    pending = DropOldestQueue(run.config.queue.max_pending)
    lock = threading.Lock()
    blank = np.zeros((0, 0, 3), np.uint8)

    def missing(capture: int, received: int, why: str) -> None:
        run.skip(StereoPair(blank, None, capture, received), f"missing right image: {why}")

    def enqueue(capture: int, left: bytes, right: bytes, received: int) -> None:
        try:
            pair = StereoPair(
                image_from_msg(deserialize_message(left, ImageMsg)),
                image_from_msg(deserialize_message(right, ImageMsg)),
                capture,
                received,
            )
        except ValueError as error:
            run.skip(StereoPair(blank, None, capture, received), str(error))
            return
        dropped = pending.put(pair)
        if dropped is not None:
            run.skip(dropped, "queue_full: the matcher was still busy with earlier pairs")

    def on_left(data: bytes) -> None:
        received = time.time_ns()
        with lock:
            pairs, gone = pairer.on_left(cdr_stamp(data), data, received)
            for capture, recv in gone:
                missing(capture, recv, "none with this capture time arrived")
            for capture, left, right, recv in pairs:
                enqueue(capture, left, right, recv)

    def on_right(data: bytes) -> None:
        with lock:
            pair = pairer.on_right(cdr_stamp(data), data)
            if pair is not None:
                capture, left, right, recv = pair
                enqueue(capture, left, right, recv)

    def worker() -> None:
        while (pair := pending.get()) is not None:
            run.process(pair, matcher)

    rclpy.init()
    node = rclpy.create_node("argus_stereo_depth")
    node.create_subscription(ImageMsg, left_topic, on_left, qos_profile_sensor_data, raw=True)
    node.create_subscription(ImageMsg, right_topic, on_right, qos_profile_sensor_data, raw=True)
    thread = threading.Thread(target=worker, name="matcher", daemon=True)
    thread.start()
    deadline = time.monotonic() + duration_s
    log(f"[depth] subscribed to {left_topic} and {right_topic} for {duration_s:.0f} s")
    try:
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
    except (KeyboardInterrupt, ExternalShutdownException):
        log("[depth] interrupted: finishing the pending pairs and writing the summary")
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
        with lock:
            for capture, recv in pairer.drain():
                missing(capture, recv, "the run ended first")
        pending.close()
        thread.join()
    if pairer.counts["left"] == 0:
        log(f"[depth] WARNING: no messages on {left_topic}; is the stereo bridge running?")
    return {
        "kind": "ros_topic",
        "topics": [left_topic, right_topic],
        **pairer.counts,
        "out_of_order": pairer.selector.out_of_order,
    }
