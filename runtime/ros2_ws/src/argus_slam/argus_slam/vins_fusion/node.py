"""ROS 2 node: VINS-Fusion (+ loop_fusion) native outputs → common SLAM records.

Run with ``use_sim_time`` so availability times are simulation time at receipt (the replayed
``/clock``). Writes ``records.jsonl``, ``native-history.jsonl`` (loop_fusion's raw export) and
``native-vio.jsonl`` / ``native-status.jsonl`` (raw VIO odometry and estimator status), for audit and offline validation, in ``output_dir`` and publishes on ``/<uav>/slam/records``.
"""

from __future__ import annotations

import json
import os
import signal
import time
import uuid
from pathlib import Path

from argus_slam.common.geometry import Pose
from argus_slam.common.records import RecordFactory
from argus_slam.common.transport import RecordSink
from argus_slam.vins_fusion.normalizer import VinsNormalizer


class ProcSampler:
    """CPU% (since the previous sample) and summed RSS (MB) of the given processes."""

    def __init__(self, pids: list[int]) -> None:
        self.pids = pids
        self.tick = os.sysconf("SC_CLK_TCK")
        self.page_mb = os.sysconf("SC_PAGE_SIZE") / 1e6
        self._last: tuple[float, float] | None = None

    def __call__(self) -> tuple[float, float] | None:
        cpu, rss = 0.0, 0.0
        try:
            for pid in self.pids:
                fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                cpu += (int(fields[11]) + int(fields[12])) / self.tick
                rss += int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * self.page_mb
        except (OSError, IndexError, ValueError):
            return None
        now = time.monotonic()
        last, self._last = self._last, (now, cpu)
        if last is None or now <= last[0]:
            return None
        return 100.0 * (cpu - last[1]) / (now - last[0]), rss


def _pose(msg) -> Pose:
    p, q = msg.pose.pose.position, msg.pose.pose.orientation
    return Pose.of((p.x, p.y, p.z), (q.x, q.y, q.z, q.w))


def _stamp_ns(header) -> int:
    return header.stamp.sec * 1_000_000_000 + header.stamp.nanosec


def main() -> None:
    import rclpy
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    rclpy.init()
    node = Node("argus_vins_adapter")
    # Availability times are simulation time: always follow the (replayed) /clock.
    node.set_parameters([Parameter("use_sim_time", Parameter.Type.BOOL, True)])
    p = {
        name: node.declare_parameter(name, default).value
        for name, default in {
            "output_dir": "",
            "uav_id": "uav-1",
            "estimator_instance_id": "vins-fusion-a",
            "child_frame": "uav_1/stereo_imu",
            "loop_fusion": True,
            "upstream_ref": "",
            "config_sha256": "",
            "wrapper_sha256": "",
            "vins_namespace": "/vins_estimator",
            # loop_fusion takes no --ros-args, so it publishes in the root namespace.
            "loop_namespace": "",
            "watch_pids": [0],
        }.items()
    }
    out = Path(p["output_dir"])
    factory = RecordFactory(str(uuid.uuid4()), p["uav_id"], p["estimator_instance_id"])
    sink = RecordSink(node, p["uav_id"], out / "records.jsonl")
    native = (out / "native-history.jsonl").open("a", encoding="utf-8")
    pids = [int(x) for x in p["watch_pids"] if int(x) > 0]
    norm = VinsNormalizer(
        factory,
        loop_fusion=bool(p["loop_fusion"]),
        child_frame=p["child_frame"],
        upstream_ref=p["upstream_ref"],
        config_sha256=p["config_sha256"],
        wrapper_sha256=p["wrapper_sha256"],
        process_sampler=ProcSampler(pids) if pids else None,
    )

    def now_ns() -> int:
        return node.get_clock().now().nanoseconds

    def emit(records) -> None:
        for record_type, record in records:
            sink.emit(record_type, record)

    pending: list = []

    def guarded(fn):
        """Hold inputs until the simulation clock runs; never stamp availability as zero."""

        def call(*args):
            t = now_ns()
            if t <= 0:
                pending.append((fn, args))
                return
            if not norm.declared:
                emit(norm.declaration(t))
            while pending:
                f, a = pending.pop(0)
                emit(f(*a, t))
            emit(fn(*args, t))

        return call

    vins, loop = p["vins_namespace"], p["loop_namespace"]
    reliable = QoSProfile(depth=2000, reliability=ReliabilityPolicy.RELIABLE)

    def on_history(msg) -> None:
        native.write(msg.data + "\n")
        native.flush()
        guarded(lambda ev, t: norm.on_history(ev, t))(json.loads(msg.data))

    status_log = (out / "native-status.jsonl").open("a", encoding="utf-8")

    def on_status(m) -> None:
        status_log.write(m.data + "\n")
        guarded(lambda st, t: norm.on_status(st, t))(json.loads(m.data))

    node.create_subscription(String, f"{vins}/argus_status", on_status, reliable)
    vio_log = (out / "native-vio.jsonl").open("a", encoding="utf-8")

    def on_vio(m) -> None:
        pose = _pose(m)
        vio_log.write(json.dumps({"t_ns": _stamp_ns(m.header), "p": pose.t, "q": pose.q}) + "\n")
        guarded(lambda ts, pose, cov, t: norm.on_vio(ts, pose, cov, t))(
            _stamp_ns(m.header), pose, list(m.pose.covariance)
        )

    node.create_subscription(Odometry, f"{vins}/odometry", on_vio, reliable)
    if p["loop_fusion"]:
        node.create_subscription(
            Odometry,
            f"{loop}/odometry_rect",
            lambda m: guarded(lambda ts, pose, t: norm.on_rect(ts, pose, t))(
                _stamp_ns(m.header), _pose(m)
            ),
            reliable,
        )
        node.create_subscription(String, f"{loop}/argus_history", on_history, reliable)

    stop = {"flag": False}

    def _stop(*_):
        stop["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    node.get_logger().info(f"ARGUS VINS adapter ready: {out}")
    try:
        while rclpy.ok() and not stop["flag"]:
            rclpy.spin_once(node, timeout_sec=0.1)
    finally:
        (out / "adapter-stats.json").write_text(
            json.dumps(
                norm.stats | {"sessions": {k: s.id for k, s in norm.sessions.items()}}, indent=2
            )
            + "\n"
        )
        sink.close()
        native.close()
        vio_log.close()
        status_log.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
