"""``argus-depth``: the common stereo-depth procedure for detected person regions (#88).

Subcommands:

- ``bag``: match the stereo pairs of a detector run's captures from its recorded mcap bag, then
  judge the run's regions (needs ROS 2's Python path);
- ``live``: match the selected stereo captures of the live camera topics (needs ROS 2);
- ``regions``: judge a detector run's regions on a stereo run's stored disparity;
- ``sample``: apply the rule to one box of one stored capture and print the result.

Runs go under the git-ignored ``data/``. The procedure reads only images, the rig calibration,
the detector's regions and its own configuration: no pose, map or simulator state.
"""

import argparse
import json
import sys
from pathlib import Path

from argus_detection.cli import refuse_sealed
from argus_detection.sources import load_records

from argus_depth.calibration import load_calibration
from argus_depth.config import load_config

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CONFIG = ROOT / "config" / "depth" / "sgbm-pilot-v2.json"
"""The default for new runs (#147). ``sgbm-pilot-v1`` (#88) stays selectable with ``--config``."""
DEFAULT_CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"


def _stereo_run(args, source: dict):
    from argus_depth.disparity import StereoMatcher
    from argus_depth.pipeline import StereoRun

    refuse_sealed([str(args.out)])
    config = load_config(args.config)
    calibration = load_calibration(args.calibration)
    if (calibration.width_px, calibration.height_px) != (
        config.input.width_px,
        config.input.height_px,
    ):
        raise SystemExit("the calibration and the depth configuration disagree on image size")
    run = StereoRun(
        args.out,
        config,
        args.config,
        calibration,
        args.calibration,
        {"command": sys.argv, "source": source, "uav_id": args.uav_id},
    )
    return config, calibration, run, StereoMatcher(config)


def cmd_bag(args) -> int:
    refuse_sealed([str(args.bag), str(args.detections)])
    try:
        import rosbag2_py  # noqa: F401
    except ImportError as error:
        raise SystemExit(f"bag needs ROS 2 (source /opt/ros/jazzy/setup.bash): {error}") from error
    from argus_depth.pipeline import judge_run
    from argus_depth.sources import run_bag

    detections = [r for r in load_records(args.detections) if r.status == "processed"]
    wanted = {r.capture_time_ns: Path(args.detections) / r.image.path for r in detections}
    source = {"kind": "bag", "bag": str(args.bag), "detections": str(args.detections)}
    config, calibration, run, matcher = _stereo_run(args, source)
    stats = run_bag(run, matcher, args.bag, wanted, args.left_topic, args.right_topic)
    summary = run.close(stats)
    regions = judge_run(args.out, args.detections, config, calibration, args.all_regions)
    print(json.dumps({"frames": summary["status"], "regions": regions}, indent=2))
    print(f"[depth] wrote {args.out}")
    return 0


def cmd_live(args) -> int:
    try:
        import rclpy  # noqa: F401
    except ImportError as error:
        raise SystemExit(f"live needs ROS 2 (source /opt/ros/jazzy/setup.bash): {error}") from error
    from argus_depth.sources import run_live

    source = {"kind": "ros_topic", "left": args.left_topic, "right": args.right_topic}
    _, _, run, matcher = _stereo_run(args, source)
    stats = run_live(run, matcher, args.left_topic, args.right_topic, args.duration_s)
    summary = run.close(stats)
    print(json.dumps({k: summary[k] for k in ("selected", "status", "matcher_ms")}, indent=2))
    print(f"[depth] wrote {args.out}")
    return 0


def cmd_regions(args) -> int:
    from argus_depth.pipeline import judge_run

    refuse_sealed([str(args.run), str(args.detections)])
    config = load_config(args.config)
    calibration = load_calibration(args.calibration)
    summary = judge_run(args.run, args.detections, config, calibration, args.all_regions)
    print(json.dumps(summary, indent=2))
    return 0


def cmd_sample(args) -> int:
    from argus_contracts.observations import PixelBox

    from argus_depth import disparity as disp
    from argus_depth.sampling import select_sample

    config = load_config(args.config)
    calibration = load_calibration(args.calibration)
    raw = disp.decode((Path(args.run) / "disparity" / f"{args.capture_time_ns}.npz").read_bytes())
    x, y, w, h = args.box
    sample = select_sample(
        disp.to_float(raw, config.sgbm.min_disparity),
        PixelBox(x_px=x, y_px=y, width_px=w, height_px=h),
        calibration,
        config.sampling,
    )
    print(sample.model_dump_json(indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="argus-depth", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        p.add_argument("--calibration", type=Path, default=DEFAULT_CALIBRATION)

    def run_args(p: argparse.ArgumentParser) -> None:
        common(p)
        p.add_argument("--out", type=Path, required=True, help="new run folder under data/runs/")
        p.add_argument("--uav-id", default="uav-1")
        p.add_argument("--left-topic", default="/uav_1/stereo/left/image_raw")
        p.add_argument("--right-topic", default="/uav_1/stereo/right/image_raw")

    p = sub.add_parser("bag", help="stereo pairs of a detector run's captures from its bag")
    run_args(p)
    p.add_argument("--bag", type=Path, required=True)
    p.add_argument("--detections", type=Path, required=True, help="the detector run folder")
    p.add_argument("--all-regions", action="store_true", help="also judge non-candidates")
    p.set_defaults(func=cmd_bag)

    p = sub.add_parser("live", help="stereo pairs of the live camera topics")
    run_args(p)
    p.add_argument("--duration-s", type=float, default=60.0, help="wall-clock duration")
    p.set_defaults(func=cmd_live)

    p = sub.add_parser("regions", help="judge a detector run's regions on a stereo run")
    common(p)
    p.add_argument("--run", type=Path, required=True, help="the stereo run folder")
    p.add_argument("--detections", type=Path, required=True, help="the detector run folder")
    p.add_argument("--all-regions", action="store_true", help="also judge non-candidates")
    p.set_defaults(func=cmd_regions)

    p = sub.add_parser("sample", help="apply the rule to one box of one stored capture")
    common(p)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--capture-time-ns", type=int, required=True)
    p.add_argument("--box", type=float, nargs=4, required=True, metavar=("X", "Y", "W", "H"))
    p.set_defaults(func=cmd_sample)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
