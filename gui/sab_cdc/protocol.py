"""SABQ protocol codec — byte-identical to sab_cdc_protocol.h on the MCU.

Frame layout (both directions):
    offset  size  field
    0       4     magic "SABQ"
    4       1     cmd
    5       1     ver = 0x01
    6       2     seq LE (host assigns, device echoes)
    8       2     len LE (payload length, max 512)
    10      N     payload — for responses: byte 0 = status, rest = data
    10+N    4     CRC-32 (zlib.crc32) over bytes [0 .. 10+N)
"""
import struct
import zlib
from dataclasses import dataclass

MAGIC = b"SABQ"
VERSION = 1
HDR_SIZE = 10
MAX_PAYLOAD = 512
PROTOCOL_ID = 0x51424153  # "SABQ" LE, returned by HELLO

# --- commands -------------------------------------------------------------
CMD_HELLO = 0x01

(CMD_GET_INFO, CMD_GET_PRESET, CMD_GET_LOOP, CMD_GET_PARAM,
 CMD_GET_BYPASS, CMD_GET_EFFECTS, CMD_GET_CURRENT_FX) = range(0x10, 0x17)
CMD_GET_MEMSTATS = 0x18
CMD_GET_CPULOAD = 0x19        # 4 LE u32: avg, peak, last cycles/sample + budget
CMD_GET_PRESET_SAVEFILE = 0x1A  # req: [offset:u32] -> [total:u32, chunk]
PRESET_SAVEFILE_CHUNK_SIZE = 480  # leaves room for status + total-size in 512-byte frame
MAX_PRESET_SAVEFILE_SIZE = 0x20000  # DSP preset sector size
(CMD_SET_PARAM, CMD_SET_LOOP, CMD_SET_BYPASS,
 CMD_SAVE_PRESET, CMD_FW_UPDATE_REQ, CMD_SET_CURRENT_FX) = range(0x20, 0x26)
# Preset / mode control - the DSP runs the same code path the FSW buttons use
# (SAB_preset_up/down_pressed, SAB_set_preset_mode on SAB_fx_manager_st).
(CMD_PRESET_UP, CMD_PRESET_DOWN, CMD_SET_MODE) = range(0x26, 0x29)
CMD_PRESET_RESTORE_BEGIN = 0x29  # req: [size:u32, crc32:u32]
CMD_PRESET_RESTORE_CHUNK = 0x2A  # req: [offset:u32, bytes]
CMD_PRESET_RESTORE_COMMIT = 0x2B  # req: empty -> validate and write flash
CMD_PRESET_RESTORE_ABORT = 0x2C  # req: empty -> discard staged bytes
PRESET_RESTORE_CHUNK_SIZE = PRESET_SAVEFILE_CHUNK_SIZE

RSP_FLAG = 0x80

# --- status codes ----------------------------------------------------------
STATUS_OK = 0
STATUS_BAD_MAGIC = 1
STATUS_CRC_FAIL = 2
STATUS_UNKNOWN_CMD = 3
STATUS_BAD_ARG = 4
STATUS_BUSY = 5

# --- param types (mirror PARAM_TYPE_* in the firmware) ---------------------
PARAM_UNUSED = 0
PARAM_POT = 1
PARAM_BTN = 2

NUM_LOOPS = 4
SLOTS_PER_LOOP = 3
MAX_PARAMS = 12


@dataclass
class Header:
    cmd: int
    seq: int
    len: int


def build_frame(cmd: int, seq: int, payload: bytes = b"") -> bytes:
    assert len(payload) <= MAX_PAYLOAD, "payload too large"
    hdr = MAGIC + bytes([cmd & 0xFF, VERSION]) + struct.pack("<HH", seq & 0xFFFF, len(payload))
    body = hdr + payload
    return body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF)


def parse_header(buf: bytes) -> Header:
    if len(buf) < HDR_SIZE or buf[:4] != MAGIC:
        raise ValueError("bad magic")
    cmd, ver = buf[4], buf[5]
    seq, ln = struct.unpack_from("<HH", buf, 6)
    return Header(cmd, seq, ln)


