"""Device driver tests against the in-process mock DSP (full protocol round-trip)."""
import pytest

from sab_cdc import SabDevice, SabError
from sab_cdc.mock_device import MockTransport


@pytest.fixture
def dev():
    return SabDevice(MockTransport(), timeout=2.0)


def test_hello(dev):
    pid, maj, mino = dev.hello()
    assert pid == 0x51424153 and (maj, mino) == (1, 3)


def test_get_preset(dev):
    p = dev.get_preset()
    assert (p.major, p.minor, p.btn3, p.btn4) == (65, 1, 0, 1)   # A1, firmware stores major as ASCII 'A'=65
    assert p.label == "A1"   # major 65 = 'A', firmware ASCII-letter convention


def test_get_loop_seed(dev):
    L1 = dev.get_loop(1)
    assert len(L1.slots) == 3
    assert L1.slots[0].name == "Overdrive" and L1.slots[0].state == 0   # FX_STATE_ON=0
    assert L1.slots[0].color == (0, 255, 0)
    assert L1.slots[1].is_empty()


def test_get_params_seed(dev):
    ps = dev.get_params(0, 12)   # fx_idx 0 = Overdrive
    used = [p for p in ps if p.is_used()]
    assert [p.name for p in used][:3] == ["GAIN", "TGHT", "BASS"]
    assert all(p.value == 50 for p in used)


def test_set_param_roundtrip(dev):
    dev.set_param(0, 1, 42)      # Overdrive GAIN -> 42
    ps = dev.get_params(0, 12)
    assert ps[0].value == 42 and ps[0].name == "GAIN"


def test_set_param_rejects_unused_slot(dev):
    with pytest.raises(SabError):
        dev.set_param(0, 8, 50)   # Overdrive only has 7 params


def test_set_loop_changes_effect_order(dev):
    L1 = dev.get_loop(1)
    L1.slots[1].state = 1
    L1.slots[1].name = "Delay"
    L1.slots[1].color = (0, 0, 255)
    dev.set_loop(1, L1)
    again = dev.get_loop(1)
    assert [s.name for s in again.slots] == ["Overdrive", "Delay", ""]
    # new effect got its default params from the mock's rebuild logic
    ps = dev.get_params(1, 12)   # fx_idx 1 = loop1 slot2 = Delay now
    assert [p.name for p in ps if p.is_used()][:3] == ["FBK", "TIME", "MIX"]


def test_set_loop_bad_arg(dev):
    from sab_cdc.device import LoopData
    with pytest.raises(SabError):
        dev.set_loop(5, LoopData())


def test_bypass_roundtrip(dev):
    dev.set_bypass(1, 0, 1)
    assert dev.get_bypass() == (1, 0, 1)

def test_bypass_nonzero_firmware_bytes_are_on(dev):
    dev.t.dsp.bypass = (255, 0, 1)
    assert dev.get_bypass() == (1, 0, 1)


def test_effects_catalog(dev):
    cat = dev.get_effects()
    names = [f.name for f in cat]
    assert "Overdrive" in names and "Reverb" in names
    assert len(cat) == 18


def test_save_and_fw_update(dev):
    dsp = dev.t.dsp
    before = dsp.save_count
    dev.save_preset()
    assert dsp.save_count == before + 1
    dev.request_fw_update()
    assert dsp.fw_update_requested


def test_save_preset_uses_flash_operation_timeout():
    from sab_cdc.protocol import CMD_SAVE_PRESET

    dev = SabDevice(MockTransport(), timeout=1.0)
    calls = []

    def record_request(cmd, payload, timeout=None):
        calls.append((cmd, timeout))
        return b""

    dev._request = record_request
    dev.save_preset()

    assert calls == [(CMD_SAVE_PRESET, 15.0)]


def test_preset_restore_commit_uses_flash_operation_timeout():
    from sab_cdc.protocol import CMD_PRESET_RESTORE_COMMIT

    dev = SabDevice(MockTransport(), timeout=1.0)
    calls = []

    def record_request(cmd, payload, timeout=None):
        calls.append((cmd, timeout))
        return b""

    dev._request = record_request
    dev.restore_preset_savefile(bytes(480))

    commit = [call for call in calls if call[0] == CMD_PRESET_RESTORE_COMMIT]
    assert commit == [(CMD_PRESET_RESTORE_COMMIT, 15.0)]


def test_stale_response_ignored():
    """A foreign/stale frame in the stream must be skipped, not returned."""
    from sab_cdc.protocol import build_frame, CMD_GET_PRESET, RSP_FLAG

    class SneakyTransport(MockTransport):
        def write(self, data):
            n = super().write(data)
            # inject a stale response with an old seq right after our request
            self._rx += build_frame(CMD_GET_PRESET | RSP_FLAG, seq=0xFFFF, payload=b"\xff\xff\xff\xff")
            return n

    d = SabDevice(SneakyTransport(), timeout=2.0)
    p = d.get_preset()
    assert (p.major, p.minor) == (65, 1)   # A1


def test_info(dev):
    info = dev.get_info()
    assert info["dsp_fw"] == "1.3"


def test_get_cpu(dev):
    cpu = dev.get_cpu()
    # mock seeds (avg, peak, last, budget) = (10072, 7944, 1415, 11458) —
    # budget 11458 = 550 MHz / 48 kHz per-sample cycles
    assert cpu["budget"] == 11458
    assert cpu["avg"] == 10072 and cpu["peak"] == 7944 and cpu["last"] == 1415
