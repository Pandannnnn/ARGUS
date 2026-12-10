"""ROS 2 node: ORB-SLAM3's ordered native history stream → common SLAM records (#91).

Subscribes to the ARGUS ORB-SLAM3 node's ``native_topic`` (one JSON line per message) and
publishes the normalized records on ``/<uav>/slam/records`` (and the declaration, latched, on
``/<uav>/slam/declaration``), writing the same records to ``records.jsonl`` in ``output_dir``.

When ``init_reference_topic`` is set (PX4's sensor-derived ``VehicleLocalPosition``: live, or
replayed from a recording made with ``--with-init-refs``) it also runs the startup alignment
(:mod:`argus_slam.common.aligner`): v1 when the window closes, then a re-fit after each history
correction of the window's captures. Every version is appended to ``alignments.jsonl`` and
``alignment.json`` holds the latest; the
alignment is then frozen. The references it received are kept in ``init-references.jsonl``.
Without references the run ends with ``alignment.json`` saying the alignment is missing.

Run with ``use_sim_time`` (the replayed or simulated ``/clock``): the alignment's freeze time
and the reference/clock comparison use it. Record times come from the native lines.

Every second it also publishes its runtime identity (#97) on ``/<uav>/slam/runtime``
(``std_msgs/String``, JSON, latched): the hashes of the files it and the native node loaded
(``pins``, ``settings``, ``calibration``), the native source tree, the declared capabilities,
the initialization reference and whether native output is arriving. The UAV's executor
forwards it to the backend, which checks it against a prepared run configuration.
"""

from __future__ import annotations

import hashlib
import json
import signal
import time
import uuid
from pathlib import Path

from argus_slam.common import aligner as alg
from argus_slam.common import records as rec
from argus_slam.common.geometry import Pose
from argus_slam.common.transport import RecordSink
from argus_slam.orbslam3.normalizer import (
    CAPABILITIES,
    CORRECTION_BATCHES,
    PIPELINE,
    OrbNormalizer,
)

RUNTIME_SCHEMA = "argus-slam-runtime/1"
RUNTIME_PERIOD_S = 1.0


def _sha256(path: str) -> str:
    """``sha256:`` of a file the adapter or native node loaded; empty when not given."""

    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest() if path else ""


def runtime_identity(p: dict, *, instance_id: str) -> dict:
    """What this adapter and its native node run with (#97), from the files themselves."""

    calibration = json.loads(Path(p["calibration"]).read_text()) if p["calibration"] else {}
    return {
        "schema": RUNTIME_SCHEMA,
        "instance_id": instance_id,
        "uav_id": p["uav_id"],
        "estimator_instance_id": p["estimator_instance_id"],
        "pipeline": PIPELINE,
        "upstream_ref": p["upstream_ref"],
        "native_tree": p["native_tree"],
        "pins_sha256": _sha256(p["pins"]),
        "settings_sha256": _sha256(p["settings"]),
        "config_sha256": p["config_sha256"],
        "calibration_sha256": _sha256(p["calibration"]),
        "rig_id": calibration.get("rig_id", ""),
        "rig_sha256": calibration.get("rig_sha256", ""),
        "wrapper_sha256": p["wrapper_sha256"],
        "capabilities": dict(CAPABILITIES),
        "correction_batches": CORRECTION_BATCHES,
        "init_reference_topic": p["init_reference_topic"],
    }


def liveness(lines: int, last_native: float | None, now: float) -> dict:
    """Native output so far, and seconds since the last line (monotonic; None: none yet)."""

    age = None if last_native is None else round(max(0.0, now - last_native), 3)
    return {"native_lines": lines, "native_age_s": age}


def camera_to_body(calibration_path: str) -> Pose:
    """``T_camera_body`` (left optical → ``base_link``) from the rig calibration."""

    cal = json.loads(Path(calibration_path).read_text())
    frames = cal["frames"]
    for e in cal["extrinsics"]:
        if e["parent_frame"] == frames["body"] and e["child_frame"] == frames["left"]:
            t, q = e["translation_m"], e["rotation_xyzw"]
            body_from_cam = Pose.of((t["x"], t["y"], t["z"]), (q["x"], q["y"], q["z"], q["w"]))
            return body_from_cam.inverse()
    raise ValueError("calibration has no base_link -> left camera extrinsic")


