#!/usr/bin/env python3
"""M2-RES01 (#85) resource sampler for SITL runs. Standard library only.

    python3 simulation/scripts/resource_sampler.py --run <run dir> [--world NAME]
        [--px4-rootfs DIR --px4-bin DIR] [--interval 1.0]
    python3 simulation/scripts/resource_sampler.py --summarize <run dir>

Sampling appends one JSON line per interval to <run>/resources.jsonl until SIGTERM or SIGINT:
- per component (PX4, Gazebo server and GUI, XRCE agent, bridges, executor, backend,
  OpenClaw, dashboard, browser): CPU (100 % = one core), resident memory, process count;
- the whole system: CPU as the sum over every process (exact scheduler time; WSL2 has no
  /proc/schedstat and the tick-sampled /proc/stat undercounts PX4's lockstep load, so that figure
  is kept only as `cpu_busy_ticks_pct`), memory available, swap used, visible processors;
- the NVIDIA GPU (nvidia-smi): load and memory;
- Gazebo's real-time factor from /world/<world>/stats;
- PX4 health: the age of the newest battery_status (every 5 s). A stale battery_status is
  how the post-landing stall of #73 shows, so the sampler records it as `battery_stale`.

--summarize writes <run>/resources-summary.json and prints a Markdown table.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

COMPONENTS: list[tuple[str, re.Pattern]] = [
    (name, re.compile(pattern))
    for name, pattern in [
        ("vlm-worker", r"argus-vlm|argus_vlm"),
        ("person-detector", r"argus-detect|argus_detection"),
        ("stereo-depth", r"argus-depth|argus_depth"),
        ("gz-gui", r"(^|/)gz sim .*(-g\b|--gui)"),
        ("gz-server", r"(^|/)gz sim "),
        ("px4", r"(^|/)px4 (-d|-w|-s|-i)|/bin/px4$|/bin/px4 "),
        ("xrce-agent", r"MicroXRCEAgent"),
        ("stereo-bridge", r"parameter_bridge.*gz_bridge_stereo"),
        ("clock-bridge", r"parameter_bridge"),
        ("bag-recorder", r"ros2 bag record|rosbag2"),
        ("executor", r"argus_executor/(lib/argus_executor/)?executor"),
        ("backend", r"uvicorn argus_backend"),
        ("openclaw", r"openclaw"),
        ("dashboard", r"(^|/)vite\b|node .*vite"),
        ("browser", r"chrom(e|ium)|headless_shell"),
        ("sampler", r"resource_sampler\.py"),
        ("scenario", r"executor_scenario\.py|simulation-console\.py|sitl_executor\.sh"),
        ("ros2-cli", r"ros2 (daemon|topic|bag info)|_ros2_daemon"),
    ]
]
STALE_AFTER_S = 5.0
"""PX4 reports a battery unhealthy after 5 s without battery_status."""


def classify(cmdline: str) -> str | None:
    for name, pattern in COMPONENTS:
        if pattern.search(cmdline):
            return name
    return None


def read_proc(pid: str) -> tuple[str, int, int, int] | None:
    """(cmdline, cpu ticks, start time, rss bytes) or None if the process is gone."""

    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode().strip()
        stat = Path(f"/proc/{pid}/stat").read_text()
        rss_pages = int(Path(f"/proc/{pid}/statm").read_text().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    fields = stat[stat.rindex(")") + 2 :].split()  # after "pid (comm) "
    ticks = int(fields[11]) + int(fields[12])  # utime + stime
    return cmdline, ticks, int(fields[19]), rss_pages * os.sysconf("SC_PAGE_SIZE")


def system_cpu() -> tuple[int, int]:
    """(busy, total) jiffies from the first line of /proc/stat."""

    values = [int(v) for v in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:]]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return sum(values) - idle, sum(values)


def meminfo() -> dict[str, int]:
    out = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        out[key] = int(rest.split()[0]) // 1024  # kB → MiB
    return out


def parse_nvidia(text: str) -> dict | None:
    line = text.strip().splitlines()[0] if text.strip() else ""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) != 4:
        return None
    try:
        return {
            "name": parts[0],
            "util_pct": float(parts[1]),
            "mem_used_mb": float(parts[2]),
            "mem_total_mb": float(parts[3]),
        }
    except ValueError:
        return None


def gpu() -> dict | None:
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_nvidia(out)


AGE = re.compile(r"timestamp:\s*\d+\s*\(([\d.]+) seconds ago\)")


def parse_listener_age(text: str) -> float | None:
    match = AGE.search(text)
    return float(match.group(1)) if match else None


def battery_age(rootfs: Path, bindir: Path) -> float | None:
    try:
        out = subprocess.run(
            [str(bindir / "px4-listener"), "battery_status"],
            cwd=rootfs,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_listener_age(out)


RTF = re.compile(r"real_time_factor:\s*([\d.eE+-]+)")


class RealTimeFactor(threading.Thread):
    """Follows `gz topic -e -t /world/<world>/stats` and keeps the latest real-time factor."""

    def __init__(self, world: str | None) -> None:
        super().__init__(daemon=True)
        self.world = world
        self.value: float | None = None
        self.process: subprocess.Popen | None = None

    def find_world(self) -> str | None:
        try:
            topics = subprocess.run(
                ["gz", "topic", "-l"], capture_output=True, text=True, timeout=15
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        match = re.search(r"^/world/([^/]+)/stats$", topics, re.M)
        return match.group(1) if match else None

    def run(self) -> None:
        while self.world is None:
            self.world = self.find_world()
            if self.world is None:
                time.sleep(2)
        self.process = subprocess.Popen(
            ["gz", "topic", "-e", "-t", f"/world/{self.world}/stats"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        assert self.process.stdout is not None
        for line in self.process.stdout:
            match = RTF.search(line)
            if match:
                self.value = float(match.group(1))

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()


class Poller(threading.Thread):
    """Runs a slow query (nvidia-smi takes ~1.5 s on WSL2) off the 1 Hz sampling loop."""

    def __init__(self, query, every_s: float) -> None:
        super().__init__(daemon=True)
        self.query, self.every_s = query, every_s
        self.value = None
        self.halt = threading.Event()

    def run(self) -> None:
        while not self.halt.is_set():
            self.value = self.query()
            self.halt.wait(self.every_s)


def battery_record(rootfs: Path, bindir: Path) -> dict:
    age = battery_age(rootfs, bindir)
    return {"battery_age_s": age, "battery_stale": age is not None and age > STALE_AFTER_S}


def sample_loop(args: argparse.Namespace) -> None:
    out = args.run / "resources.jsonl"
    rtf = RealTimeFactor(args.world)
    rtf.start()
    gpu_poller = Poller(gpu, 2.0)
    gpu_poller.start()
    battery_poller = None
    if args.px4_rootfs and args.px4_bin:
        battery_poller = Poller(lambda: battery_record(args.px4_rootfs, args.px4_bin), 5.0)
        battery_poller.start()
    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    ticks_per_s = os.sysconf("SC_CLK_TCK")
    previous: dict[tuple[str, int], int] = {}
    busy0, total0 = system_cpu()
    last = time.monotonic()
    deadline = last
    with out.open("a", encoding="utf-8") as handle:
        while True:
            deadline += args.interval
            if stopping.wait(max(0.0, deadline - time.monotonic())):
                break
            now = time.monotonic()
            dt = now - last
            last = now
            components: dict[str, dict] = {}
            seen: dict[tuple[str, int], int] = {}
            all_cpu = 0.0
            for pid in filter(str.isdigit, os.listdir("/proc")):
                info = read_proc(pid)
                if info is None:
                    continue
                cmdline, ticks, start, rss = info
                key = (pid, start)
                seen[key] = ticks
                cpu = (ticks - previous[key]) / ticks_per_s / dt * 100 if key in previous else 0.0
                all_cpu += cpu
                # Everything else (other programs, kernel threads) is kept as "other", so the
                # components add up to the system figure.
                name = classify(cmdline) or "other"
                entry = components.setdefault(name, {"cpu_pct": 0.0, "rss_mb": 0.0, "procs": 0})
                entry["cpu_pct"] += cpu
                entry["rss_mb"] += rss / 2**20
                entry["procs"] += 1
            previous = seen
            busy, total = system_cpu()
            cpus = os.cpu_count() or 1
            system_pct = (busy - busy0) / max(total - total0, 1) * 100
            busy0, total0 = busy, total
            mem = meminfo()
            row = {
                "wall": time.time(),
                "components": {
                    k: {kk: round(vv, 1) for kk, vv in v.items()} for k, v in components.items()
                },
                "system": {
                    "cpus": cpus,
                    "cpu_all_processes_pct": round(all_cpu, 1),
                    "cpu_busy_pct": round(all_cpu / cpus, 1),
                    "cpu_busy_ticks_pct": round(system_pct, 1),
                    "mem_total_mb": mem.get("MemTotal"),
                    "mem_available_mb": mem.get("MemAvailable"),
                    "swap_used_mb": mem.get("SwapTotal", 0) - mem.get("SwapFree", 0),
                },
                "gpu": gpu_poller.value,
                "sim": {"world": rtf.world, "real_time_factor": rtf.value},
                "px4": battery_poller.value if battery_poller else None,
            }
            handle.write(json.dumps(row) + "\n")
            handle.flush()
    rtf.stop()
    gpu_poller.halt.set()
    if battery_poller:
        battery_poller.halt.set()


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * (len(ordered) - 1) + 0.5))]


def stats(values: list[float]) -> dict:
    if not values:
        return {"mean": None, "p95": None, "max": None}
    return {
        "mean": round(float(sum(values)) / len(values), 1),
        "p95": round(float(percentile(values, 0.95) or 0), 1),
        "max": round(float(max(values)), 1),
    }


def read_rows(source: Path) -> tuple[list[dict], int]:
    """The samples, skipping lines that are not complete JSON objects (for example the last line
    of a sampler killed mid-write), so a run still gets its summary."""

    rows, skipped = [], 0
    for line in source.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if isinstance(row, dict) and "system" in row and "wall" in row:
            rows.append(row)
        else:
            skipped += 1
    return rows, skipped


def summarize(rows: list[dict]) -> dict:
    names = sorted({name for row in rows for name in row.get("components", {})})
    components = {}
    for name in names:
        cpu = [row["components"][name]["cpu_pct"] for row in rows if name in row["components"]]
        rss = [row["components"][name]["rss_mb"] for row in rows if name in row["components"]]
        components[name] = {"cpu_pct": stats(cpu), "rss_mb_max": round(max(rss), 1)}
    gpus = [row["gpu"] for row in rows if row.get("gpu")]
    rtf = [
        row["sim"]["real_time_factor"]
        for row in rows
        if row.get("sim") and row["sim"].get("real_time_factor") is not None
    ]
    stale = [row for row in rows if (row.get("px4") or {}).get("battery_stale")]
    return {
        "samples": len(rows),
        "duration_s": round(rows[-1]["wall"] - rows[0]["wall"], 1) if rows else 0,
        "cpus": rows[-1]["system"]["cpus"] if rows else None,
        "components": components,
        "system": {
            "cpu_busy_pct": stats([row["system"]["cpu_busy_pct"] for row in rows]),
            "mem_available_mb_min": min(
                (row["system"]["mem_available_mb"] for row in rows), default=None
            ),
            "swap_used_mb_max": max((row["system"]["swap_used_mb"] for row in rows), default=None),
        },
        "gpu": {
            "name": gpus[-1]["name"] if gpus else None,
            "util_pct": stats([g["util_pct"] for g in gpus]),
            "mem_used_mb_max": max((g["mem_used_mb"] for g in gpus), default=None),
            "mem_total_mb": gpus[-1]["mem_total_mb"] if gpus else None,
        },
        "real_time_factor": {
            "mean": round(sum(rtf) / len(rtf), 3) if rtf else None,
            "p5": round(percentile(rtf, 0.05) or 0, 3) if rtf else None,
            "min": round(min(rtf), 3) if rtf else None,
        },
        "px4_battery_stale": {
            "samples": len(stale),
            "first_wall": stale[0]["wall"] if stale else None,
        },
    }


def markdown(summary: dict) -> str:
    lines = [
        f"{summary['samples']} samples over {summary['duration_s']} s on {summary['cpus']} CPUs",
        "",
        "| Component | CPU mean % | CPU p95 % | CPU max % | RSS max MiB |",
        "|---|---|---|---|---|",
    ]
    for name, c in summary["components"].items():
        cpu = c["cpu_pct"]
        lines.append(
            f"| {name} | {cpu['mean']} | {cpu['p95']} | {cpu['max']} | {c['rss_mb_max']} |"
        )
    s, g, r = summary["system"], summary["gpu"], summary["real_time_factor"]
    lines += [
        "",
        f"- System CPU (all processes, % of capacity): mean {s['cpu_busy_pct']['mean']} %,"
        f" p95 {s['cpu_busy_pct']['p95']} %;"
        f" minimum memory available {s['mem_available_mb_min']} MiB;"
        f" maximum swap used {s['swap_used_mb_max']} MiB.",
        f"- GPU {g['name']}: load mean {g['util_pct']['mean']} %, max {g['util_pct']['max']} %;"
        f" memory max {g['mem_used_mb_max']} of {g['mem_total_mb']} MiB.",
        f"- Gazebo real-time factor: mean {r['mean']}, p5 {r['p5']}, min {r['min']}.",
        f"- PX4 battery_status stale (> {STALE_AFTER_S:g} s): "
        f"{summary['px4_battery_stale']['samples']} samples.",
    ]
    if summary.get("skipped_lines"):
        lines.append(
            f"- Skipped {summary['skipped_lines']} incomplete line(s) in resources.jsonl"
            " (for example a sampler stopped mid-write)."
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path)
    parser.add_argument("--summarize", type=Path, metavar="RUN")
    parser.add_argument("--world")
    parser.add_argument("--px4-rootfs", type=Path)
    parser.add_argument("--px4-bin", type=Path)
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args()
    if args.summarize:
        rows, skipped = read_rows(args.summarize / "resources.jsonl")
        summary = summarize(rows)
        summary["skipped_lines"] = skipped
        (args.summarize / "resources-summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        print(markdown(summary), end="")
        return 0
    if not args.run:
        parser.error("--run or --summarize is required")
    sample_loop(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
