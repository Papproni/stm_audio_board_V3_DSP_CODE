"""USB CDC transport + SABQ request/response + typed state API.

The typed API mirrors what the display unit does over I2C:
    get_preset / get_loop(n) / get_params(fx_idx, slots) / get_bypass /
    get_effects / get_info  — reads
    set_param / set_loop / set_bypass / save_preset / request_fw_update — writes

Transport is duck-typed (anything with .read(n)/.write(b)) so tests can use a
fake; open_device() wires up pyserial for the real board (VID 0483 PID 3042).
"""
import struct
import time
import zlib
from dataclasses import dataclass, field

from .protocol import (
    build_frame, parse_header, parse_frame, HDR_SIZE,
    CMD_HELLO, CMD_GET_INFO, CMD_GET_PRESET, CMD_GET_LOOP, CMD_GET_PARAM,
    CMD_GET_BYPASS, CMD_GET_EFFECTS, CMD_GET_CURRENT_FX, CMD_GET_MEMSTATS,
    CMD_GET_CPULOAD, CMD_GET_PRESET_SAVEFILE, PRESET_SAVEFILE_CHUNK_SIZE,
    parse_preset_savefile_chunk,
    CMD_PRESET_RESTORE_BEGIN, CMD_PRESET_RESTORE_CHUNK,
    CMD_PRESET_RESTORE_COMMIT, CMD_PRESET_RESTORE_ABORT,
    PRESET_RESTORE_CHUNK_SIZE, MAX_PRESET_SAVEFILE_SIZE,
    CMD_SET_PARAM, CMD_SET_LOOP, CMD_SET_BYPASS,
    CMD_SAVE_PRESET, CMD_FW_UPDATE_REQ, CMD_SET_CURRENT_FX,
    CMD_PRESET_UP, CMD_PRESET_DOWN, CMD_SET_MODE,
    STATUS_OK,
)

FLASH_OPERATION_TIMEOUT = 15.0


class SabError(RuntimeError):
    pass


@dataclass
class FxSlot:
    state: int = 0          # firmware byte: 0 = ON (active), 1 = OFF (bypassed); empty slots read back 0
    name: str = ""          # <= 10 chars
    color: tuple = (0, 0, 0)

    def is_empty(self) -> bool:
        # Firmware state byte: 0 = FX_STATE_ON (active), 1 = FX_STATE_OFF
        # (bypassed). An EMPTY slot reads back with state 0 as well, so
        # emptiness must be decided by name only -- never by the state byte.
        return self.name in ("", "NONE")


@dataclass
class LoopData:
    slots: list = field(default_factory=list)   # 3 x FxSlot


@dataclass
class FxParam:
    ptype: int = 0          # PARAM_UNUSED / PARAM_POT / PARAM_BTN
    value: int = 0          # 0..100
    name: str = ""

    def is_used(self):
        return self.ptype != 0 and self.name not in ("", "NONE")


@dataclass
class PresetNum:
    major: int = 0
    minor: int = 0
    btn3: int = 0
    btn4: int = 0

    @property
    def label(self) -> str:
        # The firmware stores the preset major as an ASCII letter
        # (A = 65): presets are A1..A9, B1..B9 ... D1..D9.  Render "A1"
        # instead of "65.01" (the old integer formatting).
        if 65 <= self.major <= 90:
            return f"{chr(self.major)}{self.minor}"
        return f"{self.major:02d}.{self.minor:02d}"


