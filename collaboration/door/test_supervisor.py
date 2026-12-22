"""Contract tests. Two stand-in child processes and a fake Unix control socket."""

import asyncio
import json
import os
from pathlib import Path
import sys
import shutil
import tempfile
import unittest
from unittest.mock import patch

from supervisor import LocalView

# These children check startup arguments, pass one marker and wait. The proxy
# stays alive on a lost backend so the supervisor must clean it up.
WORKER = '''
import os, socket, sys, time
from pathlib import Path

name, args = Path(sys.argv[0]).name, sys.argv[1:]
assert "QOO_SOCKET" not in os.environ
assert os.getcwd() == os.path.realpath(os.environ["HOME"])
if name == "wayvnc":
    assert args[:2] == ["-d", "-S"] and args[3] == "-u" and len(args) == 5
    source, target = os.environ["WAYLAND_DISPLAY"], args[4]
else:
    assert "WAYLAND_DISPLAY" not in os.environ
    assert len(args) == 4 and args[0] == "--run-once" and args[3] == "--timeout=60"
    assert args[1].startswith("--unix-listen=") and args[2].startswith("--unix-target=")
    source, target = args[2].split("=", 1)[1], args[1].split("=", 1)[1]
upstream = socket.socket(socket.AF_UNIX)
upstream.connect(source)
listener = socket.socket(socket.AF_UNIX)
listener.bind(target)
listener.listen()
client, _ = listener.accept()
client.sendall(upstream.recv(256))
time.sleep(20)
'''


class SupervisorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.root = Path(self.directory.name)
        for name in ("wayvnc", "websockify"):
            binary = self.root / name
            binary.write_text("#!" + sys.executable + "\n" + WORKER)
            binary.chmod(0o700)
        self.proxy = shutil.which("websockify")
        env = patch.dict(os.environ, PATH=str(self.root), QOO_SOCKET="unused")
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.directory.cleanup)
        self.control = self.root / "qoo.sock"
        self.commands = []
        self.overrides = {}
        self.controls = {}
        self.ended = {}
        self.server = await asyncio.start_unix_server(self.handle, str(self.control))

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        for event in self.ended.values():
            await asyncio.wait_for(event.wait(), timeout=3)

    async def handle(self, reader, writer):
        i = len(self.commands) + 1
        commands = []
        self.commands.append(commands)
        self.controls[i] = writer
        self.ended[i] = asyncio.Event()
        display = self.root / f"qoo-audience-00000001-{i}-0"

        def marker(_, client):
            client.write(f"picture {i}".encode())
            client.close()

        server = await asyncio.start_unix_server(marker, str(display))
        display.chmod(0o600)
        try:
            while line := await reader.readline():
                commands.append(line.decode().strip())
                reply = {"ok": True}
                if commands[-1] == "audience new-strict HEADLESS-1 1 fixture":
                    reply["audience"] = {"id": i, "socket": str(display), "bound": True,
                                         "strict": True, "revision": 0, "others": "hidden",
                                         "windows": {}, **self.overrides}
                elif commands[-1] == f"audience {i} see":
                    reply["there"] = True
                elif commands[-1] == f"audience {i} window 99 shown":
                    reply["ok"] = False
                elif commands[-1] == f"audience {i} window 98 shown":
                    await reader.read()
                    break
                writer.write((json.dumps(reply) + "\n").encode())
                await writer.drain()
        finally:
            writer.close()
            server.close()
            await server.wait_closed()
            self.ended[i].set()

    async def picture(self, device):
        reader, writer = await asyncio.open_unix_connection(str(device.socket))
        try:
            return await asyncio.wait_for(reader.readexactly(9), timeout=3)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_devices(self):
        async with LocalView(self.control, [7]) as a, LocalView(self.control, [8]) as b:
            self.assertNotEqual(a.socket, b.socket)
            self.assertEqual(await self.picture(a), b"picture 1")
            await a.close()
            self.assertFalse(a.socket.exists())
            self.assertEqual(await self.picture(b), b"picture 2")
            self.assertEqual(self.commands[0], ["audience new-strict HEADLESS-1 1 fixture",
                                                "audience 1 window 7 shown", "audience 1 see"])
            self.assertFalse(b.closed.is_set())
        self.assertFalse(b.socket.exists())

    async def test_explicit_read_only_mode(self):
        self.overrides = {"input": False, "guest": None}
        async with LocalView(self.control, [7]) as view:
            self.assertEqual(await self.picture(view), b"picture 1")

    async def test_reject_unexpected_input_or_guest_before_granting_windows(self):
        for override in ({"input": True, "guest": None}, {"input": False}, {"guest": None},
                         {"input": 0, "guest": None}, {"input": "false", "guest": None},
                         {"input": False, "guest": {"cursor": 1, "share": 42}}):
            with self.subTest(reply=override):
                self.overrides = override
                view = LocalView(self.control, [7])
                with self.assertRaisesRegex(RuntimeError, "read-only audience"):
                    async with view:
                        self.fail("opened a view with an unexpected mode")
                self.assertFalse(view._children)
                self.assertEqual(self.commands[-1], ["audience new-strict HEADLESS-1 1 fixture"])
                await asyncio.wait_for(self.ended[view.id].wait(), 3)

    async def test_control_and_worker_loss(self):
        for i in range(3):
            async with LocalView(self.control, [1]) as view:
                if i == 0:
                    self.controls[view.id].close()
                else:
                    view._children[i - 1].terminate()
                await asyncio.wait_for(view.closed.wait(), timeout=4)
                self.assertTrue(all(p.returncode is not None for p in view._children))
                self.assertFalse(view.socket.exists())

    async def test_no_fallback_to_a_weaker_or_unavailable_view(self):
        for override in ({"strict": False}, {"strict": None}, {"bound": False}, {"socket": ""}):
            with self.subTest(reply=override):
                self.overrides = override
                view = LocalView(self.control, [7])
                with self.assertRaisesRegex(RuntimeError, "strict bound audience"):
                    async with view:
                        self.fail("opened without strict capture retirement")
                self.assertFalse(view._children)
                self.assertEqual(self.commands[-1], ["audience new-strict HEADLESS-1 1 fixture"])
                await asyncio.wait_for(self.ended[view.id].wait(), 3)

    async def test_capture_exit_does_not_reapply_original_permissions(self):
        async with LocalView(self.control, [7, 8]) as view:
            self.assertEqual(await self.picture(view), b"picture 1")
            view._children[0].terminate()  # simulate WayVNC losing its output
            await asyncio.wait_for(view.closed.wait(), 4)
            await asyncio.wait_for(self.ended[view.id].wait(), 3)
            self.assertFalse(view.socket.exists())
            self.assertEqual(self.commands, [["audience new-strict HEADLESS-1 1 fixture",
                                             "audience 1 window 7 shown", "audience 1 window 8 shown",
                                             "audience 1 see"]])
            with self.assertRaisesRegex(RuntimeError, "single-use"):
                async with view:
                    self.fail("reused a retired window list")

    async def test_refused_window(self):
        view = LocalView(self.control, [99])
        with self.assertRaises(RuntimeError):
            async with view:
                self.fail("opened after refusal")
        self.assertFalse(view._children)
        self.assertTrue(view.closed.is_set())

    async def test_cancellation_before_ready(self):
        view = LocalView(self.control, [98])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(view.__aenter__(), timeout=0.2)
        self.assertTrue(view.closed.is_set())
        self.assertFalse(view._children)

    async def test_explicit_stop_during_startup(self):
        view = LocalView(self.control, [98])
        opening = asyncio.create_task(view.__aenter__())
        for _ in range(100):
            if self.commands and len(self.commands[0]) == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(len(self.commands[0]), 2)
        await asyncio.wait_for(view.close(), timeout=2)
        with self.assertRaises(asyncio.CancelledError):
            await opening
        self.assertFalse(view._children)
        self.assertTrue(view.closed.is_set())

    async def test_proxy_failed_to_start(self):
        (self.root / "websockify").write_text("#!/bin/sh\nexit 1\n")
        view = LocalView(self.control, [])
        with self.assertRaises(ConnectionError):
            async with view:
                self.fail("opened without a proxy")
        self.assertTrue(all(p.returncode is not None for p in view._children))
        self.assertFalse(view.socket.exists())

    def use_real_proxy(self):
        self.assertIsNotNone(self.proxy)
        binary = self.root / "websockify"
        binary.unlink()
        binary.symlink_to(self.proxy)

    @unittest.skipUnless(os.getenv("QOO_TEST_REAL_PROXY") == "1", "optional websockify test")
    async def test_websocket_proxy(self):
        from websockets.asyncio.client import unix_connect
        from check_linux import greeting

        self.use_real_proxy()
        with patch("supervisor.ATTACH_SECONDS", 1):
            await self.check_connected_proxy(unix_connect)
        async with LocalView(self.control, [8]) as second:
            _, writer = await asyncio.wait_for(greeting(second.socket, b"picture 2"), timeout=3)
            writer.close()
            await asyncio.wait_for(second.closed.wait(), 5)

    async def check_connected_proxy(self, unix_connect):
        async with LocalView(self.control, [7]) as view:
            async with unix_connect(str(view.socket), proxy=None, open_timeout=4,
                                    close_timeout=1) as viewer:
                self.assertEqual(await asyncio.wait_for(viewer.recv(), 3), b"picture 1")
                # A connected viewer survives the initial attachment deadline.
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(view.closed.wait(), timeout=1.5)
                await view.close()
                await asyncio.wait_for(viewer.wait_closed(), 3)
        self.assertFalse(view.socket.exists())

    @unittest.skipUnless(os.getenv("QOO_TEST_REAL_PROXY") == "1", "optional websockify test")
    async def test_unattached_proxy_exits_independently(self):
        self.use_real_proxy()
        with patch("supervisor.ATTACH_SECONDS", 1):
            async with LocalView(self.control, [7]) as view:
                # Leave the proxy waiting without a viewer. No stop request.
                proxy = view._children[1]
                self.assertEqual(await asyncio.wait_for(proxy.wait(), timeout=6), 0)
                await asyncio.wait_for(view.closed.wait(), 3)
                self.assertFalse(view.socket.exists())

    async def test_fixture_ids(self):
        for bad in (-1, 0, True, "others", 2 ** 32):
            with self.assertRaises(ValueError):
                LocalView(self.control, [bad])


if __name__ == "__main__":
    unittest.main()
