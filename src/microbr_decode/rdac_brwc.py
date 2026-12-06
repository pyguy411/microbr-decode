"""Roland BRWC RDAC block decoder.

Pure-Python implementation of the RDAC audio decompression algorithm
reverse-engineered from Roland BR Wave Converter (`BRWC.exe`,
``FUN_0041a190`` and sub-decoders ``FUN_00418d90``..``FUN_00419ed0``, plus
uncompressed 16-bit PCM handling in ``FUN_00411dc0``).

Each compressed block has ``mode_words * 2`` bytes and decodes to 16 signed
16-bit PCM samples, threading the final 32-bit anchor value ``d0`` across
consecutive blocks.
"""

from __future__ import annotations

import struct
from typing import Callable


def _i32(x: int) -> int:
    x &= 0xFFFFFFFF
    return x - 0x100000000 if (x & 0x80000000) else x


def _u32(x: int) -> int:
    return x & 0xFFFFFFFF


def _i16(x: int) -> int:
    x &= 0xFFFF
    return x - 0x10000 if (x & 0x8000) else x


def _clamp_s16(x: int) -> int:
    x = _i32(x)
    if x > 0x7FFF:
        x = 0x7FFF
    return _i16(x)


def _setup_mask_round(s_val: int, mode_words: int) -> tuple[int, int]:
    """Compute dequantization mask and rounding bias (FUN_004198b0)."""
    b = (s_val + 4) & 0x1F
    mask = _i32(_u32((-1) << b)) >> (mode_words & 0x1F)
    rnd = _i32(_u32(1 << b)) >> ((mode_words + 1) & 0x1F)
    return mask, rnd


def _unpack_words(buf: bytes | bytearray | memoryview, off: int) -> tuple[int, int]:
    w0 = _i32((buf[off] << 24) | (buf[off + 1] << 16) | (buf[off + 4] << 8) | buf[off + 5])
    w1 = _u32((buf[off + 8] << 24) | (buf[off + 9] << 16) | (buf[off + 12] << 8) | buf[off + 13])
    return w0, w1


