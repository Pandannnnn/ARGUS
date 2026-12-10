"""#94 render probe: subscribe to the probe world's two cameras (so they render) and its stats; report stalls.

Usage: python3 render_probe_sub.py SECONDS OUT.json   (system python with gz.transport13)
"""

import json
import sys
import threading
import time

from gz.msgs10.image_pb2 import Image
from gz.msgs10.world_stats_pb2 import WorldStatistics
from gz.transport13 import Node

seconds, out = float(sys.argv[1]), sys.argv[2]
lock = threading.Lock()
stats: list[tuple[float, float, float]] = []  # (wall monotonic, sim s, gz real s)
frames: dict[str, list[float]] = {"left": [], "right": []}


def on_stats(msg: WorldStatistics) -> None:
    with lock:
        stats.append(
            (
                time.monotonic(),
                msg.sim_time.sec + msg.sim_time.nsec / 1e9,
                msg.real_time.sec + msg.real_time.nsec / 1e9,
            )
        )


def camera(side):
    def on_image(msg: Image) -> None:
        with lock:
            frames[side].append(time.monotonic())

    return on_image


node = Node()
node.subscribe(WorldStatistics, "/world/argus_flood/stats", on_stats)
for side in frames:
    node.subscribe(Image, f"/probe/{side}", camera(side))
time.sleep(seconds)
with lock:
    s, f = list(stats), {k: list(v) for k, v in frames.items()}
windows = []
j = 0
for i in range(len(s)):
    while j < len(s) and s[j][0] - s[i][0] < 1.0:
        j += 1
    if j < len(s):
        windows.append((s[j][1] - s[i][1]) / (s[j][0] - s[i][0]))
gaps = [b[0] - a[0] for a, b in zip(s, s[1:], strict=False)]
sim_stall = max(
    (b[0] - a[0] for a, b in zip(s, s[1:], strict=False) if b[1] - a[1] < 1e-3), default=0.0
)
report = {
    "stats_messages": len(s),
    "sim_over_wall_1s": {
        "min": round(min(windows), 3) if windows else None,
        "below_0_8_fraction": round(sum(w < 0.8 for w in windows) / len(windows), 4)
        if windows
        else None,
        "mean": round(sum(windows) / len(windows), 3) if windows else None,
    },
    "longest_stats_gap_s": round(max(gaps), 3) if gaps else None,
    "longest_sim_frozen_s": round(sim_stall, 3),
    "frames": {
        k: {
            "n": len(v),
            "max_gap_s": round(max((b - a for a, b in zip(v, v[1:], strict=False)), default=0), 3),
            "gaps_over_0_5s": sum(b - a > 0.5 for a, b in zip(v, v[1:], strict=False)),
        }
        for k, v in f.items()
    },
}
json.dump(report, open(out, "w"), indent=1)
print(json.dumps(report))
