#!/usr/bin/env python3
"""M2-VLM02 (#94) diagnosis: what does the annotation worker take from the rest of the machine?

    experiments/evaluation/vlm02_stall/contention_probe.py --seconds 60 --out DIR

Offline (no simulator), run beside an ``argus-vlm annotate`` replay or alone as a baseline.
Three probes, each in its own process, stand in for the live stack's needs:

- ``timer``: wakes every 5 ms (like PX4's and the executor's control loops) and records how
  late each wake-up is: CPU scheduling starvation;
- ``compute``: a fixed small NumPy workload in a loop (like Gazebo's physics step); the work
  done per 100 ms window, as a fraction of its median: CPU throughput starvation;
- ``gpu``: a small CUDA matmul and synchronize every 20 ms (like Gazebo's camera rendering, a
  second GPU client); how long each takes: GPU time-slicing contention.

Writes ``probe.json`` with p50, p99 and max per probe and the count of wake-ups later than
50 ms and GPU calls longer than 50 ms. It is a diagnostic, not a gate.
"""

import argparse
import json
import multiprocessing as mp
import statistics
import time
from pathlib import Path


def _stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, round(p * (len(ordered) - 1)))]

    return {
        "n": len(ordered),
        "p50": round(pct(0.5), 3),
        "p99": round(pct(0.99), 3),
        "max": round(ordered[-1], 3),
        "mean": round(statistics.fmean(ordered), 3),
    }


def timer(seconds: float, queue) -> None:
    late = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        start = time.perf_counter()
        time.sleep(0.005)
        late.append((time.perf_counter() - start - 0.005) * 1e3)
    queue.put(("timer_late_ms", _stats(late) | {"over_50ms": sum(v > 50 for v in late)}))


def compute(seconds: float, queue) -> None:
    import numpy as np

    a = np.random.default_rng(0).random((64, 64))
    windows = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        stop, done = time.monotonic() + 0.1, 0
        while time.monotonic() < stop:
            a = (a @ a) / 64.0
            done += 1
        windows.append(done)
    median = statistics.median(windows) or 1
    ratios = [w / median for w in windows]
    queue.put(
        (
            "compute_window_ratio",
            {
                "n": len(ratios),
                "min": round(min(ratios), 3),
                "p1": round(sorted(ratios)[max(0, len(ratios) // 100 - 1)], 3),
                "below_half": sum(r < 0.5 for r in ratios),
                "median_ops_per_100ms": median,
            },
        )
    )


def gpu(seconds: float, queue) -> None:
    import torch

    x = torch.randn(512, 512, device="cuda")
    torch.cuda.synchronize()
    calls = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        start = time.perf_counter()
        y = x @ x
        torch.cuda.synchronize()
        calls.append((time.perf_counter() - start) * 1e3)
        del y
        time.sleep(max(0.0, 0.02 - (time.perf_counter() - start)))
    queue.put(("gpu_call_ms", _stats(calls) | {"over_50ms": sum(v > 50 for v in calls)}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seconds", type=float, default=90.0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    procs = [ctx.Process(target=f, args=(args.seconds, queue)) for f in (timer, compute, gpu)]
    for p in procs:
        p.start()
    results = dict(queue.get() for _ in procs)
    for p in procs:
        p.join()
    report = {"label": args.label, "seconds": args.seconds, **results}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "probe.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
