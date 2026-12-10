"""Record sightings with their evidence and publish their first estimates (#92).

One ingest is one memory revision, written in one unit of work: the artifacts the sightings
reference, the pose samples, rebase links and frozen alignment the projection used, each
immutable ``Observation``, its first ``ObservationEstimate`` and the run events
``ObservationRecorded``/``MemoryRevisionPublished``. Re-reading the same folders adds nothing
(a sighting is unique per run and detector region), so an ingest can be repeated after a
crash or while a run is still producing output.

Every candidate is recorded at once, before and independently of any semantic annotation.
The estimate uses the capture-time pose sample as the estimator published it; later
historical corrections are #102 (they add estimates under new memory revisions).
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from argus_backend.features.runs.models import Artifact, Run
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.models import (
    MemoryAlignment,
    MemoryCapturePose,
    MemoryFrameLink,
    MemoryRevision,
    ObservationEstimateRecord,
    ObservationRecord,
)
from argus_backend.features.spatial_memory.projection import (
    RULE,
    Alignment,
    Projection,
    ProjectionInputError,
    project,
)
from argus_backend.features.spatial_memory.sources import (
    REFERENCES_LOG,
    SlamRun,
    SourceError,
    SourceFile,
    read_airborne_window,
    read_calibration,
    read_sightings,
    read_slam_run,
)
from argus_backend.infrastructure.database import Database, lock_for_write
from argus_contracts.common import Position
from argus_contracts.metadata import EventMetadata
from argus_contracts.observations import (
    ArtifactRef,
    Observation,
    ObservationEstimate,
    PoseSample,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

PRODUCER = "spatial-memory-ingest"


@dataclass(frozen=True)
class IngestInputs:
    detection_run: Path
    depth_run: Path
    slam_run: Path
    calibration: Path | None = None
    """Default: the calibration file the depth run names (its hash must match the records)."""
    airborne_gate: bool = True
    """Record only candidates captured airborne (owner, #92). Off only on request, and then
    recorded as not applied."""


@dataclass
class IngestResult:
    run_id: UUID
    memory_revision: int | None
    observations_added: int = 0
    already_recorded: int = 0
    excluded: Counter = field(default_factory=Counter)
    """Candidates not recorded as sightings, by reason (before takeoff, after landing)."""
    resolved: int = 0
    unresolved: Counter = field(default_factory=Counter)
    observation_ids: list[UUID] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "run_id": str(self.run_id),
            "memory_revision": self.memory_revision,
            "observations_added": self.observations_added,
            "already_recorded": self.already_recorded,
            "excluded_not_airborne": dict(self.excluded),
            "resolved": self.resolved,
            "unresolved": dict(self.unresolved),
        }


@dataclass
class _Draft:
    sighting: object
    pose: PoseSample | None
    projection: Projection
    alignment: Alignment
    stored: dict[str, Path] = field(default_factory=dict)


def ingest(
    database: Database, data_dir: Path, inputs: IngestInputs, *, run_id: UUID | None = None
) -> IngestResult:
    sightings, provenance = read_sightings(inputs.detection_run, inputs.depth_run)
    slam = read_slam_run(inputs.slam_run)
    calibration_path = inputs.calibration or Path(
        provenance["depth_run"].get("calibration_path") or ""
    )
    calibration, calibration_file = read_calibration(calibration_path)
    for sighting in sightings:
        if sighting.calibration_sha256 not in ("", calibration.sha256):
            raise SourceError(
                f"region {sighting.candidate_id} was judged under calibration "
                f"{sighting.calibration_sha256}, not {calibration.sha256}"
            )
        if sighting.uav_id != slam.uav_id:
            raise SourceError(
                f"sighting UAV {sighting.uav_id} is not the estimator's {slam.uav_id}"
            )

    window = read_airborne_window(inputs.slam_run) if inputs.airborne_gate else None
    if window is not None and window.status == "no_references":
        raise SourceError(
            f"{inputs.slam_run} has no PX4 local-position references ({REFERENCES_LOG}) to decide "
            "the airborne window; pass --no-airborne-gate to record every candidate"
        )
    excluded_candidates = []
    if window is not None:
        airborne = []
        for sighting in sightings:
            why = window.exclusion(sighting.capture_time_ns)
            if why is None:
                airborne.append(sighting)
            else:
                excluded_candidates.append(
                    {
                        "candidate_id": str(sighting.candidate_id),
                        "capture_time_ns": sighting.capture_time_ns,
                        "reason": why,
                    }
                )
        sightings = airborne
    gate = (
        window.describe()
        if window is not None
        else {"status": "not_applied", "detail": "--no-airborne-gate"}
    ) | {
        "excluded": dict(Counter(e["reason"] for e in excluded_candidates)),
        "excluded_candidates": excluded_candidates,
    }

    with database.unit_of_work() as session:
        run = _run(session, run_id)
        known = set(
            session.scalars(
                select(ObservationRecord.detection_candidate_id).where(
                    ObservationRecord.run_id == run.run_id
                )
            )
        )
    result = IngestResult(run_id=run.run_id, memory_revision=None)
    result.excluded.update(e["reason"] for e in excluded_candidates)
    drafts = []
    for sighting in sightings:
        if sighting.candidate_id in known:
            result.already_recorded += 1
            continue
        pose = slam.pose_at(sighting.capture_time_ns)
        # The alignment version in effect when the estimate could first exist.
        alignment = slam.alignment_at(
            pose.availability_time_ns if pose is not None else sighting.capture_time_ns
        )
        try:
            projection = project(
                capture_time_ns=sighting.capture_time_ns,
                camera_frame=sighting.camera_frame,
                depth=sighting.depth_pixel,
                calibration=calibration,
                pose=pose,
                tracking_at=slam.tracking_at(sighting.capture_time_ns),
                alignment=alignment,
                links=slam.links,
            )
        except ProjectionInputError as error:
            raise SourceError(f"region {sighting.candidate_id}: {error}") from error
        drafts.append(_Draft(sighting, pose, projection, alignment))
    if not drafts:
        return result

    # Files first (atomic, content-addressed), then one transaction that references them.
    calibration_stored = store.store_copy(
        calibration_file.path, calibration_file.sha256, data_dir, run.run_id
    )
    for draft in drafts:
        s = draft.sighting
        for name, source in (
            ("left", s.left_image),
            ("right", s.right_image),
            ("disparity", s.disparity),
        ):
            if source is not None:
                draft.stored[name] = store.store_copy(
                    source.path, source.sha256, data_dir, run.run_id
                )

    inputs_json = {
        **provenance,
        "slam_run": {
            "path": str(slam.path),
            "uav_id": slam.uav_id,
            "estimator_instance_id": slam.estimator_instance_id,
            "pipeline": slam.declaration.pipeline,
            "alignment_versions": {a.revision: a.content_sha256 for a in slam.alignments},
        },
        "calibration": {"path": str(calibration_file.path), "sha256": calibration.sha256},
        "projection_rule": RULE,
        "airborne_window": gate,
    }
    with database.unit_of_work() as session:
        lock_for_write(session)
        run = _run(session, run.run_id)
        recorded = set(
            session.scalars(
                select(ObservationRecord.detection_candidate_id).where(
                    ObservationRecord.run_id == run.run_id
                )
            )
        )
        drafts = [d for d in drafts if d.sighting.candidate_id not in recorded]
        result.already_recorded = len(sightings) - len(drafts)
        if not drafts:
            return result
        revision = (
            session.scalar(
                select(func.max(MemoryRevision.revision)).where(MemoryRevision.run_id == run.run_id)
            )
            or 0
        ) + 1
        sequence = session.scalar(
            select(func.count())
            .select_from(ObservationRecord)
            .where(ObservationRecord.run_id == run.run_id)
        )
        now = datetime.now(UTC)
        calibration_artifact = store.reference(
            session,
            calibration_stored,
            data_dir=data_dir,
            run_id=run.run_id,
            media_type="application/json",
        )
        alignment_rows = {
            a.revision: _alignment(session, run.run_id, slam, a, now) for a in slam.alignments
        }
        for draft in drafts:
            pose_row = _pose(session, run.run_id, draft.pose)
            for label in draft.projection.links_used:
                if label in slam.link_records:
                    _link(session, run.run_id, label, slam)
            observation, row = _observation(
                session,
                draft,
                run_id=run.run_id,
                data_dir=data_dir,
                sequence=sequence,
                calibration_artifact=calibration_artifact,
                calibration_sha256=calibration.sha256,
                pose_row=pose_row,
                anchors=slam.anchors_of(draft.pose),
                now=now,
            )
            sequence += 1
            estimate = _estimate(
                session,
                draft,
                observation,
                revision,
                pose_row,
                alignment_rows[draft.alignment.revision],
                slam,
                now,
            )
            record_event(
                session,
                "ObservationRecorded",
                run_id=run.run_id,
                sim_time_ns=observation.capture_time_ns,
                payload={
                    "observation_id": str(observation.observation_id),
                    "uav_id": observation.uav_id,
                    "detection_candidate_id": str(row.detection_candidate_id),
                    "estimate_id": str(estimate.estimate_id),
                    "status": estimate.status,
                    "unresolved_reason": estimate.unresolved_reason,
                },
            )
            result.observations_added += 1
            result.observation_ids.append(observation.observation_id)
            if estimate.status == "resolved":
                result.resolved += 1
            else:
                result.unresolved[estimate.unresolved_reason] += 1
        session.add(
            MemoryRevision(
                revision_id=uuid4(),
                run_id=run.run_id,
                revision=revision,
                cause="observations recorded",
                observations_added=result.observations_added,
                estimates_added=result.observations_added,
                published_at=now,
                inputs_json=json.dumps(inputs_json, sort_keys=True, default=str),
            )
        )
        record_event(
            session,
            "MemoryRevisionPublished",
            run_id=run.run_id,
            payload={"memory_revision": revision, **result.summary()},
        )
        result.memory_revision = revision
    return result


def _run(session: Session, run_id: UUID | None) -> Run:
    if run_id is None:
        return require_active_run(session)
    run = session.get(Run, run_id)
    if run is None:
        raise SourceError(f"no run {run_id}")
    return run


def _alignment(
    session: Session, run_id: UUID, slam: SlamRun, a: Alignment, now: datetime
) -> MemoryAlignment:
    """One alignment version's row; a recorded version is never replaced or edited."""

    existing = session.scalars(
        select(MemoryAlignment).where(
            MemoryAlignment.run_id == run_id,
            MemoryAlignment.uav_id == slam.uav_id,
            MemoryAlignment.estimator_instance_id == slam.estimator_instance_id,
            MemoryAlignment.revision == a.revision,
        )
    ).one_or_none()
    if existing is not None:
        if existing.source_sha256 != a.content_sha256:
            raise SourceError(
                f"alignment version {a.revision} is already recorded with other content; a "
                "frozen version is never replaced (a re-fit is a new version)"
            )
        return existing
    row = MemoryAlignment(
        alignment_id=uuid4(),
        run_id=run_id,
        uav_id=slam.uav_id,
        estimator_instance_id=slam.estimator_instance_id,
        revision=a.revision,
        status=a.status,
        reason=a.reason,
        map_session_id=UUID(a.map_session_id) if a.map_session_id else None,
        map_frame=a.map_frame,
        frozen_at_ns=a.frozen_at_ns,
        source_sha256=a.content_sha256,
        record_json=json.dumps(slam.alignment_raw[a.revision], sort_keys=True),
        recorded_at=now,
    )
    session.add(row)
    session.flush()
    return row


def _pose(session: Session, run_id: UUID, pose: PoseSample | None) -> MemoryCapturePose | None:
    if pose is None:
        return None
    ref = pose.capture_pose
    existing = session.scalars(
        select(MemoryCapturePose).where(
            MemoryCapturePose.run_id == run_id,
            MemoryCapturePose.uav_id == ref.uav_id,
            MemoryCapturePose.estimator_instance_id == ref.estimator_instance_id,
            MemoryCapturePose.map_session_id == ref.map_session_id,
            MemoryCapturePose.capture_sequence == ref.capture_sequence,
            MemoryCapturePose.pose_revision == pose.pose_revision,
        )
    ).one_or_none()
    if existing is not None:
        return existing
    row = MemoryCapturePose(
        capture_pose_id=uuid4(),
        run_id=run_id,
        uav_id=ref.uav_id,
        estimator_instance_id=ref.estimator_instance_id,
        map_session_id=ref.map_session_id,
        capture_sequence=ref.capture_sequence,
        capture_time_ns=ref.capture_time_ns,
        pose_revision=pose.pose_revision,
        parent_frame=pose.pose.parent_frame,
        child_frame=pose.pose.child_frame,
        tracking=pose.tracking.value,
        availability_time_ns=pose.availability_time_ns,
        source_event_id=pose.metadata.event_id,
        record_json=pose.model_dump_json(),
    )
    session.add(row)
    session.flush()
    return row


def _link(session: Session, run_id: UUID, label: str, slam: SlamRun) -> None:
    event = slam.link_records[label]
    exists = session.scalar(
        select(MemoryFrameLink.link_id).where(
            MemoryFrameLink.run_id == run_id,
            MemoryFrameLink.source_event_id == event.metadata.event_id,
        )
    )
    if exists is not None:
        return
    session.add(
        MemoryFrameLink(
            link_id=uuid4(),
            run_id=run_id,
            uav_id=event.session.uav_id,
            estimator_instance_id=event.session.estimator_instance_id,
            map_session_id=event.session.map_session_id,
            parent_frame=event.rebase.parent_frame,
            child_frame=event.rebase.child_frame,
            availability_time_ns=event.metadata.simulation_time_ns or 0,
            source_event_id=event.metadata.event_id,
            record_json=event.model_dump_json(),
        )
    )
    session.flush()


def _ref(artifact: Artifact) -> ArtifactRef:
    return ArtifactRef(
        path=artifact.path, sha256="sha256:" + artifact.sha256, media_type=artifact.media_type
    )


def _observation(
    session: Session,
    draft: _Draft,
    *,
    run_id: UUID,
    data_dir: Path,
    sequence: int,
    calibration_artifact: Artifact,
    calibration_sha256: str,
    pose_row: MemoryCapturePose | None,
    anchors: list[dict],
    now: datetime,
) -> tuple[Observation, ObservationRecord]:
    s = draft.sighting
    refs: dict[str, Artifact] = {}
    for name, path in draft.stored.items():
        source: SourceFile = {
            "left": s.left_image,
            "right": s.right_image,
            "disparity": s.disparity,
        }[name]
        refs[name] = store.reference(
            session, path, data_dir=data_dir, run_id=run_id, media_type=source.media_type
        )
    observation = Observation(
        metadata=EventMetadata(
            schema_version=1,
            event_id=uuid4(),
            run_id=run_id,
            producer_id=f"{s.uav_id}/{PRODUCER}",
            sequence=sequence,
            simulation_time_ns=s.capture_time_ns,
            recorded_at=now,
        ),
        observation_id=uuid4(),
        uav_id=s.uav_id,
        capture_time_ns=s.capture_time_ns,
        left_image=_ref(refs["left"]),
        right_image=_ref(refs["right"]) if "right" in refs else None,
        image_width_px=s.image_width_px,
        image_height_px=s.image_height_px,
        calibration_sha256=calibration_sha256,
        camera_frame=s.camera_frame,
        detection=s.detection,
        depth=s.depth,
        capture_pose=draft.pose.capture_pose if draft.pose is not None else None,
    )
    evidence = {
        **s.evidence,
        "capture_pose_anchors": anchors,
        "depth_outcome": "resolved" if s.depth_pixel else (s.depth_reason or "unresolved"),
        "disparity": _ref(refs["disparity"]).model_dump() if "disparity" in refs else None,
        "calibration": _ref(calibration_artifact).model_dump(),
    }
    row = ObservationRecord(
        observation_id=observation.observation_id,
        run_id=run_id,
        uav_id=s.uav_id,
        capture_time_ns=s.capture_time_ns,
        detection_candidate_id=s.candidate_id,
        left_artifact_id=refs["left"].artifact_id,
        right_artifact_id=refs["right"].artifact_id if "right" in refs else None,
        disparity_artifact_id=refs["disparity"].artifact_id if "disparity" in refs else None,
        calibration_artifact_id=calibration_artifact.artifact_id,
        capture_pose_id=pose_row.capture_pose_id if pose_row else None,
        observation_json=observation.model_dump_json(),
        evidence_json=json.dumps(evidence, sort_keys=True, default=str),
        recorded_at=now,
    )
    session.add(row)
    session.flush()
    return observation, row


def _estimate(
    session: Session,
    draft: _Draft,
    observation: Observation,
    revision: int,
    pose_row: MemoryCapturePose | None,
    alignment_row: MemoryAlignment,
    slam: SlamRun,
    now: datetime,
) -> ObservationEstimateRecord:
    p = draft.projection
    resolved = p.status == "resolved"
    estimate = ObservationEstimate(
        estimate_id=uuid4(),
        observation_id=observation.observation_id,
        memory_revision=revision,
        status=p.status,
        position=Position(
            frame_id="mission_enu",
            east_m=p.position_enu[0],
            north_m=p.position_enu[1],
            up_m=p.position_enu[2],
        )
        if resolved
        else None,
        unresolved_reason=p.reason,
        capture_pose=observation.capture_pose,
        pose_revision=draft.pose.pose_revision if draft.pose is not None else None,
        alignment_revision=draft.alignment.revision if draft.alignment.aligned else None,
        availability_time_ns=p.availability_time_ns,
    )
    row = ObservationEstimateRecord(
        estimate_id=estimate.estimate_id,
        observation_id=observation.observation_id,
        run_id=observation.metadata.run_id,
        memory_revision=revision,
        status=estimate.status,
        east_m=estimate.position.east_m if estimate.position else None,
        north_m=estimate.position.north_m if estimate.position else None,
        up_m=estimate.position.up_m if estimate.position else None,
        unresolved_reason=estimate.unresolved_reason.value if estimate.unresolved_reason else None,
        capture_pose_id=pose_row.capture_pose_id if pose_row else None,
        alignment_id=alignment_row.alignment_id,
        availability_time_ns=estimate.availability_time_ns,
        supersedes_estimate_id=None,
        projection_rule=RULE,
        estimate_json=estimate.model_dump_json(),
        provenance_json=json.dumps(
            {
                **p.provenance(),
                "estimator": {
                    "uav_id": slam.uav_id,
                    "estimator_instance_id": slam.estimator_instance_id,
                    "pipeline": slam.declaration.pipeline,
                },
                "alignment": {
                    "version": draft.alignment.revision,
                    "caused_by_revision": draft.alignment.caused_by_revision,
                    "caused_by_batch_id": draft.alignment.caused_by_batch_id,
                    "content_sha256": draft.alignment.content_sha256,
                    "status": draft.alignment.status,
                    "map_session_id": draft.alignment.map_session_id,
                    "map_frame": draft.alignment.map_frame,
                    "frozen_at_ns": draft.alignment.frozen_at_ns,
                },
            },
            sort_keys=True,
        ),
        recorded_at=now,
    )
    session.add(row)
    session.flush()
    return row