def parse_frame(buf: bytes):
    """Parse one full frame starting at buf[0]. Returns (ok, status, data)."""
    hdr = parse_header(buf)
    total = HDR_SIZE + hdr.len + 4
    if len(buf) < total:
        raise ValueError("truncated frame")
    crc = struct.unpack_from("<I", buf, HDR_SIZE + hdr.len)[0]
    if crc != (zlib.crc32(buf[:HDR_SIZE + hdr.len]) & 0xFFFFFFFF):
        return False, STATUS_CRC_FAIL, b""
    status = buf[HDR_SIZE] if hdr.len else STATUS_OK
    data = buf[HDR_SIZE + 1: HDR_SIZE + hdr.len]
    return True, status, data


# --- payload (de)serialisation ---------------------------------------------

def pack_loop(slots) -> bytes:
    """3 FxSlot-like tuples (state, name:str, color:(r,g,b)) -> 42 bytes."""
    out = b""
    for st, name, color in slots:
        nb = name.encode("ascii", "replace")[:10].ljust(10, b"\0")
        out += bytes([st & 0xFF]) + nb + bytes(c & 0xFF for c in color)
    return out


def unpack_loop(data: bytes):
    """42 bytes -> list of (state, name:str, color:(r,g,b))."""
    slots = []
    for i in range(SLOTS_PER_LOOP):
        base = i * 14
        st = data[base]
        name = data[base + 1: base + 11].split(b"\0")[0].decode("ascii", "replace")
        color = tuple(data[base + 11: base + 14])
        slots.append((st, name, color))
    return slots


def unpack_params(data: bytes):
    """7 bytes each -> list of (ptype:int, value:int, name:str)."""
    out = []
    for i in range(len(data) // 7):
        b = data[i * 7: i * 7 + 7]
        out.append((b[0], b[1], b[2:7].split(b"\0")[0].decode("ascii", "replace")))
    return out


def parse_memstats(data: bytes):
    """GET_MEMSTATS payload -> dict (all LE u32).

    First 5 u32: effect sample-buffer pool in float32 slots, then the C heap
    (malloc) in bytes. Newer firmware appends 12 more u32 = per-slot effect
    struct bytes (index == fx_idx) so the GUI can show how much memory each
    allocated effect occupies (octave ~40 KB). Older firmware sends only the
    5, in which case fx_slot_sizes stays all-zero.
    """
    if len(data) < 20:
        raise ValueError(f"memstats payload too short ({len(data)} bytes)")
    pool_used, pool_total, heap_used, heap_free, heap_total = struct.unpack("<IIIII", data[:20])
    slot_sizes = [0] * 12
    if len(data) >= 20 + 12 * 4:
        slot_sizes = list(struct.unpack("<12I", data[20:20 + 12 * 4]))
    return {
        "pool_used": pool_used,
        "pool_total": pool_total,
        "heap_used": heap_used,
        "heap_free": heap_free,
        "heap_total": heap_total,
        "fx_slot_sizes": slot_sizes,
    }


def parse_cpu(data: bytes):
    """GET_CPULOAD payload -> dict (all LE u32).

    avg = headroom gauge (budget - EMA(cycles/sample)); it counts UP when the DSP
    is idle and DOWN to 0 when it runs over budget. peak = worst single sample's
    cycles; last = most recent sample's cycles; budget = cycles available per
    sample (11458 @ 48 kHz = 1/48000 s * 550 MHz). GUI bar = avg/budget
    (full = lots of headroom -> green, empty = pegged -> red).
    """
    if len(data) < 16:
        raise ValueError(f"cpuload payload too short ({len(data)} bytes)")
    avg, peak, last, budget = struct.unpack("<IIII", data[:16])
    return {"avg": avg, "peak": peak, "last": last, "budget": budget}


def parse_preset_savefile_chunk(data: bytes):
    """Parse GET_PRESET_SAVEFILE data: total byte count followed by a chunk."""
    if len(data) < 4:
        raise ValueError(f"preset-savefile response too short ({len(data)} bytes)")
    total = struct.unpack_from("<I", data)[0]
    chunk = data[4:]
    if not 0 < total <= MAX_PRESET_SAVEFILE_SIZE:
        raise ValueError(f"invalid preset-savefile size {total}")
    if len(chunk) > PRESET_SAVEFILE_CHUNK_SIZE or len(chunk) > total:
        raise ValueError(f"invalid preset-savefile chunk size {len(chunk)}")
    return total, chunk
