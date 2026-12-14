"""Per-UAV observation journal (#95): what the vehicle's perception stages write, kept locally
until the ground acknowledges it.

The detector (``argus-detect``), the depth stage (``argus-depth``), the SLAM adapter and the
annotation worker (``argus-vlm annotate``) each append JSON lines to their own run folder. The
:class:`ObservationFollower` reads those folders as they grow and journals every record as an
entry with the next sequence number, copying the files it needs (images, disparity, crops,
the rig calibration) into the journal's own buffer. Nothing waits on the ground link: the
journal only reads files and writes its own SQLite database (``synchronous=FULL``).

**Buffer** (owner decision, 2 GB per UAV). Unacknowledged entries and their files count
against the limit. Acknowledged files are deleted and acknowledged entry bodies dropped, so the
space comes back as the ground catches up. When a new sighting would not fit, it is refused
with ``buffer_full``: a small refusal entry records it (and is synchronized, so the refusal is
visible on the ground), and the region's later depth and descriptions are refused with it.
Smaller updates (poses, depth, descriptions of recorded sightings) may use a reserve above the
limit; past that, following pauses (nothing is skipped: the source files keep the lines) until
acknowledgements free space. Unacknowledged evidence is never dropped.

Each journal is one stream (``stream_id``) with contiguous sequences, and belongs to one set of
sources: reopening it with other sources is refused, so a new run uses a new journal file.
Re-reading a source after a restart finds the entries already journaled (each has a unique
key), so nothing is journaled twice.

**PX4 local position** (#190). With no SLAM run to follow, the executor logs PX4's own local
position (:class:`LocalPositionLog`, at most 10 rows a second) and journals it as
``local_position`` entries: the ground's airborne gate (#92) reads them in place of the SLAM
adapter's references. They decide the gate only and are never a capture pose.
"""

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

GB = 1024**3
DEFAULT_LIMIT_BYTES = 2 * GB
DEFAULT_RESERVE_BYTES = 64 * 1024**2
LOCAL_POSITION_LOG = "px4-local-position.jsonl"
"""The executor's PX4 local-position log in its run folder (#190); the row format of the SLAM
adapter's ``init-references.jsonl``."""
LOCAL_POSITION_PERIOD_US = 100_000
"""At most one logged row per 0.1 s of PX4 time: enough for the 0.5 m takeoff rule."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entries (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    key TEXT NOT NULL UNIQUE,
    body TEXT NOT NULL,           -- dropped ('') once acknowledged
    files TEXT NOT NULL,          -- JSON list of sha256 references
    bytes INTEGER NOT NULL,       -- the body's (files are counted in ``files``)
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    sha256 TEXT PRIMARY KEY,
    path TEXT NOT NULL,           -- relative to the buffer folder
    suffix TEXT NOT NULL,
    media_type TEXT NOT NULL,
    size INTEGER NOT NULL,
    last_seq INTEGER NOT NULL,    -- the newest entry that needs it
    sent INTEGER NOT NULL DEFAULT 0,
    pruned INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cursors (
    source TEXT PRIMARY KEY,
    offset INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS refused (
    candidate_id TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    at REAL NOT NULL
);
"""


class JournalMismatch(RuntimeError):
    """The journal file belongs to another UAV or other sources."""


@dataclass(frozen=True)
class LocalFile:
    path: Path
    sha256: str | None
    """As the producing stage recorded it (checked); None: computed here."""
    media_type: str


@dataclass(frozen=True)
class Draft:
    """One entry to journal."""

    kind: str
    key: str
    body: dict
    files: tuple[LocalFile, ...] = ()
    admit: str = "update"
    """``sighting`` (refused when the buffer is full), ``update`` (may use the reserve, else
    pauses) or ``always`` (refusals and stream bookkeeping: tiny)."""
    candidate_id: str | None = None


