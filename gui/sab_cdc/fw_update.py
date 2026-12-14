"""Guarded USB-CDC application updater for DSP and display SABU targets."""
from __future__ import annotations

import struct
import time
import zlib
from dataclasses import dataclass
from typing import Callable

MAGIC = 0x55424153
CMD_HELLO, CMD_ERASE, CMD_WRITE, CMD_RESET, CMD_VERIFY = 1, 2, 3, 4, 5
APP_BASE = 0x08020000
DSP_APP_SIZE = 0x000C0000  # keep DSP preset sector 7 protected
DISPLAY_APP_SIZE = 0x000E0000
CHUNK = 256
FLASH_SECTOR_SIZE = 0x20000


@dataclass(frozen=True)
class Profile:
    name: str
    app_pid: tuple[int, ...]
    bl_pid: tuple[int, ...]
    app_hello: int
    bl_hello: int
    app_size: int


PROFILES = {
    "dsp": Profile("DSP", (0x2FC4, 0x3042), (0x2FBE,), 0xE0000, 0xC0000, DSP_APP_SIZE),
    "display": Profile("Display", (0x2FC1,), (0x2FC1,), 0xC0000, 0xE0000, DISPLAY_APP_SIZE),
}


def make_packet(command: int, sequence: int, payload: bytes = b"") -> bytes:
    header = struct.pack("<IBBHI", MAGIC, command, 0, len(payload), sequence)
    return header + payload + struct.pack("<I", zlib.crc32(header + payload) & 0xFFFFFFFF)


