"""Replay a sealed recording to a consumer at 1x simulation time, with bounded buffering.

Baseline playback advances one second of source simulation time per second of wall time. A slower
rate exists only as labelled debugging. Messages are delivered in source-time order (ties in the
original arrival order) with their original capture keys, payload bytes and source timestamps.

A pacer thread releases each message at its due time into a bounded queue; a delivery thread hands
the queue to the sink. The pacer never blocks and never drops: a full queue stops the attempt with
an explicit ``buffer_overflow`` failure, and a pacer that falls behind schedule by more than the
lateness bound stops it with ``pacing_lag``. Nothing is slowed or discarded to report success.

This module only reads the archive and calls a sink. It starts no simulator, PX4, executor,
backend, mission or dispatch, and it publishes nothing but the archive's allowlisted streams.
"""

from __future__ import annotations

import hashlib
import json
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from . import archive as arc
from . import report
from .inputs import Inputs, forbidden
from .mcap import PayloadReader

NS = 1_000_000_000


class ReplayRefused(Exception):
    def __init__(self, refusals: list[dict]) -> None:
        self.refusals = refusals
        super().__init__("; ".join(f"{r['code']}: {r['detail']}" for r in refusals))


@dataclass(frozen=True)
class Delivery:
    key: str
    stream: str
    topic: str
    type: str
    stamp_ns: int
    sha256: str
    data: bytes
    due_ns: int  # monotonic


class Sink(Protocol):
    """A consumer interface independent of any SLAM build."""

    name: str

    def open(self, streams: list[dict]) -> None: ...

    def deliver(self, d: Delivery) -> None: ...

    def close(self) -> dict: ...


@dataclass
class ReplayOptions:
    rate: float = 1.0
    debug_pacing: bool = False
    queue_depth: int = 512
    max_lateness_s: float = 0.25
    lead_s: float = 0.5
    diagnostic: bool = False
    """Replay a recording that is not accepted (labelled diagnostic; never acceptance evidence)."""


def plan(entries: list[arc.IndexEntry]) -> list[arc.IndexEntry]:
    """Source simulation time order; ties keep the original arrival (file) order."""

    ranked = sorted(enumerate(entries), key=lambda p: (p[1].stamp_ns, p[0]))
    return [e for _, e in ranked]


def preflight(archive: Path, opts: ReplayOptions) -> tuple[dict, dict, Inputs]:
    """Verify the archive and the request; refuse explicitly."""

    refusals = []
    if opts.rate <= 0 or opts.rate > 1.0:
        refusals.append(arc.refusal("rate_refused", f"rate {opts.rate}: only 1x or slower"))
    elif opts.rate != 1.0 and not opts.debug_pacing:
        refusals.append(
            arc.refusal("rate_refused", "a rate below 1x is debugging only: pass --debug-pacing")
        )
    if opts.queue_depth < 1:
        refusals.append(arc.refusal("queue_refused", "queue depth must be at least 1"))
    verification = arc.verify(archive)
    refusals += verification["refusals"]
    status = verification.get("recording") or arc.recording_status(archive)
    if verification["ok"] and status["verdict"] != "accepted" and not opts.diagnostic:
        refusals.append(
            arc.refusal(
                "recording_not_accepted",
                f"recording verdict is {status['verdict']}; replay it only with --diagnostic",
            )
        )
    if refusals:
        raise ReplayRefused(refusals)
    manifest = arc.load_manifest(archive)
    inputs = Inputs.from_dict(manifest["inputs"])
    for s in inputs.streams:
        for patterns in (inputs.forbidden_replay, inputs.forbidden_record):
            if (p := forbidden(s.replay_topic, patterns)) is not None:
                raise ReplayRefused(
                    [arc.refusal("forbidden_topic", f"{s.replay_topic} matches {p!r}")]
                )
    return manifest, verification, inputs


