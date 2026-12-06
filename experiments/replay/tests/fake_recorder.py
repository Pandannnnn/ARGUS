"""Stands in for `ros2 bag record -s mcap -o <bag> <topics...>` in the controlled record tests.

Generates the rig's messages live (receive time = the wall clock, simulation time advancing at the
real-time factor), optionally with a world pause, and writes the MCAP bag and metadata.yaml when
stopped with SIGINT/SIGTERM, like rosbag2. --ignore-sigint makes it outlive the first signal.
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from argus_replay.mcap import McapWriter  # noqa: E402
from synth import TYPES, messages_at  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--pause-at", type=float)
    p.add_argument("--pause-for", type=float, default=0.0)
    p.add_argument("--ignore-sigint", action="store_true")
    p.add_argument("--zstd", action="store_true", help="zstd chunks, as the zstd_fast preset")
    p.add_argument("bag", type=Path)
    p.add_argument("topics", nargs="+")
    args = p.parse_args()
    stop = {"now": False}

    def on_signal(sig, _frame) -> None:
        if sig == signal.SIGINT and args.ignore_sigint:
            return
        stop["now"] = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    args.bag.mkdir(parents=True)
    rows = []
    step = 4 * 10**6
    sim = 30 * 10**9
    target = float(sim)
    start = time.monotonic()
    last = start
    want = set(args.topics)
    while not stop["now"]:
        time.sleep(0.002)
        now = time.monotonic()
        elapsed = now - start
        paused = (
            args.pause_at is not None and args.pause_at <= elapsed < args.pause_at + args.pause_for
        )
        if paused:
            last = now
            continue
        target += (now - last) * 1e9
        last = now
        while sim + step <= target:
            sim += step
            for topic, data in messages_at(sim, step, topics=want):
                rows.append((topic, time.time_ns(), data))
    with McapWriter(args.bag / "bag_0.mcap", compression="zstd" if args.zstd else "") as w:
        channels = {}
        for topic, recv, data in rows:
            if topic not in channels:
                channels[topic] = w.channel(topic, TYPES[topic])
            w.message(channels[topic], recv, data, publish_time=recv - 100_000)
    (args.bag / "metadata.yaml").write_text("rosbag2_bagfile_information:\n  version: 9\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
