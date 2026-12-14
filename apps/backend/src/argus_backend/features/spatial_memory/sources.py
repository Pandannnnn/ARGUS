"""Read the run folders of detection (#87), stereo depth (#88) and SLAM (#91/#99).

Until synchronization exists (#95), these folders are how sightings reach Spatial Memory.
Each reader keeps only what the store needs and validates the shared parts with the
observation contracts. The readers parse the folders' JSON lines themselves, so the backend
does not depend on the detector or depth packages (torch, OpenCV).

Evaluation truth stays out: any input under an evaluation folder or named as truth or an
answer key is refused, and an alignment must come from PX4's sensor-derived local position.
Observation selection is the detector's sensor-time policy, never SLAM keyframes: every
detector candidate becomes a sighting whether or not the estimator has a pose for it.
"""

import bisect
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from argus_backend.features.spatial_memory.geometry import Rigid
from argus_backend.features.spatial_memory.projection import (
    Alignment,
    Calibration,
    DepthPixel,
    FrameLink,
    TrackingAt,
)
from argus_contracts.observations import (
    ArtifactRef,
    DepthEvidence,
    Detection,
    EstimatorDeclaration,
    PoseRevisionBatch,
    PoseSample,
    SessionEvent,
    SessionEventKind,
)

SELECTION_POLICY = "sensor-time-bins/v1"
ALIGNMENT_REFERENCE = "px4/vehicle_local_position"
ALIGNMENT_SCHEMA = "argus-slam-alignment/v1"
_TRUTH_MARKERS = ("ground_truth", "groundtruth", "answer_key", "answer-key")


class SourceError(ValueError):
    """An input folder that cannot be read as the declared stage's output, or is refused."""


def refuse_truth(path: Path) -> Path:
    """Evaluator-only inputs are never online inputs (ADR 0026/0027)."""

    resolved = Path(path).resolve()
    parts = [p.lower() for p in resolved.parts]
    if "evaluation" in parts or any(m in p for p in parts for m in _TRUTH_MARKERS):
        raise SourceError(f"{path}: evaluator-only data is never an online input")
    return resolved


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _lines(path: Path) -> list[dict]:
    if not path.is_file():
        raise SourceError(f"{path} is missing")
    out = []
    with path.open(encoding="utf-8") as handle:
        for number, raw in enumerate(handle, 1):
            if not raw.strip():
                continue
            if not raw.endswith("\n"):
                raise SourceError(f"{path}:{number}: torn last line")
            out.append(json.loads(raw))
    return out


@dataclass(frozen=True)
class SourceFile:
    """A file in a stage's run folder, with the hash the stage recorded for it."""

    path: Path
    sha256: str
    media_type: str


@dataclass(frozen=True)
class Sighting:
    """One detector candidate with its stereo-depth outcome, before any pose is attached."""

    candidate_id: UUID
    uav_id: str
    camera_frame: str
    capture_time_ns: int
    image_width_px: int
    image_height_px: int
    detection: Detection
    left_image: SourceFile
    right_image: SourceFile | None
    disparity: SourceFile | None
    depth: DepthEvidence
    depth_pixel: DepthPixel | None
    depth_reason: str | None
    calibration_sha256: str
    evidence: dict
    """Detector/depth provenance kept with the sighting (stage run IDs, configurations,
    selection, region rank, the depth rule's statistics and the stages' own file paths)."""


def _artifact(run: Path, ref: dict | None) -> SourceFile | None:
    if ref is None:
        return None
    parsed = ArtifactRef.model_validate(ref)
    return SourceFile(refuse_truth(run / parsed.path), parsed.sha256, parsed.media_type)


