"""M5-REP01 (#89): the standard-library MCAP, CDR and ULog readers."""

import struct

import pytest
from argus_replay import cdr
from argus_replay.mcap import McapError, McapReader, McapWriter, PayloadReader, read_payload
from argus_replay.ulog import assess_ulog, read_ulog
from synth import FRAMES, write_bag, write_ulog


def test_mcap_roundtrip_keeps_payloads_times_and_offsets(tmp_path):
    path = tmp_path / "x.mcap"
    with McapWriter(path, chunk_bytes=100) as w:
        a = w.channel("/a", "std_msgs/msg/A")
        b = w.channel("/b", "std_msgs/msg/B")
        for i in range(50):
            w.message(a if i % 2 else b, 1000 + i, bytes([i]) * (i + 1), publish_time=900 + i)
    reader = McapReader(path)
    msgs = list(reader.messages())
    assert [m.log_time for m in msgs] == list(range(1000, 1050))
    assert [m.publish_time for m in msgs] == list(range(900, 950))
    assert reader.chunks > 1
    with path.open("rb") as f:
        for i, m in enumerate(msgs):
            assert m.data == bytes([i]) * (i + 1)
            assert read_payload(f, m.data_offset, len(m.data)) == m.data
    assert {m.channel.topic: m.channel.schema_name for m in msgs} == {
        "/a": "std_msgs/msg/A",
        "/b": "std_msgs/msg/B",
    }


