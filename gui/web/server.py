#!/usr/bin/env python3
"""SABv3 web bridge — Python owns the board, HTML owns the GUI.

The browser GUI (multieffect.html) talks to this process over a WebSocket on
the same origin. THIS process owns the USB-CDC serial port and the SABQ
protocol (reusing ``sab_cdc.device.SabDevice``), so none of the browser's Web
Serial problems apply — no secure context, no user-gesture ``requestPort``,
no "The port is already open". One ``aiohttp`` app serves both the page and
the socket on one port.

Run (works from any directory):

    py -3.11 C:\\Projects\\_SABv3\\sandbox\\ai\\sab_cdc_pc\\web\\server.py [PORT] [OPTIONS]

Options:
    PORT            e.g. ``COM5``   (default: auto-detect the SABv3 DSP, VID 0483/PID 3042)
    --mock          simulated device, no hardware needed
    --host H        bind address (default 127.0.0.1)
    --port N        HTTP/WS port (default 8321)

Then open  http://127.0.0.1:8321/     (append ``?nodev`` to force demo mode)

Design notes
------------
* ``SabDevice`` is synchronous (pyserial). Every serial op is run in a worker
  thread via ``asyncio.to_thread`` and serialised through one ``asyncio.Lock``
  so the event loop never blocks and reads/writes can never interleave.
* The poll path preserves the original control behavior, including the
  ``sel_empty`` guard: GET_PARAM is NEVER issued for an empty slot, or the DSP
  hard-faults and drops USB.
* On WebSocket disconnect the COM port is released so it can be re-acquired on
  the next page load (no stale lock, no "already open").
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

WEB_DIR = Path(__file__).resolve().parent          # .../sab_cdc_pc/web
ROOT = WEB_DIR.parent                              # .../sab_cdc_pc  -> put on sys.path
sys.path.insert(0, str(ROOT))

from aiohttp import web                                   # noqa: E402
from sab_cdc.protocol import (  # noqa: E402
    NUM_LOOPS, SLOTS_PER_LOOP, MAX_PARAMS, MAX_PRESET_SAVEFILE_SIZE,
)
from sab_cdc.device import SabDevice, open_device, SabError, LoopData, FxSlot  # noqa: E402
from sab_cdc.mock_device import MockTransport             # noqa: E402
from sab_cdc.fw_update import FirmwareUpdater, PROFILES  # noqa: E402
from sab_cdc.preset_file import (  # noqa: E402
    apply_device_preset, capture_device_preset,
)
from web.monitor import MonitorEngine                     # noqa: E402

log = logging.getLogger("bridge")
logging.basicConfig(level=logging.INFO, format="[bridge] %(levelname)s %(message)s")

# CLI config (defaults; main() overrides). The browser's {type:"connect"} RPC
# falls back to these, so the serial port is chosen HERE, not in the browser.
CFG: dict = {"port": None, "mock": False}
_FW_PROGRESS_LOCK = threading.Lock()
_FW_PROGRESS = {
    "active": False,
    "percent": 0,
    "device": "",
    "stage": "idle",
    "message": "Ready for firmware update.",
}


def _set_fw_progress(**values) -> dict:
    with _FW_PROGRESS_LOCK:
        _FW_PROGRESS.update(values)
        return dict(_FW_PROGRESS)


def _get_fw_progress() -> dict:
    with _FW_PROGRESS_LOCK:
        return dict(_FW_PROGRESS)


def _slot_obj(s: FxSlot) -> dict:
    c = s.color
    return {"state": int(s.state), "name": s.name, "color": [int(c[0]), int(c[1]), int(c[2])]}


class Bridge:
    """Owns one ``SabDevice``. All serial work is serialised + off-loop."""

    def __init__(self) -> None:
        self.dev: SabDevice | None = None
        self.profiler_active = False
        self.port_name: str | None = None
        self._last_loops: list[LoopData] | None = None   # for the empty-slot guard

    async def update_firmware(self, updates: dict[str, bytes]) -> list[str]:
        if CFG["mock"]:
            raise SabError("Firmware upload is disabled in mock mode")
        if not updates or any(name not in PROFILES for name in updates):
            raise SabError("Select a DSP and/or Display firmware .bin file")
        _set_fw_progress(active=True, percent=0, device="", stage="validating",
                         message="Validating selected firmware image(s).")
        try:
            for name, image in updates.items():
                FirmwareUpdater._validate_image(PROFILES[name], image)
        except Exception as exc:
            _set_fw_progress(active=False, stage="failed", message=str(exc))
            raise
        async with self._lock:
            return await asyncio.to_thread(self._update_firmware_sync, updates)

    def _update_firmware_sync(self, updates: dict[str, bytes]) -> list[str]:
        reconnect_dsp = self.dev is not None and not CFG["mock"]
        self._close_sync()
        completed = []
        failure = None
        targets = [name for name in ("dsp", "display") if name in updates]
        _set_fw_progress(active=True, percent=0, device="", stage="starting",
                         message="Preparing selected firmware update(s).")
        try:
            for target_index, name in enumerate(targets):
                def report(stage: str, percent: int, message: str, *, target=name, index=target_index) -> None:
                    overall = round(100 * (index + percent / 100) / len(targets))
                    _set_fw_progress(active=True, percent=overall,
                                     device=PROFILES[target].name, stage=stage, message=message)

                updater = FirmwareUpdater(PROFILES[name], log=log.info, progress=report)
                completed.append(updater.upload(updates[name]))
        except Exception as exc:  # noqa: BLE001
            failure = exc
        finally:
            # USB may renumber after reset; only reacquire if a DSP session existed.
            CFG["port"] = None
            if reconnect_dsp:
                try:
                    self._connect_and_read()
                except Exception as reconnect_error:  # noqa: BLE001
                    self._close_sync()
                    if failure is None:
                        failure = SabError(f"firmware step completed {completed}, but DSP reconnect failed: {reconnect_error}")
        if failure is not None:
            _set_fw_progress(active=False, stage="failed", message=str(failure))
            raise failure
        _set_fw_progress(active=False, percent=100, device="", stage="complete",
                         message=f"Update complete: {', '.join(completed)}.")
        return completed

    async def _run(self, fn, *args):
        async with self._lock:
            return await asyncio.to_thread(fn, *args)

    _lock = asyncio.Lock()

    # ---- connect / close -------------------------------------------------
    def _close_sync(self) -> None:
        if self.dev is not None:
            try:
                self.dev.close()
            except Exception:                              # noqa: BLE001
                pass
            self.dev = None
            self.port_name = None

    def _connect_and_read(self):
        """Open the port (with retry), talk HELLO, then grab info+catalog in one
        thread so nothing interleaves. Returns (port_name, info, catalog)."""
        self._close_sync()
        mock, port = CFG["mock"], CFG["port"]
        dev = None
        last_err: Exception | None = None
        for _ in range(3):            # Windows sometimes needs a beat to re-grant COM5
            try:
                dev = SabDevice(MockTransport()) if mock else open_device(port)
                dev.hello()            # raises unless the DSP is really answering
                break
            except Exception as e:     # noqa: BLE001
                last_err, dev = e, None
                time.sleep(0.4)
        if dev is None:
            raise SabError(f"cannot open board: {last_err}")
        self.dev = dev
        self.port_name = getattr(dev, "port_name", None) or (port or "mock")
        info = dev.get_info()
        cat = dev.get_effects()
        catalog = [{"name": s.name, "color": list(s.color)} for s in cat if s.name and s.name.strip()]
        return self.port_name, {"build": info.get("dsp_fw", "—"), "release": info.get("dsp_date", "—")}, catalog

    async def connect(self) -> dict:
        name, info, catalog = await self._run(self._connect_and_read)
        log.info("connected: %s (build %s, %d effects)", name, info["build"], len(catalog))
        return {"fw": name, "info": info, "catalog": catalog, "mock": CFG["mock"]}

    # ---- poll (including the empty selection guard) --------------------
    def _poll_sync(self, fx: int) -> dict:
        d = self.dev
        preset = d.get_preset()
        loops = [d.get_loop(n) for n in range(1, NUM_LOOPS + 1)]
        self._last_loops = loops
        bypass = d.get_bypass()
        try:
            mem = d.get_memstats()
        except Exception:                                # noqa: BLE001
            mem = None
        try:
            cpu = d.get_cpu()
        except Exception:                                # noqa: BLE001
            cpu = None
        cur = d.get_current_fx()
        # CRITICAL: never GET_PARAM an EMPTY slot —
        # the DSP hard-faults and wedges USB. Mirror the guard exactly.
        li, si = fx // SLOTS_PER_LOOP, fx % SLOTS_PER_LOOP
        sel_empty = not (
            0 <= li < NUM_LOOPS
            and 0 <= si < SLOTS_PER_LOOP
            and loops[li].slots[si] is not None
            and not loops[li].slots[si].is_empty()
        )
        params: list = []
        if not sel_empty:
            params = [[int(p.ptype), int(p.value), p.name] for p in d.get_params(fx, MAX_PARAMS)]
        return {
            "preset": {"major": int(preset.major), "minor": int(preset.minor), "mode": int(preset.btn3 & 3)},
            "loops": [[_slot_obj(s) for s in ld.slots] for ld in loops],
            "bypass": [int(b) for b in bypass],
            "currentFx": int(cur),
            "params": params,
            "mem": mem,
            "cpu": cpu,
            "port": self.port_name,
        }

    async def poll(self, fx: int) -> dict:
        return await self._run(self._poll_sync, fx)

    async def preset_snapshot(self) -> dict:
        """Read the complete current preset for export, including all modes."""
        return await self._run(capture_device_preset, self.dev)

    async def preset_savefile(self) -> dict:
        """Read the full flash-backed preset array through the chunked CDC GET."""
        raw = await self._run(lambda: self.dev.get_preset_savefile())
        return {
            "format": "sabv3-preset-savefile",
            "version": 1,
            "size": len(raw),
            "data_base64": base64.b64encode(raw).decode("ascii"),
        }

    async def restore_preset_savefile(self, raw: bytes) -> dict:
        """Restore a complete preset array after the DSP validates its CRC."""
        size = await self._run(lambda: self.dev.restore_preset_savefile(raw))
        return {"size": size}

    # ---- writes ----------------------------------------------------------
    def _write_sync(self, op: str, a: dict) -> None:
        d = self.dev
        if op == "set_param":
            d.set_param(int(a["fx"]), int(a["slot"]), int(a["value"]))
        elif op == "set_loop":
            slots = [
                FxSlot(int(s["state"]), str(s["name"]),
                       (int(s["color"][0]), int(s["color"][1]), int(s["color"][2])))
                for s in a["slots"]
            ]
            d.set_loop(int(a["loop"]), LoopData(slots))
        elif op == "set_bypass":
            b = a["b"]
            d.set_bypass(int(b[0]), int(b[1]), int(b[2]))
        elif op == "set_current_fx":
            d.set_current_fx(int(a["fx"]))
        elif op == "set_mode":
            d.set_mode(int(a["mode"]))
        elif op == "save_preset":
            d.save_preset()
        elif op == "preset_apply":
            apply_device_preset(d, a["preset"])
        elif op == "fw_update":
            d.request_fw_update()
        elif op == "preset_up":
            d.preset_up()
        elif op == "preset_down":
            d.preset_down()
        else:
            raise SabError(f"unknown op {op!r}")

    async def write(self, op: str, args: dict) -> None:
        await self._run(self._write_sync, op, args)

    async def get_info(self) -> dict:
        def _i():
            i = self.dev.get_info()
            return {"build": i.get("dsp_fw", "—"), "release": i.get("dsp_date", "—")}
        return await self._run(_i)

    async def close(self) -> None:
        await self._run(self._close_sync)


BRIDGE = Bridge()
# Guitar monitor runs on this PC (sounddevice/WASAPI), independent of the
# board session — it survives page reloads on purpose so audio never cuts
# out when the browser refreshes; the UI can always start/stop it.
MONITOR = MonitorEngine()

WRITERS = {"set_param", "set_loop", "set_bypass", "set_current_fx",
           "set_mode", "save_preset", "preset_apply", "fw_update",
           "preset_up", "preset_down"}


async def ws_handler(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    log.info("ws connected from %s", request.remote)
    try:
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                m = json.loads(msg.data)
            except Exception:                              # noqa: BLE001
                continue
            rid, t, a = m.get("id"), m.get("type"), m.get("args") or {}
            try:
                if BRIDGE.profiler_active and t == "poll":
                    data = {"profilerBusy": True}
                elif BRIDGE.profiler_active and t not in ("monitor_status", "monitor_stop", "monitor_set"):
                    raise SabError("Pedal profiler is recording; DSP controls are paused")
                elif t == "connect":
                    data = await BRIDGE.connect()
                elif t == "poll":
                    data = await BRIDGE.poll(int(a.get("fx", 0)))
                elif t == "get_info":
                    data = await BRIDGE.get_info()
                elif t == "preset_snapshot":
                    data = await BRIDGE.preset_snapshot()
                elif t == "preset_savefile":
                    data = await BRIDGE.preset_savefile()
                elif t == "preset_restore":
                    encoded = a.get("data_base64")
                    if not isinstance(encoded, str):
                        raise SabError("preset restore requires base64 data")
                    try:
                        raw = base64.b64decode(encoded, validate=True)
                    except Exception as exc:  # noqa: BLE001
                        raise SabError("invalid preset restore base64") from exc
                    if (len(raw) == 0 or len(raw) > MAX_PRESET_SAVEFILE_SIZE
                            or a.get("size") != len(raw)):
                        raise SabError("preset restore size is invalid")
                    data = await BRIDGE.restore_preset_savefile(raw)
                elif t == "disconnect":
                    await BRIDGE.close()
                    data = {}
                elif t == "monitor_scan":
                    data = await asyncio.to_thread(MONITOR.scan)
                elif t == "monitor_start":
                    # NOT in a worker thread: PortAudio/WASAPI stream
                    # activation fails (UNSUPPORTED_FORMAT / WDM-KS GLE 0x490)
                    # off the process main thread — open/start are only ~ms.
                    data = MONITOR.start(
                        int(a["in_dev"]), int(a["out_dev"]),
                        int(a.get("blocksize", 128)), bool(a.get("exclusive", True)))
                elif t == "monitor_stop":
                    MONITOR.stop()
                    data = MONITOR.status()
                elif t == "monitor_set":
                    MONITOR.set_level(gain=a.get("gain"), muted=a.get("muted"))
                    data = MONITOR.status()
                elif t == "monitor_status":
                    data = MONITOR.status()
                elif t in WRITERS:
                    await BRIDGE.write(t, a)
                    data = {}
                else:
                    raise SabError(f"unknown type {t!r}")
                resp = {"ok": True, "data": data}
            except Exception as e:                         # noqa: BLE001
                log.warning("op %s failed: %s", t, e)
                resp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            if rid is not None:
                resp["id"] = rid
            try:
                await ws.send_json(resp)
            except Exception:                              # noqa: BLE001
                break
    finally:
        # Release the COM port so it can be re-acquired on the next page load.
        try:
            if not BRIDGE.profiler_active:
                await BRIDGE.close()
        except Exception:                                  # noqa: BLE001
            pass
        log.info("ws disconnected; board released")
    return ws


async def firmware_update(request: web.Request) -> web.Response:
    if BRIDGE.profiler_active:
        raise web.HTTPConflict(text="Pedal profiler is recording")
    if CFG["mock"]:
        raise web.HTTPBadRequest(text="Firmware upload is disabled in mock mode")
    reader = await request.multipart()
    updates: dict[str, bytes] = {}
    async for part in reader:
        if part.name not in ("dsp", "display"):
            continue
        if not part.filename or not part.filename.lower().endswith(".bin"):
            raise web.HTTPBadRequest(text=f"{part.name} firmware must be a .bin file")
        # aiohttp BodyPartReader.read() currently returns bytearray; normalize
        # the multipart payload because the updater validates immutable bytes.
        image = bytes(await part.read(decode=False))
        if not image:
            raise web.HTTPBadRequest(text=f"{part.name} firmware file is empty")
        updates[part.name] = image
    try:
        completed = await BRIDGE.update_firmware(updates)
        return web.json_response({"ok": True, "updated": completed})
    except Exception as exc:  # noqa: BLE001
        log.exception("firmware update failed")
        raise web.HTTPBadRequest(text=f"{type(exc).__name__}: {exc}") from exc


async def firmware_progress(_request: web.Request) -> web.Response:
    return web.json_response(_get_fw_progress())


async def index(_request: web.Request) -> web.FileResponse:
    resp = web.FileResponse(WEB_DIR / "multieffect.html")
    # never let the browser serve a stale copy of the GUI after we edit it
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@web.middleware
async def require_local_origin(request, handler):
    # WebSocket upgrades are GETs but grant full device control.
    if request.path == "/ws" or request.method not in ("GET", "HEAD", "OPTIONS"):
        origins = request.headers.getall("Origin", [])
        if origins:  # Native clients may omit Origin; the profiler picker remains stricter.
            try:
                host = urlsplit(origins[0]).hostname
            except ValueError:
                host = None
            if (request.remote not in ("127.0.0.1", "::1")
                    or host not in ("localhost", "127.0.0.1", "::1")
                    or origins != [f"{request.scheme}://{request.host}"]):
                raise web.HTTPForbidden(text="Use the local console page only.")
    return await handler(request)


def build_app() -> web.Application:
    app = web.Application(client_max_size=3 * 1024 * 1024, middlewares=[require_local_origin])
    app.router.add_get("/", index)
    app.router.add_get("/multieffect.html", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_post("/fw-update", firmware_update)
    app.router.add_get("/fw-progress", firmware_progress)
    from profiler.service import routes as profiler_routes
    profiler_routes(app, BRIDGE, CFG)
    return app


def main() -> None:
    import argparse
    p = argparse.ArgumentParser(description="SABv3 HTML-GUI bridge (Python backend owns the board)")
    p.add_argument("port", nargs="?", default=None, help="COM port, e.g. COM5 (default: auto-detect)")
    p.add_argument("--mock", action="store_true", help="use the simulated device (no hardware)")
    p.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    p.add_argument("--port", dest="port_http", type=int, default=8321, help="HTTP/WS port (default 8321)")
    args = p.parse_args()
    CFG["port"] = args.port
    CFG["mock"] = args.mock
    log.info("GUI   http://%s:%d/      (?nodev forces demo mode)", args.host, args.port_http)
    log.info("board %-12s %s", args.port or "auto-detect", "(mock)" if args.mock else "")
    web.run_app(build_app(), host=args.host, port=args.port_http)


if __name__ == "__main__":
    main()