class FirmwareUpdater:
    """Only erases after USB identity and SABU HELLO identify the selected BL."""

    def __init__(self, profile: Profile, *, serial_module=None, ports_module=None,
                 log: Callable[[str], None] | None = None, sleep=time.sleep,
                 monotonic=time.monotonic,
                 progress: Callable[[str, int, str], None] | None = None):
        if serial_module is None:
            import serial as serial_module
        if ports_module is None:
            from serial.tools import list_ports as ports_module
        self.serial = serial_module
        self.ports = ports_module
        self.log = log or (lambda _msg: None)
        self.sleep, self.monotonic = sleep, monotonic
        self.progress = progress or (lambda _stage, _percent, _message: None)
        self.profile = profile
        self.sequence = 1
        self.port = None
        self.port_name = None
        self.role = None

    def _report(self, stage: str, percent: int, message: str) -> None:
        self.progress(stage, max(0, min(100, int(percent))), message)

    def _command(self, command: int, payload=b"", timeout=2.0, expect_reply=True):
        seq = self.sequence
        self.sequence += 1
        self.port.write(make_packet(command, seq, payload))
        self.port.flush()
        if not expect_reply:
            return None
        deadline = self.monotonic() + timeout
        received = bytearray()
        while self.monotonic() < deadline:
            chunk = self.port.read(max(1, 16 - len(received)))
            if chunk:
                received.extend(chunk)
            while len(received) >= 16:
                magic, response, status, _reserved, reply_seq, detail = struct.unpack("<IBBHII", received[:16])
                if magic == MAGIC and response == (command | 0x80) and reply_seq == seq:
                    if status:
                        raise RuntimeError(f"{self.profile.name} bootloader rejected command {command} (status {status})")
                    return detail
                del received[0]
        raise RuntimeError(f"Timed out waiting for {self.profile.name} bootloader response")

    def _ports(self):
        return list(self.ports.comports())

    def _open_probe(self, info):
        try:
            port = self.serial.Serial(info.device, 115200, timeout=0.15, write_timeout=2)
        except (self.serial.SerialException, OSError):
            return None
        try:
            self.port = port
            self.sequence = 1
            size = self._command(CMD_HELLO, timeout=0.8)
            pid = getattr(info, "pid", None)
            if pid in self.profile.app_pid and size == self.profile.app_hello:
                role = "app"
            elif pid in self.profile.bl_pid and size == self.profile.bl_hello:
                role = "bootloader"
            else:
                port.close()
                self.port = None
                return None
            self.port_name = info.device
            self.role = role
            return role
        except Exception:
            try:
                port.close()
            except Exception:
                pass
            self.port = None
            return None

    def _find_role(self, role: str, timeout_s: float):
        deadline = self.monotonic() + timeout_s
        reset_bl_retry = False
        while self.monotonic() < deadline:
            for info in self._ports():
                candidates = self.profile.app_pid if role == "app" else self.profile.bl_pid
                if getattr(info, "vid", None) != 0x0483 or getattr(info, "pid", None) not in candidates:
                    continue
                found = self._open_probe(info)
                if found == role:
                    return
                if found is None:
                    continue

                # Display app and BL share PID 0x2FC1. Never retain a port
                # opened while looking for the other role; that prevents the
                # fallback scan from reopening the same COM port.
                if role == "app" and found == "bootloader":
                    self._command(CMD_RESET, expect_reply=False)
                    self.port.close()
                    self.port = self.port_name = self.role = None
                    if not reset_bl_retry:
                        reset_bl_retry = True
                        self.log(f"{self.profile.name}: BL answered during app restart check; reset and retrying after idle window")
                        self.sleep(4.5)
                        break
                    raise RuntimeError(f"{self.profile.name} app did not appear; BL answered twice and was reset")

                self.port.close()
                self.port = self.port_name = self.role = None
                raise RuntimeError(f"{self.profile.name} {role} did not appear; {found} responder answered SABU HELLO")
            self.sleep(0.2)
        raise RuntimeError(f"{self.profile.name} {role} did not appear and answer SABU HELLO")

    @staticmethod
    def _validate_image(profile: Profile, image: bytes) -> bytes:
        if not isinstance(image, bytes) or len(image) < 8:
            raise ValueError(f"{profile.name} firmware must be a non-empty raw .bin image")
        if len(image) > profile.app_size:
            raise ValueError(f"{profile.name} firmware exceeds its {profile.app_size // 1024} KiB application partition")
        stack, reset = struct.unpack_from("<II", image)
        reset_pc = reset & ~1
        if not (0x24000000 <= stack <= 0x24050000 and stack % 8 == 0 and
                reset & 1 and APP_BASE <= reset_pc < APP_BASE + len(image)):
            raise ValueError(f"Invalid {profile.name} vector table; no flash operation was started")
        return image + b"\xFF" * ((-len(image)) % 32)

    def upload(self, image: bytes) -> str:
        padded = self._validate_image(self.profile, image)
        self._report("detecting", 0, f"{self.profile.name}: locating application or bootloader")
        if self.role is None:
            try:
                self._find_role("bootloader", 0.5)
            except RuntimeError:
                self._find_role("app", 2.0)
        if self.role == "app":
            self._report("entering-bootloader", 5, f"{self.profile.name}: requesting bootloader mode")
            self.log(f"{self.profile.name}: requesting bootloader on {self.port_name}")
            self._command(CMD_RESET, expect_reply=False)
            self.port.close()
            self.port = None
            self.role = None
            self._find_role("bootloader", 25)

        if self.role != "bootloader":
            raise RuntimeError(f"{self.profile.name}: bootloader identity was not verified")
        self.log(f"{self.profile.name}: bootloader identified; app partition {self.profile.app_size // 1024} KiB")
        size = self._command(CMD_HELLO)
        if size != self.profile.bl_hello:
            raise RuntimeError(f"{self.profile.name}: bootloader reported unexpected app area 0x{size:X}")
        self._report("erasing", 12, f"{self.profile.name}: bootloader verified; preparing application sectors")

        sectors = (len(padded) + FLASH_SECTOR_SIZE - 1) // FLASH_SECTOR_SIZE
        for sector in range(1, sectors + 1):
            self._command(CMD_ERASE, bytes([sector]), timeout=20)
            self.log(f"{self.profile.name}: erased application sector {sector}/{sectors}")
            self._report("erasing", 12 + int(13 * sector / sectors),
                         f"{self.profile.name}: erased application sector {sector}/{sectors}")
        self._report("writing", 25, f"{self.profile.name}: writing application firmware")
        for offset in range(0, len(padded), CHUNK):
            self._command(CMD_WRITE, struct.pack("<I", offset) + padded[offset:offset + CHUNK], timeout=8)
            written = min(offset + CHUNK, len(padded))
            self._report("writing", 25 + int(65 * written / len(padded)),
                         f"{self.profile.name}: wrote {written:,} of {len(padded):,} bytes")
        self._report("verifying", 91, f"{self.profile.name}: verifying flash CRC")
        expected = zlib.crc32(padded) & 0xFFFFFFFF
        actual = self._command(CMD_VERIFY, struct.pack("<II", 0, len(padded)), timeout=30)
        if actual != expected:
            raise RuntimeError(f"{self.profile.name} flash CRC mismatch: expected {expected:08X}, got {actual:08X}")
        self.log(f"{self.profile.name}: flash CRC verified ({expected:08X})")
        self._report("restarting", 95, f"{self.profile.name}: CRC verified; restarting application")
        self._command(CMD_RESET, expect_reply=False)
        self.port.close()
        self.port = None
        self.role = None
        # The display bootloader idles for 4 s before auto-jumping. Do not probe
        # it during that window: a HELLO intentionally holds it in update mode.
        self.sleep(4.5)
        self._find_role("app", 30)
        self.port.close()
        self.port = None
        self.role = None
        self.log(f"{self.profile.name}: application restarted and answered SABU HELLO")
        self._report("complete", 100, f"{self.profile.name}: update complete; application answered SABU HELLO")
        return self.profile.name