@pytest.mark.parametrize(
    "damage, message",
    [
        (lambda b: b[: len(b) // 2], "truncated"),
        (lambda b: b[:-8], "closing magic"),
        (lambda b: b"XXXX" + b[4:], "bad leading magic"),
        (lambda b: b[: len(b) // 2] + bytes([b[len(b) // 2] ^ 0xFF]) + b[len(b) // 2 + 1 :], "CRC"),
    ],
)
def test_mcap_damage_is_refused_explicitly(tmp_path, damage, message):
    bag = write_bag(tmp_path / "bag", seconds=0.3)
    path = bag / "bag_0.mcap"
    path.write_bytes(damage(path.read_bytes()))
    with pytest.raises(McapError, match=message):
        list(McapReader(path).messages())


def test_mcap_zstd_chunks_roundtrip_byte_for_byte(tmp_path):
    payloads = [bytes([i % 251]) * (1000 + i) for i in range(40)]
    plain, packed = tmp_path / "plain.mcap", tmp_path / "zstd.mcap"
    for path, compression in ((plain, ""), (packed, "zstd")):
        with McapWriter(path, chunk_bytes=4000, compression=compression) as w:
            ch = w.channel("/a", "t")
            for i, data in enumerate(payloads):
                w.message(ch, 1000 + i, data, publish_time=500 + i)
    assert packed.stat().st_size < plain.stat().st_size / 5
    reader = McapReader(packed)
    got = list(reader.messages())
    assert [m.data for m in got] == payloads
    assert reader.compressions == {"zstd"} and all(m.chunk for m in got)
    with packed.open("rb") as f:
        pr = PayloadReader(f)
        for m in reversed(got):  # out of order: chunks are decompressed again as needed
            assert pr.read(m.data_offset, len(m.data), m.chunk) == m.data


def _chunk_body(raw: bytes) -> tuple[int, int]:
    pos = raw.index(bytes([0x06]))
    (length,) = struct.unpack_from("<Q", raw, pos + 1)
    return pos, length


def test_mcap_unknown_compression_is_refused(tmp_path):
    path = tmp_path / "x.mcap"
    with McapWriter(path) as w:
        w.message(w.channel("/a", "t"), 1, b"\x00")
    raw = bytearray(path.read_bytes())
    # Rewrite the chunk's empty compression string as "lz4" (lengths adjusted).
    pos, length = _chunk_body(bytes(raw))
    body = bytes(raw[pos + 9 : pos + 9 + length])
    body = body[:28] + struct.pack("<I", 3) + b"lz4" + body[32:]
    raw[pos : pos + 9 + length] = bytes([0x06]) + struct.pack("<Q", len(body)) + body
    path.write_bytes(bytes(raw))
    with pytest.raises(McapError, match="lz4"):
        list(McapReader(path).messages())


def test_mcap_damaged_zstd_chunk_is_refused(tmp_path):
    path = tmp_path / "x.mcap"
    with McapWriter(path, compression="zstd") as w:
        ch = w.channel("/a", "t")
        for i in range(50):
            w.message(ch, i, bytes(range(256)) * 8)
    raw = bytearray(path.read_bytes())
    pos, length = _chunk_body(bytes(raw))
    raw[pos + 9 + length - 20] ^= 0xFF  # inside the compressed records
    path.write_bytes(bytes(raw))
    with pytest.raises(McapError):
        list(McapReader(path).messages())


def test_cdr_fields_and_stamps():
    stamp = 12 * 10**9 + 345
    img = cdr.encode_image(stamp, FRAMES["left"], 4, 3, bytes(36))
    info = cdr.image_info(img)
    assert (info["stamp_ns"], info["frame_id"], info["width"], info["height"]) == (
        stamp,
        FRAMES["left"],
        4,
        3,
    )
    assert info["encoding"] == "rgb8" and info["data_bytes"] == 36
    k = [320.0, 0, 320.0, 0, 320.0, 240.0, 0, 0, 1]
    ci = cdr.camera_info(cdr.encode_camera_info(stamp, "f", 640, 480, k))
    assert ci["k"] == k and (ci["width"], ci["height"]) == (640, 480) and ci["d"] == [0.0] * 5
    assert cdr.stamp_ns(cdr.encode_clock(stamp), "clock") == stamp
    assert cdr.stamp_ns(cdr.encode_imu(stamp, "imu"), "header") == stamp
    assert cdr.header(cdr.encode_imu(stamp, "imu")) == (stamp, "imu")
    px4 = b"\x00\x01\x00\x00" + struct.pack("<Q", 1_500_000)
    assert cdr.stamp_ns(px4, "px4_timestamp_us") == 1_500_000_000
    with pytest.raises(cdr.CdrError):
        cdr.stamp_ns(b"\x01\x00\x00\x00" + bytes(8), "header")  # big-endian CDR
    with pytest.raises(cdr.CdrError):
        cdr.image_info(img[:20])


def test_ulog_clean_flight_passes(tmp_path):
    a = assess_ulog(write_ulog(tmp_path / "f.ulg"))
    assert a["flight"] and a["airborne"] and not a["failsafe"] and not a["flight_termination"]
    assert a["ended_disarmed"] and a["ended_landed"]
    # The offboard signal drops at the end of a normal flight: evidence, not a failsafe.
    assert "offboard_control_signal_lost" in a["flags_raised_while_armed"]
    assert a["flags_set_at_arming"] == ["auto_mission_missing", "gcs_connection_lost"]


def test_ulog_failsafe_and_termination_are_found_with_their_flags(tmp_path):
    a = assess_ulog(write_ulog(tmp_path / "f.ulg", failsafe_at=10))
    assert a["failsafe"] and a["flags_during_failsafe"] == ["offboard_control_signal_lost"]
    assert "AUTO_RTL" in a["nav_states"]
    assert a["failsafe_messages"] == ["[failsafe] Failsafe activated\t"]
    t = assess_ulog(write_ulog(tmp_path / "t.ulg", failsafe_at=10, terminate=True))
    assert t["failsafe"] and t["flight_termination"] and "TERMINATION" in t["nav_states"]


def test_ulog_without_a_flight_and_with_full_padding(tmp_path):
    a = assess_ulog(write_ulog(tmp_path / "idle.ulg", flight=False, trim_padding=False))
    assert not a["flight"] and not a["failsafe"]
    log = read_ulog(tmp_path / "idle.ulg")
    assert len(log.data["vehicle_status"]) == 30
