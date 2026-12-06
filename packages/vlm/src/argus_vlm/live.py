"""Live: describe the detector's newest candidates while a simulation runs (coexistence gate).

The worker follows a live detector run folder (``argus-detect live --out <dir>``). For each
newly finished frame with a candidate region it takes the highest-confidence candidate, builds
the pair from the exact saved frame (hash-checked) and enqueues it. The queue holds
``queue.max_pending`` pairs; a newer pair replaces the oldest, which is recorded as
``skipped``. One request runs at a time with batch size one, back to back, so the measured
load is the worst case the queue allows.

The worker reads only files the detector has already written. It never subscribes to the
camera, and it cannot delay SLAM, the detector or the flight: those run in their own
processes. What the shared machine does to them is what the coexistence gate measures.
"""

import json
import threading
import time
from collections import deque
from pathlib import Path

from argus_contracts.observations import AnnotationStatus
from argus_detection.records import FrameRecord

from argus_vlm.config import VlmConfig
from argus_vlm.model import VlmModel
from argus_vlm.pairs import PairRecord, make_pair, open_pair, refuse_sealed
from argus_vlm.screening import ResultWriter, Timing, annotate, describe_pair, now


class RecordFollower:
    """Yields complete detector records appended to ``detections.jsonl`` since the last poll."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._offset = 0
        self._partial = b""

    def poll(self) -> list[FrameRecord]:
        if not self.path.is_file():
            return []
        with open(self.path, "rb") as handle:
            handle.seek(self._offset)
            data = handle.read()
        self._offset += len(data)
        data = self._partial + data
        lines = data.split(b"\n")
        self._partial = lines.pop()
        return [FrameRecord.model_validate_json(line) for line in lines if line.strip()]


class PendingPairs:
    """A bounded queue that drops the oldest pending pair when full."""

    def __init__(self, max_pending: int) -> None:
        self._items: deque = deque()
        self._max = max_pending
        self._cond = threading.Condition()
        self._closed = False

    def put(self, item):
        """Enqueue ``item``; return the item dropped to make room, if any."""

        with self._cond:
            dropped = self._items.popleft() if len(self._items) >= self._max else None
            self._items.append(item)
            self._cond.notify()
            return dropped

    def get(self):
        """Block for the next item; None once closed."""

        with self._cond:
            while not self._items and not self._closed:
                self._cond.wait()
            return self._items.popleft() if self._items else None

    def close(self) -> list:
        """Stop the worker after its current request; return the pairs never started."""

        with self._cond:
            self._closed = True
            left = list(self._items)
            self._items.clear()
            self._cond.notify_all()
            return left


def wait_for_run(detector_run: Path, timeout_s: float) -> dict:
    deadline = time.monotonic() + timeout_s
    manifest = Path(detector_run) / "run.json"
    while not manifest.is_file():
        if time.monotonic() > deadline:
            raise TimeoutError(f"no detector run appeared at {detector_run} in {timeout_s} s")
        time.sleep(0.2)
    return json.loads(manifest.read_text())


def run_live(
    config: VlmConfig,
    model: VlmModel,
    writer: ResultWriter,
    detector_run: Path,
    duration_s: float,
    wait_for_run_s: float = 120.0,
    poll_s: float = 0.05,
) -> dict:
    detector_run = Path(detector_run)
    refuse_sealed([str(detector_run)])
    manifest = wait_for_run(detector_run, wait_for_run_s)
    condition = {k: str(v) for k, v in manifest.get("conditions", {}).items()}
    refuse_sealed(list(condition.values()))
    pairs_log = open(writer.out_dir / "pairs.jsonl", "a", encoding="utf-8")
    lock = threading.Lock()
    queue = PendingPairs(config.queue.max_pending)
    stats = {
        "frames_seen": 0,
        "frames_with_candidates": 0,
        "enqueued": 0,
        "replaced_in_queue": 0,
        "left_at_end": 0,
        "pair_errors": [],
    }

    def write(result) -> None:
        with lock:
            writer.write(result)

    def skip(item, reason: str) -> None:
        pair, _, _, timing, requested_at = item
        stamp = time.time_ns()
        write(
            annotate(
                config,
                writer.run_id,
                pair,
                AnnotationStatus.SKIPPED,
                requested_at,
                Timing(**timing, started_wall_ns=stamp, finished_wall_ns=stamp),
                reason=reason,
            )
        )

    def worker() -> None:
        while (item := queue.get()) is not None:
            pair, crop, context, timing, _ = item
            write(describe_pair(config, model, writer.run_id, pair, crop, context, timing))

    thread = threading.Thread(target=worker, name="vlm-worker", daemon=True)
    thread.start()
    follower = RecordFollower(detector_run / "detections.jsonl")
    deadline = time.monotonic() + duration_s
    try:
        while time.monotonic() < deadline:
            for record in follower.poll():
                stats["frames_seen"] += 1
                candidates = [r for r in record.regions if r.candidate]
                if record.status != "processed" or not candidates:
                    continue
                stats["frames_with_candidates"] += 1
                try:
                    pair: PairRecord = make_pair(
                        detector_run,
                        record,
                        candidates[0],
                        config.images,
                        writer.out_dir,
                        condition,
                        "live",
                    )
                    crop, context = open_pair(writer.out_dir, pair)
                except Exception as error:  # noqa: BLE001 - kept as evidence, never fatal
                    stats["pair_errors"].append(
                        f"{record.image_id}: {type(error).__name__}: {error}"[:300]
                    )
                    continue
                pairs_log.write(pair.model_dump_json() + "\n")
                pairs_log.flush()
                timing = {
                    "source_received_wall_ns": record.timing.received_wall_ns,
                    "detector_finished_wall_ns": record.timing.finished_wall_ns,
                    "enqueued_wall_ns": time.time_ns(),
                }
                stats["enqueued"] += 1
                dropped = queue.put((pair, crop, context, timing, now()))
                if dropped is not None:
                    stats["replaced_in_queue"] += 1
                    skip(dropped, "replaced by a newer candidate (queue full)")
            time.sleep(poll_s)
    finally:
        left = queue.close()
        thread.join()
        for item in left:
            stats["left_at_end"] += 1
            skip(item, "the live run ended before the request started")
        pairs_log.close()
    return stats
