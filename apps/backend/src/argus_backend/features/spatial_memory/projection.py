"""The common projection: one sighting's mission-frame XYZ, or why there is none (#92).

``common-stereo-projection/v1``::

    camera_point  = back_project(u, v, disparity; calibration)          # left optical frame
    mission_point = T_mission_map(frozen startup alignment)
                    · T_aligned-map_pose-map(declared rebases, exact)
                    · T_pose-map_child(capture-time pose sample)
                    · T_child_camera(calibration extrinsics)
                    · camera_point

Only the pose sample *of the same capture* (equal capture time) is used. Nothing here
substitutes a neighbouring pose, the last good pose, a nearest keyframe or a ground/water
plane, and nothing reads simulator or evaluator truth. Every failure keeps the sighting and
yields an unresolved location with a reason from the contract's closed list.

Precedence when several inputs fail: depth, then pose/tracking/session, then alignment. All
failing reasons are kept in the provenance; the contract estimate carries the first.

A run with no position source (no SLAM selected, #190) is projected by :func:`unplaced`:
``no_position_source`` comes first, because no later input can place the sighting. Its camera
point is still computed and kept when the depth is known; PX4's local position is never used
as a capture pose.
"""

import json
from dataclasses import dataclass, field

from argus_backend.features.spatial_memory.geometry import FrameGraph, Rigid, Vec3
from argus_contracts.observations import (
    CapturePoseRef,
    FrameName,
    PoseSample,
    TrackingState,
    Transform,
    UnresolvedReason,
)
from pydantic import TypeAdapter

RULE = "common-stereo-projection/v1"
POINT_TOLERANCE_M = 1e-6
"""The depth stage's camera point must equal the back-projection of its own pixel/disparity."""
_FRAME = TypeAdapter(FrameName)


class ProjectionInputError(ValueError):
    """Inputs that contradict each other; ingest refuses them rather than guess."""


@dataclass(frozen=True)
class Calibration:
    """The rectified stereo rig as the projection needs it (the file is a managed artifact)."""

    sha256: str
    rig_id: str
    fx_px: float
    fy_px: float
    cx_px: float
    cy_px: float
    baseline_m: float
    width_px: int
    height_px: int
    left_frame: str
    graph: FrameGraph = field(compare=False, repr=False)

    @staticmethod
    def parse(raw: bytes, sha256: str) -> "Calibration":
        data = json.loads(raw)
        left, right = data["cameras"]["left"], data["cameras"]["right"]
        for camera, name in ((left, "left"), (right, "right")):
            if camera["distortion_model"] != "none" or any(camera["distortion"]):
                raise ProjectionInputError(f"{name} camera has distortion; not a rectified pair")
        for key in ("width_px", "height_px", "fx_px", "fy_px", "cx_px", "cy_px"):
            if left[key] != right[key]:
                raise ProjectionInputError(f"left and right {key} differ: not a rectified pair")
        graph = FrameGraph()
        for entry in [data["stereo"], *data["extrinsics"]]:
            transform = Transform.model_validate(entry)
            graph.add(
                transform.parent_frame,
                transform.child_frame,
                Rigid.from_transform(transform),
                f"calibration:{transform.parent_frame}->{transform.child_frame}",
            )
        frames = data["frames"]
        _FRAME.validate_python(frames["left"])
        return Calibration(
            sha256=sha256,
            rig_id=data["rig_id"],
            fx_px=float(left["fx_px"]),
            fy_px=float(left["fy_px"]),
            cx_px=float(left["cx_px"]),
            cy_px=float(left["cy_px"]),
            baseline_m=float(data["baseline_m"]),
            width_px=int(left["width_px"]),
            height_px=int(left["height_px"]),
            left_frame=frames["left"],
            graph=graph,
        )

    def back_project(self, u_px: float, v_px: float, disparity_px: float) -> Vec3:
        """Left optical-frame point at pixel ``(u, v)`` (index centred on ``u``) and disparity."""

        if not disparity_px > 0:
            raise ProjectionInputError(f"disparity must be positive, got {disparity_px}")
        z = self.fx_px * self.baseline_m / disparity_px
        return ((u_px - self.cx_px) * z / self.fx_px, (v_px - self.cy_px) * z / self.fy_px, z)


@dataclass(frozen=True)
class DepthPixel:
    """The depth stage's selected sample: one actual left pixel and its own disparity."""

    u_px: int
    v_px: int
    disparity_px: float
    point_camera: Vec3
    """As the depth stage computed it; checked against the back-projection."""


@dataclass(frozen=True)
class FrameLink:
    """A declared pure rebase: ``child`` (new basis) expressed in ``parent`` (old basis)."""

    parent_frame: str
    child_frame: str
    parent_from_child: Rigid
    availability_time_ns: int
    label: str
    """Stable identity of the link's source record (its event ID)."""


