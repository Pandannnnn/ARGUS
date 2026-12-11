"""One UAV's SLAM as the mission page shows it (#167): tracking state, map sessions and
resets, how many sightings are placed, and SLAM's estimated path, over one flight window.

Read-only and online only. Everything comes from what the executor's journal delivered (#95,
:mod:`live_sync`): the estimator's normalized records, its alignment versions and the
sightings' latest estimates. Nothing here opens a file, and no simulator pose or evaluator
label is an input. Nothing here changes the flight, an approval, a sighting or SLAM.

The path is the estimator's pose samples as they were delivered (the origin of the pose's
child frame, the left camera), each placed in the mission frame exactly as a sighting would
be (:mod:`projection`): the alignment version in effect when the pose became available,
through the declared rebase links. A pose in a map session the alignment does not cover (a
reset that nothing has reconnected yet; merges are #102) is never drawn: it is a break.
Corrected histories are not redrawn here (that is #102/#106).
"""

import json
import math
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import UUID

from argus_backend.features.spatial_memory.geometry import FrameGraph, Rigid, Vec3
from argus_backend.features.spatial_memory.live_sync import SLAM_KINDS
from argus_backend.features.spatial_memory.models import (
    ObservationEstimateRecord,
    ObservationRecord,
    SyncEntry,
    SyncStream,
)
from argus_backend.features.spatial_memory.projection import Alignment
from argus_backend.features.spatial_memory.sources import SlamBuilder, SlamRun, SourceError
from argus_contracts.observations import (
    PoseSample,
    SessionEvent,
    SessionEventKind,
    TrackingState,
)
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

STALE_AFTER_S = 10.0
"""During a flight, SLAM data older than this is shown as stale (a silent adapter or link)."""
GAP_NS = 3_000_000_000
"""Consecutive drawn poses further apart than this in time are not joined by a line."""
MIN_SPACING_M = 0.5
MAX_PATH_POINTS = 600
"""The path is downsampled for display: points closer than ``MIN_SPACING_M`` to the last kept
one are dropped, then every n-th point is kept so at most this many remain (each segment keeps
its first and last point)."""


# --- the estimator's records, read incrementally per stream ----------------------------------


@dataclass
class _Reader:
    """One journal stream's SLAM entries, added in sequence order as they are applied."""

    builder: SlamBuilder
    last_sequence: int = 0
    last_record_received_at: datetime | None = None
    received_at: dict[str, datetime] = field(default_factory=dict)
    """Session event ID → when the ground received it."""


_LOCK = threading.Lock()
_READERS: dict[tuple[UUID, UUID], _Reader] = {}
"""Per (run, stream). Process memory only: the entries are immutable once applied, so a reader
only ever extends; after a restart it is rebuilt from the stored entries."""


def _reader(session: Session, stream: SyncStream) -> _Reader:
    key = (stream.run_id, stream.stream_id)
    reader = _READERS.get(key)
    if reader is None:
        reader = _Reader(SlamBuilder(Path(f"sync/{stream.uav_id}/{stream.stream_id}")))
        _READERS[key] = reader
    entries = session.scalars(
        select(SyncEntry)
        .where(
            SyncEntry.stream_id == stream.stream_id,
            SyncEntry.sequence > reader.last_sequence,
            SyncEntry.sequence <= stream.acked_through,
            SyncEntry.kind.in_(SLAM_KINDS),
        )
        .order_by(SyncEntry.sequence)
    )
    for entry in entries:
        if entry.state in ("received", "waiting"):
            break  # not applied yet: read it once live sync has (it applies them in order)
        reader.last_sequence = entry.sequence
        if entry.state != "applied":
            continue  # refused by live sync: not part of the estimator's view
        line = json.loads(entry.body_json)["line"]
        try:
            if entry.kind == "slam_record":
                reader.builder.add(line)
            elif entry.kind == "alignment":
                reader.builder.add_alignment(line)
            else:
                continue  # PX4 reference samples: the airborne gate's, not shown here
        except (SourceError, KeyError, ValueError, TypeError):
            continue
        if entry.kind == "slam_record":
            reader.last_record_received_at = entry.received_at
            if line.get("record_type") == "session_event":
                reader.received_at[str(line["record"]["metadata"]["event_id"])] = entry.received_at
    return reader


def _build(reader: _Reader) -> tuple[SlamRun | None, str | None]:
    """The run so far, and why its alignment cannot be used (None when it can)."""

    if reader.builder.declaration is None:
        return None, None
    try:
        return reader.builder.build(), None
    except SourceError as error:
        return reader.builder.build(alignment_versions=[]), str(error)


