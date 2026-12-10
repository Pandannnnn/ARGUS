"""Online startup alignment, frozen once its window closes (ADR 0026; #91, shared with #99).

:mod:`argus_slam.common.alignment` holds the rule (window and fit). This module applies it
while the estimator runs, from run inputs only:

- references: PX4's sensor-derived local position (NED, converted to ENU here) as the run
  received it, live or replayed from a recording made with ``--with-init-refs``;
- the estimator's initialization time, which its adapter reports (each estimator says what
  "initialized" means for it, for example an inertial map's gravity alignment);
- the estimator's pose samples, in their map frames, and its declared rebases, which link
  those frames exactly.

The first version (v1) is fitted once, when the window can be decided, from the latest poses
available then. After that, whenever a revision batch corrects poses of captures inside the
window, :class:`argus_slam.common.alignment.AlignmentVersions` re-fits it from the same window
and references (owner decision of 2026-12-10): each re-fit is a new version, linked to the
revision that caused it, and earlier versions stay as they were. Corrected poses published in a
later map basis are expressed in v1's map frame through the declared rebases first. The
alignment belongs to the one map session in which the estimator initialized. Positions of
any other session stay unresolved until the estimator itself reconnects that session. Without
references, or without initialization within 30 s of takeoff, the result says why
(``alignment_missing``) and every position stays unresolved.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from argus_slam.common import alignment as al
from argus_slam.common import records as rec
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
    latest: dict[int, tuple[str, Pose]] = field(
        default_factory=dict
    )  # time → (frame, T_frame_body)
    links: dict[str, tuple[str, Pose]] = field(default_factory=dict)  # new → (old, T_old_new)
    result: dict | None = None
    """The latest version (or why there is none)."""
    versions: al.AlignmentVersions | None = None
    context: dict = field(default_factory=dict)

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
        """A pose sample, or one corrected pose, of the frame the samples are of."""

        if self.init is None or session_id != self.init[1]:
            return
        self.latest[int(time_ns)] = (frame, pose.compose(self.child_to_body))

    def on_correction(
        self,
        session_id: str,
        corrected: list[tuple[int, str, Pose]],
        *,
        revision: int,
        batch_id: str,
        available_ns: int,
    ) -> dict | None:
        """One revision batch's corrected poses: (capture time, frame, pose). A new version or None."""

        if self.init is None or session_id != self.init[1]:
            return None
        for t, frame, pose in corrected:
            self.on_pose(session_id, t, frame, pose)
        if self.versions is None or self.result.get("status") != "aligned":
            return None  # before v1 the latest poses simply feed it
        target = self.result["map_frame"]
        in_target = {}
        for t, frame, pose in corrected:
            link = self.express(frame, target)
            if link is not None:
                in_target[int(t)] = link.compose(pose.compose(self.child_to_body))
        version = self.versions.on_correction(
            in_target, revision=revision, batch_id=batch_id, available_ns=available_ns
        )
        if version is None:
            return None
        self.result = version | {"map_frame": target} | self.context
        return self.result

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
        """Fit v1 when the window can be decided; returns it once."""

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
        """At the end of the run: the latest version, or the reason there is none."""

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
        self.context = {
            "map_session_id": self.init[1] if self.init else None,
            "init_time_ns": self.init[0] if self.init else None,
            "window_s": self.window_s,
            "init_deadline_s": self.init_deadline_s,
            "reference_source": REFERENCE_SOURCE,
            "reference_samples": len(self.references),
            "frozen_at_ns": int(now_ns),
        }
        result = dict(window)
        if window.get("status") == "window":
            inside = sorted(
                (t, fp)
                for t, fp in self.latest.items()
                if window["start_ns"] <= t <= window["end_ns"]
            )
            target = inside[-1][1][0] if inside else None
            estimates = []
            for t, (frame, pose) in inside:
                link = self.express(frame, target)
                if link is not None:
                    estimates.append(al.EstimatorBodyPose(t, link.compose(pose)))
            self.versions = al.AlignmentVersions(window, list(self.references))
            result = self.versions.initial(estimates) | {"map_frame": target}
        result |= self.context | {"frozen": True}
        self.result = result
        return result


def feed(aligner: StartupAligner, record_type: str, record: dict) -> dict | None:
    """Feed one normalized record; returns a new alignment version (a re-fit) or None."""

    if record_type == rec.POSE_SAMPLE:
        ref = record["capture_pose"]
        aligner.on_pose(
            ref["map_session_id"],
            ref["capture_time_ns"],
            record["pose"]["parent_frame"],
            rec.pose_of(record["pose"]),
        )
    elif record_type == rec.SESSION_EVENT and record.get("rebase"):
        rb = record["rebase"]
        aligner.on_rebase(rb["parent_frame"], rb["child_frame"], rec.pose_of(rb))
    elif record_type == rec.POSE_REVISION_BATCH:
        return aligner.on_correction(
            record["session"]["map_session_id"],
            [
                (c["capture_time_ns"], c["pose"]["parent_frame"], rec.pose_of(c["pose"]))
                for c in record["corrected"]
            ],
            revision=record["revision"],
            batch_id=record["batch_id"],
            available_ns=record["correction_available_time_ns"],
        )
    return None


ALIGNMENTS_LOG = "alignments.jsonl"
ALIGNMENT_LATEST = "alignment.json"
ALIGNMENT_SCHEMA = "argus-slam-alignment/v1"


class AlignmentLog:
    """``alignments.jsonl``: every alignment version, appended once, in order (as records.jsonl).

    ``alignment.json`` beside it always holds the latest version. A version is never edited:
    a re-fit is a new line.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.sequence = len(read_versions(self.folder))  # a reopened log continues
        self._f = (self.folder / ALIGNMENTS_LOG).open("a", encoding="utf-8")

    def append(self, version: dict) -> dict:
        line = {"schema": ALIGNMENT_SCHEMA, "sequence": self.sequence} | version
        self.sequence += 1
        self._f.write(json.dumps(line, separators=(",", ":")) + "\n")
        self._f.flush()
        os.fsync(self._f.fileno())
        latest = self.folder / ALIGNMENT_LATEST
        tmp = latest.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(line, indent=2) + "\n")
        tmp.replace(latest)
        return line

    def close(self) -> None:
        if not self._f.closed:
            self._f.close()


def read_versions(folder: Path) -> list[dict]:
    path = Path(folder) / ALIGNMENTS_LOG
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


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
