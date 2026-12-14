"""Record sightings with their evidence and publish their first estimates (#92).

One ingest is one memory revision, written in one unit of work: the artifacts the sightings
reference, the pose samples, rebase links and frozen alignment the projection used, each
immutable ``Observation``, its first ``ObservationEstimate`` and the run events
``ObservationRecorded``/``MemoryRevisionPublished``. Re-reading the same folders adds nothing
(a sighting is unique per run and detector region), so an ingest can be repeated after a
crash or while a run is still producing output.

Every candidate is recorded at once, before and independently of any semantic annotation.
The estimate uses the capture-time pose sample as the estimator published it; later
historical corrections are #102 (they add estimates under new memory revisions). A run with
no SLAM (#190) has no position source: its sightings are recorded unplaced
(``no_position_source``), and its airborne gate reads the executor's own PX4 local-position
log instead of the SLAM adapter's references.

Live synchronization (#95) records the same sightings during the flight under the same
identities (:func:`observation_identity`), so this ingest recognises them as repeats. A live
sighting recorded before its depth gets that depth here as a depth update and a new estimate
version, exactly as if it had arrived live (:mod:`depth_updates`).
"""

import dataclasses
import hashlib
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
    unplaced,
)
from argus_backend.features.spatial_memory.sources import (
    LOCAL_POSITION_LOG,
    PENDING_DEPTH,
    REFERENCES_LOG,
    AirborneWindow,
    SlamRun,
    SourceError,
    SourceFile,
    read_airborne_window,
    read_calibration,
    read_local_position_window,
    read_sightings,
    read_slam_run,
)
from argus_backend.infrastructure.database import Database, lock_for_write
from argus_contracts.common import Position
from argus_contracts.metadata import EventMetadata
from argus_contracts.observations import (
    ArtifactRef,
    CapturePoseRef,
    Observation,
    ObservationEstimate,
    PoseSample,
    UnresolvedReason,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

PRODUCER = "spatial-memory-ingest"


def observation_identity(run_id: UUID, candidate_id: UUID) -> UUID:
    """The sighting ID of one detector region in one run, the same on every path (#95).

    Live synchronization and the after-flight ingest both derive it, so whichever records a
    region second finds the first one's sighting. Deterministic, in the version-4 layout the
    contract requires.
    """

    digest = hashlib.sha256(f"argus-observation/v1/{run_id}/{candidate_id}".encode()).digest()
    return UUID(bytes=digest[:16], version=4)


@dataclass(frozen=True)
class IngestInputs:
    detection_run: Path
    depth_run: Path
    slam_run: Path | None = None
    """``None``: the run had no SLAM (#190), so its sightings are recorded unplaced."""
    calibration: Path | None = None
    """Default: the calibration file the depth run names (its hash must match the records)."""
    airborne_gate: bool = True
    """Record only candidates captured airborne (owner, #92). Off only on request, and then
    recorded as not applied."""
    local_position: Path | None = None
    """The executor's PX4 local-position log (``px4-local-position.jsonl``, #190): the airborne
    gate's source when given; otherwise the SLAM run's references. Never a capture pose."""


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
    depth_joined: int = 0
    """Live sightings recorded before their depth (#95) whose depth this ingest joined."""
    depth_already_joined: int = 0

    def summary(self) -> dict:
        return {
            "run_id": str(self.run_id),
            "memory_revision": self.memory_revision,
            "observations_added": self.observations_added,
            "already_recorded": self.already_recorded,
            "depth_joined": self.depth_joined,
            "depth_already_joined": self.depth_already_joined,
            "excluded_not_airborne": dict(self.excluded),
            "resolved": self.resolved,
            "unresolved": dict(self.unresolved),
        }


@dataclass
class _Draft:
    sighting: object
    pose: PoseSample | None
    projection: Projection
    alignment: Alignment | None
    stored: dict[str, Path] = field(default_factory=dict)


def _airborne_window(inputs: IngestInputs) -> AirborneWindow | None:
    """#92's gate from the executor's PX4 log, else the SLAM run's references (``None``: off)."""

    if not inputs.airborne_gate:
        return None
    if inputs.local_position is not None:
        window = read_local_position_window(inputs.local_position)
        where = f"{inputs.local_position} has no PX4 local-position samples"
    elif inputs.slam_run is not None:
        window = read_airborne_window(inputs.slam_run)
        where = f"{inputs.slam_run} has no PX4 local-position references ({REFERENCES_LOG})"
    else:
        raise SourceError(
            "no SLAM run and no PX4 local-position log to decide the airborne window: pass the "
            f"executor's {LOCAL_POSITION_LOG} (--local-position), or --no-airborne-gate to "
            "record every candidate"
        )
    if window.status == "no_references":
        raise SourceError(
            f"{where} to decide the airborne window; pass --no-airborne-gate to record every "
            "candidate"
        )
    return window


def ingest(
    database: Database, data_dir: Path, inputs: IngestInputs, *, run_id: UUID | None = None
) -> IngestResult:
    sightings, provenance = read_sightings(inputs.detection_run, inputs.depth_run)
    slam = read_slam_run(inputs.slam_run) if inputs.slam_run is not None else None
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
        if slam is not None and sighting.uav_id != slam.uav_id:
            raise SourceError(
                f"sighting UAV {sighting.uav_id} is not the estimator's {slam.uav_id}"
            )

    window = _airborne_window(inputs)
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
        _check_position_source(session, run.run_id, {s.uav_id for s in sightings}, slam)
        known = _recorded(session, run.run_id)
    result = IngestResult(run_id=run.run_id, memory_revision=None)
    result.excluded.update(e["reason"] for e in excluded_candidates)
    drafts = []
    joins = []
    for sighting in sightings:
        if sighting.candidate_id in known:
            result.already_recorded += 1
            if known[sighting.candidate_id] and sighting.depth_reason != "no_depth_record":
                joins.append(sighting)  # a live sighting still waiting for this depth
            continue
        pose = slam.pose_at(sighting.capture_time_ns) if slam is not None else None
        # The alignment version in effect when the estimate could first exist.
        alignment = (
            slam.alignment_at(
                pose.availability_time_ns if pose is not None else sighting.capture_time_ns
            )
            if slam is not None
            else None
        )
        try:
            if slam is None:
                projection = unplaced(
                    capture_time_ns=sighting.capture_time_ns,
                    camera_frame=sighting.camera_frame,
                    depth=sighting.depth_pixel,
                    calibration=calibration,
                )
            else:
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
    if not drafts and not joins:
        return result

    # Files first (atomic, content-addressed), then one transaction that references them.
    calibration_stored = store.store_copy(
        calibration_file.path, calibration_file.sha256, data_dir, run.run_id
    )
    for draft in drafts:
        draft.stored = _store_files(draft.sighting, data_dir, run.run_id)
    join_files = {s.candidate_id: _store_files(s, data_dir, run.run_id) for s in joins}

    inputs_json = {
        **provenance,
        "slam_run": {
            "path": str(slam.path),
            "uav_id": slam.uav_id,
            "estimator_instance_id": slam.estimator_instance_id,
            "pipeline": slam.declaration.pipeline,
            "alignment_versions": {a.revision: a.content_sha256 for a in slam.alignments},
        }
        if slam is not None
        else None,
        "position_source": "slam" if slam is not None else "none",
        "calibration": {"path": str(calibration_file.path), "sha256": calibration.sha256},
        "projection_rule": RULE,
        "airborne_window": gate,
    }
    from argus_backend.features.spatial_memory.depth_updates import join_depth

    with database.unit_of_work() as session:
        lock_for_write(session)
        run = _run(session, run.run_id)
        recorded = _recorded(session, run.run_id)
        drafts = [d for d in drafts if d.sighting.candidate_id not in recorded]
        joins = [s for s in joins if recorded.get(s.candidate_id)]
        result.already_recorded = len(sightings) - len(drafts)
        if not drafts and not joins:
            return result
        revision = next_memory_revision(session, run.run_id)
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
            a.revision: record_alignment(session, run.run_id, slam, a, now)
            for a in (slam.alignments if slam is not None else [])
        }
        for draft in drafts:
            pose_row = record_pose(session, run.run_id, draft.pose)
            for label in draft.projection.links_used:
                if slam is not None and label in slam.link_records:
                    record_link(session, run.run_id, label, slam)
            observation, row = record_observation(
                session,
                draft.sighting,
                draft.pose,
                stored=draft.stored,
                run_id=run.run_id,
                data_dir=data_dir,
                sequence=sequence,
                calibration_artifact=calibration_artifact,
                calibration_sha256=calibration.sha256,
                pose_row=pose_row,
                anchors=slam.anchors_of(draft.pose) if slam is not None else [],
                now=now,
            )
            sequence += 1
            estimate = write_estimate(
                session,
                observation=observation,
                projection=draft.projection,
                pose=draft.pose,
                alignment=draft.alignment,
                revision=revision,
                pose_row=pose_row,
                alignment_row=alignment_rows[draft.alignment.revision]
                if draft.alignment is not None
                else None,
                slam=slam,
                now=now,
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
                    "source": "ingest",
                },
            )
            result.observations_added += 1
            result.observation_ids.append(observation.observation_id)
            if estimate.status == "resolved":
                result.resolved += 1
            else:
                result.unresolved[estimate.unresolved_reason] += 1
        for sighting in joins:
            files = join_files[sighting.candidate_id]
            outcome = join_depth(
                session,
                data_dir,
                row=session.get(
                    ObservationRecord, observation_identity(run.run_id, sighting.candidate_id)
                ),
                depth=_depth_record(sighting),
                right=files.get("right"),
                disparity=files.get("disparity"),
                source="ingest",
                revision=revision,
                slam=slam,
                calibration=calibration,
                now=now,
            )
            if outcome.joined:
                result.depth_joined += 1
            else:
                result.depth_already_joined += 1
        estimates = result.observations_added + result.depth_joined
        if not estimates:
            return result
        session.add(
            MemoryRevision(
                revision_id=uuid4(),
                run_id=run.run_id,
                revision=revision,
                cause="observations recorded"
                if result.observations_added
                else "depth joined to live sightings",
                observations_added=result.observations_added,
                estimates_added=estimates,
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


def _check_position_source(
    session: Session, run_id: UUID, uav_ids: set[str], slam: SlamRun | None
) -> None:
    """Refuse an ingest whose SLAM choice contradicts the run's live sync (#190).

    Without ``--slam`` a SLAM run's new sightings would claim ``no_position_source`` and its
    live sightings' depth would supersede their placed estimates with unplaced ones; with
    ``--slam`` a run synced with no SLAM would mix placed and unplaced sightings. Each UAV's
    live stream says which it was, read as live sync reads it.
    """

    from argus_backend.features.spatial_memory.models import SyncStream

    for uav_id, config_json in session.execute(
        select(SyncStream.uav_id, SyncStream.config_json).where(SyncStream.run_id == run_id)
    ):
        if uav_id not in uav_ids or not config_json:
            continue
        sources = json.loads(config_json).get("sources")
        followed_slam = not (isinstance(sources, dict) and sources.get("slam") is None)
        if followed_slam and slam is None:
            raise SourceError(
                f"run {run_id}: {uav_id}'s live sync followed a SLAM run; pass its --slam, or "
                "its sightings would be recorded with no position source"
            )
        if not followed_slam and slam is not None:
            raise SourceError(
                f"run {run_id}: {uav_id}'s live sync followed no SLAM run (#190); leave --slam "
                "out, so its sightings stay unplaced (no_position_source) like the live ones"
            )


def _recorded(session: Session, run_id: UUID) -> dict[UUID, bool]:
    """The run's recorded detector regions, each with whether its depth is still pending."""

    out = {}
    for candidate, method in session.execute(
        select(ObservationRecord.detection_candidate_id, ObservationRecord.observation_json).where(
            ObservationRecord.run_id == run_id
        )
    ):
        pending = Observation.model_validate_json(method).depth.method_version == PENDING_DEPTH
        out[candidate] = pending and not _has_depth_update(session, run_id, candidate)
    return out


def _has_depth_update(session: Session, run_id: UUID, candidate_id: UUID) -> bool:
    from argus_backend.features.spatial_memory.models import ObservationDepthUpdate

    return (
        session.scalar(
            select(ObservationDepthUpdate.update_id).where(
                ObservationDepthUpdate.observation_id == observation_identity(run_id, candidate_id)
            )
        )
        is not None
    )


def _store_files(sighting, data_dir: Path, run_id: UUID) -> dict[str, Path]:
    stored = {}
    for name, source in (
        ("left", sighting.left_image),
        ("right", sighting.right_image),
        ("disparity", sighting.disparity),
    ):
        if source is not None:
            stored[name] = store.store_copy(source.path, source.sha256, data_dir, run_id)
    return stored


def _depth_record(sighting) -> dict:
    """The depth stage's record of a sighting, as live synchronization carries it."""

    evidence = sighting.evidence["depth"]
    return {
        "candidate_id": str(sighting.candidate_id),
        "capture_time_ns": sighting.capture_time_ns,
        "detection": sighting.detection.model_dump(mode="json"),
        "left_image": {"sha256": sighting.left_image.sha256},
        "right_image": _file_ref(sighting.right_image),
        "disparity": _file_ref(sighting.disparity),
        "calibration_sha256": sighting.calibration_sha256,
        "depth_evidence": sighting.depth.model_dump(mode="json"),
        "run_id": evidence["run_id"],
        "config_id": evidence["config_id"],
        "config_sha256": evidence["config_sha256"],
        "sample": evidence["sample"],
        "point_body": evidence.get("point_body"),
    }


def _file_ref(source: SourceFile | None) -> dict | None:
    if source is None:
        return None
    return {"sha256": source.sha256, "media_type": source.media_type}


def next_memory_revision(session: Session, run_id: UUID) -> int:
    return (
        session.scalar(
            select(func.max(MemoryRevision.revision)).where(MemoryRevision.run_id == run_id)
        )
        or 0
    ) + 1


def _run(session: Session, run_id: UUID | None) -> Run:
    if run_id is None:
        return require_active_run(session)
    run = session.get(Run, run_id)
    if run is None:
        raise SourceError(f"no run {run_id}")
    return run


def record_alignment(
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


def record_pose(
    session: Session, run_id: UUID, pose: PoseSample | None
) -> MemoryCapturePose | None:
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


def record_link(session: Session, run_id: UUID, label: str, slam: SlamRun) -> None:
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


def record_observation(
    session: Session,
    s,
    pose: PoseSample | None,
    *,
    stored: dict[str, Path],
    run_id: UUID,
    data_dir: Path,
    sequence: int,
    calibration_artifact: Artifact,
    calibration_sha256: str,
    pose_row: MemoryCapturePose | None,
    anchors: list[dict],
    now: datetime,
    producer: str = PRODUCER,
    extra_evidence: dict | None = None,
) -> tuple[Observation, ObservationRecord]:
    """One sighting's immutable evidence, under its shared identity."""

    refs: dict[str, Artifact] = {}
    for name, path in stored.items():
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
            producer_id=f"{s.uav_id}/{producer}",
            sequence=sequence,
            simulation_time_ns=s.capture_time_ns,
            recorded_at=now,
        ),
        observation_id=observation_identity(run_id, s.candidate_id),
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
        capture_pose=pose.capture_pose if pose is not None else None,
    )
    pixel_outcome = "resolved" if s.depth_pixel else (s.depth_reason or "unresolved")
    evidence = {
        **s.evidence,
        "capture_pose_anchors": anchors,
        "depth_outcome": pixel_outcome,
        "disparity": _ref(refs["disparity"]).model_dump() if "disparity" in refs else None,
        "calibration": _ref(calibration_artifact).model_dump(),
        **(extra_evidence or {}),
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


def write_estimate(
    session: Session,
    *,
    observation: Observation,
    projection: Projection,
    pose: PoseSample | None,
    alignment: Alignment | None,
    revision: int,
    pose_row: MemoryCapturePose | None,
    alignment_row: MemoryAlignment | None,
    slam: SlamRun | None,
    now: datetime,
    supersedes: ObservationEstimateRecord | None = None,
    supersession_reason: str | None = None,
    extra_provenance: dict | None = None,
) -> ObservationEstimateRecord:
    """One location estimate of a sighting under ``revision``. A later estimate names the one
    it supersedes; nothing earlier is edited. ``slam`` is ``None`` in a run with no position
    source (#190)."""

    p = projection
    resolved = p.status == "resolved"
    capture_pose: CapturePoseRef | None = pose.capture_pose if pose is not None else None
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
        capture_pose=capture_pose,
        pose_revision=pose.pose_revision if pose is not None else None,
        alignment_revision=alignment.revision
        if alignment is not None and alignment.aligned
        else None,
        availability_time_ns=p.availability_time_ns,
        supersedes_estimate_id=supersedes.estimate_id if supersedes else None,
        supersession_reason=supersession_reason if supersedes else None,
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
        alignment_id=alignment_row.alignment_id if alignment_row else None,
        availability_time_ns=estimate.availability_time_ns,
        supersedes_estimate_id=estimate.supersedes_estimate_id,
        projection_rule=RULE,
        estimate_json=estimate.model_dump_json(),
        provenance_json=json.dumps(
            {
                **p.provenance(),
                "estimator": {
                    "uav_id": slam.uav_id,
                    "estimator_instance_id": slam.estimator_instance_id,
                    "pipeline": slam.declaration.pipeline,
                }
                if slam is not None
                else None,
                "alignment": {
                    "version": alignment.revision,
                    "caused_by_revision": alignment.caused_by_revision,
                    "caused_by_batch_id": alignment.caused_by_batch_id,
                    "content_sha256": alignment.content_sha256,
                    "status": alignment.status,
                    "map_session_id": alignment.map_session_id,
                    "map_frame": alignment.map_frame,
                    "frozen_at_ns": alignment.frozen_at_ns,
                }
                if alignment is not None
                else None,
                **(extra_provenance or {}),
            },
            sort_keys=True,
        ),
        recorded_at=now,
    )
    session.add(row)
    session.flush()
    return row


def pending_depth(projection: Projection) -> Projection:
    """The projection of a sighting whose depth has not been judged yet (#95): its depth is
    pending, not unavailable."""

    reasons = tuple(
        UnresolvedReason.DEPTH_PENDING if r is UnresolvedReason.DEPTH_UNAVAILABLE else r
        for r in projection.reasons
    )
    return dataclasses.replace(projection, reasons=reasons)