@dataclass(frozen=True)
class Alignment:
    """One version of the estimator's startup alignment, as its run wrote it (never refit here).

    #91/#99 re-fit the alignment from the same window when a revision batch corrects the
    window's poses; each re-fit is a new version linked to that revision. An estimate records
    the version it used; a later version never changes it (reprojection is #102).
    """

    revision: int
    """The alignment version (1 for the first fit)."""
    status: str
    """``aligned`` or ``alignment_missing``."""
    reason: str | None
    map_session_id: str | None
    map_frame: str | None
    yaw_rad: float | None
    translation_m: Vec3 | None
    frozen_at_ns: int | None
    """When this version existed: the first fit's freeze, or a re-fit's ``available_ns``."""
    caused_by_revision: int | None = None
    """The pose revision whose corrections caused this re-fit (None for the first fit)."""
    caused_by_batch_id: str | None = None
    content_sha256: str = ""
    """Hash of this version's record, so a recorded version can never be replaced."""

    @property
    def aligned(self) -> bool:
        return self.status == "aligned"

    def mission_from_map(self) -> Rigid:
        if not self.aligned or self.yaw_rad is None or self.translation_m is None:
            raise ProjectionInputError("no frozen alignment")
        return Rigid.from_yaw(self.yaw_rad, self.translation_m)


@dataclass(frozen=True)
class TrackingAt:
    """What the estimator's status/session records say at one capture time."""

    covered: bool
    """Within the span of the estimator's records (it had started and not yet stopped)."""
    session_id: str | None = None
    tracking: TrackingState | None = None
    session_from_reset: bool = False
    """The session was started by a ``reset`` (a disconnected new map)."""


@dataclass(frozen=True)
class Projection:
    status: str
    reasons: tuple[UnresolvedReason, ...]
    detail: str | None
    position_enu: Vec3 | None
    availability_time_ns: int
    camera_point: Vec3 | None
    mission_from_camera: Rigid | None
    links_used: tuple[str, ...]
    localization: str | None
    """The capture pose's tracking state (``tracking``/``degraded``), a quality kept apart
    from detector confidence and depth quality."""

    @property
    def reason(self) -> UnresolvedReason | None:
        return self.reasons[0] if self.reasons else None

    def provenance(self) -> dict:
        return {
            "rule": RULE,
            "reasons": [r.value for r in self.reasons],
            "detail": self.detail,
            "camera_point_m": list(self.camera_point) if self.camera_point else None,
            "mission_from_camera": self.mission_from_camera.as_dict()
            if self.mission_from_camera
            else None,
            "links_used": list(self.links_used),
            "localization": self.localization,
        }


def camera_point(depth: DepthPixel, calibration: Calibration) -> Vec3:
    point = calibration.back_project(depth.u_px, depth.v_px, depth.disparity_px)
    if max(abs(a - b) for a, b in zip(point, depth.point_camera, strict=True)) > POINT_TOLERANCE_M:
        raise ProjectionInputError(
            f"the depth stage's point {depth.point_camera} is not the back-projection {point} "
            "of its own pixel and disparity under this calibration"
        )
    return point


def project(
    *,
    capture_time_ns: int,
    camera_frame: str,
    depth: DepthPixel | None,
    calibration: Calibration,
    pose: PoseSample | None,
    tracking_at: TrackingAt,
    alignment: Alignment | None,
    links: list[FrameLink],
) -> Projection:
    """The estimate for one sighting under the given capture pose and alignment."""

    if camera_frame != calibration.left_frame:
        raise ProjectionInputError(
            f"the sighting's camera {camera_frame} is not the calibration's left camera"
        )
    if pose is not None and pose.capture_pose.capture_time_ns != capture_time_ns:
        raise ProjectionInputError("a pose from another capture time is never substituted")

    reasons: list[UnresolvedReason] = []
    details: list[str] = []
    point = camera_point(depth, calibration) if depth is not None else None
    if point is None:
        reasons.append(UnresolvedReason.DEPTH_UNAVAILABLE)

    available = [capture_time_ns]
    localization = None
    if pose is None:
        reason, detail = _no_pose(tracking_at, alignment)
        reasons.append(reason)
        details.append(detail)
    else:
        available.append(pose.availability_time_ns)
        localization = pose.tracking.value
        if pose.tracking is TrackingState.INITIALIZING:
            reasons.append(UnresolvedReason.POSE_NOT_YET_AVAILABLE)
            details.append("the estimator was still initializing at this capture")
        elif _reset_session(str(pose.capture_pose.map_session_id), tracking_at, alignment):
            reasons.append(UnresolvedReason.SESSION_RESET)
            details.append(
                "the capture pose belongs to a map session not connected to the aligned one"
            )

    chain: tuple[Rigid, list[str]] | None = None
    if alignment is None or not alignment.aligned:
        reasons.append(UnresolvedReason.ALIGNMENT_MISSING)
        details.append(alignment.reason if alignment and alignment.reason else "no alignment")
    else:
        available.append(alignment.frozen_at_ns or 0)
        if pose is not None and not reasons:
            chain = _mission_from_camera(pose, calibration, alignment, links)
            if chain is None:
                reasons.append(UnresolvedReason.ALIGNMENT_MISSING)
                details.append(
                    f"pose frame {pose.pose.parent_frame} has no declared link to the aligned "
                    f"frame {alignment.map_frame}"
                )

    if reasons or chain is None or point is None:
        return Projection(
            status="unresolved",
            reasons=tuple(dict.fromkeys(reasons)),
            detail="; ".join(details) or None,
            position_enu=None,
            availability_time_ns=max(available),
            camera_point=point,
            mission_from_camera=None,
            links_used=(),
            localization=localization,
        )
    mission_from_camera, labels = chain
    link_times = {link.label: link.availability_time_ns for link in links}
    available.extend(link_times[label] for label in labels if label in link_times)
    return Projection(
        status="resolved",
        reasons=(),
        detail=None,
        position_enu=mission_from_camera.apply(point),
        availability_time_ns=max(available),
        camera_point=point,
        mission_from_camera=mission_from_camera,
        links_used=tuple(labels),
        localization=localization,
    )


