"""Host-side tests for the guarded DSP/display SABU updater."""
import struct
import sys
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sab_cdc.fw_update import (  # noqa: E402
    APP_BASE, CMD_ERASE, CMD_HELLO, CMD_RESET, CMD_WRITE,
    DISPLAY_APP_SIZE, DSP_APP_SIZE, FirmwareUpdater, PROFILES, make_packet,
)


class FakePort:
    def __init__(self, device):
        self.device = device
        self.rx = bytearray()
        self.close_count = 0

    def write(self, packet):
        magic, cmd, _reserved, length, seq = struct.unpack("<IBBHI", packet[:12])
        payload = packet[12:12 + length]
        crc, = struct.unpack_from("<I", packet, 12 + length)
        assert magic == 0x55424153
        assert crc == zlib.crc32(packet[:12 + length]) & 0xFFFFFFFF
        detail, status = 0, 0
        if cmd == CMD_HELLO:
            detail = self.device.profile.app_hello if self.device.mode == "app" else self.device.profile.bl_hello
        elif cmd == CMD_RESET:
            self.device.mode = "bootloader" if self.device.mode == "app" else "app"
            return len(packet)
        elif cmd == CMD_ERASE:
            sector = payload[0]
            self.device.erased.append(sector)
            start = (sector - 1) * 0x20000
            self.device.flash[start:start + 0x20000] = b"\xFF" * 0x20000
            detail = sector
        elif cmd == CMD_WRITE:
            offset, = struct.unpack_from("<I", payload)
            self.device.flash[offset:offset + len(payload) - 4] = payload[4:]
        elif cmd == 5:
            offset, size = struct.unpack("<II", payload)
            detail = zlib.crc32(self.device.flash[offset:offset + size]) & 0xFFFFFFFF
        else:
            status = 11
        self.rx.extend(struct.pack("<IBBHII", 0x55424153, cmd | 0x80, status, 0, seq, detail))
        return len(packet)

    def flush(self):
        pass

    def read(self, n):
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    def close(self):
        self.close_count += 1


class FakeDevice:
    def __init__(self, profile):
        self.profile = profile
        self.mode = "app"
        self.erased = []
        self.flash = bytearray(b"\xFF" * profile.app_size)
        self.port = FakePort(self)


class FakePorts:
    def __init__(self, device):
        self.device = device

    def comports(self):
        if self.device.mode == "app":
            pid = 0x2FC4 if self.device.profile.name == "DSP" else 0x2FC1
        else:
            pid = 0x2FBE if self.device.profile.name == "DSP" else 0x2FC1
        return [SimpleNamespace(device="COM_FAKE", vid=0x0483, pid=pid)]


class FakeSerialModule:
    SerialException = OSError

    def __init__(self, device):
        self.device = device

    def Serial(self, *_args, **_kwargs):
        return self.device.port


def valid_image(size=32):
    data = bytearray(b"\xA5" * size)
    struct.pack_into("<II", data, 0, 0x24050000, APP_BASE + 9)
    return bytes(data)


class FirmwareUpdaterTests(unittest.TestCase):
    def test_packet_crc_and_layout(self):
        frame = make_packet(CMD_WRITE, 9, b"abc")
        magic, cmd, reserved, length, seq = struct.unpack("<IBBHI", frame[:12])
        self.assertEqual((magic, cmd, reserved, length, seq), (0x55424153, CMD_WRITE, 0, 3, 9))
        self.assertEqual(struct.unpack_from("<I", frame, 15)[0], zlib.crc32(frame[:15]) & 0xFFFFFFFF)

    def test_profiles_keep_partition_bounds(self):
        self.assertEqual(DSP_APP_SIZE, 0xC0000)
        self.assertEqual(DISPLAY_APP_SIZE, 0xE0000)
        self.assertEqual(PROFILES["dsp"].app_hello, PROFILES["display"].bl_hello)
        self.assertEqual(PROFILES["display"].app_hello, PROFILES["dsp"].bl_hello)

    def test_shared_pid_wrong_role_probe_closes_port_for_next_scan(self):
        profile = PROFILES["display"]
        fake = FakeDevice(profile)
        updater = FirmwareUpdater(profile, serial_module=FakeSerialModule(fake),
                                  ports_module=FakePorts(fake), sleep=lambda _s: None,
                                  monotonic=__import__("time").monotonic)
        with self.assertRaisesRegex(RuntimeError, "bootloader did not appear"):
            updater._find_role("bootloader", 0.1)
        self.assertEqual(fake.port.close_count, 1)
        self.assertIsNone(updater.port)
        updater.monotonic = __import__("time").monotonic
        updater._find_role("app", 0.1)
        self.assertEqual(updater.role, "app")

    def test_app_wait_releases_bootloader_and_retries_after_reset(self):
        profile = PROFILES["display"]
        fake = FakeDevice(profile)
        fake.mode = "bootloader"
        updater = FirmwareUpdater(profile, serial_module=FakeSerialModule(fake),
                                  ports_module=FakePorts(fake), sleep=lambda _s: None,
                                  monotonic=__import__("time").monotonic)
        updater._find_role("app", 10.0)
        self.assertEqual(updater.role, "app")
        self.assertGreaterEqual(fake.port.close_count, 1)

    def test_invalid_vectors_and_oversize_rejected_before_transport(self):
        with self.assertRaises(ValueError):
            FirmwareUpdater._validate_image(PROFILES["dsp"], b"bad image")
        with self.assertRaises(ValueError):
            FirmwareUpdater._validate_image(PROFILES["dsp"], valid_image(DSP_APP_SIZE + 1))
        with self.assertRaises(ValueError):
            FirmwareUpdater._validate_image(PROFILES["display"], struct.pack("<II", 0, 0) + b"\x00" * 24)

    def _full_fake_update(self, target):
        profile = PROFILES[target]
        fake = FakeDevice(profile)
        updater = FirmwareUpdater(profile, serial_module=FakeSerialModule(fake), ports_module=FakePorts(fake), sleep=lambda _s: None)
        image = valid_image(0x20001)
        self.assertEqual(updater.upload(image), profile.name)
        self.assertEqual(fake.erased, [1, 2])
        expected = image + b"\xFF" * ((-len(image)) % 32)
        self.assertEqual(fake.flash[:len(expected)], expected)

    def test_dsp_upload_verifies_crc_and_sector_bounds(self):
        self._full_fake_update("dsp")

    def test_display_upload_verifies_crc_and_sector_bounds(self):
        self._full_fake_update("display")

    def test_progress_callback_reports_upload_stages_and_finishes_at_100(self):
        profile = PROFILES["dsp"]
        fake = FakeDevice(profile)
        events = []
        updater = FirmwareUpdater(
            profile,
            serial_module=FakeSerialModule(fake),
            ports_module=FakePorts(fake),
            sleep=lambda _s: None,
            progress=lambda stage, percent, message: events.append((stage, percent, message)),
        )
        updater.upload(valid_image(0x20001))
        stages = {stage for stage, _percent, _message in events}
        self.assertTrue({"detecting", "erasing", "writing", "verifying", "restarting", "complete"} <= stages)
        percents = [percent for _stage, percent, _message in events]
        self.assertEqual(percents, sorted(percents))
        self.assertEqual(percents[-1], 100)


if __name__ == "__main__":
    unittest.main()
