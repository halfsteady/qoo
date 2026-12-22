"""Run only in the Qoo Linux test environment, against an audience checkout."""

import asyncio
import base64
import importlib.util
import os
from pathlib import Path
import sys

from supervisor import LocalView


async def greeting(socket, prefix=b"RFB 003."):
    """Smoke-check the WebSocket upgrade and initial bytes, without sending input."""
    reader, writer = await asyncio.open_unix_connection(str(socket), limit=4096)
    key = base64.b64encode(os.urandom(16))
    writer.write(b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                 b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                 b"Sec-WebSocket-Protocol: binary\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n")
    try:
        await writer.drain()
        headers = await reader.readuntil(b"\r\n\r\n")
        if headers.split(b" ", 2)[1] != b"101":
            raise RuntimeError("WebSocket upgrade refused")
        # Only a short unmasked server binary message is expected here.
        header = await reader.readexactly(2)
        if header[0] != 0x82 or not len(prefix) <= header[1] <= 125:
            raise RuntimeError("Expected a short binary greeting")
        if not (await reader.readexactly(header[1])).startswith(prefix):
            raise RuntimeError("Unexpected worker greeting")
        return reader, writer
    except BaseException:
        writer.close()
        raise


async def check(session):
    windows = [session.spawn_window(1, f"foot -T {name} -W 40x10 -e cat")["id"]
               for name in ("Checklist", "Notes")]
    cursors = set(session.cursors())
    control = session.env["QOO_SOCKET"]
    async with LocalView(control, windows[:1]) as a, LocalView(control, windows[1:]) as b:
        for device, title in ((a, "Checklist"), (b, "Notes")):
            rows = session.cmd("audience", device.id, "see")["windows"]
            assert [row["title"] for row in rows] == [title], rows
        reader, writer = await greeting(a.socket)
        try:
            session.cmd("audience", a.id, "end")
            await asyncio.wait_for(a.closed.wait(), 5)
            try:
                await asyncio.wait_for(reader.read(), 5)
            except ConnectionResetError:
                pass  # worker exit can reset an established stream
            assert not a.socket.exists() and not b.closed.is_set()
        finally:
            writer.close()
        # Connect only after the other audience has gone. This also exercises
        # keeping a second one-shot proxy alive without an attached viewer.
        _, writer = await greeting(b.socket)
        writer.close()
        await asyncio.wait_for(b.closed.wait(), 5)
    for _ in range(100):
        if not session.cmd("audiences")["audiences"]:
            break
        await asyncio.sleep(0.02)
    assert session.cmd("audiences")["audiences"] == []
    assert set(session.cursors()) == cursors
    print("PASS two bound views, WebSocket/RFB greetings, end and viewer disconnect")


if __name__ == "__main__":
    if sys.platform != "linux" or len(sys.argv) != 2 or not __debug__:
        raise SystemExit("Run python3 check_linux.py /path/to/built/audience on Linux with assertions")
    root = Path(sys.argv[1]).resolve()
    spec = importlib.util.spec_from_file_location("qoo_tests", root / "tests/run.py")
    tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tests)
    os.makedirs(tests.OUT, exist_ok=True)
    # The upstream test helper creates a disposable headless compositor, home
    # and runtime directory. Never take a display or socket from the desktop.
    for key in ("QOO_SOCKET", "QOO_CONFIG", "QOO_SETTINGS", "WAYLAND_SOCKET", "DISPLAY"):
        os.environ.pop(key, None)
    os.environ["QOO_BIN"] = str(root / "build/qoo")
    session = tests.Session("door-supervisor")
    try:
        asyncio.run(asyncio.wait_for(check(session), timeout=40))
    finally:
        session.close()
