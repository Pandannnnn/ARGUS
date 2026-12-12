"""Read sightings and annotations back, and check every record against its stored files.

Sightings and their trace are #92's; the annotation views (every request's states, the
sightings list with their latest description and the picture) are #94's. A depth joined after
the sighting (#95) is part of its trace, its read-back and its check.
"""

import json
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from argus_backend.features.runs.models import Artifact
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.annotations import annotation_states, model_label
from argus_backend.features.spatial_memory.models import (
    CropCaptureRecord,
    FrameAnnotationRecord,
    FrameCaptureRecord,
    MemoryAlignment,
    MemoryCapturePose,
    MemoryFrameLink,
    MemoryRevision,
    ObservationDepthUpdate,
    ObservationEstimateRecord,
    ObservationRecord,
    SemanticAnnotationRecord,
    SyncArtifact,
)
from argus_backend.features.spatial_memory.sources import NO_DEPTH, PENDING_DEPTH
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
        depth, depth_m = depth_state(session, row, observation)
        out.append(
            {
                "observation_id": str(row.observation_id),
                "capture_time_ns": row.capture_time_ns,
                "confidence": observation.detection.confidence,
                "depth": depth,
                "depth_m": depth_m,
                "source": "live-sync" if "sync" in json.loads(row.evidence_json) else "ingest",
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


def depth_state(session: Session, row, observation: Observation) -> tuple[str, float | None]:
    """``pending``, ``joined`` (a later depth update, #95), ``recorded`` or ``none``, and the
    depth in metres when there is one."""

    method = observation.depth.method_version
    if method == PENDING_DEPTH:
        update = _update(session, row.observation_id)
        if update is None:
            return "pending", None
        evidence = json.loads(update.depth_json)["identity"]["depth_evidence"]
        return "joined", evidence.get("depth_m")
    if method == NO_DEPTH:
        return "none", None
    return "recorded", observation.depth.depth_m


def _update(session: Session, observation_id: UUID) -> ObservationDepthUpdate | None:
    return session.scalars(
        select(ObservationDepthUpdate).where(
            ObservationDepthUpdate.observation_id == observation_id
        )
    ).one_or_none()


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
    update = _update(session, observation_id)
    return {
        "observation": json.loads(row.observation_json),
        "evidence": json.loads(row.evidence_json),
        "artifacts": {
            "left_image": artifact(row.left_artifact_id),
            "right_image": artifact(row.right_artifact_id),
            "disparity": artifact(row.disparity_artifact_id),
            "calibration": artifact(row.calibration_artifact_id),
        },
        "depth_update": {
            "update_id": str(update.update_id),
            "source": update.source,
            "recorded_at": update.recorded_at.isoformat(),
            "depth": json.loads(update.depth_json),
            "right_image": artifact(update.right_artifact_id),
            "disparity": artifact(update.disparity_artifact_id),
        }
        if update
        else None,
        "capture_pose": json.loads(pose.record_json) if pose else None,
        "estimates": estimates,
        "crop_captures": crops,
        "annotations": annotation_states(session, observation_id),
    }


def verify(session: Session, data_dir: Path, run_id: UUID) -> dict:
    """Every sighting's records parse as contracts and every referenced file is intact."""

    problems: list[str] = []
    referenced: set[str] = set()
    counts = {
        "observations": 0,
        "estimates": 0,
        "depth_updates": 0,
        "frame_captures": 0,
        "artifacts_checked": 0,
    }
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
        update = _update(session, row.observation_id)
        if update is not None:
            counts["depth_updates"] += 1
            identity = json.loads(update.depth_json)["identity"]
            for artifact_id, wanted in (
                (update.right_artifact_id, identity["right_sha256"]),
                (update.disparity_artifact_id, identity["disparity_sha256"]),
            ):
                if (artifact_id is None) != (wanted is None):
                    problems.append(f"{row.observation_id}: depth update file missing")
                elif artifact_id is not None:
                    seen_artifacts.add(artifact_id)
                    if "sha256:" + session.get(Artifact, artifact_id).sha256 != wanted:
                        problems.append(f"{row.observation_id}: depth update file differs")
    for c in session.scalars(
        select(CropCaptureRecord).join(ObservationRecord).where(ObservationRecord.run_id == run_id)
    ):
        seen_artifacts.update((c.crop_artifact_id, c.context_artifact_id))
    for f in session.scalars(select(FrameCaptureRecord).where(FrameCaptureRecord.run_id == run_id)):
        counts["frame_captures"] += 1
        seen_artifacts.update((f.frame_artifact_id, f.crop_artifact_id, f.context_artifact_id))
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
    # Files received by live synchronization (#95) for regions that never became sightings
    # (before takeoff, after landing): durably received evidence, not orphans.
    received = set(session.scalars(select(SyncArtifact.path).where(SyncArtifact.run_id == run_id)))
    counts["received_files_unreferenced"] = len(received - all_paths - referenced)
    return {
        "run_id": str(run_id),
        **counts,
        "memory_revisions": revisions,
        "problems": problems,
        "orphan_files": store.orphans(data_dir, run_id, all_paths | referenced | received),
        "consistent": not problems,
    }


def _chains(rows) -> dict[UUID, list]:
    """Annotation states grouped by annotation, each in state order."""

    chains: dict[UUID, list] = {}
    for row in sorted(rows, key=lambda r: (r.annotation_id, r.state_index)):
        chains.setdefault(row.annotation_id, []).append(row)
    return chains


def _annotation_view(chain: list, kind: str) -> dict:
    states = [json.loads(r.annotation_json) for r in chain]
    latest = states[-1]
    return {
        "annotation_id": latest["annotation_id"],
        "capture_id": latest["capture_id"],
        "kind": kind,
        "status": latest["status"],
        "reason": latest.get("reason"),
        "answer": latest.get("structured"),
        "raw_output": latest.get("raw_output"),
        "model": latest["model"],
        "model_revision": latest["model_revision"],
        "admitted": latest.get("admitted", False),
        "model_label": model_label(latest, chain[-1].model_label),
        "requested_at": latest["requested_at"],
        "finished_at": latest.get("finished_at"),
        "states": [
            {"status": s["status"], "recorded_at": r.recorded_at.isoformat()}
            for s, r in zip(states, chain, strict=True)
        ],
    }


def annotation_views(
    session: Session, run_id: UUID, *, kind: str | None = None, status: str | None = None
) -> list[dict]:
    """Every annotation of the run (sightings and periodic frames) with its latest state and
    the states before it, by capture time."""

    out = []
    sighting_rows = session.scalars(
        select(SemanticAnnotationRecord)
        .join(ObservationRecord)
        .where(ObservationRecord.run_id == run_id)
    )
    for chain in _chains(sighting_rows).values():
        capture = session.get(CropCaptureRecord, chain[0].capture_id)
        observation = session.get(ObservationRecord, chain[0].observation_id)
        # The request's own kind (#162: after_landing shares its first sighting's capture).
        request_kind = chain[0].request_kind or json.loads(capture.crop_capture_json)["selection"]
        view = _annotation_view(chain, request_kind)
        view |= {
            "uav_id": observation.uav_id,
            "capture_time_ns": observation.capture_time_ns,
            "observation_id": str(observation.observation_id),
            "image_id": json.loads(observation.evidence_json).get("image_id"),
        }
        out.append(view)
    for chain in _chains(
        session.scalars(select(FrameAnnotationRecord).where(FrameAnnotationRecord.run_id == run_id))
    ).values():
        frame = session.get(FrameCaptureRecord, chain[0].capture_id)
        view = _annotation_view(chain, "periodic")
        view |= {
            "uav_id": frame.uav_id,
            "capture_time_ns": frame.capture_time_ns,
            "observation_id": None,
            "image_id": frame.image_id,
        }
        out.append(view)
    out = [
        v
        for v in out
        if (kind is None or v["kind"] == kind) and (status is None or v["status"] == status)
    ]
    return sorted(out, key=lambda v: (v["capture_time_ns"], v["kind"], v["annotation_id"]))


def sighting_views(
    session: Session, run_id: UUID, keep: Callable[[str, int], bool] | None = None
) -> list[dict]:
    """The run's sightings, newest capture first: where they are (or why that is unresolved),
    their picture and their latest description. ``keep(uav_id, capture_time_ns)`` selects
    some of them (a mission's flight windows, #165)."""

    estimates = {e["observation_id"]: e for e in list_observations(session, run_id)}
    annotations: dict[str, list[dict]] = {}
    for view in annotation_views(session, run_id):
        if view["observation_id"]:
            annotations.setdefault(view["observation_id"], []).append(view)
    out = []
    for row in session.scalars(
        select(ObservationRecord)
        .where(ObservationRecord.run_id == run_id)
        .order_by(ObservationRecord.capture_time_ns.desc(), ObservationRecord.observation_id)
    ):
        if keep is not None and not keep(row.uav_id, row.capture_time_ns):
            continue
        observation = Observation.model_validate_json(row.observation_json)
        estimate = estimates[str(row.observation_id)]
        mine = sorted(
            annotations.get(str(row.observation_id), []),
            key=lambda v: (v["requested_at"], v["states"][0]["recorded_at"]),
        )
        position = estimate["position_enu"]
        out.append(
            {
                "observation_id": str(row.observation_id),
                "uav_id": row.uav_id,
                "capture_time_ns": row.capture_time_ns,
                "confidence": observation.detection.confidence,
                "estimate_status": estimate["status"],
                "position_enu_m": dict(zip(("east_m", "north_m", "up_m"), position, strict=True))
                if position
                else None,
                "unresolved_reason": estimate["unresolved_reason"],
                "depth": estimate["depth"],
                "source": estimate["source"],
                "memory_revision": estimate["memory_revision"],
                "picture": "crop" if picture_artifact(session, row.observation_id)[1] else "frame",
                "annotation": mine[-1] if mine else None,
                "annotation_requests": len(mine),
            }
        )
    return out


def picture_artifact(session: Session, observation_id: UUID) -> tuple[Artifact, bool]:
    """The sighting's picture: the worker's crop when one was bound, else its left image.
    The flag says whether it is a crop."""

    row = session.get(ObservationRecord, observation_id)
    if row is None:
        raise KeyError(f"no observation {observation_id}")
    for capture in session.scalars(
        select(CropCaptureRecord)
        .where(CropCaptureRecord.observation_id == observation_id)
        .order_by(CropCaptureRecord.recorded_at)
    ):
        if capture.crop_artifact_id != row.left_artifact_id:
            return session.get(Artifact, capture.crop_artifact_id), True
    return session.get(Artifact, row.left_artifact_id), False
