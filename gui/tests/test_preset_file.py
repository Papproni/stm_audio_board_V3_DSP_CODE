import copy
import pytest

from sab_cdc import SabDevice
from sab_cdc.mock_device import MockTransport
from sab_cdc.preset_file import (
    PRESET_FORMAT, apply_device_preset, capture_device_preset,
    load_preset_file, save_preset_file, validate_preset,
)


def sample_preset():
    slots = [{"name": "", "params": []} for _ in range(12)]
    slots[0] = {
        "name": "Overdrive",
        "params": [
            {"name": "GAIN", "type": 1, "value": 173},
            {"name": "BOOST", "type": 2, "value": 1},
        ],
    }
    modes = {
        letter: {"states": [0] * 12, "bypass": [0, 1, 0]}
        for letter in "ABCD"
    }
    modes["B"]["states"][0] = 1
    return {
        "format": PRESET_FORMAT,
        "version": 1,
        "source_preset": "A1",
        "active_mode": "B",
        "slots": slots,
        "modes": modes,
    }


def test_valid_preset_file_preserves_all_modes_and_raw_parameter_values():
    source = sample_preset()
    result = validate_preset(source)
    assert result == source
    assert result["slots"][0]["params"][0]["value"] == 173
    assert result["modes"]["B"]["states"][0] == 1
    assert set(result["modes"]) == set("ABCD")


def test_preset_validation_rejects_unknown_effect_names():
    data = sample_preset()
    with pytest.raises(ValueError, match="unknown effect"):
        validate_preset(data, effect_names={"Delay"})


def test_preset_validation_rejects_out_of_range_values():
    data = sample_preset()
    data["slots"][0]["params"][0]["value"] = 256
    with pytest.raises(ValueError, match="value"):
        validate_preset(data)


def test_preset_validation_rejects_invalid_button_values():
    data = sample_preset()
    data["slots"][0]["params"][1]["value"] = 2
    with pytest.raises(ValueError, match="button"):
        validate_preset(data)


def test_preset_validation_does_not_mutate_input():
    source = sample_preset()
    original = copy.deepcopy(source)
    validate_preset(source)
    assert source == original


def test_preset_file_roundtrip_uses_user_selected_path(tmp_path):
    path = tmp_path / "my sounds" / "lead.sabpreset.json"
    save_preset_file(path, sample_preset())
    assert load_preset_file(path, effect_names={"Overdrive"}) == sample_preset()


def test_capture_includes_all_modes_params_and_restores_active_mode():
    dev = SabDevice(MockTransport())
    dev.set_param(0, 1, 177)
    dev.set_mode(1)
    dev.set_bypass(1, 0, 1)
    dev.set_mode(0)

    snapshot = capture_device_preset(dev, settle_s=0)

    assert snapshot["active_mode"] == "A"
    assert snapshot["slots"][0]["params"][0]["value"] == 177
    assert snapshot["modes"]["B"]["bypass"] == [1, 0, 1]
    assert dev.get_preset().btn3 == 0


def test_apply_restores_effect_chain_params_and_all_mode_states():
    dev = SabDevice(MockTransport())
    save_count = dev.t.dsp.save_count
    source = sample_preset()
    source["slots"][0]["params"] = [
        {"name": "GAIN", "type": 1, "value": 199},
    ]
    source["modes"]["B"]["states"][0] = 1
    source["modes"]["B"]["bypass"] = [1, 0, 1]
    source["active_mode"] = "B"

    apply_device_preset(dev, source, effect_names={"Overdrive", "Chorus"}, settle_s=0)

    assert dev.get_loop(1).slots[0].name == "Overdrive"
    assert dev.get_params(0)[0].value == 199
    assert dev.get_preset().btn3 == 1
    assert dev.get_loop(1).slots[0].state == 1
    assert dev.get_bypass() == (1, 0, 1)
    assert dev.t.dsp.save_count == save_count
