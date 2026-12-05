#!/usr/bin/env python3
"""M2-CAM01 (#86): check the live stereo + IMU streams of a running x500_stereo SITL stack.

    PYTHONNOUSERSITE=1 python3 simulation/scripts/check_stereo_stream.py --run <run dir> [--seconds 15]
        [--keep-bag | --bag <existing bag>]

Records the topics in calibration.json plus /clock with the C++ `ros2 bag` recorder for the given
time, then analyses the bag offline. (A live Python subscriber cannot keep up with two 640x480 RGB
streams: it saw ~13 Hz where the bag and Gazebo both see 20 Hz.) Checks: left/right frames share
identical simulation stamps at the configured rate; the IMU runs at its rate and brackets every
image (a sample at or before and one at or after it, each within two IMU periods, which both VI
pipelines need to integrate across the frame); camera_info matches the model calibration; frame IDs, encoding and size are as configured;
stamps follow the simulation clock. Writes <run>/stereo-stream.json and one matched image pair
(stereo-left.ppm, stereo-right.ppm). Needs the ROS 2 environment sourced and the stack's DDS
transport settings (FASTDDS_BUILTIN_TRANSPORTS=SHM). The ROS modules are imported where they
are used, so the checks themselves can be tested without ROS.
"""

from __future__ import annotations

import argparse
import bisect
import json
import os
import shutil
import signal
import statistics
import subprocess
import time
from pathlib import Path


def ns(stamp) -> int:
    return stamp.sec * 10**9 + stamp.nanosec


class Recorder:
    """What the bag holds, in the shape the checks expect."""

    def __init__(self) -> None:
        self.images: dict[str, list[tuple[int, str, str, int, int]]] = {"left": [], "right": []}
        self.info: dict = {}  # side → sensor_msgs CameraInfo
        self.imu: list[tuple[int, str]] = []
        self.clock: list[int] = []
        self.sample: dict[str, dict] = {"left": {}, "right": {}}  # side → stamp → Image

    def load(self, bag: Path, topics: dict) -> None:
        import rosbag2_py
        from rclpy.serialization import deserialize_message
        from rosgraph_msgs.msg import Clock
        from sensor_msgs.msg import CameraInfo, Image, Imu

        reader = rosbag2_py.SequentialReader()
        reader.open(
            rosbag2_py.StorageOptions(uri=str(bag), storage_id="mcap"),
            rosbag2_py.ConverterOptions("cdr", "cdr"),
        )
        sides = {topics["left_image"]: "left", topics["right_image"]: "right"}
        infos = {topics["left_camera_info"]: "left", topics["right_camera_info"]: "right"}
        while reader.has_next():
            topic, data, _ = reader.read_next()
            if topic in sides:
                side = sides[topic]
                msg = deserialize_message(data, Image)
                stamp = ns(msg.header.stamp)
                self.images[side].append(
                    (stamp, msg.header.frame_id, msg.encoding, msg.width, msg.height)
                )
                if len(self.sample[side]) < 40:
                    self.sample[side][stamp] = msg
            elif topic in infos:
                self.info.setdefault(infos[topic], deserialize_message(data, CameraInfo))
            elif topic == topics["imu"]:
                msg = deserialize_message(data, Imu)
                self.imu.append((ns(msg.header.stamp), msg.header.frame_id))
            elif topic == "/clock":
                self.clock.append(ns(deserialize_message(data, Clock).clock))


def record(bag: Path, topics: dict, seconds: float) -> None:
    if bag.exists():
        shutil.rmtree(bag)
    with (bag.parent / "stereo-check-bag.log").open("w") as log:
        proc = subprocess.Popen(
            ["ros2", "bag", "record", "-s", "mcap", "-o", str(bag), "/clock", *topics.values()],
            stdout=log,
            stderr=subprocess.STDOUT,
            env=os.environ,
            start_new_session=True,
        )
        time.sleep(seconds)
        # Stop the whole recorder group and make sure nothing keeps writing: an interrupted
        # recorder has been seen to outlive its launcher while writing ~37 MB/s of raw stereo.
        for sig, grace in ((signal.SIGINT, 15), (signal.SIGTERM, 10), (signal.SIGKILL, 5)):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                return
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                try:
                    os.killpg(proc.pid, 0)
                except ProcessLookupError:
                    proc.wait(timeout=5)
                    return
                time.sleep(0.2)


def rate(stamps: list[int]) -> dict:
    gaps = [(b - a) / 1e9 for a, b in zip(stamps, stamps[1:], strict=False)]
    if not gaps:
        return {"samples": len(stamps)}
    return {
        "samples": len(stamps),
        "rate_hz": round(1 / statistics.mean(gaps), 3),
        "gap_s": {"min": round(min(gaps), 6), "max": round(max(gaps), 6)},
        "monotonic": all(g > 0 for g in gaps),
    }


def write_ppm(path: Path, msg) -> None:
    path.write_bytes(f"P6 {msg.width} {msg.height} 255\n".encode() + bytes(msg.data))


WARMUP_NS = 2 * 10**9
"""Subscriptions connect one by one when recording starts; only steady state is measured."""


def steady(rec: Recorder) -> int:
    """Drop the recorder's first two seconds (by simulation stamp) from every stream."""

    stamps = [s for side in rec.images.values() for s, *_ in side]
    if not stamps:
        return 0  # nothing recorded: the checks below fail instead of raising
    first = min(stamps)
    cutoff = first + WARMUP_NS
    dropped = 0
    for side in rec.images:
        before = len(rec.images[side])
        rec.images[side] = [m for m in rec.images[side] if m[0] >= cutoff]
        dropped += before - len(rec.images[side])
    rec.imu = [m for m in rec.imu if m[0] >= cutoff]
    return dropped


