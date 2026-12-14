"""SABQ protocol codec tests."""
import struct
import zlib

import pytest

from sab_cdc.protocol import (
    build_frame, parse_header, parse_frame,
    MAGIC, VERSION, HDR_SIZE,
    CMD_HELLO, CMD_GET_LOOP, CMD_SET_PARAM, RSP_FLAG,
    STATUS_OK, STATUS_CRC_FAIL, MAX_PAYLOAD,
)


def test_build_hello_roundtrip():
    f = build_frame(CMD_HELLO, seq=7, payload=b"")
    assert f[:4] == MAGIC and len(f) == HDR_SIZE + 4
    hdr = parse_header(f)
    assert (hdr.cmd, hdr.seq, hdr.len) == (CMD_HELLO, 7, 0)
    ok, status, data = parse_frame(f)
    assert ok and status == STATUS_OK and data == b""


def test_response_status_byte():
    f = build_frame(CMD_GET_LOOP | RSP_FLAG, seq=9, payload=b"\x04" + b"x" * 42)
    hdr = parse_header(f)
    assert hdr.cmd == (CMD_GET_LOOP | RSP_FLAG) and hdr.len == 43
    ok, status, data = parse_frame(f)
    assert ok and status == 4 and data == b"x" * 42


def test_crc_mismatch_detected():
    f = bytearray(build_frame(CMD_SET_PARAM, seq=1, payload=b"\x01\x02\x33"))
    f[-1] ^= 0xFF
    ok, status, data = parse_frame(bytes(f))
    assert not ok and status == STATUS_CRC_FAIL


def test_crc_matches_zlib():
    f = build_frame(CMD_HELLO, seq=0, payload=b"")
    assert f[-4:] == struct.pack("<I", zlib.crc32(f[:-4]) & 0xFFFFFFFF)


def test_payload_limit():
    with pytest.raises(AssertionError):
        build_frame(CMD_HELLO, 0, b"\x00" * (MAX_PAYLOAD + 1))


def test_loop_pack_unpack_roundtrip():
    from sab_cdc.protocol import pack_loop, unpack_loop
    slots = [(1, "Overdrive", (0, 255, 0)), (0, "", (0, 0, 0)), (1, "Delay", (0, 0, 255))]
    raw = pack_loop(slots)
    assert len(raw) == 42
    back = unpack_loop(raw)
    assert back == slots


def test_params_unpack():
    from sab_cdc.protocol import unpack_params
    raw = b""
    for ty, v, nm in [(1, 75, "GAIN"), (2, 1, "PHS"), (0, 0, "")]:
        raw += bytes([ty, v]) + nm.encode()[:5].ljust(5, b"\0")
    assert unpack_params(raw) == [(1, 75, "GAIN"), (2, 1, "PHS"), (0, 0, "")]


def test_bad_magic_raises():
    with pytest.raises(ValueError):
        parse_header(b"SABU" + b"\x00" * 6)
