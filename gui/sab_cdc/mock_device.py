"""In-process mock of the SABv3 DSP for testing the PC stack without hardware.

MockTransport implements .read(n)/.write(b) (same duck type as a pyserial port)
and speaks the SABQ protocol exactly like the MCU handler will: it assembles
frames from the byte stream, validates magic/CRC, dispatches commands against
its internal state, and emits response frames that the SabDevice reads back.

State is seeded with the real firmware effect catalog (sab_intercom.c
IMPLEMENTED_FX_DATA) so the GUI exercises realistic data.
"""
import struct
import zlib

from .protocol import (
    build_frame, parse_header, parse_frame, HDR_SIZE,
    CMD_HELLO, CMD_GET_INFO, CMD_GET_PRESET, CMD_GET_LOOP, CMD_GET_PARAM,
    CMD_GET_BYPASS, CMD_GET_EFFECTS, CMD_GET_CURRENT_FX, CMD_GET_MEMSTATS,
    CMD_GET_CPULOAD, CMD_GET_PRESET_SAVEFILE, PRESET_SAVEFILE_CHUNK_SIZE,
    MAX_PRESET_SAVEFILE_SIZE,
    CMD_PRESET_RESTORE_BEGIN, CMD_PRESET_RESTORE_CHUNK,
    CMD_PRESET_RESTORE_COMMIT, CMD_PRESET_RESTORE_ABORT,
    PRESET_RESTORE_CHUNK_SIZE,
    CMD_SET_PARAM, CMD_SET_LOOP, CMD_SET_BYPASS,
    CMD_SAVE_PRESET, CMD_FW_UPDATE_REQ, CMD_SET_CURRENT_FX,
    CMD_PRESET_UP, CMD_PRESET_DOWN, CMD_SET_MODE,
    RSP_FLAG, STATUS_OK, STATUS_BAD_ARG, STATUS_BUSY,
)

# Real catalog from SABV3_APP/sabv3_/Core/Src/sab_intercom.c (IMPLEMENTED_FX_DATA)
EFFECT_CATALOG = [
    ("Flanger", (0, 255, 0)), ("MarkIIc", (0, 255, 0)), ("ImRe", (150, 75, 0)),
    ("hpf", (75, 0, 130)), ("bandpass", (75, 0, 130)), ("SIG_GEN", (10, 50, 50)),
    ("Ptchdtcr", (100, 100, 100)), ("Reverb", (0, 0, 255)),
    ("Envelope", (231, 111, 117)), ("Octave", (255, 0, 0)),
    ("CUSTOM_FX", (255, 0, 0)), ("Delay", (0, 0, 255)),
    ("Boost", (0, 200, 100)), ("Chorus", (0, 100, 50)),
    ("Overdrive", (0, 255, 0)), ("Fuzz", (255, 0, 0)),
    ("Tremolo", (0, 255, 0)), ("Pitcshft", (255, 0, 0)),
]

# Real param names per effect (from add_parameter() calls in SAB_effects/Src).
# Index = fx_idx (loop L slot S -> (L-1)*3+S); None entries are unused slots.
PARAM_NAMES = {
    "Overdrive": ["GAIN", "TGHT", "BASS", "MID", "TRE", "PRS", "VOL"],
    "MarkIIc": ["BASS", "MIDL", "TREB", "PRE", "LDRV", "MAST"],
    "ImRe": ["WET", "TIME", "MIX"],
    "Delay": ["FBK", "TIME", "MIX", "REV"],
    "Reverb": ["WET", "TIME", "MIX"],
    "Octave": ["SUB", "VOL", "UP"],
    "Flanger": ["RATE", "MAXD", "MIND", "MIX", "FB"],
    "Chorus": ["RATE", "MIX", "DPH", "OFS", "PHS"],
    "Boost": ["GAIN"],
    "Fuzz": ["VOL", "GAIN"],
    "Tremolo": ["SPD", "DPH", "TRI", "VOL"],
    "Pitcshft": ["VOL", "MIX", "SFT"],
    "hpf": ["FREQ", "Q", "GAIN"],
    "bandpass": ["FREQ", "Q", "GAIN"],
    "Envelope": ["VOL", "Q", "THS", "ATK", "RLS", "GA", "GR"],
    "SIG_GEN": ["FREQ", "AMP"],
}


