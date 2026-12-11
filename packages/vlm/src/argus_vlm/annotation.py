"""Bounded asynchronous semantic annotations (M2-VLM02, #94).

One shared model worker serves isolated per-UAV queues (ADR 0019). It follows live detector
run folders (``argus-detect live --out``), so it reads only files the detector has already
written. It never subscribes to a camera and cannot delay SLAM, control or the recording of
sightings: those run in their own processes, and a sighting is recorded whether or not it is
ever described (ADR 0020).

**What is requested** (settings: ``config/vlm/annotation-*.json``):

- ``first_sighting``: each processed frame's highest-confidence detector candidate, its crop and
  the whole view. There is no identity or nearby-repeat guessing before M3;
- ``reinspection``: the request type exists, but nothing triggers it in M2 (#103, #105);
- ``periodic``: every ``periodic.every_s`` seconds of capture (simulation) time, the newest
  frame, a centre square and the whole view. It is stored against the frame only and never
  creates a sighting, whatever the model says.

**Queues.** Each UAV has at most ``queue.max_waiting_per_uav`` waiting requests, served by
priority (first sighting, then re-inspection, then periodic), oldest first. When a queue is
full, the oldest request of the lowest priority (possibly the new one) ends as
``skipped: queue_full``. A request that waited longer than ``stale_after_s`` before starting
ends as ``skipped: stale``.

**The worker** runs one request at a time. Inference longer than ``timeout_s`` ends as
``failed: timeout`` and the worker moves on; the model adapter stops at its deadline within one
forward pass. If the model does not return within ``abandon_grace_s`` after a timeout, it is
treated as unavailable. A reply that does not parse under the model config's rule ends as
``failed: malformed_output`` with the raw reply kept. The model loads before anything is
followed (so its load peak passes before mission approval). If it fails to load, or crashes
during a request, every waiting and new request ends as ``failed: model_unavailable``; it is
never restarted during the run. Requests still waiting when the run ends are
``skipped: run_ended``.

**Records.** Every request is written first as ``pending`` and then exactly once in a final
state, as lines of ``annotations.jsonl`` in the run folder. Each line carries the request (its
capture ID and capture time, the detector candidate or the frame, the crop and context images)
and the observation contract's ``SemanticAnnotation``, labelled with the model's admission
(``admitted: false`` and the settings' ``model_label``). Spatial Memory binds them to their
sightings when it ingests the run after the flight (#92's ingest); live binding is #95.

**After landing** (M2-VLM03, #162; settings with an ``after_landing`` section). In flight, a
first sighting whose detector confidence is below ``after_landing.in_flight_min_confidence``
creates no request: it is written to ``deferred.jsonl`` instead. Every detector record is read
and every sighting recorded exactly as before; the filter only decides what the model spends
its in-flight time on. The flight has ended when the run's own inputs say so, never simulator
truth: PX4's landed and disarmed state in the run's timeline (``--flight-timeline``) after it
was armed, or every followed detector run having ended (its ``summary.json``), or, in a replay,
every record released. The worker then reads what the detector has written so far, lets the
in-flight queues finish, and describes every first sighting that has no completed in-flight
description (deferred, ``queue_full``, ``stale``, ``timeout``...), highest detector
confidence first, one at a time, until all are done or the run ends. Each is a new
``after_landing`` request with its own annotation ID on the first sighting's own capture (the
same capture ID, crop and capture time as the in-flight request, which stays as it was), so
Spatial Memory binds the late description to the picture taken in flight. Those not started
when the run ends are ``skipped: run_ended``. With every one done, a live worker exits.
"""

import hashlib
import json
import os
import resource
import sys
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated, ClassVar, Literal, Self

from argus_contracts.common import (
    AddedFieldsModel,
    ContractModel,
    SchemaVersion,
    Sha256Digest,
    UavId,
    sha256_digest,
)
from argus_contracts.observations import (
    AnnotationStatus,
    ArtifactRef,
    Detection,
    FrameName,
    PixelBox,
    SemanticAnnotation,
)
from argus_detection.pipeline import git_state
from argus_detection.records import FrameRecord, Region
from PIL import Image
from pydantic import UUID4, Field, FiniteFloat, StringConstraints, model_validator

from argus_vlm.config import ConfigId, PinMismatch, VlmConfig, file_sha256, load_config
from argus_vlm.description import parse_reply
from argus_vlm.live import RecordFollower, wait_for_run
from argus_vlm.model import Generation, InferenceTimeout, VlmModel
from argus_vlm.pairs import crop_window, load_frame, make_images, refuse_sealed, save_png
from argus_vlm.screening import Tokens, _stats, now

Kind = Literal["first_sighting", "reinspection", "periodic", "after_landing"]
KINDS: tuple[str, ...] = Kind.__args__
AFTER_LANDING = "after_landing"
"""A first sighting described after the flight (#162), on the first sighting's own capture."""
STATE_KIND = "argus.vlm-annotation-state"
DEFERRED_KIND = "argus.vlm-deferred-first-sighting"
PERIODIC_KEY = "periodic"
"""Stands in for a candidate ID in a periodic request's capture ID."""

# Reason codes: a final state's ``reason`` is ``<code>`` or ``<code>: <detail>``.
QUEUE_FULL = "queue_full"
STALE = "stale"
RUN_ENDED = "run_ended"
TIMEOUT = "timeout"
MODEL_UNAVAILABLE = "model_unavailable"
MALFORMED = "malformed_output"


def reason_code(reason: str | None) -> str | None:
    return None if reason is None else reason.split(":", 1)[0]


# -- settings ----------------------------------------------------------------------------


class PeriodicSpec(ContractModel):
    every_s: FiniteFloat = Field(gt=0)
    """Capture (simulation) time between periodic frames."""
    frame: Literal["newest"]
    crop: Literal["centre_square"]
    crop_side_px: int = Field(gt=0)
    """Side of the centre square in source pixels (the crop the model sees)."""


class QueueLimits(ContractModel):
    max_waiting_per_uav: int = Field(ge=1, le=64)
    priority: tuple[Literal["first_sighting"], Literal["reinspection"], Literal["periodic"]]
    """Highest first."""
    overflow: Literal["skip_oldest_lowest_priority"]


