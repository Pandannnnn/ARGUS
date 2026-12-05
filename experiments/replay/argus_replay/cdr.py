"""Read the few ROS 2 CDR fields the replay needs, straight from serialized payloads.

Payloads are never re-serialized: replay publishes the recorded bytes. These readers only pull
source timestamps, frame IDs and the image/camera-info fields used by the integrity checks, so the
tooling works without ROS. Layout: 4-byte encapsulation header, then fields aligned to their size
relative to the end of that header (XCDR1, little endian, as Fast DDS writes for ROS 2).
"""

from __future__ import annotations

import struct

CDR_LE = b"\x00\x01"


class CdrError(ValueError):
    pass


class Cursor:
    def __init__(self, data: bytes) -> None:
        if len(data) < 4:
            raise CdrError("payload shorter than its encapsulation header")
        if data[:2] != CDR_LE:
            raise CdrError(f"unsupported CDR encapsulation {data[:2].hex()}")
        self.data = data
        self.pos = 4

    def align(self, n: int) -> None:
        rel = self.pos - 4
        self.pos += (-rel) % n

    def _unpack(self, fmt: str, size: int):
        self.align(size)
        if self.pos + size > len(self.data):
            raise CdrError("payload ends inside a field")
        (value,) = struct.unpack_from("<" + fmt, self.data, self.pos)
        self.pos += size
        return value

    def i32(self) -> int:
        return self._unpack("i", 4)

    def u32(self) -> int:
        return self._unpack("I", 4)

    def u64(self) -> int:
        return self._unpack("Q", 8)

    def f64(self) -> float:
        return self._unpack("d", 8)

    def u8(self) -> int:
        return self._unpack("B", 1)

    def string(self) -> str:
        n = self.u32()
        if n == 0 or self.pos + n > len(self.data):
            raise CdrError("bad string length")
        raw = self.data[self.pos : self.pos + n - 1]  # length includes the terminating NUL
        self.pos += n
        return raw.decode("utf-8")

    def f64_array(self, n: int) -> list[float]:
        return [self.f64() for _ in range(n)]

    def f64_seq(self) -> list[float]:
        return self.f64_array(self.u32())

    def time_ns(self) -> int:
        sec = self.i32()
        nanosec = self.u32()
        return sec * 1_000_000_000 + nanosec


def header(data: bytes) -> tuple[int, str]:
    """std_msgs/Header at the start of the message: (stamp ns, frame_id)."""

    cur = Cursor(data)
    stamp = cur.time_ns()
    return stamp, cur.string()


def stamp_ns(data: bytes, kind: str) -> int:
    """The source timestamp of a payload, by the stream's declared stamp kind."""

    if kind in ("header", "clock"):
        return Cursor(data).time_ns()  # Header.stamp / Clock.clock are the first field
    if kind == "px4_timestamp_us":
        return Cursor(data).u64() * 1000  # px4_msgs: uint64 timestamp (µs) is the first field
    raise CdrError(f"unknown stamp kind {kind!r}")


def image_info(data: bytes) -> dict:
    """sensor_msgs/Image without its pixel data."""

    cur = Cursor(data)
    stamp = cur.time_ns()
    frame_id = cur.string()
    height = cur.u32()
    width = cur.u32()
    encoding = cur.string()
    cur.u8()  # is_bigendian
    step = cur.u32()
    size = cur.u32()
    return {
        "stamp_ns": stamp,
        "frame_id": frame_id,
        "height": height,
        "width": width,
        "encoding": encoding,
        "step": step,
        "data_bytes": size,
    }


def camera_info(data: bytes) -> dict:
    """sensor_msgs/CameraInfo: size, distortion and K."""

    cur = Cursor(data)
    stamp = cur.time_ns()
    frame_id = cur.string()
    height = cur.u32()
    width = cur.u32()
    model = cur.string()
    d = cur.f64_seq()
    k = cur.f64_array(9)
    return {
        "stamp_ns": stamp,
        "frame_id": frame_id,
        "height": height,
        "width": width,
        "distortion_model": model,
        "d": d,
        "k": k,
    }


# --- encoders, for controlled tests and synthetic recordings ---------------------------------


class Builder:
    def __init__(self) -> None:
        self.buf = bytearray(b"\x00\x01\x00\x00")

    def align(self, n: int) -> None:
        rel = len(self.buf) - 4
        self.buf += b"\x00" * ((-rel) % n)

    def pack(self, fmt: str, size: int, value) -> Builder:
        self.align(size)
        self.buf += struct.pack("<" + fmt, value)
        return self

    def time(self, ns: int) -> Builder:
        return self.pack("i", 4, ns // 1_000_000_000).pack("I", 4, ns % 1_000_000_000)

    def string(self, s: str) -> Builder:
        raw = s.encode() + b"\x00"
        self.pack("I", 4, len(raw))
        self.buf += raw
        return self

    def raw(self, b: bytes) -> Builder:
        self.buf += b
        return self

    def done(self) -> bytes:
        return bytes(self.buf)


def encode_image(stamp: int, frame_id: str, width: int, height: int, pixels: bytes) -> bytes:
    b = Builder().time(stamp).string(frame_id).pack("I", 4, height).pack("I", 4, width)
    b.string("rgb8").pack("B", 1, 0).pack("I", 4, width * 3).pack("I", 4, len(pixels))
    return b.raw(pixels).done()


def encode_camera_info(stamp: int, frame_id: str, width: int, height: int, k: list[float]) -> bytes:
    b = Builder().time(stamp).string(frame_id).pack("I", 4, height).pack("I", 4, width)
    b.string("plumb_bob").pack("I", 4, 5)
    for v in [0.0] * 5 + list(k):
        b.pack("d", 8, v)
    return b.done()


def encode_imu(stamp: int, frame_id: str, values: list[float] | None = None) -> bytes:
    b = Builder().time(stamp).string(frame_id)
    for v in values or [0.0] * 37:
        b.pack("d", 8, v)
    return b.done()


def encode_clock(stamp: int) -> bytes:
    return Builder().time(stamp).done()
