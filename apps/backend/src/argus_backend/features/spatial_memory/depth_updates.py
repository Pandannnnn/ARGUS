"""Join a sighting's stereo depth after the sighting was recorded (#95, owner decision 5).

Live synchronization records a sighting as soon as it arrives, with its depth pending
(``Observation.depth`` says so and the first estimate is unresolved ``depth_pending``). The
depth stage judges the region later (after the flight from the stereo bag, or live when a
pair is complete); its record joins as an immutable :class:`ObservationDepthUpdate`, and the
location is resolved again as a new estimate version that names the one it supersedes. The
sighting's own evidence never changes.

The after-flight ingest (#92) and live synchronization both join through :func:`join_depth`,
so a second arrival of the same depth is a repeat and a different one is refused.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from argus_backend.features.runs.models import Artifact
from argus_backend.features.runs.recording import record_event
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.ingest import (
    pending_depth,
    record_alignment,
    record_link,
    write_estimate,
)
from argus_backend.features.spatial_memory.models import (
    MemoryCapturePose,
    ObservationDepthUpdate,
    ObservationEstimateRecord,
    ObservationRecord,
)
from argus_backend.features.spatial_memory.projection import (
    Calibration,
    ProjectionInputError,
    project,
    unplaced,
)
from argus_backend.features.spatial_memory.sources import (
    PENDING_DEPTH,
    SlamRun,
    SourceError,
    check_depth_record,
    depth_evidence,
    depth_pixel,
)
from argus_contracts.observations import DepthEvidence, Observation, PoseSample
from sqlalchemy import select
from sqlalchemy.orm import Session


class DepthConflict(SourceError):
    """A depth that disagrees with the one already recorded for the sighting."""


@dataclass(frozen=True)
class DepthJoin:
    joined: bool
    """False: the same depth was already recorded (a repeat)."""
    estimate: ObservationEstimateRecord | None = None


def is_pending(row: ObservationRecord) -> bool:
    return Observation.model_validate_json(row.observation_json).depth.method_version == (
        PENDING_DEPTH
    )


def _identity(depth: dict) -> dict:
    """What makes two depth records the same judgement."""

    def sha(ref: dict | None) -> str | None:
        return ref["sha256"] if ref else None

    return {
        "depth_evidence": DepthEvidence.model_validate(depth["depth_evidence"]).model_dump(
            mode="json"
        ),
        "sample": depth["sample"],
        "right_sha256": sha(depth.get("right_image")),
        "disparity_sha256": sha(depth.get("disparity")),
        "calibration_sha256": depth["calibration_sha256"],
    }


def latest_estimate(session: Session, observation_id) -> ObservationEstimateRecord | None:
    return session.scalars(
        select(ObservationEstimateRecord)
        .where(ObservationEstimateRecord.observation_id == observation_id)
        .order_by(ObservationEstimateRecord.memory_revision.desc())
    ).first()


def join_depth(
    session: Session,
    data_dir: Path,
    *,
    row: ObservationRecord,
    depth: dict,
    right: Path | None,
    disparity: Path | None,
    source: str,
    revision: int,
    slam: SlamRun | None,
    calibration: Calibration,
    now: datetime,
) -> DepthJoin:
    """Record ``depth`` (a depth stage record) for the sighting ``row`` and estimate it again.

    ``right``/``disparity``: the stored files of the record's right image and disparity.
    """

    observation = Observation.model_validate_json(row.observation_json)
    check_depth_record(
        depth, row.capture_time_ns, observation.detection, observation.left_image.sha256
    )
    if depth["calibration_sha256"] != observation.calibration_sha256:
        raise DepthConflict(
            f"the depth of {row.detection_candidate_id} was judged under calibration "
            f"{depth['calibration_sha256']}, not the sighting's {observation.calibration_sha256}"
        )
    wanted = _identity(depth)
    if observation.depth.method_version != PENDING_DEPTH:
        # Recorded with its depth (the after-flight ingest came first): a repeat if the same.
        own = {
            "depth_evidence": observation.depth.model_dump(mode="json"),
            "right_sha256": observation.right_image.sha256 if observation.right_image else None,
        }
        if own != {k: wanted[k] for k in own}:
            raise DepthConflict(
                f"sighting {row.observation_id} was recorded with another depth judgement"
            )
        return DepthJoin(joined=False)
    existing = session.scalars(
        select(ObservationDepthUpdate).where(
            ObservationDepthUpdate.observation_id == row.observation_id
        )
    ).one_or_none()
    if existing is not None:
        if json.loads(existing.depth_json)["identity"] != wanted:
            raise DepthConflict(f"sighting {row.observation_id} already has another depth")
        return DepthJoin(joined=False)

    def artifact(path: Path | None, media_type: str) -> Artifact | None:
        if path is None:
            return None
        return store.reference(
            session, path, data_dir=data_dir, run_id=row.run_id, media_type=media_type
        )

    right_artifact = artifact(
        right, (depth.get("right_image") or {}).get("media_type", "image/png")
    )
    disparity_artifact = artifact(
        disparity, (depth.get("disparity") or {}).get("media_type", "application/x-npz")
    )
    for ref, stored in (
        (depth.get("right_image"), right_artifact),
        (depth.get("disparity"), disparity_artifact),
    ):
        if (ref is None) != (stored is None):
            raise SourceError(f"depth of {row.detection_candidate_id}: a file is missing")
        if stored is not None and "sha256:" + stored.sha256 != ref["sha256"]:
            raise SourceError(f"depth of {row.detection_candidate_id}: {stored.path} differs")
    pixel = depth_pixel(depth["sample"])
    update = ObservationDepthUpdate(
        update_id=uuid4(),
        observation_id=row.observation_id,
        run_id=row.run_id,
        source=source,
        calibration_sha256=depth["calibration_sha256"],
        right_artifact_id=right_artifact.artifact_id if right_artifact else None,
        disparity_artifact_id=disparity_artifact.artifact_id if disparity_artifact else None,
        depth_json=json.dumps(
            {
                "identity": wanted,
                "outcome": "resolved" if pixel else (depth["sample"].get("reason") or "unresolved"),
                "stage": depth_evidence(depth),
            },
            sort_keys=True,
        ),
        recorded_at=now,
    )
    session.add(update)
    session.flush()
    estimate = reestimate(
        session,
        row,
        depth=pixel,
        depth_pending_now=False,
        revision=revision,
        slam=slam,
        calibration=calibration,
        cause="depth joined",
        now=now,
        extra_provenance={"depth_update_id": str(update.update_id)},
    )
    record_event(
        session,
        "ObservationDepthJoined",
        run_id=row.run_id,
        sim_time_ns=row.capture_time_ns,
        payload={
            "observation_id": str(row.observation_id),
            "detection_candidate_id": str(row.detection_candidate_id),
            "update_id": str(update.update_id),
            "source": source,
            "estimate_id": str(estimate.estimate_id),
            "status": estimate.status,
            "unresolved_reason": estimate.unresolved_reason,
            "memory_revision": revision,
        },
    )
    return DepthJoin(joined=True, estimate=estimate)


def reestimate(
    session: Session,
    row: ObservationRecord,
    *,
    depth,
    depth_pending_now: bool,
    revision: int,
    slam: SlamRun | None,
    calibration: Calibration,
    cause: str,
    now: datetime,
    extra_provenance: dict | None = None,
) -> ObservationEstimateRecord:
    """A new estimate of a recorded sighting from its own capture pose, superseding its latest.

    ``depth``: the depth pixel now known (None: unavailable or, with ``depth_pending_now``,
    still pending). ``slam`` is ``None`` in a run with no position source (#190): the new
    estimate stays unplaced (``no_position_source``).
    """

    observation = Observation.model_validate_json(row.observation_json)
    pose_row = session.get(MemoryCapturePose, row.capture_pose_id) if row.capture_pose_id else None
    pose = PoseSample.model_validate_json(pose_row.record_json) if pose_row else None
    alignment = None
    if slam is not None and slam.alignments:
        alignment = slam.alignment_at(
            pose.availability_time_ns if pose is not None else row.capture_time_ns
        )
    try:
        if slam is None:
            projection = unplaced(
                capture_time_ns=row.capture_time_ns,
                camera_frame=observation.camera_frame,
                depth=depth,
                calibration=calibration,
            )
        else:
            projection = project(
                capture_time_ns=row.capture_time_ns,
                camera_frame=observation.camera_frame,
                depth=depth,
                calibration=calibration,
                pose=pose,
                tracking_at=slam.tracking_at(row.capture_time_ns),
                alignment=alignment,
                links=slam.links,
            )
    except ProjectionInputError as error:
        raise SourceError(f"region {row.detection_candidate_id}: {error}") from error
    if depth_pending_now:
        projection = pending_depth(projection)
    for label in projection.links_used:
        if slam is not None and label in slam.link_records:
            record_link(session, row.run_id, label, slam)
    alignment_row = (
        record_alignment(session, row.run_id, slam, alignment, now)
        if slam is not None and alignment
        else None
    )
    return write_estimate(
        session,
        observation=observation,
        projection=projection,
        pose=pose,
        alignment=alignment,
        revision=revision,
        pose_row=pose_row,
        alignment_row=alignment_row,
        slam=slam,
        now=now,
        supersedes=latest_estimate(session, row.observation_id),
        supersession_reason=cause,
        extra_provenance=extra_provenance,
    )


def depth_update(session: Session, observation_id) -> ObservationDepthUpdate | None:
    return session.scalars(
        select(ObservationDepthUpdate).where(
            ObservationDepthUpdate.observation_id == observation_id
        )
    ).one_or_none()
