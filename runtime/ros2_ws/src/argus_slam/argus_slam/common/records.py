"""Build normalized SLAM records as plain JSON-ready dicts.

Each builder returns the JSON form of one ``argus_contracts.observations`` model:
:class:`EstimatorDeclaration`, :class:`PoseSample`, :class:`PoseRevisionBatch`,
:class:`SessionEvent` or :class:`EstimatorMeasurement`. The builders use only the standard
library so an adapter can run in the system Python beside rclpy; the contract models
validate the same dicts in the tests and in the offline analysis
(``experiments/slam/vins_fusion/vin01_analysis.py``).

Nothing here depends on one estimator. An adapter supplies its identity once, in
:class:`RecordFactory`, and its native values per record.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from argus_slam.common.geometry import Pose

SCHEMA = "argus-slam-record/v1"

ESTIMATOR_DECLARATION = "estimator_declaration"
POSE_SAMPLE = "pose_sample"
POSE_REVISION_BATCH = "pose_revision_batch"
SESSION_EVENT = "session_event"
ESTIMATOR_MEASUREMENT = "estimator_measurement"
RECORD_TYPES = (
    ESTIMATOR_DECLARATION,
    POSE_SAMPLE,
    POSE_REVISION_BATCH,
    SESSION_EVENT,
    ESTIMATOR_MEASUREMENT,
)

UNAVAILABLE = "unavailable"


def sha256_files(paths: list[Path]) -> str:
    """``sha256:`` digest over files in the given order (name and bytes of each)."""

    h = hashlib.sha256()
    for p in paths:
        h.update(p.name.encode() + b"\0")
        h.update(Path(p).read_bytes())
        h.update(b"\0")
    return "sha256:" + h.hexdigest()


def transform(parent: str, child: str, pose: Pose) -> dict:
    return {
        "parent_frame": parent,
        "child_frame": child,
        "translation_m": {"x": pose.t[0], "y": pose.t[1], "z": pose.t[2]},
        "rotation_xyzw": {"x": pose.q[0], "y": pose.q[1], "z": pose.q[2], "w": pose.q[3]},
    }


def pose_of(transform_dict: dict) -> Pose:
    t = transform_dict["translation_m"]
    q = transform_dict["rotation_xyzw"]
    return Pose.of((t["x"], t["y"], t["z"]), (q["x"], q["y"], q["z"], q["w"]))


def ros_name(identity: str) -> str:
    """``uav-1`` → ``uav_1``: frame and topic names allow no hyphen."""

    return identity.replace("-", "_").replace(".", "_")


@dataclass
class RecordFactory:
    """Identity, durable sequence and metadata for one estimator instance in one run."""

    run_id: str
    uav_id: str
    estimator_instance_id: str
    sequence: int = 0
    clock_wall: object = field(default=lambda: datetime.now(UTC))

    @property
    def producer_id(self) -> str:
        return f"{self.uav_id}/{self.estimator_instance_id}"

    @property
    def map_frame(self) -> str:
        return f"{ros_name(self.uav_id)}/{ros_name(self.estimator_instance_id)}/map"

    def basis_frame(self, session_index: int, basis: int) -> str:
        """Map frame of one coordinate basis of one session (``…/map_s<i>_b<n>``).

        For an estimator that changes its map's basis (a declared pure rebase): each basis is
        its own frame, linked to the previous one by the rebase event's exact transform.
        """

        return f"{self.map_frame}_s{int(session_index)}_b{int(basis)}"

    def session(self, map_session_id: str) -> dict:
        return {
            "uav_id": self.uav_id,
            "estimator_instance_id": self.estimator_instance_id,
            "map_session_id": map_session_id,
        }

    def _metadata(self, simulation_time_ns: int) -> dict:
        meta = {
            "schema_version": 1,
            "event_id": str(uuid.uuid4()),
            "run_id": self.run_id,
            "producer_id": self.producer_id,
            "sequence": self.sequence,
            "simulation_time_ns": int(simulation_time_ns),
            "recorded_at": self.clock_wall().isoformat(),
        }
        self.sequence += 1
        return meta

    # -- records -------------------------------------------------------------------------

    def declaration(
        self,
        now_ns: int,
        *,
        pipeline: str,
        upstream_ref: str,
        config_sha256: str,
        wrapper_sha256: str,
        historical_corrections: str,
        keyframes: str,
        loop_closure: str,
        covariance: str,
        correction_batches: str,
    ) -> dict:
        return {
            "metadata": self._metadata(now_ns),
            "uav_id": self.uav_id,
            "estimator_instance_id": self.estimator_instance_id,
            "pipeline": pipeline,
            "upstream_ref": upstream_ref,
            "config_sha256": config_sha256,
            "wrapper_sha256": wrapper_sha256,
            "clock": "simulation",
            "capabilities": {
                "historical_corrections": historical_corrections,
                "keyframes": keyframes,
                "loop_closure": loop_closure,
                "covariance": covariance,
            },
            "correction_batches": correction_batches,
        }

    def pose_sample(
        self,
        now_ns: int,
        *,
        session_id: str,
        capture_sequence: int,
        capture_time_ns: int,
        pose: Pose,
        child_frame: str,
        tracking: str,
        pose_revision: int,
        covariance: object = UNAVAILABLE,
        parent_frame: str | None = None,
    ) -> dict:
        return {
            "metadata": self._metadata(now_ns),
            "capture_pose": self.session(session_id)
            | {"capture_sequence": capture_sequence, "capture_time_ns": capture_time_ns},
            "pose": transform(parent_frame or self.map_frame, child_frame, pose),
            "tracking": tracking,
            "pose_revision": pose_revision,
            "availability_time_ns": int(now_ns),
            "covariance": covariance,
        }

    def corrected_pose(
        self,
        *,
        capture_sequence: int,
        capture_time_ns: int,
        pose: Pose,
        child_frame: str,
        anchor_sequence: int | None = None,
        reconstruction_rule: str | None = None,
        parent_frame: str | None = None,
    ) -> dict:
        reconstructed = anchor_sequence is not None
        return {
            "capture_sequence": capture_sequence,
            "capture_time_ns": capture_time_ns,
            "pose": transform(parent_frame or self.map_frame, child_frame, pose),
            "origin": "reconstructed" if reconstructed else "native",
            "anchor_sequence": anchor_sequence,
            "reconstruction_rule": reconstruction_rule,
        }

    def revision_batch(
        self,
        now_ns: int,
        *,
        session_id: str,
        revision: int,
        kind: str,
        corrected: list[dict],
        cause: str,
        predecessor_revision: int | None = None,
        culled_anchors: tuple[int, ...] = (),
        cause_detail: str | None = None,
    ) -> dict:
        return {
            "metadata": self._metadata(now_ns),
            "session": self.session(session_id),
            "batch_id": str(uuid.uuid4()),
            "revision": revision,
            "kind": kind,
            "predecessor_revision": predecessor_revision,
            "corrected": corrected,
            "culled_anchors": list(culled_anchors),
            "correction_available_time_ns": int(now_ns),
            "cause": cause,
            "cause_detail": cause_detail,
        }

    def session_event(
        self,
        now_ns: int,
        *,
        session_id: str,
        kind: str,
        tracking: str,
        native_reason: str | None = None,
        previous_session_id: str | None = None,
        rebase: dict | None = None,
    ) -> dict:
        return {
            "metadata": self._metadata(now_ns),
            "session": self.session(session_id),
            "kind": kind,
            "tracking": tracking,
            "native_reason": native_reason,
            "previous_session_id": previous_session_id,
            "rebase": rebase,
        }

    def measurement(
        self,
        now_ns: int,
        *,
        session_id: str,
        processing_ms: float,
        queue_depth: int,
        dropped_inputs: int,
        late_inputs: int,
        method: str,
        capture_to_pose_ms: float | None = None,
        correction_delay_ms: float | None = None,
        cpu_pct: float | None = None,
        rss_mb: float | None = None,
        gpu_mem_mb: float | None = None,
    ) -> dict:
        return {
            "metadata": self._metadata(now_ns),
            "session": self.session(session_id),
            "processing_ms": processing_ms,
            "capture_to_pose_ms": capture_to_pose_ms,
            "correction_delay_ms": correction_delay_ms,
            "queue_depth": queue_depth,
            "dropped_inputs": dropped_inputs,
            "late_inputs": late_inputs,
            "cpu_pct": cpu_pct,
            "rss_mb": rss_mb,
            "gpu_mem_mb": gpu_mem_mb,
            "method": method,
        }


def envelope(record_type: str, record: dict) -> dict:
    """The run-log line and ROS message fields for one record."""

    if record_type not in RECORD_TYPES:
        raise ValueError(f"unknown record type {record_type!r}")
    session = record.get("session") or record.get("capture_pose") or {}
    uav = record.get("uav_id") or session.get("uav_id")
    instance = record.get("estimator_instance_id") or session.get("estimator_instance_id")
    return {
        "schema": SCHEMA,
        "record_type": record_type,
        "sequence": record["metadata"]["sequence"],
        "uav_id": uav,
        "estimator_instance_id": instance,
        "map_session_id": session.get("map_session_id", ""),
        "simulation_time_ns": record["metadata"]["simulation_time_ns"],
        "record": record,
    }
