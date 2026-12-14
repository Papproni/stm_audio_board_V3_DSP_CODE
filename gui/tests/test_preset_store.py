"""Tests for reading the DSP's complete persistent preset store over SABQ."""
import struct
import zlib

import pytest

from sab_cdc import SabDevice
from sab_cdc.mock_device import MockTransport
from sab_cdc.protocol import (
    CMD_GET_PRESET_SAVEFILE,
    CMD_PRESET_RESTORE_BEGIN,
    CMD_PRESET_RESTORE_CHUNK,
    CMD_PRESET_RESTORE_COMMIT,
    MAX_PRESET_SAVEFILE_SIZE,
    PRESET_SAVEFILE_CHUNK_SIZE,
    parse_preset_savefile_chunk,
)
from sab_cdc.device import SabError


def test_preset_savefile_command_has_dedicated_get_id():
    assert CMD_GET_PRESET_SAVEFILE == 0x1A


def test_parse_preset_savefile_chunk_checks_metadata_and_limit():
    raw = b"preset bytes"
    size, chunk = parse_preset_savefile_chunk(struct.pack("<I", len(raw)) + raw)
    assert (size, chunk) == (len(raw), raw)
    with pytest.raises(ValueError):
        parse_preset_savefile_chunk(b"\x01\x02")
    with pytest.raises(ValueError):
        parse_preset_savefile_chunk(struct.pack("<I", 10) + b"x" * (PRESET_SAVEFILE_CHUNK_SIZE + 1))


def test_device_reads_entire_savefile_in_ordered_chunks_without_saving():
    transport = MockTransport()
    dev = SabDevice(transport, timeout=2.0)
    expected = bytes((i * 37 + 11) & 0xFF for i in range(1031))
    transport.dsp.preset_savefile = expected

    result = dev.get_preset_savefile()

    assert result == expected
    assert transport.dsp.preset_savefile_offsets == list(range(0, len(expected), PRESET_SAVEFILE_CHUNK_SIZE))
    assert transport.dsp.save_count == 0


def test_device_restores_complete_savefile_in_order_and_commits_only_after_crc():
    transport = MockTransport()
    dev = SabDevice(transport, timeout=2.0)
    original = transport.dsp.preset_savefile
    replacement = bytes((i * 19 + 7) & 0xFF for i in range(len(original)))

    restored_size = dev.restore_preset_savefile(replacement)

    assert restored_size == len(replacement)
    assert transport.dsp.preset_savefile == replacement
    assert transport.dsp.restore_chunk_offsets == list(range(0, len(replacement), PRESET_SAVEFILE_CHUNK_SIZE))
    assert transport.dsp.restore_count == 1
    assert transport.dsp.save_count == 0


def test_device_rejects_wrong_store_size_without_changing_flash_image():
    transport = MockTransport()
    dev = SabDevice(transport, timeout=2.0)
    original = transport.dsp.preset_savefile

    with pytest.raises(SabError):
        dev.restore_preset_savefile(b"wrong size")

    assert transport.dsp.preset_savefile == original
    assert transport.dsp.restore_count == 0
    assert transport.dsp.save_count == 0


def test_device_rejects_files_larger_than_the_preset_sector_before_transfer():
    transport = MockTransport()
    dev = SabDevice(transport, timeout=2.0)

    with pytest.raises(ValueError):
        dev.restore_preset_savefile(bytes(MAX_PRESET_SAVEFILE_SIZE + 1))

    assert transport.dsp.restore_count == 0


def test_device_commit_crc_mismatch_keeps_existing_flash_image():
    transport = MockTransport()
    dev = SabDevice(transport, timeout=2.0)
    original = transport.dsp.preset_savefile
    replacement = bytes((i * 7 + 3) & 0xFF for i in range(len(original)))
    wrong_crc = (zlib.crc32(replacement) ^ 1) & 0xFFFFFFFF

    dev._request(CMD_PRESET_RESTORE_BEGIN, struct.pack("<II", len(replacement), wrong_crc))
    for offset in range(0, len(replacement), PRESET_SAVEFILE_CHUNK_SIZE):
        chunk = replacement[offset:offset + PRESET_SAVEFILE_CHUNK_SIZE]
        dev._request(CMD_PRESET_RESTORE_CHUNK, struct.pack("<I", offset) + chunk)
    with pytest.raises(SabError):
        dev._request(CMD_PRESET_RESTORE_COMMIT, b"")

    assert transport.dsp.preset_savefile == original
    assert transport.dsp.restore_count == 0
