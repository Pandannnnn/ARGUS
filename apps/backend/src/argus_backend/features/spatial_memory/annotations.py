"""Append semantic annotations to recorded sightings without touching their evidence (#92).

ADR 0020: a description arrives after the sighting was stored, is bound to that sighting's
own capture, and never moves its coordinates, changes detector confidence or merges
identities. Each state is a new row (``pending`` first, then one of ``completed``,
``failed`` or ``skipped``); nothing is edited. The annotation's status is independent of the
estimate's. Real inference and queues are #94; here the states come from the caller (a
controlled adapter in tests and in the #92 evidence).

``CropCapture`` and ``SemanticAnnotation`` are provisional contracts (#93/#94). Until #94
stores model crops, a crop capture may name the sighting's own left image as both crop and
context, with the detection box as ``crop_box``.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from argus_backend.features.runs.models import Artifact
from argus_backend.features.runs.recording import record_event
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.models import (
    CropCaptureRecord,
    ObservationRecord,
    SemanticAnnotationRecord,
)
from argus_contracts.observations import (
    AnnotationStatus,
    CropCapture,
    Observation,
    SemanticAnnotation,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session


class AnnotationRefused(ValueError):
    pass


def add_crop_capture(
    session: Session,
    data_dir: Path,
    observation_id: UUID,
    *,
    selection: str = "first_sighting",
    crop_file: Path | None = None,
    context_file: Path | None = None,
) -> CropCapture:
    row = session.get(ObservationRecord, observation_id)
    if row is None:
        raise AnnotationRefused(f"no observation {observation_id}")
    observation = Observation.model_validate_json(row.observation_json)
    left = session.get(Artifact, row.left_artifact_id)

    def artifact(path: Path | None) -> Artifact:
        if path is None:
            return left
        sha = "sha256:" + store._sha256(path)
        stored = store.store_copy(path, sha, data_dir, row.run_id)
        return store.reference(
            session, stored, data_dir=data_dir, run_id=row.run_id, media_type="image/png"
        )

    crop, context = artifact(crop_file), artifact(context_file)
    capture = CropCapture(
        capture_id=uuid4(),
        observation_id=observation_id,
        crop=_ref(crop),
        context=_ref(context),
        crop_box=observation.detection.box,
        selection=selection,
    )
    session.add(
        CropCaptureRecord(
            capture_id=capture.capture_id,
            observation_id=observation_id,
            crop_artifact_id=crop.artifact_id,
            context_artifact_id=context.artifact_id,
            crop_capture_json=capture.model_dump_json(),
            recorded_at=datetime.now(UTC),
        )
    )
    session.flush()
    return capture


def _ref(artifact: Artifact) -> dict:
    return {
        "path": artifact.path,
        "sha256": "sha256:" + artifact.sha256,
        "media_type": artifact.media_type,
    }


def append_annotation(session: Session, annotation: SemanticAnnotation) -> int:
    """Append one state of an annotation; returns its state index (0 for the first)."""

    capture_row = session.get(CropCaptureRecord, annotation.capture_id)
    if capture_row is None:
        raise AnnotationRefused(f"no crop capture {annotation.capture_id}")
    observation_row = session.get(ObservationRecord, capture_row.observation_id)
    if annotation.capture_time_ns != observation_row.capture_time_ns:
        raise AnnotationRefused("an annotation belongs to its own sighting's capture time")
    states = list(
        session.scalars(
            select(SemanticAnnotationRecord)
            .where(SemanticAnnotationRecord.annotation_id == annotation.annotation_id)
            .order_by(SemanticAnnotationRecord.state_index)
        )
    )
    if states:
        first = SemanticAnnotation.model_validate_json(states[0].annotation_json)
        if states[-1].status != AnnotationStatus.PENDING.value:
            raise AnnotationRefused(f"annotation {annotation.annotation_id} is already final")
        if annotation.status is AnnotationStatus.PENDING:
            raise AnnotationRefused("an annotation is pending once")
        fixed = ("capture_id", "capture_time_ns", "model", "model_revision", "prompt_sha256")
        changed = [f for f in fixed if getattr(first, f) != getattr(annotation, f)]
        if changed or first.requested_at != annotation.requested_at:
            raise AnnotationRefused(f"a later state cannot change {changed or ['requested_at']}")
    index = (
        session.scalar(
            select(func.max(SemanticAnnotationRecord.state_index)).where(
                SemanticAnnotationRecord.annotation_id == annotation.annotation_id
            )
        )
        if states
        else None
    )
    index = 0 if index is None else index + 1
    session.add(
        SemanticAnnotationRecord(
            row_id=uuid4(),
            annotation_id=annotation.annotation_id,
            state_index=index,
            capture_id=annotation.capture_id,
            observation_id=capture_row.observation_id,
            status=annotation.status.value,
            annotation_json=annotation.model_dump_json(),
            recorded_at=datetime.now(UTC),
        )
    )
    session.flush()
    record_event(
        session,
        "SemanticAnnotationAppended",
        run_id=observation_row.run_id,
        sim_time_ns=annotation.capture_time_ns,
        payload={
            "annotation_id": str(annotation.annotation_id),
            "capture_id": str(annotation.capture_id),
            "observation_id": str(capture_row.observation_id),
            "status": annotation.status.value,
            "state_index": index,
            "model": annotation.model,
        },
    )
    return index


def annotation_states(session: Session, observation_id: UUID) -> list[dict]:
    rows = session.scalars(
        select(SemanticAnnotationRecord)
        .where(SemanticAnnotationRecord.observation_id == observation_id)
        .order_by(SemanticAnnotationRecord.recorded_at, SemanticAnnotationRecord.state_index)
    )
    return [
        {"state_index": r.state_index, "recorded_at": r.recorded_at.isoformat()}
        | json.loads(r.annotation_json)
        for r in rows
    ]
