"""Portable JSON preset files for the SABv3 PC controller."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

PRESET_FORMAT = "sabv3-preset"
PRESET_VERSION = 1
MODES = "ABCD"
SLOT_COUNT = 12
MAX_PARAMS = 12


def _integer(value, field, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{field} must be an integer from {low} to {high}")
    return value


def validate_preset(data, effect_names=None):
    """Validate and return an independent, normalized version-1 snapshot."""
    if not isinstance(data, dict):
        raise ValueError("preset file must contain a JSON object")
    if data.get("format") != PRESET_FORMAT:
        raise ValueError(f"not a {PRESET_FORMAT} file")
    if data.get("version") != PRESET_VERSION:
        raise ValueError(f"unsupported preset version: {data.get('version')!r}")

    source = data.get("source_preset", "")
    if not isinstance(source, str) or len(source) > 8:
        raise ValueError("source_preset must be a short string")
    active_mode = data.get("active_mode")
    if active_mode not in MODES:
        raise ValueError("active_mode must be A, B, C, or D")

    slots = data.get("slots")
    if not isinstance(slots, list) or len(slots) != SLOT_COUNT:
        raise ValueError(f"slots must contain exactly {SLOT_COUNT} entries")
    allowed = set(effect_names) if effect_names is not None else None
    clean_slots = []
    for index, slot in enumerate(slots):
        if not isinstance(slot, dict):
            raise ValueError(f"slot {index + 1} must be an object")
        name = slot.get("name")
        if not isinstance(name, str) or len(name) > 10:
            raise ValueError(f"slot {index + 1} has an invalid effect name")
        if name in ("", "NONE"):
            name = ""
        elif allowed is not None and name not in allowed:
            raise ValueError(f"unknown effect in slot {index + 1}: {name}")

        params = slot.get("params")
        if not isinstance(params, list) or len(params) > MAX_PARAMS:
            raise ValueError(f"slot {index + 1} params must be a list of at most {MAX_PARAMS}")
        clean_params = []
        seen = set()
        for param in params:
            if not isinstance(param, dict):
                raise ValueError(f"slot {index + 1} parameter must be an object")
            pname = param.get("name")
            if not isinstance(pname, str) or not pname or len(pname) > 5:
                raise ValueError(f"slot {index + 1} has an invalid parameter name")
            if pname in seen:
                raise ValueError(f"duplicate parameter {pname!r} in slot {index + 1}")
            seen.add(pname)
            ptype = _integer(param.get("type"), "parameter type", 1, 2)
            value = _integer(param.get("value"), f"parameter {pname} value", 0, 255)
            if ptype == 2 and value not in (0, 1):
                raise ValueError(f"button parameter {pname} must be 0 or 1")
            clean_params.append({"name": pname, "type": ptype, "value": value})
        if not name and clean_params:
            raise ValueError(f"empty slot {index + 1} cannot contain parameters")
        clean_slots.append({"name": name, "params": clean_params})

    modes = data.get("modes")
    if not isinstance(modes, dict) or set(modes) != set(MODES):
        raise ValueError("modes must contain exactly A, B, C, and D")
    clean_modes = {}
    for letter in MODES:
        state = modes[letter]
        if not isinstance(state, dict):
            raise ValueError(f"mode {letter} must be an object")
        states = state.get("states")
        bypass = state.get("bypass")
        if not isinstance(states, list) or len(states) != SLOT_COUNT:
            raise ValueError(f"mode {letter} states must contain exactly {SLOT_COUNT} entries")
        if not isinstance(bypass, list) or len(bypass) != 3:
            raise ValueError(f"mode {letter} bypass must contain exactly 3 entries")
        clean_modes[letter] = {
            "states": [_integer(v, f"mode {letter} state", 0, 1) for v in states],
            "bypass": [_integer(v, f"mode {letter} bypass", 0, 1) for v in bypass],
        }

    return {
        "format": PRESET_FORMAT,
        "version": PRESET_VERSION,
        "source_preset": source,
        "active_mode": active_mode,
        "slots": clean_slots,
        "modes": clean_modes,
    }


def load_preset_file(path, effect_names=None):
    """Read and validate a preset JSON file selected by the user."""
    try:
        with Path(path).open("r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read preset file: {exc}") from exc
    return validate_preset(data, effect_names=effect_names)


def save_preset_file(path, data):
    """Validate then atomically write a UTF-8 JSON preset file."""
    clean = validate_preset(data)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(clean, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return target


def capture_device_preset(device, settle_s=0.05, sleep=None):
    """Read the current preset's chain, parameters, and A/B/C/D states."""
    import time

    pause = sleep or time.sleep
    preset = device.get_preset()
    active_index = int(preset.btn3) & 3
    slots = None
    modes = {}
    try:
        for mode_index, letter in enumerate(MODES):
            device.set_mode(mode_index)
            if settle_s:
                pause(settle_s)
            loops = [device.get_loop(n) for n in range(1, 5)]
            flat = [slot for loop in loops for slot in loop.slots]
            if slots is None:
                slots = []
                for index, slot in enumerate(flat):
                    name = "" if slot.is_empty() else slot.name
                    params = []
                    if name:
                        for param in device.get_params(index, MAX_PARAMS):
                            if param.is_used():
                                params.append({
                                    "name": param.name,
                                    "type": int(param.ptype),
                                    "value": int(param.value),
                                })
                    slots.append({"name": name, "params": params})
            modes[letter] = {
                "states": [0 if slot.is_empty() else int(slot.state != 0)
                           for slot in flat],
                "bypass": list(device.get_bypass()),
            }
    finally:
        device.set_mode(active_index)
    return validate_preset({
        "format": PRESET_FORMAT,
        "version": PRESET_VERSION,
        "source_preset": preset.label,
        "active_mode": MODES[active_index],
        "slots": slots,
        "modes": modes,
    })