class AfterLandingSpec(ContractModel):
    """M2-VLM03 (#162): what the model spends its in-flight time on, and the catch-up after."""

    in_flight_min_confidence: FiniteFloat = Field(ge=0, le=1)
    """In flight, a first sighting below this detector confidence creates no request: it is
    recorded as deferred to after landing. At or above it, #94's rules apply unchanged."""
    describe: Literal["first_sightings_without_in_flight_description"]
    """After the flight: every first sighting without a completed in-flight description."""
    order: Literal["detector_confidence_desc"]
    """Highest detector confidence first (then capture time)."""


class AnnotationSettings(AddedFieldsModel):
    _omitted_when_none: ClassVar[frozenset[str]] = frozenset({"after_landing"})

    schema_version: SchemaVersion
    settings_id: ConfigId
    status: Annotated[str, Field(min_length=1, max_length=300)]
    model_config_file: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]*\.json$")]
    """The model's VLM config, next to this file."""
    model_config_sha256: Sha256Digest
    """``VlmConfig.sha256`` of that config: a different model config is refused."""
    admitted: Literal[False]
    """No model is admitted before M3's selection (#110)."""
    model_label: Annotated[str, Field(min_length=1, max_length=100)]
    """Shown with every result, e.g. "development model, not admitted"."""
    first_sighting: Literal["top-candidate-per-frame"]
    periodic: PeriodicSpec
    queue: QueueLimits
    stale_after_s: FiniteFloat = Field(gt=0)
    """Longest wait before a request starts; older ones end as ``skipped: stale``."""
    timeout_s: FiniteFloat = Field(gt=0)
    """Longest inference; longer ones end as ``failed: timeout``."""
    abandon_grace_s: FiniteFloat = Field(gt=0)
    """After a timeout, how long the model may take to return before it counts as unavailable."""
    after_landing: AfterLandingSpec | None = None
    """#162's in-flight filter and after-landing catch-up; none (the v1 settings): #94 alone.
    Left out of the canonical form while absent, so #94's settings keep their hash."""

    @property
    def sha256(self) -> Sha256Digest:
        return sha256_digest(self)

    def priority(self, kind: str) -> int:
        """0 is served first. After-landing requests come after every in-flight kind."""

        if kind == AFTER_LANDING:
            return len(self.queue.priority)
        return self.queue.priority.index(kind)


def load_settings(path: Path) -> tuple[AnnotationSettings, VlmConfig, Path]:
    """The settings, the model config they pin and that config's path."""

    path = Path(path)
    settings = AnnotationSettings.model_validate_json(path.read_bytes())
    config_path = path.parent / settings.model_config_file
    config = load_config(config_path)
    if config.sha256 != settings.model_config_sha256:
        raise PinMismatch(
            f"{config_path} is {config.sha256}, not the {settings.model_config_sha256} "
            f"{settings.settings_id} pins"
        )
    return settings, config, config_path


# -- records -----------------------------------------------------------------------------


class RequestRecord(ContractModel):
    """What one request describes. The same on every state line of its annotation."""

    annotation_id: UUID4
    kind: Kind
    uav_id: UavId
    capture_id: UUID4
    """Deterministic from the image, the candidate (or the periodic key), the image settings
    and the kind; the ``SemanticAnnotation`` and Spatial Memory's crop capture share it. An
    after-landing request has its first sighting's capture ID: it describes the same picture."""
    capture_time_ns: int = Field(ge=0)
    image_id: Annotated[str, Field(min_length=1, max_length=200)]
    camera_frame: FrameName
    source_run: Annotated[str, Field(min_length=1, max_length=500)]
    source_image: ArtifactRef
    """The detector run's frame, relative to ``source_run``."""
    candidate_id: uuid.UUID | None = None
    """The detector region (a sighting at ingest); none for a periodic frame."""
    detection: Detection | None = None
    crop_box: PixelBox
    """The crop window in source-image pixels."""
    crop: ArtifactRef
    context: ArtifactRef
    """Both relative to the annotation run folder."""
    images_sha256: Sha256Digest

    @model_validator(mode="after")
    def _subject(self) -> Self:
        periodic = self.kind == "periodic"
        if periodic != (self.candidate_id is None) or periodic != (self.detection is None):
            raise ValueError("a periodic frame has no candidate; every other request has one")
        return self


class StateTiming(ContractModel):
    """Wall-clock times (ns) and durations (ms); simulation time is the capture time alone."""

    source_received_wall_ns: int | None = Field(default=None, ge=0)
    """When the detector received the frame (a replay: when the frame was released)."""
    detector_finished_wall_ns: int | None = Field(default=None, ge=0)
    enqueued_wall_ns: int = Field(ge=0)
    started_wall_ns: int | None = Field(default=None, ge=0)
    """When inference started; none if it never did."""
    finished_wall_ns: int = Field(ge=0)
    preprocess_ms: FiniteFloat | None = Field(default=None, ge=0)
    generate_ms: FiniteFloat | None = Field(default=None, ge=0)

    @property
    def queue_wait_ms(self) -> float:
        end = self.started_wall_ns if self.started_wall_ns is not None else self.finished_wall_ns
        return (end - self.enqueued_wall_ns) / 1e6

    @property
    def request_ms(self) -> float | None:
        if self.started_wall_ns is None:
            return None
        return (self.finished_wall_ns - self.started_wall_ns) / 1e6

    @property
    def evidence_age_ms(self) -> float | None:
        if self.source_received_wall_ns is None:
            return None
        return (self.finished_wall_ns - self.source_received_wall_ns) / 1e6


class AnnotationStateRecord(ContractModel):
    """One line of ``annotations.jsonl``: one state of one request's annotation."""

    schema_version: SchemaVersion
    kind: Literal["argus.vlm-annotation-state"]
    run_id: UUID4
    settings_id: ConfigId
    settings_sha256: Sha256Digest
    config_id: ConfigId
    config_sha256: Sha256Digest
    model_label: Annotated[str, Field(min_length=1, max_length=100)]
    request: RequestRecord
    annotation: SemanticAnnotation
    schema_error: Annotated[str, Field(max_length=300)] | None = None
    tokens: Tokens | None = None
    timing: StateTiming | None = None
    """Final states only."""

    @model_validator(mode="after")
    def _bound(self) -> Self:
        a, r = self.annotation, self.request
        if (a.annotation_id, a.capture_id, a.capture_time_ns) != (
            r.annotation_id,
            r.capture_id,
            r.capture_time_ns,
        ):
            raise ValueError("the annotation must be the request's, on its own capture and time")
        if (a.status is AnnotationStatus.PENDING) != (self.timing is None):
            raise ValueError("timing belongs to, and only to, the final state")
        return self


