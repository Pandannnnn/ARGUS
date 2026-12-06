#!/usr/bin/env python3
"""M2-DET01 (#87): fixed-pose stereo frame sets from a generated development flood scene.

    PYTHONNOUSERSITE=1 python3 simulation/scripts/capture_detection_frames.py \
        --scene data/scenes/flood-dev-a/baseline --height-m 12 --out data/detection/frames/<name>

Owner decision 2026-12-05 (#87 amendment, Q2): the 16 condition groups come from the stereo rig
held at fixed poses in each development world, at both heights, with the in-flight camera tilt
(the x500_stereo body level, so the rig looks 45 deg down), rather than from flights (which need
#97). Gazebo runs alone (headless, GPU rendering): no PX4, no ROS graph, no flight.

The poses depend only on the scene's zone polygon, never on the evaluator-only answer key: four
on the zone's edge midpoints, inset by --inset-m and facing the centre, and one over the centre
facing +x. At each pose the rig settles for --settle-s, then --seconds of matched left/right
frames are written to <out>/bag (MCAP, sensor_msgs/Image, rgb8, header stamp = simulation time)
for `argus-detect bag`. <out>/poses.json records each pose and its simulation-time window;
<out>/capture.json records the world, its manifest hash, the rig, the heights and the counts.
Refuses evaluation scenes. Run with the system Python (gz.transport13, rosbag2_py) and
PYTHONNOUSERSITE=1; source gz_harmonic_env.sh, gpu_render_env.sh and ROS 2 first.
"""

import argparse
import json
import math
import os
import signal
import subprocess
import threading
import time
from pathlib import Path

import rosbag2_py
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_pb2 import Pose
from gz.transport13 import Node
from rclpy.serialization import serialize_message
from sensor_msgs.msg import Image as ImageMsg

ROOT = Path(__file__).resolve().parents[2]
CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"
PX4_MODELS = Path(os.environ.get("ARGUS_DEPS", Path.home() / "argus-deps")) / (
    "PX4-Autopilot/Tools/simulation/gz/models"
)
RIG = "rig"


def rpy_quat(roll: float, pitch: float, yaw: float) -> tuple[float, float, float, float]:
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
        cr * cp * cy + sr * sp * sy,
    )


def fixed_poses(polygon: list[list[float]], height_m: float, inset_m: float) -> list[dict]:
    """Edge midpoints (inset, facing the centre) and the centre, from the zone polygon only."""

    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    hx, hy = (max(xs) - min(xs)) / 2 - inset_m, (max(ys) - min(ys)) / 2 - inset_m
    poses = [
        ("west_edge_facing_east", cx - hx, cy, 0.0),
        ("east_edge_facing_west", cx + hx, cy, math.pi),
        ("south_edge_facing_north", cx, cy - hy, math.pi / 2),
        ("north_edge_facing_south", cx, cy + hy, -math.pi / 2),
        ("centre_facing_east", cx, cy, 0.0),
    ]
    return [
        {"name": n, "xyz": [round(x, 3), round(y, 3), height_m], "yaw_rad": round(yaw, 6)}
        for n, x, y, yaw in poses
    ]


def world_with_rig(world_sdf: str, pose: dict) -> str:
    x, y, z = pose["xyz"]
    include = (
        f"<include><uri>model://x500_stereo</uri><name>{RIG}</name><static>true</static>"
        f"<pose>{x} {y} {z} 0 0 {pose['yaw_rad']}</pose></include>\n"
    )
    end = world_sdf.rindex("</world>")
    return world_sdf[:end] + include + world_sdf[end:]


class Pairs:
    """Matched left/right frames from Gazebo transport, keyed by simulation stamp."""

    def __init__(self, node: Node, topics: dict) -> None:
        self.lock = threading.Lock()
        self.frames: dict[str, dict[int, Image]] = {"left": {}, "right": {}}
        for side in ("left", "right"):
            node.subscribe(Image, topics[f"{side}_image"], lambda m, s=side: self.on(s, m))

    def on(self, side: str, msg: Image) -> None:
        stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nsec
        with self.lock:
            self.frames[side][stamp] = msg
            for old in sorted(self.frames[side])[:-200]:
                del self.frames[side][old]

    def latest(self) -> int:
        with self.lock:
            return max(self.frames["left"], default=0)

    def matched(self, start_ns: int, end_ns: int) -> list[tuple[int, Image, Image]]:
        with self.lock:
            common = sorted(set(self.frames["left"]) & set(self.frames["right"]))
            return [
                (s, self.frames["left"][s], self.frames["right"][s])
                for s in common
                if start_ns <= s < end_ns
            ]


def to_ros(msg: Image, stamp_ns: int, frame_id: str) -> ImageMsg:
    out = ImageMsg()
    out.header.stamp.sec, out.header.stamp.nanosec = divmod(stamp_ns, 10**9)
    out.header.frame_id = frame_id
    out.height, out.width = msg.height, msg.width
    out.encoding = "rgb8"
    out.is_bigendian = 0
    out.step = msg.width * 3
    out.data = msg.data
    return out


def stop(server: subprocess.Popen) -> None:
    for sig, grace in ((signal.SIGTERM, 20), (signal.SIGKILL, 10)):
        try:
            os.killpg(server.pid, sig)
        except ProcessLookupError:
            break
        try:
            server.wait(timeout=grace)
            break
        except subprocess.TimeoutExpired:
            continue


