"""Guitar monitor engine for the web bridge (no GUI — RPC driven).

Direct real-time passthrough: SABv3 USB audio input -> PC output, run by
web/server.py so the browser controls it over the existing WebSocket.

Fallback chain (see windows-audio-monitoring skill): WASAPI exclusive
float32 -> int32 -> int16, WASAPI shared, input host API as-is, MME.
Device samplerate is read from the *mapped* entry (exclusive WASAPI
rejects non-native rates), and sd.Stream (not RawStream) is used so the
callback receives real numpy arrays.
"""
from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger("monitor")

# Name fragments identifying the DSP's USB audio, priority order, and known
# non-target families — the device may be absent; detection never guesses.
SAB_NAME_PATTERNS = ["sab", "stm32", "usb audio", "usbd", "audio board"]
NON_SAB_PATTERNS = ["realtek", "nvidia", "logitech", "microsoft", "camera"]

try:
    import sounddevice as sd
    HAVE_SD = True
except Exception as _sd_exc:                      # noqa: BLE001
    sd = None
    HAVE_SD = False
    _SD_IMPORT_ERROR = str(_sd_exc)


def detect_sab_input(devices) -> int | None:
    for rank, pat in enumerate(SAB_NAME_PATTERNS):
        for i, d in enumerate(devices):
            if d["max_input_channels"] < 1:
                continue
            name = d["name"].lower()
            if any(b in name for b in NON_SAB_PATTERNS):
                continue
            if pat in name:
                return i
    return None


