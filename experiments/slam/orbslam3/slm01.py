#!/usr/bin/env python3
"""M2-SLM01 (#91) tools: the wrapper hash, live pass marks and the analysis of one adapter run.

    python3 experiments/slam/orbslam3/slm01.py wrapper-hash
    uv run --frozen python experiments/slam/orbslam3/slm01.py analyze RUN --archive A [--ulog U]
    uv run --frozen python experiments/slam/orbslam3/slm01.py pass-marks [RUN] --px4-run R [--out F]

``wrapper-hash`` needs only the standard library (system Python beside ROS). ``analyze`` and
``pass-marks`` validate records against ``argus_contracts`` and run under ``uv run``. The
ulog is an OFFLINE comparison only: it is never a run input, and PX4's estimate is not truth.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "runtime/ros2_ws/src/argus_slam"))
sys.path.insert(0, str(ROOT / "experiments/replay"))

from argus_slam.common.records import sha256_files  # noqa: E402

PROBE = HERE / "ros2_ws/src/argus_orbslam3_probe"


def wrapper_files() -> list[Path]:
    """What the wrapper hash covers: the ARGUS patches, the native node and the adapter."""

    pkg = ROOT / "runtime/ros2_ws/src/argus_slam/argus_slam"
    msgs = ROOT / "runtime/ros2_ws/src/argus_slam_msgs/msg"
    return [
        *sorted((HERE / "patches").glob("*.patch")),
        PROBE / "src/history_probe.cpp",
        PROBE / "CMakeLists.txt",
        *sorted((pkg / "common").glob("*.py")),
        *sorted((pkg / "orbslam3").glob("*.py")),
        *sorted(msgs.glob("*.msg")),
    ]


def upstream_ref() -> str:
    pins = json.loads((HERE / "pins.json").read_text())["orbslam3"]
    return (
        f"UZ-SLAMLab/ORB_SLAM3@{pins['commit'][:12]}+{len(pins['patches'])} ARGUS patches "
        f"(tree {pins['patched_tree'][:12]})"
    )


def _wrapper_hash(_: argparse.Namespace) -> int:
    print(sha256_files(wrapper_files()))
    return 0


def _upstream_ref(_: argparse.Namespace) -> int:
    print(upstream_ref())
    return 0


def _analyze(args: argparse.Namespace) -> int:
    from slm01_analysis import analyze, summary_text

    report = analyze(args.run, args.archive, ulog=args.ulog)
    out = args.out or args.run / "analysis.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(summary_text(report))
    print(f"analysis: {out}")
    return 0 if report["contract"]["invalid"] == 0 else 1


def _pass_marks(args: argparse.Namespace) -> int:
    from slm01_analysis import live_pass_marks

    report = live_pass_marks(args.run, args.px4_run)
    out = args.out or (args.run or args.px4_run) / "pass-marks.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    for name, mark in report["marks"].items():
        print(f"{'PASS' if mark['pass'] else 'FAIL'} {name}: {mark['evidence']}")
    print(f"pass marks: {out}")
    return 0 if report["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="slm01.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wrapper-hash", help="sha256 of the patches, native node and adapter")
    w.set_defaults(func=_wrapper_hash)
    u = sub.add_parser("upstream-ref", help="the pinned upstream reference string")
    u.set_defaults(func=_upstream_ref)
    a = sub.add_parser("analyze", help="validate and summarize one adapter run (uv run)")
    a.add_argument("run", type=Path)
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--archive", type=Path, help="the replayed #89 archive")
    src.add_argument("--px4-run", type=Path, dest="archive", help="a live run: its SITL run folder")
    a.add_argument("--ulog", type=Path, help="PX4 flight ulog: OFFLINE comparison only")
    a.add_argument("--out", type=Path)
    a.set_defaults(func=_analyze)
    m = sub.add_parser("pass-marks", help="the live-flight pass marks of the #91 contract")
    m.add_argument(
        "run",
        type=Path,
        nargs="?",
        help="the adapter run folder (data/slam/slm01/<run>); leave it out for a flight with no "
        "SLAM (#190): the three marks that do not concern ORB-SLAM3",
    )
    m.add_argument("--px4-run", type=Path, required=True, help="the sitl_executor.sh run folder")
    m.add_argument("--out", type=Path)
    m.set_defaults(func=_pass_marks)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
