"""The browser must not mistake the simulator for the physical DSP."""
import asyncio
import base64
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import FormData, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web import server


class OriginTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_websocket_origin(self):
        async with TestClient(TestServer(server.build_app())) as client:
            local = str(client.make_url('/').origin())
            for origin in ('https://example.org', 'null', local.replace('http:', 'https:'),
                           'http://127.0.0.1:1'):
                with self.subTest(origin=origin):
                    with self.assertRaises(WSServerHandshakeError) as error:
                        await client.ws_connect('/ws', origin=origin)
                    self.assertEqual(error.exception.status, 403)
            for origin in (local, None):
                async with client.ws_connect('/ws', origin=origin) as ws:
                    self.assertFalse(ws.closed)

    async def test_device_post_origin(self):
        async with TestClient(TestServer(server.build_app())) as client:
            with patch.object(server.BRIDGE, 'update_firmware', return_value=['DSP']) as update, \
                    patch.dict(server.CFG, mock=False):
                for path in ('/fw-update', '/api/profiler/missing/stop'):
                    form = FormData()
                    form.add_field('dsp', b'test', filename='test.bin')
                    response = await client.post(path, data=form, headers={'Origin': 'https://example.org'})
                    self.assertEqual(response.status, 403)
                update.assert_not_awaited()
                form = FormData()
                form.add_field('dsp', b'test', filename='test.bin')
                response = await client.post('/fw-update', data=form,
                                             headers={'Origin': str(client.make_url('/').origin())})
                self.assertEqual(response.status, 200)
                update.assert_awaited_once_with({'dsp': b'test'})