def read_sightings(detection_run: Path, depth_run: Path) -> tuple[list[Sighting], dict]:
    """Every candidate region of the detector run, joined to its depth record (if any)."""

    detection_run, depth_run = refuse_truth(detection_run), refuse_truth(depth_run)
    det_meta = json.loads((detection_run / "run.json").read_text())
    depth_meta = json.loads((depth_run / "run.json").read_text())
    depth_by_candidate = {}
    for record in _lines(depth_run / "depth.jsonl"):
        if record.get("kind") != "argus.depth-region":
            raise SourceError(f"{depth_run}: not a depth-region record")
        if record.get("candidate_id"):
            depth_by_candidate[UUID(record["candidate_id"])] = record
    sightings: list[Sighting] = []
    counts = defaultdict(int)
    for frame in _lines(detection_run / "detections.jsonl"):
        if frame.get("kind") != "argus.detection-frame":
            raise SourceError(f"{detection_run}: not a detection-frame record")
        counts[f"frames_{frame['status']}"] += 1
        if frame["status"] != "processed":
            continue
        if frame["selection"]["policy"] != SELECTION_POLICY:
            raise SourceError(f"unknown image selection policy {frame['selection']['policy']!r}")
        for region in frame["regions"]:
            if not region["candidate"]:
                counts["below_candidate_threshold"] += 1
                continue
            candidate_id = UUID(region["candidate_id"])
            depth = depth_by_candidate.get(candidate_id)
            sightings.append(_sighting(frame, region, depth, detection_run, depth_run))
            counts["sightings"] += 1
            counts["without_depth_record"] += depth is None
    provenance = {
        "detection_run": {
            "path": str(detection_run),
            "run_id": det_meta.get("run_id"),
            "config_id": det_meta.get("config", {}).get("config_id"),
            "config_sha256": det_meta.get("config_sha256"),
            "git": det_meta.get("git"),
        },
        "depth_run": {
            "path": str(depth_run),
            "run_id": depth_meta.get("run_id"),
            "config_id": depth_meta.get("config", {}).get("config_id"),
            "config_sha256": depth_meta.get("config_sha256"),
            "calibration_path": depth_meta.get("calibration_path"),
            "calibration_sha256": depth_meta.get("calibration_sha256"),
            "git": depth_meta.get("git"),
        },
        "counts": dict(counts),
    }
    return sightings, provenance


def _sighting(
    frame: dict, region: dict, depth: dict | None, detection_run: Path, depth_run: Path
) -> Sighting:
    right = disparity = None
    depth_paths = None
    if depth is not None:
        right = _artifact(depth_run, depth["right_image"])
        disparity = _artifact(depth_run, depth["disparity"])
        depth_paths = {
            "right_path": str(depth_run / depth["right_image"]["path"])
            if depth["right_image"]
            else None,
            "disparity_path": str(depth_run / depth["disparity"]["path"])
            if depth["disparity"]
            else None,
        }
    return make_sighting(
        frame,
        region,
        depth,
        left=_artifact(detection_run, frame["image"]),
        right=right,
        disparity=disparity,
        depth_paths=depth_paths,
    )