@dataclass
class Batch:
    entries: list[dict] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    """``sha256``, ``path`` (absolute), ``suffix``, ``media_type``, ``size``."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


class ObservationJournal:
    def __init__(
        self,
        path: Path,
        uav_id: str,
        sources: dict,
        *,
        limit_bytes: int = DEFAULT_LIMIT_BYTES,
        reserve_bytes: int = DEFAULT_RESERVE_BYTES,
    ) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.buffer = path.with_name(path.stem + "-files")
        self.buffer.mkdir(exist_ok=True)
        self.uav_id = uav_id
        self.limit_bytes = int(limit_bytes)
        self.reserve_bytes = int(reserve_bytes)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(SCHEMA)
        self.paused: set[str] = set()
        meta = dict(self._db.execute("SELECT key, value FROM meta").fetchall())
        wanted = json.dumps(sources, sort_keys=True)
        if not meta:
            self.stream_id = str(uuid.uuid4())
            with self._lock:
                self._db.executemany(
                    "INSERT INTO meta VALUES (?, ?)",
                    [
                        ("stream_id", self.stream_id),
                        ("uav_id", uav_id),
                        ("sources", wanted),
                        ("acked_through", "0"),
                        ("created_at", str(time.time())),
                    ],
                )
        else:
            if meta["uav_id"] != uav_id or meta["sources"] != wanted:
                raise JournalMismatch(
                    f"{path} is the journal of {meta['uav_id']} with sources {meta['sources']}; "
                    "use a new journal file for a new run"
                )
            self.stream_id = meta["stream_id"]
        self._usage = self._measure()
        self._remove_strays()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- state ------------------------------------------------------------------------------

    def _meta(self, key: str) -> str:
        return self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()[0]

    @property
    def acked_through(self) -> int:
        with self._lock:
            return int(self._meta("acked_through"))

    def _measure(self) -> int:
        acked = int(self._meta("acked_through"))
        entries = self._db.execute(
            "SELECT COALESCE(SUM(bytes), 0) FROM entries WHERE seq > ?", (acked,)
        ).fetchone()[0]
        files = self._db.execute(
            "SELECT COALESCE(SUM(size), 0) FROM files WHERE pruned = 0"
        ).fetchone()[0]
        return int(entries) + int(files)

    def _remove_strays(self) -> None:
        """Buffer files no row names (a copy interrupted before its entry committed)."""

        known = {row[0] for row in self._db.execute("SELECT path FROM files WHERE pruned = 0")}
        for item in self.buffer.rglob("*"):
            if item.is_file() and item.relative_to(self.buffer).as_posix() not in known:
                item.unlink()

    @property
    def used_bytes(self) -> int:
        with self._lock:
            return self._usage

    def cursor(self, source: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT offset FROM cursors WHERE source = ?", (source,)
            ).fetchone()
        return row[0] if row else 0

    def set_cursor(self, source: str, offset: int) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO cursors VALUES (?, ?) ON CONFLICT(source) DO UPDATE SET offset = ?",
                (source, offset, offset),
            )

    def known(self, key: str) -> bool:
        with self._lock:
            return (
                self._db.execute("SELECT 1 FROM entries WHERE key = ?", (key,)).fetchone()
                is not None
            )

    def is_refused(self, candidate_id: str) -> bool:
        with self._lock:
            return (
                self._db.execute(
                    "SELECT 1 FROM refused WHERE candidate_id = ?", (candidate_id,)
                ).fetchone()
                is not None
            )

    def last_sequence(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT MAX(seq) FROM entries").fetchone()
        return row[0] or 0

    def status(self) -> dict:
        with self._lock:
            acked = int(self._meta("acked_through"))
            last = self._db.execute("SELECT MAX(seq) FROM entries").fetchone()[0] or 0
            refused = dict(
                self._db.execute("SELECT reason, COUNT(*) FROM refused GROUP BY reason").fetchall()
            )
            return {
                "stream_id": self.stream_id,
                "uav_id": self.uav_id,
                "limit_bytes": self.limit_bytes,
                "reserve_bytes": self.reserve_bytes,
                "used_bytes": self._usage,
                "last_sequence": last,
                "acked_through": acked,
                "unacknowledged_entries": last - acked,
                "refused_sightings": refused,
                "paused_sources": sorted(self.paused),
            }

    # --- recording --------------------------------------------------------------------------

    def _store(self, item: LocalFile) -> tuple[str, str, int]:
        """Copy (hard-link when possible) a file into the buffer; (sha256, relative path, size)."""

        sha = file_sha256(item.path)
        if item.sha256 is not None and sha != item.sha256:
            raise ValueError(f"{item.path}: {sha} is not the recorded {item.sha256}")
        relative = f"{sha[7:9]}/{sha[7:]}{item.path.suffix}"
        target = self.buffer / relative
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{target.name}.tmp")
            temporary.unlink(missing_ok=True)
            try:
                os.link(item.path, temporary)
            except OSError:
                shutil.copyfile(item.path, temporary)
                with temporary.open("rb+") as handle:
                    os.fsync(handle.fileno())
            os.replace(temporary, target)
        return sha, relative, target.stat().st_size

    def record(self, draft: Draft) -> str:
        """Journal one entry: ``recorded``, ``known`` (journaled before), ``refused`` (a
        sighting that does not fit: a refusal entry was journaled instead) or ``paused``."""

        if self.known(draft.key):
            return "known"
        stored = [(item, *self._store(item)) for item in draft.files]
        body = json.dumps(draft.body, sort_keys=True, separators=(",", ":"))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if self._db.execute("SELECT 1 FROM entries WHERE key = ?", (draft.key,)).fetchone():
                    self._db.execute("ROLLBACK")
                    return "known"
                new_files = [
                    s
                    for s in stored
                    if self._db.execute(
                        "SELECT 1 FROM files WHERE sha256 = ? AND pruned = 0", (s[1],)
                    ).fetchone()
                    is None
                ]
                needed = len(body) + sum(size for *_, size in new_files)
                over = self._usage + needed
                if draft.admit == "sighting" and over > self.limit_bytes:
                    self._refuse(draft)
                    self._db.execute("COMMIT")
                    self._drop(new_files)
                    return "refused"
                if draft.admit == "update" and over > self.limit_bytes + self.reserve_bytes:
                    self._db.execute("ROLLBACK")
                    self._drop(new_files)
                    return "paused"
                seq = self._insert(draft.kind, draft.key, body, [s[1] for s in stored], len(body))
                for item, sha, relative, size in stored:
                    self._db.execute(
                        "INSERT INTO files (sha256, path, suffix, media_type, size, last_seq) "
                        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(sha256) DO UPDATE SET "
                        "last_seq = excluded.last_seq, pruned = 0, path = excluded.path",
                        (sha, relative, item.path.suffix, item.media_type, size, seq),
                    )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._usage += needed
        return "recorded"

    def _drop(self, stored: list) -> None:
        """Buffer copies made for an entry that was not journaled."""

        for _item, _sha, relative, _size in stored:
            (self.buffer / relative).unlink(missing_ok=True)

    def _insert(self, kind: str, key: str, body: str, files: list[str], size: int) -> int:
        cursor = self._db.execute(
            "INSERT INTO entries (kind, key, body, files, bytes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (kind, key, body, json.dumps(files), size, time.time()),
        )
        return cursor.lastrowid

    def _refuse(self, draft: Draft) -> None:
        reason = "buffer_full"
        if draft.candidate_id:
            self._db.execute(
                "INSERT OR IGNORE INTO refused VALUES (?, ?, ?)",
                (draft.candidate_id, reason, time.time()),
            )
        body = json.dumps(
            {
                "reason": reason,
                "kind": draft.kind,
                "key": draft.key,
                "candidate_id": draft.candidate_id,
                "capture_time_ns": draft.body.get("capture_time_ns")
                or (draft.body.get("frame") or {}).get("capture_time_ns"),
                "used_bytes": self._usage,
                "limit_bytes": self.limit_bytes,
            },
            sort_keys=True,
        )
        self._insert("refusal", f"refusal:{draft.key}", body, [], len(body))
        self._usage += len(body)
        logger.warning("observation journal full: refused %s (%s)", draft.key, reason)

    def refuse_dependent(self, draft: Draft) -> str:
        """A depth or description of a region whose sighting was refused: refused with it."""

        key = f"refusal:{draft.key}"
        if self.known(key):
            return "known"
        body = json.dumps(
            {
                "reason": "buffer_full",
                "detail": "its sighting was refused",
                "kind": draft.kind,
                "key": draft.key,
                "candidate_id": draft.candidate_id,
            },
            sort_keys=True,
        )
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._insert("refusal", key, body, [], len(body))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._usage += len(body)
        return "refused"

    # --- upload -----------------------------------------------------------------------------

    def next_batch(self, max_entries: int = 200, max_file_bytes: int = 8 * 1024**2) -> Batch:
        """The oldest unacknowledged entries, with each file the ground does not have yet.
        At least one entry when any is waiting, whatever its files weigh."""

        batch = Batch()
        with self._lock:
            acked = int(self._meta("acked_through"))
            rows = self._db.execute(
                "SELECT seq, kind, key, body, files FROM entries WHERE seq > ? ORDER BY seq "
                "LIMIT ?",
                (acked, max_entries),
            ).fetchall()
            taken: set[str] = set()
            size = 0
            for seq, kind, key, body, files in rows:
                shas = json.loads(files)
                extra = []
                for sha in shas:
                    if sha in taken:
                        continue
                    row = self._db.execute(
                        "SELECT path, suffix, media_type, size, sent FROM files WHERE sha256 = ?",
                        (sha,),
                    ).fetchone()
                    if row is None or row[4]:
                        continue
                    extra.append(
                        {
                            "sha256": sha,
                            "path": str(self.buffer / row[0]),
                            "suffix": row[1],
                            "media_type": row[2],
                            "size": row[3],
                        }
                    )
                added = sum(f["size"] for f in extra)
                if batch.entries and size + added > max_file_bytes:
                    break
                batch.entries.append(
                    {
                        "sequence": seq,
                        "kind": kind,
                        "key": key,
                        "body": json.loads(body),
                        "artifacts": shas,
                    }
                )
                batch.files.extend(extra)
                taken.update(f["sha256"] for f in extra)
                size += added
        return batch

    def mark_sent(self, shas: list[str], sent: bool = True) -> None:
        with self._lock:
            self._db.executemany(
                "UPDATE files SET sent = ? WHERE sha256 = ?", [(int(sent), s) for s in shas]
            )

    def acknowledge(self, through: int) -> int:
        """The ground durably holds every entry up to ``through``: drop their bodies and the
        files no later entry needs. Returns the bytes freed."""

        with self._lock:
            acked = int(self._meta("acked_through"))
            last = self._db.execute("SELECT MAX(seq) FROM entries").fetchone()[0] or 0
            through = min(int(through), last)
            if through <= acked:
                return 0
            self._db.execute("BEGIN IMMEDIATE")
            try:
                freed = self._db.execute(
                    "SELECT COALESCE(SUM(bytes), 0) FROM entries WHERE seq > ? AND seq <= ?",
                    (acked, through),
                ).fetchone()[0]
                prunable = self._db.execute(
                    "SELECT sha256, path, size FROM files WHERE pruned = 0 AND last_seq <= ?",
                    (through,),
                ).fetchall()
                self._db.execute(
                    "UPDATE entries SET body = '' WHERE seq > ? AND seq <= ?", (acked, through)
                )
                self._db.execute(
                    "UPDATE files SET pruned = 1 WHERE pruned = 0 AND last_seq <= ?", (through,)
                )
                self._db.execute(
                    "UPDATE meta SET value = ? WHERE key = 'acked_through'", (str(through),)
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            freed += sum(size for _, _, size in prunable)
            self._usage -= freed
        for _, relative, _ in prunable:
            (self.buffer / relative).unlink(missing_ok=True)
        return freed


class LocalPositionLog:
    """PX4's ``VehicleLocalPosition`` as the executor receives it, one JSON line per sample at
    most every :data:`LOCAL_POSITION_PERIOD_US` of PX4 time (#190). Each line is flushed, so the
    follower reads it at once; a sample older than the last one logged (a PX4 restart) starts
    the period again."""

    def __init__(self, path: Path, period_us: int = LOCAL_POSITION_PERIOD_US) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.period_us = int(period_us)
        self._handle = self.path.open("a", encoding="utf-8")
        self._last_us: int | None = None
        self._lock = threading.Lock()
        self.rows = 0

    def write(
        self,
        timestamp_us: int,
        x: float,
        y: float,
        z: float,
        heading: float,
        xy_valid: bool,
        z_valid: bool,
    ) -> bool:
        """Log one sample unless one was logged less than a period before it."""

        timestamp_us = int(timestamp_us)
        with self._lock:
            last = self._last_us
            if last is not None and last <= timestamp_us < last + self.period_us:
                return False
            if self._handle.closed:
                return False
            self._last_us = timestamp_us
            self._handle.write(
                json.dumps(
                    {
                        "timestamp_us": timestamp_us,
                        "x": float(x),
                        "y": float(y),
                        "z": float(z),
                        "heading": float(heading),
                        "xy_valid": bool(xy_valid),
                        "z_valid": bool(z_valid),
                    }
                )
                + "\n"
            )
            self._handle.flush()
            self.rows += 1
            return True

    def close(self) -> None:
        with self._lock:
            self._handle.close()


# --- following the stages' run folders ------------------------------------------------------


@dataclass(frozen=True)
class Sources:
    """The run folders this UAV's stages write (any may be absent) and the rig calibration."""

    detector: Path | None = None
    depth: Path | None = None
    slam: Path | None = None
    annotations: Path | None = None
    calibration: Path | None = None
    airborne_gate: bool = True
    local_position: Path | None = None
    """The executor's own PX4 local-position log (#190), followed when there is no SLAM run."""

    def describe(self) -> dict:
        return {
            "detector": str(self.detector) if self.detector else None,
            "depth": str(self.depth) if self.depth else None,
            "slam": str(self.slam) if self.slam else None,
            "annotations": str(self.annotations) if self.annotations else None,
            "calibration": str(self.calibration) if self.calibration else None,
            "airborne_gate": self.airborne_gate,
            "local_position": str(self.local_position) if self.local_position else None,
        }


END_MARKERS = {
    "detector": "summary.json",
    "depth": "regions-summary.json",
    "slam": "run-end.json",
    "annotations": "summary.json",
}


class ObservationFollower:
    """Reads the stages' folders as they grow and journals what they write. ``start()`` runs
    it on its own thread; ``poll()`` is one pass (tests call it directly)."""

    LINES_PER_PASS = 2000

    def __init__(self, journal: ObservationJournal, sources: Sources, poll_s: float = 0.5):
        self.journal = journal
        self.sources = sources
        self.poll_s = poll_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.counts: dict[str, int] = {}

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="argus-observations", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:  # noqa: BLE001 - keep following; the next pass retries
                logger.exception("observation follower pass failed")
            self._stop.wait(self.poll_s)

    def _count(self, outcome: str) -> None:
        self.counts[outcome] = self.counts.get(outcome, 0) + 1

    def _record(self, draft: Draft) -> str:
        if draft.candidate_id and draft.admit != "sighting":
            if self.journal.is_refused(draft.candidate_id):
                outcome = self.journal.refuse_dependent(draft)
                self._count(outcome)
                return outcome
        outcome = self.journal.record(draft)
        self._count(outcome)
        return outcome

    def poll(self) -> None:
        """One pass: the stream header, then SLAM (or the executor's PX4 local position),
        detector, depth and annotation lines."""

        self._header()
        s = self.sources
        if s.slam is not None:
            self._stage("slam", s.slam, manifest="run.json")
            self._follow("slam", s.slam, "records.jsonl", self._slam_record)
            self._follow("slam", s.slam, "alignments.jsonl", self._alignment)
            self._follow("slam", s.slam, "init-references.jsonl", self._reference)
        if s.local_position is not None:
            # Before the detector, so its end follows every sample logged until then (#190).
            self._follow(
                "local_position",
                s.local_position.parent,
                s.local_position.name,
                self._local_position,
            )
        if s.detector is not None:
            self._stage("detector", s.detector, manifest="run.json", required=True)
            self._follow("detector", s.detector, "detections.jsonl", self._detection)
        if s.depth is not None:
            self._stage("depth", s.depth, manifest="run.json", required=True)
            self._follow("depth", s.depth, "depth.jsonl", self._depth)
        if s.annotations is not None:
            self._stage("annotations", s.annotations, manifest="run.json")
            self._follow("annotations", s.annotations, "annotations.jsonl", self._annotation)
        for stage, folder in (
            ("slam", s.slam),
            ("detector", s.detector),
            ("depth", s.depth),
            ("annotations", s.annotations),
        ):
            if folder is not None:
                self._end(stage, folder)

    def _header(self) -> None:
        if not self.journal.known("config"):
            self._record(
                Draft(
                    "config",
                    "config",
                    {"uav_id": self.journal.uav_id, "sources": self.sources.describe()}
                    | {
                        "airborne_gate": self.sources.airborne_gate,
                        "limit_bytes": self.journal.limit_bytes,
                    },
                    admit="always",
                )
            )
        calibration = self.sources.calibration
        if calibration is not None and calibration.is_file():
            sha = file_sha256(calibration)
            key = f"calibration:{sha}"
            if not self.journal.known(key):
                self._record(
                    Draft(
                        "calibration",
                        key,
                        {"sha256": sha, "path": str(calibration)},
                        (LocalFile(calibration, sha, "application/json"),),
                        admit="always",
                    )
                )

    def _stage(self, stage: str, folder: Path, manifest: str, required: bool = False) -> bool:
        key = f"stage:{stage}"
        if self.journal.known(key):
            return True
        path = folder / manifest
        if not path.is_file():
            if required or not (folder.is_dir()):
                return False
            content = None
        else:
            try:
                content = json.loads(path.read_text())
            except ValueError:
                return False  # still being written
        self._record(
            Draft(
                "stage",
                key,
                {"stage": stage, "folder": str(folder), "manifest": content},
                admit="always",
            )
        )
        return True

    def _end(self, stage: str, folder: Path) -> None:
        key = f"end:{stage}"
        if self.journal.known(key) or not (folder / END_MARKERS[stage]).is_file():
            return
        if stage in self.journal.paused:
            return
        for name in self._files(stage):
            path = folder / name
            if path.is_file() and self.journal.cursor(f"{stage}/{name}") < path.stat().st_size:
                return  # not everything read yet
        self._record(Draft("source_end", key, {"stage": stage}, admit="always"))

    @staticmethod
    def _files(stage: str) -> tuple[str, ...]:
        return {
            "slam": ("records.jsonl", "alignments.jsonl", "init-references.jsonl"),
            "detector": ("detections.jsonl",),
            "depth": ("depth.jsonl",),
            "annotations": ("annotations.jsonl",),
        }[stage]

    def _follow(
        self, stage: str, folder: Path, name: str, parse: Callable[[dict, int, Path], list[Draft]]
    ) -> None:
        if stage in ("detector", "depth") and not self.journal.known(f"stage:{stage}"):
            return  # its manifest first
        source = f"{stage}/{name}"
        path = folder / name
        if not path.is_file():
            return
        offset = self.journal.cursor(source)
        with path.open("rb") as handle:
            handle.seek(offset)
            data = handle.read()
        lines = 0
        position = offset
        paused = False
        while lines < self.LINES_PER_PASS:
            end = data.find(b"\n", position - offset)
            if end < 0:
                break  # a line still being written
            raw = data[position - offset : end]
            line_offset = position
            position = offset + end + 1
            lines += 1
            if not raw.strip():
                self.journal.set_cursor(source, position)
                continue
            try:
                record = json.loads(raw)
            except ValueError:
                logger.warning("%s@%d: not JSON; skipped", source, line_offset)
                self.journal.set_cursor(source, position)
                continue
            drafts = parse(record, line_offset, folder)
            if any(self._record(d) == "paused" for d in drafts):
                paused = True
                break
            self.journal.set_cursor(source, position)
        if paused:
            self.journal.paused.add(stage)
        else:
            self.journal.paused.discard(stage)

    # --- one parser per source --------------------------------------------------------------

    def _slam_record(self, line: dict, offset: int, folder: Path) -> list[Draft]:
        return [Draft("slam_record", f"slam:{line['sequence']}", {"line": line})]

    def _alignment(self, line: dict, offset: int, folder: Path) -> list[Draft]:
        return [Draft("alignment", f"alignment:@{offset}", {"line": line})]

    def _reference(self, line: dict, offset: int, folder: Path) -> list[Draft]:
        return [Draft("reference", f"reference:@{offset}", {"line": line})]

    def _local_position(self, line: dict, offset: int, folder: Path) -> list[Draft]:
        return [Draft("local_position", f"local_position:@{offset}", {"line": line})]

    def _detection(self, frame: dict, offset: int, folder: Path) -> list[Draft]:
        if frame.get("kind") != "argus.detection-frame" or frame.get("status") != "processed":
            return []
        image = frame["image"]
        head = {k: v for k, v in frame.items() if k not in ("regions", "timing")}
        drafts = []
        for region in frame["regions"]:
            if not region.get("candidate"):
                continue
            candidate = region["candidate_id"]
            drafts.append(
                Draft(
                    "sighting",
                    f"sighting:{candidate}",
                    {"frame": head, "region": region, "folder": str(folder)},
                    (LocalFile(folder / image["path"], image["sha256"], image["media_type"]),),
                    admit="sighting",
                    candidate_id=candidate,
                )
            )
        return drafts

    def _depth(self, record: dict, offset: int, folder: Path) -> list[Draft]:
        if record.get("kind") != "argus.depth-region" or not record.get("candidate_id"):
            return []
        files = tuple(
            LocalFile(folder / ref["path"], ref["sha256"], ref["media_type"])
            for ref in (record.get("right_image"), record.get("disparity"))
            if ref
        )
        return [
            Draft(
                "depth",
                f"depth:{record['candidate_id']}",
                {"record": record, "folder": str(folder)},
                files,
                candidate_id=record["candidate_id"],
            )
        ]

    def _annotation(self, line: dict, offset: int, folder: Path) -> list[Draft]:
        request, annotation = line["request"], line["annotation"]
        refs = [(folder, request["crop"]), (folder, request["context"])]
        if request["kind"] == "periodic":
            refs.append((Path(request["source_run"]), request["source_image"]))
        files = tuple(
            LocalFile(base / ref["path"], ref["sha256"], ref["media_type"]) for base, ref in refs
        )
        return [
            Draft(
                "annotation_state",
                f"annotation:{annotation['annotation_id']}:{annotation['status']}",
                {"line": line, "folder": str(folder)},
                files,
                candidate_id=request.get("candidate_id"),
            )
        ]
