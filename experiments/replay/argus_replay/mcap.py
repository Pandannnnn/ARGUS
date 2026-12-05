"""A small standard-library MCAP reader and writer for rosbag2 recordings.

rosbag2's MCAP storage (``ros2 bag record -s mcap``) writes uncompressed chunks by default. This
module reads exactly that, validates every CRC the file carries and refuses anything else
explicitly (compressed chunks, a truncated file, a bad magic or a CRC mismatch). It needs no ROS,
so verification, inspection and in-process replay also run in CI and in a plain container.

Each message is returned with the absolute file offset of its payload, so a replay can read a
payload again later without rescanning the file. Format: https://mcap.dev/spec
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAGIC = b"\x89MCAP0\r\n"

OP_HEADER = 0x01
OP_FOOTER = 0x02
OP_SCHEMA = 0x03
OP_CHANNEL = 0x04
OP_MESSAGE = 0x05
OP_CHUNK = 0x06
OP_DATA_END = 0x0F

MAX_RECORD = 1 << 31
"""Refuse a record claiming more than 2 GiB: a corrupt length must not allocate the machine."""


class McapError(Exception):
    """The file is not a complete, intact MCAP recording this reader supports."""


@dataclass(frozen=True)
class Channel:
    id: int
    topic: str
    message_encoding: str
    schema_name: str
    schema_encoding: str
    metadata: dict[str, str]


@dataclass(frozen=True)
class Message:
    channel: Channel
    sequence: int
    log_time: int
    """When the recorder received the message (rosbag2: recorder wall clock, ns)."""
    publish_time: int
    """When the publisher sent it (rosbag2: DDS source timestamp, ns), or 0 if unknown."""
    data: bytes
    data_offset: int
    """Absolute file offset of ``data``."""


class _Cursor:
    def __init__(self, buf: bytes, pos: int = 0) -> None:
        self.buf = buf
        self.pos = pos

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.buf):
            raise McapError("record field runs past its record")
        out = self.buf[self.pos : self.pos + n]
        self.pos += n
        return out

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]

    def string(self) -> str:
        return self.take(self.u32()).decode("utf-8")

    def string_map(self) -> dict[str, str]:
        size = self.u32()
        end = self.pos + size
        out = {}
        while self.pos < end:
            key = self.string()
            out[key] = self.string()
        if self.pos != end:
            raise McapError("map length mismatch")
        return out


class McapReader:
    """Sequentially reads one MCAP file; ``messages()`` validates the whole file as it goes."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.profile = ""
        self.library = ""
        self.schemas: dict[int, tuple[str, str]] = {}
        self.channels: dict[int, Channel] = {}
        self.chunks = 0

    def _channel(self, cur: _Cursor) -> Channel:
        cid = cur.u16()
        schema_id = cur.u16()
        topic = cur.string()
        encoding = cur.string()
        metadata = cur.string_map()
        if schema_id and schema_id not in self.schemas:
            raise McapError(f"channel {topic} names unknown schema {schema_id}")
        name, schema_encoding = self.schemas.get(schema_id, ("", ""))
        return Channel(cid, topic, encoding, name, schema_encoding, metadata)

    def _schema(self, cur: _Cursor) -> None:
        sid = cur.u16()
        name = cur.string()
        encoding = cur.string()
        cur.take(cur.u32())  # schema text: not needed to read raw payloads
        self.schemas[sid] = (name, encoding)

    def _message(self, cur: _Cursor, base: int) -> Message:
        cid = cur.u16()
        seq = cur.u32()
        log_time = cur.u64()
        publish_time = cur.u64()
        if cid not in self.channels:
            raise McapError(f"message on unknown channel {cid}")
        offset = cur.pos
        data = cur.buf[offset:]
        return Message(self.channels[cid], seq, log_time, publish_time, data, base + offset)

    def _records(self, buf: bytes, base: int) -> Iterator[Message]:
        """Records inside one uncompressed chunk; ``base`` is the file offset of ``buf``."""

        pos = 0
        while pos < len(buf):
            if pos + 9 > len(buf):
                raise McapError("chunk ends inside a record header")
            op = buf[pos]
            (length,) = struct.unpack_from("<Q", buf, pos + 1)
            start = pos + 9
            end = start + length
            if end > len(buf):
                raise McapError("chunk record runs past the chunk")
            cur = _Cursor(buf[start:end])
            if op == OP_SCHEMA:
                self._schema(cur)
            elif op == OP_CHANNEL:
                channel = self._channel(cur)
                self.channels[channel.id] = channel
            elif op == OP_MESSAGE:
                yield self._message(cur, base + start)
            pos = end

    def messages(self) -> Iterator[Message]:
        """Every message in file order. Raises McapError on any defect, possibly mid-iteration."""

        with self.path.open("rb") as f:
            yield from self._scan(f)

    def _scan(self, f: BinaryIO) -> Iterator[Message]:
        head = f.read(8)
        if head != MAGIC:
            raise McapError("not an MCAP file (bad leading magic)")
        crc = zlib.crc32(head)
        offset = 8
        saw_header = False
        while True:
            rec_head = f.read(9)
            if len(rec_head) < 9:
                raise McapError("truncated: the data section ends without a DataEnd record")
            op = rec_head[0]
            (length,) = struct.unpack("<Q", rec_head[1:])
            if length > MAX_RECORD:
                raise McapError(f"record at offset {offset} claims {length} bytes")
            content = f.read(length)
            if len(content) < length:
                raise McapError("truncated: a record runs past the end of the file")
            content_offset = offset + 9
            if op == OP_DATA_END:
                (expected,) = struct.unpack_from("<I", content, 0) if length >= 4 else (0,)
                if expected and expected != crc:
                    raise McapError("data section CRC mismatch")
                break
            crc = zlib.crc32(content, zlib.crc32(rec_head, crc))
            cur = _Cursor(content)
            if op == OP_HEADER:
                self.profile = cur.string()
                self.library = cur.string()
                saw_header = True
            elif not saw_header:
                raise McapError("first record is not a Header")
            elif op == OP_SCHEMA:
                self._schema(cur)
            elif op == OP_CHANNEL:
                channel = self._channel(cur)
                self.channels[channel.id] = channel
            elif op == OP_MESSAGE:
                yield self._message(cur, content_offset)
            elif op == OP_CHUNK:
                cur.u64()  # message start time
                cur.u64()  # message end time
                size = cur.u64()
                chunk_crc = cur.u32()
                compression = cur.string()
                records_len = cur.u64()
                records_offset = content_offset + cur.pos
                records = cur.take(records_len)
                if compression:
                    raise McapError(f"compressed chunks ({compression}) are not supported")
                if size != records_len:
                    raise McapError("chunk size mismatch")
                if chunk_crc and zlib.crc32(records) != chunk_crc:
                    raise McapError(f"chunk CRC mismatch at offset {offset}")
                self.chunks += 1
                yield from self._records(records, records_offset)
            # Other records (indexes, attachments, metadata, statistics) carry no messages.
            offset = content_offset + length
        rest = f.read()
        if len(rest) < 8 or rest[-8:] != MAGIC:
            raise McapError("truncated: no closing magic after the data section")


