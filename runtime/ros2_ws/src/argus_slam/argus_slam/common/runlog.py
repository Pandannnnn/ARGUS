"""The run folder's append-only SLAM record log (``records.jsonl``).

One JSON object per line, in emission order, with the same fields as the ROS
``argus_slam_msgs/SlamRecord`` envelope; ``record`` holds the contract record itself::

    {"schema": "argus-slam-record/v1", "record_type": "pose_sample", "sequence": 12,
     "uav_id": "uav-1", "estimator_instance_id": "vins-fusion-a",
     "map_session_id": "…", "simulation_time_ns": 41250000000, "record": {…}}

The log is opened for appending only and never rewritten: a correction is a new revision
batch, not an edit. Each line is flushed when written and the file is fsynced at least every
``fsync_every_s`` seconds and on close, so a crash loses at most that much.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

from argus_slam.common.records import SCHEMA, envelope

LOG_NAME = "records.jsonl"


class RunLog:
    def __init__(self, path: Path, fsync_every_s: float = 1.0) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # "a": append-only; an existing log is continued, never truncated.
        self._f = self.path.open("a", encoding="utf-8")
        self._fsync_every_s = fsync_every_s
        self._last_sync = time.monotonic()
        self.last_sequence: int | None = None

    def append(self, record_type: str, record: dict) -> dict:
        line = envelope(record_type, record)
        seq = line["sequence"]
        if self.last_sequence is not None and seq <= self.last_sequence:
            raise ValueError(f"sequence {seq} does not follow {self.last_sequence}")
        self._f.write(json.dumps(line, separators=(",", ":")) + "\n")
        self._f.flush()
        self.last_sequence = seq
        if time.monotonic() - self._last_sync >= self._fsync_every_s:
            os.fsync(self._f.fileno())
            self._last_sync = time.monotonic()
        return line

    def close(self) -> None:
        if not self._f.closed:
            self._f.flush()
            os.fsync(self._f.fileno())
            self._f.close()

    def __enter__(self) -> RunLog:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def read(path: Path) -> Iterator[dict]:
    """Envelopes of a record log, in order. A torn last line (crash) is reported, not hidden."""

    with Path(path).open(encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            if not raw.endswith("\n"):
                raise ValueError(f"{path}:{n}: torn last line")
            line = json.loads(raw)
            if line.get("schema") != SCHEMA:
                raise ValueError(f"{path}:{n}: unknown schema {line.get('schema')!r}")
            yield line