class SabDevice:
    """One outstanding request at a time (stop-and-wait)."""

    def __init__(self, transport, timeout=1.0):
        self.t = transport
        self.timeout = timeout
        self._seq = 0
        self._rx_buf = b""

    # ------------------------------------------------------------------ low
    def _request(self, cmd: int, payload: bytes, timeout: float | None = None) -> bytes:
        seq = self._seq & 0xFFFF
        self._seq += 1
        self.t.write(build_frame(cmd, seq, payload))
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while time.monotonic() < deadline:
            if len(self._rx_buf) >= HDR_SIZE:
                try:
                    hdr = parse_header(self._rx_buf)
                except ValueError:
                    self._rx_buf = b""          # desynced; wait for next magic
                    continue
                need = HDR_SIZE + hdr.len + 4
                while len(self._rx_buf) < need:
                    chunk = self.t.read(need - len(self._rx_buf))
                    if not chunk:
                        break
                    self._rx_buf += chunk
                if len(self._rx_buf) >= need:
                    frame, self._rx_buf = self._rx_buf[:need], self._rx_buf[need:]
                    ok, status, data = parse_frame(frame)
                    if not ok:
                        raise SabError("CRC fail on response")
                    if (hdr.cmd & 0x7F) != cmd or hdr.seq != seq:
                        continue                # stale/foreign frame
                    if status != STATUS_OK:
                        raise SabError(f"device returned status {status}")
                    return data
            chunk = self.t.read(64)
            if chunk:
                self._rx_buf += chunk
        raise SabError("timeout waiting for response")

    # ----------------------------------------------------------------- reads
    def hello(self):
        """Returns (protocol_id, fw_major, fw_minor)."""
        d = self._request(CMD_HELLO, b"")
        pid, maj, mino = struct.unpack_from("<IBB", d, 0)
        return pid, maj, mino

    def get_info(self) -> dict:
        d = self._request(CMD_GET_INFO, b"")
        # sab_info_tun: dsp ver major/minor + date(4), display ver major/minor + date(4)
        def _date(b):
            s = b.split(b"\0")[0].decode("ascii", "replace")
            return s if s.isprintable() else ""   # some firmwares store raw bytes -> blank, UI shows "—"
        return {
            "dsp_fw": f"{d[0]}.{d[1]}",
            "dsp_date": _date(d[2:6]),
            "display_fw": f"{d[6]}.{d[7]}",
            "display_date": _date(d[8:12]),
        }

    def close(self):
        """Close the underlying transport (best effort)."""
        c = getattr(self.t, "close", None)
        if callable(c):
            try:
                c()
            except Exception:  # noqa: BLE001
                pass

    def get_preset(self) -> PresetNum:
        d = self._request(CMD_GET_PRESET, b"")
        return PresetNum(*d[:4])

    def get_loop(self, n: int) -> LoopData:
        """n = 1..4. Returns 3 FxSlots (effect order in that loop)."""
        d = self._request(CMD_GET_LOOP, bytes([n]))
        from .protocol import unpack_loop
        return LoopData([FxSlot(st, name, col) for st, name, col in unpack_loop(d)])

    def get_params(self, fx_idx: int, count: int = 12) -> list:
        """fx_idx = 0..11 (loop L slot S -> idx (L-1)*3+S). Up to 12 FxParams."""
        d = self._request(CMD_GET_PARAM, bytes([fx_idx & 0xFF, count & 0xFF]))
        from .protocol import unpack_params
        return [FxParam(ty, v, nm) for ty, v, nm in unpack_params(d)]

    def get_current_fx(self) -> int:
        d = self._request(CMD_GET_CURRENT_FX, b"")
        return d[0]

    def get_bypass(self):
        """Returns (L12, L23, L34)."""
        d = self._request(CMD_GET_BYPASS, b"")
        return tuple(int(v != 0) for v in d[:3])

    def get_effects(self) -> list:
        """Effect catalog from the DSP — same list the display's add-effect screen shows."""
        d = self._request(CMD_GET_EFFECTS, b"")
        n = d[0]
        out = []
        for i in range(n):
            base = 1 + i * 14
            st = d[base]
            name = d[base + 1: base + 11].split(b"\0")[0].decode("ascii", "replace")
            color = tuple(d[base + 11: base + 14])
            out.append(FxSlot(st, name, color))
        return out

    def get_memstats(self) -> dict:
        """Dynamic memory usage: the effect sample-buffer pool (float slots)
        and the C heap (malloc), in bytes. Returns a dict from parse_memstats.
        Raises SabError on timeout / non-OK status (e.g. pre-0x18 firmware)."""
        from .protocol import parse_memstats
        d = self._request(CMD_GET_MEMSTATS, b"")
        return parse_memstats(d)

    def get_cpu(self) -> dict:
        """CPU headroom gauge (GET_CPULOAD): avg = budget - EMA(cycles/sample)
        (counts up when idle, down to 0 when over budget), plus peak/last sample
        cycles and the per-sample budget (11458 @ 48 kHz = 1/48000 s * 550 MHz). Raises
        SabError on firmware that predates GET_CPULOAD (0x19)."""
        from .protocol import parse_cpu
        d = self._request(CMD_GET_CPULOAD, b"")
        return parse_cpu(d)

    def get_preset_savefile(self) -> bytes:
        """Read the complete persisted DSP preset array in bounded CDC chunks."""
        data = bytearray()
        total_size = None
        while total_size is None or len(data) < total_size:
            offset = len(data)
            response = self._request(CMD_GET_PRESET_SAVEFILE, struct.pack("<I", offset))
            reported_size, chunk = parse_preset_savefile_chunk(response)
            if total_size is None:
                total_size = reported_size
            elif reported_size != total_size:
                raise SabError("preset savefile size changed during transfer")
            expected_chunk = min(PRESET_SAVEFILE_CHUNK_SIZE, total_size - offset)
            if len(chunk) != expected_chunk:
                raise SabError("invalid or truncated preset savefile chunk")
            data.extend(chunk)
        return bytes(data)

    def restore_preset_savefile(self, data: bytes) -> int:
        """Replace the DSP's complete flash-backed preset store from a backup.

        The DSP stages ordered chunks in RAM and does not erase flash until the
        final command passes the full-image CRC check.
        """
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("preset savefile must be bytes-like")
        raw = bytes(data)
        if not raw or len(raw) > MAX_PRESET_SAVEFILE_SIZE:
            raise ValueError(f"invalid preset savefile size {len(raw)}")
        checksum = zlib.crc32(raw) & 0xFFFFFFFF
        self._request(CMD_PRESET_RESTORE_BEGIN, struct.pack("<II", len(raw), checksum))
        try:
            for offset in range(0, len(raw), PRESET_RESTORE_CHUNK_SIZE):
                chunk = raw[offset:offset + PRESET_RESTORE_CHUNK_SIZE]
                self._request(CMD_PRESET_RESTORE_CHUNK,
                              struct.pack("<I", offset) + chunk)
            self._request(CMD_PRESET_RESTORE_COMMIT, b"",
                          timeout=max(self.timeout, FLASH_OPERATION_TIMEOUT))
        except Exception:
            try:
                self._request(CMD_PRESET_RESTORE_ABORT, b"")
            except Exception:
                pass
            raise
        return len(raw)

    # ----------------------------------------------------------------- writes
    def set_param(self, fx_idx: int, slot: int, value: int):
        """slot = 1..12 (matches FXPARAM register numbering)."""
        self._request(CMD_SET_PARAM, bytes([fx_idx & 0xFF, slot & 0xFF, value & 0xFF]))

    def set_loop(self, n: int, loop: LoopData):
        """Rewrite the whole effect order of loop n (1..4) — same as display."""
        from .protocol import pack_loop
        self._request(CMD_SET_LOOP, bytes([n]) + pack_loop(
            [(s.state, s.name, s.color) for s in loop.slots]))

    def set_bypass(self, l12: int, l23: int, l34: int):
        self._request(CMD_SET_BYPASS, bytes([l12 & 1, l23 & 1, l34 & 1]))

    def set_current_fx(self, fx_idx: int):
        self._request(CMD_SET_CURRENT_FX, bytes([fx_idx & 0xFF]))

    def preset_up(self):
        """Next preset - DSP runs the same call the FS1+FS2 chord makes."""
        self._request(CMD_PRESET_UP, b"")

    def preset_down(self):
        """Previous preset - DSP runs the same call the FS3+FS4 chord makes."""
        self._request(CMD_PRESET_DOWN, b"")

    def set_mode(self, mode: int):
        """Switch preset mode. mode = 0..3 -> A/B/C/D (out-of-range clamps to A)."""
        self._request(CMD_SET_MODE, bytes([mode & 0xFF]))

    def save_preset(self):
        self._request(CMD_SAVE_PRESET, b"",
                      timeout=max(self.timeout, FLASH_OPERATION_TIMEOUT))

    def request_fw_update(self):
        """Device resets into the bootloader; expect the COM port to disappear."""
        self._request(CMD_FW_UPDATE_REQ, b"")