# --- the view --------------------------------------------------------------------------------


@dataclass(frozen=True)
class FlightWindow:
    """The mission's flight on the simulation clock: dispatch to landing (``end_ns`` None while
    it flies). ``ended``: the flight is over, so old data is final rather than stale."""

    start_ns: int | None = None
    end_ns: int | None = None
    ended: bool = False

    def contains(self, t_ns: int) -> bool:
        return (self.start_ns is None or t_ns >= self.start_ns) and (
            self.end_ns is None or t_ns <= self.end_ns
        )

    def reached(self, t_ns: int) -> bool:
        return self.end_ns is None or t_ns <= self.end_ns


def slam_view(
    session: Session, run_id: UUID, uav_id: str, window: FlightWindow, now: datetime
) -> dict:
    """The UAV's SLAM over the window; see the module docstring."""

    streams = list(
        session.scalars(
            select(SyncStream)
            .where(SyncStream.run_id == run_id, SyncStream.uav_id == uav_id)
            .order_by(SyncStream.created_at)
        )
    )
    with _LOCK:
        readers = [_reader(session, stream) for stream in streams]
        built = [(reader, *_build(reader)) for reader in readers]

    events: list[tuple[int, int, SessionEvent, datetime | None]] = []
    poses: list[PoseSample] = []
    runs: list[tuple[SlamRun, str | None]] = []
    last_received: datetime | None = None
    latest_record_ns: int | None = None
    estimator = None
    for reader, run, alignment_error in built:
        if run is None:
            continue
        runs.append((run, alignment_error))
        estimator = {
            "estimator_instance_id": run.declaration.estimator_instance_id,
            "pipeline": run.declaration.pipeline,
        }
        for t_ns, event in run._timeline:
            received = reader.received_at.get(str(event.metadata.event_id))
            events.append((t_ns, event.metadata.sequence, event, received))
        if reader.last_record_received_at is not None and (
            last_received is None or reader.last_record_received_at > last_received
        ):
            last_received = reader.last_record_received_at
        if run.last_time_ns and (latest_record_ns is None or run.last_time_ns > latest_record_ns):
            latest_record_ns = run.last_time_ns
    events.sort(key=lambda item: (item[0], item[1]))

    has_data = any(  # the estimator's records overlap the window
        (window.start_ns is None or run.last_time_ns >= window.start_ns)
        and window.reached(run.first_time_ns)
        for run, _ in runs
    )
    age_s = (now - last_received).total_seconds() if last_received else None
    if not has_data:
        freshness = "no_data"
    elif window.ended:
        freshness = "ended"
    elif age_s is not None and age_s > STALE_AFTER_S:
        freshness = "stale"
    else:
        freshness = "live"

    run, alignment_error = runs[-1] if runs else (None, None)
    alignment = _alignment_summary(run, alignment_error)
    aligned_session = alignment["map_session_id"] if alignment["status"] == "aligned" else None
    sightings = _sightings(session, run_id, uav_id, window)
    state = _state(events, window, aligned_session) if has_data else None
    resets = _resets(events, window, sightings) if has_data else []
    if has_data:
        for run_, _ in runs:
            poses.extend(p for samples in run_.poses.values() for p in samples)
    path = _path(
        [p for p in poses if window.contains(p.capture_pose.capture_time_ns)],
        [r for r, _ in runs],
    )
    return {
        "uav_id": uav_id,
        "window": {
            "start_ns": window.start_ns,
            "end_ns": window.end_ns,
            "ended": window.ended,
        },
        "estimator": estimator if has_data else None,
        "freshness": freshness,
        "updated_at": last_received,
        "age_s": None if age_s is None else round(age_s, 1),
        "stale_after_s": STALE_AFTER_S,
        "latest_record_ns": latest_record_ns,
        "tracking": state["tracking"] if state else None,
        "tracking_since_ns": state["since_ns"] if state else None,
        "native_reason": state["native_reason"] if state else None,
        "session": state["session"] if state else None,
        "sessions": state["sessions"] if state else [],
        "alignment": alignment,
        "resets": resets,
        "placement": _placement(sightings),
        "path": path,
    }


def _alignment_summary(run: SlamRun | None, error: str | None) -> dict:
    if run is None:
        return {"status": "none", "version": None, "map_session_id": None, "detail": None}
    if error is not None:
        return {"status": "unusable", "version": None, "map_session_id": None, "detail": error}
    if not run.alignments:
        return {
            "status": "none",
            "version": None,
            "map_session_id": None,
            "detail": "the estimator has not written an alignment yet",
        }
    latest: Alignment = run.alignments[-1]
    return {
        "status": latest.status,
        "version": latest.revision,
        "map_session_id": latest.map_session_id if latest.aligned else None,
        "detail": latest.reason,
    }


