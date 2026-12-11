"""Bind an annotation worker's run folder (``argus-vlm annotate``, #94) to the run's memory.

During a flight the worker writes every state of every request to its run folder
(``annotations.jsonl``), keyed by the request's capture ID and capture time. After the flight,
when Spatial Memory ingests the sightings (#92's ingest), the same command binds those states:

- a first sighting (or re-inspection) to the sighting of its detector candidate, as a
  ``CropCapture`` with the worker's own capture ID, crop window and images, so a late answer
  stays on the original image and capture time;
- a periodic frame to a frame capture only: it never creates or touches a sighting;
- an after-landing request (#162) to its first sighting's own crop capture (the same capture
  ID, crop and capture time as the in-flight request), labelled ``after_landing``: the late
  description is of the picture taken in flight, and the in-flight states stay as they were.

Binding is idempotent and append-only: states already recorded are checked, not rewritten,
and a later bind appends only the states written since (a pending request that finished).
A request whose candidate has no sighting in this run is reported as unbound
(``no_sighting``), e.g. a candidate on the pad that #92's airborne gate did not record. Live
synchronization (#95) binds each state as it arrives through the same functions, so a state
bound live is a repeat here and the reverse.
"""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from uuid import UUID

from argus_backend.features.runs.models import Run
from argus_backend.features.runs.recording import require_active_run
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.annotations import (
    add_crop_capture,
    add_frame_capture,
    append_annotation,
    append_frame_annotation,
)
from argus_backend.features.spatial_memory.models import (
    CropCaptureRecord,
    FrameAnnotationRecord,
    FrameCaptureRecord,
    ObservationRecord,
    SemanticAnnotationRecord,
)
from argus_backend.features.spatial_memory.sources import SourceError, refuse_truth
from argus_backend.infrastructure.database import Database, lock_for_write
from argus_contracts.observations import PixelBox, SemanticAnnotation
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

RUN_KIND = "argus.vlm-annotation-run"
STATE_KIND = "argus.vlm-annotation-state"
SIGHTING_KINDS = ("first_sighting", "reinspection", "after_landing")
AFTER_LANDING = "after_landing"
KINDS = (*SIGHTING_KINDS, "periodic")


@dataclass
class Chain:
    """One request and its states, in the order the worker wrote them."""

    request: dict
    model_label: str
    states: list[SemanticAnnotation] = field(default_factory=list)


@dataclass
class BindResult:
    run_id: UUID
    annotation_run: str
    requests: int = 0
    sightings: int = 0
    frames: int = 0
    states_appended: int = 0
    states_already_recorded: int = 0
    unbound: Counter = field(default_factory=Counter)
    latest: Counter = field(default_factory=Counter)

    def summary(self) -> dict:
        return {
            "run_id": str(self.run_id),
            "annotation_run": self.annotation_run,
            "requests": self.requests,
            "bound_to_sightings": self.sightings,
            "bound_to_frames": self.frames,
            "states_appended": self.states_appended,
            "states_already_recorded": self.states_already_recorded,
            "unbound": dict(self.unbound),
            "latest_states": dict(sorted(self.latest.items())),
        }


