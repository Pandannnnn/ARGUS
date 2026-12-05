"""Controlled consumers for replay attempts and the identity comparison across attempts.

- ``HashingConsumer``: in process, no ROS. Recomputes each payload's SHA-256 and source stamp
  itself, so the comparison does not trust the replayer.
- ``RosSink``: publishes the recorded bytes on the allowlisted replay topics, in a dedicated ROS
  domain (default 89, never the live stack's 0 unless explicitly allowed).
- ``RosBagConsumer``: ``RosSink`` plus a C++ ``ros2 bag record`` subscriber in the same domain as
  the controlled consumer, read back after the attempt. (A Python subscriber cannot keep up with
  two raw 640x480 streams, #86.)

``compare`` matches what a consumer received with the archive's capture index by content
(stream, source stamp, payload hash), so identities are proven, not assumed.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from pathlib import Path

from . import archive as arc
from . import cdr
from .mcap import McapError, McapReader
from .replay import Delivery

NS = 1_000_000_000


class HashingConsumer:
    name = "inprocess"

    def __init__(self, out: Path, delay_s: float = 0.0) -> None:
        self.out = out
        self.delay_s = delay_s
        self.kinds: dict[str, str] = {}
        self.f = None
        self.count = 0
        self.t0 = 0

    def open(self, streams: list[dict]) -> None:
        self.kinds = {s["stream"]: s["stamp"] for s in streams}
        self.f = (self.out / "consumer-received.jsonl").open("w")
        self.t0 = time.monotonic_ns()

    def deliver(self, d: Delivery) -> None:
        record = {
            "stream": d.stream,
            "key": d.key,
            "stamp_ns": cdr.stamp_ns(d.data, self.kinds[d.stream]),
            "sha256": hashlib.sha256(d.data).hexdigest(),
            "recv_s": round((time.monotonic_ns() - self.t0) / NS, 6),
        }
        self.f.write(json.dumps(record, separators=(",", ":")) + "\n")
        self.count += 1
        if self.delay_s:
            time.sleep(self.delay_s)

    def close(self) -> dict:
        if self.f:
            self.f.close()
        return {"consumer": self.name, "received": self.count, "delay_s": self.delay_s}


def _ros_domain(domain_id: int, allow_domain_0: bool) -> int:
    if domain_id == 0 and not allow_domain_0:
        raise ValueError(
            "ROS domain 0 is the live stack's domain; replay into it only with --allow-domain-0"
        )
    return domain_id


class RosSink:
    name = "ros"

    def __init__(
        self,
        domain_id: int = 89,
        allow_domain_0: bool = False,
        wait_for_subscribers_s: float = 0.0,
        depth: int = 100,
    ) -> None:
        self.domain_id = _ros_domain(domain_id, allow_domain_0)
        self.wait_s = wait_for_subscribers_s
        self.depth = depth
        self.publishers: dict = {}
        self.published = 0
        self.subscribers: dict[str, int] = {}

    def open(self, streams: list[dict]) -> None:
        import rclpy
        from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
        from rosidl_runtime_py.utilities import get_message

        self.context = rclpy.Context()
        rclpy.init(context=self.context, domain_id=self.domain_id)
        self.node = rclpy.create_node("argus_raw_replay", context=self.context)
        qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=self.depth,
            reliability=ReliabilityPolicy.RELIABLE,
        )
        for s in streams:
            self.publishers[s["replay_topic"]] = self.node.create_publisher(
                get_message(s["type"]), s["replay_topic"], qos
            )
        deadline = time.monotonic() + self.wait_s
        while self.wait_s and time.monotonic() < deadline:
            counts = {t: p.get_subscription_count() for t, p in self.publishers.items()}
            if all(counts.values()):
                break
            time.sleep(0.1)
        self.subscribers = {t: p.get_subscription_count() for t, p in self.publishers.items()}

    def deliver(self, d: Delivery) -> None:
        self.publishers[d.topic].publish(d.data)  # the recorded serialized bytes, unchanged
        self.published += 1

    def close(self) -> dict:
        import rclpy

        self.node.destroy_node()
        rclpy.shutdown(context=self.context)
        return {
            "sink": self.name,
            "ros_domain_id": self.domain_id,
            "published": self.published,
            "subscribers_at_start": self.subscribers,
        }


class RosBagConsumer(RosSink):
    """RosSink with a C++ ros2 bag recorder in the same domain as the controlled consumer."""

    name = "ros+bag-consumer"

    def __init__(
        self, out: Path, quiet_s: float = 3.0, max_drain_s: float = 60.0, **kwargs
    ) -> None:
        kwargs.setdefault("wait_for_subscribers_s", 20.0)
        super().__init__(**kwargs)
        self.out = out
        self.quiet_s, self.max_drain_s = quiet_s, max_drain_s
        self.recorder = None
        self.streams: list[dict] = []

    def open(self, streams: list[dict]) -> None:
        from .record import Process

        self.streams = streams
        env_domain = os.environ.get("ROS_DOMAIN_ID")
        os.environ["ROS_DOMAIN_ID"] = str(self.domain_id)
        try:
            self.recorder = Process(
                [
                    "ros2",
                    "bag",
                    "record",
                    "-s",
                    "mcap",
                    # Raw stereo uncompressed (~37 MB/s) stalls the reference machine's disk; the
                    # consumer fell ~2.7 s behind and was stopped before it caught up (2026-12-06).
                    "--storage-preset-profile",
                    "zstd_fast",
                    "-o",
                    str(self.out / "consumer-bag"),
                    *[s["replay_topic"] for s in streams],
                ],
                self.out / "consumer-bag.log",
            )
        finally:
            if env_domain is None:
                os.environ.pop("ROS_DOMAIN_ID", None)
            else:
                os.environ["ROS_DOMAIN_ID"] = env_domain
        super().open(streams)

    def _drain(self) -> dict:
        """Wait until the consumer's bag stops growing (it may lag the publisher), bounded."""

        bag = self.out / "consumer-bag"
        start = time.monotonic()
        last_size, last_change = -1, start
        while time.monotonic() - start < self.max_drain_s:
            size = (
                sum(f.stat().st_size for f in bag.glob("*") if f.is_file()) if bag.exists() else 0
            )
            now = time.monotonic()
            if size != last_size:
                last_size, last_change = size, now
            elif now - last_change >= self.quiet_s:
                break
            time.sleep(0.25)
        return {"drain_s": round(time.monotonic() - start, 3), "bag_bytes_at_stop": last_size}

    def close(self) -> dict:
        drain = self._drain()
        summary = super().close()
        stop = self.recorder.stop() if self.recorder else None
        received = read_consumer_bag(self.out / "consumer-bag", self.streams)
        with (self.out / "consumer-received.jsonl").open("w") as f:
            for r in received:
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
        return summary | {
            "consumer": self.name,
            "received": len(received),
            "recorder": stop,
            "drain": drain,
        }


