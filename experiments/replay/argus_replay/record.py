"""Record the allowlisted raw inputs of a separately launched x500_stereo stack, then assess them.

The recorder attaches to a running stack (``sitl_executor.sh`` with ``ARGUS_VEHICLE=x500_stereo``);
it never starts or stops the simulator, PX4, the executor or a mission. It runs the C++
``ros2 bag record`` (a Python subscriber cannot keep up with two raw 640x480 streams, #86) in its
own process group, plus an optional low-rate sentinel recorder of /clock and the IMU that keeps
running after the stop request so a freeze when the raw recorder disconnects is still observed.

Stop conditions: after landing and disarming (from the scenario's timeline.jsonl), after a fixed
time with the vehicle idle, at the size cap, at the time cap, or on SIGINT/SIGTERM. The recorder is
stopped with escalating signals (as in check_stereo_stream.py), the bag is indexed and sealed, and
checks (a)-(c) are written to record-attempt.{json,md}. Failed recordings are kept and marked.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import archive as arc
from . import checks, report, truth_sidecar
from .inputs import Inputs, check_against_calibration
from .mcap import McapError, McapReader
from .ulog import ULogError, assess_ulog

NS = 1_000_000_000
COMPRESSION_PRESET = "zstd_fast"
"""rosbag2 MCAP preset: lossless zstd chunk compression at the fastest level. Raw rendered stereo
shrinks ~30-125x (measured on argus_flood), so a flight writes ~1 MB/s instead of ~37 MB/s, the
rate that stalled the disk and froze the simulator. RAM capture was removed: holding a flight in
/dev/shm exhausted WSL's memory and crashed the VM (owner decision, 2026-12-05)."""
HOST_RESERVE_BYTES = 5 * 1024**3
"""Free space to keep on the host drive that holds the WSL disk image (it grows, never shrinks)."""
MIN_CAP_BYTES = 256 * 1024**2
STOP_ESCALATION = ((signal.SIGINT, 15.0), (signal.SIGTERM, 10.0), (signal.SIGKILL, 5.0))

CommandFactory = Callable[[Path, Sequence[str]], list[str]]


def ros2_bag_record(bag: Path, topics: Sequence[str]) -> list[str]:
    return [
        "ros2",
        "bag",
        "record",
        "-s",
        "mcap",
        "--storage-preset-profile",
        COMPRESSION_PRESET,
        "-o",
        str(bag),
        *topics,
    ]


def default_host_path() -> Path | None:
    """The Windows drive under WSL (/mnt/c), whose free space bounds the WSL disk image."""

    host = Path("/mnt/c")
    return host if host.is_dir() else None


