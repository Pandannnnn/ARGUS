"""argus raw replay (M5-REP01, #89): record, assess, verify/inspect, replay and compare.

    python3 experiments/replay/raw_replay.py <command> --help

Exit codes: 0 success/accepted/passed, 1 failed (an attempt ran and failed a check),
2 refused (bad archive or request: nothing was replayed or accepted).
"""

from __future__ import annotations

import argparse
import json
import shutil
import signal
import sys
import time
import uuid
from pathlib import Path

from . import archive as arc
from . import checks, consumer, inputs, report
from .mcap import McapReader, McapWriter
from .record import Options, assess, default_host_path, record, write_attempt
from .replay import ReplayOptions, replay
from .ulog import ULogError, assess_ulog

KINDS = (
    "calibration",
    "development",
    "freeze-repro",
    "paused-negative",
    "unpaused-control",
    "other",
)
FAULTS = (
    "truncate-bag",
    "flip-byte",
    "drop-calibration",
    "drop-manifest",
    "drop-stream",
    "camera-blackout",
    "camera-dropout",
    "input-gap",
)
CAMERA_FAULT_RANGE_S = (3.0, 5.0)
"""Owner decision for #91/#99 (2026-12-06): a 3–5 s camera blackout for tracking loss/reset."""
INPUT_GAP_RANGE_S = (0.1, 10.0)
"""Owner decision for #151 (2026-12-10): camera and IMU both stopped for 2, 5 and 10 s, the
input gap of a machine stall; shorter gaps exercise the node's 0.5 s same-map rule."""
IMU_LEAD_MAX_S = 1.0
"""#151: an input gap's IMU may stop up to this long before the camera (the optional third
value): in a stall the two streams need not stop in the same instant."""
WINDOW_FAULTS = {
    "camera-blackout": CAMERA_FAULT_RANGE_S,
    "camera-dropout": CAMERA_FAULT_RANGE_S,
    "input-gap": INPUT_GAP_RANGE_S,
}


def _print(doc: dict) -> None:
    print(json.dumps(doc, indent=2, default=str))


def cmd_record(args: argparse.Namespace) -> int:
    allow = inputs.load(args.inputs, with_init_refs=args.with_init_refs)
    thresholds = dict(checks.THRESHOLDS)
    thresholds["max_imu_arrival_gap_s"] = args.max_imu_gap_s
    thresholds["min_mean_real_time_factor"] = args.min_rtf
    opts = Options(
        archive=args.out,
        run=args.px4_run,
        flight=args.flight,
        kind=args.kind,
        label=args.label,
        seconds=args.seconds,
        stop_after_landing=args.stop_after_landing,
        after_landing_s=args.after_landing_s,
        wait_for_topics_s=args.wait_for_topics_s,
        max_seconds=args.max_seconds,
        max_bytes=int(args.max_gb * 1024**3),
        storage=args.storage,
        host_free_path=args.host_free_path or default_host_path(),
        sentinel=not args.no_sentinel,
        post_stop_observe_s=args.post_stop_observe_s,
        thresholds=thresholds,
        calibration=args.calibration,
        with_truth=args.with_truth,
        truth_root=args.truth_root,
    )
    stop = {"requested": False}

    def request_stop(*_: object) -> None:
        stop["requested"] = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    try:
        result = record(opts, allow, stop_flag=lambda: stop["requested"])
    except arc.Refused as error:
        _print({"status": "refused", "refusals": error.refusals})
        return 2
    except (FileExistsError, ValueError) as error:
        _print({"status": "refused", "refusals": [arc.refusal("request_refused", str(error))]})
        return 2
    print(report.record_markdown(result))
    print(f"record attempt: {args.out / 'record-attempt.json'}")
    return 0 if result["verdict"] == "accepted" else 1


