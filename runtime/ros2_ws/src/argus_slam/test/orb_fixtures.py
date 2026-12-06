"""Synthetic ORB-SLAM3 native stream lines (the ARGUS node's export format) for controlled tests.

They mimic the line types and fields the ORB-SLAM3 node writes and publishes; they verify the
adapter's deterministic mapping only. Real ORB-SLAM3 behaviour is in the M2-SLM01 evidence.
"""

from __future__ import annotations

import itertools
import math

from argus_slam.common import records as rec
from argus_slam.common.geometry import Pose, q_from_yaw
from argus_slam.orbslam3.normalizer import OrbNormalizer

RUN_ID = "2b0c8c2e-6b55-4c2b-9d3e-0d5f9a3b8c11"
S0 = "00000000-0000-4000-8000-000000000000"
S1 = "00000000-0000-4000-8000-000000000001"
T0 = 21_000_000_000
FRAME_NS = 50_000_000


def make(**kw) -> OrbNormalizer:
    return OrbNormalizer(
        rec.RecordFactory(RUN_ID, "uav-1", "orbslam3-a"),
        child_frame="uav_1/left_camera_optical",
        upstream_ref="test",
        config_sha256="sha256:" + "a" * 64,
        wrapper_sha256="sha256:" + "b" * 64,
        **kw,
    )


def p7(pose: Pose) -> list[float]:
    return [*pose.t, *pose.q]


class Stream:
    """Builds native lines with a running publication counter ``n``."""

    def __init__(self) -> None:
        self.n = itertools.count()
        self.ledger = itertools.count(1)

    def line(self, **fields) -> dict:
        return {"n": next(self.n), **fields}

    def native(self, kind: str, map_id: int = 0, **extra) -> dict:
        return self.line(
            type="native_event",
            seq=next(self.ledger),
            kind=kind,
            map_id=map_id,
            other_map_id=extra.pop("other_map_id", -1),
            kf_id=extra.pop("kf_id", -1),
            parent_kf_id=-1,
            steady_ns=extra.pop("steady_ns", 1_000_000_000),
            **extra,
        )

    def session(self, kind: str, sid: str, index: int, trigger: int, sim: int = 0, **extra):
        return self.line(
            type="session_event",
            kind=kind,
            session=sid,
            session_index=index,
            native_map_id=extra.pop("native_map_id", 0),
            trigger_seq=trigger,
            wall_ns=0,
            avail_sim_ns=sim,
            **extra,
        )

    def status(self, seq: int, sid: str, frm: str, to: str) -> dict:
        return self.line(
            type="status",
            seq=seq,
            stamp_ns=T0 + seq * FRAME_NS,
            session=sid,
            wall_ns=0,
            **{
                "from": frm,
                "to": to,
            },
        )

    def pose(
        self,
        seq: int,
        sid: str,
        index: int,
        pose: Pose | None,
        state: str = "OK",
        basis: int = 0,
        latency_ns: int = 20_000_000,
    ) -> dict:
        t = T0 + seq * FRAME_NS
        d = dict(
            type="pose",
            seq=seq,
            stamp_ns=t,
            frame_id=seq,
            state=state,
            has_pose=pose is not None,
            session=sid,
            session_index=index,
            basis=basis,
            event_seq=0,
            pose_revision=0,
            avail_wall_ns=0,
            avail_steady_ns=0,
            avail_sim_ns=t + latency_ns,
            track_ms=8.0,
            features=300,
            tracked_points=170,
            imu_n=10,
            imu_wait_ms=0.0,
            pending_pairs=0,
        )
        if pose is not None:
            d |= {"ref_kf": 0, "ref_kf_frame": 0, "T_map_cam": p7(pose)}
        return self.line(**d)

    def batch(
        self,
        sid: str,
        index: int,
        revision: int,
        captures: list,
        avail_ns: int,
        causes: list,
        basis: int = 0,
        unresolved: list | None = None,
    ) -> dict:
        """``captures``: (seq, pose, anchor_seq, chain)."""

        return self.line(
            type="batch",
            session=sid,
            session_index=index,
            revision=revision,
            cut_seq=max((c[0] for c in causes), default=0),
            basis=basis,
            native_map_id=0,
            final=False,
            post_shutdown=False,
            avail_wall_ns=0,
            avail_steady_ns=2_000_000_000,
            avail_sim_ns=avail_ns,
            snapshot={
                "locked": True,
                "lock_wait_ms": 0.1,
                "read_ms": 1.0,
                "pose_writes_before": 0,
                "pose_writes_after": 0,
            },
            cause_events=causes,
            anchors=[],
            captures=[
                [seq, T0 + seq * FRAME_NS, 0, anchor, chain, *p7(pose)]
                for seq, pose, anchor, chain in captures
            ],
            culled=[],
            unresolved=unresolved or [],
        )


def walk(i: int, dx: float = 0.0, yaw: float = 0.0) -> Pose:
    """Camera pose of capture ``i`` on a straight line (optical frame orientation ignored)."""

    return Pose.of((0.5 * i + dx, 0.0, 5.0), q_from_yaw(yaw))


def rotation_rowmajor(yaw: float) -> list[float]:
    c, s = math.cos(yaw), math.sin(yaw)
    return [c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0]