class DeferredRecord(ContractModel):
    """One line of ``deferred.jsonl`` (#162): a first sighting that created no request in
    flight because its detector confidence was below the in-flight threshold. It is described
    after landing (or ends there as ``skipped: run_ended``)."""

    schema_version: SchemaVersion
    kind: Literal["argus.vlm-deferred-first-sighting"]
    run_id: UUID4
    settings_id: ConfigId
    uav_id: UavId
    candidate_id: uuid.UUID
    capture_time_ns: int = Field(ge=0)
    image_id: Annotated[str, Field(min_length=1, max_length=200)]
    source_run: Annotated[str, Field(min_length=1, max_length=500)]
    confidence: FiniteFloat = Field(ge=0, le=1)
    in_flight_min_confidence: FiniteFloat = Field(ge=0, le=1)
    deferred_wall_ns: int = Field(ge=0)


def capture_id(image_sha256: str, key: str, images_sha256: str, kind: str) -> uuid.UUID:
    """Deterministic and a valid UUID4, as the contracts require."""

    digest = hashlib.sha256(f"{image_sha256}|{key}|{images_sha256}|{kind}".encode()).digest()
    return uuid.UUID(bytes=digest[:16], version=4)


def centre_window(config: VlmConfig, side_px: int) -> PixelBox:
    images = config.images
    side = min(side_px, images.source_width_px, images.source_height_px)
    return PixelBox(
        x_px=(images.source_width_px - side) // 2,
        y_px=(images.source_height_px - side) // 2,
        width_px=side,
        height_px=side,
    )


def save_once(image: Image.Image, folder: Path, relative: str) -> ArtifactRef:
    """Write a capture's image once. A later request on the same capture (after landing,
    #162) finds the same pixels already written and leaves the file as it is: the executor's
    journal (#95) may already hold it."""

    path = Path(folder) / relative
    if not path.is_file():
        return save_png(image, folder, relative)
    with Image.open(path) as existing:
        same = (existing.mode, existing.size) == (image.mode, image.size) and (
            existing.tobytes() == image.tobytes()
        )
    if not same:
        raise ValueError(f"{path} already holds another image of this capture")
    return ArtifactRef(path=relative, sha256=file_sha256(path), media_type="image/png")


@dataclass(eq=False)
class Request:
    record: RequestRecord
    crop: Image.Image
    context: Image.Image
    requested_at: datetime
    enqueued_at: float
    """``clock()`` when it was enqueued."""
    timing: dict
    seq: int = 0
    priority: int = 0

    @property
    def uav_id(self) -> str:
        return self.record.uav_id


# -- the run folder ----------------------------------------------------------------------


