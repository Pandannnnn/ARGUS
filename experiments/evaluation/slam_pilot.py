#!/usr/bin/env python3
"""Common resource sampling for the RQ1 pilot replays (M2-EVL01, #100). Standard library only.

    python3 experiments/evaluation/slam_pilot.py sample --root-pid PID --out RUN/pilot-resources.jsonl

One method for every estimator, so their CPU/RAM/GPU numbers compare: once per period it reads
``/proc`` for every descendant of ``--root-pid`` (the run script under the heavy-job lock) and
samples the GPU with ``nvidia-smi``. Each process gets a role:

- ``replay``: the #89 replay publisher (``raw_replay.py``), the input side, reported separately;
- ``harness``: shells, ``sleep``, ``flock``, ``nvidia-smi`` and the samplers themselves;
- ``estimator``: everything else: the estimator's own nodes and its ARGUS adapter.

CPU is the share of one core over the period (from utime + stime), RSS from ``statm``; machine
memory and swap from ``/proc/meminfo``; the GPU's utilization and used memory are machine-wide
(WSL exposes no per-process GPU accounting). It stops when the root process exits.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HARNESS = {"bash", "sh", "sleep", "flock", "nvidia-smi", "timeout", "tee", "cat", "grep"}
METHOD = (
    "slam_pilot.py sample v1: /proc of every descendant of the run script, period {period} s; "
    "CPU % of one core from utime+stime, RSS from statm; /proc/meminfo; nvidia-smi machine-wide "
    "GPU utilization and used memory"
)


def _children() -> dict[int, list[int]]:
    kids: dict[int, list[int]] = {}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            ppid = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        kids.setdefault(ppid, []).append(int(d.name))
    return kids


def descendants(root: int) -> list[int]:
    kids, out, todo = _children(), [], [root]
    while todo:
        p = todo.pop()
        out.append(p)
        todo += kids.get(p, [])
    return out


def describe(pid: int) -> tuple[str, str] | None:
    """(name, role) of a process from its command line."""

    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return None
    args = [a.decode("utf-8", "replace") for a in argv if a]
    if not args:
        return None
    exe = os.path.basename(args[0])
    script = next((os.path.basename(a) for a in args[1:] if not a.startswith("-")), "")
    name = script if exe.startswith("python") and script else exe
    if "raw_replay.py" in args[1:2] or name == "raw_replay.py":
        return name, "replay"
    if exe in HARNESS or name in ("slam_pilot.py",) or "sample-resources" in args:
        return name, "harness"
    return name, "estimator"


def gpu(smi: str | None) -> dict | None:
    if not smi:
        return None
    try:
        out = (
            subprocess.run(
                [
                    smi,
                    "--query-gpu=utilization.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=5,
            )
            .stdout.strip()
            .splitlines()
        )
        util, used, total = (float(x) for x in out[0].split(","))
        return {"utilization_pct": util, "memory_used_mb": used, "memory_total_mb": total}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def sample(root: int, out: Path, period: float) -> int:
    tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    smi = shutil.which("nvidia-smi") or (
        "/usr/lib/wsl/lib/nvidia-smi" if Path("/usr/lib/wsl/lib/nvidia-smi").exists() else None
    )
    last: dict[int, tuple[float, float]] = {}
    me = os.getpid()
    with out.open("a") as f:
        f.write(
            json.dumps(
                {
                    "method": METHOD.format(period=period),
                    "root_pid": root,
                    "gpu_note": "machine-wide (nvidia-smi); none of the compared estimators "
                    "uses the GPU"
                    if smi
                    else "no nvidia-smi: GPU not sampled",
                }
            )
            + "\n"
        )
        while Path(f"/proc/{root}").exists():
            now = time.monotonic()
            procs = {}
            for pid in descendants(root):
                if pid == me:
                    continue
                d = describe(pid)
                if d is None:
                    continue
                try:
                    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                    rss = int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * page / 1e6
                except (OSError, IndexError, ValueError):
                    continue
                cpu = (int(stat[11]) + int(stat[12])) / tick
                prev = last.get(pid)
                last[pid] = (now, cpu)
                pct = 100 * (cpu - prev[1]) / (now - prev[0]) if prev and now > prev[0] else None
                procs[pid] = {"name": d[0], "role": d[1], "cpu_pct": pct, "rss_mb": round(rss, 1)}
            mem = dict(
                line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
            )
            kb = {
                k: int(mem[k].split()[0])
                for k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")
            }
            f.write(
                json.dumps({"wall": time.time(), "procs": procs, "meminfo_kb": kb, "gpu": gpu(smi)})
                + "\n"
            )
            f.flush()
            time.sleep(max(0.0, period - (time.monotonic() - now)))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="slam_pilot.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="sample the run's process tree until it exits")
    s.add_argument("--root-pid", type=int, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--period-s", type=float, default=1.0)
    args = p.parse_args(argv)
    return sample(args.root_pid, args.out, args.period_s)


if __name__ == "__main__":
    sys.exit(main())
