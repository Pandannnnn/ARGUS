"""Frame sources: the live ROS 2 camera topic, a recorded stereo bag, or an earlier run.

All three apply the same :class:`SensorTimeSelector` to capture times, so the same stream
selects the same images whichever way it is read. The ROS modules are imported only inside
the live and bag sources: they need ROS 2 Jazzy's Python path (``source
/opt/ros/jazzy/setup.bash``); nothing else in the package does.
"""

import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image

from argus_detection.config import file_sha256
from argus_detection.pipeline import DropOldestQueue, Frame, FrameProcessor
from argus_detection.records import FrameRecord, SourceRef
from argus_detection.selection import Selected, SensorTimeSelector


def stamp_ns(stamp) -> int:
    return int(stamp.sec) * 1_000_000_000 + int(stamp.nanosec)


def image_from_msg(msg) -> np.ndarray:
    """A ``sensor_msgs/Image`` (``rgb8``) as an (H, W, 3) uint8 array, copied out of the message."""

    if msg.encoding != "rgb8":
        raise ValueError(f"expected rgb8, got {msg.encoding!r}")
    height, width, step = int(msg.height), int(msg.width), int(msg.step)
    if step < width * 3:
        raise ValueError(f"row step {step} is shorter than {width} rgb8 pixels")
    data = np.frombuffer(bytes(msg.data), dtype=np.uint8)
    if data.size != height * step:
        raise ValueError(f"image data has {data.size} bytes, expected {height * step}")
    return data.reshape(height, step)[:, : width * 3].reshape(height, width, 3).copy()


class SourceStats:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.messages = 0
        self.first_capture_ns: int | None = None
        self.last_capture_ns: int | None = None
        self.decode_errors: list[str] = []

    def saw(self, capture_ns: int) -> None:
        self.messages += 1
        if self.first_capture_ns is None:
            self.first_capture_ns = capture_ns
        self.last_capture_ns = capture_ns

    def as_dict(self, selector: SensorTimeSelector | None) -> dict:
        span = (
            (self.last_capture_ns - self.first_capture_ns) / 1e9
            if self.first_capture_ns is not None and self.last_capture_ns is not None
            else 0.0
        )
        return {
            "kind": self.kind,
            "messages": self.messages,
            "capture_span_s": round(span, 3),
            "messages_per_sim_s": round((self.messages - 1) / span, 3) if span else None,
            "out_of_order": selector.out_of_order if selector else 0,
            "decode_errors": self.decode_errors[:20],
        }