class AnnotationLog:
    """The annotation run folder: ``run.json``, ``images/``, ``annotations.jsonl`` and, at the
    end, ``summary.json``. Each request gets one pending line, then exactly one final line."""

    def __init__(
        self,
        out_dir: Path,
        settings: AnnotationSettings,
        settings_path: Path,
        config: VlmConfig,
        manifest: dict,
    ) -> None:
        self.out_dir = Path(out_dir)
        refuse_sealed([str(self.out_dir)])
        if self.out_dir.exists() and any(self.out_dir.iterdir()):
            raise FileExistsError(f"{self.out_dir} already holds a run; choose a new folder")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4()
        self.settings = settings
        self.config = config
        self.started_wall_ns = time.time_ns()
        self._cpu_start = os.times()
        self._lock = threading.Lock()
        self._open: set[uuid.UUID] = set()
        self.finals: list[AnnotationStateRecord] = []
        self.requests = 0
        self.manifest = {
            "run_id": str(self.run_id),
            "kind": "argus.vlm-annotation-run",
            "started_at_wall_ns": self.started_wall_ns,
            "settings_path": str(settings_path),
            "settings_id": settings.settings_id,
            "settings_sha256": settings.sha256,
            "settings": settings.model_dump(mode="json"),
            "config_id": config.config_id,
            "config_sha256": config.sha256,
            "prompt_sha256": config.prompt.sha256,
            "images_sha256": config.images.sha256,
            "config": config.model_dump(mode="json"),
            "model_label": settings.model_label,
            "admitted": settings.admitted,
            "git": git_state(),
            **manifest,
        }
        self.write_manifest()
        self._jsonl = open(self.out_dir / "annotations.jsonl", "a", encoding="utf-8")
        self._deferred = None
        self.deferred_count = 0

    def write_manifest(self, **updates) -> None:
        self.manifest.update(updates)
        path = self.out_dir / "run.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.manifest, indent=2, sort_keys=True, default=str) + "\n")
        tmp.replace(path)

    def _annotation(self, request: Request, status: AnnotationStatus, **fields) -> dict:
        config = self.config
        precision = config.runtime.dtype
        if config.model.quantization:
            precision = f"{config.model.quantization}+{precision}"
        return dict(
            annotation_id=request.record.annotation_id,
            capture_id=request.record.capture_id,
            capture_time_ns=request.record.capture_time_ns,
            status=status,
            model=config.model.repo_id,
            model_revision=config.model.revision,
            precision=precision,
            prompt_sha256=config.prompt.sha256,
            requested_at=request.requested_at,
            admitted=self.settings.admitted,
            **fields,
        )

    def _line(
        self, request: Request, annotation: SemanticAnnotation, **extra
    ) -> AnnotationStateRecord:
        record = AnnotationStateRecord(
            schema_version=1,
            kind=STATE_KIND,
            run_id=self.run_id,
            settings_id=self.settings.settings_id,
            settings_sha256=self.settings.sha256,
            config_id=self.config.config_id,
            config_sha256=self.config.sha256,
            model_label=self.settings.model_label,
            request=request.record,
            annotation=annotation,
            **extra,
        )
        self._jsonl.write(record.model_dump_json() + "\n")
        self._jsonl.flush()
        return record

    def pending(self, request: Request) -> None:
        annotation = SemanticAnnotation(**self._annotation(request, AnnotationStatus.PENDING))
        with self._lock:
            if request.record.annotation_id in self._open:
                raise RuntimeError(f"{request.record.annotation_id} is already pending")
            self._open.add(request.record.annotation_id)
            self.requests += 1
            self._line(request, annotation)

    def final(
        self,
        request: Request,
        status: AnnotationStatus,
        *,
        reason: str | None = None,
        started_wall_ns: int | None = None,
        generation: Generation | None = None,
        structured: dict | None = None,
        schema_error: str | None = None,
    ) -> AnnotationStateRecord:
        finished_wall_ns = time.time_ns()
        annotation = SemanticAnnotation(
            **self._annotation(
                request,
                status,
                finished_at=now(),
                raw_output=generation.reply if generation else None,
                structured=structured,
                reason=reason[:500] if reason else None,
            )
        )
        timing = StateTiming(
            **request.timing,
            started_wall_ns=started_wall_ns,
            finished_wall_ns=finished_wall_ns,
            preprocess_ms=generation.preprocess_ms if generation else None,
            generate_ms=generation.generate_ms if generation else None,
        )
        tokens = (
            Tokens(
                prompt=generation.prompt_tokens,
                generated=generation.generated_tokens,
                hit_limit=generation.hit_token_limit,
            )
            if generation
            else None
        )
        with self._lock:
            if request.record.annotation_id not in self._open:
                raise RuntimeError(f"{request.record.annotation_id} is not pending")
            self._open.discard(request.record.annotation_id)
            record = self._line(
                request, annotation, schema_error=schema_error, tokens=tokens, timing=timing
            )
            self.finals.append(record)
        return record

    def deferred(self, run_dir: Path, record: FrameRecord, region: Region, threshold: float):
        """Record a first sighting deferred to after landing (#162): no request in flight."""

        line = DeferredRecord(
            schema_version=1,
            kind=DEFERRED_KIND,
            run_id=self.run_id,
            settings_id=self.settings.settings_id,
            uav_id=record.uav_id,
            candidate_id=region.candidate_id,
            capture_time_ns=record.capture_time_ns,
            image_id=record.image_id,
            source_run=str(run_dir),
            confidence=region.detection.confidence,
            in_flight_min_confidence=threshold,
            deferred_wall_ns=time.time_ns(),
        )
        with self._lock:
            if self._deferred is None:
                self._deferred = open(self.out_dir / "deferred.jsonl", "a", encoding="utf-8")
            self._deferred.write(line.model_dump_json() + "\n")
            self._deferred.flush()
            self.deferred_count += 1
        return line

    def final_states(self) -> list[AnnotationStateRecord]:
        with self._lock:
            return list(self.finals)

    @property
    def open_requests(self) -> int:
        with self._lock:
            return len(self._open)

    def close(self, extra: dict, model_facts: dict) -> dict:
        with self._lock:
            self._jsonl.close()
            if self._deferred is not None:
                self._deferred.close()
        finished = time.time_ns()
        cpu_end = os.times()
        wall_s = (finished - self.started_wall_ns) / 1e9
        cpu_s = (cpu_end.user - self._cpu_start.user) + (cpu_end.system - self._cpu_start.system)
        summary = summarize(self.finals, self.requests)
        summary["deferred_in_flight"] = self.deferred_count
        summary.update(extra)
        summary["model_label"] = self.settings.model_label
        summary["admitted"] = self.settings.admitted
        summary["process"] = {
            "wall_s": round(wall_s, 3),
            "cpu_mean_pct_of_one_core": round(100 * cpu_s / wall_s, 1) if wall_s > 0 else None,
            "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }
        for key in ("gpu_max_memory_allocated_mb", "gpu_max_memory_reserved_mb"):
            if key in model_facts:
                summary["process"][key] = model_facts[key]
        self.write_manifest(finished_at_wall_ns=finished, model=model_facts)
        path = self.out_dir / "summary.json"
        path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        return summary


def summarize(finals: list[AnnotationStateRecord], requests: int) -> dict:
    by_status = {s.value: 0 for s in AnnotationStatus if s is not AnnotationStatus.PENDING}
    by_reason: Counter = Counter()
    by_kind: dict[str, Counter] = {k: Counter() for k in KINDS}
    for record in finals:
        status = record.annotation.status.value
        by_status[status] += 1
        by_kind[record.request.kind][status] += 1
        code = reason_code(record.annotation.reason)
        if code:
            by_reason[f"{status}: {code}"] += 1
    completed = [r for r in finals if r.annotation.status is AnnotationStatus.COMPLETED]
    started = [r for r in finals if r.timing and r.timing.started_wall_ns is not None]
    return {
        "requests": requests,
        "final_states": len(finals),
        "still_pending": requests - len(finals),
        "status": by_status,
        "reasons": dict(sorted(by_reason.items())),
        "by_kind": {k: dict(v) for k, v in by_kind.items()},
        "request_ms": _stats([r.timing.request_ms for r in started]),
        "completed_request_ms": _stats([r.timing.request_ms for r in completed]),
        "queue_wait_ms": _stats([r.timing.queue_wait_ms for r in finals if r.timing]),
        "evidence_age_ms": _stats(
            [
                r.timing.evidence_age_ms
                for r in completed
                if r.timing and r.timing.evidence_age_ms is not None
            ]
        ),
        "person_answers": dict(
            Counter(
                (r.annotation.structured or {}).get("person", "none")
                for r in completed
                if r.annotation.structured
            )
        ),
    }


# -- queues and the worker ---------------------------------------------------------------


class UavQueue:
    """One UAV's waiting requests: bounded, served by priority, oldest first."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.waiting: list[Request] = []

    def put(self, request: Request) -> Request | None:
        """Add ``request``; when over the limit, remove and return the oldest request of the
        lowest priority (possibly ``request`` itself)."""

        self.waiting.append(request)
        if len(self.waiting) <= self.limit:
            return None
        victim = min(self.waiting, key=lambda r: (-r.priority, r.seq))
        self.waiting.remove(victim)
        return victim

    def expire(self, now_s: float, stale_after_s: float) -> list[Request]:
        stale = [r for r in self.waiting if now_s - r.enqueued_at > stale_after_s]
        for request in stale:
            self.waiting.remove(request)
        return stale

    def best(self) -> Request | None:
        return min(self.waiting, key=lambda r: (r.priority, r.seq), default=None)


class Annotator:
    """One model worker serving per-UAV queues. Thread-safe: requests come from the follower
    thread; inference runs on the worker thread."""

    def __init__(
        self,
        settings: AnnotationSettings,
        config: VlmConfig,
        log: AnnotationLog,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.config = config
        self.log = log
        self.clock = clock
        self._cond = threading.Condition()
        self._queues: dict[str, UavQueue] = {}
        self._turn: list[str] = []
        self._seq = 0
        self._closed = False
        self.closed_reason = RUN_ENDED
        """Why a request submitted after the run ended is skipped."""
        self._busy = False
        self._thread: threading.Thread | None = None
        self.model: VlmModel | None = None
        self.model_status = "not_loaded"
        self.unavailable_reason: str | None = None
        self.load_s: float | None = None
        self.load_error: str | None = None
        self.late_returns = 0
        """Requests that returned after their timeout (their reply is discarded)."""
        self.late_return_ms: list[float] = []
        """For each: how long after the timeout the model returned (it stops at its deadline)."""

    # model ----------------------------------------------------------------------------

    def load(self, factory: Callable[[], VlmModel]) -> bool:
        """Load the model now, before anything is requested. A failure is kept, not raised."""

        start = time.perf_counter()
        try:
            self.model = factory()
        except Exception as error:  # noqa: BLE001 - the run continues without a model
            self.load_error = f"{type(error).__name__}: {error}"[:400]
            self._unavailable(f"the model failed to load: {self.load_error}")
        else:
            self.model_status = "ready"
        self.load_s = round(time.perf_counter() - start, 2)
        return self.model_status == "ready"

    def _unavailable(self, why: str) -> None:
        """No restart during the run: every waiting and new request fails from now on."""

        with self._cond:
            self.model_status = "unavailable"
            self.unavailable_reason = why
            waiting = [r for q in self._queues.values() for r in q.waiting]
            for queue in self._queues.values():
                queue.waiting.clear()
        for request in sorted(waiting, key=lambda r: r.seq):
            self.log.final(request, AnnotationStatus.FAILED, reason=self._unavailable_reason())

    def _unavailable_reason(self) -> str:
        return f"{MODEL_UNAVAILABLE}: {self.unavailable_reason}"

    # requests -------------------------------------------------------------------------

    def submit(self, request: Request) -> None:
        """Record the request as pending, then queue it or end it at once."""

        with self._cond:
            self._seq += 1
            request.seq = self._seq
            request.priority = self.settings.priority(request.record.kind)
            request.enqueued_at = self.clock()
            request.timing["enqueued_wall_ns"] = time.time_ns()
        self.log.pending(request)
        displaced = None
        ended = None
        with self._cond:
            if self.model_status == "unavailable":
                ended = (AnnotationStatus.FAILED, self._unavailable_reason())
            elif self._closed:
                ended = (AnnotationStatus.SKIPPED, self.closed_reason)
            else:
                queue = self._queues.get(request.uav_id)
                if queue is None:
                    queue = self._queues[request.uav_id] = UavQueue(
                        self.settings.queue.max_waiting_per_uav
                    )
                    self._turn.append(request.uav_id)
                displaced = queue.put(request)
                self._cond.notify_all()
        if ended:
            self.log.final(request, ended[0], reason=ended[1])
        if displaced is not None:
            self.log.final(displaced, AnnotationStatus.SKIPPED, reason=QUEUE_FULL)

    def sweep(self) -> int:
        """End every request that has waited too long; returns how many."""

        with self._cond:
            now_s = self.clock()
            stale = [
                r
                for q in self._queues.values()
                for r in q.expire(now_s, self.settings.stale_after_s)
            ]
        for request in sorted(stale, key=lambda r: r.seq):
            waited = now_s - request.enqueued_at
            self.log.final(
                request, AnnotationStatus.SKIPPED, reason=f"{STALE}: waited {waited:.1f} s"
            )
        return len(stale)

    def waiting(self) -> dict[str, int]:
        with self._cond:
            return {uav: len(q.waiting) for uav, q in self._queues.items()}

    def idle(self) -> bool:
        with self._cond:
            return not self._busy and not any(q.waiting for q in self._queues.values())

    def _take(self) -> Request | None:
        """The next request: the best priority over all UAVs, UAVs taking turns on a tie."""

        while True:
            self.sweep()
            with self._cond:
                heads = [(uav, self._queues[uav].best()) for uav in self._turn]
                heads = [(uav, r) for uav, r in heads if r is not None]
                if heads:
                    top = min(r.priority for _, r in heads)
                    uav, request = next((u, r) for u, r in heads if r.priority == top)
                    self._queues[uav].waiting.remove(request)
                    self._turn.remove(uav)
                    self._turn.append(uav)
                    self._busy = True
                    return request
                if self._closed:
                    return None
                self._cond.wait(timeout=0.2)

    # worker ---------------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="vlm-annotator", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while (request := self._take()) is not None:
            try:
                self._serve(request)
            finally:
                with self._cond:
                    self._busy = False
                    self._cond.notify_all()

    def _serve(self, request: Request) -> None:
        waited = self.clock() - request.enqueued_at
        if waited > self.settings.stale_after_s:
            self.log.final(
                request, AnnotationStatus.SKIPPED, reason=f"{STALE}: waited {waited:.1f} s"
            )
            return
        if self.model_status != "ready" or self.model is None:
            self.log.final(request, AnnotationStatus.FAILED, reason=self._unavailable_reason())
            return
        started_wall_ns = time.time_ns()
        deadline = self.clock() + self.settings.timeout_s
        box: dict = {}
        done = threading.Event()
        model = self.model

        def call() -> None:
            try:
                box["generation"] = model.generate(request.crop, request.context, deadline=deadline)
            except BaseException as error:  # noqa: BLE001 - kept as the request's outcome
                box["error"] = error
            finally:
                done.set()

        threading.Thread(target=call, name="vlm-inference", daemon=True).start()
        if not done.wait(self.settings.timeout_s):
            self.log.final(
                request,
                AnnotationStatus.FAILED,
                reason=f"{TIMEOUT}: no reply within {self.settings.timeout_s:g} s",
                started_wall_ns=started_wall_ns,
            )
            timed_out = self.clock()
            if done.wait(self.settings.abandon_grace_s):
                self.late_returns += 1
                self.late_return_ms.append(round((self.clock() - timed_out) * 1e3, 1))
            else:
                self._unavailable(
                    f"the model did not return within {self.settings.abandon_grace_s:g} s "
                    "after a timeout"
                )
            return
        error = box.get("error")
        if isinstance(error, InferenceTimeout):
            self.log.final(
                request,
                AnnotationStatus.FAILED,
                reason=f"{TIMEOUT}: stopped at the {self.settings.timeout_s:g} s deadline",
                started_wall_ns=started_wall_ns,
            )
            return
        if error is not None:
            crash = f"{type(error).__name__}: {error}"[:300]
            self.log.final(
                request,
                AnnotationStatus.FAILED,
                reason=f"{MODEL_UNAVAILABLE}: the model crashed during this request: {crash}",
                started_wall_ns=started_wall_ns,
            )
            self._unavailable(f"the model crashed: {crash}")
            return
        generation: Generation = box["generation"]
        parsed = parse_reply(generation.reply, self.config.output.parse)
        if parsed.valid:
            self.log.final(
                request,
                AnnotationStatus.COMPLETED,
                started_wall_ns=started_wall_ns,
                generation=generation,
                structured=parsed.description.model_dump(mode="json"),
            )
        else:
            self.log.final(
                request,
                AnnotationStatus.FAILED,
                reason=f"{MALFORMED}: {parsed.error}",
                started_wall_ns=started_wall_ns,
                generation=generation,
                schema_error=parsed.error,
            )

    def close(self) -> int:
        """Stop after the current request; requests still waiting end as ``skipped:
        run_ended``. Returns how many."""

        with self._cond:
            self._closed = True
            left = [r for q in self._queues.values() for r in q.waiting]
            for queue in self._queues.values():
                queue.waiting.clear()
            self._cond.notify_all()
        for request in sorted(left, key=lambda r: r.seq):
            self.log.final(request, AnnotationStatus.SKIPPED, reason=RUN_ENDED)
        if self._thread is not None:
            self._thread.join(self.settings.timeout_s + self.settings.abandon_grace_s + 5)
        return len(left)


# -- scheduling --------------------------------------------------------------------------


@dataclass
class FirstSighting:
    """A frame's best candidate, kept for the after-landing catch-up (#162)."""

    run_dir: Path
    record: FrameRecord
    region: Region
    timing: dict
    deferred: bool
    """Below the in-flight threshold: no request in flight."""

    @property
    def order(self) -> tuple:
        """Highest detector confidence first, then the earliest capture."""

        return (
            -self.region.detection.confidence,
            self.record.capture_time_ns,
            self.record.uav_id,
            str(self.region.candidate_id),
        )


@dataclass
class Scheduler:
    """Turns detector frames into requests: each frame's best candidate as a first sighting,
    and the newest frame every ``periodic.every_s`` of capture time. With an ``after_landing``
    section (#162), a first sighting below its in-flight threshold is deferred instead, and
    every first sighting is kept for the catch-up after landing."""

    settings: AnnotationSettings
    config: VlmConfig
    out_dir: Path
    annotator: Annotator
    next_periodic_ns: dict[str, int] = field(default_factory=dict)
    stats: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)
    first_sightings: list[FirstSighting] = field(default_factory=list)

    def frames(self, run_dir: Path, records: list[FrameRecord], timing: Callable) -> None:
        newest: dict[str, FrameRecord] = {}
        for record in records:
            self.stats["frames_seen"] += 1
            if record.status != "processed" or record.image is None:
                continue
            uav = record.uav_id
            if uav not in newest or record.capture_time_ns >= newest[uav].capture_time_ns:
                newest[uav] = record
            candidates = [r for r in record.regions if r.candidate]
            if not candidates:
                continue
            self.stats["frames_with_candidates"] += 1
            best = max(candidates, key=lambda r: (r.detection.confidence, -r.rank))
            stamp = timing(record)
            spec = self.settings.after_landing
            if spec is None:
                self.request("first_sighting", run_dir, record, best, stamp)
                continue
            deferred = best.detection.confidence < spec.in_flight_min_confidence
            self.first_sightings.append(FirstSighting(run_dir, record, best, stamp, deferred))
            if deferred:
                self.stats["deferred_first_sighting"] += 1
                self.annotator.log.deferred(run_dir, record, best, spec.in_flight_min_confidence)
            else:
                self.request("first_sighting", run_dir, record, best, stamp)
        for uav, record in newest.items():
            every_ns = round(self.settings.periodic.every_s * 1e9)
            due = self.next_periodic_ns.setdefault(uav, record.capture_time_ns + every_ns)
            if record.capture_time_ns >= due:
                self.next_periodic_ns[uav] = record.capture_time_ns + every_ns
                self.request("periodic", run_dir, record, None, timing(record))

    def after_landing_plan(self, finals: list[AnnotationStateRecord]) -> list[FirstSighting]:
        """Every first sighting without a completed in-flight description, in catch-up order."""

        described = {
            f.request.candidate_id
            for f in finals
            if f.request.kind == "first_sighting"
            and f.annotation.status is AnnotationStatus.COMPLETED
        }
        owed = [f for f in self.first_sightings if f.region.candidate_id not in described]
        return sorted(owed, key=lambda f: f.order)

    def reinspection(self, run_dir: Path, record: FrameRecord, region: Region, timing: dict):
        """A re-inspection request. Nothing triggers it in M2 (#103, #105)."""

        return self.request("reinspection", run_dir, record, region, timing)

    def request(
        self,
        kind: str,
        run_dir: Path,
        record: FrameRecord,
        region: Region | None,
        timing: dict,
    ) -> Request | None:
        try:
            built = self._build(kind, Path(run_dir), record, region, timing)
        except Exception as error:  # noqa: BLE001 - kept as evidence, never fatal
            self.stats["request_errors"] += 1
            self.errors.append(f"{record.image_id} {kind}: {type(error).__name__}: {error}"[:300])
            return None
        self.stats[f"requested_{kind}"] += 1
        self.annotator.submit(built)
        return built

    def _build(
        self, kind: str, run_dir: Path, record: FrameRecord, region: Region | None, timing: dict
    ) -> Request:
        images = self.config.images
        rgb = load_frame(run_dir, record)
        if region is None:
            window = centre_window(self.config, self.settings.periodic.crop_side_px)
            key = PERIODIC_KEY
        else:
            window = crop_window(region.detection.box, images)
            key = str(region.candidate_id)
        crop, context = make_images(rgb, window, images)
        # An after-landing request describes its first sighting's own capture (#162).
        capture_kind = "first_sighting" if kind == AFTER_LANDING else kind
        cid = capture_id(record.image.sha256, key, images.sha256, capture_kind)
        record_ = RequestRecord(
            annotation_id=uuid.uuid4(),
            kind=kind,
            uav_id=record.uav_id,
            capture_id=cid,
            capture_time_ns=record.capture_time_ns,
            image_id=record.image_id,
            camera_frame=record.camera_frame,
            source_run=str(run_dir),
            source_image=record.image,
            candidate_id=region.candidate_id if region else None,
            detection=region.detection if region else None,
            crop_box=window,
            crop=save_once(crop, self.out_dir, f"images/{cid}-crop.png"),
            context=save_once(context, self.out_dir, f"images/{cid}-context.png"),
            images_sha256=images.sha256,
        )
        return Request(
            record=record_,
            crop=crop,
            context=context,
            requested_at=now(),
            enqueued_at=0.0,
            timing=dict(timing),
        )


