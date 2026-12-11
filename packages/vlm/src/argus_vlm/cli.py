"""``argus-vlm``: pretrained crop/context VLM screening and admission (M2-VLM01, #93).

Subcommands:

- ``verify``: check the pinned files and prompt, load the model, and optionally describe one
  candidate (a frame and a box) as a smoke test;
- ``pairs``: build the review set (owner-checked #87 reference frames) or a pilot set (other
  development frames) of crop/context pairs from detector runs;
- ``screen``: describe every pair of a set with one checkpoint. A review set needs the owner's
  checked references first; a pilot set is for prompt and runtime pilots only;
- ``live``: describe the newest candidates of a live detector run during a simulation (#93's
  coexistence gate);
- ``annotate``: the bounded asynchronous annotation worker (M2-VLM02, #94): first sightings
  and periodic frames of live detector runs (or a paced replay of finished ones) through
  per-UAV queues, written to an annotation run folder; with v2 settings (#162) only confident
  first sightings in flight, and every undescribed one after landing;
- ``annotations``: what an annotation run folder holds so far (pending, completed, failed and
  skipped), while the worker runs or afterwards.

Runs and pair sets go under the git-ignored ``data/``. Development scenes only: the sealed
evaluation layout is refused. A CPU run is debugging evidence only.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from argus_vlm.config import VlmConfig, load_config, load_prompt, verify_weights

ROOT = Path(__file__).resolve().parents[4]
CONFIG_DIR = ROOT / "config" / "vlm"
DEFAULT_CONFIG = CONFIG_DIR / "smolvlm-256m-json-v1.json"


def default_weights(config: VlmConfig) -> Path:
    env = os.environ.get("ARGUS_VLM_WEIGHTS")
    if env:
        return Path(env)
    repo = config.model.repo_id.replace("/", "--")
    return Path.home() / "argus-deps" / "models" / repo / config.model.revision


def load_model(config: VlmConfig, args):
    from argus_vlm.model import TransformersVlmModel

    prompt = load_prompt(config, args.config)
    model = TransformersVlmModel(
        config, Path(args.weights or default_weights(config)), prompt, args.device
    )
    model.warm_up()
    if model.device == "cpu":
        print("[vlm] CPU run: debugging evidence only", file=sys.stderr)
    return model


def _refuse_sealed(*values) -> None:
    from argus_vlm.pairs import SealedLayout, refuse_sealed

    try:
        refuse_sealed([str(v) for v in values])
    except SealedLayout as error:
        raise SystemExit(str(error)) from error


def cmd_verify(args) -> int:
    config = load_config(args.config)
    weights = Path(args.weights or default_weights(config))
    load_prompt(config, args.config)
    report = {
        "config_id": config.config_id,
        "config_sha256": config.sha256,
        "task_sha256": config.task_sha256,
        "weights": str(weights),
        "verified_files": verify_weights(config, weights),
    }
    if not args.no_load:
        import resource

        start = time.perf_counter()
        model = load_model(config, args)
        report["load_and_warmup_s"] = round(time.perf_counter() - start, 2)
        if args.frame:
            from argus_contracts.observations import PixelBox

            from argus_vlm.description import parse_reply
            from argus_vlm.pairs import crop_window, make_images

            _refuse_sealed(args.frame)
            x, y, w, h = (float(v) for v in args.box.split(","))
            rgb = np.asarray(Image.open(args.frame).convert("RGB"))
            window = crop_window(PixelBox(x_px=x, y_px=y, width_px=w, height_px=h), config.images)
            crop, context = make_images(rgb, window, config.images)
            generation = model.generate(crop, context)
            parsed = parse_reply(generation.reply, config.output.parse)
            report["frame"] = str(args.frame)
            report["crop_box"] = window.model_dump()
            report["reply"] = generation.reply
            report["schema_valid"] = parsed.valid
            report["schema_error"] = parsed.error
            report["tokens"] = [generation.prompt_tokens, generation.generated_tokens]
            report["generate_ms"] = round(generation.generate_ms, 1)
        report["max_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
        report["model"] = model.describe()
    print(json.dumps(report, indent=2))
    return 0


def cmd_pairs(args) -> int:
    from argus_vlm.pairs import build_pilot_pairs, build_review_pairs, write_pairs

    config = load_config(args.config)
    _refuse_sealed(args.out, *args.runs)
    if (Path(args.out) / "pairs.jsonl").exists():
        raise SystemExit(f"{args.out} already holds a pair set; choose a new folder")
    Path(args.out).mkdir(parents=True, exist_ok=True)
    if args.kind == "review":
        if not args.labels:
            raise SystemExit("a review set needs --labels (the owner-checked reference frames)")
        pairs = build_review_pairs(args.labels, args.runs, config.images, args.out)
    else:
        pairs = build_pilot_pairs(args.runs, config.images, args.out, args.labels, args.frame_index)
    path = write_pairs(pairs, args.out)
    manifest = {
        "kind": args.kind,
        "images_sha256": config.images.sha256,
        "images": config.images.model_dump(mode="json"),
        "labels": str(args.labels) if args.labels else None,
        "runs": [str(r) for r in args.runs],
        "frame_index": args.frame_index if args.kind == "pilot" else None,
        "pairs": len(pairs),
        "by_rule": {
            rule: sum(1 for p in pairs if p.hint and p.hint.rule == rule)
            for rule in ("matched", "background")
        },
    }
    (Path(args.out) / "pairs-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
    print(f"[vlm] wrote {path}")
    return 0


def cmd_screen(args) -> int:
    from argus_vlm.pairs import read_pairs
    from argus_vlm.screening import (
        ResultWriter,
        check_pairs,
        pairs_sha256,
        reviewed,
        run_screening,
    )

    config = load_config(args.config)
    _refuse_sealed(args.out, args.pairs)
    pairs = read_pairs(args.pairs)
    check_pairs(config, pairs)
    kinds = {p.selection for p in pairs}
    if kinds == {"review"}:
        references = reviewed(args.pairs, pairs)
    elif kinds == {"pilot"}:
        references = None
    else:
        raise SystemExit(f"screen takes a review or a pilot pair set, not {sorted(kinds)}")
    if Path(args.out).exists() and any(Path(args.out).iterdir()):
        raise SystemExit(f"{args.out} already holds a run; choose a new folder")
    model = load_model(config, args)
    writer = ResultWriter(
        args.out,
        config,
        args.config,
        {
            "command": sys.argv,
            "mode": "screen",
            "pair_set": str(args.pairs),
            "pair_kind": kinds.pop(),
            "pairs_sha256": pairs_sha256(args.pairs),
            "references": str(references) if references else None,
        },
    )
    run_screening(config, model, writer, Path(args.pairs), pairs)
    summary = writer.close({"pairs": len(pairs)}, model.describe())
    keys = ("requests", "status", "schema_valid_rate", "schema_errors", "request_ms")
    print(json.dumps({k: summary[k] for k in keys}, indent=2))
    print(f"[vlm] wrote {writer.out_dir}")
    return 0


def cmd_live(args) -> int:
    from argus_vlm.live import run_live
    from argus_vlm.screening import ResultWriter

    config = load_config(args.config)
    _refuse_sealed(args.out, args.detector_run)
    if Path(args.out).exists() and any(Path(args.out).iterdir()):
        raise SystemExit(f"{args.out} already holds a run; choose a new folder")
    model = load_model(config, args)
    writer = ResultWriter(
        args.out,
        config,
        args.config,
        {"command": sys.argv, "mode": "live", "detector_run": str(args.detector_run)},
    )
    print(f"[vlm] following {args.detector_run} for {args.duration_s} s", file=sys.stderr)
    stats = run_live(config, model, writer, args.detector_run, args.duration_s, args.wait_for_run_s)
    summary = writer.close({"live": stats}, model.describe())
    keys = ("requests", "status", "schema_valid_rate", "request_ms", "evidence_age_ms")
    print(json.dumps({k: summary[k] for k in keys} | {"live": stats}, indent=2))
    print(f"[vlm] wrote {writer.out_dir}")
    return 0


def limit_worker(cpu_threads: int | None, niceness: int, gpu_duty: float) -> dict:
    """Keep the annotation worker from starving the live stack (#94, vlm02-live-2 diagnosis).

    ``cpu_threads`` caps torch's CPU thread pools (and OpenMP/MKL); ``niceness`` lowers the
    worker's CPU priority; ``gpu_duty`` is passed to the model adapter, which pauses between
    forward passes so the worker uses the GPU at most that fraction of the time. Returns what
    was applied, for the run manifest."""

    applied: dict = {"niceness": os.nice(niceness) if niceness else os.nice(0)}
    if cpu_threads:
        for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
            os.environ[name] = str(cpu_threads)
        import torch

        torch.set_num_threads(cpu_threads)
        try:
            torch.set_num_interop_threads(cpu_threads)
        except RuntimeError:  # already set once in this process
            pass
        applied["torch_threads"] = torch.get_num_threads()
        applied["torch_interop_threads"] = torch.get_num_interop_threads()
    applied["gpu_duty"] = gpu_duty
    return applied


def cmd_annotate(args) -> int:
    from argus_vlm.annotation import AnnotationLog, load_settings, run_annotation

    if not 0 < args.gpu_duty <= 1:
        raise SystemExit("--gpu-duty must be in (0, 1]")
    limits = limit_worker(args.cpu_threads, args.nice, args.gpu_duty)
    settings, config, config_path = load_settings(args.settings)
    _refuse_sealed(args.out, *args.detector_run)
    if Path(args.out).exists() and any(Path(args.out).iterdir()):
        raise SystemExit(f"{args.out} already holds a run; choose a new folder")
    args.config = config_path
    weights = Path(args.weights or default_weights(config))
    log = AnnotationLog(
        args.out,
        settings,
        args.settings,
        config,
        {
            "command": sys.argv,
            "mode": "replay" if args.replay_speed else "live",
            "detector_runs": [str(d) for d in args.detector_run],
            "flight_timeline": str(args.flight_timeline) if args.flight_timeline else None,
            "weights": str(weights),
            "worker_limits": limits,
        },
    )
    holder: dict = {}

    def load():
        holder["model"] = load_model(config, args)
        holder["model"].gpu_duty = args.gpu_duty
        return holder["model"]

    stats, annotator = run_annotation(
        settings,
        config,
        load,
        log,
        args.detector_run,
        duration_s=args.duration_s,
        stop_file=Path(args.out) / "stop",
        replay_speed=args.replay_speed,
        flight_timeline=args.flight_timeline,
        wait_for_run_s=args.wait_for_run_s,
    )
    model = holder.get("model")
    facts = {"status": annotator.model_status}
    if model is not None:
        try:
            facts |= model.describe()
        except Exception as error:  # noqa: BLE001 - a crashed model may not describe itself
            facts["describe_error"] = f"{type(error).__name__}: {error}"[:300]
    summary = log.close({"run": stats}, facts)
    keys = (
        "requests",
        "status",
        "reasons",
        "by_kind",
        "deferred_in_flight",
        "completed_request_ms",
        "queue_wait_ms",
    )
    print(json.dumps({k: summary[k] for k in keys} | {"run": stats}, indent=2))
    print(f"[vlm] wrote {log.out_dir}")
    return 0


def cmd_annotations(args) -> int:
    from argus_vlm.annotation import status_report

    print(json.dumps(status_report(args.run, args.limit), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="argus-vlm", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def model_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        p.add_argument(
            "--weights",
            type=Path,
            help="pinned checkpoint folder (default $ARGUS_VLM_WEIGHTS or "
            "~/argus-deps/models/<repo>/<revision>)",
        )
        p.add_argument("--device", choices=("cuda", "cpu"), help="override runtime.device")

    p = sub.add_parser("verify", help="check and load the pinned checkpoint")
    model_args(p)
    p.add_argument("--no-load", action="store_true", help="check the files only")
    p.add_argument("--frame", type=Path, help="describe one candidate on this 640x480 frame")
    p.add_argument("--box", default="0,0,32,32", help="candidate box x,y,w,h in frame pixels")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("pairs", help="build a crop/context pair set from detector runs")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="for its images section")
    p.add_argument("--kind", choices=("review", "pilot"), default="review")
    p.add_argument(
        "--labels",
        type=Path,
        help="owner-checked reference labels: the review frames, or the frames a pilot skips",
    )
    p.add_argument("--frame-index", type=int, default=6, help="pilot: the n-th frame per run")
    p.add_argument("--out", type=Path, required=True, help="new folder under data/vlm/")
    p.add_argument("runs", type=Path, nargs="+", help="detector run folders")
    p.set_defaults(func=cmd_pairs)

    p = sub.add_parser("screen", help="describe every pair of a set with one checkpoint")
    model_args(p)
    p.add_argument("--pairs", type=Path, required=True, help="the pair-set folder")
    p.add_argument("--out", type=Path, required=True, help="new run folder under data/runs/")
    p.set_defaults(func=cmd_screen)

    p = sub.add_parser("live", help="describe a live detector run's newest candidates")
    model_args(p)
    p.add_argument("--detector-run", type=Path, required=True, help="argus-detect live --out")
    p.add_argument("--out", type=Path, required=True, help="new run folder under data/runs/")
    p.add_argument("--duration-s", type=float, default=100.0, help="wall-clock duration")
    p.add_argument("--wait-for-run-s", type=float, default=120.0)
    p.set_defaults(func=cmd_live)

    p = sub.add_parser(
        "annotate",
        help="the bounded asynchronous annotation worker (#94): first sightings and periodic "
        "frames through per-UAV queues",
    )
    p.add_argument(
        "--settings",
        type=Path,
        default=CONFIG_DIR / "annotation-dev-v2.json",
        help="annotation settings (they pin the model config); v2 adds #162's in-flight "
        "filter and after-landing catch-up",
    )
    p.add_argument(
        "--weights",
        type=Path,
        help="pinned checkpoint folder (default $ARGUS_VLM_WEIGHTS or "
        "~/argus-deps/models/<repo>/<revision>)",
    )
    p.add_argument("--device", choices=("cuda", "cpu"), help="override runtime.device")
    p.add_argument(
        "--detector-run",
        type=Path,
        action="append",
        required=True,
        help="argus-detect live --out (repeat for several UAVs)",
    )
    p.add_argument("--out", type=Path, required=True, help="new run folder under data/runs/")
    p.add_argument(
        "--duration-s",
        type=float,
        help="wall-clock limit; the worker also stops when <out>/stop appears",
    )
    p.add_argument(
        "--replay-speed",
        type=float,
        help="replay finished detector runs at this multiple of their capture-time pace, "
        "then stop once nothing is left to do",
    )
    p.add_argument(
        "--flight-timeline",
        type=Path,
        help="the run's timeline.jsonl (PX4 armed/landed samples): the flight has ended once "
        "it reports landed and disarmed after being armed (#162); without it, once every "
        "detector run has ended",
    )
    p.add_argument("--wait-for-run-s", type=float, default=600.0)
    p.add_argument(
        "--cpu-threads", type=int, help="cap torch/OpenMP/MKL CPU threads (default: torch's own)"
    )
    p.add_argument("--nice", type=int, default=0, help="lower the worker's CPU priority by this")
    p.add_argument(
        "--gpu-duty",
        type=float,
        default=1.0,
        help="fraction of the time the worker may use the GPU; it pauses between forward passes",
    )
    p.set_defaults(func=cmd_annotate)

    p = sub.add_parser("annotations", help="the states an annotation run folder holds so far")
    p.add_argument("--run", type=Path, required=True, help="the annotation run folder")
    p.add_argument("--limit", type=int, default=20, help="newest annotations listed")
    p.set_defaults(func=cmd_annotations)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
