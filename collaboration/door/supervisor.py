"""One local, read-only route for a disposable Qoo headless test session."""

import asyncio
import json
import os
from pathlib import Path
import stat
import tempfile


# With --run-once the worker serves the connected viewer in its own process.
# Bound the initial wait even if the supervisor disappears before attachment.
ATTACH_SECONDS = 60


class LocalView:
    """An async context owns one keeper, audience, WayVNC and websockify.

    Never replay window grants after a withdrawal. No client chooses a target.
    This is a test harness for HEADLESS-1, desktop 1. No public entry point.
    """

    def __init__(self, control, windows):
        self.control = Path(control)
        self.windows = tuple(windows)
        if not self.control.is_absolute() or any(
            type(w) is not int or not 0 < w <= 0xffffffff for w in self.windows
        ):
            raise ValueError("Expected an absolute control path and numeric fixture IDs")
        self._keeper = None
        self._children = []
        self._startup = None
        self._monitor = None
        self._closing = None
        self._directory = None
        self.closed = asyncio.Event()

    async def _ask(self, command):
        self._keeper.write((command + "\n").encode())
        await self._keeper.drain()
        line = await self._reader.readline()
        if not line:
            raise ConnectionError("Qoo ended the control connection")
        reply = json.loads(line)
        if reply.get("ok") is not True:
            raise RuntimeError("Qoo refused the audience operation")
        return reply

    async def _launch(self, socket, *command, display=None):
        env = {"PATH": os.environ["PATH"], "HOME": str(self._root),
               "XDG_RUNTIME_DIR": str(self._root)}
        if display is not None:
            env["WAYLAND_DISPLAY"] = str(display)
        proc = await asyncio.create_subprocess_exec(
            *command, env=env, cwd=self._root, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, umask=0o077)
        self._children.append(proc)
        while True:
            if self._reader.at_eof() or any(p.returncode is not None for p in self._children):
                raise ConnectionError("Control or worker ended during startup")
            # Connecting to probe readiness would consume the one-shot viewer.
            if socket.is_socket():
                return
            await asyncio.sleep(0.01)

    async def _start(self):
        self._reader, self._keeper = await asyncio.open_unix_connection(str(self.control))
        response = await self._ask("audience new-strict HEADLESS-1 1 fixture")
        info = response["audience"]
        self.id = info["id"]
        display = Path(info["socket"])
        # Read-only builds predate both fields. Once either is advertised,
        # require an explicit read-only mode and no attached guest.
        if ("input" in info or "guest" in info) and (
                info.get("input") is not False or "guest" not in info or info["guest"] is not None):
            raise RuntimeError("Expected a read-only audience without a guest")
        if (type(self.id) is not int or self.id <= 0 or info.get("bound") is not True
                or info.get("strict") is not True or not info["socket"]
                or info.get("others") != "hidden" or info.get("windows") != {}
                or display.parent != self.control.parent or display == self.control
                or not display.is_socket() or stat.S_IMODE(display.stat().st_mode) != 0o600):
            raise RuntimeError("Expected a strict bound audience with a private display")
        for window in self.windows:
            await self._ask(f"audience {self.id} window {window} shown")
        if (await self._ask(f"audience {self.id} see")).get("there") is not True:
            raise RuntimeError("The audience is unavailable")

        vnc = self._root / "rfb"
        self.socket = self._root / "ws"
        await self._launch(vnc, "wayvnc", "-d", "-S", self._root / "ctl", "-u", vnc,
                           display=display)
        await self._launch(self.socket, "websockify", "--run-once",
                           f"--unix-listen={self.socket}", f"--unix-target={vnc}",
                           f"--timeout={ATTACH_SECONDS}")

    async def _watch(self):
        # No more commands after startup. EOF, unexpected control traffic or
        # either child exiting ends this device, even without a viewer attached.
        # A host-side withdrawal closes the capture connection. Never respawn
        # the workers from this instance's original list of approved windows.
        waits = [asyncio.create_task(p.wait()) for p in self._children]
        waits.append(asyncio.create_task(self._reader.read(1)))
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in waits:
                task.cancel()
            await asyncio.gather(*waits, return_exceptions=True)
        await self.close()

    async def __aenter__(self):
        if self._directory is not None or self._closing is not None:
            raise RuntimeError("A device view is single-use")
        self._directory = tempfile.TemporaryDirectory(prefix="qoo-device-", dir="/tmp")
        self._root = Path(self._directory.name)
        try:
            self._startup = asyncio.create_task(self._start())
            await asyncio.wait_for(self._startup, timeout=10)
            if self._closing is not None:
                raise ConnectionError("View closed before startup completed")
            self._monitor = asyncio.create_task(self._watch())
            return self
        except BaseException:
            await self.close()
            raise

    async def _stop(self):
        if self._startup and not self._startup.done():
            self._startup.cancel()
            await asyncio.gather(self._startup, return_exceptions=True)
        # Closing the keeper retires the strict audience, even if creation
        # succeeded but its reply never arrived. No unbound fallback.
        if self._keeper:
            self._keeper.close()
        for child in reversed(self._children):
            if child.returncode is None:
                try:
                    child.terminate()
                except ProcessLookupError:
                    pass
        for child in self._children:
            try:
                await asyncio.wait_for(child.wait(), timeout=1)
            except asyncio.TimeoutError:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.wait()
        if self._keeper:
            try:
                await self._keeper.wait_closed()
            except ConnectionError:
                pass
        if self._directory:
            self._directory.cleanup()
        self.closed.set()

    async def close(self):
        if self._closing is None:
            self._closing = asyncio.create_task(self._stop())
        await asyncio.shield(self._closing)

    async def __aexit__(self, *_):
        await self.close()
        if self._monitor:
            await self._monitor