def run_live(
    processor: FrameProcessor,
    topic: str,
    duration_s: float,
    max_selected: int | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    """Subscribe to the live camera topic and detect on selected frames as they arrive.

    The ROS callback only selects and enqueues; one worker thread runs the detector. When it
    falls behind, the oldest pending frame is dropped and recorded as skipped.
    """

    import rclpy
    from rclpy.executors import ExternalShutdownException
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image as ImageMsg

    config = processor.config
    selector = SensorTimeSelector(config.selection.period_ns)
    stats = SourceStats("ros_topic")
    pending = DropOldestQueue(config.queue.max_pending)
    selected = 0

    def worker() -> None:
        while (frame := pending.get()) is not None:
            processor.process(frame)

    def on_image(msg) -> None:
        nonlocal selected
        received = time.time_ns()
        capture = stamp_ns(msg.header.stamp)
        stats.saw(capture)
        selection = selector.offer(capture)
        if selection is None or (max_selected is not None and selected >= max_selected):
            return
        selected += 1
        source = SourceRef(kind="ros_topic", topic=topic, message_index=stats.messages - 1)
        try:
            rgb = image_from_msg(msg)
        except ValueError as error:
            stats.decode_errors.append(str(error))
            rgb = np.zeros((0, 0, 3), np.uint8)
        dropped = pending.put(Frame(rgb, capture, selection, source, received))
        if dropped is not None:
            processor.skip(dropped, "queue_full: the detector was still busy with earlier frames")

    rclpy.init()
    node = rclpy.create_node("argus_person_detector")
    node.create_subscription(ImageMsg, topic, on_image, qos_profile_sensor_data)
    thread = threading.Thread(target=worker, name="detector", daemon=True)
    thread.start()
    deadline = time.monotonic() + duration_s
    log(f"[detect] subscribed to {topic} for {duration_s:.0f} s")
    try:
        while time.monotonic() < deadline:
            if max_selected is not None and selected >= max_selected:
                break
            rclpy.spin_once(node, timeout_sec=0.1)
    except (KeyboardInterrupt, ExternalShutdownException):
        log("[detect] interrupted: finishing the pending frames and writing the summary")
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
        pending.close()
        thread.join()
    if stats.messages == 0:
        log(f"[detect] WARNING: no messages on {topic}; is the stereo bridge running?")
    return stats.as_dict(selector)


def run_bag(
    processor: FrameProcessor,
    bag: Path,
    topic: str,
    max_selected: int | None = None,
) -> dict:
    """Read a recorded mcap bag offline; every selected frame is processed (no skips)."""

    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Image as ImageMsg

    selector = SensorTimeSelector(processor.config.selection.period_ns)
    stats = SourceStats("bag")
    reader = rosbag2_py.SequentialReader()
    reader.open(
        rosbag2_py.StorageOptions(uri=str(bag), storage_id="mcap"),
        rosbag2_py.ConverterOptions("cdr", "cdr"),
    )
    reader.set_filter(rosbag2_py.StorageFilter(topics=[topic]))
    selected = 0
    while reader.has_next():
        name, data, _ = reader.read_next()
        if name != topic:
            continue
        msg = deserialize_message(data, ImageMsg)
        capture = stamp_ns(msg.header.stamp)
        stats.saw(capture)
        selection = selector.offer(capture)
        if selection is None:
            continue
        received = time.time_ns()
        try:
            rgb = image_from_msg(msg)
        except ValueError as error:
            stats.decode_errors.append(str(error))
            rgb = np.zeros((0, 0, 3), np.uint8)
        source = SourceRef(
            kind="bag", topic=topic, location=str(bag), message_index=stats.messages - 1
        )
        processor.process(Frame(rgb, capture, selection, source, received))
        selected += 1
        if max_selected is not None and selected >= max_selected:
            break
    return stats.as_dict(selector)


def run_replay(processor: FrameProcessor, earlier_run: Path) -> dict:
    """Re-detect on an earlier run's exact images (identical-evidence replay).

    The images, capture times and selections are taken from the earlier records and the
    image checksums are verified; skipped and failed records stay skipped, with their reason.
    """

    earlier_run = Path(earlier_run)
    stats = SourceStats("replay")
    records = sorted(load_records(earlier_run), key=lambda r: r.capture_time_ns)
    for record in records:
        stats.saw(record.capture_time_ns)
        selection = Selected(
            record.selection.bin_index,
            record.selection.offset_ns,
            tuple(range(record.selection.missed_bins_before)),
        )
        source = SourceRef(kind="replay", location=str(earlier_run))
        received = time.time_ns()
        if record.status != "processed" or record.image is None:
            blank = np.zeros((record.image_height_px, record.image_width_px, 3), np.uint8)
            processor.skip(
                Frame(blank, record.capture_time_ns, selection, source, received),
                f"not processed in the replayed run ({record.status}): {record.reason}"[:500],
            )
            continue
        path = earlier_run / record.image.path
        if file_sha256(path) != record.image.sha256:
            stats.decode_errors.append(f"{record.image.path}: checksum differs from its record")
            continue
        rgb = np.asarray(Image.open(path).convert("RGB"))
        processor.process(Frame(rgb, record.capture_time_ns, selection, source, received))
    return stats.as_dict(None)


def copy_run_inputs(earlier_run: Path, out_dir: Path) -> None:
    """Keep the replayed run's own manifest beside the new one, for provenance."""

    shutil.copy2(Path(earlier_run) / "run.json", Path(out_dir) / "replayed-run.json")
    summary = Path(earlier_run) / "summary.json"
    if summary.is_file():
        shutil.copy2(summary, Path(out_dir) / "replayed-summary.json")


def load_records(run_dir: Path) -> list[FrameRecord]:
    return [
        FrameRecord.model_validate_json(line)
        for line in (Path(run_dir) / "detections.jsonl").read_text().splitlines()
        if line.strip()
    ]
