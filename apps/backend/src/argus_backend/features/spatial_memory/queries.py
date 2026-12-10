"""Read sightings back and check that every record still matches its stored files (#92)."""

import json
from pathlib import Path
from uuid import UUID

from argus_backend.features.runs.models import Artifact
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.annotations import annotation_states
from argus_backend.features.spatial_memory.models import (
    CropCaptureRecord,
    MemoryAlignment,
    MemoryCapturePose,
    MemoryFrameLink,
    MemoryRevision,
    ObservationEstimateRecord,
    ObservationRecord,
)
from argus_contracts.observations import Observation, ObservationEstimate
from sqlalchemy import select
from sqlalchemy.orm import Session


def list_observations(session: Session, run_id: UUID) -> list[dict]:
    """Each sighting of the run with its latest estimate (by memory revision)."""

    out = []
    for row in session.scalars(
        select(ObservationRecord)
        .where(ObservationRecord.run_id == run_id)
        .order_by(ObservationRecord.capture_time_ns, ObservationRecord.observation_id)
    ):
        latest = session.scalars(
            select(ObservationEstimateRecord)
            .where(ObservationEstimateRecord.observation_id == row.observation_id)
            .order_by(ObservationEstimateRecord.memory_revision.desc())
        ).first()
        observation = Observation.model_validate_json(row.observation_json)
        out.append(
            {
                "observation_id": str(row.observation_id),
                "capture_time_ns": row.capture_time_ns,
                "confidence": observation.detection.confidence,
                "depth_m": observation.depth.depth_m,
                "status": latest.status if latest else None,
                "unresolved_reason": latest.unresolved_reason if latest else None,
                "all_reasons": json.loads(latest.provenance_json)["reasons"] if latest else None,
                "localization": json.loads(latest.provenance_json)["localization"]
                if latest
                else None,
                "position_enu": [latest.east_m, latest.north_m, latest.up_m]
                if latest and latest.status == "resolved"
                else None,
                "memory_revision": latest.memory_revision if latest else None,
            }
        )
    return out


def show_observation(session: Session, observation_id: UUID) -> dict:
    """The full trace of one sighting: evidence, artifacts, pose, alignment and estimates."""

    row = session.get(ObservationRecord, observation_id)
    if row is None:
        raise KeyError(f"no observation {observation_id}")

    def artifact(artifact_id: UUID | None) -> dict | None:
        if artifact_id is None:
            return None
        a = session.get(Artifact, artifact_id)
        return {
            "artifact_id": str(a.artifact_id),
            "path": a.path,
            "sha256": "sha256:" + a.sha256,
            "size_bytes": a.size_bytes,
            "media_type": a.media_type,
        }

    pose = session.get(MemoryCapturePose, row.capture_pose_id) if row.capture_pose_id else None
    estimates = []
    for e in session.scalars(
        select(ObservationEstimateRecord)
        .where(ObservationEstimateRecord.observation_id == observation_id)
        .order_by(ObservationEstimateRecord.memory_revision)
    ):
        alignment = session.get(MemoryAlignment, e.alignment_id) if e.alignment_id else None
        provenance = json.loads(e.provenance_json)
        links = [
            json.loads(link.record_json)
            for link in session.scalars(
                select(MemoryFrameLink).where(
                    MemoryFrameLink.run_id == row.run_id,
                    MemoryFrameLink.source_event_id.in_(
                        [
                            UUID(label.split(":", 1)[1])
                            for label in provenance.get("links_used", [])
                            if label.startswith("rebase:")
                        ]
                    ),
                )
            )
        ]
        estimates.append(
            {
                "estimate": ObservationEstimate.model_validate_json(e.estimate_json).model_dump(
                    mode="json"
                ),
                "projection_rule": e.projection_rule,
                "provenance": provenance,
                "alignment": json.loads(alignment.record_json) | {"status": alignment.status}
                if alignment
                else None,
                "rebase_links": links,
            }
        )
    crops = [
        json.loads(c.crop_capture_json)
        for c in session.scalars(
            select(CropCaptureRecord).where(CropCaptureRecord.observation_id == observation_id)
        )
    ]
    return {
        "observation": json.loads(row.observation_json),
        "evidence": json.loads(row.evidence_json),
        "artifacts": {
            "left_image": artifact(row.left_artifact_id),
            "right_image": artifact(row.right_artifact_id),
            "disparity": artifact(row.disparity_artifact_id),
            "calibration": artifact(row.calibration_artifact_id),
        },
        "capture_pose": json.loads(pose.record_json) if pose else None,
        "estimates": estimates,
        "crop_captures": crops,
        "annotations": annotation_states(session, observation_id),
    }


