"""End-to-end probe of the new CDC commands on the real DSP.

Tests (firmware added 2026-11):
  0x26 PRESET_UP    - preset advances (A1 -> A2 ... wraps D9 -> A1)
  0x27 PRESET_DOWN  - preset rewinds
  0x28 SET_MODE     - mode A/B/C/D (payload 0..3, clamped)
  plus a HELLO / GET_INFO / GET_LOOP read-back sanity pass.

Usage:
  python probe_new_cmds.py            # auto-detect the DSP (VID 0483 PID 3042)
  python probe_new_cmds.py COM8       # explicit port
  python probe_new_cmds.py --mock     # run the same checks against the in-process mock
Exit code 0 = all pass.
"""
import sys

sys.path.insert(0, ".")

from sab_cdc import SabDevice, SabError  # noqa: E402


def check(label, ok, detail=""):
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {label}" + (f"  ({detail})" if detail else ""))
    return ok


def run_checks(dev: SabDevice) -> int:
    results = []

    # ---- hello / info -----------------------------------------------------
    pid, maj, mino = dev.hello()
    results.append(check("HELLO", pid != 0, f"protocol id 0x{pid:X}, fw {maj}.{mino}"))
    try:
        info = dev.get_info()
        results.append(check("GET_INFO", True, f"dsp fw {info['dsp_fw']} date {info['dsp_date']}"))
    except SabError as e:
        results.append(check("GET_INFO", False, str(e)))

    # ---- preset baseline ---------------------------------------------------
    p0 = dev.get_preset()
    print(f"  baseline preset: {p0.label!r}  (major={p0.major} minor={p0.minor} mode btn3={p0.btn3})")

    # ---- PRESET_UP (0x26) ---------------------------------------------------
    dev.preset_up()
    p1 = dev.get_preset()
    advanced = (
        (p1.major == p0.major and p1.minor == p0.minor + 1)
        or (p0.minor == 9 and p1.major == p0.major + 1 and p1.minor == 1)
        or (p0.major == ord("D") and p1.major == ord("A") and p1.minor == 1)  # D9 -> A1
    )
    results.append(check("PRESET_UP", advanced, f"{p0.label} -> {p1.label}"))

    # one more up, then one down to return to the first position
    dev.preset_up()
    p2 = dev.get_preset()
    dev.preset_down()
    p3 = dev.get_preset()
    back = (p3.major == p1.major and p3.minor == p1.minor)
    results.append(check("PRESET_DOWN", back, f"{p2.label} -> {p3.label} (expect {p1.label})"))

    # ---- SET_MODE (0x28) -----------------------------------------------------
    for m, name in ((0, "A"), (1, "B"), (2, "C"), (3, "D")):
        dev.set_mode(m)
        pm = dev.get_preset()
        results.append(check(f"SET_MODE {name}", pm.btn3 == m, f"btn3={pm.btn3}"))
    # out-of-range should clamp, not crash
    dev.set_mode(7)
    pm7 = dev.get_preset()
    results.append(check("SET_MODE clamp(7)", pm7.btn3 == 0 or pm7.btn3 == 3, f"btn3={pm7.btn3}"))
    dev.set_mode(0)  # leave in mode A

    # ---- loop read sanity ----------------------------------------------------
    ok_loops = True
    detail = []
    for n in (1, 2, 3, 4):
        try:
            loop = dev.get_loop(n)
            names = [s.name if not s.is_empty() else "-" for s in loop.slots]
            detail.append(f"L{n}:{''.join(names)}")
        except SabError as e:
            ok_loops = False
            detail.append(f"L{n}:ERR {e}")
    results.append(check("GET_LOOP 1-4", ok_loops, " ".join(detail)))

    return 0 if all(results) else 1


def main() -> int:
    if "--mock" in sys.argv:
        from sab_cdc.mock_device import MockTransport
        print("Mock device:")
        dev = SabDevice(MockTransport(), timeout=2.0)
    else:
        port = None
        for a in sys.argv[1:]:
            if a.upper().startswith("COM"):
                port = a
        print(f"Opening DSP (port={port or 'auto-detect 0483:3042'}) ...")
        try:
            dev = open_device(port)
        except SabError as e:
            print(f"  [FAIL] cannot open DSP: {e}")
            print("  -> plug the board's USB into the PC (the ST-Link cable does NOT carry CDC)")
            return 1
        print("Connected.")
    rc = run_checks(dev)
    dev.close()
    print("ALL PASS" if rc == 0 else "SOME CHECKS FAILED")
    return rc


def open_device(port=None, timeout=1.0):
    from sab_cdc.device import open_device as _open
    return _open(port, timeout=timeout)


if __name__ == "__main__":
    sys.exit(main())
