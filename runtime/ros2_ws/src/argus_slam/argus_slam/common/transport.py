"""Emit normalized records on ROS 2 (``argus_slam_msgs/SlamRecord``) and to the run log.

Every record goes to both outputs in the same order: the append-only ``records.jsonl`` in the
run folder first (the durable copy), then ``/<uav>/slam/records``. Declarations are also
latched on ``/<uav>/slam/declaration`` for late subscribers. rclpy is imported lazily so the
rest of ``argus_slam.common`` stays importable without ROS.
"""

from __future__ import annotations

import json
from pathlib import Path

from argus_slam.common.records import ESTIMATOR_DECLARATION, ros_name
from argus_slam.common.runlog import RunLog

RECORDS_DEPTH = 1000


class RecordSink:
    def __init__(self, node, uav_id: str, log_path: Path) -> None:
        from argus_slam_msgs.msg import SlamRecord
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

        self._msg = SlamRecord
        base = f"/{ros_name(uav_id)}/slam"
        reliable = QoSProfile(depth=RECORDS_DEPTH, reliability=ReliabilityPolicy.RELIABLE)
        latched = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self._records = node.create_publisher(SlamRecord, f"{base}/records", reliable)
        self._declaration = node.create_publisher(SlamRecord, f"{base}/declaration", latched)
        self.log = RunLog(log_path)

    def emit(self, record_type: str, record: dict) -> None:
        line = self.log.append(record_type, record)
        msg = self._msg()
        msg.schema = line["schema"]
        msg.record_type = record_type
        msg.sequence = line["sequence"]
        msg.uav_id = line["uav_id"]
        msg.estimator_instance_id = line["estimator_instance_id"]
        msg.map_session_id = line["map_session_id"] or ""
        msg.simulation_time_ns = line["simulation_time_ns"]
        msg.payload_json = json.dumps(record, separators=(",", ":"))
        self._records.publish(msg)
        if record_type == ESTIMATOR_DECLARATION:
            self._declaration.publish(msg)

    def close(self) -> None:
        self.log.close()