# -- following detector runs -------------------------------------------------------------


class ReplayFollower:
    """Releases a finished detector run's records at their capture-time pace (``speed`` ×)."""

    def __init__(self, run_dir: Path, speed: float, clock: Callable[[], float]) -> None:
        lines = (Path(run_dir) / "detections.jsonl").read_text().splitlines()
        self.records = sorted(
            (FrameRecord.model_validate_json(x) for x in lines if x.strip()),
            key=lambda r: r.capture_time_ns,
        )
        self.speed = speed
        self.clock = clock
        self._start: float | None = None
        self._next = 0

    @property
    def done(self) -> bool:
        return self._next >= len(self.records)

    def poll(self) -> list[FrameRecord]:
        if not self.records:
            return []
        if self._start is None:
            self._start = self.clock()
        elapsed_ns = (self.clock() - self._start) * self.speed * 1e9
        t0 = self.records[0].capture_time_ns
        released = []
        while not self.done and self.records[self._next].capture_time_ns - t0 <= elapsed_ns:
            released.append(self.records[self._next])
            self._next += 1
        return released


class FlightEnd:
    """Whether the flight has ended (#162), from the run's own inputs, never simulator truth:

    - PX4's landed and disarmed state in the run's timeline (``timeline.jsonl``, written from
      the backend's fleet view of PX4) after a sample in which it was armed;
    - or every followed detector run having ended (its ``summary.json``): no frame can follow;
    - in a replay, every record released.
    """

    def __init__(self, timeline: Path | None = None) -> None:
        self.timeline = Path(timeline) if timeline else None
        self._offset = 0
        self._partial = b""
        self.armed_seen = False
        self.reason: str | None = None

    def _landed(self) -> str | None:
        if self.timeline is None or not self.timeline.is_file():
            return None
        with open(self.timeline, "rb") as handle:
            handle.seek(self._offset)
            data = handle.read()
        self._offset += len(data)
        lines = (self._partial + data).split(b"\n")
        self._partial = lines.pop()
        for line in lines:
            try:
                sample = json.loads(line)
            except ValueError:
                continue
            if not isinstance(sample, dict):
                continue
            if sample.get("armed") is True:
                self.armed_seen = True
            elif self.armed_seen and sample.get("landed") is True and sample.get("armed") is False:
                return f"PX4 landed and disarmed (timeline sample at wall {sample.get('wall')})"
        return None

    def check(self, runs: list[Path], replay_done: bool | None = None) -> str | None:
        """The reason the flight has ended, once it has; ``replay_done`` only in a replay."""

        if self.reason is None:
            if replay_done is not None:
                self.reason = "every replayed detector record released" if replay_done else None
            elif reason := self._landed():
                self.reason = reason
            elif runs and all((Path(r) / "summary.json").is_file() for r in runs):
                self.reason = "every detector run ended"
        return self.reason


