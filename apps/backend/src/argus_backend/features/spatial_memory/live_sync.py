"""Live synchronization of one UAV's observation journal into Spatial Memory (#95).

The executor journals what the vehicle's detector, depth stage, SLAM adapter and annotation
worker write, as one sequence of entries per journal stream, and uploads them in batches to
``POST /api/v1/executors/{id}/sync``. This module is the ground side:

**Receipt** (:func:`receive`). Each batch's files are written to the managed store first
(content-addressed, fsynced), then the entries are recorded in one transaction. The reply
acknowledges the highest *contiguous* sequence durably received together with every file its
entries need; the executor keeps everything after it. A repeated entry with the same content
is a repeat; with other content it is refused (409). Entries after a gap (a reordered batch)
are kept but not acknowledged until the gap is filled. An entry whose file has not arrived
is not acknowledged, and the reply names the missing file.

**Application** (:func:`apply_stream`), in sequence order, after receipt has committed:
- SLAM records, alignment versions and PX4 reference samples feed one estimator view per
  stream (:class:`SlamBuilder`);
- a sighting waits (staged, acknowledged) until its dependencies are known: the rig
  calibration, the airborne window (#92's gate, from PX4's local position) and its capture
  pose (the estimator's sample of that capture, or the estimator having moved on); it is then
  recorded under the shared identity (:func:`observation_identity`) with its depth pending;
- a stream whose journal follows no SLAM run (#190) has no position source: its sightings wait
  for nothing but the calibration and the airborne gate, and are recorded unplaced
  (``no_position_source``). Its gate reads the executor's own PX4 local-position samples
  (``local_position`` entries), which decide the gate only and are never a capture pose;
- a depth record joins its sighting as a depth update and a new estimate version;
- an annotation state binds to its sighting or frame exactly as #94's after-flight binding;
- the vehicle's own refusals (``buffer_full``) are recorded and shown.

Every round that adds estimates publishes one memory revision. Nothing here edits evidence.
Reconnection only synchronizes data; it never creates or launches a mission.
"""

import base64
import binascii
import hashlib
import json
import logging
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.features.spatial_memory import artifacts as store
from argus_backend.features.spatial_memory.annotation_runs import (
    KINDS as ANNOTATION_KINDS,
)
from argus_backend.features.spatial_memory.annotation_runs import (
    SIGHTING_KINDS,
    STATE_KIND,
    BindResult,
    Chain,
    bind_frame,
    bind_sighting,
)
from argus_backend.features.spatial_memory.depth_updates import (
    DepthConflict,
    depth_update,
    join_depth,
    latest_estimate,
    reestimate,
)
from argus_backend.features.spatial_memory.ingest import (
    next_memory_revision,
    observation_identity,
    pending_depth,
    record_alignment,
    record_link,
    record_observation,
    record_pose,
    write_estimate,
)
from argus_backend.features.spatial_memory.models import (
    FrameAnnotationRecord,
    MemoryRevision,
    ObservationRecord,
    SemanticAnnotationRecord,
    SyncArtifact,
    SyncEntry,
    SyncStream,
)
from argus_backend.features.spatial_memory.projection import (
    Calibration,
    ProjectionInputError,
    project,
    unplaced,
)
from argus_backend.features.spatial_memory.sources import (
    PENDING_DEPTH,
    TAKEOFF_CLIMB_M,
    SlamBuilder,
    SlamRun,
    SourceError,
    SourceFile,
    depth_pixel,
    local_up,
    make_sighting,
)
from argus_backend.infrastructure.database import Database, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import RejectionReason
from argus_contracts.observations import Detection, Observation, SemanticAnnotation
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
SLAM_KINDS = ("slam_record", "alignment", "reference")
POSITION_KINDS = ("local_position",)
"""The executor's own PX4 local-position samples (#190): the airborne gate's source when the
journal follows no SLAM run."""
EntryKind = Literal[
    "config",
    "calibration",
    "stage",
    "source_end",
    "sighting",
    "depth",
    "slam_record",
    "alignment",
    "reference",
    "local_position",
    "annotation_state",
    "refusal",
]
POSE_WAIT_NS = 5_000_000_000
"""A sighting without a pose sample of its capture is recorded once the estimator's records
have moved this far past the capture (or the estimator has stopped)."""
MAX_ROUNDS = 64
_SHA = r"^sha256:[0-9a-f]{64}$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SyncFile(_Model):
    """A file one of the batch's entries needs, sent once."""

    sha256: str = Field(pattern=_SHA)
    media_type: str = Field(min_length=1, max_length=100)
    suffix: str = Field(pattern=r"^(\.[A-Za-z0-9]{1,8})?$")
    size_bytes: int = Field(ge=0)
    data_base64: str