def brackets(imu: list[int], stamp: int, window: float) -> bool:
    """An IMU sample at or before ``stamp`` and one at or after it, each within ``window`` ns."""

    after = bisect.bisect_left(imu, stamp)
    before = bisect.bisect_right(imu, stamp) - 1
    return (
        before >= 0
        and stamp - imu[before] <= window
        and after < len(imu)
        and imu[after] - stamp <= window
    )


def check(rec: Recorder, calibration: dict) -> dict:
    warmup_frames = steady(rec)
    expected_cam = calibration["rates_hz"]["cameras"]
    expected_imu = calibration["rates_hz"]["imu"]
    frames = calibration["frames"]
    left = sorted(s for s, *_ in rec.images["left"])
    right = sorted(s for s, *_ in rec.images["right"])
    paired = set(left) & set(right)
    imu = sorted(s for s, _ in rec.imu)
    # Topics stop recording at slightly different moments; judge images inside the IMU's span.
    covered = sorted(s for s in paired if imu and imu[0] <= s <= imu[-1])
    # Sensors fire on the 4 ms physics step, so a 200 Hz IMU arrives 4 or 8 ms apart (and frames
    # 48 or 52 ms apart): allow two IMU periods on each side of an image.
    window = 2e9 / expected_imu
    bracketed = sum(1 for s in covered if brackets(imu, s, window))
    results = {
        "left": rate(left),
        "right": rate(right),
        "imu": rate(imu),
        "pairs": {"left": len(left), "right": len(right), "identical_stamps": len(paired)},
        "warmup_frames_excluded": warmup_frames,
        "imu_brackets_images": {
            "images_in_imu_span": len(covered),
            "outside_span": len(paired) - len(covered),
            "bracketed_within_two_imu_periods_each_side": bracketed,
        },
        "clock": {
            "samples": len(rec.clock),
            "last_ns": rec.clock[-1] if rec.clock else None,
            "last_image_ns": left[-1] if left else None,
        },
        "frame_ids": {
            "left": sorted({f for _, f, *_ in rec.images["left"]}),
            "right": sorted({f for _, f, *_ in rec.images["right"]}),
            "imu": sorted({f for _, f in rec.imu}),
        },
        "format": sorted({(e, w, h) for side in rec.images for _, _, e, w, h in rec.images[side]}),
        "camera_info": {
            side: {
                "k": list(rec.info[side].k),
                "d": list(rec.info[side].d),
                "frame_id": rec.info[side].header.frame_id,
                "width": rec.info[side].width,
                "height": rec.info[side].height,
            }
            for side in rec.info
        },
    }
    checks = {}
    for side in ("left", "right"):
        r = results[side]
        checks[f"{side}_rate"] = abs(r.get("rate_hz", 0) - expected_cam) <= 0.5 and r.get(
            "monotonic", False
        )
        k = calibration["cameras"][side]
        info = results["camera_info"].get(side)
        checks[f"{side}_camera_info"] = (
            bool(info)
            and all(
                abs(a - b) <= 0.5
                for a, b in zip(
                    (info["k"][0], info["k"][4], info["k"][2], info["k"][5]),
                    (k["fx_px"], k["fy_px"], k["cx_px"], k["cy_px"]),
                    strict=True,
                )
            )
            and info["width"] == k["width_px"]
            and info["height"] == k["height_px"]
        )
    checks["stereo_pairs_identical_stamps"] = len(paired) >= 0.98 * min(len(left), len(right)) > 0
    checks["imu_rate"] = abs(results["imu"].get("rate_hz", 0) - expected_imu) <= 5 and results[
        "imu"
    ].get("monotonic", False)
    checks["imu_brackets_every_pair"] = bracketed == len(covered) > 0
    checks["frame_ids"] = (
        results["frame_ids"]["left"] == [frames["left"]]
        and results["frame_ids"]["right"] == [frames["right"]]
        and results["frame_ids"]["imu"] == [frames["imu"]]
    )
    checks["format"] = results["format"] == [("rgb8", 640, 480)]
    checks["simulation_clock"] = (
        bool(rec.clock) and bool(left) and abs(rec.clock[-1] - left[-1]) < 5e9
    )
    return {"passed": all(checks.values()), "checks": checks, "results": results}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument("--bag", type=Path, help="analyse an existing bag instead of recording")
    parser.add_argument("--keep-bag", action="store_true", help="keep the recorded bag (~37 MB/s)")
    args = parser.parse_args()
    calibration = json.loads((args.run / "calibration.json").read_text())
    bag = args.bag or args.run / "stereo-check-bag"
    if not args.bag:
        record(bag, calibration["topics"], args.seconds)
    rec = Recorder()
    rec.load(bag, calibration["topics"])
    if not (args.bag or args.keep_bag):
        shutil.rmtree(bag, ignore_errors=True)
    report = check(rec, calibration)
    common = sorted(set(rec.sample["left"]) & set(rec.sample["right"]))
    if common:
        write_ppm(args.run / "stereo-left.ppm", rec.sample["left"][common[-1]])
        write_ppm(args.run / "stereo-right.ppm", rec.sample["right"][common[-1]])
    (args.run / "stereo-stream.json").write_text(json.dumps(report, indent=2))
    print(
        json.dumps(
            {
                "passed": report["passed"],
                "checks": report["checks"],
                "rates": {k: report["results"][k].get("rate_hz") for k in ("left", "right", "imu")},
                "pairs": report["results"]["pairs"],
            },
            indent=2,
        )
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