def cmd_assess(args: argparse.Namespace) -> int:
    path = args.archive / "record-attempt.json"
    if not path.exists():
        _print({"status": "refused", "refusals": [arc.refusal("attempt_missing", str(path))]})
        return 2
    previous = json.loads(path.read_text())
    history = args.archive / "assessments"
    history.mkdir(exist_ok=True)
    shutil.copy2(
        path, history / f"record-attempt-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    )
    base = {
        k: previous[k] for k in previous if k not in ("checks", "verdict", "reasons", "streams")
    }
    result = assess(args.archive, base, args.px4_run, previous.get("thresholds", checks.THRESHOLDS))
    result["reassessed_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    write_attempt(args.archive, result)
    print(report.record_markdown(result))
    return 0 if result["verdict"] == "accepted" else 1


def cmd_verify(args: argparse.Namespace) -> int:
    result = arc.verify(args.archive)
    _print(result)
    return 0 if result["ok"] else 2


def cmd_inspect(args: argparse.Namespace) -> int:
    try:
        m = arc.load_manifest(args.archive)
    except arc.Refused as error:
        _print({"status": "refused", "refusals": error.refusals})
        return 2
    status = arc.recording_status(args.archive)
    print(f"recording {m['recording_id']} ({m['kind']}) {m.get('label', '')}")
    print(f"  created {m['created_utc']}, rig {m.get('rig_id')}, flight {m['source']['flight']}")
    print(
        f"  verdict {status['verdict']}"
        + (f": {status.get('reasons')}" if status.get("reasons") else "")
    )
    w = m["capture_window"]
    print(f"  capture window {(w['stop_request_wall_ns'] - w['start_wall_ns']) / 1e9:.1f} s")
    print(f"  calibration {m['calibration']['sha256']}")
    print(f"  inputs {m['inputs']['id']} {m['inputs']['sha256']}")
    print(f"  tool {m['tool']['argus']}")
    for name, s in m["streams"].items():
        span = (s["last_stamp_ns"] - s["first_stamp_ns"]) / 1e9
        print(
            f"  {name:22} {s['topic']:36} {s['count']:7d} msgs {span:8.2f} s {s['bytes'] / 1e6:9.1f} MB"
        )
    print(f"  index {m['index']['messages']} messages {m['index']['sha256']}")
    replays = sorted((args.archive / "replays").glob("*/replay-attempt.json"))
    for path in replays:
        r = json.loads(path.read_text())
        print(f"  replay {r['attempt_id']} {r['status']} {r['sink']} {r['pacing']['mode']}")
    return 0


def _sink(args: argparse.Namespace, out: Path):
    if args.sink == "inprocess":
        return consumer.HashingConsumer(out, delay_s=args.consumer_delay_ms / 1000)
    ros = {"domain_id": args.ros_domain_id, "allow_domain_0": args.allow_domain_0}
    if args.sink == "ros":
        return consumer.RosSink(wait_for_subscribers_s=args.wait_subscribers_s, **ros)
    return consumer.RosBagConsumer(out, **ros)


def cmd_replay(args: argparse.Namespace) -> int:
    import uuid

    if not args.archive.is_dir():
        refused = arc.refusal("archive_missing", f"{args.archive} is not a directory")
        _print({"status": "refused", "refusals": [refused]})
        return 2
    out = (
        args.out
        or args.archive
        / "replays"
        / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{uuid.uuid4().hex[:8]}"
    )
    out.mkdir(parents=True, exist_ok=False)
    try:
        sink = _sink(args, out)
    except ValueError as error:
        out.rmdir()
        _print({"status": "refused", "refusals": [arc.refusal("request_refused", str(error))]})
        return 2
    opts = ReplayOptions(
        rate=args.rate,
        debug_pacing=args.debug_pacing,
        queue_depth=args.queue_depth,
        max_lateness_s=args.max_lateness_s,
        diagnostic=args.diagnostic,
    )
    result = replay(args.archive, sink, opts, out_dir=out)
    if result["status"] != "refused" and args.sink != "ros":
        check = consumer.compare(arc.read_index(args.archive), consumer.read_received(out))
        result["consumer_check"] = check
        arc.write_json(out / "replay-attempt.json", result)
        (out / "replay-attempt.md").write_text(report.replay_markdown(result))
    print(report.replay_markdown(result))
    if "consumer_check" in result:
        print(json.dumps({"consumer_check": result["consumer_check"]}, indent=2))
    print(f"replay attempt: {out}")
    if result["status"] == "refused":
        return 2
    ok = (
        result["status"] == "completed" and result.get("consumer_check", {"passed": True})["passed"]
    )
    return 0 if ok else 1


def cmd_compare(args: argparse.Namespace) -> int:
    c = consumer.compare_attempts(args.archive, args.attempts)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = args.archive / "replays" / f"comparison-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    arc.write_json(out / "comparison.json", c)
    (out / "comparison.md").write_text(report.comparison_markdown(c))
    print(report.comparison_markdown(c))
    print(f"comparison: {out}")
    return 0 if c["passed"] else 1


def cmd_check_ulog(args: argparse.Namespace) -> int:
    results = []
    for path in args.ulogs:
        try:
            results.append(assess_ulog(path))
        except (ULogError, OSError) as error:
            results.append({"ulog": str(path), "error": str(error)})
    flights = [r for r in results if r.get("flight")]
    passed = bool(flights) and not any(
        r.get("failsafe") or r.get("flight_termination") or r.get("error") for r in results
    )
    _print({"passed": passed, "flights": len(flights), "ulogs": results})
    return 0 if passed else 1


def cmd_prune(args: argparse.Namespace) -> int:
    try:
        result = arc.prune(args.archive, args.reason)
    except arc.Refused as error:
        _print({"status": "refused", "refusals": error.refusals})
        return 2
    freed = sum(d["bytes"] for d in result["deleted"])
    _print({"status": "pruned", "freed_bytes": freed, "deleted": result["deleted"]})
    return 0


def cmd_derive_fault(args: argparse.Namespace) -> int:
    """A labelled faulty copy of an archive, to exercise the refusals on real data."""

    src, dst = args.archive, args.out
    if dst.exists():
        _print({"status": "refused", "refusals": [arc.refusal("request_refused", f"{dst} exists")]})
        return 2
    fault, _, stream = args.fault.partition(":")
    needs_argument = fault in ("drop-stream", *WINDOW_FAULTS)
    if fault not in FAULTS or needs_argument != bool(stream):
        _print({"status": "refused", "refusals": [arc.refusal("request_refused", args.fault)]})
        return 2
    window = None
    if fault in WINDOW_FAULTS:
        window = _fault_window(stream, WINDOW_FAULTS[fault], lead=fault == "input-gap")
        if window is None:
            lo, hi = WINDOW_FAULTS[fault]
            lead = f"[:<imu_lead_s> 0-{IMU_LEAD_MAX_S:g}]" if fault == "input-gap" else ""
            detail = (
                f"{args.fault}: want {fault}:<start_s>:<duration_s>{lead}, duration {lo:g}-{hi:g} s"
            )
            _print({"status": "refused", "refusals": [arc.refusal("request_refused", detail)]})
            return 2
    rewrite = fault in ("truncate-bag", "flip-byte", "drop-stream", *WINDOW_FAULTS)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("replays", "assessments"),
        copy_function=shutil.copy2 if rewrite else _link_or_copy,
    )
    bag = arc.bag_files(dst)[0]
    if fault == "truncate-bag":
        with bag.open("r+b") as f:
            f.truncate(bag.stat().st_size // 2)
    elif fault == "flip-byte":
        with bag.open("r+b") as f:
            f.seek(bag.stat().st_size // 2)
            b = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([b[0] ^ 0xFF]))
    elif fault == "drop-calibration":
        (dst / "calibration.json").unlink()
    elif fault == "drop-manifest":
        (dst / "manifest.json").unlink()
    elif fault == "drop-stream":
        manifest = arc.load_manifest(dst)
        topic = next(s["topic"] for s in manifest["inputs"]["streams"] if s["stream"] == stream)
        tmp = bag.with_suffix(".rewrite")
        source = McapReader(bag)
        # Keep the source's compression, so a derived copy is no larger than the recording.
        first = next(iter(McapReader(bag).messages()), None)
        compressed = first is not None and first.chunk is not None
        with McapWriter(tmp, compression="zstd" if compressed else "") as w:
            for msg in source.messages():
                if msg.channel.topic != topic:
                    cid = w.channel(msg.channel.topic, msg.channel.schema_name)
                    w.message(cid, msg.log_time, msg.data, msg.publish_time)
        tmp.replace(bag)
        recording = {
            k: manifest[k]
            for k in (
                "recording_id",
                "kind",
                "label",
                "created_utc",
                "source",
                "recorder",
                "storage",
                "capture_window",
            )
        }
        try:
            arc.seal(dst, recording, inputs.Inputs.from_dict(manifest["inputs"]))
        except arc.Refused:
            pass  # expected: the dropped stream is a missing required input
    derived = {"from": str(src), "fault": args.fault}
    if fault in WINDOW_FAULTS:
        derived |= _window_fault(dst, bag, fault, window)
    attempt = dst / "record-attempt.json"
    if attempt.exists() or fault == "drop-stream":
        doc = json.loads(attempt.read_text()) if attempt.exists() else {}
        doc |= {
            "verdict": "failed",
            "reasons": [f"derived fault copy ({args.fault}) of {src}"],
            "derived_fault": derived,
        }
        arc.write_json(attempt, doc)
    result = arc.verify(dst)
    _print({"derived": str(dst), "fault": args.fault, "verify": result})
    return 0


def _fault_window(
    arg: str, bounds: tuple[float, float], lead: bool = False
) -> tuple[float, float, float] | None:
    """``<start_s>:<duration_s>``, and for an input gap an optional ``:<imu_lead_s>``."""

    parts = arg.split(":")
    if len(parts) not in ((2, 3) if lead else (2,)):
        return None
    try:
        start_s, duration_s, imu_lead_s = (float(v) for v in [*parts, "0"][:3])
    except ValueError:
        return None
    lo, hi = bounds
    if start_s < 0 or not lo <= duration_s <= hi or not 0 <= imu_lead_s <= IMU_LEAD_MAX_S:
        return None
    return start_s, duration_s, imu_lead_s


def _window_fault(dst: Path, bag: Path, fault: str, window: tuple[float, float, float]) -> dict:
    """A fault in a window of the recording, from ``start_s`` after the first left image.

    - ``camera-blackout``: both cameras' images are black (zero pixels);
    - ``camera-dropout``: no image or camera_info message from either camera;
    - ``input-gap`` (#151): no image, camera_info or IMU message: the camera and IMU both stop,
      as in a machine stall. With ``imu_lead_s`` the IMU stops that long before the camera.
      The clock and any initialization references keep running.

    The copy gets a new recording ID and a FAULT TEST label, is resealed (so its integrity
    verifies) and keeps the source's compression. Its attempt verdict is ``failed``: replay
    needs ``--diagnostic``.
    """

    from . import cdr

    manifest = arc.load_manifest(dst)
    streams = {s["stream"]: s["topic"] for s in manifest["inputs"]["streams"]}
    images = {streams["left_image"], streams["right_image"]}
    infos = {streams["left_camera_info"], streams["right_camera_info"]}
    imu = {streams["imu"]} if fault == "input-gap" else set()
    start_s, duration_s, imu_lead_s = window
    first = manifest["streams"]["left_image"]["first_stamp_ns"]
    lo = first + round(start_s * 1e9)
    hi = lo + round(duration_s * 1e9)
    imu_lo = lo - round(imu_lead_s * 1e9)
    tmp = bag.with_suffix(".rewrite")
    first_msg = next(iter(McapReader(bag).messages()), None)
    compressed = first_msg is not None and first_msg.chunk is not None
    affected = {"images": 0, "camera_info": 0} | ({"imu": 0} if imu else {})
    with McapWriter(tmp, compression="zstd" if compressed else "") as w:
        for msg in McapReader(bag).messages():
            data = msg.data
            topic = msg.channel.topic
            start = imu_lo if topic in imu else lo
            if topic in images | infos | imu and start <= cdr.stamp_ns(data, "header") < hi:
                if fault != "camera-blackout":
                    key = "images" if topic in images else "imu" if topic in imu else "camera_info"
                    affected[key] += 1
                    continue
                if topic in images:
                    size = cdr.image_info(data)["data_bytes"]
                    data = data[: len(data) - size] + bytes(size)
                    affected["images"] += 1
            cid = w.channel(topic, msg.channel.schema_name)
            w.message(cid, msg.log_time, data, msg.publish_time)
    tmp.replace(bag)
    what = {
        "camera-blackout": "black frames",
        "camera-dropout": "no camera messages",
        "input-gap": "no camera or IMU messages (the clock keeps running)",
    }[fault]
    if imu_lead_s:
        what += f", the IMU stopping {imu_lead_s:g} s before the camera"
    recording = {
        k: manifest[k] for k in ("created_utc", "source", "recorder", "storage", "capture_window")
    } | {
        "recording_id": str(uuid.uuid4()),
        "kind": "other",
        "label": (
            f"FAULT TEST ({fault}): {what} for {duration_s:g} s from {start_s:g} s after the "
            f"first image; derived from {manifest['recording_id']}"
        ),
    }
    arc.seal(dst, recording, inputs.Inputs.from_dict(manifest["inputs"]))
    return {
        "from_recording_id": manifest["recording_id"],
        "window_stamp_ns": [lo, hi],
        "start_s": start_s,
        "duration_s": duration_s,
        **({"imu_lead_s": imu_lead_s, "imu_window_stamp_ns": [imu_lo, hi]} if imu else {}),
        "affected": affected,
    }


def _link_or_copy(src: str, dst: str) -> None:
    try:
        Path(dst).hardlink_to(src)
    except OSError:
        shutil.copy2(src, dst)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="raw_replay.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("record", help="record a running x500_stereo stack, then assess it")
    r.add_argument("--px4-run", type=Path, required=True, help="the sitl_executor.sh run folder")
    r.add_argument("--out", type=Path, required=True, help="new archive folder (outside Git)")
    r.add_argument("--flight", choices=("dispatched", "none"), required=True)
    r.add_argument("--kind", choices=KINDS, required=True)
    r.add_argument("--label", default="")
    stop = r.add_mutually_exclusive_group(required=True)
    stop.add_argument("--seconds", type=float, help="no-flight recordings: stop after this long")
    stop.add_argument("--stop-after-landing", action="store_true")
    r.add_argument("--after-landing-s", type=float, default=1.0)
    r.add_argument(
        "--wait-for-topics-s",
        type=float,
        default=0.0,
        help="first wait up to this long for every required topic (capture starts after)",
    )
    r.add_argument("--max-seconds", type=float, default=900.0)
    r.add_argument(
        "--max-gb",
        type=float,
        default=2.0,
        help="size cap (also <= half the archive disk's free space and the host drive's free "
        "space minus 5 GB)",
    )
    r.add_argument(
        "--storage",
        choices=("disk",),
        default="disk",
        help="disk, with lossless zstd chunk compression (RAM capture crashed WSL, 2026-12-05)",
    )
    r.add_argument(
        "--host-free-path",
        type=Path,
        help="drive whose free space bounds the recording (default: /mnt/c under WSL)",
    )
    r.add_argument("--no-sentinel", action="store_true")
    r.add_argument("--post-stop-observe-s", type=float, default=20.0)
    r.add_argument("--with-init-refs", action="store_true", help="also record PX4 init references")
    r.add_argument(
        "--with-truth",
        action="store_true",
        help="evaluator only (#100): seal the true path from the PX4 flight log beside the "
        "archive; the manifest keeps only its hash",
    )
    r.add_argument(
        "--truth-root",
        type=Path,
        help="where --with-truth writes (default: the evaluation folder beside the replay folder)",
    )
    r.add_argument("--inputs", type=Path, default=inputs.DEFAULT_INPUTS)
    r.add_argument("--calibration", type=Path, help="default: <px4-run>/calibration.json")
    r.add_argument(
        "--max-imu-gap-s", type=float, default=checks.THRESHOLDS["max_imu_arrival_gap_s"]
    )
    r.add_argument("--min-rtf", type=float, default=checks.THRESHOLDS["min_mean_real_time_factor"])
    r.set_defaults(func=cmd_record)

    a = sub.add_parser("assess", help="re-run checks (a)-(c), e.g. once summary.json exists")
    a.add_argument("archive", type=Path)
    a.add_argument("--px4-run", type=Path, required=True)
    a.set_defaults(func=cmd_assess)

    v = sub.add_parser("verify", help="integrity, completeness and calibration; refusals")
    v.add_argument("archive", type=Path)
    v.set_defaults(func=cmd_verify)

    i = sub.add_parser("inspect", help="human-readable summary of an archive")
    i.add_argument("archive", type=Path)
    i.set_defaults(func=cmd_inspect)

    rp = sub.add_parser("replay", help="replay an accepted recording to a controlled consumer")
    rp.add_argument("archive", type=Path)
    rp.add_argument("--sink", choices=("inprocess", "ros", "ros-bag-consumer"), default="inprocess")
    rp.add_argument("--rate", type=float, default=1.0)
    rp.add_argument("--debug-pacing", action="store_true", help="allow a rate below 1x (labelled)")
    rp.add_argument("--queue-depth", type=int, default=512)
    rp.add_argument("--max-lateness-s", type=float, default=0.25)
    rp.add_argument(
        "--consumer-delay-ms", type=float, default=0.0, help="slow consumer (overflow test)"
    )
    rp.add_argument("--ros-domain-id", type=int, default=89)
    rp.add_argument("--allow-domain-0", action="store_true")
    rp.add_argument("--wait-subscribers-s", type=float, default=0.0)
    rp.add_argument("--diagnostic", action="store_true", help="replay a non-accepted recording")
    rp.add_argument("--out", type=Path)
    rp.set_defaults(func=cmd_replay)

    c = sub.add_parser("compare", help="identities, hashes and stamps across replay attempts")
    c.add_argument("archive", type=Path)
    c.add_argument("attempts", type=Path, nargs="+")
    c.set_defaults(func=cmd_compare)

    u = sub.add_parser("check-ulog", help="check (a) on PX4 ulogs: flight outcome and failsafes")
    u.add_argument("ulogs", type=Path, nargs="+")
    u.set_defaults(func=cmd_check_ulog)

    d = sub.add_parser("derive-fault", help="a labelled faulty copy, to exercise refusals")
    d.add_argument("archive", type=Path)
    d.add_argument("out", type=Path)
    d.add_argument(
        "--fault",
        required=True,
        help=", ".join(FAULTS)
        + " (drop-stream:<stream>; camera-blackout|camera-dropout:<start_s>:<duration_s>,"
        " duration 3-5 s; input-gap:<start_s>:<duration_s>[:<imu_lead_s>], camera and IMU,"
        " 0.1-10 s, the IMU stopping up to 1 s earlier)",
    )
    d.set_defaults(func=cmd_derive_fault)
    pr = sub.add_parser(
        "prune", help="after verify, replays and compare: delete the bag, keep the evidence"
    )
    pr.add_argument("archive", type=Path)
    pr.add_argument(
        "--reason",
        default="verified, replayed twice and compared; bag deleted to save disk space "
        "(owner decision, 2026-12-05)",
    )
    pr.set_defaults(func=cmd_prune)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