class SyncEntryIn(_Model):
    sequence: int = Field(ge=1)
    kind: EntryKind
    key: str = Field(min_length=1, max_length=200)
    body: dict[str, Any]
    artifacts: list[str] = Field(default_factory=list, max_length=16)
    """The files (``sha256:…``) this entry needs."""


class SyncBatch(_Model):
    schema_version: Literal[1]
    stream_id: UUID
    entries: list[SyncEntryIn] = Field(default_factory=list, max_length=1000)
    files: list[SyncFile] = Field(default_factory=list, max_length=400)
    journal: dict[str, Any] | None = None
    """The executor's journal status: buffer use and limit, refusals, paused sources."""


class SyncAck(_Model):
    stream_id: UUID
    run_id: UUID
    acked_through: int
    """Every entry up to here, with its files, is durably received: the executor may drop it."""
    highest_received: int
    missing_files: list[str]
    """Files entries after ``acked_through`` still need; send them again."""
    received: int
    repeats: int
    files_stored: int
    applied: int
    waiting: int
    excluded: int
    refused: int
    memory_revisions: list[int]


def _content_sha256(entry: SyncEntryIn) -> str:
    canonical = json.dumps(
        {"kind": entry.kind, "key": entry.key, "body": entry.body, "artifacts": entry.artifacts},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


# --- receipt -------------------------------------------------------------------------------


def receive(
    database: Database, data_dir: Path, uav_id: str, batch: SyncBatch, now: datetime
) -> SyncAck:
    """Record a batch durably, acknowledge contiguously, then apply what it made ready."""

    with database.unit_of_work() as session:
        lock_for_write(session)
        stream = session.get(SyncStream, batch.stream_id)
        if stream is None:
            run = require_active_run(session)  # 409 no_active_run: the executor retries
            stream = SyncStream(
                stream_id=batch.stream_id,
                uav_id=uav_id,
                run_id=run.run_id,
                acked_through=0,
                highest_received=0,
                stages_json="{}",
                alignment_applied=False,
                created_at=now,
                last_contact_at=now,
            )
            session.add(stream)
            record_event(
                session,
                "ObservationSyncStarted",
                run_id=run.run_id,
                payload={"stream_id": str(batch.stream_id), "uav_id": uav_id},
            )
        elif stream.uav_id != uav_id:
            raise RejectionError(
                403, RejectionReason.WRONG_PRINCIPAL, "the stream belongs to another UAV"
            )
        run_id = stream.run_id

    # Files first: content-addressed and fsynced, so a crash leaves at most an unreferenced
    # file (``verify`` reports it), never an acknowledged entry without its file.
    written: list[tuple[SyncFile, Path, int]] = []
    for item in batch.files:
        try:
            data = base64.b64decode(item.data_base64, validate=True)
        except (binascii.Error, ValueError):
            continue
        digest = hashlib.sha256(data).hexdigest()
        if "sha256:" + digest != item.sha256:
            continue  # corrupted in transit: reported missing, so the executor sends it again
        written.append(
            (item, store.store_bytes(data, digest, item.suffix, data_dir, run_id), len(data))
        )

    received = repeats = 0
    with database.unit_of_work() as session:
        lock_for_write(session)
        stream = session.get(SyncStream, batch.stream_id)
        for item, path, size in written:
            if session.get(SyncArtifact, (run_id, item.sha256)) is None:
                session.add(
                    SyncArtifact(
                        run_id=run_id,
                        sha256=item.sha256,
                        path=path.resolve().relative_to(data_dir.resolve()).as_posix(),
                        size_bytes=size,
                        media_type=item.media_type,
                        stream_id=stream.stream_id,
                        received_at=now,
                    )
                )
        session.flush()
        for entry in sorted(batch.entries, key=lambda e: e.sequence):
            content = _content_sha256(entry)
            existing = session.get(SyncEntry, (stream.stream_id, entry.sequence))
            if existing is not None:
                if existing.content_sha256 != content:
                    raise RejectionError(
                        409,
                        RejectionReason.HASH_MISMATCH,
                        f"sequence {entry.sequence} was already received with other content",
                    )
                repeats += 1
                continue
            session.add(
                SyncEntry(
                    stream_id=stream.stream_id,
                    sequence=entry.sequence,
                    kind=entry.kind,
                    key=entry.key,
                    body_json=json.dumps(entry.body, sort_keys=True),
                    artifacts_json=json.dumps(entry.artifacts),
                    content_sha256=content,
                    state="received",
                    detail=None,
                    received_at=now,
                    applied_at=None,
                )
            )
            received += 1
        session.flush()
        missing: list[str] = []
        sequence = stream.acked_through + 1
        while (entry := session.get(SyncEntry, (stream.stream_id, sequence))) is not None:
            need = [
                sha
                for sha in json.loads(entry.artifacts_json)
                if session.get(SyncArtifact, (run_id, sha)) is None
            ]
            if need:
                missing.extend(need)
                break
            sequence += 1
        stream.acked_through = sequence - 1
        for entry in batch.entries:
            if entry.sequence > stream.acked_through:
                missing.extend(
                    sha
                    for sha in entry.artifacts
                    if session.get(SyncArtifact, (run_id, sha)) is None
                )
        stream.highest_received = max(
            [stream.highest_received, *(e.sequence for e in batch.entries)]
        )
        if batch.journal is not None:
            stream.journal_json = json.dumps(batch.journal, sort_keys=True)
        stream.last_contact_at = now
        acked = stream.acked_through
        highest = stream.highest_received

    result = apply_stream(database, data_dir, batch.stream_id, now)
    return SyncAck(
        stream_id=batch.stream_id,
        run_id=run_id,
        acked_through=acked,
        highest_received=highest,
        missing_files=sorted(set(missing)),
        received=received,
        repeats=repeats,
        files_stored=len(written),
        applied=result.outcomes["applied"] + result.outcomes["repeat"],
        waiting=result.waiting,
        excluded=result.outcomes["excluded"],
        refused=result.outcomes["refused"],
        memory_revisions=result.revisions,
    )


# --- application ---------------------------------------------------------------------------


@dataclass
class ApplyResult:
    outcomes: Counter = field(default_factory=Counter)
    waiting: int = 0
    revisions: list[int] = field(default_factory=list)


@dataclass
class _Outcome:
    state: str
    detail: str | None = None


_APPLIED = _Outcome("applied")
_DEFER = _Outcome("waiting", "next memory revision")

_LOCK = threading.Lock()
_BUILDERS: dict[UUID, tuple[int, SlamBuilder]] = {}
"""Per stream: the estimator view built from its applied SLAM entries, and the last sequence
added. Process memory only; rebuilt from the entries after a backend restart."""
_POSITIONS: dict[UUID, tuple[int, list[tuple[int, float]]]] = {}
"""Per stream: the executor's PX4 local-position samples (time ns, up m) so far, and the last
sequence added (#190). Process memory only, like :data:`_BUILDERS`."""


def apply_stream(database: Database, data_dir: Path, stream_id: UUID, now: datetime) -> ApplyResult:
    """Apply every acknowledged entry whose dependencies are met, in rounds of one memory
    revision each (a sighting gets at most one new estimate per revision)."""

    result = ApplyResult()
    with _LOCK:
        for _ in range(MAX_ROUNDS):
            try:
                with database.unit_of_work() as session:
                    lock_for_write(session)
                    deferred = _Round(session, data_dir, stream_id, now, result).run()
            except Exception:
                _BUILDERS.pop(stream_id, None)
                _POSITIONS.pop(stream_id, None)
                raise
            if not deferred:
                break
        with database.unit_of_work() as session:
            result.waiting = session.scalar(
                select(func.count())
                .select_from(SyncEntry)
                .where(SyncEntry.stream_id == stream_id, SyncEntry.state == "waiting")
            )
    return result


class _Round:
    def __init__(
        self, session: Session, data_dir: Path, stream_id: UUID, now: datetime, result: ApplyResult
    ) -> None:
        self.session = session
        self.data_dir = data_dir
        self.stream = session.get(SyncStream, stream_id)
        self.now = now
        self.result = result
        self.revision: int | None = None
        self.estimated: set[UUID] = set()
        self.causes: Counter = Counter()
        self.added = 0
        self.estimates = 0
        self.deferred = False
        self.progress = 0
        self.still_waiting = 0
        self.sequences: list[int] = []
        self._slam: SlamRun | None = None
        self._calibration: Calibration | None = None
        self.stages = json.loads(self.stream.stages_json)
        self.config = json.loads(self.stream.config_json) if self.stream.config_json else {}

    # -- shared views -----------------------------------------------------------------------

    @property
    def run_id(self) -> UUID:
        return self.stream.run_id

    def next_revision(self) -> int:
        if self.revision is None:
            self.revision = next_memory_revision(self.session, self.run_id)
        return self.revision

    def builder(self) -> SlamBuilder:
        """Bring the stream's estimator view up to the acknowledged SLAM entries, in order."""

        last, builder = _BUILDERS.get(self.stream.stream_id, (0, None))
        if builder is None:
            builder = SlamBuilder(Path(f"sync/{self.stream.uav_id}/{self.stream.stream_id}"))
        entries = self.session.scalars(
            select(SyncEntry)
            .where(
                SyncEntry.stream_id == self.stream.stream_id,
                SyncEntry.kind.in_(SLAM_KINDS),
                SyncEntry.sequence > last,
                SyncEntry.sequence <= self.stream.acked_through,
            )
            .order_by(SyncEntry.sequence)
        )
        for entry in entries:
            last = entry.sequence
            if entry.state in ("refused", "excluded"):
                continue
            body = json.loads(entry.body_json)
            fresh = entry.state in ("received", "waiting")
            try:
                if entry.kind == "slam_record":
                    builder.add(body["line"])
                elif entry.kind == "alignment":
                    builder.add_alignment(body["line"])
                else:
                    builder.add_reference(body["line"])
            except (SourceError, KeyError, ValueError, TypeError) as error:
                if fresh:
                    self._mark(entry, _Outcome("refused", f"{type(error).__name__}: {error}"))
                continue
            if fresh:
                self._mark(entry, _APPLIED)
        _BUILDERS[self.stream.stream_id] = (last, builder)
        return builder

    def local_positions(self) -> list[tuple[int, float]]:
        """The executor's PX4 local-position samples acknowledged so far (#190), in order."""

        last, samples = _POSITIONS.get(self.stream.stream_id, (0, None))
        if samples is None:
            samples = []
        entries = self.session.scalars(
            select(SyncEntry)
            .where(
                SyncEntry.stream_id == self.stream.stream_id,
                SyncEntry.kind.in_(POSITION_KINDS),
                SyncEntry.sequence > last,
                SyncEntry.sequence <= self.stream.acked_through,
            )
            .order_by(SyncEntry.sequence)
        )
        for entry in entries:
            last = entry.sequence
            if entry.state in ("refused", "excluded"):
                continue
            fresh = entry.state in ("received", "waiting")
            try:
                sample = local_up(json.loads(entry.body_json)["line"])
            except (KeyError, ValueError, TypeError) as error:
                if fresh:
                    self._mark(entry, _Outcome("refused", f"{type(error).__name__}: {error}"))
                continue
            if sample is not None:
                samples.append(sample)
            if fresh:
                self._mark(entry, _APPLIED)
        _POSITIONS[self.stream.stream_id] = (last, samples)
        return samples

    def no_position_source(self) -> bool:
        """The journal follows no SLAM run (#190): sightings are recorded unplaced."""

        sources = self.config.get("sources")
        return isinstance(sources, dict) and sources.get("slam") is None

    def slam(self) -> SlamRun | None:
        if self._slam is None:
            builder = self.builder()
            if builder.declaration is None:
                return None
            self._slam = builder.build()
        return self._slam

    def slam_ended(self) -> bool:
        return bool(self.stages.get("slam", {}).get("ended"))

    def calibration(self) -> Calibration:
        if self._calibration is None:
            path = self.file(self.stream.calibration_artifact_sha256)
            self._calibration = Calibration.parse(path.read_bytes(), self.stream.calibration_sha256)
        return self._calibration

    def file(self, sha256: str) -> Path:
        row = self.session.get(SyncArtifact, (self.run_id, sha256))
        if row is None:
            raise SourceError(f"file {sha256} has not been received")
        return self.data_dir / row.path

    def resolve(self, _folder: Path, ref: dict) -> Path:
        return self.file(ref["sha256"])

    def observation(self, candidate_id: UUID) -> ObservationRecord | None:
        return self.session.get(ObservationRecord, observation_identity(self.run_id, candidate_id))

    def sighting_entry(self, candidate_id: str) -> SyncEntry | None:
        return self.session.scalars(
            select(SyncEntry).where(
                SyncEntry.stream_id == self.stream.stream_id,
                SyncEntry.key == f"sighting:{candidate_id}",
            )
        ).first()

    def no_sighting(self, candidate_id: str) -> _Outcome:
        """A dependent of a region that has no sighting (yet)."""

        entry = self.sighting_entry(candidate_id)
        if entry is not None and entry.state in ("excluded", "refused"):
            return _Outcome(
                "excluded", f"no_sighting: the region was {entry.state} ({entry.detail})"
            )
        refusal = self.session.scalars(
            select(SyncEntry).where(
                SyncEntry.stream_id == self.stream.stream_id,
                SyncEntry.key == f"refusal:sighting:{candidate_id}",
            )
        ).first()
        if refusal is not None:
            return _Outcome("excluded", "no_sighting: the vehicle refused it (buffer_full)")
        return _Outcome("waiting", "awaiting_sighting")

    def claim_estimate(self, observation_id: UUID) -> bool:
        """Reserve this round's one new estimate of a sighting; False: wait for the next."""

        if observation_id in self.estimated:
            self.deferred = True
            return False
        self.estimated.add(observation_id)
        return True

    # -- the round --------------------------------------------------------------------------

    def run(self) -> bool:
        self.builder()
        self.local_positions()
        self._first_alignment()
        entries = list(
            self.session.scalars(
                select(SyncEntry)
                .where(
                    SyncEntry.stream_id == self.stream.stream_id,
                    SyncEntry.state.in_(("received", "waiting")),
                    SyncEntry.sequence <= self.stream.acked_through,
                    SyncEntry.kind.not_in(SLAM_KINDS + POSITION_KINDS),
                )
                .order_by(SyncEntry.sequence)
            )
        )
        for entry in entries:
            handler = getattr(self, f"_on_{entry.kind}")
            try:
                with self.session.begin_nested():
                    outcome = handler(entry, json.loads(entry.body_json))
            except (SourceError, ProjectionInputError, ValueError, KeyError, TypeError) as error:
                outcome = _Outcome("refused", f"{type(error).__name__}: {error}")
            if outcome is _DEFER:
                self.deferred = True
            if outcome.state == "waiting":
                self.still_waiting += 1
            else:
                self.progress += 1
            self._mark(entry, outcome)
        self.stream.stages_json = json.dumps(self.stages, sort_keys=True)
        self._publish()
        # Another round when something waits for the next revision, or when this round's
        # progress (a stage that ended, a pose, the calibration) may release what waits.
        return self.deferred or (self.progress > 0 and self.still_waiting > 0)

    def _mark(self, entry: SyncEntry, outcome: _Outcome) -> None:
        if (entry.state, entry.detail) == (outcome.state, outcome.detail):
            return
        entry.state = outcome.state
        entry.detail = (outcome.detail or None) and outcome.detail[:500]
        if outcome.state != "waiting":
            entry.applied_at = self.now
            self.result.outcomes[outcome.state] += 1
            self.sequences.append(entry.sequence)

    def _publish(self) -> None:
        if not self.estimates:
            return
        revision = self.next_revision()
        summary = {
            "source": "live-sync",
            "stream_id": str(self.stream.stream_id),
            "uav_id": self.stream.uav_id,
            "sequences": [min(self.sequences), max(self.sequences)] if self.sequences else None,
            "acked_through": self.stream.acked_through,
            "causes": dict(self.causes),
        }
        self.session.add(
            MemoryRevision(
                revision_id=uuid4(),
                run_id=self.run_id,
                revision=revision,
                cause="live sync: " + ", ".join(sorted(self.causes)),
                observations_added=self.added,
                estimates_added=self.estimates,
                published_at=self.now,
                inputs_json=json.dumps(summary, sort_keys=True),
            )
        )
        record_event(
            self.session,
            "MemoryRevisionPublished",
            run_id=self.run_id,
            payload={
                "memory_revision": revision,
                "observations_added": self.added,
                "estimates_added": self.estimates,
            }
            | summary,
        )
        self.result.revisions.append(revision)

    def _first_alignment(self) -> None:
        """The estimator's first alignment version arrived: estimate again every sighting of this
        stream estimated without one. Later versions apply only to later estimates (#92)."""

        if self.stream.alignment_applied:
            return
        slam = self.slam()
        if slam is None or not slam.alignments:
            return
        self.stream.alignment_applied = True
        rows = self.session.scalars(
            select(ObservationRecord)
            .where(
                ObservationRecord.run_id == self.run_id,
                ObservationRecord.uav_id == self.stream.uav_id,
            )
            .order_by(ObservationRecord.capture_time_ns)
        )
        for row in rows:
            latest = latest_estimate(self.session, row.observation_id)
            if latest is None or latest.alignment_id is not None:
                continue
            if not self.claim_estimate(row.observation_id):
                continue
            self._reestimate(row, "alignment available")

    def _reestimate(self, row: ObservationRecord, cause: str) -> None:
        update = depth_update(self.session, row.observation_id)
        observation = Observation.model_validate_json(row.observation_json)
        pending = update is None and observation.depth.method_version == PENDING_DEPTH
        pixel = None
        if update is not None:
            pixel = depth_pixel(json.loads(update.depth_json)["identity"]["sample"])
        elif not pending and row.evidence_json:
            sample = (json.loads(row.evidence_json).get("depth") or {}).get("sample")
            pixel = depth_pixel(sample) if sample else None
        reestimate(
            self.session,
            row,
            depth=pixel,
            depth_pending_now=pending,
            revision=self.next_revision(),
            slam=self.slam(),
            calibration=self.calibration(),
            cause=cause,
            now=self.now,
        )
        self.causes[cause] += 1
        self.estimates += 1

    # -- handlers (one per entry kind) ------------------------------------------------------

    def _on_config(self, entry: SyncEntry, body: dict) -> _Outcome:
        self.stream.config_json = json.dumps(body, sort_keys=True)
        self.config = body
        return _APPLIED

    def _on_calibration(self, entry: SyncEntry, body: dict) -> _Outcome:
        sha = body["sha256"]
        if self.stream.calibration_sha256 not in (None, sha):
            return _Outcome("refused", "the stream already has another rig calibration")
        Calibration.parse(self.file(sha).read_bytes(), sha)  # refuse one the projection cannot use
        self.stream.calibration_sha256 = sha
        self.stream.calibration_artifact_sha256 = sha
        self._calibration = None
        return _APPLIED

    def _on_stage(self, entry: SyncEntry, body: dict) -> _Outcome:
        stage = self.stages.setdefault(body["stage"], {"ended": False})
        stage |= {"folder": body.get("folder"), "manifest": body.get("manifest")}
        return _APPLIED

    def _on_source_end(self, entry: SyncEntry, body: dict) -> _Outcome:
        self.stages.setdefault(body["stage"], {})["ended"] = True
        return _APPLIED

    def _on_refusal(self, entry: SyncEntry, body: dict) -> _Outcome:
        record_event(
            self.session,
            "ObservationRefusedOnVehicle",
            run_id=self.run_id,
            sim_time_ns=body.get("capture_time_ns"),
            payload=body | {"uav_id": self.stream.uav_id, "stream_id": str(self.stream.stream_id)},
        )
        return _Outcome("applied", body.get("reason"))

    def _gate(self, capture_time_ns: int) -> tuple[str, str | None, dict]:
        """#92's airborne gate, decided live from PX4's local position as it arrives.

        With SLAM, the samples are the ones the SLAM adapter logged, and the gate's source ends
        with the SLAM run. With no SLAM (#190) they are the executor's own, and the source ends
        with the detector: no later sighting can arrive, and the samples journaled before its
        end cover every capture.
        """

        if not self.config.get("airborne_gate", True):
            return "ok", None, {"status": "not_applied", "detail": "gate off in the journal"}
        if self.no_position_source():
            samples = sorted(self.local_positions())
            ended = bool(self.stages.get("detector", {}).get("ended"))
            source = "px4/vehicle_local_position via the executor, live"
        else:
            samples = sorted(self.builder().references)
            ended = self.slam_ended()
            source = "px4/vehicle_local_position via the SLAM adapter, live"
        if not samples:
            if ended:
                return "ok", None, {"status": "no_references", "detail": "gate not applied"}
            return "wait", "awaiting_references", {}
        ground = samples[0][1]
        airborne = [t for t, up in samples if up - ground >= TAKEOFF_CLIMB_M]
        info = {
            "status": "window",
            "rule": f"PX4 local position at least {TAKEOFF_CLIMB_M} m above its first sample",
            "source": source,
            "start_ns": airborne[0] if airborne else None,
            "decided_with_samples": len(samples),
        }
        if not airborne:
            return (
                ("excluded", "never_airborne", info) if ended else ("wait", "awaiting_takeoff", {})
            )
        if capture_time_ns < airborne[0]:
            return "excluded", "before_takeoff", info
        if capture_time_ns <= airborne[-1]:
            return "ok", None, info
        if ended:
            return "excluded", "after_landing", info
        return "wait", "awaiting_airborne_window", {}

    def _on_sighting(self, entry: SyncEntry, body: dict) -> _Outcome:
        frame, region = body["frame"], body["region"]
        candidate_id = UUID(region["candidate_id"])
        if not region.get("candidate"):
            return _Outcome("refused", "a region below the candidate threshold is not a sighting")
        detection = Detection.model_validate(region["detection"])
        capture_time_ns = int(frame["capture_time_ns"])
        row = self.observation(candidate_id)
        if row is not None:
            recorded = Observation.model_validate_json(row.observation_json)
            same = (
                row.capture_time_ns == capture_time_ns
                and recorded.detection == detection
                and recorded.left_image.sha256 == frame["image"]["sha256"]
            )
            if not same:
                return _Outcome("refused", "conflict: the region is recorded with other evidence")
            return _Outcome("repeat", "already recorded (live or after-flight ingest)")
        if self.stream.calibration_sha256 is None:
            return _Outcome("waiting", "awaiting_calibration")
        slam = None
        if not self.no_position_source():
            slam = self.slam()
            if slam is None:
                return _Outcome("waiting", "awaiting_estimator_declaration")
        verdict, reason, gate = self._gate(capture_time_ns)
        if verdict == "wait":
            return _Outcome("waiting", reason)
        if verdict == "excluded":
            return _Outcome("excluded", reason)
        pose = slam.pose_at(capture_time_ns) if slam is not None else None
        if (
            slam is not None
            and pose is None
            and not self.slam_ended()
            and (self.builder().last_time_ns or 0) < capture_time_ns + POSE_WAIT_NS
        ):
            return _Outcome("waiting", "awaiting_pose")
        observation_id = observation_identity(self.run_id, candidate_id)
        self.claim_estimate(observation_id)
        left = SourceFile(
            self.file(frame["image"]["sha256"]),
            frame["image"]["sha256"],
            frame["image"]["media_type"],
        )
        sighting = make_sighting(frame, region, None, left=left, pending_depth=True)
        sighting.evidence["detector"]["image_path"] = (
            f"{body.get('folder')}/{frame['image']['path']}"
        )
        calibration = self.calibration()
        if sighting.camera_frame != calibration.left_frame:
            raise SourceError(
                f"camera {sighting.camera_frame} is not the calibration's left camera"
            )
        alignment = None
        if slam is not None and slam.alignments:
            alignment = slam.alignment_at(
                pose.availability_time_ns if pose is not None else capture_time_ns
            )
        projection = pending_depth(
            unplaced(
                capture_time_ns=capture_time_ns,
                camera_frame=sighting.camera_frame,
                depth=None,
                calibration=calibration,
            )
            if slam is None
            else project(
                capture_time_ns=capture_time_ns,
                camera_frame=sighting.camera_frame,
                depth=None,
                calibration=calibration,
                pose=pose,
                tracking_at=slam.tracking_at(capture_time_ns),
                alignment=alignment,
                links=slam.links,
            )
        )
        revision = self.next_revision()
        pose_row = record_pose(self.session, self.run_id, pose)
        for label in projection.links_used:
            if slam is not None and label in slam.link_records:
                record_link(self.session, self.run_id, label, slam)
        alignment_row = (
            record_alignment(self.session, self.run_id, slam, alignment, self.now)
            if slam is not None and alignment
            else None
        )
        calibration_artifact = store.reference(
            self.session,
            self.file(self.stream.calibration_artifact_sha256),
            data_dir=self.data_dir,
            run_id=self.run_id,
            media_type="application/json",
        )
        sequence = self.session.scalar(
            select(func.count())
            .select_from(ObservationRecord)
            .where(ObservationRecord.run_id == self.run_id)
        )
        observation, row = record_observation(
            self.session,
            sighting,
            pose,
            stored={"left": left.path},
            run_id=self.run_id,
            data_dir=self.data_dir,
            sequence=sequence,
            calibration_artifact=calibration_artifact,
            calibration_sha256=self.stream.calibration_sha256,
            pose_row=pose_row,
            anchors=slam.anchors_of(pose) if slam is not None else [],
            now=self.now,
            producer="live-sync",
            extra_evidence={
                "sync": {
                    "stream_id": str(self.stream.stream_id),
                    "sequence": entry.sequence,
                    "received_at": entry.received_at.isoformat(),
                },
                "airborne_window": gate,
            },
        )
        estimate = write_estimate(
            self.session,
            observation=observation,
            projection=projection,
            pose=pose,
            alignment=alignment,
            revision=revision,
            pose_row=pose_row,
            alignment_row=alignment_row,
            slam=slam,
            now=self.now,
        )
        record_event(
            self.session,
            "ObservationRecorded",
            run_id=self.run_id,
            sim_time_ns=capture_time_ns,
            payload={
                "observation_id": str(observation.observation_id),
                "uav_id": observation.uav_id,
                "detection_candidate_id": str(candidate_id),
                "estimate_id": str(estimate.estimate_id),
                "status": estimate.status,
                "unresolved_reason": estimate.unresolved_reason,
                "source": "live-sync",
                "sync_sequence": entry.sequence,
            },
        )
        self.causes["sightings recorded"] += 1
        self.added += 1
        self.estimates += 1
        return _APPLIED

    def _on_depth(self, entry: SyncEntry, body: dict) -> _Outcome:
        record = body["record"]
        row = self.observation(UUID(record["candidate_id"]))
        if row is None:
            return self.no_sighting(record["candidate_id"])
        if not self.claim_estimate(row.observation_id):
            return _DEFER

        def stored(ref: dict | None) -> Path | None:
            return self.file(ref["sha256"]) if ref else None

        try:
            outcome = join_depth(
                self.session,
                self.data_dir,
                row=row,
                depth=record,
                right=stored(record.get("right_image")),
                disparity=stored(record.get("disparity")),
                source="live-sync",
                revision=self.next_revision(),
                slam=self.slam(),
                calibration=self.calibration(),
                now=self.now,
            )
        except DepthConflict as error:
            return _Outcome("refused", f"conflict: {error}")
        if not outcome.joined:
            return _Outcome("repeat", "the same depth is already recorded")
        self.causes["depth joined"] += 1
        self.estimates += 1
        return _APPLIED

    def _on_annotation_state(self, entry: SyncEntry, body: dict) -> _Outcome:
        line = body["line"]
        if line.get("kind") != STATE_KIND:
            return _Outcome("refused", "not an annotation state")
        annotation = SemanticAnnotation.model_validate(line["annotation"])
        request = line["request"]
        kind = request["kind"]
        if kind not in ANNOTATION_KINDS:
            return _Outcome("refused", f"unknown request kind {kind!r}")
        if (str(annotation.annotation_id), str(annotation.capture_id)) != (
            request["annotation_id"],
            request["capture_id"],
        ):
            return _Outcome("refused", "the annotation is not its request's")
        folder = Path(body.get("folder") or ".")
        bind = BindResult(run_id=self.run_id, annotation_run=str(folder))
        if kind in SIGHTING_KINDS:
            if self.observation(UUID(request["candidate_id"])) is None:
                return self.no_sighting(request["candidate_id"])
            table, binder = SemanticAnnotationRecord, bind_sighting
        else:
            table, binder = FrameAnnotationRecord, bind_frame
        recorded = [
            SemanticAnnotation.model_validate_json(r.annotation_json)
            for r in self.session.scalars(
                select(table)
                .where(table.annotation_id == annotation.annotation_id)
                .order_by(table.state_index)
            )
        ]
        if annotation in recorded:
            return _Outcome("repeat", "state already recorded (live or after-flight binding)")
        chain = Chain(
            request=request, model_label=line["model_label"], states=[*recorded, annotation]
        )
        binder(self.session, self.data_dir, folder, self.run_id, chain, bind, self.resolve)
        return _APPLIED


# --- reading -------------------------------------------------------------------------------


def sync_status(session: Session, run_id: UUID) -> list[dict]:
    """Each journal stream of the run: how far it is received and applied, what waits and
    why, what was excluded or refused, and the vehicle's own buffer report."""

    out = []
    for stream in session.scalars(
        select(SyncStream).where(SyncStream.run_id == run_id).order_by(SyncStream.created_at)
    ):
        of_stream = SyncEntry.stream_id == stream.stream_id

        def count(*columns, where=None, of_stream=of_stream):
            query = select(*columns, func.count()).where(of_stream)
            if where is not None:
                query = query.where(where)
            return session.execute(query.group_by(*columns)).all()

        waiting = Counter(
            {
                detail or "unknown": n
                for detail, n in count(SyncEntry.detail, where=SyncEntry.state == "waiting")
            }
        )
        excluded: Counter = Counter()
        for detail, n in count(SyncEntry.detail, where=SyncEntry.state == "excluded"):
            excluded[(detail or "unknown").split(":", 1)[0]] += n
        refusals: Counter = Counter()
        for (body,) in session.execute(
            select(SyncEntry.body_json).where(of_stream, SyncEntry.kind == "refusal")
        ):
            refusals[json.loads(body).get("reason", "unknown")] += 1
        refused = [
            {"sequence": e.sequence, "kind": e.kind, "detail": e.detail}
            for e in session.scalars(
                select(SyncEntry)
                .where(of_stream, SyncEntry.state == "refused")
                .order_by(SyncEntry.sequence.desc())
                .limit(20)
            )
        ]
        out.append(
            {
                "stream_id": str(stream.stream_id),
                "uav_id": stream.uav_id,
                "acked_through": stream.acked_through,
                "highest_received": stream.highest_received,
                "entries": {state: n for state, n in count(SyncEntry.state)},
                "kinds": {kind: n for kind, n in count(SyncEntry.kind)},
                "waiting": dict(waiting),
                "excluded": dict(excluded),
                "refused": refused[::-1],
                "vehicle_refusals": dict(refusals),
                "journal": json.loads(stream.journal_json) if stream.journal_json else None,
                "stages": json.loads(stream.stages_json),
                "last_contact_at": stream.last_contact_at,
            }
        )
    return out