def main() -> None:
    import rclpy
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    rclpy.init()
    node = Node("argus_orbslam3_adapter")
    node.set_parameters([Parameter("use_sim_time", Parameter.Type.BOOL, True)])
    p = {
        name: node.declare_parameter(name, default).value
        for name, default in {
            "output_dir": "",
            "uav_id": "uav-1",
            "estimator_instance_id": "orbslam3-a",
            "child_frame": "uav_1/left_camera_optical",
            "native_topic": "/orbslam3/argus_native",
            "upstream_ref": "",
            "config_sha256": "",
            "wrapper_sha256": "",
            "calibration": "",
            "init_reference_topic": "",
            "settings": "",
            "pins": "",
            "native_tree": "",
        }.items()
    }
    out = Path(p["output_dir"])
    factory = rec.RecordFactory(str(uuid.uuid4()), p["uav_id"], p["estimator_instance_id"])
    sink = RecordSink(node, p["uav_id"], out / "records.jsonl")

    aligner = None
    if p["init_reference_topic"]:
        alg.check_reference_topic(p["init_reference_topic"])
        aligner = alg.StartupAligner(camera_to_body(p["calibration"]))
    refs_log = (out / "init-references.jsonl").open("a", encoding="utf-8") if aligner else None
    norm = OrbNormalizer(
        factory,
        child_frame=p["child_frame"],
        upstream_ref=p["upstream_ref"],
        config_sha256=p["config_sha256"],
        wrapper_sha256=p["wrapper_sha256"],
        on_initialized=aligner.on_initialized if aligner else None,
    )

    def now_ns() -> int:
        return node.get_clock().now().nanoseconds

    alignment_log = alg.AlignmentLog(out)

    def write_alignment(result: dict) -> None:
        line = alignment_log.append(result)  # every version, append-only; alignment.json = latest
        node.get_logger().info(
            f"startup alignment v{line.get('alignment_version')}: {line.get('status')} "
            f"({line.get('cause', line.get('reason'))})"
        )

    identity = runtime_identity(p, instance_id=str(uuid.uuid4()))
    latched = QoSProfile(
        depth=1,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )
    runtime_pub = node.create_publisher(
        String, f"/{rec.ros_name(p['uav_id'])}/slam/runtime", latched
    )
    last_native: dict[str, float | None] = {"at": None}

    def publish_runtime() -> None:
        live = liveness(norm.stats["lines"], last_native["at"], time.monotonic())
        runtime_pub.publish(String(data=json.dumps(identity | live)))

    node.create_timer(RUNTIME_PERIOD_S, publish_runtime)

    def on_native(msg) -> None:
        last_native["at"] = time.monotonic()
        for record_type, record in norm.on_line(json.loads(msg.data)):
            sink.emit(record_type, record)
            if aligner is not None:
                version = alg.feed(aligner, record_type, record)
                if version is not None:
                    write_alignment(version)
        if aligner is not None:
            result = aligner.poll(norm.now_ns)
            if result is not None:
                write_alignment(result)

    native_qos = QoSProfile(
        depth=1000,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )
    node.create_subscription(String, p["native_topic"], on_native, native_qos)

    if aligner is not None:
        from px4_msgs.msg import VehicleLocalPosition
        from rclpy.qos import qos_profile_sensor_data

        def on_reference(m) -> None:
            clock = now_ns()
            refs_log.write(
                json.dumps(
                    {
                        "timestamp_us": int(m.timestamp),
                        "clock_ns": clock,
                        "x": m.x,
                        "y": m.y,
                        "z": m.z,
                        "heading": m.heading,
                        "xy_valid": bool(m.xy_valid),
                        "z_valid": bool(m.z_valid),
                    }
                )
                + "\n"
            )
            aligner.on_reference(
                alg.reference_from_local_position(
                    m.timestamp, m.x, m.y, m.z, m.heading, m.xy_valid, m.z_valid
                )
            )

        node.create_subscription(
            VehicleLocalPosition, p["init_reference_topic"], on_reference, qos_profile_sensor_data
        )

    stop = {"flag": False}

    def _stop(*_):
        stop["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    node.get_logger().info(f"ARGUS ORB-SLAM3 adapter ready: {out}")
    try:
        while rclpy.ok() and not stop["flag"]:
            rclpy.spin_once(node, timeout_sec=0.1)
    finally:
        # Drain what is still queued (the node's final history reads), briefly.
        for _ in range(50):
            rclpy.spin_once(node, timeout_sec=0.05)
        for record_type, record in norm.stream_lost(
            "ORB-SLAM3 node stopped without its end record (crashed or killed); "
            "no later pose exists"
        ):
            sink.emit(record_type, record)
        if aligner is not None:
            if not aligner.frozen:
                write_alignment(aligner.finish(norm.now_ns))
            refs_log.close()
        else:
            write_alignment(
                {
                    "status": "alignment_missing",
                    "reason": "no initialization reference topic configured for this run",
                    "frozen": True,
                }
            )
        alignment_log.close()
        stats = norm.stats | {
            "sessions": {
                s.id: {"index": s.index, "native_map_id": s.native_map_id}
                for s in norm.sessions.values()
            },
        }
        (out / "adapter-stats.json").write_text(json.dumps(stats, indent=2) + "\n")
        sink.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