def apply_device_preset(device, data, effect_names=None, settle_s=0.4, sleep=None):
    """Apply a file to the currently selected DSP preset, without flash-saving it."""
    import time
    from .device import FxSlot, LoopData

    catalog = device.get_effects()
    color_by_name = {fx.name: fx.color for fx in catalog if fx.name}
    allowed = set(effect_names) if effect_names is not None else set(color_by_name)
    snapshot = validate_preset(data, effect_names=allowed)
    pause = sleep or time.sleep
    slots = snapshot["slots"]

    def write_mode(mode_index, letter, settle):
        mode_data = snapshot["modes"][letter]
        for loop_index in range(4):
            fx_slots = []
            for slot_index in range(3):
                index = loop_index * 3 + slot_index
                saved = slots[index]
                name = saved["name"] or "NONE"
                color = color_by_name.get(name, (0, 0, 0))
                state = mode_data["states"][index] if saved["name"] else 0
                fx_slots.append(FxSlot(state, name, color))
            device.set_loop(loop_index + 1, LoopData(fx_slots))
        if settle:
            pause(settle_s)
        if settle:
            # Same-name writes sync the requested state after an effect rebuild.
            for loop_index in range(4):
                fx_slots = []
                for slot_index in range(3):
                    index = loop_index * 3 + slot_index
                    saved = slots[index]
                    name = saved["name"] or "NONE"
                    state = mode_data["states"][index] if saved["name"] else 0
                    fx_slots.append(FxSlot(state, name, color_by_name.get(name, (0, 0, 0))))
                device.set_loop(loop_index + 1, LoopData(fx_slots))
        device.set_bypass(*mode_data["bypass"])

    for mode_index, letter in enumerate(MODES):
        device.set_mode(mode_index)
        if settle_s:
            pause(min(settle_s, 0.05))
        write_mode(mode_index, letter, settle=(mode_index == 0))
        if settle_s:
            pause(settle_s)

    # Reapply parameters after every effect instance has been rebuilt. Match by
    # parameter name and type so a changed firmware parameter order is safe.
    for index, saved_slot in enumerate(slots):
        if not saved_slot["name"]:
            continue
        current = device.get_params(index, MAX_PARAMS)
        current_by_name = {p.name: p for p in current if p.is_used()}
        for param in saved_slot["params"]:
            actual = current_by_name.get(param["name"])
            if actual is None or int(actual.ptype) != param["type"]:
                raise ValueError(
                    f"parameter {param['name']} is not available on {saved_slot['name']}"
                )
            device.set_param(index, current.index(actual) + 1, param["value"])
    device.set_mode(MODES.index(snapshot["active_mode"]))