def read_payload(f: BinaryIO, offset: int, length: int) -> bytes:
    f.seek(offset)
    data = f.read(length)
    if len(data) != length:
        raise McapError(f"payload at offset {offset} is truncated")
    return data


class McapWriter:
    """Writes the subset ``McapReader`` reads: uncompressed chunks with CRCs (tests and faults)."""

    def __init__(self, path: Path, chunk_bytes: int = 768 * 1024) -> None:
        self.f = Path(path).open("wb")
        self.crc = 0
        self.chunk = bytearray()
        self.chunk_start: int | None = None
        self.chunk_end = 0
        self.chunk_bytes = chunk_bytes
        self.schemas: dict[str, int] = {}
        self.channels: dict[str, int] = {}
        self.sequence: dict[int, int] = {}
        self._write(MAGIC)
        self._record(OP_HEADER, _string("ros2") + _string("argus_replay"))

    def _write(self, data: bytes) -> None:
        self.f.write(data)
        self.crc = zlib.crc32(data, self.crc)

    def _record(self, op: int, content: bytes) -> None:
        self._write(bytes([op]) + struct.pack("<Q", len(content)) + content)

    def channel(self, topic: str, schema_name: str, metadata: dict[str, str] | None = None) -> int:
        if topic in self.channels:
            return self.channels[topic]
        if schema_name not in self.schemas:
            sid = len(self.schemas) + 1
            self.schemas[schema_name] = sid
            self._record(
                OP_SCHEMA,
                struct.pack("<H", sid) + _string(schema_name) + _string("ros2msg") + _bytes(b""),
            )
        cid = len(self.channels) + 1
        self.channels[topic] = cid
        meta = b"".join(_string(k) + _string(v) for k, v in (metadata or {}).items())
        self._record(
            OP_CHANNEL,
            struct.pack("<HH", cid, self.schemas[schema_name])
            + _string(topic)
            + _string("cdr")
            + struct.pack("<I", len(meta))
            + meta,
        )
        return cid

    def message(self, channel_id: int, log_time: int, data: bytes, publish_time: int = 0) -> None:
        seq = self.sequence.get(channel_id, 0) + 1
        self.sequence[channel_id] = seq
        content = struct.pack("<HIQQ", channel_id, seq, log_time, publish_time) + data
        self.chunk += bytes([OP_MESSAGE]) + struct.pack("<Q", len(content)) + content
        self.chunk_start = log_time if self.chunk_start is None else min(self.chunk_start, log_time)
        self.chunk_end = max(self.chunk_end, log_time)
        if len(self.chunk) >= self.chunk_bytes:
            self._flush()

    def _flush(self) -> None:
        if not self.chunk:
            return
        records = bytes(self.chunk)
        content = (
            struct.pack("<QQQI", self.chunk_start or 0, self.chunk_end, len(records), 0)
            + _string("")
            + struct.pack("<Q", len(records))
            + records
        )
        crc = zlib.crc32(records)
        content = content[:24] + struct.pack("<I", crc) + content[28:]
        self._record(OP_CHUNK, content)
        self.chunk = bytearray()
        self.chunk_start = None
        self.chunk_end = 0

    def close(self) -> None:
        self._flush()
        data_crc = self.crc
        self._write(bytes([OP_DATA_END]) + struct.pack("<Q", 4) + struct.pack("<I", data_crc))
        self._write(bytes([OP_FOOTER]) + struct.pack("<Q", 20) + struct.pack("<QQI", 0, 0, 0))
        self._write(MAGIC)
        self.f.close()

    def __enter__(self) -> McapWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _string(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def _bytes(b: bytes) -> bytes:
    return struct.pack("<I", len(b)) + b