class BridgeTests(unittest.TestCase):
    def test_mock_connect_identifies_simulation(self):
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)
        bridge = server.Bridge()
        try:
            result = asyncio.run(bridge.connect())
            self.assertIs(result["mock"], True)
        finally:
            asyncio.run(bridge.close())
            server.CFG.update(old)

    def test_mock_refuses_firmware_upload(self):
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)
        bridge = server.Bridge()
        try:
            with self.assertRaises(server.SabError):
                asyncio.run(bridge.update_firmware({"dsp": b"not firmware"}))
        finally:
            server.CFG.update(old)

    def test_firmware_multipart_bin_is_accepted(self):
        old = server.CFG.copy()
        server.CFG.update(mock=False, port=None)
        image = bytearray(b"\xA5" * 32)
        struct.pack_into("<II", image, 0, 0x24050000, 0x08020009)

        async def run():
            async with TestClient(TestServer(server.build_app())) as client:
                form = FormData()
                form.add_field("dsp", bytes(image), filename="sabv3_app.bin",
                               content_type="application/octet-stream")
                with patch.object(server.BRIDGE, "_update_firmware_sync", return_value=["DSP"]):
                    response = await client.post("/fw-update", data=form)
                    return response.status, await response.text()

        try:
            status, body = asyncio.run(run())
            self.assertEqual(status, 200, body)
            self.assertIn('"updated": ["DSP"]', body)
        finally:
            server.CFG.update(old)

    def test_firmware_progress_endpoint_returns_live_snapshot(self):
        old = server._get_fw_progress()
        server._set_fw_progress(active=True, percent=47, device="Display",
                                stage="writing", message="Display: wrote 1,024 of 2,048 bytes")

        async def run():
            async with TestClient(TestServer(server.build_app())) as client:
                response = await client.get("/fw-progress")
                return response.status, await response.json()

        try:
            status, data = asyncio.run(run())
            self.assertEqual(status, 200)
            self.assertEqual(data["percent"], 47)
            self.assertEqual(data["stage"], "writing")
            self.assertEqual(data["device"], "Display")
        finally:
            server._set_fw_progress(**old)

    def test_bridge_aggregates_two_board_progress(self):
        old_cfg = server.CFG.copy()
        old_progress = server._get_fw_progress()
        server.CFG.update(mock=False, port=None)
        image = bytearray(b"\xA5" * 32)
        struct.pack_into("<II", image, 0, 0x24050000, 0x08020009)
        seen = []

        def fake_upload(updater, _image):
            updater.progress("writing", 80, f"{updater.profile.name}: writing")
            seen.append(server._get_fw_progress()["percent"])
            return updater.profile.name

        try:
            with patch.object(server.FirmwareUpdater, "upload", fake_upload):
                result = asyncio.run(server.Bridge().update_firmware(
                    {"dsp": bytes(image), "display": bytes(image)}
                ))
            self.assertEqual(result, ["DSP", "Display"])
            self.assertEqual(seen, [40, 90])
            self.assertEqual(server._get_fw_progress()["stage"], "complete")
            self.assertEqual(server._get_fw_progress()["percent"], 100)
        finally:
            server.CFG.update(old_cfg)
            server._set_fw_progress(**old_progress)

    def test_bridge_speaks_device_domain(self):
        """The bridge passes parameter values through unscaled (raw 0..255).

        The pot 0..100% <-> 0..255 conversion happens in web/multieffect.html
        at its device boundary; if the Python side ever rescales too, pots
        get double-scaled. This pins the raw-value contract."""
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)
        bridge = server.Bridge()
        try:
            async def run():
                await bridge.connect()
                await bridge.write("set_param", {"fx": 0, "slot": 1, "value": 204})
                data = await bridge.poll(0)
                await bridge.close()
                return data
            data = asyncio.run(run())
            row = data["params"][0]
            self.assertEqual(row[0], 1, "Overdrive GAIN is PARAM_POT")
            self.assertEqual(row[1], 204, "bridge must not scale pot values")
        finally:
            server.CFG.update(old)

    def test_bridge_exports_and_recalls_complete_preset_snapshot(self):
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)
        bridge = server.Bridge()
        try:
            async def run():
                await bridge.connect()
                await bridge.write("set_param", {"fx": 0, "slot": 1, "value": 204})
                snapshot = await bridge.preset_snapshot()
                await bridge.write("set_param", {"fx": 0, "slot": 1, "value": 12})
                await bridge.write("preset_apply", {"preset": snapshot})
                restored = await bridge.poll(0)
                await bridge.close()
                return snapshot, restored

            snapshot, restored = asyncio.run(run())
            self.assertEqual(snapshot["format"], "sabv3-preset")
            self.assertEqual(snapshot["slots"][0]["params"][0]["value"], 204)
            self.assertEqual(set(snapshot["modes"]), set("ABCD"))
            self.assertEqual(restored["params"][0][1], 204)
        finally:
            server.CFG.update(old)

    def test_websocket_exposes_preset_file_snapshot_and_recall(self):
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)

        async def run():
            async with TestClient(TestServer(server.build_app())) as client:
                ws = await client.ws_connect("/ws")
                await ws.send_json({"id": 1, "type": "connect", "args": {}})
                connected = await ws.receive_json()
                self.assertTrue(connected["ok"], connected)
                await ws.send_json({"id": 2, "type": "preset_snapshot", "args": {}})
                exported = await ws.receive_json()
                self.assertTrue(exported["ok"], exported)
                snapshot = exported["data"]
                await ws.send_json({
                    "id": 3, "type": "preset_apply", "args": {"preset": snapshot},
                })
                recalled = await ws.receive_json()
                await ws.send_json({"id": 4, "type": "preset_savefile", "args": {}})
                store_response = await ws.receive_json()
                await ws.close()
                return snapshot, recalled, store_response

        try:
            snapshot, recalled, store_response = asyncio.run(run())
            self.assertEqual(snapshot["format"], "sabv3-preset")
            self.assertTrue(recalled["ok"], recalled)
            self.assertTrue(store_response["ok"], store_response)
            store = store_response["data"]
            self.assertEqual(store["format"], "sabv3-preset-savefile")
            self.assertEqual(store["size"], 45 * 324)
            self.assertEqual(len(base64.b64decode(store["data_base64"])), store["size"])
        finally:
            server.CFG.update(old)

    def test_websocket_monitor_rpc_roundtrip(self):
        """The bridge must expose the guitar-monitor RPCs and keep the level."""
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)

        async def run():
            async with TestClient(TestServer(server.build_app())) as client:
                ws = await client.ws_connect("/ws")
                await ws.send_json({"id": 1, "type": "monitor_scan", "args": {}})
                scan = await ws.receive_json()
                await ws.send_json({"id": 2, "type": "monitor_set",
                                    "args": {"gain": 0.5, "muted": True}})
                setlv = await ws.receive_json()
                await ws.send_json({"id": 3, "type": "monitor_status", "args": {}})
                status = await ws.receive_json()
                await ws.close()
                return scan, setlv, status

        try:
            with patch.object(server.MONITOR, "scan", return_value={
                    "available": True, "inputs": [], "outputs": [],
                    "sab_input": None, "default_output": None, "running": False}):
                scan, setlv, status = asyncio.run(run())
            self.assertTrue(scan["ok"], scan)
            self.assertIs(scan["data"]["available"], True)
            self.assertIsNone(scan["data"]["sab_input"])
            self.assertTrue(setlv["ok"], setlv)
            self.assertEqual(setlv["data"]["gain"], 0.5)
            self.assertTrue(status["ok"], status)
            self.assertEqual(status["data"]["gain"], 0.5)
            self.assertIs(status["data"]["muted"], True)
            self.assertIs(status["data"]["running"], False)
        finally:
            server.MONITOR.set_level(gain=1.0, muted=False)
            server.CFG.update(old)


    def test_websocket_restores_whole_preset_store_from_binary(self):
        old = server.CFG.copy()
        server.CFG.update(mock=True, port=None)
        raw = bytes((i * 13 + 5) & 0xFF for i in range(45 * 324))

        async def run():
            async with TestClient(TestServer(server.build_app())) as client:
                ws = await client.ws_connect("/ws")
                await ws.send_json({"id": 1, "type": "connect", "args": {}})
                self.assertTrue((await ws.receive_json())["ok"])
                await ws.send_json({
                    "id": 2,
                    "type": "preset_restore",
                    "args": {"size": len(raw), "data_base64": base64.b64encode(raw).decode("ascii")},
                })
                restored = await ws.receive_json()
                await ws.send_json({"id": 3, "type": "preset_savefile", "args": {}})
                exported = await ws.receive_json()
                await ws.close()
                return restored, exported

        try:
            restored, exported = asyncio.run(run())
            self.assertTrue(restored["ok"], restored)
            self.assertEqual(restored["data"]["size"], len(raw))
            self.assertTrue(exported["ok"], exported)
            self.assertEqual(base64.b64decode(exported["data"]["data_base64"]), raw)
        finally:
            server.CFG.update(old)


if __name__ == "__main__":
    unittest.main()
