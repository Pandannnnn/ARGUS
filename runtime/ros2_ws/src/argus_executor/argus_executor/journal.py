"""Per-UAV local journal: received commands, flight progress and an outbox of events.

A command is journaled before ``received`` is reported, so receipt is durable and a
duplicate delivery or executor restart finds the existing execution instead of starting
another flight. Events wait in the outbox, in order, until the backend accepts them (the
ground link may be down). SQLite with ``synchronous=FULL``; one connection behind a lock is
shared by the flight thread (state changes only, never per tick) and the HTTP thread.
"""

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TERMINAL = frozenset({"completed", "failed", "aborted"})

SCHEMA = """
CREATE TABLE IF NOT EXISTS executions (
    execution_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    command_json TEXT NOT NULL,
    state TEXT NOT NULL,          -- last state reported: received, started or terminal
    phase TEXT NOT NULL,          -- flight phase, for restart recovery
    outcome TEXT,
    abort_action TEXT,
    received_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id TEXT NOT NULL,
    event_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    sent_at REAL
);
"""


@dataclass(frozen=True)
class Entry:
    execution_id: str
    run_id: str
    command: dict
    state: str
    phase: str
    outcome: str | None
    abort_action: str | None

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL


class Journal:
    def __init__(self, path: Path, uav_id: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.uav_id = uav_id
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- executions -----------------------------------------------------------------------

    def _entry(self, row) -> Entry | None:
        if row is None:
            return None
        execution_id, run_id, command_json, state, phase, outcome, abort_action = row
        return Entry(
            execution_id, run_id, json.loads(command_json), state, phase, outcome, abort_action
        )

    _COLUMNS = "execution_id, run_id, command_json, state, phase, outcome, abort_action"

    def get(self, execution_id: str) -> Entry | None:
        with self._lock:
            row = self._db.execute(
                f"SELECT {self._COLUMNS} FROM executions WHERE execution_id = ?", (execution_id,)
            ).fetchone()
        return self._entry(row)

    def active(self) -> Entry | None:
        """The one execution not yet terminal (there is at most one per UAV)."""

        with self._lock:
            row = self._db.execute(
                f"SELECT {self._COLUMNS} FROM executions "
                "WHERE state NOT IN ('completed', 'failed', 'aborted') "
                "ORDER BY received_at LIMIT 1"
            ).fetchone()
        return self._entry(row)

    def accept(self, command: dict, run_id: str, sim_ns: int) -> bool:
        """Journal a new command and queue ``received``. False if it was already known."""

        execution_id = str(command["execution_id"])
        now = time.time()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                known = self._db.execute(
                    "SELECT 1 FROM executions WHERE execution_id = ?", (execution_id,)
                ).fetchone()
                if known:
                    self._db.execute("ROLLBACK")
                    return False
                self._db.execute(
                    "INSERT INTO executions VALUES (?, ?, ?, 'received', 'received', NULL, NULL,"
                    " ?, ?)",
                    (execution_id, run_id, json.dumps(command), now, now),
                )
                self._enqueue(execution_id, run_id, "received", sim_ns, None, now)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return True

    def set_phase(self, execution_id: str, phase: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE executions SET phase = ?, updated_at = ? WHERE execution_id = ?",
                (phase, time.time(), execution_id),
            )

    def set_abort(self, execution_id: str, action: str) -> bool:
        """Record an operator abort; True if it is new or changed."""

        with self._lock:
            cursor = self._db.execute(
                "UPDATE executions SET abort_action = ?, updated_at = ? "
                "WHERE execution_id = ? AND (abort_action IS NULL OR abort_action != ?)",
                (action, time.time(), execution_id, action),
            )
        return cursor.rowcount > 0

    def report(
        self, execution_id: str, state: str, sim_ns: int, failure_reason: str | None = None
    ) -> None:
        """Record a state change and queue its event in one transaction."""

        now = time.time()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                run_id = self._db.execute(
                    "SELECT run_id FROM executions WHERE execution_id = ?", (execution_id,)
                ).fetchone()[0]
                self._db.execute(
                    "UPDATE executions SET state = ?, outcome = ?, updated_at = ? "
                    "WHERE execution_id = ?",
                    (state, failure_reason, now, execution_id),
                )
                self._enqueue(execution_id, run_id, state, sim_ns, failure_reason, now)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def restate(self, execution_id: str, sim_ns: int) -> None:
        """Queue the current state again with a new event ID (reconciliation after a gap)."""

        entry = self.get(execution_id)
        if entry is not None:
            with self._lock:
                self._enqueue(
                    execution_id,
                    entry.run_id,
                    entry.state,
                    sim_ns,
                    entry.outcome if entry.state == "failed" else None,
                    time.time(),
                )

    # --- outbox ---------------------------------------------------------------------------

    def _enqueue(
        self,
        execution_id: str,
        run_id: str,
        state: str,
        sim_ns: int,
        failure_reason: str | None,
        now: float,
    ) -> None:
        cursor = self._db.execute(
            "INSERT INTO outbox (execution_id, event_json, created_at) VALUES (?, '', ?)",
            (execution_id, now),
        )
        seq = cursor.lastrowid
        event = {
            "metadata": {
                "schema_version": 1,
                "event_id": str(uuid.uuid4()),
                "run_id": run_id,
                "producer_id": self.uav_id,
                "sequence": seq,
                "simulation_time_ns": max(0, int(sim_ns)),
                "recorded_at": datetime.fromtimestamp(now, UTC).isoformat(),
            },
            "execution_id": execution_id,
            "uav_id": self.uav_id,
            "state": state,
            "failure_reason": (failure_reason or "unspecified failure")[:500]
            if state == "failed"
            else None,
        }
        self._db.execute("UPDATE outbox SET event_json = ? WHERE seq = ?", (json.dumps(event), seq))

    def pending(self, limit: int = 20) -> list[tuple[int, dict]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT seq, event_json FROM outbox WHERE sent_at IS NULL ORDER BY seq LIMIT ?",
                (limit,),
            ).fetchall()
        return [(seq, json.loads(body)) for seq, body in rows]

    def mark_sent(self, seq: int) -> None:
        with self._lock:
            self._db.execute("UPDATE outbox SET sent_at = ? WHERE seq = ?", (time.time(), seq))

    def unsent(self, execution_id: str) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT COUNT(*) FROM outbox WHERE execution_id = ? AND sent_at IS NULL",
                (execution_id,),
            ).fetchone()[0]
