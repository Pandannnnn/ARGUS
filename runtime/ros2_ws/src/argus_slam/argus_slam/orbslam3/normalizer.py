"""Translate ORB-SLAM3's native history export into the common SLAM records (M2-SLM01, #91).

Input: the ordered native stream of the ARGUS ORB-SLAM3 node
(``experiments/slam/orbslam3/ros2_ws/src/argus_orbslam3_probe``, M3-ORB01 #90), one JSON line
per message, each with a publication counter ``n``. Pose lines come before any history batch
that contains their capture, and a rebase before any pose in the new basis.

Mapping (native where ORB-SLAM3 has it; adapter-derived where not, declared as such):

- **Sessions.** One native map is one ARGUS map session (the node's UUID). A cleared map
  (``ResetActiveMap`` keeps the native map ID), a new map or a map change starts a new session:
  a ``reset`` event linked to the previous one. Its positions stay unresolved until ORB-SLAM3
  merges it into an earlier map (``merge``). ``System::Reset()`` is never used: it crashes in
  stereo-inertial mode (M3-ORB01).
- **Bases.** ORB-SLAM3 rotates a whole map at its inertial initialization stages
  (``Map::ApplyScaledRotation``, scale 1 in stereo). Each basis is its own map frame
  (``RecordFactory.basis_frame``), and each rotation is a ``rebase`` event carrying the exact
  transform (new frame in the old one). A non-rigid one (scale not 1) is not a rebase: it is
  counted and the next batch is complete.
- **Tracking.** ``OK``/``OK_KLT`` → tracking, ``RECENTLY_LOST`` (IMU-only prediction) →
  degraded, ``LOST`` → lost, ``NOT_INITIALIZED``/``NO_IMAGES_YET`` → initializing. A pose
  sample is the camera pose ORB-SLAM3 returned for that frame, when it stored one.
- **Input gaps (#151).** The node reports ``LOST`` with its reason while its camera/IMU input
  is missing, and withholds frames ORB-SLAM3 cannot integrate (dropped captures). A gap of
  the IMU longer than 0.5 s starts a new map session through ORB-SLAM3 (a ``reset`` here);
  the node's ``input_gap`` lines are counted in the stats.
- **History.** Every native batch is a complete, coherent history of the session read under
  ORB-SLAM3's map lock. A keyframe's own capture is a ``native`` corrected pose; every other
  capture is ``reconstructed`` by ORB-SLAM3's own rule (:data:`RULE`): its reference keyframe's
  corrected pose and the relative transform stored at tracking time, through the frozen
  parent transforms of culled keyframes (retained ancestry), anchored on the surviving keyframe.
  A batch whose causes include an inertial initialization stage, global/inertial BA, a loop
  correction or a map merge is emitted ``complete``; a local-BA or culling batch is
  ``incremental`` and lists only captures that moved more than ``change_m``/``change_deg``
  since the pose this adapter last emitted for them (compared across rebases exactly), so the
  memory never differs from the native history by more than that. A capture that loses its
  anchor makes the batch complete, so the capture becomes unresolved.
- **Covariance** is ``unavailable``: ORB-SLAM3 exposes none.

Times: ``availability_time_ns`` is the newest input stamp the node had received when it wrote
the line (simulation time). Wall and steady times stay in the native lines.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from argus_slam.common import records as rec
from argus_slam.common.geometry import Pose, pose_error

PIPELINE = "orb-slam3 stereo-inertial"
CAPABILITIES = {
    "historical_corrections": "native",
    "keyframes": "native",
    "loop_closure": "native",
    "covariance": "unavailable",
}
"""What the declaration states; the runtime identity (#97) reports the same."""
CORRECTION_BATCHES = "both"
RULE = "orbslam3_reference_keyframe/v1"
CHANGE_M = 0.001
CHANGE_DEG = 0.05
SCALE_TOLERANCE = 1e-4
MEASUREMENT_PERIOD_NS = 1_000_000_000
MEASUREMENT_METHOD_ID = "argus_slam.orbslam3 measurements v1 (see MEASUREMENT_METHOD)"
MEASUREMENT_METHOD = """\
processing_ms: ORB-SLAM3 TrackStereo wall time per stereo pair, mean per simulated second.
capture_to_pose_ms: node availability (newest input stamp when the pose was written) minus the
capture stamp. correction_delay_ms: wall time from the earliest native ledger event of a batch
to the batch read (steady clock). queue_depth: complete stereo pairs waiting at the last pair.
dropped_inputs: cumulative pairs dropped by the node's bounded queue (each reported as a dropped
capture). late_inputs: cumulative pairs whose IMU had not caught up within 200 ms. cpu_pct and
rss_mb: the node's own /proc sample (the last one in the period)."""

STATE_TO_TRACKING = {
    "OK": "tracking",
    "OK_KLT": "tracking",
    "RECENTLY_LOST": "degraded",
    "LOST": "lost",
    "NOT_INITIALIZED": "initializing",
    "NO_IMAGES_YET": "initializing",
    "SYSTEM_NOT_READY": "unavailable",
}
LOOP_KINDS = {"loop_sim3_correction", "loop_closed", "essential_graph", "essential_graph_4dof"}
MERGE_KINDS = {
    "map_merge",
    "map_merge_inertial",
    "merge_local_ba",
    "merge_inertial_ba",
    "merge_essential_graph",
}
GLOBAL_KINDS = {
    "imu_init",
    "inertial_ba1",
    "inertial_ba2",
    "inertial_refinement",
    "global_ba",
    "full_inertial_ba_applied",
}
COMPLETE_KINDS = LOOP_KINDS | MERGE_KINDS | GLOBAL_KINDS

Out = list[tuple[str, dict]]


def pose7(values) -> Pose:
    """``[tx, ty, tz, qx, qy, qz, qw]`` → Pose."""

    return Pose.of(values[0:3], values[3:7])


def rebase_transform(event: dict) -> tuple[Pose, float]:
    """``T_old_new`` of a native ``scaled_rotation`` (``T_new_old``, row-major) and its scale."""

    r = event["rotation"]
    t = event["translation"]
    trace = r[0] + r[4] + r[8]
    # Rotation matrix → quaternion (x, y, z, w), numerically safe branch.
    if trace > 0:
        s = 2.0 * math.sqrt(trace + 1.0)
        q = ((r[7] - r[5]) / s, (r[2] - r[6]) / s, (r[3] - r[1]) / s, 0.25 * s)
    elif r[0] > r[4] and r[0] > r[8]:
        s = 2.0 * math.sqrt(1.0 + r[0] - r[4] - r[8])
        q = (0.25 * s, (r[1] + r[3]) / s, (r[2] + r[6]) / s, (r[7] - r[5]) / s)
    elif r[4] > r[8]:
        s = 2.0 * math.sqrt(1.0 + r[4] - r[0] - r[8])
        q = ((r[1] + r[3]) / s, 0.25 * s, (r[5] + r[7]) / s, (r[2] - r[6]) / s)
    else:
        s = 2.0 * math.sqrt(1.0 + r[8] - r[0] - r[4])
        q = ((r[2] + r[6]) / s, (r[5] + r[7]) / s, 0.25 * s, (r[3] - r[1]) / s)
    new_from_old = Pose.of(t, q)
    return new_from_old.inverse(), float(event.get("scale", 1.0))


def classify(kinds: set[str]) -> str:
    if kinds & LOOP_KINDS:
        return "loop_closure"
    if kinds & MERGE_KINDS:
        return "map_merge"
    if kinds & GLOBAL_KINDS:
        return "global_optimization"
    return "other"


@dataclass
class _Session:
    id: str
    index: int
    native_map_id: int
    revision: int = 0
    # basis → (previous basis, T_prev_this) for exact rebases; None marks a non-rigid change
    links: dict[int, tuple[int, Pose] | None] = field(default_factory=dict)
    state: dict[int, tuple[int, Pose]] = field(default_factory=dict)  # seq → (basis, pose)
    force_complete: bool = False
    initialized_ns: int | None = None


class OrbNormalizer:
    def __init__(
        self,
        factory: rec.RecordFactory,
        *,
        child_frame: str,
        upstream_ref: str,
        config_sha256: str,
        wrapper_sha256: str,
        change_m: float = CHANGE_M,
        change_deg: float = CHANGE_DEG,
        on_initialized: Callable[[int, str], None] | None = None,
    ) -> None:
        self.f = factory
        self.child = child_frame
        self.upstream_ref = upstream_ref
        self.config_sha256 = config_sha256
        self.wrapper_sha256 = wrapper_sha256
        self.change_m = change_m
        self.change_rad = math.radians(change_deg)
        self.on_initialized = on_initialized
        self.sessions: dict[str, _Session] = {}
        self.current: _Session | None = None
        self.tracking: str | None = None
        self.native: dict[int, dict] = {}  # ledger seq → native event (pruned when used)
        self.declared = False
        self.ended = False  # the node's own end line arrived
        self.now_ns = 0
        self._next_n: int | None = None
        self._resources: dict = {}
        self._window: dict[str, list[float]] = self._empty_window()
        self._last_measure_ns: int | None = None
        self._pending_pairs = 0
        self.stats = {
            "lines": 0,
            "native_gaps": 0,
            "frames_received": 0,
            "frames_dropped": 0,
            "frames_with_pose": 0,
            "pose_samples": 0,
            "frames_without_pose": 0,
            "availability_before_capture": 0,
            "native_batches": 0,
            "batches_complete": 0,
            "batches_incremental": 0,
            "batches_unchanged": 0,
            "batches_without_poses": 0,
            "anchor_unknown": 0,
            "unresolved_anchor_lost": 0,
            "rebases": 0,
            "non_rigid_rebases": 0,
            "resets": 0,
            "merges": 0,
            "loop_events": 0,
            "input_gaps": {},
            "native_kinds": {},
        }

    @staticmethod
    def _empty_window() -> dict[str, list[float]]:
        return {"track_ms": [], "capture_to_pose_ms": [], "correction_ms": []}

    # -- identity --------------------------------------------------------------------------

    def declaration(self, now_ns: int) -> Out:
        self.declared = True
        return [
            (
                rec.ESTIMATOR_DECLARATION,
                self.f.declaration(
                    now_ns,
                    pipeline=PIPELINE,
                    upstream_ref=self.upstream_ref,
                    config_sha256=self.config_sha256,
                    wrapper_sha256=self.wrapper_sha256,
                    **CAPABILITIES,
                    correction_batches=CORRECTION_BATCHES,
                ),
            )
        ]

    def frame(self, s: _Session, basis: int) -> str:
        return self.f.basis_frame(s.index, basis)

    # -- the native stream -----------------------------------------------------------------

    def on_line(self, line: dict) -> Out:
        self.stats["lines"] += 1
        n = line.get("n")
        if n is not None:
            if self._next_n is not None and n != self._next_n:
                self.stats["native_gaps"] += abs(n - self._next_n)
            self._next_n = n + 1
        for key in ("avail_sim_ns", "stamp_ns"):
            if isinstance(line.get(key), int) and line[key] > self.now_ns:
                self.now_ns = line[key]
        out: Out = [] if self.declared else self.declaration(self.now_ns)
        kind = line.get("type")
        handler = {
            "native_event": self._native_event,
            "session_event": self._session_event,
            "status": self._status,
            "pose": self._pose,
            "batch": self._batch,
            "resources": self._resource,
            "probe_end": self._end,
            "input_gap": self._input_gap,
        }.get(kind)
        if handler is not None:
            out += handler(line)
        return out + self._maybe_measure()

    def _native_event(self, ev: dict) -> Out:
        kinds = self.stats["native_kinds"]
        kinds[ev["kind"]] = kinds.get(ev["kind"], 0) + 1
        if ev["kind"] in LOOP_KINDS:
            self.stats["loop_events"] += 1
        if ev["kind"] != "kf_culled":  # culling is frequent and needs no lookup
            self.native[ev["seq"]] = ev
        return []

    def _session_event(self, ev: dict) -> Out:
        kind = ev["kind"]
        if kind in ("start", "reset", "new_map", "map_changed"):
            return self._new_session(ev)
        s = self.sessions.get(ev["session"])
        if s is None:
            return []
        if kind == "rebase":
            return self._rebase(s, ev)
        if kind == "merge":
            self.stats["merges"] += 1
            other = ev.get("previous")
            if other and other != s.id:
                return [
                    (
                        rec.SESSION_EVENT,
                        self.f.session_event(
                            self.now_ns,
                            session_id=s.id,
                            kind="merge",
                            tracking=self.tracking or "tracking",
                            previous_session_id=other,
                            native_reason=(
                                f"ORB-SLAM3 map merge: native map {ev.get('other_map_id')} "
                                f"into this session's map (ledger {ev.get('trigger_seq')})"
                            ),
                        ),
                    )
                ]
            return [self._status_record(s, f"ORB-SLAM3 merge with an unknown map: {ev}")]
        return []

    def _new_session(self, ev: dict) -> Out:
        previous = self.current
        s = _Session(ev["session"], int(ev["session_index"]), int(ev["native_map_id"]))
        self.sessions[s.id] = s
        self.current = s
        native = self.native.get(ev.get("trigger_seq"), {}).get("kind", ev["kind"])
        if previous is None:
            self.tracking = self.tracking or "initializing"
            return [self._status_record(s, f"session start: native map {s.native_map_id}")]
        self.stats["resets"] += 1
        tracking = self.tracking if self.tracking in ("lost", "initializing") else "initializing"
        return [
            (
                rec.SESSION_EVENT,
                self.f.session_event(
                    self.now_ns,
                    session_id=s.id,
                    kind="reset",
                    tracking=tracking,
                    previous_session_id=previous.id,
                    native_reason=(
                        f"ORB-SLAM3 {ev['kind']} (native {native}, map {s.native_map_id}); "
                        "unresolved until ORB-SLAM3 merges it into an earlier map"
                    ),
                ),
            )
        ]

    def _status_record(self, s: _Session, reason: str) -> tuple[str, dict]:
        return (
            rec.SESSION_EVENT,
            self.f.session_event(
                self.now_ns,
                session_id=s.id,
                kind="status",
                tracking=self.tracking or "initializing",
                native_reason=reason[:200],
            ),
        )

    def _rebase(self, s: _Session, ev: dict) -> Out:
        native = self.native.get(ev["trigger_seq"])
        to_basis, from_basis = int(ev["basis_to"]), int(ev["basis_from"])
        if native is None or "rotation" not in native:
            s.links[to_basis] = None
            s.force_complete = True
            self.stats["non_rigid_rebases"] += 1
            return [self._status_record(s, f"basis {to_basis}: rotation not exported")]
        old_from_new, scale = rebase_transform(native)
        if abs(scale - 1.0) > SCALE_TOLERANCE:
            s.links[to_basis] = None
            s.force_complete = True
            self.stats["non_rigid_rebases"] += 1
            return [
                self._status_record(
                    s, f"ORB-SLAM3 scaled rotation with scale {scale:.6f}: not a pure rebase"
                )
            ]
        s.links[to_basis] = (from_basis, old_from_new)
        self.stats["rebases"] += 1
        if from_basis == 0 and s.initialized_ns is None:
            s.initialized_ns = self.now_ns  # gravity alignment of the inertial initialization
        return [
            (
                rec.SESSION_EVENT,
                self.f.session_event(
                    self.now_ns,
                    session_id=s.id,
                    kind="rebase",
                    tracking=self.tracking or "tracking",
                    native_reason=(
                        f"ORB-SLAM3 Map::ApplyScaledRotation (ledger {native['seq']}), "
                        f"basis {from_basis} -> {to_basis}: frames only, no geometry change"
                    ),
                    rebase=rec.transform(
                        self.frame(s, from_basis), self.frame(s, to_basis), old_from_new
                    ),
                ),
            )
        ]

    def _status(self, ev: dict) -> Out:
        tracking = STATE_TO_TRACKING.get(ev["to"], "unavailable")
        s = self.sessions.get(ev["session"])
        if s is None or tracking == self.tracking:
            return []
        self.tracking = tracking
        if ev.get("reason"):  # reported by the node's input-gap guard (#151), not by Tracking
            return [self._status_record(s, f"ARGUS node: {ev['reason']}")]
        return [self._status_record(s, f"ORB-SLAM3 Tracking::{ev['from']} -> {ev['to']}")]

    def _input_gap(self, ev: dict) -> Out:
        gaps = self.stats["input_gaps"]
        gaps[ev["action"]] = gaps.get(ev["action"], 0) + 1
        return []

    def _pose(self, p: dict) -> Out:
        self.stats["frames_received"] += 1
        if p.get("dropped"):
            self.stats["frames_dropped"] += 1
            return []
        self._pending_pairs = int(p.get("pending_pairs", 0))
        self._window["track_ms"].append(float(p.get("track_ms", 0.0)))
        tracking = STATE_TO_TRACKING.get(p.get("state"), "unavailable")
        s = self.sessions.get(p.get("session"))
        if not p.get("has_pose") or s is None or tracking in ("lost", "unavailable"):
            self.stats["frames_without_pose"] += 1
            return []
        self.stats["frames_with_pose"] += 1
        avail, stamp = int(p["avail_sim_ns"]), int(p["stamp_ns"])
        if avail < stamp:
            self.stats["availability_before_capture"] += 1
            return []
        basis = int(p["basis"])
        pose = pose7(p["T_map_cam"])
        s.state[int(p["seq"])] = (basis, pose)
        self._window["capture_to_pose_ms"].append((avail - stamp) / 1e6)
        self.stats["pose_samples"] += 1
        if basis >= 1 and self.on_initialized and s.initialized_ns is not None:
            # The first gravity-aligned pose of the session: the inertial initialization.
            self.on_initialized(stamp, s.id)
            self.on_initialized = None
        return [
            (
                rec.POSE_SAMPLE,
                self.f.pose_sample(
                    avail,
                    session_id=s.id,
                    capture_sequence=int(p["seq"]),
                    capture_time_ns=stamp,
                    pose=pose,
                    child_frame=self.child,
                    tracking=tracking,
                    pose_revision=s.revision,
                    parent_frame=self.frame(s, basis),
                ),
            )
        ]

    def _to_basis(self, s: _Session, pose: Pose, src: int, dst: int) -> Pose | None:
        """A pose in basis ``src`` expressed in the later basis ``dst``, or None."""

        basis, b_from_dst = dst, Pose.identity()
        while basis > src:
            link = s.links.get(basis)
            if link is None:
                return None
            prev, prev_from_basis = link
            basis, b_from_dst = prev, prev_from_basis.compose(b_from_dst)
        if basis != src:
            return None
        return b_from_dst.inverse().compose(pose)

    def _batch(self, b: dict) -> Out:
        self.stats["native_batches"] += 1
        s = self.sessions.get(b["session"])
        if s is None:
            return []
        avail = int(b["avail_sim_ns"])
        basis = int(b["basis"])
        kinds = {c[1] for c in b.get("cause_events", [])}
        complete = s.revision == 0 or s.force_complete or bool(kinds & COMPLETE_KINDS)
        resolved: dict[int, tuple[dict, Pose]] = {}
        for c in b["captures"]:
            seq, stamp, anchor_seq, chain = int(c[0]), int(c[1]), int(c[3]), int(c[4])
            if anchor_seq < 0 or stamp > avail:
                self.stats["anchor_unknown"] += 1
                continue
            pose = pose7(c[5:12])
            native = anchor_seq == seq and chain == 0
            resolved[seq] = (
                self.f.corrected_pose(
                    capture_sequence=seq,
                    capture_time_ns=stamp,
                    pose=pose,
                    child_frame=self.child,
                    anchor_sequence=None if native else anchor_seq,
                    reconstruction_rule=None if native else RULE,
                    parent_frame=self.frame(s, basis),
                ),
                pose,
            )
        lost = [u for u in b.get("unresolved", []) if u[1] != "no_pose" and int(u[0]) in s.state]
        if lost:
            self.stats["unresolved_anchor_lost"] += len(lost)
            complete = True
        if complete:
            chosen = sorted(resolved)
        else:
            chosen = []
            for seq, (_, pose) in sorted(resolved.items()):
                prev = s.state.get(seq)
                old = None if prev is None else self._to_basis(s, prev[1], prev[0], basis)
                if old is None:
                    chosen.append(seq)
                    continue
                dt, dr = pose_error(old, pose)
                if dt > self.change_m or dr > self.change_rad:
                    chosen.append(seq)
        if not chosen:
            self.stats["batches_without_poses" if complete else "batches_unchanged"] += 1
            return []
        predecessor = None if complete else s.revision
        s.revision += 1
        s.force_complete = False
        if complete:
            s.state = {}
        for seq in chosen:
            s.state[seq] = (basis, resolved[seq][1])
        self.stats["batches_complete" if complete else "batches_incremental"] += 1
        steady = [
            self.native[c[0]]["steady_ns"]
            for c in b.get("cause_events", [])
            if c[0] in self.native and "steady_ns" in self.native[c[0]]
        ]
        if steady and b.get("avail_steady_ns"):
            self._window["correction_ms"].append(
                max(0.0, (b["avail_steady_ns"] - min(steady)) / 1e6)
            )
        seqs = [c[0] for c in b.get("cause_events", [])]
        detail = (
            f"native history revision {b['revision']} (map {b.get('native_map_id')}, basis "
            f"{basis}, ledger cut {b.get('cut_seq')}"
            + (f", events {min(seqs)}-{max(seqs)}" if seqs else "")
            + (", read after shutdown" if b.get("post_shutdown") else "")
            + "): "
            + (", ".join(sorted(kinds)) or "no new native event")
        )
        return [
            (
                rec.POSE_REVISION_BATCH,
                self.f.revision_batch(
                    avail,
                    session_id=s.id,
                    revision=s.revision,
                    kind="complete" if complete else "incremental",
                    predecessor_revision=predecessor,
                    corrected=[resolved[seq][0] for seq in chosen],
                    cause=classify(kinds),
                    cause_detail=detail[:500],
                ),
            )
        ]

    def _end(self, _: dict) -> Out:
        self.ended = True
        return []

    def stream_lost(self, reason: str) -> Out:
        """The native stream stopped without the node's end line (it crashed or was killed).

        Reported explicitly as ``unavailable``: no later pose exists, and nothing is guessed.
        """

        if self.ended or self.current is None:
            return []
        self.tracking = "unavailable"
        return [self._status_record(self.current, reason)]

    def _resource(self, r: dict) -> Out:
        self._resources = r
        return []

    # -- measurements ----------------------------------------------------------------------

    def _maybe_measure(self) -> Out:
        now = self.now_ns
        if self.current is None or now <= 0:
            return []
        if self._last_measure_ns is None:
            self._last_measure_ns = now
            return []
        if now - self._last_measure_ns < MEASUREMENT_PERIOD_NS or not self._window["track_ms"]:
            return []
        self._last_measure_ns = now
        w, r = self._window, self._resources
        self._window = self._empty_window()

        def mean(v: list[float]) -> float | None:
            return sum(v) / len(v) if v else None

        def nonneg(v) -> float | None:
            return None if v is None else max(0.0, float(v))

        return [
            (
                rec.ESTIMATOR_MEASUREMENT,
                self.f.measurement(
                    now,
                    session_id=self.current.id,
                    processing_ms=mean(w["track_ms"]) or 0.0,
                    capture_to_pose_ms=mean(w["capture_to_pose_ms"]),
                    correction_delay_ms=mean(w["correction_ms"]),
                    queue_depth=self._pending_pairs,
                    dropped_inputs=self.stats["frames_dropped"],
                    late_inputs=int(r.get("imu_late", 0)),
                    cpu_pct=nonneg(r.get("cpu_pct")),
                    rss_mb=nonneg(r.get("rss_mb")),
                    method=MEASUREMENT_METHOD_ID,
                ),
            )
        ]