def set_pose(node: Node, world: str, pose: dict) -> None:
    msg = Pose(name=RIG)
    msg.position.x, msg.position.y, msg.position.z = pose["xyz"]
    q = rpy_quat(0.0, 0.0, pose["yaw_rad"])
    msg.orientation.x, msg.orientation.y, msg.orientation.z, msg.orientation.w = q
    for _ in range(5):
        ok, _ = node.request(f"/world/{world}/set_pose", msg, Pose, Boolean, 5000)
        if ok:
            return
        time.sleep(0.5)
    raise RuntimeError(f"set_pose failed for {pose['name']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", type=Path, required=True, help="data/scenes/<layout>/<variant>")
    parser.add_argument("--height-m", type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=2.0, help="clip length per pose")
    parser.add_argument("--settle-s", type=float, default=1.0)
    parser.add_argument("--inset-m", type=float, default=7.0)
    parser.add_argument("--render", default=os.environ.get("ARGUS_GZ_RENDER_PLUGIN", "ogre2"))
    args = parser.parse_args()

    manifest = json.loads((args.scene / "manifest.json").read_text())
    if manifest.get("split") != "development":
        raise SystemExit(
            f"refused: {args.scene} is split {manifest.get('split')!r}, not development"
        )
    zone = json.loads(next((args.scene / "zones").glob("*.json")).read_text())
    if args.height_m < zone["min_safe_altitude_m"]:
        raise SystemExit(
            f"refused: {args.height_m} m is below the scene's minimum safe altitude "
            f"{zone['min_safe_altitude_m']} m"
        )
    world_name = manifest["world_name"]
    world_file = args.scene / f"{world_name}.sdf"
    calibration = json.loads(CALIBRATION.read_text())
    poses = fixed_poses(zone["zone"]["polygon_m"], args.height_m, args.inset_m)

    args.out.mkdir(parents=True)
    world_path = args.out / f"{world_name}_rig.sdf"
    world_path.write_text(world_with_rig(world_file.read_text(), poses[0]))
    env = os.environ | {
        "GZ_IP": "127.0.0.1",
        "GZ_PARTITION": f"argus_det01_{os.getpid()}",
        "GZ_SIM_RESOURCE_PATH": ":".join(
            filter(
                None,
                [
                    str(PX4_MODELS),
                    str(ROOT / "simulation" / "models"),
                    os.environ.get("GZ_SIM_RESOURCE_PATH", ""),
                ],
            )
        ),
    }
    os.environ.update({k: env[k] for k in ("GZ_IP", "GZ_PARTITION")})
    # The bag is set up before Gazebo starts, so a setup failure cannot leave Gazebo running.
    writer = rosbag2_py.SequentialWriter()
    writer.open(
        # Lossless zstd chunks, as #89's recorder: raw stereo is ~0.9 MB a frame.
        rosbag2_py.StorageOptions(
            uri=str(args.out / "bag"), storage_id="mcap", storage_preset_profile="zstd_fast"
        ),
        rosbag2_py.ConverterOptions("cdr", "cdr"),
    )
    topics = calibration["topics"]
    frame_ids = {side: calibration["frames"][side] for side in ("left", "right")}
    for topic_id, side in enumerate(("left", "right")):
        writer.create_topic(
            rosbag2_py.TopicMetadata(
                id=topic_id,
                name=topics[f"{side}_image"],
                type="sensor_msgs/msg/Image",
                serialization_format="cdr",
            )
        )
    server = subprocess.Popen(
        [
            "gz",
            "sim",
            "-s",
            "-r",
            "--headless-rendering",
            "--render-engine-server",
            args.render,
            str(world_path),
        ],
        env=env,
        stdout=(args.out / "gz.log").open("w"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    records = []
    try:
        node = Node()
        pairs = Pairs(node, topics)
        deadline = time.monotonic() + 120
        while pairs.latest() == 0:
            if time.monotonic() > deadline or server.poll() is not None:
                raise RuntimeError("no camera frames from Gazebo; see gz.log")
            time.sleep(0.5)
        for pose in poses:
            set_pose(node, world_name, pose)
            settle_from = pairs.latest()
            while pairs.latest() < settle_from + int(args.settle_s * 1e9):
                time.sleep(0.05)
            start = pairs.latest() + 1
            end = start + int(args.seconds * 1e9)
            while pairs.latest() < end:
                if server.poll() is not None:
                    raise RuntimeError("Gazebo exited; see gz.log")
                time.sleep(0.05)
            clip = pairs.matched(start, end)
            for stamp, left, right in clip:
                for side, msg in (("left", left), ("right", right)):
                    writer.write(
                        topics[f"{side}_image"],
                        serialize_message(to_ros(msg, stamp, frame_ids[side])),
                        stamp,
                    )
            records.append(pose | {"sim_start_ns": start, "sim_end_ns": end, "pairs": len(clip)})
    finally:
        del writer
        stop(server)
    (args.out / "poses.json").write_text(json.dumps(records, indent=2) + "\n")
    (args.out / "capture.json").write_text(
        json.dumps(
            {
                "issue": "#87 M2-DET01",
                "scene": manifest["scene_id"],
                "variant": manifest["variant"],
                "world": world_name,
                "world_sha256": manifest["world_sha256"],
                "manifest_sha256": manifest.get("config_sha256"),
                "min_safe_altitude_m": zone["min_safe_altitude_m"],
                "height_m": args.height_m,
                "rig": "x500_stereo, static, body level (cameras 45 deg down)",
                "inset_m": args.inset_m,
                "seconds_per_pose": args.seconds,
                "settle_s": args.settle_s,
                "render": args.render,
                "pairs": sum(r["pairs"] for r in records),
            },
            indent=2,
        )
        + "\n"
    )
    print(json.dumps({"out": str(args.out), "poses": [(r["name"], r["pairs"]) for r in records]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
