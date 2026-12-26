"""Run the real qoo-door Mac endpoints with a temporary synthetic owner."""
import asyncio
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests"))
import run

door = run.script("qoo-door")
OWNER = {"owner": True, "account": "test", "name": "Fixture", "login": "fixture@example.invalid"}


class PretendDesktop:
    async def cmd(self, *args):
        assert args[:3] == ("person", "signed", "owner")
        return {"ok": True, "person": {"entry": "in", "owner": True}}


class Trial(door.Door):
    def understand(self, head):
        method, path, headers = super().understand(head)
        assert path in ("/mac/pair", "/mac/v1")
        assert not {"origin", "cookie"} & headers.keys()
        assert headers.get("sec-websocket-protocol") == door.MAC_PROTOCOL
        return method, path, headers


def frame(kind, data=b"", target=0, more=0):
    return struct.pack(">IHHI", len(data), kind, more, target) + data


async def trial(folder):
    os.environ.update(XDG_RUNTIME_DIR=folder, QOO_SETTINGS=folder + "/settings")
    options = SimpleNamespace(page=str(ROOT / "collaboration/door/page"), macs="fixture")
    site = Trial(options, PretendDesktop())
    macs = site.macs

    async def no_launcher(*args):
        pass

    async def meet(reader, writer):
        await site.meet(reader, writer, OWNER)

    # Observe the real bridge, including its automatic WebSocket pings.
    connected = asyncio.get_running_loop().create_future()
    bridge = macs.bridge

    async def observe(web, head, path):
        connected.set_result((web, web.heard))
        await bridge(web, head, path)

    door.PING = 0.1
    macs.bridge = observe
    macs.menu = no_launcher
    server = await asyncio.start_server(meet, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        test = await asyncio.create_subprocess_exec("build/door-tests", str(port), stdout=asyncio.subprocess.PIPE)
        try:
            code = (await test.stdout.readline()).decode().strip()
            assert macs.waiting(OWNER["account"]), "No pairing offer. " + (code if code.startswith("Upgrade failed") else "")
            assert len(code) == 6 and code == macs.pending["code"]
            assert macs.pending["name"] == "Disposable Mac"
            device = macs.pending["id"]
            await macs.change(OWNER["account"], "approve", device)
            web, initial = await connected
            # No viewer yet. A client that sends early data is disconnected.
            while web.heard == initial or not os.path.exists(macs.path(device)):
                if test.returncode is not None:
                    raise RuntimeError("Swift trial ended before the viewer connected")
                await asyncio.sleep(0.01)
            reader, writer = await asyncio.open_unix_connection(macs.path(device))
            try:
                hello = frame(0x101, struct.pack(">IHHH4sfffBB", 0x514d4143, 1, 0, 4, b"demo", 0, 0, 1, 1, 1))
                writer.write(hello[:5])
                await writer.drain()
                header = await reader.readexactly(12)
                n, kind, more, target = struct.unpack(">IHHI", header)
                assert (kind, more, target) == (1, 0, 0) and n < 1024
                assert (await reader.readexactly(n)).endswith(b"qoo-mac/1")
                token = struct.pack(">Q", 37)
                writer.write(hello[5:] + frame(0x150, token) + frame(0x112, target=1))
                await writer.drain()
                expected = frame(3, bytes([0, 2, 0, 0])) + frame(0x50, token)
                assert await reader.readexactly(len(expected)) == expected
                for size in (65536, 65536, 8928):
                    expected = frame(0x11, bytes([17]) * size, 1, int(size == 65536))
                    assert await reader.readexactly(len(expected)) == expected
                await macs.change(OWNER["account"], "remove", device)
                assert await reader.read(1) == b""
                result = await test.stdout.read()
                assert await test.wait() == 0 and result.strip() == b"PASS removal signaled", result[:100]
            finally:
                writer.close()
                await writer.wait_closed()
        finally:
            if test.returncode is None:
                test.kill()
                await test.wait()
            if macs.lock:
                macs.lock.close()
            os.rmdir(site.folder)
    print("PASS loopback pairing, idle pong, busy status, split HELLO, STATUS, PONG, 140000-byte response and removal")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        asyncio.run(asyncio.wait_for(trial(folder), 18))
