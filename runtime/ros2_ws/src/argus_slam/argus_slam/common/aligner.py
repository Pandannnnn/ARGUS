"""Online startup alignment, frozen once its window closes (ADR 0026; #91, shared with #99).

:mod:`argus_slam.common.alignment` holds the rule (window and fit). This module applies it
while the estimator runs, from run inputs only:

- references: PX4's sensor-derived local position (NED, converted to ENU here) as the run
  received it, live or replayed from a recording made with ``--with-init-refs``;
- the estimator's initialization time, which its adapter reports (each estimator says what
  "initialized" means for it, for example an inertial map's gravity alignment);
- the estimator's pose samples, in their map frames, and its declared rebases, which link
  those frames exactly.

The alignment is computed once, when the window can be decided, and then frozen: nothing
refits it. It belongs to the one map session in which the estimator initialized. Positions of
any other session stay unresolved until the estimator itself reconnects that session. Without
references, or without initialization within 30 s of takeoff, the result says why
(``alignment_missing``) and every position stays unresolved.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from argus_slam.common import alignment as al
from argus_slam.common.geometry import Pose

REFERENCE_SOURCE = "px4/vehicle_local_position"


def check_reference_topic(topic: str) -> None:
    """A reference topic must be PX4's local position output, never simulator/evaluator truth."""

    lowered = topic.lower()
    if any(marker in lowered for marker in al._TRUTH_MARKERS):
        raise al.RefusedSource(f"{topic!r}: simulator/evaluator truth is never an alignment input")
    if "vehicle_local_position" not in lowered:
        raise al.RefusedSource(f"{topic!r} is not PX4's sensor-derived local position")


def reference_from_local_position(
    timestamp_us: int,
    x: float,
    y: float,
    z: float,
    heading: float,
    xy_valid: bool,
    z_valid: bool,
) -> al.Reference | None:
    """One PX4 ``VehicleLocalPosition`` sample (NED, FRD heading) as an ENU reference."""

    if not (xy_valid and z_valid):
        return None
    return al.Reference(
        int(timestamp_us) * 1000, al.ned_to_enu(x, y, z), al.frd_heading_to_flu_enu_yaw(heading)
    )


@dataclass
class StartupAligner:
    child_to_body: Pose
    """``T_child_body``: from the frame the pose samples are of to the reference body (FLU)."""
    window_s: float = al.WINDOW_S
    init_deadline_s: float = al.INIT_DEADLINE_S
    references: list[al.Reference] = field(default_factory=list)
    init: tuple[int, str] | None = None  # (time, map session)
    poses: list[tuple[int, str, Pose]] = field(default_factory=list)  # (time, frame, T_frame_body)
    links: dict[str, tuple[str, Pose]] = field(default_factory=dict)  # new → (old, T_old_new)
    result: dict | None = None

    def __post_init__(self) -> None:
        al.check_source(REFERENCE_SOURCE)

    @property
    def frozen(self) -> bool:
        return self.result is not None

    def on_reference(self, ref: al.Reference | None) -> None:
        if ref is not None and not self.frozen:
            self.references.append(ref)

    def on_initialized(self, time_ns: int, session_id: str) -> None:
        if self.init is None:
            self.init = (int(time_ns), session_id)

    def on_pose(self, session_id: str, time_ns: int, frame: str, pose: Pose) -> None:
        if self.frozen or self.init is None or session_id != self.init[1]:
            return
        self.poses.append((int(time_ns), frame, pose.compose(self.child_to_body)))

    def on_rebase(self, old_frame: str, new_frame: str, old_from_new: Pose) -> None:
        self.links[new_frame] = (old_frame, old_from_new)

    def express(self, frame: str, target: str) -> Pose | None:
        """``T_target_frame`` through declared rebases, or None if the frames are not linked."""

        def chain(f: str) -> list[tuple[str, Pose]]:
            out, pose, seen = [(f, Pose.identity())], Pose.identity(), {f}
            while f in self.links:
                f, step = self.links[f][0], self.links[f][1]
                if f in seen:
                    break
                seen.add(f)
                pose = step.compose(pose)
                out.append((f, pose))
            return out  # (ancestor, T_ancestor_frame)

        a = dict(chain(frame))
        for ancestor, t_anc_target in chain(target):
            if ancestor in a:
                return t_anc_target.inverse().compose(a[ancestor])
        return None

    def poll(self, now_ns: int) -> dict | None:
        """Freeze when the window can be decided; returns the result once, when frozen."""

        if self.frozen or not self.references:
            return None
        init = self.init[0] if self.init else None
        window = self._window(init)
        latest = self.references[-1].time_ns
        if window.get("status") == "window":
            decided = latest >= window["end_ns"]
        elif init is None:
            # Not initialized yet: final only once the deadline after takeoff has passed.
            takeoff = window.get("takeoff_ns")
            decided = takeoff is not None and latest > takeoff + int(self.init_deadline_s * 1e9)
            if decided:
                window = window | {
                    "reason": f"estimator not initialized within {self.init_deadline_s:g} s "
                    "of takeoff"
                }
        else:
            # Initialized too late: final. No takeoff yet: not final.
            decided = "init_time_ns" in window
        return self._freeze(window, now_ns) if decided else None

    def _window(self, init: int | None) -> dict:
        return al.startup_window(init, self.references, self.window_s, self.init_deadline_s)

    def finish(self, now_ns: int) -> dict:
        """At the end of the run: the frozen result, or the reason there is none."""

        if self.frozen:
            return self.result
        if not self.references:
            return self._freeze(
                {
                    "status": "alignment_missing",
                    "reason": "no initialization references in the run inputs",
                },
                now_ns,
            )
        return self._freeze(self._window(self.init[0] if self.init else None), now_ns)

    def _freeze(self, window: dict, now_ns: int) -> dict:
        result = dict(window)
        if window.get("status") == "window":
            in_window = [p for p in self.poses if window["start_ns"] <= p[0] <= window["end_ns"]]
            target = in_window[-1][1] if in_window else None
            estimates = []
            for t, frame, pose in in_window:
                link = self.express(frame, target)
                if link is not None:
                    estimates.append(al.EstimatorBodyPose(t, link.compose(pose)))
            result = al.fit(window, estimates, self.references)
            result["map_frame"] = target
        result |= {
            "map_session_id": self.init[1] if self.init else None,
            "init_time_ns": self.init[0] if self.init else None,
            "window_s": self.window_s,
            "init_deadline_s": self.init_deadline_s,
            "reference_source": REFERENCE_SOURCE,
            "reference_samples": len(self.references),
            "frozen_at_ns": int(now_ns),
            "frozen": True,
        }
        self.result = result
        return result


def mission_pose(result: dict, frame: str, pose: Pose, links: dict[str, tuple[str, Pose]]):
    """``T_mission_child`` of a pose in ``frame`` under a frozen alignment, else None.

    ``links`` are the declared rebases (new frame → (old frame, ``T_old_new``)); a later rebase
    of the aligned frame updates the alignment exactly, with no refit.
    """

    if result.get("status") != "aligned":
        return None
    helper = StartupAligner(Pose.identity(), links=links)
    t_aligned_frame = helper.express(frame, result["map_frame"])
    if t_aligned_frame is None:
        return None
    return al.mission_pose(result, t_aligned_frame.compose(pose))