def find_dsp(timeout=1.0):
    """Scan every COM port, return (port_name, SabDevice) for the first one
    that actually answers HELLO. Candidate order: the known app interface
    (VID 0483 / PID 3042) first, then other 0x0483 devices (e.g. ST-Link VCP),
    then everything else — so a wrong PID never beats a real HELLO.
    Each open/HELLO runs in a worker thread with a hard 5 s cap: phantom and
    Bluetooth COM ports can block on open() forever, and they must not stall
    the scan."""
    import serial
    import threading
    from serial.tools.list_ports import comports

    def _key(p):
        if (p.vid, p.pid) == (0x0483, 0x3042):
            return 0
        if p.vid == 0x0483:
            return 1
        return 2

    ports = sorted(list(comports()), key=_key)
    errors = []
    for p in ports:
        # Bluetooth ports (BTHENUM) never contain the DSP and can block on open.
        if 'BTHENUM' in (p.hwid or '').upper():
            errors.append(f"{p.device}: bluetooth port, skipped")
            continue
        result = {}

        def _probe(dev=p.device, out=result):
            try:
                s = serial.Serial(dev, timeout=0.05)
            except Exception as e:  # noqa: BLE001 — busy/permission; try next
                out['err'] = e
                return
            try:
                dev_obj = SabDevice(s, timeout=timeout)
                dev_obj.hello()
                dev_obj.port_name = dev
                out['dev'] = dev_obj
            except Exception as e:  # noqa: BLE001 — not a DSP; skip
                out['err'] = e
                try:
                    s.close()
                except Exception:  # noqa: BLE001
                    pass

        th = threading.Thread(target=_probe, daemon=True)
        th.start()
        th.join(5.0)
        if th.is_alive():
            errors.append(f"{p.device}: open/HELLO hung >5s, skipped")
            continue
        if 'dev' in result:
            return p.device, result['dev']
        errors.append(f"{p.device}: {result.get('err', 'no response')}")
    raise SabError("no DSP answering HELLO on any COM port"
                   + (": " + "; ".join(errors) if errors else " (no COM ports found)"))


def open_device(port: str | None = None, timeout=1.0) -> SabDevice:
    import serial  # pyserial — only needed for real hardware
    if port is None:
        _, dev = find_dsp(timeout=timeout)
        return dev
    dev = SabDevice(serial.Serial(port, timeout=0.05), timeout=timeout)
    dev.port_name = port
    return dev