def make_sighting(
    frame: dict,
    region: dict,
    depth: dict | None,
    *,
    left: SourceFile,
    right: SourceFile | None = None,
    disparity: SourceFile | None = None,
    depth_paths: dict | None = None,
    pending_depth: bool = False,
) -> Sighting:
    """One candidate region as a sighting, its files already located.

    Shared by the after-flight ingest (files in the stage folders) and live synchronization
    (#95: files in the managed store). ``pending_depth``: live, the depth stage has not judged
    the region yet; its depth joins later as an update.
    """

    detection = Detection.model_validate(region["detection"])
    evidence = {
        "detector": {
            "run_id": frame["run_id"],
            "image_id": frame["image_id"],
            "config_id": frame["config_id"],
            "config_sha256": frame["config_sha256"],
            "selection": frame["selection"],
            "source": frame["source"],
            "rank": region["rank"],
            "query_index": region["query_index"],
            "model_box_cxcywh": region["model_box_cxcywh"],
            "image_path": str(left.path),
        },
        "depth": None,
    }
    if depth is None:
        # The depth stage never judged this region (or, live, has not judged it yet): the
        # sighting is kept, its depth unavailable or pending.
        return Sighting(
            candidate_id=UUID(region["candidate_id"]),
            uav_id=frame["uav_id"],
            camera_frame=frame["camera_frame"],
            capture_time_ns=int(frame["capture_time_ns"]),
            image_width_px=int(frame["image_width_px"]),
            image_height_px=int(frame["image_height_px"]),
            detection=detection,
            left_image=left,
            right_image=None,
            disparity=None,
            depth=DepthEvidence(
                method_version=PENDING_DEPTH if pending_depth else NO_DEPTH,
                valid_pixel_fraction=0.0,
            ),
            depth_pixel=None,
            depth_reason="depth_pending" if pending_depth else "no_depth_record",
            calibration_sha256="",
            evidence=evidence,
        )
    check_depth_record(depth, frame["capture_time_ns"], detection, frame["image"]["sha256"])
    evidence["depth"] = depth_evidence(depth) | (depth_paths or {})
    return Sighting(
        candidate_id=UUID(region["candidate_id"]),
        uav_id=frame["uav_id"],
        camera_frame=frame["camera_frame"],
        capture_time_ns=int(frame["capture_time_ns"]),
        image_width_px=int(frame["image_width_px"]),
        image_height_px=int(frame["image_height_px"]),
        detection=detection,
        left_image=left,
        right_image=right,
        disparity=disparity,
        depth=DepthEvidence.model_validate(depth["depth_evidence"]),
        depth_pixel=depth_pixel(depth["sample"]),
        depth_reason=depth["sample"].get("reason"),
        calibration_sha256=depth["calibration_sha256"],
        evidence=evidence,
    )


NO_DEPTH = "none: no depth record for this region"
PENDING_DEPTH = "pending: the depth joins later as an update"
"""The ``method_version`` of a live sighting recorded before its depth (#95)."""


def check_depth_record(
    depth: dict, capture_time_ns: int, detection: Detection, left_sha256: str
) -> None:
    """A depth record must be of this very region: same capture, box and left image."""

    if (
        depth["capture_time_ns"] != capture_time_ns
        or Detection.model_validate(depth["detection"]) != detection
    ):
        raise SourceError(f"depth record of {depth['candidate_id']} disagrees with the detector")
    if depth["left_image"]["sha256"] != left_sha256:
        raise SourceError(f"depth of {depth['candidate_id']} was judged on another left image")


def depth_pixel(sample: dict) -> DepthPixel | None:
    """The depth rule's selected pixel, when it resolved."""

    if sample["status"] != "resolved":
        return None
    c, p = sample["candidate"], sample["point_camera"]
    return DepthPixel(
        u_px=int(c["u_px"]),
        v_px=int(c["v_px"]),
        disparity_px=float(c["disparity_px"]),
        point_camera=(float(p["x_m"]), float(p["y_m"]), float(p["z_m"])),
    )


def depth_evidence(depth: dict) -> dict:
    """The depth stage's provenance kept with a sighting or a depth update."""

    return {
        "run_id": depth["run_id"],
        "config_id": depth["config_id"],
        "config_sha256": depth["config_sha256"],
        "sample": depth["sample"],
        "point_body": depth.get("point_body"),
    }


