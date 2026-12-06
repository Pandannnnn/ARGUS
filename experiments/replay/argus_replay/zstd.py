"""Zstandard (de)compression through the system libzstd, standard library only.

rosbag2's MCAP ``zstd_fast`` preset compresses each chunk with zstd. Python 3.12 has no zstd
module, so this binds the C library that ROS 2 and Ubuntu already ship (``libzstd.so.1``) with
``ctypes``. Compression is lossless: the decompressed bytes are exactly the recorded payloads.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from functools import cache


class ZstdError(Exception):
    """libzstd is missing, or a frame is corrupt or not the size its chunk declares."""


@cache
def _lib() -> ctypes.CDLL:
    for name in (ctypes.util.find_library("zstd"), "libzstd.so.1"):
        if not name:
            continue
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        lib.ZSTD_decompress.restype = ctypes.c_size_t
        lib.ZSTD_decompress.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]
        lib.ZSTD_compress.restype = ctypes.c_size_t
        lib.ZSTD_compress.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_int,
        ]
        lib.ZSTD_compressBound.restype = ctypes.c_size_t
        lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
        lib.ZSTD_isError.restype = ctypes.c_uint
        lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
        lib.ZSTD_getErrorName.restype = ctypes.c_char_p
        lib.ZSTD_getErrorName.argtypes = [ctypes.c_size_t]
        return lib
    raise ZstdError("zstd-compressed MCAP chunks need libzstd (Ubuntu: libzstd1)")


def available() -> bool:
    try:
        _lib()
    except ZstdError:
        return False
    return True


def _check(lib: ctypes.CDLL, code: int, what: str) -> int:
    if lib.ZSTD_isError(code):
        raise ZstdError(f"{what}: {lib.ZSTD_getErrorName(code).decode()}")
    return code


def decompress(data: bytes, size: int) -> bytes:
    """``data`` must decompress to exactly ``size`` bytes (the MCAP chunk's uncompressed size)."""

    lib = _lib()
    out = ctypes.create_string_buffer(max(size, 1))
    n = _check(lib, lib.ZSTD_decompress(out, size, data, len(data)), "zstd decompress")
    if n != size:
        raise ZstdError(f"zstd frame decompressed to {n} bytes, the chunk declares {size}")
    return out.raw[:size]


def compress(data: bytes, level: int = 1) -> bytes:
    lib = _lib()
    bound = lib.ZSTD_compressBound(len(data))
    out = ctypes.create_string_buffer(bound)
    n = _check(lib, lib.ZSTD_compress(out, bound, data, len(data), level), "zstd compress")
    return out.raw[:n]