def read_consumer_bag(bag: Path, streams: list[dict]) -> list[dict]:
    by_topic = {s["replay_topic"]: s for s in streams}
    out = []
    first = None
    for path in sorted(bag.glob("*.mcap")):
        try:
            for msg in McapReader(path).messages():
                s = by_topic.get(msg.channel.topic)
                if s is None:
                    continue
                first = msg.log_time if first is None else first
                out.append(
                    {
                        "stream": s["stream"],
                        "stamp_ns": cdr.stamp_ns(msg.data, s["stamp"]),
                        "sha256": hashlib.sha256(msg.data).hexdigest(),
                        "recv_s": round((msg.log_time - first) / NS, 6),
                    }
                )
        except McapError as error:
            out.append({"error": f"consumer bag unreadable: {error}"})
    return out


def read_received(attempt_dir: Path) -> list[dict]:
    path = attempt_dir / "consumer-received.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def compare(index: list[arc.IndexEntry], received: list[dict]) -> dict:
    """What the consumer received versus the archive, matched by content."""

    by_content: dict[tuple, list[str]] = {}
    expected: dict[str, str] = {}
    for e in index:
        by_content.setdefault((e.stream, e.stamp_ns, e.sha256), []).append(e.key)
        expected[e.key] = e.stream
    used: Counter = Counter()
    delivered: Counter = Counter()
    unexpected = []
    key_mismatch = []
    for r in received:
        content = (r.get("stream"), r.get("stamp_ns"), r.get("sha256"))
        keys = by_content.get(content)
        if "error" in r or not keys:
            unexpected.append(r)
            continue
        if "key" in r:  # an in-process consumer also sees the replayer's capture key
            if r["key"] not in keys:
                key_mismatch.append(r["key"])
                continue
            key = r["key"]
        else:
            key = keys[min(used[content], len(keys) - 1)]
        used[content] += 1
        delivered[key] += 1
    missing = [k for k in expected if k not in delivered]
    duplicates = [k for k, n in delivered.items() if n > 1]
    passed = bool(index) and not (missing or unexpected or duplicates or key_mismatch)
    return {
        "passed": passed,
        "expected": len(expected),
        "received": len(received),
        "matched_unique": len(delivered),
        "missing": len(missing),
        "missing_first": missing[:10],
        "missing_by_stream": dict(Counter(expected[k] for k in missing)),
        "unexpected": len(unexpected),
        "unexpected_first": unexpected[:5],
        "duplicates": len(duplicates),
        "key_mismatch": len(key_mismatch),
    }


