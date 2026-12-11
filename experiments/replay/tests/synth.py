"""Synthetic recordings, ulogs and runs for the M5-REP01 controlled tests (no ROS, no simulator)."""

from __future__ import annotations

import json
import shutil
import struct
import time
from pathlib import Path

from argus_replay import cdr
from argus_replay.mcap import McapWriter

ROOT = Path(__file__).resolve().parents[3]
CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"
CAL = json.loads(CALIBRATION.read_text())
TOPICS = CAL["topics"]
FRAMES = CAL["frames"]
K = [320.0, 0.0, 320.0, 0.0, 320.0, 240.0, 0.0, 0.0, 1.0]
TYPES = {
    TOPICS["left_image"]: "sensor_msgs/msg/Image",
    TOPICS["right_image"]: "sensor_msgs/msg/Image",
    TOPICS["left_camera_info"]: "sensor_msgs/msg/CameraInfo",
    TOPICS["right_camera_info"]: "sensor_msgs/msg/CameraInfo",
    TOPICS["imu"]: "sensor_msgs/msg/Imu",
    "/clock": "rosgraph_msgs/msg/Clock",
}
NS = 1_000_000_000


def messages_at(sim_ns: int, step_ns: int, k: list[float] = K, topics: set | None = None):
    """The messages a stereo rig publishes in the 4 ms physics step ending at ``sim_ns``."""

    out = []
    want = topics or set(TYPES)

    def crosses(period_ms: int) -> bool:
        period = period_ms * 10**6
        return sim_ns // period != (sim_ns - step_ns) // period

    if crosses(50):
        pixels = bytes((sim_ns // 10**6 + i) % 256 for i in range(4 * 3 * 3))
        for side in ("left", "right"):
            if TOPICS[f"{side}_image"] in want:
                out.append(
                    (
                        TOPICS[f"{side}_image"],
                        cdr.encode_image(sim_ns, FRAMES[side], 4, 3, pixels),
                    )
                )
            if TOPICS[f"{side}_camera_info"] in want:
                out.append(
                    (
                        TOPICS[f"{side}_camera_info"],
                        cdr.encode_camera_info(sim_ns, FRAMES[side], 640, 480, k),
                    )
                )
    if crosses(5) and TOPICS["imu"] in want:
        out.append((TOPICS["imu"], cdr.encode_imu(sim_ns, FRAMES["imu"], [sim_ns / 1e9] * 37)))
    if crosses(10) and "/clock" in want:
        out.append(("/clock", cdr.encode_clock(sim_ns)))
    return out


def write_bag(
    bag: Path,
    seconds: float = 2.0,
    start_wall_ns: int = 1_800_000_000 * NS,
    sim0_ns: int = 20 * NS,
    pause: tuple[float, float] | None = None,
    rtf: float = 1.0,
    drop_topics: tuple[str, ...] = (),
    extra_topics: dict[str, str] | None = None,
    k: list[float] = K,
    metadata: bool = True,
) -> Path:
    """A finished rosbag2-like MCAP bag. ``pause`` = (at_s, for_s) of wall time with no messages."""

    bag.mkdir(parents=True)
    step = 4 * 10**6
    with McapWriter(bag / "bag_0.mcap", chunk_bytes=64 * 1024) as w:
        channels = {}
        sim = sim0_ns
        wall = start_wall_ns
        end = start_wall_ns + int(seconds * NS)
        while wall < end:
            sim += step
            wall += int(step / rtf)
            if pause and start_wall_ns + pause[0] * NS <= wall < start_wall_ns + sum(pause) * NS:
                wall = start_wall_ns + int(sum(pause) * NS)
            for topic, data in messages_at(sim, step, k):
                if topic in drop_topics:
                    continue
                if topic not in channels:
                    channels[topic] = w.channel(topic, TYPES[topic])
                w.message(channels[topic], wall + 200_000, data, publish_time=wall)
            for topic, schema in (extra_topics or {}).items():
                if topic not in channels:
                    channels[topic] = w.channel(topic, schema)
                w.message(channels[topic], wall, cdr.encode_clock(sim), publish_time=wall)
    if metadata:
        (bag / "metadata.yaml").write_text("rosbag2_bagfile_information:\n  version: 9\n")
    return bag


def make_archive(root: Path, name: str = "rec", accepted: bool = True, **bag) -> Path:
    """A sealed archive with a record-attempt verdict, without running the recorder."""

    from argus_replay import archive as arc
    from argus_replay import inputs

    archive = root / name
    archive.mkdir(parents=True)
    shutil.copy2(CALIBRATION, archive / "calibration.json")
    write_bag(archive / "bag", **bag)
    recording = {
        "recording_id": f"rec-{name}",
        "kind": "development",
        "label": "synthetic",
        "created_utc": "2026-12-05T00:00:00Z",
        "source": {"run_dir": None, "env": {}, "flight": "none"},
        "recorder": {"command": ["synthetic"]},
        "storage": {"mode": "disk"},
        "capture_window": {"start_wall_ns": 0, "stop_request_wall_ns": 0},
    }
    try:
        arc.seal(archive, recording, inputs.load())
    except arc.Refused:
        pass
    arc.write_json(
        archive / "record-attempt.json",
        {"attempt_id": "synthetic", "verdict": "accepted" if accepted else "failed", "reasons": []},
    )
    return archive


# --- ULog -------------------------------------------------------------------------------------

STATUS_FORMAT = "vehicle_status:uint64_t timestamp;uint8_t arming_state;uint8_t nav_state;bool failsafe;uint8_t[5] _padding0;"
FLAGS_FORMAT = (
    "failsafe_flags:uint64_t timestamp;uint32_t mode_req_offboard_signal;bool auto_mission_missing;"
    "bool offboard_control_signal_lost;bool gcs_connection_lost;bool fd_critical_failure;"
    "uint8_t battery_warning;uint8_t[3] _padding0;"
)
LAND_FORMAT = "vehicle_land_detected:uint64_t timestamp;bool landed;uint8_t[7] _padding0;"


def _msg(kind: str, body: bytes) -> bytes:
    return struct.pack("<HB", len(body), ord(kind)) + body


def write_ulog(
    path: Path,
    flight: bool = True,
    failsafe_at: float | None = None,
    terminate: bool = False,
    seconds: float = 30.0,
    trim_padding: bool = True,
) -> Path:
    """A minimal PX4-like ulog of a flight: arm, take off, land, disarm (1 Hz samples)."""

    out = bytearray(b"ULog\x01\x12\x35\x01" + struct.pack("<Q", 0))
    out += _msg("B", bytes(40))
    for fmt in (STATUS_FORMAT, FLAGS_FORMAT, LAND_FORMAT):
        out += _msg("F", fmt.encode())
    for msg_id, name in enumerate(("vehicle_status", "failsafe_flags", "vehicle_land_detected")):
        out += _msg("A", struct.pack("<BH", 0, msg_id) + name.encode())

    def data(msg_id: int, payload: bytes, padding: int) -> bytes:
        if not trim_padding:
            payload += bytes(padding)
        return _msg("D", struct.pack("<H", msg_id) + payload)

    for i in range(int(seconds)):
        t = (i + 1) * 1_000_000
        armed = flight and 2 <= i <= seconds - 3
        airborne = flight and 4 <= i <= seconds - 5
        fs = failsafe_at is not None and armed and i >= failsafe_at
        nav = 13 if (fs and terminate) else (5 if fs else (14 if armed else 4))
        out += data(0, struct.pack("<QBB?", t, 2 if armed else 1, nav, fs), 5)
        out += data(
            1,
            struct.pack("<QI????B", t, 0, True, fs or (armed and i > seconds - 4), True, False, 0),
            3,
        )
        out += data(2, struct.pack("<Q?", t, not airborne), 7)
        if fs and i == failsafe_at:
            text = b"[failsafe] Failsafe activated\t"
            out += _msg("L", bytes([3]) + struct.pack("<Q", t) + text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return path


# --- a sitl_executor.sh-like run folder -------------------------------------------------------


def make_run(root: Path) -> Path:
    run = root / "run"
    (run / "px4-rootfs" / "log" / "2026-12-05").mkdir(parents=True)
    shutil.copy2(CALIBRATION, run / "calibration.json")
    (run / "env.txt").write_text("scenario=console\nvehicle=x500_stereo\nargus_commit=synthetic\n")
    return run


def write_timeline(run: Path, samples: list[dict]) -> None:
    with (run / "timeline.jsonl").open("a") as f:
        for s in samples:
            f.write(json.dumps(s) + "\n")


def idle_sample(wall: float | None = None) -> dict:
    return {"wall": wall or time.time(), "armed": False, "landed": True, "mode": "AUTO_LOITER"}


# --- ULog with the simulator's true pose (M2-EVL01, #100) -------------------------------------

TRUTH_FORMATS = {
    "vehicle_local_position_groundtruth": "uint64_t timestamp;uint64_t ref_timestamp;"
    "double ref_lat;double ref_lon;float x;float y;float z;float heading;float ref_alt;"
    "bool xy_global;bool z_global;",
    "vehicle_attitude_groundtruth": "uint64_t timestamp;float[4] q;",
    "vehicle_local_position": "uint64_t timestamp;uint64_t ref_timestamp;double ref_lat;"
    "double ref_lon;float x;float y;float z;float heading;float ref_alt;uint8_t xy_reset_counter;"
    "uint8_t z_reset_counter;bool xy_valid;bool z_valid;bool xy_global;bool z_global;",
    "vehicle_attitude": "uint64_t timestamp;float[4] q;",
}
SIM_REF = (47.397971, 8.546164, 0.25)  # the simulator's geodetic reference (first NavSat fix)


def write_truth_ulog(
    path: Path,
    pose_at,
    t0_s: float,
    t1_s: float,
    rate_hz: float = 50.0,
    px4_error_ned=(0.0, 0.0, 0.0),
    px4_origin_offset_ned=(0.0, 0.0, 0.0),
    with_truth: bool = True,
) -> Path:
    """A flight log with check (a)'s topics and the four pose topics of a SITL flight log.

    ``pose_at(t_s)`` → (NED position in Gazebo's world, (w, x, y, z) FRD-in-NED attitude).
    PX4's estimate is the true pose plus ``px4_error_ned``, in a local frame whose origin lies
    ``px4_origin_offset_ned`` from the world origin (expressed through its geodetic reference).
    """

    import math

    out = bytearray(b"ULog\x01\x12\x35\x01" + struct.pack("<Q", 0))
    out += _msg("B", bytes(40))
    names = ["vehicle_status", "failsafe_flags", "vehicle_land_detected"]
    formats = [STATUS_FORMAT, FLAGS_FORMAT, LAND_FORMAT]
    topics = (
        TRUTH_FORMATS
        if with_truth
        else {k: v for k, v in TRUTH_FORMATS.items() if "groundtruth" not in k}
    )
    for name, body in topics.items():
        names.append(name)
        formats.append(f"{name}:{body}")
    for fmt in formats:
        out += _msg("F", fmt.encode())
    for msg_id, name in enumerate(names):
        out += _msg("A", struct.pack("<BH", 0, msg_id) + name.encode())
    ids = {n: i for i, n in enumerate(names)}
    r = 6_371_000.0
    lat0, lon0, alt0 = SIM_REF
    on, oe, od = px4_origin_offset_ned
    px4_lat = lat0 + math.degrees(on / r)
    px4_lon = lon0 + math.degrees(oe / (r * math.cos(math.radians(lat0))))
    px4_alt = alt0 - od
    n = int((t1_s - t0_s) * rate_hz) + 1
    for k in range(n):
        t_s = t0_s + k / rate_hz
        t = round(t_s * 1e6)
        if k % int(rate_hz) == 0:  # check (a): 1 Hz status, armed throughout
            out += _msg(
                "D",
                struct.pack("<H", ids["vehicle_status"]) + struct.pack("<QBB?", t, 2, 14, False),
            )
            out += _msg(
                "D",
                struct.pack("<H", ids["failsafe_flags"])
                + struct.pack("<QI????B", t, 0, True, False, True, False, 0),
            )
            out += _msg(
                "D", struct.pack("<H", ids["vehicle_land_detected"]) + struct.pack("<Q?", t, False)
            )
        (x, y, z), q = pose_at(t_s)
        heading = 2 * math.atan2(q[3], q[0])  # yaw of a level attitude
        if with_truth:
            out += _msg(
                "D",
                struct.pack("<H", ids["vehicle_local_position_groundtruth"])
                + struct.pack(
                    "<QQddfffff??", t, 1_000_000, lat0, lon0, x, y, z, heading, alt0, True, True
                ),
            )
            out += _msg(
                "D",
                struct.pack("<H", ids["vehicle_attitude_groundtruth"]) + struct.pack("<Q4f", t, *q),
            )
        ex, ey, ez = (
            x - on + px4_error_ned[0],
            y - oe + px4_error_ned[1],
            z - od + px4_error_ned[2],
        )
        out += _msg(
            "D",
            struct.pack("<H", ids["vehicle_local_position"])
            + struct.pack(
                "<QQddfffffBB????",
                t,
                2_000_000,
                px4_lat,
                px4_lon,
                ex,
                ey,
                ez,
                heading,
                px4_alt,
                0,
                0,
                True,
                True,
                True,
                True,
            ),
        )
        out += _msg("D", struct.pack("<H", ids["vehicle_attitude"]) + struct.pack("<Q4f", t, *q))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return path