class MonitorEngine:
    """One duplex stream; state is polled by the bridge for the web meter."""

    def __init__(self) -> None:
        self.stream = None
        self.gain = 1.0
        self.muted = False
        self.dtype = "float32"
        self.peak = 0.0
        self.xruns = 0
        self.mode = ""
        self.latency_ms = None
        self.in_dev = None
        self.out_dev = None
        self._scale = 1.0

    # -- devices -----------------------------------------------------------

    @staticmethod
    def available() -> bool:
        return HAVE_SD

    def scan(self) -> dict:
        if not HAVE_SD:
            return {"available": False, "error": f"sounddevice unavailable: {_SD_IMPORT_ERROR}"}
        devices = sd.query_devices()
        ins = [{"index": i, "name": d["name"], "rate": int(d["default_samplerate"]),
                "channels": int(d["max_input_channels"])}
               for i, d in enumerate(devices) if d["max_input_channels"] > 0]
        outs = [{"index": i, "name": d["name"], "rate": int(d["default_samplerate"]),
                 "channels": int(d["max_output_channels"])}
                for i, d in enumerate(devices) if d["max_output_channels"] > 0]
        sab = detect_sab_input(devices)
        out_default = None
        for ha in sd.query_hostapis():
            if "WASAPI" in ha["name"] and ha["default_output_device"] >= 0:
                out_default = ha["default_output_device"]
                break
        if out_default is None:
            out_default = sd.default.device[1]
        return {"available": True, "inputs": ins, "outputs": outs,
                "sab_input": sab, "default_output": out_default,
                "running": self.stream is not None}

    @staticmethod
    def _map_ha(dev_idx: int, ha_name: str) -> int | None:
        name = sd.query_devices(dev_idx)["name"]
        for ha_i, ha in enumerate(sd.query_hostapis()):
            if ha_name not in ha["name"]:
                continue
            for i, d in enumerate(sd.query_devices()):
                if d["hostapi"] == ha_i and d["name"] == name:
                    return i
        return None

    # -- stream ------------------------------------------------------------

    def _make(self, in_dev, out_dev, blocksize, mode, dtype):
        if mode == "wasapi-excl":
            extra, in_d, out_d = sd.WasapiSettings(exclusive=True), \
                self._map_ha(in_dev, "WASAPI"), self._map_ha(out_dev, "WASAPI")
        elif mode == "wasapi-shared":
            extra, in_d, out_d = sd.WasapiSettings(exclusive=False), \
                self._map_ha(in_dev, "WASAPI"), self._map_ha(out_dev, "WASAPI")
        elif mode == "asis":
            extra, in_d, out_d = None, in_dev, out_dev
            if sd.query_devices(in_dev)["hostapi"] != sd.query_devices(out_dev)["hostapi"]:
                raise RuntimeError("input and output are on different host APIs")
        else:  # mme
            extra, in_d, out_d = None, self._map_ha(in_dev, "MME"), self._map_ha(out_dev, "MME")
        if in_d is None or out_d is None:
            raise RuntimeError("device not present under requested host API")
        chan_in = min(2, sd.query_devices(in_d)["max_input_channels"]) or 2
        chan_out = min(2, sd.query_devices(out_d)["max_output_channels"]) or 2
        # Exclusive WASAPI only accepts the *mapped* device's native rate.
        rate = int(sd.query_devices(in_d)["default_samplerate"])
        return sd.Stream(channels=(chan_in, chan_out), samplerate=rate,
                         blocksize=blocksize, dtype=dtype,
                         device=(in_d, out_d), callback=self._callback,
                         extra_settings=extra)

    def start(self, in_dev: int, out_dev: int, blocksize: int, exclusive: bool) -> dict:
        if not HAVE_SD:
            raise RuntimeError(f"sounddevice unavailable: {_SD_IMPORT_ERROR}")
        self.stop()
        attempts = []
        if exclusive:
            attempts += [("float32", "wasapi-excl", "WASAPI exclusive"),
                         ("int32", "wasapi-excl", "WASAPI exclusive"),
                         ("int16", "wasapi-excl", "WASAPI exclusive")]
        attempts += [("float32", "wasapi-shared", "WASAPI shared"),
                     ("float32", "asis", "input host API"),
                     ("float32", "mme", "MME")]
        errors = []
        for dtype, mode, label in attempts:
            try:
                st = self._make(in_dev, out_dev, int(blocksize), mode, dtype)
            except Exception as e:               # noqa: BLE001
                errors.append(f"{label} {dtype}: {e}")
                continue
            # st.start() can ALSO fail (WASAPI exclusive rejects the format at
            # start, not at open) — that must fail this attempt, not the chain.
            try:
                st.start()
            except Exception as e:               # noqa: BLE001
                errors.append(f"{label} {dtype} start: {e}")
                try:
                    st.close()
                except Exception:                # noqa: BLE001
                    pass
                continue
            self.dtype = dtype
            self._scale = {"float32": 1.0, "int16": 32768.0, "int32": 2147483648.0}[dtype]
            self.mode = f"{label} {dtype} @ {int(st.samplerate)} Hz blk={int(blocksize)}"
            self.peak = 0.0
            self.xruns = 0
            self.in_dev, self.out_dev = int(in_dev), int(out_dev)
            self.stream = st
            try:
                self.latency_ms = sum(st.latency) * 1000.0
            except Exception:                    # noqa: BLE001
                self.latency_ms = None
            log.info("monitor started: %s", self.mode)
            status = self.status()
            status["fallbacks"] = errors
            return status
        raise RuntimeError("could not open monitor stream: " + " | ".join(errors))

    def stop(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:                    # noqa: BLE001
                pass
            self.stream = None
            log.info("monitor stopped")

    def set_level(self, gain=None, muted=None) -> None:
        if gain is not None:
            self.gain = max(0.0, min(1.5, float(gain)))
        if muted is not None:
            self.muted = bool(muted)

    def status(self) -> dict:
        running = self.stream is not None
        return {"running": running, "mode": self.mode, "peak": round(self.peak, 4),
                "xruns": self.xruns, "latency_ms": self.latency_ms,
                "gain": self.gain, "muted": self.muted,
                "in_dev": self.in_dev, "out_dev": self.out_dev}

    # -- audio callback ------------------------------------------------------

    def _callback(self, indata, outdata, frames, time_info, status):
        if status:
            self.xruns += 1
        gain = 0.0 if self.muted else self.gain
        np.multiply(indata, gain, out=outdata, casting="unsafe")
        a = np.abs(indata)
        self.peak = (int(a.max()) if a.size else 0) / self._scale

