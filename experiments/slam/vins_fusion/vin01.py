"""M2-VIN01 (#99) tools: VINS config, wrapper hash, resource sampling and run analysis.

    python3 experiments/slam/vins_fusion/vin01.py config --calibration C --out DIR --native DIR
    python3 experiments/slam/vins_fusion/vin01.py wrapper-hash
    python3 experiments/slam/vins_fusion/vin01.py sample-resources --pids 1,2 --out F
    uv run --frozen python experiments/slam/vins_fusion/vin01.py analyze RUN --archive A \
        [--ulog U]

``config``, ``wrapper-hash`` and ``sample-resources`` need only the standard library (system
Python beside ROS). ``analyze`` validates every record against ``argus_contracts`` and so runs
under ``uv run``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "runtime/ros2_ws/src/argus_slam"))
sys.path.insert(0, str(ROOT / "experiments/replay"))  # the standard-library ULog reader

from argus_slam.common.records import sha256_files  # noqa: E402
from argus_slam.vins_fusion import config as vins_config  # noqa: E402


def wrapper_files() -> list[Path]:
    """What the wrapper hash covers: the ARGUS patches and the adapter package sources."""

    pkg = ROOT / "runtime/ros2_ws/src/argus_slam/argus_slam"
    msgs = ROOT / "runtime/ros2_ws/src/argus_slam_msgs/msg"
    return [
        *sorted((HERE / "patches").glob("*.patch")),
        *sorted(pkg.rglob("*.py")),
        *sorted(msgs.glob("*.msg")),
    ]


def _config(args: argparse.Namespace) -> int:
    meta = vins_config.write(args.calibration, args.out, str(args.native))
    print(json.dumps(meta, indent=2))
    return 0


def _wrapper_hash(_: argparse.Namespace) -> int:
    print(sha256_files(wrapper_files()))
    return 0


def _sample_resources(args: argparse.Namespace) -> int:
    """One JSON line per period: CPU% and RSS of each process, machine memory. Ends with them."""

    pids = [int(p) for p in args.pids.split(",") if p]
    tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    last: dict[int, tuple[float, float]] = {}
    with args.out.open("a") as out:
        while True:
            now = time.monotonic()
            procs = {}
            for pid in pids:
                try:
                    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                    rss = int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * page / 1e6
                except OSError:
                    continue
                cpu = (int(stat[11]) + int(stat[12])) / tick
                prev = last.get(pid)
                last[pid] = (now, cpu)
                pct = 100 * (cpu - prev[1]) / (now - prev[0]) if prev and now > prev[0] else None
                procs[pid] = {"cpu_pct": pct, "rss_mb": round(rss, 1)}
            if not procs:
                return 0
            mem = dict(
                line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
            )
            kb = {k: int(mem[k].split()[0]) for k in ("MemTotal", "MemAvailable", "SwapFree")}
            out.write(json.dumps({"wall": time.time(), "procs": procs, "meminfo_kb": kb}) + "\n")
            out.flush()
            time.sleep(args.period_s)


def _init_refs(args: argparse.Namespace) -> int:
    """The recording's PX4 local-position references (run inputs), as ENU JSON lines.

    Reads the ``init_local_position`` stream that ``record --with-init-refs`` keeps (PX4's
    sensor-derived ``VehicleLocalPosition``). Needs ROS 2 and px4_msgs sourced to deserialize.
    """

    from argus_replay.mcap import McapReader
    from argus_slam.common import alignment as al
    from px4_msgs.msg import VehicleLocalPosition
    from rclpy.serialization import deserialize_message

    manifest = json.loads((args.archive / "manifest.json").read_text())
    stream = manifest["streams"].get("init_local_position")
    if stream is None:
        print("no init_local_position stream: recorded without --with-init-refs", file=sys.stderr)
        return 2
    al.check_source("px4/vehicle_local_position")
    bag = next((args.archive / "bag").glob("*.mcap"))
    n = 0
    with args.out.open("w") as out:
        for msg in McapReader(bag).messages():
            if msg.channel.topic != stream["topic"]:
                continue
            m = deserialize_message(msg.data, VehicleLocalPosition)
            if not (m.xy_valid and m.z_valid):
                continue
            ref = {
                "time_ns": int(m.timestamp) * 1000,
                "position_enu": al.ned_to_enu(m.x, m.y, m.z),
                "yaw_enu": al.frd_heading_to_flu_enu_yaw(m.heading),
                "xy_reset_counter": m.xy_reset_counter,
                "z_reset_counter": m.z_reset_counter,
            }
            out.write(json.dumps(ref) + "\n")
            n += 1
    print(f"{n} references from {stream['topic']} -> {args.out}")
    return 0


def _analyze(args: argparse.Namespace) -> int:
    from vin01_analysis import analyze, summary_text

    report = analyze(args.run, args.archive, ulog=args.ulog, init_refs=args.init_refs)
    out = args.out or args.run / "analysis.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(summary_text(report))
    print(f"analysis: {out}")
    return 0 if report["contract"]["invalid"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="vin01.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("config", help="VINS-Fusion config from a rig calibration.json")
    c.add_argument("--calibration", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--native", type=Path, required=True, help="VINS output_path (run folder)")
    c.set_defaults(func=_config)
    w = sub.add_parser("wrapper-hash", help="sha256 of the ARGUS patches and adapter sources")
    w.set_defaults(func=_wrapper_hash)
    r = sub.add_parser("sample-resources", help="sample CPU/RSS of processes until they exit")
    r.add_argument("--pids", required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--period-s", type=float, default=1.0)
    r.set_defaults(func=_sample_resources)
    i = sub.add_parser("init-refs", help="the recording's PX4 references as ENU (needs ROS)")
    i.add_argument("archive", type=Path)
    i.add_argument("--out", type=Path, required=True)
    i.set_defaults(func=_init_refs)
    a = sub.add_parser("analyze", help="validate and summarize one run (uv run)")
    a.add_argument("run", type=Path)
    a.add_argument("--archive", type=Path, required=True)
    a.add_argument("--ulog", type=Path, help="PX4 flight ulog: OFFLINE comparison only")
    a.add_argument(
        "--init-refs", type=Path, help="init-refs output of the replayed recording (run inputs)"
    )
    a.add_argument("--out", type=Path)
    a.set_defaults(func=_analyze)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
