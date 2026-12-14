"""Read-only WS probe against the bridge — connect, info, catalog, poll.
No writes (no set_loop/set_param), so it never alters the live board preset.
Bridge envelope is {"ok":true,"data":...} — read `data`, not `result`."""
import sys, json, asyncio
import websockets

async def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "8321"
    uri = f"ws://127.0.0.1:{port}/ws"
    async with websockets.connect(uri, max_size=None) as ws:
        _id = 0
        async def req(t, a=None):
            nonlocal _id
            _id += 1
            await ws.send(json.dumps({"id": _id, "type": t, "args": a or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == _id:
                    return m
        c = await req("connect")
        if "error" in c:
            print("connect FAILED:", c["error"]); return
        d = c.get("data", {})
        print("connect: ok  fw=%s  build=%s  release=%s  effects=%d" % (
            d.get("fw"), d.get("info", {}).get("build"), d.get("info", {}).get("release"), len(d.get("catalog", []))))
        i = await req("get_info")
        print("info   :", i.get("data"))
        cat = await req("poll")
        r = cat.get("data", {})
        names = [s.get("name") for row in r.get("loops", []) for s in row if s.get("state") != 0]
        print("active fx on board:", names)
        print("preset :", r.get("preset"), " bypass:", r.get("bypass"), " curFx:", r.get("currentFx"))
        print("cpu    :", r.get("cpu"))
        print("mem    :", r.get("mem"))
        await asyncio.sleep(0.3)
        p2 = await req("poll")
        print("cpu2   :", p2.get("data", {}).get("cpu"))

asyncio.run(main())
