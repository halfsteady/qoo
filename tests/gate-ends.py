#!/usr/bin/env python3
"""Offline checks for sharing shutdown. Run python3 -B tests/gate-ends.py."""
import asyncio
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def script(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(SCRIPTS / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


gate, door = script("qoo-gate"), script("qoo-door")


def stalled(folder):
    """Accept the control connection but never answer the first question."""
    path = folder / "qoo.sock"
    with socket.socket(socket.AF_UNIX) as qoo:
        qoo.bind(str(path))
        qoo.listen()
        qoo.settimeout(5)
        with subprocess.Popen([sys.executable, "-B", SCRIPTS / "qoo-door", "--gate", folder / "web",
                               "--slow", ".2"], env={**os.environ, "QOO_SOCKET": str(path)},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                with qoo.accept()[0] as line:
                    line.settimeout(5)
                    assert line.makefile("rb").readline() == b"cursors\n"
                    assert not (folder / "web").exists()
                    out, err = child.communicate(timeout=3)
                    assert child.returncode and not out and b"did not answer" in err, (out, err)
            finally:
                child.kill()


async def early(on, leave=False):
    """A request arrives while the viewer is still starting."""
    log = script("qoo_log.py")
    path = str(on.parent / "door")
    chosen = SimpleNamespace(watch=[on], listen=[("127.0.0.1", 0)], certificate=None,
                             tailscaled=None, door=path)
    loop = asyncio.get_running_loop()
    waiting, ready, left = asyncio.Event(), asyncio.Event(), asyncio.Event()
    bring_in = gate.Gate.bring_in

    async def brought(*args):
        try:
            await bring_in(*args)
        finally:
            left.set()
    on.touch()

    async def ask(*args):
        waiting.set()
        return {"account": "test"}

    async def serve(reader, writer):
        who = json.loads(await reader.readline())
        if who.get("account") == "test":
            writer.write(await reader.readline())
        writer.close()

    async def arrive():
        waiting.clear()
        reader, writer = await asyncio.open_connection(*chosen.at[0])
        writer.write(b"GET / HTTP/1.1\r\n")
        await waiting.wait()
        return reader, writer

    async def turned_away():
        reader, writer = await arrive()
        with contextlib.suppress(ConnectionResetError):
            assert not await asyncio.wait_for(reader.read(), 1)
        writer.close()

    with patch.dict(os.environ, QOO_SHARE_LOG="1"), patch.dict("sys.modules", qoo_log=log), \
            patch.object(log, "start"), patch.object(loop, "add_signal_handler"), \
            patch.object(gate.Gate, "bring_in", brought), \
            patch.object(gate.Gate, "ready", lambda *_: ready.set()), patch.object(gate, "who_is", ask):
        task = asyncio.create_task(gate.run(chosen))
        try:
            await ready.wait()
            early = [await arrive() for _ in range(8)]
            await turned_away()  # no ninth place
            if leave:
                left.clear()
                early.pop()[1].close()
                await asyncio.wait_for(left.wait(), 1)
                early.append(await arrive())  # takes the vacant place
            with socket.socket(socket.AF_UNIX) as line:
                line.bind(path)
                # Delay listen until a real connect has been refused.
                refused = asyncio.Event()
                connect = asyncio.open_unix_connection

                async def attempt(*args):
                    try:
                        return await connect(*args)
                    except ConnectionRefusedError:
                        refused.set()
                        raise

                with patch.object(asyncio, "open_unix_connection", attempt):
                    await refused.wait()
                    async with await asyncio.start_unix_server(serve, sock=line):
                        for reader, writer in early:
                            assert await reader.readline() == b"GET / HTTP/1.1\r\n"
                            writer.close()
            Path(path).unlink(missing_ok=True)
            await turned_away()  # a later outage gets no extra wait
        finally:
            on.unlink()
            await task


async def ending(on, when):
    """No listener or readiness after stop, including while changing interfaces."""
    loop = asyncio.get_running_loop()
    chosen = SimpleNamespace(watch=[on], listen=[("one", 1), ("two", 2)], certificate=None)
    signals, opened, closed = {}, [], []

    async def start(way):
        opened.append(way.host)
        if when == "starting" and len(opened) == 1:
            on.unlink()
        elif when == "waiting":
            loop.call_soon(signals[signal.SIGTERM])

    async def close(way):
        if way.host in opened:
            closed.append(way.host)

    async def look(way):
        raise AssertionError("checked a listener again after stopping")

    if when != "missing":
        on.touch()
    with patch.object(loop, "add_signal_handler", signals.__setitem__), \
            patch.object(gate.Way, "open", start), patch.object(gate.Way, "close", close), \
            patch.object(gate.Way, "look", look), contextlib.redirect_stdout(io.StringIO()):
        await gate.run(chosen)
    assert opened == closed == {"missing": [], "starting": ["one"], "waiting": ["one", "two"]}[when]
    assert hasattr(chosen, "at") == (when == "waiting")


async def busy(on):
    """A bind retry ends as soon as the share ends."""
    loop = asyncio.get_running_loop()
    chosen = SimpleNamespace(watch=[on], listen=[("127.0.0.1", 1)], certificate=None)
    attempts = []

    def bind(address):
        attempts.append(address)
        assert len(attempts) == 1, attempts
        loop.call_soon(on.unlink)
        raise OSError("port in use")

    on.touch()
    with patch.object(loop, "add_signal_handler"), patch.object(gate.socket, "socket") as socket:
        socket.return_value.bind.side_effect = bind
        await gate.run(chosen)
        socket.return_value.close.assert_called_once()
    assert attempts == chosen.listen and not hasattr(chosen, "at")


async def watching(on):
    import qoo_log  # loaded by the gate even when the scripts are outside sys.path

    second = on.with_suffix(".other")
    second.touch()
    on.touch()
    stop = asyncio.Event()
    with patch.object(qoo_log, "notifications", return_value=None), qoo_log.watch([on, second], stop) as running:
        os.utime(on, ns=(1, 1))
        assert running()
        replacement = second.with_suffix(".new")
        replacement.touch()
        replacement.replace(second)
        assert not running() and stop.is_set()

    # No caller polls here. Only an inotify callback can set the event.
    events = qoo_log.notifications([on])
    if events is not None:
        os.close(events)
        stop = asyncio.Event()
        with qoo_log.watch([on, second], stop):
            on.unlink()
            on.touch()
            await asyncio.wait_for(stop.wait(), 5)


async def mac(on):
    """The Mac door keeps the same file across a touch, then ends on replacement."""
    import qoo_log

    on.touch()
    changed = []
    chosen = SimpleNamespace(watch=on, listen=[], vnc=None, gate=None, slow=1)

    async def connect(self, path):
        os.utime(on, ns=(2, 2))

    async def command(self, *words):
        return {"ok": True}

    async def poll(seconds):
        if seconds == 2:
            await asyncio.Event().wait()
        assert not changed
        replacement = on.with_suffix(".next")
        replacement.touch()
        replacement.replace(on)
        changed.append(True)

    with patch.object(qoo_log, "notifications", return_value=None, create=True), \
            patch.object(door, "socket_path", return_value="unused"), \
            patch.object(door.Qoo, "open", connect), patch.object(door.Qoo, "cmd", command), \
            patch.object(door, "Door", return_value=SimpleNamespace(ending=set(), macs=None, folder=on.parent / "unused")), \
            patch.object(asyncio, "sleep", poll), patch.object(asyncio.get_running_loop(), "add_signal_handler"):
        assert await door.run(chosen) == 0
    assert changed


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, QOO_SHARE_LOG=""):
        on = Path(folder) / "on"
        stalled(on.parent)
        for leave in (False, True):
            asyncio.run(asyncio.wait_for(early(on, leave), 5))
        for when in ("missing", "starting", "waiting"):
            asyncio.run(ending(on, when))
        asyncio.run(busy(on))
        asyncio.run(watching(on))
        asyncio.run(mac(on))
    print("Sharing shutdown checks passed")