def read_annotation_run(folder: Path) -> tuple[dict, list[Chain]]:
    """The worker's manifest and every request's states. A last line still being written is
    left for a later bind."""

    folder = refuse_truth(Path(folder))
    try:
        manifest = json.loads((folder / "run.json").read_text())
    except (OSError, ValueError) as error:
        raise SourceError(f"{folder}: no annotation run manifest ({error})") from error
    if manifest.get("kind") != RUN_KIND:
        raise SourceError(f"{folder}: not an annotation run ({manifest.get('kind')!r})")
    path = folder / "annotations.jsonl"
    lines = path.read_text().split("\n") if path.is_file() else [""]
    chains: dict[str, Chain] = {}
    for number, line in enumerate(lines[:-1], start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            annotation = SemanticAnnotation.model_validate(record["annotation"])
            request = record["request"]
            kind = request["kind"]
        except (ValueError, KeyError, TypeError, ValidationError) as error:
            raise SourceError(f"{path}:{number}: not an annotation state ({error})") from error
        if record.get("kind") != STATE_KIND or kind not in KINDS:
            raise SourceError(f"{path}:{number}: not an annotation state")
        if (str(annotation.annotation_id), str(annotation.capture_id)) != (
            request["annotation_id"],
            request["capture_id"],
        ) or annotation.capture_time_ns != request["capture_time_ns"]:
            raise SourceError(f"{path}:{number}: the annotation is not its request's")
        if (kind == "periodic") != (request.get("candidate_id") is None):
            raise SourceError(f"{path}:{number}: only a periodic frame has no candidate")
        chain = chains.setdefault(
            request["annotation_id"], Chain(request=request, model_label=record["model_label"])
        )
        if chain.request != request:
            raise SourceError(f"{path}:{number}: a later state changed its request")
        chain.states.append(annotation)
    return manifest, list(chains.values())


def _file(folder: Path, ref: dict) -> Path:
    path = Path(folder) / ref["path"]
    if not path.is_file():
        raise SourceError(f"{path}: missing")
    actual = "sha256:" + store._sha256(path)
    if actual != ref["sha256"]:
        raise SourceError(f"{path}: {actual} is not the recorded {ref['sha256']}")
    return path


def bind_annotations(
    database: Database, data_dir: Path, folder: Path, *, run_id: UUID | None = None
) -> BindResult:
    folder = Path(folder)
    _, chains = read_annotation_run(folder)
    with database.unit_of_work() as session:
        lock_for_write(session)
        run = session.get(Run, run_id) if run_id else require_active_run(session)
        if run is None:
            raise SourceError(f"no run {run_id}")
        result = BindResult(run_id=run.run_id, annotation_run=str(folder))
        for chain in chains:
            result.requests += 1
            latest = chain.states[-1]
            code = (latest.reason or "").split(":", 1)[0]
            result.latest[f"{latest.status.value}: {code}" if code else latest.status.value] += 1
            if chain.request["kind"] in SIGHTING_KINDS:
                bound = bind_sighting(session, data_dir, folder, run.run_id, chain, result)
            else:
                bound = bind_frame(session, data_dir, folder, run.run_id, chain, result)
            if bound:
                if chain.request["kind"] == "periodic":
                    result.frames += 1
                else:
                    result.sightings += 1
    return result


def _append(session: Session, chain: Chain, recorded: list, append, result: BindResult) -> None:
    for index, state in enumerate(chain.states):
        if index < len(recorded):
            if SemanticAnnotation.model_validate_json(recorded[index].annotation_json) != state:
                raise SourceError(
                    f"annotation {state.annotation_id} state {index} is already recorded "
                    "with other content"
                )
            result.states_already_recorded += 1
            continue
        append(session, state, chain.model_label)
        result.states_appended += 1


def bind_sighting(
    session: Session,
    data_dir: Path,
    folder: Path,
    run_id: UUID,
    chain: Chain,
    result: BindResult,
    resolve: Callable[[Path, dict], Path] = _file,
) -> bool:
    """Bind one request's states to its sighting. ``resolve`` finds a request's file: in the
    worker's folder after the flight, among the received files live (#95)."""

    request = chain.request
    observation = session.scalars(
        select(ObservationRecord).where(
            ObservationRecord.run_id == run_id,
            ObservationRecord.detection_candidate_id == UUID(request["candidate_id"]),
        )
    ).one_or_none()
    if observation is None:
        result.unbound["no_sighting"] += 1
        return False
    if observation.capture_time_ns != request["capture_time_ns"]:
        raise SourceError(
            f"candidate {request['candidate_id']} was captured at {observation.capture_time_ns} "
            f"ns, not the request's {request['capture_time_ns']} ns"
        )
    capture_id = UUID(request["capture_id"])
    capture = session.get(CropCaptureRecord, capture_id)
    if capture is None:
        add_crop_capture(
            session,
            data_dir,
            observation.observation_id,
            # An after-landing request's capture is its first sighting's (#162).
            selection="first_sighting" if request["kind"] == AFTER_LANDING else request["kind"],
            crop_file=resolve(folder, request["crop"]),
            context_file=resolve(folder, request["context"]),
            capture_id=capture_id,
            crop_box=PixelBox.model_validate(request["crop_box"]),
        )
    elif capture.observation_id != observation.observation_id:
        raise SourceError(f"crop capture {capture_id} belongs to another sighting")
    recorded = list(
        session.scalars(
            select(SemanticAnnotationRecord)
            .where(SemanticAnnotationRecord.annotation_id == chain.states[0].annotation_id)
            .order_by(SemanticAnnotationRecord.state_index)
        )
    )
    append = partial(append_annotation, request_kind=request["kind"])
    _append(session, chain, recorded, append, result)
    return True


def bind_frame(
    session: Session,
    data_dir: Path,
    folder: Path,
    run_id: UUID,
    chain: Chain,
    result: BindResult,
    resolve: Callable[[Path, dict], Path] = _file,
) -> bool:
    request = chain.request
    capture_id = UUID(request["capture_id"])
    capture = session.get(FrameCaptureRecord, capture_id)
    if capture is None:
        frame = Path(request["source_run"]) / request["source_image"]["path"]
        if resolve is _file and not frame.is_file():
            result.unbound["frame_missing"] += 1
            return False
        add_frame_capture(
            session,
            data_dir,
            run_id,
            request,
            frame_file=resolve(Path(request["source_run"]), request["source_image"]),
            crop_file=resolve(folder, request["crop"]),
            context_file=resolve(folder, request["context"]),
        )
    elif capture.run_id != run_id:
        raise SourceError(f"frame capture {capture_id} belongs to another run")
    recorded = list(
        session.scalars(
            select(FrameAnnotationRecord)
            .where(FrameAnnotationRecord.annotation_id == chain.states[0].annotation_id)
            .order_by(FrameAnnotationRecord.state_index)
        )
    )
    _append(session, chain, recorded, append_frame_annotation, result)
    return True