def verify(session: Session, data_dir: Path, run_id: UUID) -> dict:
    """Every sighting's records parse as contracts and every referenced file is intact."""

    problems: list[str] = []
    referenced: set[str] = set()
    counts = {"observations": 0, "estimates": 0, "artifacts_checked": 0}
    seen_artifacts: set[UUID] = set()
    for row in session.scalars(select(ObservationRecord).where(ObservationRecord.run_id == run_id)):
        counts["observations"] += 1
        observation = Observation.model_validate_json(row.observation_json)
        if observation.observation_id != row.observation_id:
            problems.append(f"{row.observation_id}: contract ID differs from the row")
        for column, ref in (
            ("left_artifact_id", observation.left_image),
            ("right_artifact_id", observation.right_image),
        ):
            artifact_id = getattr(row, column)
            if (artifact_id is None) != (ref is None):
                problems.append(f"{row.observation_id}: {column} disagrees with the contract")
                continue
            if artifact_id is not None:
                a = session.get(Artifact, artifact_id)
                if (a.path, "sha256:" + a.sha256) != (ref.path, ref.sha256):
                    problems.append(f"{row.observation_id}: {column} is not the contract's file")
        estimates = list(
            session.scalars(
                select(ObservationEstimateRecord).where(
                    ObservationEstimateRecord.observation_id == row.observation_id
                )
            )
        )
        if not estimates:
            problems.append(f"{row.observation_id}: no estimate")
        for e in estimates:
            counts["estimates"] += 1
            estimate = ObservationEstimate.model_validate_json(e.estimate_json)
            if estimate.observation_id != row.observation_id:
                problems.append(f"{e.estimate_id}: estimate of another observation")
        for artifact_id in (
            row.left_artifact_id,
            row.right_artifact_id,
            row.disparity_artifact_id,
            row.calibration_artifact_id,
        ):
            if artifact_id is not None:
                seen_artifacts.add(artifact_id)
    for c in session.scalars(
        select(CropCaptureRecord).join(ObservationRecord).where(ObservationRecord.run_id == run_id)
    ):
        seen_artifacts.update((c.crop_artifact_id, c.context_artifact_id))
    for artifact_id in sorted(seen_artifacts, key=str):
        a = session.get(Artifact, artifact_id)
        referenced.add(a.path)
        counts["artifacts_checked"] += 1
        problem = store.check(data_dir, a)
        if problem:
            problems.append(problem)
    revisions = list(
        session.scalars(
            select(MemoryRevision.revision)
            .where(MemoryRevision.run_id == run_id)
            .order_by(MemoryRevision.revision)
        )
    )
    if revisions != list(range(1, len(revisions) + 1)):
        problems.append(f"memory revisions are not contiguous: {revisions}")
    all_paths = {a.path for a in session.scalars(select(Artifact).where(Artifact.run_id == run_id))}
    return {
        "run_id": str(run_id),
        **counts,
        "memory_revisions": revisions,
        "problems": problems,
        "orphan_files": store.orphans(data_dir, run_id, all_paths | referenced),
        "consistent": not problems,
    }