def identity_digest(index: list[arc.IndexEntry], received: list[dict]) -> str:
    """One hash over the delivered (capture key, stream, stamp, payload hash) set."""

    comparison = {(e.stream, e.stamp_ns, e.sha256): e.key for e in index}
    rows = sorted(
        (
            comparison.get((r["stream"], r["stamp_ns"], r["sha256"]), "?"),
            r["stream"],
            r["stamp_ns"],
            r["sha256"],
        )
        for r in received
        if "error" not in r
    )
    h = hashlib.sha256()
    for row in rows:
        h.update(("|".join(map(str, row)) + "\n").encode())
    return "sha256:" + h.hexdigest()


def compare_attempts(archive: Path, attempt_dirs: list[Path]) -> dict:
    """Identical identities, payload hashes and source stamps across replay attempts."""

    index = arc.read_index(archive)
    attempts = []
    for d in attempt_dirs:
        result = json.loads((d / "replay-attempt.json").read_text())
        received = read_received(d)
        attempts.append(
            {
                "attempt_id": result.get("attempt_id"),
                "dir": str(d),
                "status": result.get("status"),
                "sink": result.get("sink"),
                "pacing": result.get("pacing"),
                "recording_id": result.get("recording_id"),
                "versus_archive": compare(index, received),
                "identity_digest": identity_digest(index, received),
                "timing": result.get("timing"),
                "failure": result.get("failure"),
            }
        )
    digests = {a["identity_digest"] for a in attempts}
    manifest = arc.load_manifest(archive)
    passed = (
        len(attempts) >= 2
        and len(digests) == 1
        and all(a["versus_archive"]["passed"] and a["status"] == "completed" for a in attempts)
        and all(a["recording_id"] == manifest["recording_id"] for a in attempts)
        and all((a["pacing"] or {}).get("mode") == "baseline_1x" for a in attempts)
    )
    return {
        "schema": "argus-raw-replay-comparison/v1",
        "archive": str(archive),
        "recording_id": manifest["recording_id"],
        "passed": passed,
        "identical_identities_hashes_and_stamps": len(digests) == 1,
        "attempts": attempts,
        "note": "delivery timing differs between attempts by nature and is reported, not compared",
    }