def live_timing(record: FrameRecord) -> dict:
    return {
        "source_received_wall_ns": record.timing.received_wall_ns,
        "detector_finished_wall_ns": record.timing.finished_wall_ns,
    }


def release_timing(record: FrameRecord) -> dict:
    stamp = time.time_ns()
    return {"source_received_wall_ns": stamp, "detector_finished_wall_ns": stamp}


def run_annotation(
    settings: AnnotationSettings,
    config: VlmConfig,
    load_model: Callable[[], VlmModel],
    log: AnnotationLog,
    detector_runs: list[Path],
    *,
    duration_s: float | None = None,
    stop_file: Path | None = None,
    replay_speed: float | None = None,
    flight_timeline: Path | None = None,
    wait_for_run_s: float = 120.0,
    poll_s: float = 0.05,
    clock: Callable[[], float] = time.monotonic,
    say: Callable[[str], None] = lambda text: print(text, file=sys.stderr, flush=True),
) -> tuple[dict, Annotator]:
    """Load the model, then follow the detector runs until the duration, the stop file or (a
    replay) the end of the records with nothing left to do. With an ``after_landing`` section
    (#162), once the flight has ended: the catch-up, then (live too) the end of the run."""

    runs = [Path(d) for d in detector_runs]
    refuse_sealed([str(d) for d in runs])
    if flight_timeline is not None:
        refuse_sealed([str(flight_timeline)])
    annotator = Annotator(settings, config, log, clock)
    annotator.load(load_model)
    log.write_manifest(
        model_status=annotator.model_status,
        model_load_s=annotator.load_s,
        model_load_error=annotator.load_error,
    )
    if annotator.model_status == "ready":
        say(f"[vlm] model ready in {annotator.load_s} s ({settings.model_label})")
    else:
        say(f"[vlm] model unavailable: {annotator.unavailable_reason}")
    annotator.start()
    scheduler = Scheduler(settings, config, log.out_dir, annotator)
    spec = settings.after_landing
    flight_end = FlightEnd(flight_timeline)
    phase = "in_flight"
    """``in_flight``, ``landing`` (the in-flight requests finish) or ``after_landing``."""
    plan: list[FirstSighting] = []
    cursor = 0
    """The next planned first sighting to request after landing."""
    after: dict = {
        "in_flight_min_confidence": spec.in_flight_min_confidence if spec else None,
        "flight_timeline": str(flight_timeline) if flight_timeline else None,
        "flight_ended": None,
        "flight_ended_wall_ns": None,
        "planned": None,
        "requested": 0,
        "ended_unstarted": 0,
        "done": False,
    }
    started = clock()
    try:
        if replay_speed is None:
            for run in runs:
                manifest = wait_for_run(run, wait_for_run_s)
                refuse_sealed([str(v) for v in manifest.get("conditions", {}).values()])
            followers = [
                (run, RecordFollower(run / "detections.jsonl"), live_timing) for run in runs
            ]
        else:
            followers = [
                (run, ReplayFollower(run, replay_speed, clock), release_timing) for run in runs
            ]
        say(f"[vlm] following {', '.join(str(r) for r in runs)}")
        while True:
            if phase == "in_flight":
                for run, follower, timing in followers:
                    records = follower.poll()
                    if records:
                        scheduler.frames(run, records, timing)
                replay_done = (
                    all(f.done for _, f, _ in followers) if replay_speed is not None else None
                )
                if spec is not None and (why := flight_end.check(runs, replay_done)):
                    # Everything the detector has written so far is still an in-flight frame.
                    for run, follower, timing in followers:
                        records = follower.poll()
                        if records:
                            scheduler.frames(run, records, timing)
                    phase = "landing"
                    after |= {"flight_ended": why, "flight_ended_wall_ns": time.time_ns()}
                    log.write_manifest(flight_ended=why, flight_ended_wall_ns=time.time_ns())
                    say(f"[vlm] flight ended: {why}; after landing once in-flight requests end")
            elif phase == "landing":
                if annotator.idle():
                    plan = scheduler.after_landing_plan(log.final_states())
                    after["planned"] = len(plan)
                    phase = "after_landing"
                    say(
                        f"[vlm] after landing: {len(plan)} first sighting(s) without an in-flight "
                        "description, highest detector confidence first"
                    )
            elif annotator.idle():  # after landing: one request at a time
                if cursor < len(plan):
                    sighting = plan[cursor]
                    cursor += 1
                    built = scheduler.request(
                        AFTER_LANDING,
                        sighting.run_dir,
                        sighting.record,
                        sighting.region,
                        sighting.timing,
                    )
                    after["requested"] += built is not None
                else:
                    after["done"] = True
                    say(f"[vlm] after landing: done ({len(plan)} requested)")
                    break
            annotator.sweep()
            if duration_s is not None and clock() - started >= duration_s:
                break
            if stop_file is not None and Path(stop_file).exists():
                break
            if spec is None and replay_speed is not None and all(f.done for _, f, _ in followers):
                if annotator.idle():
                    break
            time.sleep(poll_s)
    finally:
        left = annotator.close()
        if spec is not None and not after["done"]:
            # The run ended first: every first sighting still owed a description ends as an
            # after-landing request skipped with that reason, so none is silently dropped.
            if phase == "after_landing":
                owed = plan[cursor:]
            else:
                owed = scheduler.after_landing_plan(log.final_states())
                after["planned"] = len(owed)
            annotator.closed_reason = {
                "in_flight": f"{RUN_ENDED}: before the flight ended",
                "landing": f"{RUN_ENDED}: before the in-flight requests ended",
            }.get(phase, RUN_ENDED)
            for sighting in owed:
                built = scheduler.request(
                    AFTER_LANDING,
                    sighting.run_dir,
                    sighting.record,
                    sighting.region,
                    sighting.timing,
                )
                after["ended_unstarted"] += built is not None
    return {
        "model_status": annotator.model_status,
        "model_unavailable_reason": annotator.unavailable_reason,
        "model_load_s": annotator.load_s,
        "late_returns_after_timeout": annotator.late_returns,
        "late_return_ms": _stats(annotator.late_return_ms),
        "left_at_end": left,
        "scheduler": dict(scheduler.stats),
        "request_errors": scheduler.errors[:50],
        "detector_runs": [str(r) for r in runs],
        "replay_speed": replay_speed,
        "after_landing": after if spec is not None else None,
    }, annotator