def size_cap(where: Path, opts: Options) -> tuple[int, dict]:
    """The recording's size cap: the requested maximum, at most half the free space where the
    archive goes and the host drive's free space minus a reserve."""

    archive_free = shutil.disk_usage(where).free
    space = {"archive_free_bytes": archive_free}
    cap = min(opts.max_bytes, archive_free // 2)
    if opts.host_free_path is not None:
        host_free = shutil.disk_usage(opts.host_free_path).free
        space |= {"host_path": str(opts.host_free_path), "host_free_bytes": host_free}
        cap = min(cap, max(0, host_free - HOST_RESERVE_BYTES))
    return cap, space


def ros2_topics() -> set[str]:
    """Topics currently visible (bounded and daemon-free, as in sitl_executor.sh)."""

    try:
        out = subprocess.run(
            ["ros2", "topic", "list", "--no-daemon", "--spin-time", "2"],
            capture_output=True,
            text=True,
            timeout=20,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.strip() for line in out.splitlines() if line.strip()}


@dataclass
class Options:
    archive: Path
    run: Path
    flight: str  # "dispatched" or "none"
    kind: str
    label: str = ""
    seconds: float | None = None
    stop_after_landing: bool = False
    after_landing_s: float = 1.0
    wait_for_topics_s: float = 0.0
    max_seconds: float = 900.0
    max_bytes: int = 2 * 1024**3
    storage: str = "disk"  # disk only: RAM capture crashed WSL (2026-12-05)
    host_free_path: Path | None = field(default_factory=default_host_path)
    sentinel: bool = True
    post_stop_observe_s: float = 20.0
    poll_s: float = 0.25
    thresholds: dict = field(default_factory=lambda: dict(checks.THRESHOLDS))
    calibration: Path | None = None
    with_truth: bool = False
    """Also write the evaluator-only true path beside the archive (M2-EVL01, #100)."""
    truth_root: Path | None = None
    """Its root; by default the evaluation folder beside the archive's replay folder."""


def _default_sigint() -> None:
    """A non-interactive shell starts background jobs with SIGINT ignored, and children inherit
    that; the recorder must still stop cleanly on the first, gentle SIGINT."""

    signal.signal(signal.SIGINT, signal.SIG_DFL)


class Process:
    """A child in its own process group, stopped with escalating signals."""

    def __init__(self, cmd: list[str], log: Path) -> None:
        self.cmd = cmd
        self.log = log.open("w")
        self.proc = subprocess.Popen(
            cmd,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            preexec_fn=_default_sigint,
        )
        self.started_ns = time.time_ns()

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> dict:
        used = None
        for sig, grace in STOP_ESCALATION:
            try:
                os.killpg(self.proc.pid, sig)
            except ProcessLookupError:
                break
            used = sig.name
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                self.proc.poll()  # reap the leader: a zombie still counts as a group member
                try:
                    os.killpg(self.proc.pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                continue
            break
        try:
            code = self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            code = None
        self.log.close()
        return {"signal": used, "exit_code": code, "stopped_wall_ns": time.time_ns()}


class ClockWatch(threading.Thread):
    """Logs steps of the wall clock against the monotonic clock while a recording runs.

    Recorder arrival times are wall-clock times; on the WSL2 reference machine
    systemd-timesyncd steps that clock forward ~1.25 s every 32 s, which would otherwise read as a
    simulator freeze in check (b)."""

    def __init__(
        self,
        every_s: float = 0.01,
        min_step_s: float = 0.05,
        wall: Callable[[], int] = time.time_ns,
        mono: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        super().__init__(daemon=True)
        self.every_s, self.min_step_ns = every_s, int(min_step_s * 1e9)
        self.wall, self.mono = wall, mono
        self.steps: list[checks.ClockStep] = []
        self.halt = threading.Event()

    def run(self) -> None:
        prev_wall = self.wall()
        prev_off = prev_wall - self.mono()
        while not self.halt.wait(self.every_s):
            wall = self.wall()
            off = wall - self.mono()
            delta = off - prev_off
            if abs(delta) >= self.min_step_ns:
                self.steps.append(checks.ClockStep(prev_wall, delta, wall - off))
            prev_wall, prev_off = wall, off

    def stop(self) -> list[dict]:
        self.halt.set()
        self.join(timeout=1)
        return [step.as_dict() for step in self.steps]


class Timeline:
    """Incrementally reads the executor scenario's timeline.jsonl (vehicle state ~2 Hz)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pos = 0
        self.samples: list[dict] = []

    def poll(self) -> list[dict]:
        if not self.path.exists():
            return self.samples
        with self.path.open() as f:
            f.seek(self.pos)
            while True:
                line = f.readline()
                if not line.endswith("\n"):
                    break  # incomplete last line: read it next time
                self.pos = f.tell()
                try:
                    self.samples.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return self.samples


def landed_after_flight(samples: list[dict], since_ns: int) -> float | None:
    """Wall time (s) the vehicle was first seen landed and disarmed after being armed."""

    armed_seen = False
    for s in samples:
        if s.get("wall", 0) * NS < since_ns or "armed" not in s:
            continue
        if s["armed"]:
            armed_seen = True
        elif armed_seen and s.get("landed"):
            return s["wall"]
    return None


def bytes_under(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except FileNotFoundError:
            continue
    return total


def find_ulogs(run: Path, since_ns: int) -> list[Path]:
    """PX4 ulogs written since ``since_ns``: originals in px4-rootfs/log, else the run's copies."""

    found: dict[str, Path] = {}
    for path in sorted((run / "px4-rootfs" / "log").rglob("*.ulg")):
        found[path.name] = path
    for path in sorted((run / "ulog").glob("*.ulg")):
        found.setdefault(path.name, path)
    return [p for p in found.values() if p.stat().st_mtime_ns >= since_ns - 2 * NS]


def arrivals(path_or_archive: Path, topic: str, stamp_kind: str = "header") -> list:
    from . import cdr

    out = []
    for path in sorted(Path(path_or_archive).glob("*.mcap")):
        try:
            for msg in McapReader(path).messages():
                if msg.channel.topic == topic:
                    out.append(
                        checks.Arrival(
                            msg.log_time, cdr.stamp_ns(msg.data, stamp_kind), msg.publish_time
                        )
                    )
        except (McapError, ValueError):
            break  # keep what was readable: the sentinel is diagnostic only
    return out


def assess(archive: Path, attempt: dict, run: Path, thresholds: dict) -> dict:
    """Integrity plus checks (a)-(c); returns the completed attempt result."""

    window = attempt["capture_window"]
    start, stop = window["start_wall_ns"], window["stop_request_wall_ns"]
    flight = attempt["flight"]
    integrity = arc.verify(archive)
    integrity.pop("recording", None)
    samples = Timeline(run / "timeline.jsonl").poll()
    index = arc.read_index(archive) if (archive / "index.jsonl").exists() else []
    imu = [checks.Arrival(e.recv_ns, e.stamp_ns, e.pub_ns) for e in index if e.stream == "imu"]
    sentinel = []
    if (archive / "sentinel").exists():
        sentinel = arrivals(archive / "sentinel", attempt["imu_topic"])
    ulogs = []
    for path in find_ulogs(run, start):
        try:
            ulogs.append(assess_ulog(path))
        except (ULogError, OSError, ValueError) as error:
            ulogs.append({"ulog": str(path), "error": str(error)})
    executor = None
    summary_path = run / "summary.json"
    if summary_path.exists():
        try:
            summary = json.loads(summary_path.read_text())
            executor = {
                "result": summary.get("result"),
                "state": (summary.get("final") or {}).get("state"),
                "outcome_detail": (summary.get("final") or {}).get("outcome_detail"),
            }
        except json.JSONDecodeError:
            executor = {"result": "unreadable summary.json"}
    a = checks.flight_check(flight, ulogs, samples, start, stop, executor)
    steps = [checks.ClockStep(**s) for s in attempt.get("clock_steps", [])]
    steady_window = None
    if steps and "start_mono_ns" in window:
        end_wall = attempt["stop"].get("observe_end_wall_ns")
        end_mono = attempt["stop"].get("observe_end_mono_ns")
        steady_window = (
            checks.steady_at(start, window["start_mono_ns"], steps),
            checks.steady_at(stop, window["stop_request_mono_ns"], steps),
            None if end_wall is None else checks.steady_at(end_wall, end_mono, steps),
        )
    b = checks.freeze_check(
        imu,
        start,
        stop,
        thresholds,
        sentinel or None,
        attempt["stop"].get("observe_end_wall_ns"),
        steps,
        steady_window,
    )
    c = checks.stop_check(samples, start, stop, flight, thresholds["max_vehicle_state_age_s"])
    c["stop_reason"] = attempt["stop"]["reason"]
    if attempt["stop"]["reason"] in ("size_cap", "recorder_exited", "max_seconds"):
        c["passed"] = False
        c["reason"] = f"stopped by {attempt['stop']['reason']}, not after landing/idle"
    stamps: dict[str, list[int]] = {}
    for e in index:
        stamps.setdefault(e.stream, []).append(e.stamp_ns)
    calibration = json.loads((archive / "calibration.json").read_text())
    reasons = []
    if not integrity["ok"]:
        reasons += [f"integrity: {r['code']}: {r['detail']}" for r in integrity["refusals"]]
    for name, check in (("a", a), ("b", b), ("c", c)):
        if not check["passed"]:
            detail = check.get("reasons") or [check.get("reason", "failed")]
            reasons += [f"({name}) {d}" for d in detail]
    side = attempt.get("truth_sidecar")
    if side is not None and side.get("status") != "written":
        reasons.append(f"(truth) the requested true path was not written: {side.get('reason')}")
    return attempt | {
        "thresholds": thresholds,
        "checks": {
            "integrity": integrity,
            "a_flight_outcome_and_failsafes": a,
            "b_no_simulator_freeze": b,
            "c_stopped_after_landing_or_idle": c,
        },
        "streams": checks.stream_diagnostics(stamps, calibration),
        "verdict": "accepted" if not reasons else "failed",
        "reasons": reasons,
        "manifest_sha256": arc.sha256_file(archive / "manifest.json")
        if (archive / "manifest.json").exists()
        else None,
        "limits": report.LIMITS,
    }


def record(
    opts: Options,
    inputs: Inputs,
    command: CommandFactory = ros2_bag_record,
    stop_flag: Callable[[], bool] = lambda: False,
    topic_lister: Callable[[], set[str]] = ros2_topics,
) -> dict:
    archive = opts.archive
    if archive.exists():
        raise FileExistsError(f"{archive} exists; a recording is never overwritten")
    if opts.flight not in ("dispatched", "none"):
        raise ValueError("flight must be 'dispatched' or 'none'")
    if opts.stop_after_landing and opts.flight != "dispatched":
        raise ValueError("--stop-after-landing needs --flight dispatched")
    if not opts.stop_after_landing and opts.seconds is None:
        raise ValueError("give --seconds or --stop-after-landing")
    if opts.with_truth:
        if opts.flight != "dispatched":
            raise ValueError("--with-truth needs --flight dispatched (it reads the flight log)")
        try:
            side = truth_sidecar.sidecar_dir(archive, opts.truth_root)
        except truth_sidecar.TruthError as error:
            raise ValueError(str(error)) from error
        if side.exists():
            raise FileExistsError(f"{side} exists; a sidecar is never overwritten")
    calibration_path = opts.calibration or opts.run / "calibration.json"
    if not calibration_path.exists():
        raise arc.Refused([arc.refusal("calibration_missing", f"{calibration_path} not found")])
    calibration = json.loads(calibration_path.read_text())
    if problems := check_against_calibration(inputs, calibration):
        raise arc.Refused([arc.refusal("calibration_mismatch", p) for p in problems])
    required = {s.topic for s in inputs.streams if s.required}
    waited = 0.0
    if opts.wait_for_topics_s > 0:
        # The capture window starts once the rig is publishing, not while PX4/Gazebo boot.
        t_wait = time.monotonic()
        while not required <= topic_lister():
            if stop_flag() or time.monotonic() - t_wait > opts.wait_for_topics_s:
                missing = sorted(required - topic_lister())
                raise arc.Refused(
                    [arc.refusal("missing_required_input", f"topics never appeared: {missing}")]
                )
            time.sleep(1.0)
        waited = round(time.monotonic() - t_wait, 3)
    recording_id = str(uuid.uuid4())
    attempt_id = str(uuid.uuid4())
    if opts.storage != "disk":
        raise ValueError("storage must be 'disk': RAM capture exhausted WSL's memory (2026-12-05)")
    cap, space = size_cap(archive.parent, opts)
    if cap < MIN_CAP_BYTES:
        raise arc.Refused(
            [
                arc.refusal(
                    "insufficient_space",
                    f"size cap {cap / 1e9:.2f} GB is below {MIN_CAP_BYTES / 1e9:.2f} GB: {space} "
                    f"(host reserve {HOST_RESERVE_BYTES / 1e9:.0f} GB)",
                )
            ]
        )
    archive.mkdir(parents=True)
    (archive / "logs").mkdir()
    shutil.copy2(calibration_path, archive / "calibration.json")
    bag = archive / "bag"
    topics = inputs.topics()
    imu_topic = next(s.topic for s in inputs.streams if s.stream == "imu")
    clock_topic = next(s.topic for s in inputs.streams if s.role == "clock")
    timeline = Timeline(opts.run / "timeline.jsonl")
    clock_watch = ClockWatch()
    clock_watch.start()
    launch_ns, launch_mono = time.time_ns(), time.monotonic_ns()
    started_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    main = Process(command(bag, topics), archive / "logs" / "recorder.log")
    sentinel = None
    if opts.sentinel:
        sentinel = Process(
            command(archive / "sentinel", [clock_topic, imu_topic]),
            archive / "logs" / "sentinel.log",
        )
    reason = None
    landed_wall = None
    t0 = time.monotonic()
    while reason is None:
        time.sleep(opts.poll_s)
        elapsed = time.monotonic() - t0
        if stop_flag():
            reason = "signal"
        elif not main.alive():
            reason = "recorder_exited"
        elif bag.exists() and bytes_under(bag) >= cap:
            reason = "size_cap"
        elif opts.seconds is not None and elapsed >= opts.seconds:
            reason = "seconds"
        elif opts.stop_after_landing:
            landed_wall = landed_after_flight(timeline.poll(), launch_ns)
            if landed_wall is not None and time.time() - landed_wall >= opts.after_landing_s:
                reason = "landed_and_disarmed"
            elif elapsed >= opts.max_seconds:
                reason = "max_seconds"
        elif elapsed >= opts.max_seconds:
            reason = "max_seconds"
    stop_ns, stop_mono = time.time_ns(), time.monotonic_ns()
    main_stop = main.stop()
    sentinel_stop = None
    observe_end_ns = observe_end_mono = None
    if sentinel is not None:
        deadline = time.monotonic() + opts.post_stop_observe_s
        while time.monotonic() < deadline and sentinel.alive():
            time.sleep(opts.poll_s)
        observe_end_ns, observe_end_mono = time.time_ns(), time.monotonic_ns()
        sentinel_stop = sentinel.stop()
    clock_steps = clock_watch.stop()
    storage = {
        "mode": "disk",
        "compression": COMPRESSION_PRESET,
        "bag_bytes": bytes_under(bag) if bag.exists() else 0,
        "size_cap_bytes": cap,
        "free_space_at_start": space,
    }
    recording = {
        "recording_id": recording_id,
        "kind": opts.kind,
        "label": opts.label,
        "created_utc": started_utc,
        "source": {
            "run_dir": str(opts.run),
            "env": arc.read_env_txt(opts.run),
            "flight": opts.flight,
        },
        "recorder": {
            "command": main.cmd,
            "sentinel_command": sentinel.cmd if sentinel else None,
            "ros_distro": os.environ.get("ROS_DISTRO"),
            "rmw": os.environ.get("RMW_IMPLEMENTATION"),
            "fastdds_transports": os.environ.get("FASTDDS_BUILTIN_TRANSPORTS"),
            "ros_domain_id": os.environ.get("ROS_DOMAIN_ID", "0"),
        },
        "storage": storage,
        "capture_window": {
            "start_wall_ns": launch_ns,
            "stop_request_wall_ns": stop_ns,
            "start_mono_ns": launch_mono,
            "stop_request_mono_ns": stop_mono,
        },
    }
    attempt = {
        "schema": "argus-raw-record-attempt/v1",
        "attempt_id": attempt_id,
        "recording_id": recording_id,
        "kind": opts.kind,
        "label": opts.label,
        "flight": opts.flight,
        "started_utc": started_utc,
        "capture_window": recording["capture_window"],
        "stop": {
            "reason": reason,
            "landed_and_disarmed_wall": landed_wall,
            "recorder": main_stop,
            "sentinel": sentinel_stop,
            "post_stop_observe_s": opts.post_stop_observe_s if sentinel else 0,
            "observe_end_wall_ns": observe_end_ns,
            "observe_end_mono_ns": observe_end_mono,
        },
        "imu_topic": imu_topic,
        "clock_steps": clock_steps,
        "waited_for_topics_s": waited,
        "storage": storage,
    }
    if not (archive / "bag").exists():
        (archive / "bag").mkdir()
    truth_sha = None
    if opts.with_truth:
        try:
            side = truth_sidecar.write(
                archive, recording_id, find_ulogs(opts.run, launch_ns), opts.truth_root
            )
            truth_sha = side["sha256"]
        except (truth_sidecar.TruthError, OSError, ValueError) as error:
            side = {"status": "failed", "reason": str(error)}
        attempt["truth_sidecar"] = side
    try:
        arc.seal(archive, recording, inputs, evaluator_truth_sha256=truth_sha)
        sealed = {"refusals": []}
    except arc.Refused as error:
        sealed = {"refusals": error.refusals}
    attempt["seal"] = sealed
    attempt["sealed_wall_ns"] = time.time_ns()
    result = assess(archive, attempt, opts.run, opts.thresholds)
    write_attempt(archive, result)
    return result


def write_attempt(archive: Path, result: dict) -> None:
    arc.write_json(archive / "record-attempt.json", result)
    (archive / "record-attempt.md").write_text(report.record_markdown(result))
