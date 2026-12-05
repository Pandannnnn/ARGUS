"""``argus-detect``: pretrained person detection on the stereo rig's left camera (#87).

Subcommands:

- ``verify``: check the pinned weight files and processor, load the model, and optionally run
  one inference on one image;
- ``live``: subscribe to the live camera topic during a simulation (needs ROS 2's Python path);
- ``bag``: process a recorded mcap stereo bag (needs ROS 2's Python path);
- ``replay``: re-detect on an earlier run's exact images;
- ``annotate``: draw a run's regions onto copies of its images.

Runs go under the git-ignored ``data/``. A CPU run is debugging evidence only; the agreed
acceptance demonstration runs on the GPU (``runtime.device`` in the config).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from argus_detection.config import DetectorConfig, load_config, verify_weights

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CONFIG = ROOT / "config" / "detection" / "rtdetr-r18vd-pilot-v1.json"
DEFAULT_TOPIC = "/uav_1/stereo/left/image_raw"
SEALED = ("flood-eval", "flood_eval")
"""The sealed evaluation layout: never rendered, inspected or tuned on (#83, #87)."""


def default_weights(config: DetectorConfig) -> Path:
    env = os.environ.get("ARGUS_DETECTOR_WEIGHTS")
    if env:
        return Path(env)
    repo = config.model.repo_id.replace("/", "--")
    return Path.home() / "argus-deps" / "models" / repo / config.model.revision


def refuse_sealed(values: list[str]) -> None:
    for value in values:
        if any(mark in value.lower() for mark in SEALED):
            raise SystemExit(f"refused: {value!r} names the sealed evaluation layout")


def parse_conditions(pairs: list[str]) -> dict[str, str]:
    conditions = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key or not value:
            raise SystemExit(f"--condition takes key=value, got {pair!r}")
        conditions[key] = value
    refuse_sealed(list(conditions.values()))
    return conditions


def load_model(config: DetectorConfig, args):
    from argus_detection.model import RtDetrPersonModel

    model = RtDetrPersonModel(config, Path(args.weights or default_weights(config)), args.device)
    model.warm_up()
    if model.device == "cpu":
        print(
            "[detect] CPU run: debugging evidence only, not the GPU acceptance demonstration",
            file=sys.stderr,
        )
    return model


def cmd_verify(args) -> int:
    config = load_config(args.config)
    weights = Path(args.weights or default_weights(config))
    report = {
        "config_id": config.config_id,
        "config_sha256": config.sha256,
        "weights": str(weights),
        "verified_files": verify_weights(config, weights),
    }
    if not args.no_load:
        start = time.perf_counter()
        model = load_model(config, args)
        report["load_and_warmup_s"] = round(time.perf_counter() - start, 2)
        if args.image:
            from argus_detection.postprocess import regions_from_raw

            rgb = np.asarray(Image.open(args.image).convert("RGB"))
            raw = model.predict(rgb)
            regions, degenerate = regions_from_raw(
                raw, rgb.shape[1], rgb.shape[0], config, "sha256:" + "0" * 64
            )
            report["image"] = str(args.image)
            report["inference_ms"] = round(raw.inference_ms, 1)
            report["candidates"] = [
                {
                    "confidence": round(r.detection.confidence, 3),
                    "box": r.detection.box.model_dump(),
                }
                for r in regions
                if r.candidate
            ]
            report["regions_retained"] = len(regions)
        report["model"] = model.describe()
    print(json.dumps(report, indent=2))
    return 0


def _start_run(args, source: dict):
    from argus_detection.pipeline import FrameProcessor, RunWriter

    config = load_config(args.config)
    refuse_sealed([str(args.out)])
    conditions = parse_conditions(args.condition)
    if Path(args.out).exists() and any(Path(args.out).iterdir()):
        raise SystemExit(f"{args.out} already holds a run; choose a new folder")
    model = load_model(config, args)
    writer = RunWriter(
        args.out,
        config,
        args.config,
        {
            "command": sys.argv,
            "source": source,
            "conditions": conditions,
            "uav_id": args.uav_id,
            "camera_frame": args.camera_frame,
        },
    )
    processor = FrameProcessor(config, model, writer, args.uav_id, args.camera_frame)
    return model, writer, processor


def _finish(model, writer, source_stats: dict) -> int:
    summary = writer.close(source_stats, model.describe())
    print(json.dumps({k: summary[k] for k in ("selected", "status", "missed_bins")}, indent=2))
    print(f"[detect] wrote {writer.out_dir}")
    return 0


def cmd_live(args) -> int:
    try:
        import rclpy  # noqa: F401

        from argus_detection.sources import run_live
    except ImportError as error:
        raise SystemExit(f"live needs ROS 2 (source /opt/ros/jazzy/setup.bash): {error}") from error
    model, writer, processor = _start_run(args, {"kind": "ros_topic", "topic": args.topic})
    stats = run_live(processor, args.topic, args.duration_s, args.max_selected)
    return _finish(model, writer, stats)


def cmd_bag(args) -> int:
    refuse_sealed([str(args.bag)])
    try:
        import rosbag2_py  # noqa: F401

        from argus_detection.sources import run_bag
    except ImportError as error:
        raise SystemExit(f"bag needs ROS 2 (source /opt/ros/jazzy/setup.bash): {error}") from error
    model, writer, processor = _start_run(
        args, {"kind": "bag", "bag": str(args.bag), "topic": args.topic}
    )
    stats = run_bag(processor, args.bag, args.topic, args.max_selected)
    return _finish(model, writer, stats)


def cmd_replay(args) -> int:
    from argus_detection.sources import copy_run_inputs, run_replay

    refuse_sealed([str(args.run)])
    earlier = json.loads((Path(args.run) / "run.json").read_text())
    args.condition = args.condition or [f"{k}={v}" for k, v in earlier["conditions"].items()]
    args.uav_id = earlier["uav_id"]
    args.camera_frame = earlier["camera_frame"]
    model, writer, processor = _start_run(args, {"kind": "replay", "run": str(args.run)})
    copy_run_inputs(args.run, writer.out_dir)
    stats = run_replay(processor, args.run)
    return _finish(model, writer, stats)


def cmd_annotate(args) -> int:
    from argus_detection.annotate import annotate_run
    from argus_detection.sources import load_records

    paths = annotate_run(load_records(args.run), args.run, below=args.below)
    print(f"[detect] annotated {len(paths)} images into {Path(args.run) / 'annotated'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="argus-detect", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def model_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        p.add_argument(
            "--weights",
            type=Path,
            help="pinned checkpoint folder (default $ARGUS_DETECTOR_WEIGHTS or "
            "~/argus-deps/models/<repo>/<revision>)",
        )
        p.add_argument("--device", choices=("cuda", "cpu"), help="override runtime.device")

    def run_args(p: argparse.ArgumentParser) -> None:
        model_args(p)
        p.add_argument("--out", type=Path, required=True, help="new run folder under data/runs/")
        p.add_argument(
            "--condition",
            action="append",
            default=[],
            metavar="KEY=VALUE",
            help="condition label, e.g. layout=flood-dev-a variant=baseline height_m=15",
        )
        p.add_argument("--uav-id", default="uav-1")
        p.add_argument("--camera-frame", default="uav_1/left_camera_optical")

    p = sub.add_parser("verify", help="check and load the pinned weights")
    model_args(p)
    p.add_argument("--image", type=Path, help="run one inference on this image")
    p.add_argument("--no-load", action="store_true", help="check the files only")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("live", help="detect on the live camera topic")
    run_args(p)
    p.add_argument("--topic", default=DEFAULT_TOPIC)
    p.add_argument("--duration-s", type=float, default=60.0, help="wall-clock duration")
    p.add_argument("--max-selected", type=int)
    p.set_defaults(func=cmd_live)

    p = sub.add_parser("bag", help="detect on a recorded mcap stereo bag")
    run_args(p)
    p.add_argument("--bag", type=Path, required=True)
    p.add_argument("--topic", default=DEFAULT_TOPIC)
    p.add_argument("--max-selected", type=int)
    p.set_defaults(func=cmd_bag)

    p = sub.add_parser("replay", help="re-detect on an earlier run's exact images")
    run_args(p)
    p.add_argument("--run", type=Path, required=True, help="the earlier run folder")
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("annotate", help="draw a run's regions onto copies of its images")
    p.add_argument("run", type=Path)
    p.add_argument("--below", action="store_true", help="also draw regions below the threshold")
    p.set_defaults(func=cmd_annotate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