@dataclass
class SlamRun:
    """One estimator's normalized records and frozen alignment, as Spatial Memory reads them."""

    path: Path
    declaration: EstimatorDeclaration
    poses: dict[int, list[PoseSample]]
    """Pose samples by capture time (the same capture's pose only; never a neighbour's)."""
    links: list[FrameLink]
    link_records: dict[str, SessionEvent]
    alignments: list[Alignment]
    """Every alignment version the run wrote, in version order (at least one)."""
    alignment_raw: dict[int, dict]
    first_time_ns: int
    last_time_ns: int
    _timeline: list[tuple[int, SessionEvent]] = field(default_factory=list)
    _reset_sessions: set[str] = field(default_factory=set)
    anchors: dict[tuple[str, int], list[dict]] = field(default_factory=dict)
    """Per (map session, capture sequence): every native-anchor association the estimator's
    revision batches gave the capture, in order, with when each became available."""

    @property
    def uav_id(self) -> str:
        return self.declaration.uav_id

    @property
    def estimator_instance_id(self) -> str:
        return self.declaration.estimator_instance_id

    def alignment_at(self, time_ns: int) -> Alignment:
        """The version in effect at ``time_ns``: the latest frozen by then, else the first.

        The first version is used for estimates that existed before any alignment did; they
        become available when it froze.
        """

        chosen = self.alignments[0]
        for version in self.alignments:
            if version.frozen_at_ns is not None and version.frozen_at_ns <= time_ns:
                chosen = version
        return chosen

    def anchors_of(self, pose: PoseSample | None) -> list[dict]:
        if pose is None:
            return []
        ref = pose.capture_pose
        return self.anchors.get((str(ref.map_session_id), ref.capture_sequence), [])

    def pose_at(self, capture_time_ns: int) -> PoseSample | None:
        """The pose sample of exactly this capture, if the estimator produced one."""

        found = self.poses.get(capture_time_ns, [])
        if len(found) > 1:
            raise SourceError(f"{len(found)} pose samples for capture {capture_time_ns}")
        return found[0] if found else None

    def tracking_at(self, capture_time_ns: int) -> TrackingAt:
        if not self.first_time_ns <= capture_time_ns <= self.last_time_ns:
            return TrackingAt(covered=False)
        times = [t for t, _ in self._timeline]
        i = bisect.bisect_right(times, capture_time_ns)
        if i == 0:
            return TrackingAt(covered=True)
        event = self._timeline[i - 1][1]
        session = str(event.session.map_session_id)
        return TrackingAt(
            covered=True,
            session_id=session,
            tracking=event.tracking,
            session_from_reset=session in self._reset_sessions,
        )


