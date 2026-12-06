"""Check (a): the flight outcome and PX4 failsafes, read from PX4 ulogs (standard library only).

A small reader for the ULog format (https://docs.px4.io/main/en/dev_log/ulog_file_format.html)
that decodes only the topics the check needs, and ``assess_ulog``, which turns one flight log into
the outcome and failsafe evidence recorded in an attempt result.

What counts as a PX4 failsafe: ``vehicle_status.failsafe`` true at any time while armed, or a
flight termination. ``failsafe_flags`` explains it: the flags that were set while the failsafe was
active, and every flag that rose while armed (some rise for benign reasons, e.g. the offboard
signal once the executor hands over to AUTO_LAND, so they are evidence, not the verdict).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

MAGIC = b"ULog\x01\x12\x35"

BASIC = {
    "int8_t": ("b", 1),
    "uint8_t": ("B", 1),
    "int16_t": ("h", 2),
    "uint16_t": ("H", 2),
    "int32_t": ("i", 4),
    "uint32_t": ("I", 4),
    "int64_t": ("q", 8),
    "uint64_t": ("Q", 8),
    "float": ("f", 4),
    "double": ("d", 8),
    "bool": ("?", 1),
    "char": ("c", 1),
}

ARMED = 2  # vehicle_status.arming_state: 1 disarmed, 2 armed
NAV_TERMINATION = 13  # vehicle_status.nav_state NAVIGATION_STATE_TERMINATION (PX4 v1.17)
NAV_STATES = {
    0: "MANUAL",
    1: "ALTCTL",
    2: "POSCTL",
    3: "AUTO_MISSION",
    4: "AUTO_LOITER",
    5: "AUTO_RTL",
    10: "ACRO",
    12: "DESCEND",
    13: "TERMINATION",
    14: "OFFBOARD",
    15: "STAB",
    17: "AUTO_TAKEOFF",
    18: "AUTO_LAND",
    19: "AUTO_FOLLOW_TARGET",
    20: "AUTO_PRECLAND",
    21: "ORBIT",
    22: "AUTO_VTOL_TAKEOFF",
}

NEEDED = ("vehicle_status", "failsafe_flags", "vehicle_land_detected")


class ULogError(Exception):
    pass


@dataclass
class ULog:
    start_us: int
    formats: dict[str, list[tuple[str, str]]]
    data: dict[str, list[dict]] = field(default_factory=dict)
    logged: list[tuple[int, int, str]] = field(default_factory=list)  # (timestamp, level, text)
    dropouts_ms: int = 0
    appended_data_ignored: bool = False


def _parse_format(text: str) -> tuple[str, list[tuple[str, str]]]:
    name, _, body = text.partition(":")
    fields = []
    for item in body.split(";"):
        if item:
            ftype, _, fname = item.rpartition(" ")
            fields.append((ftype, fname))
    return name, fields


class _Decoder:
    def __init__(self, formats: dict[str, list[tuple[str, str]]]) -> None:
        self.formats = formats

    def decode(self, name: str, buf: bytes, pos: int = 0) -> tuple[dict, int]:
        out: dict = {}
        for ftype, fname in self.formats[name]:
            if fname.startswith("_padding") and pos >= len(buf):
                break  # PX4's logger drops trailing padding from each data message
            count = 1
            if ftype.endswith("]"):
                ftype, _, n = ftype[:-1].partition("[")
                count = int(n)
            values = []
            for _ in range(count):
                if ftype in BASIC:
                    code, size = BASIC[ftype]
                    if pos + size > len(buf) and fname.startswith("_padding"):
                        pos = len(buf)
                        break
                    if pos + size > len(buf):
                        raise ULogError(f"{name}.{fname} runs past its message")
                    (v,) = struct.unpack_from("<" + code, buf, pos)
                    pos += size
                elif ftype in self.formats:
                    v, pos = self.decode(ftype, buf, pos)
                else:
                    raise ULogError(f"unknown field type {ftype}")
                values.append(v)
            if fname.startswith("_padding"):
                continue
            if ftype == "char":
                out[fname] = b"".join(values).split(b"\x00", 1)[0].decode("utf-8", "replace")
            else:
                out[fname] = values[0] if count == 1 and "[" not in fname else values
        return out, pos


def read_ulog(path: Path, topics: tuple[str, ...] = NEEDED) -> ULog:
    raw = Path(path).read_bytes()
    if raw[:7] != MAGIC:
        raise ULogError(f"{path} is not a ULog file")
    (start_us,) = struct.unpack_from("<Q", raw, 8)
    log = ULog(start_us=start_us, formats={})
    subscriptions: dict[int, str] = {}
    pos = 16
    end = len(raw)
    while pos + 3 <= end:
        size, mtype = struct.unpack_from("<HB", raw, pos)
        body_start = pos + 3
        body_end = body_start + size
        if body_end > end:
            break  # a log cut short at power-off/kill: keep what is complete
        body = raw[body_start:body_end]
        t = chr(mtype)
        if t == "B":
            incompat = body[8:16]
            appended = struct.unpack_from("<3Q", body, 16)
            if incompat[0] & ~1 or any(incompat[1:]):
                raise ULogError("unknown incompatible ULog flags")
            if incompat[0] & 1 and appended[0]:
                end = min(end, appended[0])
                log.appended_data_ignored = True
        elif t == "F":
            name, fields = _parse_format(body.decode("ascii"))
            log.formats[name] = fields
        elif t == "A":
            multi_id, msg_id = struct.unpack_from("<BH", body, 0)
            name = body[3:].decode("ascii")
            if multi_id == 0:
                subscriptions[msg_id] = name
        elif t == "D":
            (msg_id,) = struct.unpack_from("<H", body, 0)
            name = subscriptions.get(msg_id)
            if name in topics:
                decoded, _ = _Decoder(log.formats).decode(name, body, 2)
                log.data.setdefault(name, []).append(decoded)
        elif t == "L":
            level = body[0]
            (ts,) = struct.unpack_from("<Q", body, 1)
            log.logged.append((ts, level, body[9:].decode("utf-8", "replace")))
        elif t == "C":
            level = body[0]
            (ts,) = struct.unpack_from("<Q", body, 3)
            log.logged.append((ts, level, body[11:].decode("utf-8", "replace")))
        elif t == "O":
            log.dropouts_ms += struct.unpack_from("<H", body, 0)[0]
        pos = body_end
    return log


FLAG_SKIP = {"timestamp", "battery_warning"}
FLAG_WINDOW_US = 1_000_000
"""Flags up to 1 s before the first failsafe sample count as its cause (both topics are ~1-5 Hz)."""


def _flags(sample: dict) -> set[str]:
    return {
        k
        for k, v in sample.items()
        if k not in FLAG_SKIP and not k.startswith("mode_req_") and v is True
    }


def assess_ulog(path: Path) -> dict:
    """Flight outcome and failsafe evidence from one PX4 ulog."""

    log = read_ulog(path)
    status = log.data.get("vehicle_status", [])
    flags = log.data.get("failsafe_flags", [])
    land = log.data.get("vehicle_land_detected", [])
    armed = [s for s in status if s.get("arming_state") == ARMED]
    failsafe_samples = [s for s in armed if s.get("failsafe")]
    termination = any(s.get("nav_state") == NAV_TERMINATION for s in status)
    nav_history: list[str] = []
    for s in status:
        state = NAV_STATES.get(s.get("nav_state"), str(s.get("nav_state")))
        if not nav_history or nav_history[-1] != state:
            nav_history.append(state)
    first_armed = armed[0]["timestamp"] if armed else None
    last_armed = armed[-1]["timestamp"] if armed else None

    def during(sample: dict) -> bool:
        return first_armed is not None and first_armed <= sample["timestamp"] <= last_armed

    armed_flags = [f for f in flags if during(f)]
    baseline = _flags(armed_flags[0]) if armed_flags else set()
    raised = sorted({name for f in armed_flags for name in _flags(f)} - baseline)
    failsafe_times = [s["timestamp"] for s in failsafe_samples]
    active_flags = sorted(
        {
            name
            for f in flags
            if failsafe_times
            and failsafe_times[0] - FLAG_WINDOW_US <= f["timestamp"] <= failsafe_times[-1]
            for name in _flags(f)
        }
        - baseline
    )
    battery_warning = max((f.get("battery_warning", 0) for f in armed_flags), default=0)
    airborne = any(not s.get("landed", True) for s in land if during(s))
    final_status = status[-1] if status else {}
    final_land = land[-1] if land else {}
    failsafe_text = [
        text
        for _, _, text in log.logged
        if "failsafe" in text.lower() or "terminat" in text.lower()
    ]
    failsafe = bool(failsafe_samples) or termination
    return {
        "ulog": str(path),
        "flight": bool(armed),
        "airborne": airborne,
        "armed_s": round((last_armed - first_armed) / 1e6, 3) if armed else 0.0,
        "failsafe": failsafe,
        "failsafe_active_s": round((failsafe_times[-1] - failsafe_times[0]) / 1e6, 3)
        if failsafe_times
        else 0.0,
        "flight_termination": termination,
        "flags_during_failsafe": active_flags,
        "flags_raised_while_armed": raised,
        "flags_set_at_arming": sorted(baseline),
        "battery_warning_max": battery_warning,
        "nav_states": nav_history,
        "ended_disarmed": final_status.get("arming_state") not in (None, ARMED),
        "ended_landed": bool(final_land.get("landed")) if final_land else None,
        "failsafe_messages": failsafe_text[:20],
        "dropouts_ms": log.dropouts_ms,
        "samples": {k: len(v) for k, v in log.data.items()},
    }