class MockDSP:
    """The fake device side of the protocol."""

    def __init__(self):
        # major is an ASCII letter like the real firmware (A=65)
        self.preset = (65, 1, 0, 1)
        self.bypass = (0, 0, 0)
        self.current_fx = 0
        self.info = bytes([1, 3]) + b"03/10\0\0" + bytes([1, 0]) + b"26/10\0\0"
        # loops: list[4] of list[3] of (state, name, color)
        self.loops = [[(0, "", (0, 0, 0))] * 3 for _ in range(4)]
        # params: dict fx_idx -> list[(ptype, value, name)] x12
        self.params = {i: [(0, 0, "")] * 12 for i in range(12)}
        self.save_count = 0
        self.fw_update_requested = False
        # memstats = (pool_used, pool_total, heap_used, heap_free, heap_total);
        # seeded with the live DSP values read via pyocd on 2026-11-16.
        self.memstats = (0, 48000, 93248, 8184, 101432)
        # (avg, peak, last, budget). avg is the headroom gauge (budget -
        # EMA(cycles/sample)), not a load — mirrors the idle DSP reading
        # (~10072 headroom, ~1386 last cycles) so the GUI bar shows a realistic
        # near-full green when the DSP is idle.
        self.cpustats = (10072, 7944, 1415, 11458)
        # 45 x 324-byte preset_saves_tst records (mock-only flash image).
        self.preset_savefile = bytes(45 * 324)
        self.preset_savefile_offsets = []
        self.restore_staging = None
        self.restore_expected_crc = None
        self.restore_chunk_offsets = []
        self.restore_count = 0
        # per-slot effect struct bytes (12 slots, index = fx_idx); empty by
        # default — the real DSP fills these at runtime via GET_MEMSTATS.
        self.fx_slot_sizes = (0,) * 12
        # seed a demo preset: loop1 = Overdrive on + Delay off, loop3 = Chorus on
        self._seed_slot(0, "Overdrive", on=True)
        self._seed_slot(3, "Chorus", on=True)
        self.mode_states = [
            [[slot[0] for slot in loop] for loop in self.loops]
            for _ in range(4)
        ]
        self.mode_bypass = [self.bypass for _ in range(4)]

    def _seed_params(self, fx_idx, name):
        """Give a named effect its default parameter values (leaves slot state alone)."""
        names = PARAM_NAMES.get(name, [])
        ps = [(0, 0, "")] * 12
        for i, nm in enumerate(names[:12]):
            ptype = 2 if nm == "PHS" or nm == "TRI" else 1
            ps[i] = (ptype, 1 if ptype == 2 else 50, nm)
        self.params[fx_idx] = ps

    def _seed_slot(self, fx_idx, name, on=False):
        loop, slot = divmod(fx_idx, 3)
        color = next((c for n, c in EFFECT_CATALOG if n == name), (0, 0, 0))
        # Firmware fx_state_ten: FX_STATE_ON=0, FX_STATE_OFF=1.
        self.loops[loop][slot] = (0 if on else 1, name, color)
        self._seed_params(fx_idx, name)

    # ------------------------------------------------------------ protocol --
    def handle(self, frame: bytes) -> bytes:
        """One SABQ request frame in -> one response frame out."""
        hdr = parse_header(frame)
        ok, status, data = parse_frame(frame)
        cmd, seq, plen = hdr.cmd & 0x7F, hdr.seq, hdr.len
        pl = frame[HDR_SIZE: HDR_SIZE + plen]
        if not ok:
            return self._rsp(cmd, seq, STATUS_BAD_ARG)

        if cmd == CMD_HELLO:
            out = struct.pack("<IBB", 0x51424153, 1, 3)
            return self._rsp(cmd, seq, STATUS_OK, out)
        if cmd == CMD_GET_INFO:
            return self._rsp(cmd, seq, STATUS_OK, self.info)
        if cmd == CMD_GET_PRESET:
            return self._rsp(cmd, seq, STATUS_OK, bytes(self.preset))
        if cmd == CMD_GET_LOOP:
            if plen < 1 or not 1 <= pl[0] <= 4:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            out = b""
            for st, name, color in self.loops[pl[0] - 1]:
                nb = name.encode()[:10].ljust(10, b"\0")
                out += bytes([st]) + nb + bytes(color)
            return self._rsp(cmd, seq, STATUS_OK, out)
        if cmd == CMD_GET_PARAM:
            if plen < 2 or not 0 <= pl[0] <= 11:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            n = min(pl[1], 12)
            out = b""
            for ty, v, nm in self.params[pl[0]][:n]:
                out += bytes([ty, v]) + nm.encode()[:5].ljust(5, b"\0")
            return self._rsp(cmd, seq, STATUS_OK, out)
        if cmd == CMD_GET_BYPASS:
            return self._rsp(cmd, seq, STATUS_OK, bytes(self.bypass))
        if cmd == CMD_GET_EFFECTS:
            n = len(EFFECT_CATALOG)
            out = bytes([n])
            for name, color in EFFECT_CATALOG:
                nb = name.encode()[:10].ljust(10, b"\0")
                out += bytes([1]) + nb + bytes(color)
            return self._rsp(cmd, seq, STATUS_OK, out)
        if cmd == CMD_GET_CURRENT_FX:
            return self._rsp(cmd, seq, STATUS_OK, bytes([self.current_fx]))
        if cmd == CMD_GET_MEMSTATS:
            return self._rsp(cmd, seq, STATUS_OK,
                             struct.pack("<5I12I", *self.memstats, *self.fx_slot_sizes))
        if cmd == CMD_GET_CPULOAD:
            return self._rsp(cmd, seq, STATUS_OK,
                             struct.pack("<4I", *self.cpustats))
        if cmd == CMD_GET_PRESET_SAVEFILE:
            if plen != 4:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            offset = struct.unpack("<I", pl)[0]
            if offset >= len(self.preset_savefile):
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            self.preset_savefile_offsets.append(offset)
            chunk = self.preset_savefile[offset:offset + PRESET_SAVEFILE_CHUNK_SIZE]
            return self._rsp(cmd, seq, STATUS_OK,
                             struct.pack("<I", len(self.preset_savefile)) + chunk)

        if cmd == CMD_PRESET_RESTORE_BEGIN:
            if plen != 8:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            size, checksum = struct.unpack("<II", pl)
            if not 0 < size <= MAX_PRESET_SAVEFILE_SIZE or size != len(self.preset_savefile):
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            self.restore_staging = bytearray()
            self.restore_expected_crc = checksum
            self.restore_chunk_offsets = []
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_PRESET_RESTORE_CHUNK:
            if plen < 5 or plen > 4 + PRESET_RESTORE_CHUNK_SIZE or self.restore_staging is None:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            offset = struct.unpack_from("<I", pl)[0]
            chunk = pl[4:]
            if offset != len(self.restore_staging) or offset + len(chunk) > len(self.preset_savefile):
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            self.restore_chunk_offsets.append(offset)
            self.restore_staging.extend(chunk)
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_PRESET_RESTORE_COMMIT:
            if plen != 0 or self.restore_staging is None:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            if len(self.restore_staging) != len(self.preset_savefile):
                self.restore_staging = None
                self.restore_expected_crc = None
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            if zlib.crc32(self.restore_staging) & 0xFFFFFFFF != self.restore_expected_crc:
                self.restore_staging = None
                self.restore_expected_crc = None
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            self.preset_savefile = bytes(self.restore_staging)
            self.restore_count += 1
            self.restore_staging = None
            self.restore_expected_crc = None
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_PRESET_RESTORE_ABORT:
            self.restore_staging = None
            self.restore_expected_crc = None
            return self._rsp(cmd, seq, STATUS_OK)

        # --- writes -----------------------------------------------------
        if cmd == CMD_SET_PARAM:
            if plen < 3 or not 0 <= pl[0] <= 11 or not 1 <= pl[1] <= 12:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            ps = list(self.params[pl[0]])
            ty, _, nm = ps[pl[1] - 1]
            if ty == 0 and nm in ("", "NONE"):
                return self._rsp(cmd, seq, STATUS_BAD_ARG)   # writing an unused slot
            ps[pl[1] - 1] = (ty, pl[2], nm)
            self.params[pl[0]] = ps
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_SET_LOOP:
            if plen < 1 + 42 or not 1 <= pl[0] <= 4:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            slots = []
            for i in range(3):
                b = pl[1 + i * 14: 1 + (i + 1) * 14]
                st, name, color = b[0], b[1:11].split(b"\0")[0].decode(), tuple(b[11:14])
                slots.append((st, name, color))
            self.loops[pl[0] - 1] = slots
            mode = self.preset[2] & 3
            self.mode_states[mode][pl[0] - 1] = [slot[0] for slot in slots]
            # like the DSP rebuild: give new effects their default params
            for i, (st, name, _) in enumerate(slots):
                fx_idx = (pl[0] - 1) * 3 + i
                # Any named (non-NONE) effect gets default params when it moves
                # into an empty slot, regardless of on/off state -- a bypassed
                # effect still holds its parameters. Seed params only; the state
                # byte was already applied above.
                if name not in ("", "NONE") and self.params[fx_idx][0] == (0, 0, ""):
                    self._seed_params(fx_idx, name)
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_SET_BYPASS:
            if plen < 3:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            self.bypass = (pl[0] & 1, pl[1] & 1, pl[2] & 1)
            self.mode_bypass[self.preset[2] & 3] = self.bypass
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_SAVE_PRESET:
            self.save_count += 1
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_FW_UPDATE_REQ:
            self.fw_update_requested = True
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_SET_CURRENT_FX:
            if plen < 1 or pl[0] > 11:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            self.current_fx = pl[0]
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_PRESET_UP:
            mj, mn, b3, b4 = self.preset
            mn += 1
            if mn > 9:
                mn = 1
                mj = 65 if mj >= ord("D") else mj + 1
            self.preset = (mj, mn, b3, b4)
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_PRESET_DOWN:
            mj, mn, b3, b4 = self.preset
            mn -= 1
            if mn < 1:
                mn = 9
                mj = ord("D") if mj <= ord("A") else mj - 1
            self.preset = (mj, mn, b3, b4)
            return self._rsp(cmd, seq, STATUS_OK)
        if cmd == CMD_SET_MODE:
            if plen < 1:
                return self._rsp(cmd, seq, STATUS_BAD_ARG)
            mj, mn, b3, b4 = self.preset
            old_mode = b3 & 3
            self.mode_states[old_mode] = [[slot[0] for slot in loop] for loop in self.loops]
            new_mode = pl[0] & 3
            self.preset = (mj, mn, new_mode, b4)
            self.loops = [
                [(self.mode_states[new_mode][li][si], name, color)
                 for si, (_state, name, color) in enumerate(loop)]
                for li, loop in enumerate(self.loops)
            ]
            self.bypass = self.mode_bypass[new_mode]
            return self._rsp(cmd, seq, STATUS_OK)

        return self._rsp(cmd, seq, STATUS_BAD_ARG)

    def _rsp(self, cmd, seq, status, data=b""):
        payload = bytes([status]) + data
        return build_frame(cmd | RSP_FLAG, seq, payload)


class MockTransport:
    """Duck-typed serial port: feed frames in, read response bytes out."""

    def __init__(self):
        self.dsp = MockDSP()
        self._rx = b""       # bytes the "device" has sent, not yet read
        self._tx = b""       # device-side frame assembler buffer

    def write(self, data: bytes) -> int:
        self._tx += data
        while True:
            if len(self._tx) < HDR_SIZE:
                break
            try:
                hdr = parse_header(self._tx)
            except ValueError:
                self._tx = b""
                break
            need = HDR_SIZE + hdr.len + 4
            if len(self._tx) < need:
                break
            frame, self._tx = self._tx[:need], self._tx[need:]
            self._rx += self.dsp.handle(frame)
        return len(data)

    def read(self, n: int) -> bytes:
        out, self._rx = self._rx[:n], self._rx[n:]
        return out
