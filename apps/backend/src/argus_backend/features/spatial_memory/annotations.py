"""Append semantic annotations to recorded sightings and frames without touching evidence.

ADR 0020: a description arrives after the sighting was stored, is bound to that sighting's
own capture, and never moves its coordinates, changes detector confidence or merges
identities. Each state is a new row (``pending`` first, then one of ``completed``,
``failed`` or ``skipped``); nothing is edited. The annotation's status is independent of the
estimate's.

The states come from the annotation worker's run folder (``argus-vlm annotate``, #94), bound
after the flight by :mod:`annotation_runs`; in #92's evidence they came from a controlled
adapter. A sighting's request (a first sighting or re-inspection) is a ``CropCapture`` of
that sighting; a periodic frame is a frame capture, described against the frame only and
never a sighting.

``CropCapture`` and ``SemanticAnnotation`` are provisional contracts (#93/#94). Without a
worker's crop, a crop capture names the sighting's own left image as both crop and context,
with the detection box as ``crop_box``.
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
    FrameAnnotationRecord,
    FrameCaptureRecord,
    ObservationRecord,
    SemanticAnnotationRecord,
)
from argus_contracts.observations import (
    AnnotationStatus,
    CropCapture,
    Observation,
    PixelBox,
    SemanticAnnotation,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

DEVELOPMENT_LABEL = "development model, not admitted"
"""How a non-admitted model's output is labelled wherever it is shown (#94)."""


class AnnotationRefused(ValueError):
    pass


def model_label(annotation: dict, recorded: str | None = None) -> str:
    """The label the producing run gave its model, else one derived from ``admitted``."""

    if recorded:
        return recorded
    return "admitted model" if annotation.get("admitted") else DEVELOPMENT_LABEL


def _stored(
    session: Session, data_dir: Path, run_id: UUID, path: Path, media_type: str
) -> Artifact:
    sha = "sha256:" + store._sha256(path)
    stored = store.store_copy(path, sha, data_dir, run_id)
    return store.reference(session, stored, data_dir=data_dir, run_id=run_id, media_type=media_type)


def add_crop_capture(
    session: Session,
    data_dir: Path,
    observation_id: UUID,
    *,
    selection: str = "first_sighting",
    crop_file: Path | None = None,
    context_file: Path | None = None,
    capture_id: UUID | None = None,
    crop_box: PixelBox | None = None,
) -> CropCapture:
    """A sighting's crop capture. ``capture_id`` and ``crop_box``: the worker's own (#94);
    by default a new ID and the detection box."""

    row = session.get(ObservationRecord, observation_id)
    if row is None:
        raise AnnotationRefused(f"no observation {observation_id}")
    observation = Observation.model_validate_json(row.observation_json)
    left = session.get(Artifact, row.left_artifact_id)

    def artifact(path: Path | None) -> Artifact:
        if path is None:
            return left
        return _stored(session, data_dir, row.run_id, path, "image/png")

    crop, context = artifact(crop_file), artifact(context_file)
    capture = CropCapture(
        capture_id=capture_id or uuid4(),
        observation_id=observation_id,
        crop=_ref(crop),
        context=_ref(context),
        crop_box=crop_box or observation.detection.box,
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


def add_frame_capture(
    session: Session,
    data_dir: Path,
    run_id: UUID,
    request: dict,
    *,
    frame_file: Path,
    crop_file: Path,
    context_file: Path,
) -> FrameCaptureRecord:
    """A periodic frame's capture (#94): the frame, its crop and whole view. Never a sighting."""

    frame, crop, context = (
        _stored(session, data_dir, run_id, path, "image/png")
        for path in (frame_file, crop_file, context_file)
    )
    row = FrameCaptureRecord(
        capture_id=UUID(request["capture_id"]),
        run_id=run_id,
        uav_id=request["uav_id"],
        capture_time_ns=request["capture_time_ns"],
        image_id=request["image_id"],
        frame_artifact_id=frame.artifact_id,
        crop_artifact_id=crop.artifact_id,
        context_artifact_id=context.artifact_id,
        capture_json=json.dumps(request, sort_keys=True),
        recorded_at=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    return row


def _ref(artifact: Artifact) -> dict:
    return {
        "path": artifact.path,
        "sha256": "sha256:" + artifact.sha256,
        "media_type": artifact.media_type,
    }


def _next_index(states: list, annotation: SemanticAnnotation) -> int:
    """The state index ``annotation`` takes after ``states``, or refuse it."""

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
    return states[-1].state_index + 1 if states else 0


def append_annotation(
    session: Session,
    annotation: SemanticAnnotation,
    model_label: str | None = None,
    request_kind: str | None = None,
) -> int:
    """Append one state of a sighting's annotation; returns its state index (0 for the first).
    ``request_kind``: the worker's request (``after_landing`` for #162's catch-up, which
    describes the first sighting's own capture)."""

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
    index = _next_index(states, annotation)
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
            model_label=model_label,
            request_kind=request_kind,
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
            "request_kind": request_kind,
            "status": annotation.status.value,
            "state_index": index,
            "model": annotation.model,
            "admitted": annotation.admitted,
        },
    )
    return index


def append_frame_annotation(
    session: Session, annotation: SemanticAnnotation, model_label: str | None = None
) -> int:
    """Append one state of a periodic frame's annotation; returns its state index."""

    capture_row = session.get(FrameCaptureRecord, annotation.capture_id)
    if capture_row is None:
        raise AnnotationRefused(f"no frame capture {annotation.capture_id}")
    if annotation.capture_time_ns != capture_row.capture_time_ns:
        raise AnnotationRefused("an annotation belongs to its own frame's capture time")
    states = list(
        session.scalars(
            select(FrameAnnotationRecord)
            .where(FrameAnnotationRecord.annotation_id == annotation.annotation_id)
            .order_by(FrameAnnotationRecord.state_index)
        )
    )
    index = _next_index(states, annotation)
    session.add(
        FrameAnnotationRecord(
            row_id=uuid4(),
            annotation_id=annotation.annotation_id,
            state_index=index,
            capture_id=annotation.capture_id,
            run_id=capture_row.run_id,
            status=annotation.status.value,
            annotation_json=annotation.model_dump_json(),
            recorded_at=datetime.now(UTC),
            model_label=model_label,
        )
    )
    session.flush()
    record_event(
        session,
        "FrameAnnotationAppended",
        run_id=capture_row.run_id,
        sim_time_ns=annotation.capture_time_ns,
        payload={
            "annotation_id": str(annotation.annotation_id),
            "capture_id": str(annotation.capture_id),
            "uav_id": capture_row.uav_id,
            "status": annotation.status.value,
            "state_index": index,
            "model": annotation.model,
            "admitted": annotation.admitted,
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
        {
            "state_index": r.state_index,
            "recorded_at": r.recorded_at.isoformat(),
            "request_kind": r.request_kind,
        }
        | json.loads(r.annotation_json)
        for r in rows
    ]