NO_POSITION_SOURCE_DETAIL = (
    "the run has no position source (no SLAM selected); the sighting stays unplaced"
)


def unplaced(
    *, capture_time_ns: int, camera_frame: str, depth: DepthPixel | None, calibration: Calibration
) -> Projection:
    """The estimate of a sighting in a run with no position source (#190): unresolved
    ``no_position_source``, with the depth's own reason after it when the depth is missing."""

    if camera_frame != calibration.left_frame:
        raise ProjectionInputError(
            f"the sighting's camera {camera_frame} is not the calibration's left camera"
        )
    point = camera_point(depth, calibration) if depth is not None else None
    reasons = [UnresolvedReason.NO_POSITION_SOURCE]
    if point is None:
        reasons.append(UnresolvedReason.DEPTH_UNAVAILABLE)
    return Projection(
        status="unresolved",
        reasons=tuple(reasons),
        detail=NO_POSITION_SOURCE_DETAIL,
        position_enu=None,
        availability_time_ns=capture_time_ns,
        camera_point=point,
        mission_from_camera=None,
        links_used=(),
        localization=None,
    )


def _no_pose(tracking: TrackingAt, alignment: Alignment | None) -> tuple[UnresolvedReason, str]:
    if not tracking.covered:
        return (
            UnresolvedReason.POSE_NOT_YET_AVAILABLE,
            "no estimator record covers this capture time",
        )
    if tracking.tracking in (TrackingState.LOST, TrackingState.UNAVAILABLE):
        return UnresolvedReason.TRACKING_LOST, f"tracking {tracking.tracking.value} at capture"
    if tracking.session_id is not None and _reset_session(tracking.session_id, tracking, alignment):
        return UnresolvedReason.SESSION_RESET, "a reset session with no connection yet"
    state = tracking.tracking.value if tracking.tracking else "unknown"
    return (
        UnresolvedReason.POSE_NOT_YET_AVAILABLE,
        f"the estimator produced no pose for this capture (tracking {state})",
    )


def _reset_session(session_id: str, tracking: TrackingAt, alignment: Alignment | None) -> bool:
    """A session that is not the aligned one: started by a reset, or not where the alignment
    was frozen. Native merges reconnecting it are #102's revision transaction."""

    if alignment is not None and alignment.aligned:
        return session_id != alignment.map_session_id
    return tracking.session_from_reset and tracking.session_id == session_id


def _mission_from_camera(
    pose: PoseSample, calibration: Calibration, alignment: Alignment, links: list[FrameLink]
) -> tuple[Rigid, list[str]] | None:
    graph = FrameGraph()
    for link in links:
        graph.add(link.parent_frame, link.child_frame, link.parent_from_child, link.label)
    found = graph.express(pose.pose.parent_frame, alignment.map_frame or "")
    if found is None:
        return None
    aligned_from_pose_map, labels = found
    child_to_camera = calibration.graph.express(calibration.left_frame, pose.pose.child_frame)
    if child_to_camera is None:
        raise ProjectionInputError(
            f"the calibration links no {pose.pose.child_frame} to {calibration.left_frame}"
        )
    child_from_camera, extrinsics = child_to_camera
    mission_from_camera = (
        alignment.mission_from_map()
        .compose(aligned_from_pose_map)
        .compose(Rigid.from_transform(pose.pose))
        .compose(child_from_camera)
    )
    return mission_from_camera, [*labels, *extrinsics]


def capture_pose_ref(pose: PoseSample | None) -> CapturePoseRef | None:
    return pose.capture_pose if pose is not None else None