# -- reading a run back (CLI status) -----------------------------------------------------


def read_states(out_dir: Path) -> list[AnnotationStateRecord]:
    path = Path(out_dir) / "annotations.jsonl"
    if not path.is_file():
        return []
    lines = path.read_text().split("\n")
    # A worker may be writing the last line right now: only complete lines are read.
    return [AnnotationStateRecord.model_validate_json(x) for x in lines[:-1] if x.strip()]


def latest_states(states: list[AnnotationStateRecord]) -> list[AnnotationStateRecord]:
    """Each annotation's latest state, in request order."""

    latest: dict[uuid.UUID, AnnotationStateRecord] = {}
    for state in states:
        latest[state.annotation.annotation_id] = state
    return list(latest.values())


def status_report(out_dir: Path, limit: int = 20) -> dict:
    """What a running or finished worker has recorded: counts and the newest states."""

    latest = latest_states(read_states(out_dir))
    counts: Counter = Counter()
    by_kind: dict[str, Counter] = {k: Counter() for k in KINDS}
    for state in latest:
        status = state.annotation.status.value
        code = reason_code(state.annotation.reason)
        counts[f"{status}: {code}" if code else status] += 1
        by_kind[state.request.kind][status] += 1
    newest = []
    for state in latest[-limit:]:
        a = state.annotation
        newest.append(
            {
                "annotation_id": str(a.annotation_id),
                "kind": state.request.kind,
                "capture_time_s": round(a.capture_time_ns / 1e9, 3),
                "candidate_id": str(state.request.candidate_id)
                if state.request.candidate_id
                else None,
                "status": a.status.value,
                "reason": a.reason,
                "answer": a.structured,
                "model": a.model,
                "label": state.model_label,
            }
        )
    manifest_path = Path(out_dir) / "run.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    deferred_path = Path(out_dir) / "deferred.jsonl"
    deferred = (
        deferred_path.read_text().count("\n") if deferred_path.is_file() else 0
    )  # complete lines only
    return {
        "run": str(out_dir),
        "model_status": manifest.get("model_status"),
        "model_label": manifest.get("model_label"),
        "requests": len(latest),
        "states": dict(sorted(counts.items())),
        "by_kind": {k: dict(v) for k, v in by_kind.items()},
        "deferred_in_flight": deferred,
        "flight_ended": manifest.get("flight_ended"),
        "newest": newest,
    }