def replay(archive: Path, sink: Sink, opts: ReplayOptions, out_dir: Path | None = None) -> dict:
    archive = Path(archive)
    attempt_id = str(uuid.uuid4())
    out = out_dir or archive / "replays" / attempt_id
    out.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "schema": "argus-raw-replay-attempt/v1",
        "attempt_id": attempt_id,
        "archive": str(archive),
        "sink": sink.name,
        "started_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "pacing": {
            "mode": "baseline_1x" if opts.rate == 1.0 else "debug_slower",
            "rate": opts.rate,
            "note": "1 s of source simulation time per 1 s of wall time"
            if opts.rate == 1.0
            else "DEBUGGING ONLY: slower than baseline; not baseline replay evidence",
        },
        "buffer": {
            "policy": "bounded FIFO; a full queue fails the attempt (no blocking, no drops)",
            "queue_depth": opts.queue_depth,
        },
        "max_lateness_s": opts.max_lateness_s,
        "diagnostic": opts.diagnostic,
        "limits": report.LIMITS,
    }
    try:
        manifest, verification, inputs = preflight(archive, opts)
    except ReplayRefused as error:
        result |= {"status": "refused", "refusals": error.refusals}
        _write(out, result)
        return result
    result |= {
        "recording_id": manifest["recording_id"],
        "recording_verdict": (verification.get("recording") or {}).get("verdict"),
        "manifest_sha256": arc.sha256_file(archive / "manifest.json"),
        "streams": [s.as_dict() for s in inputs.streams],
    }
    by_stream = {s.stream: s for s in inputs.streams}
    entries = plan(arc.read_index(archive))
    q: queue.Queue = queue.Queue(maxsize=opts.queue_depth)
    failure: dict = {}
    stop = threading.Event()
    log = (out / "deliveries.jsonl").open("w")
    stats = {"released": 0, "delivered": 0, "max_lateness_s": 0.0, "max_queue": 0, "last": 0}
    delivered_lock = threading.Lock()

    def fail(code: str, detail: str) -> None:
        if not failure:
            failure.update({"code": code, "detail": detail})
        stop.set()

    def deliver_loop(t0: int) -> None:
        while True:
            item = q.get()
            if item is None:
                return
            try:
                sink.deliver(item)
            except Exception as error:  # a sink failure is the attempt's failure
                fail("sink_error", f"{type(error).__name__}: {error}")
                return
            now = time.monotonic_ns()
            with delivered_lock:
                stats["delivered"] += 1
            log.write(
                json.dumps(
                    {
                        "key": item.key,
                        "stream": item.stream,
                        "stamp_ns": item.stamp_ns,
                        "sha256": item.sha256,
                        "due_s": round((item.due_ns - t0) / NS, 6),
                        "delivered_s": round((now - t0) / NS, 6),
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )

    sink.open([s.as_dict() for s in inputs.streams])
    files = {}
    wall_start = time.time_ns()
    t0 = time.monotonic_ns() + int(opts.lead_s * NS)
    worker = threading.Thread(target=deliver_loop, args=(t0,), daemon=True)
    worker.start()
    first = entries[0].stamp_ns if entries else 0
    try:
        for e in entries:
            if stop.is_set():
                break
            stream = by_stream[e.stream]
            reader = files.get(e.file)
            if reader is None:
                reader = files[e.file] = PayloadReader((archive / e.file).open("rb"))
            data = reader.read(e.offset, e.size, e.chunk())
            if hashlib.sha256(data).hexdigest() != e.sha256:
                fail("payload_hash_mismatch", e.key)
                break
            due = t0 + int((e.stamp_ns - first) / opts.rate)
            wait = due - time.monotonic_ns()
            if wait > 0:
                time.sleep(wait / NS)
            late = (time.monotonic_ns() - due) / NS
            stats["max_lateness_s"] = max(stats["max_lateness_s"], late)
            if late > opts.max_lateness_s:
                fail("pacing_lag", f"{e.key} released {late:.3f} s late")
                break
            d = Delivery(
                e.key, e.stream, stream.replay_topic, stream.type, e.stamp_ns, e.sha256, data, due
            )
            try:
                q.put_nowait(d)
            except queue.Full:
                fail(
                    "buffer_overflow",
                    f"queue of {opts.queue_depth} full at {e.key} "
                    f"({stats['delivered']} delivered, {stats['released']} released)",
                )
                break
            stats["released"] += 1
            stats["last"] = time.monotonic_ns()
            stats["max_queue"] = max(stats["max_queue"], q.qsize())
    finally:
        for reader in files.values():
            reader.f.close()
        # The worker delivers what was already released, then stops: a failed attempt stops
        # releasing, it does not discard.
        while worker.is_alive():
            try:
                q.put(None, timeout=0.5)
                break
            except queue.Full:
                continue
        worker.join(timeout=60)
        sink_summary = sink.close()
        log.close()
    wall_end = time.time_ns()
    span = (entries[-1].stamp_ns - first) / NS if entries else 0.0
    wall = (wall_end - wall_start) / NS
    paced = (stats["last"] - t0) / NS if stats["last"] else 0.0
    result |= {
        "status": "failed" if failure else "completed",
        "failure": failure or None,
        "messages": {
            "planned": len(entries),
            "released": stats["released"],
            "delivered": stats["delivered"],
        },
        "timing": {
            "wall_start_ns": wall_start,
            "wall_end_ns": wall_end,
            "wall_s": round(wall, 3),
            "source_span_s": round(span, 3),
            "paced_s": round(paced, 3),
            "achieved_rate": round(span / paced, 4) if paced > 0 and not failure else None,
            "max_lateness_s": round(stats["max_lateness_s"], 6),
            "max_queue_depth_seen": stats["max_queue"],
        },
        "sink_summary": sink_summary,
    }
    _write(out, result)
    return result


def _write(out: Path, result: dict) -> None:
    arc.write_json(out / "replay-attempt.json", result)
    (out / "replay-attempt.md").write_text(report.replay_markdown(result))