def _state(
    events: list[tuple[int, int, SessionEvent, datetime | None]],
    window: FlightWindow,
    aligned_session: str | None,
) -> dict | None:
    """The tracking state and session at the window's end (or now), carried in from before
    its start, and every map session that was current during it."""

    upto = [item for item in events if window.reached(item[0])]
    if not upto:
        return None
    last = upto[-1][2]
    since = upto[-1][0]
    for t_ns, _, event, _ in reversed(upto):
        if event.tracking is not last.tracking:
            break
        since = t_ns
    sessions: list[dict] = []
    for t_ns, _, event, _ in upto:
        session_id = str(event.session.map_session_id)
        if sessions and sessions[-1]["map_session_id"] == session_id:
            continue
        if window.start_ns is not None and t_ns < window.start_ns:
            sessions = []  # only the session current at the start is carried in
        sessions.append(
            {
                "map_session_id": session_id,
                "started_ns": t_ns,
                "started_by": "reset" if event.kind is SessionEventKind.RESET else "start",
                "aligned": session_id == aligned_session,
            }
        )
    for index, item in enumerate(sessions, 1):
        item["index"] = index
    return {
        "tracking": last.tracking.value,
        "since_ns": since,
        "native_reason": last.native_reason,
        "session": sessions[-1],
        "sessions": sessions,
    }


def _resets(
    events: list[tuple[int, int, SessionEvent, datetime | None]],
    window: FlightWindow,
    sightings: list[tuple[int, str | None, str | None]],
) -> list[dict]:
    """Each reset in the window and the sightings captured in its session (until the next
    reset) whose position is unresolved because of it."""

    resets = [
        item
        for item in events
        if item[2].kind is SessionEventKind.RESET and window.contains(item[0])
    ]
    out = []
    for i, (t_ns, _, event, received) in enumerate(resets):
        until = resets[i + 1][0] if i + 1 < len(resets) else None
        unplaced = sum(
            1
            for capture_ns, status, reason in sightings
            if capture_ns >= t_ns
            and (until is None or capture_ns < until)
            and status == "unresolved"
            and reason == "session_reset"
        )
        out.append(
            {
                "time_ns": t_ns,
                "received_at": received,
                "map_session_id": str(event.session.map_session_id),
                "previous_session_id": str(event.previous_session_id)
                if event.previous_session_id
                else None,
                "tracking": event.tracking.value,
                "native_reason": event.native_reason,
                "unplaced_sightings": unplaced,
            }
        )
    return out


def _sightings(
    session: Session, run_id: UUID, uav_id: str, window: FlightWindow
) -> list[tuple[int, str | None, str | None]]:
    """(capture time, status, reason) of the UAV's sightings captured in the window, from each
    one's latest estimate: the same estimate the sightings API shows."""

    latest = (
        select(
            ObservationEstimateRecord.observation_id,
            func.max(ObservationEstimateRecord.memory_revision).label("revision"),
        )
        .where(ObservationEstimateRecord.run_id == run_id)
        .group_by(ObservationEstimateRecord.observation_id)
        .subquery()
    )
    query = (
        select(
            ObservationRecord.capture_time_ns,
            ObservationEstimateRecord.status,
            ObservationEstimateRecord.unresolved_reason,
        )
        .select_from(ObservationRecord)
        .outerjoin(latest, latest.c.observation_id == ObservationRecord.observation_id)
        .outerjoin(
            ObservationEstimateRecord,
            and_(
                ObservationEstimateRecord.observation_id == ObservationRecord.observation_id,
                ObservationEstimateRecord.memory_revision == latest.c.revision,
            ),
        )
        .where(ObservationRecord.run_id == run_id, ObservationRecord.uav_id == uav_id)
    )
    if window.start_ns is not None:
        query = query.where(ObservationRecord.capture_time_ns >= window.start_ns)
    if window.end_ns is not None:
        query = query.where(ObservationRecord.capture_time_ns <= window.end_ns)
    return [(int(t), status, reason) for t, status, reason in session.execute(query)]


