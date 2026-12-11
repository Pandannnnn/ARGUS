"""Upload the observation journal to the ground (#95): ``POST /api/v1/executors/{id}/sync``.

Its own thread, so a slow or absent ground link never delays the flight thread, the command
claims or the journal. Each batch carries the oldest unacknowledged entries and every file
they need that the ground does not hold yet. The reply acknowledges the highest contiguous
sequence durably received with its files; the journal then frees what is acknowledged. A
file the ground reports missing is sent again. While the link is down, batches fail and the
journal keeps growing within its limit; on reconnection everything after the last
acknowledgement goes up once, in order. Reconnection never claims or starts anything.
"""

import base64
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from argus_executor.observations import ObservationJournal
from argus_executor.sync import Backend, Unreachable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UploadConfig:
    uav_id: str
    max_entries: int = 200
    max_file_bytes: int = 8 * 1024**2
    idle_s: float = 1.0
    status_s: float = 5.0
    """Send the journal status at least this often, even with nothing new."""
    retry_s: float = 1.0


class ObservationUploader:
    def __init__(
        self,
        backend: Backend,
        journal: ObservationJournal,
        config: UploadConfig,
        clock: Callable[[], float] = time.monotonic,
        trace: Path | None = None,
    ) -> None:
        self.backend = backend
        self.journal = journal
        self.config = config
        self.clock = clock
        self._trace = trace.open("a", encoding="utf-8") if trace else None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_status = 0.0
        self.link_ok: bool | None = None
        self.batches = 0
        self.failures = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="argus-obs-sync", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)
        if self._trace is not None:
            self._trace.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                more = self.step()
            except Exception:  # noqa: BLE001 - never let the upload thread die
                logger.exception("observation upload step failed")
                more = False
            if not more:
                self._stop.wait(self.config.idle_s if self.link_ok else self.config.retry_s)

    def step(self) -> bool:
        """Send one batch; True when more is waiting and the link works."""

        now = self.clock()
        batch = self.journal.next_batch(self.config.max_entries, self.config.max_file_bytes)
        if not batch.entries and now < self._next_status:
            return False
        files = []
        for item in batch.files:
            data = Path(item["path"]).read_bytes()
            files.append(
                {
                    "sha256": item["sha256"],
                    "media_type": item["media_type"],
                    "suffix": item["suffix"],
                    "size_bytes": len(data),
                    "data_base64": base64.b64encode(data).decode("ascii"),
                }
            )
        body = {
            "schema_version": 1,
            "stream_id": self.journal.stream_id,
            "entries": batch.entries,
            "files": files,
            "journal": self.journal.status(),
        }
        first = batch.entries[0]["sequence"] if batch.entries else None
        last = batch.entries[-1]["sequence"] if batch.entries else None
        started = time.time()
        try:
            response = self.backend.post(f"/api/v1/executors/{self.config.uav_id}/sync", body)
        except Unreachable as error:
            self.failures += 1
            if self.link_ok is not False:
                logger.warning("observation upload: ground link down (%s)", error)
            self.link_ok = False
            self._log(started, "unreachable", first, last, len(files), detail=str(error)[:200])
            return False
        self._next_status = now + self.config.status_s
        if response.status != 200:
            self._log(started, f"http {response.status}", first, last, len(files), response.body)
            logger.warning("observation upload refused: %s %s", response.status, response.body)
            self.link_ok = True
            return False
        if self.link_ok is False:
            logger.info("observation upload: ground link back")
        self.link_ok = True
        self.batches += 1
        ack = response.body
        self.journal.mark_sent([f["sha256"] for f in files])
        missing = ack.get("missing_files") or []
        if missing:
            self.journal.mark_sent(missing, sent=False)
        freed = self.journal.acknowledge(int(ack.get("acked_through", 0)))
        self._log(started, "ok", first, last, len(files), ack | {"freed_bytes": freed})
        return bool(batch.entries) and self.journal.last_sequence() > self.journal.acked_through

    def _log(self, started: float, outcome: str, first, last, files: int, detail=None) -> None:
        if self._trace is None:
            return
        status = self.journal.status()
        self._trace.write(
            json.dumps(
                {
                    "wall": started,
                    "duration_s": round(time.time() - started, 3),
                    "outcome": outcome,
                    "first": first,
                    "last": last,
                    "files": files,
                    "last_sequence": status["last_sequence"],
                    "acked_through": status["acked_through"],
                    "used_bytes": status["used_bytes"],
                    "paused": status["paused_sources"],
                    "refused": status["refused_sightings"],
                    "detail": detail,
                },
                default=str,
            )
            + "\n"
        )
        self._trace.flush()
