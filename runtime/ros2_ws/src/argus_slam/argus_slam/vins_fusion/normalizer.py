"""Translate VINS-Fusion stereo-inertial + loop_fusion outputs into the common SLAM records.

Inputs (all native, from the pinned port with the ARGUS export patches):

- ``/vins_estimator/odometry``: the VIO pose of each estimated frame, ``T_vio_imu``;
- ``/vins_estimator/argus_status``: per-frame solver state, tracked features and timing;
- ``/odometry_rect`` (loop_fusion, root namespace): the same frame's pose with the current
  loop correction, the best pose loop_fusion offers online;
- ``/argus_history`` (loop_fusion): keyframes, loop detections, sequence starts/merges and a
  complete keyframe snapshot after every pose-graph optimization.

Mapping (adapter-derived where VINS has no native equivalent, and declared as such):

- One loop_fusion *sequence* is one map session. A new sequence (loop_fusion's own image
  discontinuity rule) is a ``reset``: its positions stay unresolved until loop_fusion merges
  it into an earlier sequence (``merge``), which is native relocalization.
- Tracking state: ``initializing`` until the solver is non-linear; then ``lost`` below
  ``lost_below`` tracked features (VINS's own "little feature" threshold is 2), ``degraded``
  below ``degraded_below``, else ``tracking``. Lost frames give no pose samples.
- A keyframe added by loop_fusion is an *incremental* revision: its pose was refined by the
  sliding window after the frame's online sample. A pose-graph optimization is a *complete*
  revision of its session: every keyframe natively, every other estimated capture
  reconstructed with ``anchor_relative_odometry/v1`` from the raw VIO relative motion.
- Covariance is ``unavailable``: VINS leaves the odometry covariance fields unpopulated.
- VINS-Fusion's own failure detection is disabled upstream (``failureDetection`` returns
  false first), so the estimator itself never resets; that is reported, not patched.

Captures are keyed by stamp rounded to the microsecond (VINS carries time as double seconds
and truncates when it writes ROS stamps). Capture sequences are assigned per session in order
of first appearance and never reused.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from argus_slam.common import records as rec
from argus_slam.common.geometry import Pose
from argus_slam.common.reconstruct import RULE, Anchor, Capture, choose_anchor, reconstruct_one

PIPELINE_LOOP = "vins-fusion stereo-inertial + loop_fusion"
PIPELINE_ODOMETRY = "vins-fusion stereo-inertial (odometry only)"
LOST_BELOW = 2
DEGRADED_BELOW = 15
MEASUREMENT_PERIOD_NS = 1_000_000_000
STALE_FRAME_NS = 1_000_000_000
MEASUREMENT_METHOD_ID = "argus_slam.vins_fusion measurements v1 (see MEASUREMENT_METHOD)"
MEASUREMENT_METHOD = """\
processing_ms: VINS processImage wall time from the status topic, mean per simulated second
(feature tracking excluded). capture_to_pose_ms and correction_delay_ms: simulation clock at
adapter receipt minus the capture stamp (of the frame, or of the loop's current keyframe).
dropped_inputs: cumulative stereo-sync drops plus received frames never estimated (upstream's
multiple_thread mode estimates every second frame). late_inputs: frames whose outputs never all
arrived. cpu_pct/rss_mb: /proc of the VINS and loop_fusion processes."""

Out = list[tuple[str, dict]]


def stamp_key(t_ns: int) -> int:
    """Nanoseconds rounded to the microsecond."""

    return (int(t_ns) + 500) // 1000 * 1000


@dataclass
class _Frame:
    status: dict | None = None
    vio: Pose | None = None
    rect: Pose | None = None
    covariance_populated: bool = False


@dataclass
class _Session:
    id: str
    loop_sequence: int
    revision: int = 0
    next_capture: int = 0
    by_time: dict[int, int] = field(default_factory=dict)  # stamp → capture sequence
    odom: dict[int, Pose] = field(default_factory=dict)  # capture sequence → raw VIO pose
    lost: set[int] = field(default_factory=set)
    keyframes: dict[int, dict] = field(default_factory=dict)  # native index → snapshot entry

    def capture(self, t_ns: int) -> int:
        if t_ns not in self.by_time:
            self.by_time[t_ns] = self.next_capture
            self.next_capture += 1
        return self.by_time[t_ns]


def _kf_pose(kf: dict, prefix: str = "") -> Pose:
    return Pose.of(kf[prefix + "p"], kf[prefix + "q"])


class VinsNormalizer:
    def __init__(
        self,
        factory: rec.RecordFactory,
        *,
        loop_fusion: bool,
        child_frame: str,
        upstream_ref: str,
        config_sha256: str,
        wrapper_sha256: str,
        lost_below: int = LOST_BELOW,
        degraded_below: int = DEGRADED_BELOW,
        process_sampler: Callable[[], tuple[float, float] | None] | None = None,
        new_session_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.f = factory
        self.loop = loop_fusion
        self.child = child_frame
        self.upstream_ref = upstream_ref
        self.config_sha256 = config_sha256
        self.wrapper_sha256 = wrapper_sha256
        self.lost_below = lost_below
        self.degraded_below = degraded_below
        self.sampler = process_sampler
        self._new_id = new_session_id
        self.frames: dict[int, _Frame] = {}
        self.sessions: dict[int, _Session] = {}
        self.current: _Session | None = None
        self.loop_sequence = 1
        self.tracking: str | None = None
        self.stats = {
            "frames_estimated": 0,
            "frames_initializing": 0,
            "frames_lost": 0,
            "frames_incomplete": 0,
            "covariance_populated": 0,
            "keyframes": 0,
            "optimizations": 0,
            "loops_detected": 0,
            "new_sequences": 0,
            "merges": 0,
        }
        self._window: dict = {"process_ms": [], "capture_to_pose_ms": [], "correction_ms": []}
        self._last_measure_ns: int | None = None
        self._last_status: dict | None = None
        self.declared = False

    # -- identity ------------------------------------------------------------------------

    def declaration(self, now_ns: int) -> Out:
        loop = self.loop
        self.declared = True
        return [
            (
                rec.ESTIMATOR_DECLARATION,
                self.f.declaration(
                    now_ns,
                    pipeline=PIPELINE_LOOP if loop else PIPELINE_ODOMETRY,
                    upstream_ref=self.upstream_ref,
                    config_sha256=self.config_sha256,
                    wrapper_sha256=self.wrapper_sha256,
                    historical_corrections="native" if loop else "unavailable",
                    keyframes="native",
                    loop_closure="native" if loop else "unavailable",
                    covariance="unavailable",
                    correction_batches="both" if loop else "none",
                ),
            )
        ]

    def _session_for(self, loop_sequence: int) -> _Session:
        if loop_sequence not in self.sessions:
            self.sessions[loop_sequence] = _Session(self._new_id(), loop_sequence)
        return self.sessions[loop_sequence]

    def _state(self, status: dict) -> tuple[str, str]:
        n = int(status["track_num"])
        reason = f"solver={status['solver']} tracked_features={n}"
        if status["solver"] != "non_linear":
            return "initializing", reason
        if n < self.lost_below:
            return "lost", reason
        if n < self.degraded_below:
            return "degraded", reason
        return "tracking", reason

    # -- native inputs -------------------------------------------------------------------

    def on_status(self, status: dict, now_ns: int) -> Out:
        self._last_status = status
        self._frame(status["t_ns"]).status = status
        return self._drain(now_ns)

    def on_vio(self, t_ns: int, pose: Pose, covariance: list[float], now_ns: int) -> Out:
        frame = self._frame(t_ns)
        frame.vio = pose
        frame.covariance_populated = any(c != 0 for c in covariance)
        return self._drain(now_ns)

    def on_rect(self, t_ns: int, pose: Pose, now_ns: int) -> Out:
        self._frame(t_ns).rect = pose
        return self._drain(now_ns)

    def _frame(self, t_ns: int) -> _Frame:
        return self.frames.setdefault(stamp_key(t_ns), _Frame())

    def _complete(self, fr: _Frame) -> bool:
        if fr.status is None:
            return False
        if fr.status["solver"] != "non_linear":
            return True
        return fr.vio is not None and (fr.rect is not None or not self.loop)

    def _drain(self, now_ns: int) -> Out:
        out: Out = []
        for t in sorted(self.frames):
            fr = self.frames[t]
            if t > now_ns:  # the clock has not caught up yet; keep it for a later call
                break
            if self._complete(fr):
                del self.frames[t]
                out += self._process(t, fr, now_ns)
            elif now_ns - t > STALE_FRAME_NS:
                del self.frames[t]
                self.stats["frames_incomplete"] += 1
            else:
                break
        out += self._maybe_measure(now_ns)
        return out

    def _ensure_session(self, now_ns: int, tracking: str, reason: str) -> Out:
        if self.current is not None:
            return []
        self.current = self._session_for(self.loop_sequence)
        self.tracking = tracking
        return [
            (
                rec.SESSION_EVENT,
                self.f.session_event(
                    now_ns,
                    session_id=self.current.id,
                    kind="status",
                    tracking=tracking,
                    native_reason=f"session start: {reason}",
                ),
            )
        ]

    def _process(self, t_ns: int, fr: _Frame, now_ns: int) -> Out:
        tracking, reason = self._state(fr.status)
        out = self._ensure_session(now_ns, tracking, reason)
        s = self.current
        if tracking != self.tracking:
            self.tracking = tracking
            out.append(
                (
                    rec.SESSION_EVENT,
                    self.f.session_event(
                        now_ns,
                        session_id=s.id,
                        kind="status",
                        tracking=tracking,
                        native_reason=reason,
                    ),
                )
            )
        self._window["process_ms"].append(float(fr.status["process_ms"]))
        if fr.vio is None:
            self.stats["frames_initializing"] += 1
            return out
        seq = s.capture(t_ns)
        s.odom[seq] = fr.vio
        if fr.covariance_populated:
            self.stats["covariance_populated"] += 1
        if tracking == "lost":
            s.lost.add(seq)
            self.stats["frames_lost"] += 1
            return out
        self.stats["frames_estimated"] += 1
        self._window["capture_to_pose_ms"].append((now_ns - t_ns) / 1e6)
        out.append(
            (
                rec.POSE_SAMPLE,
                self.f.pose_sample(
                    now_ns,
                    session_id=s.id,
                    capture_sequence=seq,
                    capture_time_ns=t_ns,
                    pose=fr.rect if self.loop else fr.vio,
                    child_frame=self.child,
                    tracking=tracking,
                    pose_revision=s.revision,
                ),
            )
        )
        return out

    def on_history(self, event: dict, now_ns: int) -> Out:
        kind = event["event"]
        out: Out = []
        if kind == "keyframe":
            out += self._keyframe(event["keyframe"], now_ns)
        elif kind == "optimized":
            out += self._optimized(event, now_ns)
        elif kind == "loop_detected":
            self.stats["loops_detected"] += 1  # diagnostic: the revision batch carries geometry
        elif kind == "new_sequence":
            out += self._new_sequence(event, now_ns)
        elif kind == "sequence_merged":
            out += self._merged(event, now_ns)
        return out + self._maybe_measure(now_ns)

    def _keyframe(self, kf: dict, now_ns: int) -> Out:
        s = self._session_for(kf["sequence"])
        t = stamp_key(kf["t_ns"])
        seq = s.capture(t)
        s.keyframes[kf["index"]] = kf | {"t_ns": t, "capture_sequence": seq}
        self.stats["keyframes"] += 1
        if t > now_ns:
            return []
        s.revision += 1
        corrected = [
            self.f.corrected_pose(
                capture_sequence=seq, capture_time_ns=t, pose=_kf_pose(kf), child_frame=self.child
            )
        ]
        return [
            (
                rec.POSE_REVISION_BATCH,
                self.f.revision_batch(
                    now_ns,
                    session_id=s.id,
                    revision=s.revision,
                    kind="incremental",
                    predecessor_revision=s.revision - 1,
                    corrected=corrected,
                    cause="other",
                    cause_detail=(
                        f"keyframe {kf['index']} finalized by the VIO sliding window "
                        f"(loop_fusion sequence {kf['sequence']})"
                    ),
                ),
            )
        ]

    def _optimized(self, event: dict, now_ns: int) -> Out:
        self.stats["optimizations"] += 1
        by_session: dict[int, list[dict]] = {}
        for kf in event["keyframes"]:
            by_session.setdefault(kf["sequence"], []).append(kf)
        out: Out = []
        for loop_seq, kfs in sorted(by_session.items()):
            s = self._session_for(loop_seq)
            for kf in kfs:
                t = stamp_key(kf["t_ns"])
                s.keyframes[kf["index"]] = kf | {"t_ns": t, "capture_sequence": s.capture(t)}
            out += self._complete_batch(s, event, now_ns)
        cur_t = stamp_key(event.get("cur_t_ns", now_ns))
        self._window["correction_ms"].append((now_ns - cur_t) / 1e6)
        return out

    def _complete_batch(self, s: _Session, event: dict, now_ns: int) -> Out:
        corrected, anchors, native_seqs = [], [], set()
        for kf in sorted(s.keyframes.values(), key=lambda k: k["t_ns"]):
            if kf["t_ns"] > now_ns:
                continue
            seq, pose = kf["capture_sequence"], _kf_pose(kf)
            native_seqs.add(seq)
            corrected.append(
                self.f.corrected_pose(
                    capture_sequence=seq,
                    capture_time_ns=kf["t_ns"],
                    pose=pose,
                    child_frame=self.child,
                )
            )
            if seq in s.odom and seq not in s.lost:
                anchors.append(Anchor(seq, kf["t_ns"], pose, s.odom[seq]))
        if not corrected:
            return []
        for t, seq in sorted(s.by_time.items()):
            if seq in native_seqs or seq in s.lost or seq not in s.odom or t > now_ns:
                continue
            a = choose_anchor(anchors, t)
            if a is None:
                continue
            corrected.append(
                self.f.corrected_pose(
                    capture_sequence=seq,
                    capture_time_ns=t,
                    pose=reconstruct_one(a, Capture(seq, t, s.odom[seq])),
                    child_frame=self.child,
                    anchor_sequence=a.sequence,
                    reconstruction_rule=RULE,
                )
            )
        s.revision += 1
        detail = (
            f"loop_fusion 4-DoF pose graph revision {event.get('revision')} after the loop at "
            f"keyframe {event.get('cur_index')} (first looped keyframe "
            f"{event.get('first_looped_index')})"
        )
        return [
            (
                rec.POSE_REVISION_BATCH,
                self.f.revision_batch(
                    now_ns,
                    session_id=s.id,
                    revision=s.revision,
                    kind="complete",
                    corrected=corrected,
                    cause="loop_closure",
                    cause_detail=detail,
                ),
            )
        ]

    def _new_sequence(self, event: dict, now_ns: int) -> Out:
        self.stats["new_sequences"] += 1
        previous = self.current
        self.loop_sequence = int(event["sequence"])
        self.current = self._session_for(self.loop_sequence)
        if previous is None or previous is self.current:
            return []
        return [
            (
                rec.SESSION_EVENT,
                self.f.session_event(
                    now_ns,
                    session_id=self.current.id,
                    kind="reset",
                    tracking=self.tracking or "initializing",
                    previous_session_id=previous.id,
                    native_reason=(
                        f"loop_fusion new sequence {self.loop_sequence}: "
                        f"{event.get('reason', 'unknown')}"
                    ),
                ),
            )
        ]

    def _merged(self, event: dict, now_ns: int) -> Out:
        self.stats["merges"] += 1
        joined = self._session_for(int(event["into"]))
        s = self._session_for(int(event["sequence"]))
        return [
            (
                rec.SESSION_EVENT,
                self.f.session_event(
                    now_ns,
                    session_id=s.id,
                    kind="merge",
                    tracking=self.tracking or "tracking",
                    previous_session_id=joined.id,
                    native_reason=(
                        f"loop_fusion loop {event.get('cur_index')}->{event.get('old_index')} "
                        f"merged sequence {event['sequence']} into {event['into']}"
                    ),
                ),
            )
        ]

    # -- measurements --------------------------------------------------------------------

    def _maybe_measure(self, now_ns: int) -> Out:
        if self.current is None or self._last_status is None:
            return []
        if self._last_measure_ns is None:
            self._last_measure_ns = now_ns
            return []
        if now_ns - self._last_measure_ns < MEASUREMENT_PERIOD_NS:
            return []
        self._last_measure_ns = now_ns
        w, st = self._window, self._last_status
        self._window = {"process_ms": [], "capture_to_pose_ms": [], "correction_ms": []}

        def mean(v: list[float]) -> float | None:
            return sum(v) / len(v) if v else None

        sample = self.sampler() if self.sampler else None
        estimated = sum(len(s.odom) for s in self.sessions.values())
        never_estimated = max(
            0, int(st["images_in"]) - estimated - self.stats["frames_initializing"]
        )
        return [
            (
                rec.ESTIMATOR_MEASUREMENT,
                self.f.measurement(
                    now_ns,
                    session_id=self.current.id,
                    processing_ms=mean(w["process_ms"]) or 0.0,
                    capture_to_pose_ms=mean(w["capture_to_pose_ms"]),
                    correction_delay_ms=mean(w["correction_ms"]),
                    queue_depth=int(st["queued"]),
                    dropped_inputs=int(st["sync_dropped"]) + never_estimated,
                    late_inputs=self.stats["frames_incomplete"],
                    cpu_pct=sample[0] if sample else None,
                    rss_mb=sample[1] if sample else None,
                    method=MEASUREMENT_METHOD_ID,
                ),
            )
        ]