def _placement(sightings: list[tuple[int, str | None, str | None]]) -> dict:
    reasons: dict[str, int] = {}
    placed = 0
    for _, status, reason in sightings:
        if status == "resolved":
            placed += 1
        else:
            key = reason or "no_estimate"
            reasons[key] = reasons.get(key, 0) + 1
    return {
        "sightings": len(sightings),
        "placed": placed,
        "unplaced": len(sightings) - placed,
        "reasons": dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


# --- the path --------------------------------------------------------------------------------


def _path(poses: list[PoseSample], runs: list[SlamRun]) -> dict:
    """SLAM's aligned path in the mission frame, in segments; what is not drawn is a break."""

    by_estimator = {run.estimator_instance_id: run for run in runs}
    graphs: dict[str, FrameGraph] = {}
    chains: dict[tuple[str, str, str], Rigid | None] = {}
    poses = sorted(poses, key=lambda p: (p.capture_pose.capture_time_ns, p.availability_time_ns))
    segments: list[list[tuple[int, Vec3]]] = []
    breaks: list[dict] = []
    current: list[tuple[int, Vec3]] = []
    pending: dict | None = None  # the break being accumulated

    def close(reason: str, t_ns: int, session_id: str | None) -> None:
        nonlocal current, pending
        if current:
            segments.append(current)
            current = []
        if pending is None:
            last = segments[-1][-1][0] if segments else None
            pending = {
                "from_ns": last,
                "to_ns": None,
                "reason": reason,
                "first_pose_ns": t_ns,
                "poses": 0,
                "map_session_id": session_id,
            }

    drawn = 0
    for pose in poses:
        t_ns = pose.capture_pose.capture_time_ns
        session_id = str(pose.capture_pose.map_session_id)
        run = by_estimator.get(pose.capture_pose.estimator_instance_id)
        point, reason = _place(pose, run, graphs, chains)
        if point is None:
            close(reason, t_ns, session_id)
            pending["poses"] += 1
            continue
        if current and t_ns - current[-1][0] > GAP_NS:
            close("no_poses", t_ns, session_id)
        if pending is not None:
            pending["to_ns"] = t_ns
            breaks.append(pending)
            pending = None
        current.append((t_ns, point))
        drawn += 1
    if current:
        segments.append(current)
    if pending is not None:
        breaks.append(pending)

    total = sum(len(s) for s in segments)
    kept = [_thin(s) for s in segments]
    thinned = sum(len(s) for s in kept)
    if thinned > MAX_PATH_POINTS:
        stride = math.ceil(thinned / MAX_PATH_POINTS)
        kept = [[p for i, p in enumerate(s) if i % stride == 0 or i == len(s) - 1] for s in kept]
    return {
        "poses": len(poses),
        "drawn_poses": drawn,
        "points": sum(len(s) for s in kept),
        "downsampled": sum(len(s) for s in kept) < total,
        "segments": [
            [
                {
                    "t_ns": t_ns,
                    "east_m": round(p[0], 2),
                    "north_m": round(p[1], 2),
                    "up_m": round(p[2], 2),
                }
                for t_ns, p in segment
            ]
            for segment in kept
        ],
        "breaks": breaks,
    }


def _place(
    pose: PoseSample,
    run: SlamRun | None,
    graphs: dict[str, FrameGraph],
    chains: dict[tuple[str, str, str], Rigid | None],
) -> tuple[Vec3 | None, str]:
    """The pose's position in the mission frame, or why it is not drawn."""

    if run is None or not run.alignments:
        return None, "awaiting_alignment"
    alignment = run.alignment_at(pose.availability_time_ns)
    if not alignment.aligned:
        return None, "alignment_missing"
    if str(pose.capture_pose.map_session_id) != alignment.map_session_id:
        return None, "unaligned_session"
    if pose.tracking is TrackingState.INITIALIZING:
        return None, "initializing"
    key = (run.estimator_instance_id, pose.pose.parent_frame, alignment.map_frame or "")
    if key not in chains:
        graph = graphs.get(run.estimator_instance_id)
        if graph is None:
            graph = graphs[run.estimator_instance_id] = FrameGraph()
            for link in run.links:
                graph.add(link.parent_frame, link.child_frame, link.parent_from_child, link.label)
        found = graph.express(pose.pose.parent_frame, alignment.map_frame or "")
        chains[key] = found[0] if found else None
    aligned_from_pose_map = chains[key]
    if aligned_from_pose_map is None:
        return None, "alignment_missing"
    t = pose.pose.translation_m
    mission_from_pose_map = alignment.mission_from_map().compose(aligned_from_pose_map)
    return mission_from_pose_map.apply((t.x, t.y, t.z)), ""


def _thin(segment: list[tuple[int, Vec3]]) -> list[tuple[int, Vec3]]:
    if len(segment) <= 2:
        return segment
    kept = [segment[0]]
    for item in segment[1:-1]:
        if math.dist(item[1][:2], kept[-1][1][:2]) >= MIN_SPACING_M:
            kept.append(item)
    kept.append(segment[-1])
    return kept