class SlamBuilder:
    """One estimator's records, added in order; :meth:`build` gives the :class:`SlamRun`.

    The after-flight ingest adds a whole ``records.jsonl`` at once; live synchronization (#95)
    keeps one builder per UAV stream and adds each record as it arrives.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.declaration: EstimatorDeclaration | None = None
        self.poses: dict[int, list[PoseSample]] = defaultdict(list)
        self.links: list[FrameLink] = []
        self.link_records: dict[str, SessionEvent] = {}
        self.timeline: list[tuple[int, SessionEvent]] = []
        self.anchors: dict[tuple[str, int], list[dict]] = defaultdict(list)
        self.reset_sessions: set[str] = set()
        self.first_time_ns: int | None = None
        self.last_time_ns: int | None = None
        self.last_sequence = -1
        self.alignment_versions: list[dict] = []
        """Raw alignment lines added so far (live: ``alignments.jsonl``), in order."""
        self.references: list[tuple[int, float]] = []
        """PX4 local-position samples (time, up), from ``init-references.jsonl``."""

    def add(self, line: dict) -> None:
        """One ``records.jsonl`` line; it is validated before anything changes."""

        if line.get("schema") != "argus-slam-record/v1":
            raise SourceError(f"{self.path}: unknown record schema {line.get('schema')!r}")
        if line["sequence"] <= self.last_sequence:
            raise SourceError(f"{self.path}: sequence {line['sequence']} out of order")
        time_ns = int(line["simulation_time_ns"])
        kind, record = line["record_type"], line["record"]
        if kind == "estimator_declaration":
            self.declaration = EstimatorDeclaration.model_validate(record)
        elif kind == "pose_sample":
            sample = PoseSample.model_validate(record)
            self.poses[sample.capture_pose.capture_time_ns].append(sample)
        elif kind == "pose_revision_batch":
            batch = PoseRevisionBatch.model_validate(record)
            session_id = str(batch.session.map_session_id)
            for corrected in batch.corrected:
                self.anchors[(session_id, corrected.capture_sequence)].append(
                    {
                        "revision": batch.revision,
                        "batch_id": str(batch.batch_id),
                        "kind": batch.kind,
                        "origin": corrected.origin,
                        "anchor_sequence": corrected.anchor_sequence
                        if corrected.origin == "reconstructed"
                        else corrected.capture_sequence,
                        "reconstruction_rule": corrected.reconstruction_rule,
                        "available_time_ns": batch.correction_available_time_ns,
                    }
                )
            for culled in batch.culled_anchors:
                self.anchors[(session_id, culled)].append(
                    {
                        "revision": batch.revision,
                        "batch_id": str(batch.batch_id),
                        "culled": True,
                        "available_time_ns": batch.correction_available_time_ns,
                    }
                )
        elif kind == "session_event":
            event = SessionEvent.model_validate(record)
            event_ns = event.metadata.simulation_time_ns or 0
            if event.kind is SessionEventKind.REBASE and event.rebase is not None:
                label = f"rebase:{event.metadata.event_id}"
                self.links.append(
                    FrameLink(
                        parent_frame=event.rebase.parent_frame,
                        child_frame=event.rebase.child_frame,
                        parent_from_child=Rigid.from_transform(event.rebase),
                        availability_time_ns=event_ns,
                        label=label,
                    )
                )
                self.link_records[label] = event
            if event.kind is SessionEventKind.RESET:
                self.reset_sessions.add(str(event.session.map_session_id))
            self.timeline.append((event_ns, event))
        self.last_sequence = line["sequence"]
        self.first_time_ns = (
            time_ns if self.first_time_ns is None else min(self.first_time_ns, time_ns)
        )
        self.last_time_ns = (
            time_ns if self.last_time_ns is None else max(self.last_time_ns, time_ns)
        )

    def add_alignment(self, raw: dict) -> None:
        self.alignment_versions.append(raw)

    def add_reference(self, row: dict) -> None:
        if sample := local_up(row):
            self.references.append(sample)

    def build(self, alignment_versions: list[dict] | None = None) -> SlamRun:
        """The run so far. ``alignment_versions``: already normalized versions (the folder
        reader's); default: the lines added, normalized."""

        if self.declaration is None:
            raise SourceError(f"{self.path}: no estimator declaration")
        versions = (
            alignment_versions
            if alignment_versions is not None
            else normalize_alignment_versions(self.alignment_versions)
        )
        alignments = [_alignment(raw) for raw in versions]
        return SlamRun(
            path=self.path,
            declaration=self.declaration,
            poses=dict(self.poses),
            links=list(self.links),
            link_records=dict(self.link_records),
            anchors={k: list(v) for k, v in self.anchors.items()},
            alignments=alignments,
            alignment_raw={a.revision: raw for a, raw in zip(alignments, versions, strict=True)},
            first_time_ns=self.first_time_ns or 0,
            last_time_ns=self.last_time_ns or 0,
            _timeline=sorted(self.timeline, key=lambda item: (item[0], item[1].metadata.sequence)),
            _reset_sessions=set(self.reset_sessions),
        )


def read_slam_run(slam_run: Path) -> SlamRun:
    """``records.jsonl`` (contract records) and ``alignment.json`` of one estimator run."""

    slam_run = refuse_truth(slam_run)
    builder = SlamBuilder(slam_run)
    for line in _lines(slam_run / "records.jsonl"):
        builder.add(line)
    run = builder.build(_alignment_versions(slam_run))
    if not run.alignments:
        raise SourceError(f"{slam_run}: no alignment version")
    return run


_INHERITED = ("map_session_id", "map_frame", "reference_source", "frozen", "scale_fitted")
"""A re-fit uses the same window, session and references as the first fit; when its record
leaves these out, they are taken from the version before it (and listed as inherited)."""


def _alignment_versions(slam_run: Path) -> list[dict]:
    """The run's alignment versions, in order.

    Primary: ``alignments.jsonl`` (#91/#99, ``argus_slam.common.alignment.AlignmentVersions``),
    append-only, one version per line with ``alignment_version``, ``cause``, the causing
    ``revision`` and ``batch_id``, ``available_ns``, yaw, translation and residuals. The
    adapter's ``alignment.json`` then holds the latest version and must agree with it. A run
    from before re-fits has only ``alignment.json`` with one version: that is version 1.
    """

    lines_path, single_path = slam_run / "alignments.jsonl", slam_run / "alignment.json"
    single = json.loads(single_path.read_text()) if single_path.is_file() else None
    if lines_path.is_file():
        versions = [_numbered(raw, i) for i, raw in enumerate(_lines(lines_path), 1)]
        if not versions:
            raise SourceError(f"{lines_path} is empty")
        for raw in versions:
            if raw.get("schema", ALIGNMENT_SCHEMA) != ALIGNMENT_SCHEMA:
                raise SourceError(f"unknown alignment schema {raw.get('schema')!r}")
        if single is not None and _numbered(single, len(versions)) != versions[-1]:
            raise SourceError("alignment.json is not the latest version in alignments.jsonl")
    elif single is not None:
        if single.get("alignment_version", 1) != 1:
            raise SourceError(
                "alignment.json names a re-fit version but alignments.jsonl is missing"
            )
        versions = [single | {"alignment_version": 1}]  # a run from before re-fits
    else:
        versions = [
            {
                "alignment_version": 1,
                "status": "alignment_missing",
                "reason": "the estimator run wrote no alignment",
            }
        ]
    return _ordered_versions(versions)


def normalize_alignment_versions(lines: list[dict]) -> list[dict]:
    """Live (#95): the ``alignments.jsonl`` lines received so far, numbered and checked like
    the folder reader's; empty while the estimator has written none."""

    versions = [_numbered(raw, i) for i, raw in enumerate(lines, 1)]
    for raw in versions:
        if raw.get("schema", ALIGNMENT_SCHEMA) != ALIGNMENT_SCHEMA:
            raise SourceError(f"unknown alignment schema {raw.get('schema')!r}")
    return _ordered_versions(versions)


def _ordered_versions(versions: list[dict]) -> list[dict]:
    out: list[dict] = []
    for index, raw in enumerate(versions, 1):
        if raw.get("alignment_version") != index:
            raise SourceError(
                f"alignment versions must be 1..n in order; found "
                f"{raw.get('alignment_version')} at line {index}"
            )
        inherited = [k for k in _INHERITED if k not in raw and out and k in out[-1]]
        merged = raw | {k: out[-1][k] for k in inherited}
        if inherited:
            merged["inherited_from_previous_version"] = inherited
        out.append(merged)
    times = [_available(v) for v in out if _available(v) is not None]
    if times != sorted(times):
        raise SourceError("a later alignment version cannot be available before an earlier one")
    return out


def _numbered(raw: dict, position: int) -> dict:
    """A version with its number. The adapters write ``alignment_missing`` (no fit at all)
    without one; it can only be the first and only version, so it takes its position."""

    if "alignment_version" not in raw and raw.get("status") != "aligned":
        return raw | {"alignment_version": position}
    return raw


def _available(raw: dict) -> int | None:
    """When a version existed: a re-fit's ``available_ns``, the first fit's freeze time."""

    return raw.get("available_ns", raw.get("frozen_at_ns"))


def _alignment(raw: dict) -> Alignment:
    aligned = raw.get("status") == "aligned"
    if aligned:
        if raw.get("reference_source") != ALIGNMENT_REFERENCE:
            raise SourceError(
                f"alignment reference {raw.get('reference_source')!r} is not PX4's "
                "sensor-derived local position"
            )
        if raw.get("scale_fitted") or not raw.get("frozen"):
            raise SourceError("an alignment must be frozen and must not fit scale")
    translation = raw.get("translation_m")
    content = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
    return Alignment(
        revision=int(raw["alignment_version"]),
        status="aligned" if aligned else "alignment_missing",
        reason=None if aligned else raw.get("reason") or "alignment missing",
        map_session_id=raw.get("map_session_id"),
        map_frame=raw.get("map_frame"),
        yaw_rad=raw.get("yaw_rad") if aligned else None,
        translation_m=tuple(float(v) for v in translation) if aligned and translation else None,
        frozen_at_ns=_available(raw),
        caused_by_revision=raw.get("revision") if raw.get("cause") == "revision" else None,
        caused_by_batch_id=raw.get("batch_id") if raw.get("cause") == "revision" else None,
        content_sha256="sha256:" + hashlib.sha256(content).hexdigest(),
    )


TAKEOFF_CLIMB_M = 0.5
"""Airborne: at least this far above the first reference (#91's takeoff rule)."""
REFERENCES_LOG = "init-references.jsonl"
LOCAL_POSITION_LOG = "px4-local-position.jsonl"
"""The executor's own PX4 local-position log (#190), in its run folder: the airborne gate's
source when no SLAM adapter runs. The same row format as :data:`REFERENCES_LOG`."""


@dataclass(frozen=True)
class AirborneWindow:
    """The survey's airborne span, from PX4's sensor-derived local position (owner, #92).

    Candidates captured on the pad before takeoff or after landing (for example the UAV's own
    shadow) are not sightings. The window is decided from run inputs only: the PX4
    ``VehicleLocalPosition`` samples the SLAM adapter logged (``init-references.jsonl``) or,
    with no SLAM (#190), the executor logged (``px4-local-position.jsonl``), never simulator
    truth. They decide the gate only; they are never a capture pose. Takeoff is the first sample at least ``TAKEOFF_CLIMB_M`` above the first
    sample; landing is the last such sample.
    """

    status: str
    """``window``, ``never_airborne`` or ``no_references``."""
    start_ns: int | None = None
    end_ns: int | None = None
    samples: int = 0
    ground_up_m: float | None = None
    source: str = f"px4/vehicle_local_position via {REFERENCES_LOG}"

    def exclusion(self, capture_time_ns: int) -> str | None:
        """Why a capture is not a sighting, or None if it was taken airborne."""

        if self.status == "never_airborne":
            return "never_airborne"
        if self.status != "window":
            return None
        if capture_time_ns < self.start_ns:
            return "before_takeoff"
        if capture_time_ns > self.end_ns:
            return "after_landing"
        return None

    def describe(self) -> dict:
        return {
            "status": self.status,
            "start_ns": self.start_ns,
            "end_ns": self.end_ns,
            "rule": f"PX4 local position at least {TAKEOFF_CLIMB_M} m above its first sample",
            "source": self.source,
            "samples": self.samples,
            "ground_up_m": self.ground_up_m,
        }


def read_airborne_window(slam_run: Path) -> AirborneWindow:
    return _window_from_log(refuse_truth(slam_run) / REFERENCES_LOG)


def read_local_position_window(path: Path) -> AirborneWindow:
    """The window from the executor's PX4 local-position log (#190; a file or its folder)."""

    path = refuse_truth(path)
    return _window_from_log(path / LOCAL_POSITION_LOG if path.is_dir() else path)


def _window_from_log(path: Path) -> AirborneWindow:
    source = f"px4/vehicle_local_position via {path.name}"
    if not path.is_file():
        return AirborneWindow("no_references", source=source)
    return airborne_window([sample for r in _lines(path) if (sample := local_up(r))], source)


def local_up(row: dict) -> tuple[int, float] | None:
    """(time ns, up m) of one logged PX4 local-position row, or None when it is not valid."""

    if not (row.get("xy_valid") and row.get("z_valid")):
        return None
    return int(row["timestamp_us"]) * 1000, -float(row["z"])  # NED down → up


def airborne_window(
    samples: list[tuple[int, float]],
    source: str = f"px4/vehicle_local_position via {REFERENCES_LOG}",
) -> AirborneWindow:
    """The window of (time, up) samples so far (the whole flight's, after it)."""

    samples = sorted(samples)
    if not samples:
        return AirborneWindow("no_references", source=source)
    ground = samples[0][1]
    airborne = [t for t, up in samples if up - ground >= TAKEOFF_CLIMB_M]
    if not airborne:
        return AirborneWindow(
            "never_airborne", samples=len(samples), ground_up_m=ground, source=source
        )
    return AirborneWindow("window", airborne[0], airborne[-1], len(samples), ground, source)


def read_calibration(path: Path) -> tuple[Calibration, SourceFile]:
    path = refuse_truth(path)
    raw = path.read_bytes()
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    return Calibration.parse(raw, sha), SourceFile(path, sha, "application/json")