def _dec_a(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'A' (FUN_00418d90)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        local_4 = _i32(w0 << 4)
        p1 = _i32(w1 * 4)
        i6 = _i32(w0 << 0xC)
        i7 = _i32(w0 << 0x13)
        u5 = _i32(w1 << 0x11)
        u4 = _i32((w1 >> 5) | _u32(w0 << 0x1B))
        v0 = _i32(w1 << 0x19)
        l8 = _i32(w1 << 10)
    elif mode_words == 7:
        local_4 = _i32(w0 << 4)
        i6 = _i32(w0 << 0xB)
        i7 = _i32(w0 << 0x11)
        u4 = _i32(w0 << 0x18)
        p1 = _i32((w1 >> 2) | _u32(w0 << 0x1E))
        u5 = _i32(w1 << 0xB)
        v0 = _i32(w1 << 0x12)
        l8 = _i32(w1 << 5)
    elif mode_words == 6:
        local_4 = _i32(w0 << 4)
        i6 = _i32(w0 << 10)
        i7 = _i32(w0 << 0xF)
        u4 = _i32(w0 << 0x15)
        u5 = _i32(w1 << 5)
        p1 = _i32(w0 << 0x1A)
        v0 = _i32(w1 << 0xB)
        l8 = _i32(w1)
    elif mode_words == 5:
        local_4 = _i32(w0 << 4)
        i6 = _i32(w0 << 9)
        i7 = _i32(w0 << 0xD)
        u4 = _i32(w0 << 0x12)
        p1 = _i32(w0 << 0x16)
        l8 = _i32(w0 << 0x1B)
        u5 = _i32((w1 >> 1) | _u32(w0 << 0x1F))
        v0 = _i32(w1 << 4)
    else:
        local_4 = _i32(w0 * 8)
        i6 = _i32(w0 << 7)
        i7 = _i32(w0 * 0x800)
        u4 = _i32(w0 * 0x4000)
        p1 = _i32(w0 * 0x40000)
        l8 = _i32(w0 * 0x200000)
        u5 = _i32(w0 * 0x2000000)
        v0 = _i32(w0 * 0x10000000)

    sh = (0x1D - s_val) & 0x1F
    hmask = mask >> 1
    hrnd = rnd >> 1
    out7 = ((local_4 >> sh) & hmask) | hrnd
    if mode_words == 4:
        out = [
            _i16(((v0 >> sh) & hmask) | hrnd),
            _i16(((u5 >> sh) & mask) | rnd),
            _i16(((l8 >> sh) & hmask) | hrnd),
            _i16(((p1 >> sh) & mask) | rnd),
            _i16(((u4 >> sh) & hmask) | hrnd),
            _i16(((i7 >> sh) & mask) | rnd),
            _i16(((i6 >> sh) & hmask) | hrnd),
            _i16(out7),
        ]
    else:
        out = [
            _i16(((v0 >> sh) & mask) | rnd),
            _i16(((u5 >> sh) & hmask) | hrnd),
            _i16(((l8 >> sh) & mask) | rnd),
            _i16(((p1 >> sh) & hmask) | hrnd),
            _i16(((u4 >> sh) & mask) | rnd),
            _i16(((i7 >> sh) & hmask) | hrnd),
            _i16(((i6 >> sh) & mask) | rnd),
            _i16(out7),
        ]
    return out, _i32(out7)


def _dec_b(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'B' (FUN_004190e0)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        p1 = _i32(w1 * 4)
        i9 = _i32(w0 << 0xC)
        i6 = _i32(w0 << 0x13)
        p4 = _i32(w1 << 0x11)
        u10 = _i32((w1 >> 5) | _u32(w0 << 0x1B))
        i2 = _i32(w1 << 0x19)
        u8 = _i32(w1 << 10)
    elif mode_words == 7:
        i9 = _i32(w0 << 0xB)
        i6 = _i32(w0 << 0x11)
        u10 = _i32(w0 << 0x18)
        p1 = _i32((w1 >> 2) | _u32(w0 << 0x1E))
        p4 = _i32(w1 << 0xB)
        i2 = _i32(w1 << 0x12)
        u8 = _i32(w1 << 5)
    elif mode_words == 6:
        i9 = _i32(w0 << 10)
        i6 = _i32(w0 << 0xF)
        u10 = _i32(w0 << 0x15)
        p4 = _i32(w1 << 5)
        p1 = _i32(w0 << 0x1A)
        i2 = _i32(w1 << 0xB)
        u8 = _i32(w1)
    elif mode_words == 5:
        i9 = _i32(w0 << 9)
        i6 = _i32(w0 << 0xD)
        u10 = _i32(w0 << 0x12)
        p1 = _i32(w0 << 0x16)
        u8 = _i32(w0 << 0x1B)
        p4 = _i32((w1 >> 1) | _u32(w0 << 0x1F))
        i2 = _i32(w1 << 4)
    else:
        i9 = _i32(w0 * 0x100)
        i6 = _i32(w0 * 0x800)
        u10 = _i32(w0 * 0x8000)
        p1 = _i32(w0 * 0x40000)
        u8 = _i32(w0 * 0x400000)
        p4 = _i32(w0 * 0x2000000)
        i2 = _i32(p4 << 4)

    sh1c = (0x1C - s_val) & 0x1F
    sh1d = (0x1D - s_val) & 0x1F
    v7 = ((_i32(w0 << 4) >> sh1c) & mask) | rnd
    v3 = ((p1 >> sh1c) & mask) | rnd
    v1 = ((p4 >> sh1c) & mask) | rnd
    v5 = ((i6 >> sh1c) & mask) | rnd
    out = [
        _i16((((i2 >> sh1d) & mask) | rnd) + ((v1 + d0) >> 1)),
        _i16(v1),
        _i16((((u8 >> sh1d) & mask) | rnd) + ((v1 + v3) >> 1)),
        _i16(v3),
        _i16((((u10 >> sh1d) & mask) | rnd) + ((v3 + v5) >> 1)),
        _i16(v5),
        _i16((((i9 >> sh1d) & mask) | rnd) + ((v5 + v7) >> 1)),
        _i16(v7),
    ]
    return out, _i32(v7)


def _dec_c(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'C' (FUN_00419360)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        p1 = _i32(w1 * 2)
        i8 = _i32(w0 << 0xB)
        i5 = _i32(w0 << 0x12)
        u6 = _i32(w1 << 0x11)
        u9 = _i32((w1 >> 6) | _u32(w0 << 0x1A))
        i2 = _i32(w1 << 0x19)
        lc = _i32(w1 << 10)
    elif mode_words == 7:
        i8 = _i32(w0 << 10)
        i5 = _i32(w0 << 0x10)
        u9 = _i32(w0 << 0x17)
        p1 = _i32((w1 >> 3) | _u32(w0 << 0x1D))
        u6 = _i32(w1 << 0xB)
        i2 = _i32(w1 << 0x12)
        lc = _i32(w1 << 5)
    elif mode_words == 6:
        i8 = _i32(w0 << 9)
        i5 = _i32(w0 << 0xE)
        u9 = _i32(w0 << 0x14)
        u6 = _i32(w1 << 5)
        p1 = _i32(w0 << 0x19)
        i2 = _i32(w1 << 0xB)
        lc = _i32(w1)
    elif mode_words == 5:
        i8 = _i32(w0 << 8)
        i5 = _i32(w0 << 0xC)
        u9 = _i32(w0 << 0x11)
        p1 = _i32(w0 << 0x15)
        lc = _i32(w0 << 0x1B)
        u6 = _i32((w1 >> 1) | _u32(w0 << 0x1F))
        i2 = _i32(w1 << 4)
    else:
        i8 = _i32(w0 * 0x80)
        i5 = _i32(w0 * 0x400)
        u9 = _i32(w0 * 0x4000)
        p1 = _i32(w0 * 0x20000)
        lc = _i32(w0 * 0x400000)
        u6 = _i32(w0 * 0x2000000)
        i2 = _i32(u6 << 4)

    sh1b = (0x1B - s_val) & 0x1F
    sh1c = (0x1C - s_val) & 0x1F
    sh1d = (0x1D - s_val) & 0x1F
    v7 = ((_i32(w0 * 4) >> sh1b) & mask) | rnd
    v3 = ((p1 >> sh1b) & mask) | rnd
    v1 = (((u6 >> sh1c) & mask) | rnd) + ((v3 + d0) >> 1)
    v5 = (((i5 >> sh1c) & mask) | rnd) + ((v3 + v7) >> 1)
    out = [
        _i16((((i2 >> sh1d) & mask) | rnd) + ((v1 + d0) >> 1)),
        _i16(v1),
        _i16((((lc >> sh1d) & mask) | rnd) + ((v1 + v3) >> 1)),
        _i16(v3),
        _i16((((u9 >> sh1d) & mask) | rnd) + ((v3 + v5) >> 1)),
        _i16(v5),
        _i16((((i8 >> sh1d) & mask) | rnd) + ((v5 + v7) >> 1)),
        _i16(v7),
    ]
    return out, _i32(v7)


def _dec_d(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'D' (FUN_004198f0)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        i7 = _i32(w0 << 0xE)
        i2 = _i32(w0 << 0x14)
        p1 = _i32(w1 * 4)
        u8 = _i32((w1 >> 4) | _u32(w0 << 0x1C))
        lc = _i32(w1 << 0xC)
        i4 = _i32(w1 << 0x1A)
        vu3 = _i32(w1 << 0x12)
    elif mode_words == 7:
        i7 = _i32(w0 << 0xD)
        i2 = _i32(w0 << 0x12)
        u8 = _i32(w0 << 0x19)
        p1 = _i32((w1 >> 2) | _u32(w0 << 0x1E))
        lc = _i32(w1 << 7)
        i4 = _i32(w1 << 0x13)
        vu3 = _i32(w1 << 0xC)
    elif mode_words == 6:
        i7 = _i32(w0 << 0xC)
        i2 = _i32(w0 << 0x10)
        u8 = _i32(w0 << 0x16)
        p1 = _i32((w1 >> 6) | _u32(w0 << 0x1A))
        lc = _i32(w1 * 4)
        i4 = _i32(w1 << 0xC)
        vu3 = _i32(w1 << 6)
    elif mode_words == 5:
        i7 = _i32(w0 * 0x800)
        i2 = _i32(w0 * 0x4000)
        u8 = _i32(w0 * 0x80000)
        p1 = _i32(w0 * 0x400000)
        lc = _i32(w0 << 0x1D)
        i4 = _i32(w1 << 5)
        vu3 = _i32(w1)
    else:
        i7 = _i32(w0 * 0x400)
        i2 = _i32(w0 * 0x1000)
        u8 = _i32(w0 * 0x10000)
        p1 = _i32(w0 * 0x40000)
        lc = _i32(w0 * 0x1000000)
        vu3 = _i32(w0 * 0x4000000)
        i4 = _i32(w0 << 0x1E)

    sh19 = (0x19 - s_val) & 0x1F
    sh1a = (0x1A - s_val) & 0x1F
    sh1c = (0x1C - s_val) & 0x1F
    sh1e = (0x1E - s_val) & 0x1F
    if s_val == 10:
        l8 = ((_i32(w0 << 4) >> 0x10) & mask) | rnd
        v3 = ((p1 >> 0x10) & mask) | rnd
    else:
        l8 = ((_i32(w0 * 8) >> sh19) & mask) | rnd
        v3 = (((p1 >> sh1a) & mask) | rnd) + ((d0 + l8) >> 1)
    v1 = (((vu3 >> sh1c) & mask) | rnd) + ((v3 + d0) >> 1)
    v5 = (((i2 >> sh1c) & mask) | rnd) + ((v3 + l8) >> 1)
    out = [
        _i16((((i4 >> sh1e) & mask) | rnd) + ((d0 + v1) >> 1)),
        _i16(v1),
        _clamp_s16((((lc >> sh1e) & mask) | rnd) + ((v1 + v3) >> 1)),
        _i16(v3),
        _clamp_s16((((u8 >> sh1e) & mask) | rnd) + ((v3 + v5) >> 1)),
        _i16(v5),
        _i16((((i7 >> sh1e) & mask) | rnd) + ((v5 + l8) >> 1)),
        _i16(l8),
    ]
    return out, _i32(l8)


def _dec_e(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'E' (FUN_00419be0)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        i7 = _i32(w0 << 0xF)
        i2 = _i32(w0 << 0x15)
        p1 = _i32(w1 * 8)
        u8 = _i32((w1 >> 3) | _u32(w0 << 0x1D))
        lc = _i32(w1 << 0xC)
        i4 = _i32(w1 << 0x1A)
        vu3 = _i32(w1 << 0x12)
    elif mode_words == 7:
        i7 = _i32(w0 << 0xE)
        i2 = _i32(w0 << 0x13)
        u8 = _i32(w0 << 0x1A)
        p1 = _i32((w1 >> 1) | _u32(w0 << 0x1F))
        lc = _i32(w1 << 7)
        i4 = _i32(w1 << 0x13)
        vu3 = _i32(w1 << 0xC)
    elif mode_words == 6:
        i7 = _i32(w0 << 0xD)
        i2 = _i32(w0 << 0x11)
        u8 = _i32(w0 << 0x17)
        p1 = _i32((w1 >> 5) | _u32(w0 << 0x1B))
        lc = _i32(w1 * 4)
        i4 = _i32(w1 << 0xC)
        vu3 = _i32(w1 << 6)
    elif mode_words == 5:
        i7 = _i32(w0 * 0x1000)
        i2 = _i32(w0 * 0x8000)
        u8 = _i32(w0 * 0x100000)
        p1 = _i32(w0 * 0x800000)
        lc = _i32(w0 << 0x1D)
        i4 = _i32(w1 << 5)
        vu3 = _i32(w1)
    else:
        i7 = _i32(w0 * 0x800)
        i2 = _i32(w0 * 0x2000)
        u8 = _i32(w0 * 0x20000)
        p1 = _i32(w0 * 0x80000)
        lc = _i32(w0 * 0x1000000)
        vu3 = _i32(w0 * 0x4000000)
        i4 = _i32(w0 << 0x1E)

    sh17 = (0x17 - s_val) & 0x1F
    sh1b = (0x1B - s_val) & 0x1F
    sh1c = (0x1C - s_val) & 0x1F
    sh1e = (0x1E - s_val) & 0x1F
    if s_val == 8:
        l8 = ((_i32(w0 << 3) >> 0x10) & mask) | rnd
    else:
        l8 = ((_i32(w0 * 4) >> sh17) & mask) | rnd
    v3 = (((p1 >> sh1b) & mask) | rnd) + ((d0 + l8) >> 1)
    v1 = (((vu3 >> sh1c) & mask) | rnd) + ((v3 + d0) >> 1)
    v5 = (((i2 >> sh1c) & mask) | rnd) + ((v3 + l8) >> 1)
    out = [
        _i16((((i4 >> sh1e) & mask) | rnd) + ((v1 + d0) >> 1)),
        _i16(v1),
        _clamp_s16((((lc >> sh1e) & mask) | rnd) + ((v1 + v3) >> 1)),
        _i16(v3),
        _clamp_s16((((u8 >> sh1e) & mask) | rnd) + ((v5 + v3) >> 1)),
        _i16(v5),
        _i16((((i7 >> sh1e) & mask) | rnd) + ((v5 + l8) >> 1)),
        _i16(l8),
    ]
    return out, _i32(l8)


def _dec_f(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'F' (FUN_00419ed0)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        i8 = _i32(w0 << 0x11)
        i2 = _i32(w0 << 0x17)
        u9 = _i32((w1 >> 2) | _u32(w0 << 0x1E))
        lc = _i32(w1 << 0xD)
        i6 = _i32(w1 << 0x13)
        i4 = _i32(w1 << 0x1A)
        p1 = _i32(w1 << 4)
    elif mode_words == 7:
        lc = _i32(w1 << 8)
        i8 = _i32(w0 << 0x10)
        i2 = _i32(w0 << 0x15)
        i6 = _i32(w1 << 0xD)
        u9 = _i32(w0 << 0x1B)
        i4 = _i32(w1 << 0x13)
        p1 = _i32(w1)
    elif mode_words == 6:
        i8 = _i32(w0 << 0xF)
        i2 = _i32(w0 << 0x13)
        u9 = _i32(w0 << 0x18)
        p1 = _i32((w1 >> 4) | _u32(w0 << 0x1C))
        lc = _i32(w1 * 8)
        i6 = _i32(w1 << 7)
        i4 = _i32(w1 << 0xC)
    elif mode_words == 5:
        i8 = _i32(w0 * 0x4000)
        i2 = _i32(w0 * 0x20000)
        u9 = _i32(w0 * 0x200000)
        p1 = _i32(w0 * 0x1000000)
        lc = _i32((w1 >> 2) | _u32(w0 << 0x1E))
        i6 = _i32(w1 * 2)
        i4 = _i32(w1 << 5)
    else:
        i8 = _i32(w0 * 0x2000)
        i2 = _i32(w0 * 0x8000)
        u9 = _i32(w0 * 0x40000)
        p1 = _i32(w0 * 0x100000)
        lc = _i32(w0 * 0x2000000)
        i6 = _i32(w0 * 0x8000000)
        i4 = _i32(w0 * 0x40000000)

    sh16 = (0x16 - s_val) & 0x1F
    sh1b = (0x1B - s_val) & 0x1F
    sh1d = (0x1D - s_val) & 0x1F
    sh1e = (0x1E - s_val) & 0x1F
    u7 = ((_i32(w0 * 8) >> sh16) & mask) | rnd
    v3 = (((p1 >> sh1b) & mask) | rnd) + ((d0 + u7) >> 1)
    v1 = (((i6 >> sh1d) & mask) | rnd) + ((v3 + d0) >> 1)
    v5 = (((i2 >> sh1d) & mask) | rnd) + ((v3 + u7) >> 1)
    out = [
        _i16((((i4 >> sh1e) & mask) | rnd) + ((v1 + d0) >> 1)),
        _i16(v1),
        _clamp_s16((((lc >> sh1e) & mask) | rnd) + ((v1 + v3) >> 1)),
        _i16(v3),
        _clamp_s16((((u9 >> sh1e) & mask) | rnd) + ((v5 + v3) >> 1)),
        _i16(v5),
        _i16((((i8 >> sh1e) & mask) | rnd) + ((v5 + u7) >> 1)),
        _i16(u7),
    ]
    return out, _i32(u7)


def _dec_g(
    s_val: int, mask: int, rnd: int, buf: bytearray, off: int, d0: int, mode_words: int
) -> tuple[list[int], int]:
    """Family 'G' (FUN_004195f0)."""
    w0, w1 = _unpack_words(buf, off)
    if mode_words == 8:
        i8 = _i32(w0 << 0xF)
        lc = _i32(w1 << 0xB)
        i9 = _i32(w0 << 0x16)
        u5 = _i32((w1 >> 3) | _u32(w0 << 0x1D))
        i2 = _i32(w1 << 0x19)
        p6 = _i32(w1 << 0x12)
        p1 = _i32(w1 << 4)
    elif mode_words == 7:
        lc = _i32(w1 << 6)
        i8 = _i32(w0 << 0xE)
        i9 = _i32(w0 << 0x14)
        u5 = _i32(w0 << 0x1A)
        i2 = _i32(w1 << 0x12)
        p6 = _i32(w1 << 0xC)
        p1 = _i32(w1)
    elif mode_words == 6:
        i8 = _i32(w0 << 0xD)
        i9 = _i32(w0 << 0x12)
        u5 = _i32(w0 << 0x17)
        p1 = _i32((w1 >> 4) | _u32(w0 << 0x1C))
        lc = _i32(w1 * 2)
        i2 = _i32(w1 << 0xB)
        p6 = _i32(w1 << 6)
    elif mode_words == 5:
        i8 = _i32(w0 << 0xC)
        i9 = _i32(w0 << 0x10)
        u5 = _i32(w0 << 0x14)
        p1 = _i32(w0 << 0x18)
        lc = _i32(w0 << 0x1C)
        i2 = _i32(w1 << 4)
        p6 = _i32(w1)
    else:
        i8 = _i32(w0 * 0x800)
        i9 = _i32(w0 * 0x4000)
        u5 = _i32(w0 * 0x20000)
        p1 = _i32(w0 * 0x100000)
        lc = _i32(w0 * 0x800000)
        p6 = _i32(w0 * 0x4000000)
        i2 = _i32(w0 * 0x20000000)

    sh19 = (0x19 - s_val) & 0x1F
    sh1d = (0x1D - s_val) & 0x1F
    u3 = ((_i32(w0 << 4) >> sh19) & mask) | rnd
    v3 = (((p1 >> sh1d) & mask) | rnd) + ((u3 + d0) >> 1)
    v1 = (((p6 >> sh1d) & mask) | rnd) + ((v3 + d0) >> 1)
    v5 = (((i9 >> sh1d) & mask) | rnd) + ((v3 + u3) >> 1)
    out = [
        _i16((((i2 >> sh1d) & mask) | rnd) + ((v1 + d0) >> 1)),
        _i16(v1),
        _i16((((lc >> sh1d) & mask) | rnd) + ((v1 + v3) >> 1)),
        _i16(v3),
        _i16((((u5 >> sh1d) & mask) | rnd) + ((v3 + v5) >> 1)),
        _i16(v5),
        _i16((((i8 >> sh1d) & mask) | rnd) + ((v5 + u3) >> 1)),
        _i16(u3),
    ]
    return out, _i32(u3)


_FamilyFn = Callable[[int, int, int, bytearray, int, int, int], tuple[list[int], int]]


def _build_dispatch_entry(pattern_byte: int, mode_words: int) -> tuple[_FamilyFn, int, int, int]:
    """Precompute family function, scale parameter, mask, and round bias (FUN_0041a190)."""
    b5 = pattern_byte & 0x0F
    b0_hi = pattern_byte & 0xF0
    b7 = pattern_byte & 0xCC
    b6 = pattern_byte & 0xEE

    if (b7 < 0x48) or (b6 == 0xCE and mode_words == 4) or (b6 == 0xCC and mode_words != 4):
        if b7 < 0x48:
            s_val = ((((pattern_byte >> 2) & 0x30) | (pattern_byte & 0x0C)) >> 2) + 2
        else:
            s_val = 8
        fn: _FamilyFn = _dec_e
    elif b7 < 0xC0:
        s_val = (((b0_hi & 0xC0) >> 2) | (b5 & 0x0C)) >> 2
        fn = _dec_c
    elif (b6 < 0xCE and mode_words == 4) or (b6 < 0xCC and mode_words != 4):
        s_val = ((((b0_hi & 0xE0) >> 1) | (b5 & 0x0E)) >> 1) + (1 if mode_words != 4 else 0) - 0x30
        fn = _dec_f
    elif (
        ((0xEB < b6 and pattern_byte != 0xFE) or mode_words != 4)
        and ((0xE9 < b6 and pattern_byte != 0xFA) or mode_words == 4)
    ):
        if (
            ((0xFD < pattern_byte or b6 == 0xEC) or mode_words != 4)
            and (pattern_byte < 0xFB or mode_words == 4)
        ):
            if pattern_byte != 0xFF and (pattern_byte == 0xEF or mode_words == 4):
                s_val = 0xD
                fn = _dec_a
            else:
                s_val = 0xC if mode_words == 4 else (pattern_byte - 0xE2)
                fn = _dec_b
        else:
            if mode_words == 4:
                s_val = pattern_byte - 0xEE
            else:
                s_val = (pattern_byte - 0xFB) if pattern_byte < 0xFD else (pattern_byte - 0x100)
            fn = _dec_g
    else:
        if mode_words == 4:
            if b6 < 0xEE:
                s_val = ((((pattern_byte >> 1) & 0x70) | (pattern_byte & 0x0E)) >> 1) - 0x34
            else:
                s_val = 10
        else:
            if b6 < 0xEA:
                s_val = ((((pattern_byte >> 1) & 0x70) | (pattern_byte & 0x0E)) >> 1) - 0x33
            else:
                s_val = 10
        fn = _dec_d

    s_val = _i16(s_val)
    mask, rnd = _setup_mask_round(s_val, mode_words)
    return fn, s_val, mask, rnd


_DISPATCH_TABLES: dict[int, list[tuple[_FamilyFn, int, int, int]]] = {
    mw: [_build_dispatch_entry(p, mw) for p in range(256)]
    for mw in (4, 5, 6, 7, 8)
}


class BRWCRdacDecoder:
    """Stateful Roland BRWC RDAC block decoder."""

    def __init__(self, mode_words: int = 6) -> None:
        if mode_words not in (4, 5, 6, 7, 8, 16):
            raise ValueError(f"Unsupported RDAC mode_words: {mode_words}")
        self.mode_words = mode_words
        self.block_bytes = mode_words * 2
        self.d0 = 0
        self._buf = bytearray(16)
        self._table = None if mode_words == 16 else _DISPATCH_TABLES[mode_words]

    def reset(self) -> None:
        self.d0 = 0

    def decode_block(self, block: bytes | bytearray | memoryview) -> list[int]:
        """Decode one block (``mode_words * 2`` bytes) into 16 signed 16-bit PCM samples."""
        size = self.block_bytes
        if len(block) < size:
            raise ValueError(f"Need {size} bytes for mode_words={self.mode_words}, got {len(block)}")

        if self.mode_words == 16:
            return list(struct.unpack_from("<16h", block))

        buf = self._buf
        buf[:size] = block[:size]
        if self.mode_words == 4:
            buf[4], buf[2] = buf[2], buf[4]
            buf[3], buf[5] = buf[5], buf[3]
        elif (self.mode_words & 1) != 0:
            buf[size] = buf[size - 1]

        pattern_byte = (buf[0] & 0xF0) | (buf[2] >> 4)
        fn, s_val, mask, rnd = self._table[pattern_byte]  # type: ignore[index]
        out0, mid = fn(s_val, mask, rnd, buf, 0, self.d0, self.mode_words)
        out1, end = fn(s_val, mask, rnd, buf, 2, mid, self.mode_words)
        self.d0 = end
        return out0 + out1
