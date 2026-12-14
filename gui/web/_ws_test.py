import asyncio, json, websockets

async def recv(ws):
    return json.loads(await asyncio.wait_for(ws.recv(), 12))

async def main():
    async with websockets.connect("ws://127.0.0.1:8322/ws") as ws:
        # connect (opens mock device, hello, info, catalog)
        await ws.send(json.dumps({"id": 1, "type": "connect", "args": {}}))
        r = await recv(ws)
        print("connect ok:", r["ok"], "| fw:", r["data"]["fw"], "| build:", r["data"]["info"]["build"],
              "| catalog:", len(r["data"]["catalog"]), "effects | first:", r["data"]["catalog"][0])
        # poll fx=1 (one batched read)
        await ws.send(json.dumps({"id": 2, "type": "poll", "args": {"fx": 1}}))
        p = await recv(ws)
        d = p["data"]
        print("poll ok:", p["ok"], "| preset", d["preset"], "| loops", len(d["loops"]), "x",
              len(d["loops"][0]), "| bypass", d["bypass"], "| curFx", d["currentFx"])
        print("  slot0:", d["loops"][0][0])
        print("  cpu:", d["cpu"], "| mem pool", d["mem"].get("pool_used"), "/", d["mem"].get("pool_total"),
              "| heap", d["mem"].get("heap_used"), "/", d["mem"].get("heap_total"))
        # writer round-trip: set_loop(1,[MarkIIc on, off, off])
        slots = [{"state": 1, "name": "MarkIIc", "color": [80, 214, 230]},
                 {"state": 0, "name": "", "color": [0, 0, 0]},
                 {"state": 0, "name": "", "color": [0, 0, 0]}]
        await ws.send(json.dumps({"id": 3, "type": "set_loop", "args": {"loop": 1, "slots": slots}}))
        print("set_loop ->", (await recv(ws)))
        # read back to confirm the write landed
        await ws.send(json.dumps({"id": 4, "type": "poll", "args": {"fx": 0}}))
        d2 = (await recv(ws))["data"]
        print("readback loop1 slot0:", d2["loops"][0][0])
        # sel_empty guard: poll an empty slot (fx=6 -> loop3 slot1) must NOT hard-fault; params []
        await ws.send(json.dumps({"id": 5, "type": "poll", "args": {"fx": 6}}))
        d5 = (await recv(ws))["data"]
        print("empty-slot fx6 poll ok:", (await recv(ws))["ok"] if False else "checked below")
        print("  fx6 params:", d5["params"], "([] means guard held)")
        await ws.send(json.dumps({"id": 6, "type": "disconnect", "args": {}}))
        print("disconnect ->", (await recv(ws)))

asyncio.run(main())
print("WS TEST DONE")
