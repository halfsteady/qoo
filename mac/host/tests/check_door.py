"""Run the real qoo-door Mac endpoints with a temporary synthetic owner."""
import asyncio
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "mac/host"))
import first_try
sys.path.insert(0, str(ROOT / "tests"))
import run
import loopback_gate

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
        if path == "/mac/pair":
            assert "qoo-mac-app" not in headers
        return method, path, headers


def frame(kind, data=b"", target=0, more=0):
    return struct.pack(">IHHI", len(data), kind, more, target) + data


class MacFrames:
    """Observe the actual client close code before Web.read answers it."""
    def __init__(self, web):
        self.reader = web.reader
        self.stage = "header"
        self.code = None
        web.reader = self

    async def readexactly(self, n):
        data = await self.reader.readexactly(n)
        if self.stage == "header":
            self.closing = data[0] == 0x88
            self.stage = "size" if data[1] & 127 >= 126 else "mask"
        elif self.stage == "size":
            self.stage = "mask"
        elif self.stage == "mask":
            self.mask = data
            self.stage = "payload"
        else:
            if self.closing and n >= 2:
                self.code = struct.unpack_from(">H", door.unmasked(data, self.mask))[0]
            self.stage = "header"
        return data


async def exercise_host(test, macs, device, calls, failures, frames, front):
    local, other = "a" * 40, "b" * 40
    newer = other + " 124"
    offers = {"stop": newer, "quit": local + " 125", "lock": other + " 122", "sleep": None,
              "apps-stop": newer, "apps-quit": newer, "apps-lock": other + " 123",
              "apps-sleep": other + "  999", "waiting": other + " 124 https://other.example"}
    ends = ("stop", "quit", "lock", "sleep")
    endings = ends + tuple("apps-" + mode for mode in ends)

    def final_records(mode):
        apps = mode.startswith("apps-")
        action = mode.split("-")[-1]
        code, reason = 0, b"Sharing was stopped on the Mac"
        records = b""
        if action in ("lock", "sleep"):
            code = 3
            if apps:
                records += frame(3, bytes([0, 2, 1 if action == "lock" else 2, 0]))
                reason = b"The Mac session is unavailable. Restart sharing on the Mac."
            elif action == "lock":
                records += frame(3, bytes([1, 2, 1, 0]))
                reason = b"Screen locked. Reconnect to choose a window again."
            else:
                reason = b"Cannot determine the Mac screen lock state. Start sharing from the Mac login session."
        if not apps:
            records += frame(0x21, target=1)
        return records + frame(2, struct.pack(">BH", code, len(reason)) + reason)

    async def expect(word):
        line = (await test.stdout.readline()).strip()
        assert line == word.encode(), (word, line[:60])

    def press(word):
        test.stdin.write(word.encode() + b"\n")

    async def packet(reader, kind, target=0):
        n, k, flags, wid = struct.unpack(">IHHI", await reader.readexactly(12))
        assert (k, flags, wid) == (kind, 0, target) and n < 4096, (k, flags, wid, n)
        return await reader.readexactly(n)

    async def gone():
        while device in macs.live:
            await asyncio.sleep(.01)

    async def view(mode, quiet):
        await expect("waiting")
        app_mode = mode.startswith("apps-") or mode in ("apps", "brief")
        reader, writer = await asyncio.open_unix_connection(path)
        try:
            if mode == "waiting":
                press("stop")
                assert await reader.read() == b""
                return
            hello = frame(0x101, struct.pack(">IHHH4sfffBB", 0x514d4143, 1, 0, 4, b"demo", 0, 0, 1, 1, 1))
            writer.write(hello[:5])
            assert (await packet(reader, 1)).endswith(b"qoo-mac/1")
            if mode == "apps-preparing":
                await expect("preparing")
                press("stop")
                assert await reader.read() == final_records(mode)
                assert frames[-1].code == 1000
                return
            token = struct.pack(">Q", 37)
            writer.write(hello[5:] + frame(0x150, token))
            assert await packet(reader, 3) == bytes([int(not app_mode), 2, 0, 0])
            assert await packet(reader, 0x50) == token
            second, extra = await asyncio.open_unix_connection(path)
            assert await second.read(1) == b""
            extra.close()
            await extra.wait_closed()
            if app_mode:
                await expect("connected")
            else:
                writer.write(frame(0x110, b"\1"))
                assert b"Fixture" in await packet(reader, 0x10, 1)
                window = await packet(reader, 0x20, 1)
                assert b"Sample" in window and window[17] == 10
                for number, flag, last in [(1, 1, 0x65), (2, 0, 0x41)]:
                    image = await packet(reader, 0x22, 1)
                    assert struct.unpack(">II", image[:8]) == (number, 1)
                    assert image[13] == flag and image[-1] == last
                await expect("sharing")
            if quiet:
                # Trigger the door's 1011 close before the next viewer.
                previous = door.SILENT
                door.SILENT = 0
                try:
                    assert await reader.read(1) == b""
                finally:
                    door.SILENT = previous
            elif mode in endings or mode == "partial":
                press("end")
                remaining = await reader.read()
                if mode == "partial":
                    # Fragments already submitted before Stop may be in flight.
                    # No complete third picture, and BYE must still be intact.
                    while len(remaining) >= 12:
                        size, kind, more, window = struct.unpack_from(">IHHI", remaining)
                        if kind != 0x22:
                            break
                        assert size == 65536 - 12 and more == 1 and window == 1
                        remaining = remaining[12 + size:]
                assert remaining == final_records(mode), (mode, remaining[:180])
                assert frames[-1].code == 1000, (mode, frames[-1].code)
            elif mode.startswith("blocked"):
                wire = front.client
                wire.pause_reading()
                try:
                    press("end")
                    await asyncio.wait_for(expect("ended"), 2.5)
                finally:
                    wire.abort()
            elif mode == "replace":
                press("replace")
                assert await reader.read() == b""
                await expect("replaced")
                new_reader, new_writer = await asyncio.open_unix_connection(path)
                try:
                    new_writer.write(b"*")
                    assert await new_reader.readexactly(1) == b"*"
                    press("release")
                finally:
                    new_writer.close()
                    await new_writer.wait_closed()
            elif mode == "remove":
                await macs.change(OWNER["account"], "remove", device)
                assert await reader.read() == b""
        finally:
            left = asyncio.get_running_loop().time()
            writer.close()
            await writer.wait_closed()
        return left

    await expect("paired")
    assert not calls and not macs.live
    path = macs.path(device)
    for mode in endings + ("waiting", "apps-preparing", "partial", "blocked", "blocked-sleep",
                           "viewer", "apps", "brief", "replace", "refused", "limited", "remove"):
        macs.offer = offers.get(mode)
        count = len(calls)
        status = {"viewer": 503, "brief": 409, "refused": 403, "limited": 429}.get(mode)
        if status:
            failures.append(status)
        press(mode)
        if mode not in ("limited", "refused"):
            left = await view(mode, quiet=mode in ("viewer", "apps"))
            if mode == "viewer":
                # A second session requires a new SHOW and a fresh choice.
                await view(mode, quiet=False)
                assert calls[count + 1] - calls[count] >= .95
        if not mode.startswith("blocked"):
            await expect("ended")
        await gone()
        assert macs.sources[count] == (None if mode == "apps-quit" else local + " 123"), mode
        if mode == "brief":
            assert calls[count + 1] - calls[count] >= .95  # legacy 409
            assert calls[count + 2] - left >= .95  # normal short app session
        assert len(calls) == count + {"viewer": 3, "apps": 2, "brief": 3, "replace": 2}.get(mode, 1), mode
        assert not os.path.exists(path)


async def trial(folder, secure, sharing=False):
    os.environ.update(XDG_RUNTIME_DIR=folder, QOO_SETTINGS=folder + "/settings")
    options = SimpleNamespace(page=str(ROOT / "collaboration/door/page"), macs="fixture")
    site = Trial(options, PretendDesktop())
    macs = site.macs

    async def no_launcher(*args):
        pass

    # Observe the real bridge, including its automatic WebSocket pings.
    connected = asyncio.get_running_loop().create_future()
    bridge = macs.bridge

    async def observe(web, head, path):
        connected.set_result((web, web.heard))
        await bridge(web, head, path)

    door.PING = 0.1
    calls, failures = [], []
    if sharing:
        frames = []

        async def watch(web, head, path):
            if macs.offer is not None:
                head.append("Qoo-Mac-App: " + macs.offer)
            frames.append(MacFrames(web))
            await bridge(web, head, path)

        macs.bridge = watch
        connect = macs.connect

        macs.sources = []

        async def record(*args):
            macs.sources.append(args[-1].get("qoo-mac-app"))
            calls.append(asyncio.get_running_loop().time())
            if failures:
                raise door.Refused("Fixture", failures.pop())
            await connect(*args)

        macs.connect = record
    else:
        macs.bridge = observe
    macs.menu = no_launcher
    async with loopback_gate.loopback(run.script("qoo-gate"), site, OWNER, folder, split=sharing) as (front, port):
        if sharing:
            bring_in = front.bring_in

            async def track(reader, writer, host, client_port):
                front.client = writer.transport
                await bring_in(reader, writer, host, client_port)

            front.bring_in = track
        args = ["build/door-tests", port]
        if secure:
            path = Path(folder)
            loopback_gate.fixtures(path)
            for label, ca, expectation in [] if sharing else [("wrong", "trial", "name"), ("leaf", "other", "chain")]:
                front.secure = loopback_gate.context(path, label)
                reject = await asyncio.create_subprocess_exec(*args, str(path / (ca + ".der")), expectation,
                                                              stdout=asyncio.subprocess.PIPE)
                try:
                    output, _ = await reject.communicate()
                    assert reject.returncode == 0 and output == b"PASS TLS rejection\n", output[:100]
                    assert not macs.pending and not macs.attempts
                finally:
                    if reject.returncode is None:
                        reject.kill()
                        await reject.wait()
            if not sharing:
                print("PASS Swift client rejected wrong hostname and untrusted issuer before pairing")
            front.secure = loopback_gate.context(path, "leaf")
            args.append(str(path / "trial.der"))
        env = os.environ.copy()
        env.pop("QOO_DOOR_FIXTURE", None)
        if sharing:
            env["QOO_DOOR_FIXTURE"] = folder + "/local"
        test = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, env=env)
        try:
            code = (await test.stdout.readline()).decode().strip()
            assert macs.waiting(OWNER["account"]), "No pairing offer. " + (code if code.startswith("Upgrade failed") else "")
            assert len(code) == 6 and code == macs.pending["code"]
            assert macs.pending["name"] == "Disposable Mac"
            device = macs.pending["id"]
            await macs.change(OWNER["account"], "approve", device)
            if sharing:
                await exercise_host(test, macs, device, calls, failures, frames, front)
                assert await test.wait() == 0
                return ("app hint (newer, same, older, equal time, absent, malformed, unstamped), "
                        "explicit press, shared Server, two frames, second viewer refused, "
                        "BYE then 1000 for Stop/Quit/lock/sleep in both modes, wait, preparation, partial picture, blocked gate, "
                        "removal, fresh picker, app reconnect, short session pause, replacement, 1011, 503, 403, 409, 429")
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
    return "loopback pairing, idle pong, split HELLO, STATUS, PONG, 140000-byte response and removal"


def check_report(folder):
    path = Path(folder) / "windows.log"
    empty = "Qoo trial: no launch recorded"
    assert first_try.report(folder) == empty
    path.write_bytes(b"1 trial=launch\n2 trial=setupFailed\n3 trial=launch\n"
                     b"4 trial=comparing\n5 trial=123456\n6 trial=paired id=private\n"
                     b"7 app=example.app title=Fixture\n8 trial=https://qoo.example\n"
                     b"9 trial=private-key\n10 trial=paired\n11 trial=sharing\xff\n")
    assert first_try.report(folder) == "Qoo trial: launch > comparing > paired"
    path.chmod(0o644)
    assert first_try.report(folder) == empty
    path.chmod(0o600)
    path.rename(path.with_suffix(".other"))
    path.symlink_to(path.with_suffix(".other"))
    assert first_try.report(folder) == empty
    print("PASS private trial report, fixed labels only")


if __name__ == "__main__":
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        check_report(folder)
    for secure in (False, True):
        for sharing in (False, True):
            with tempfile.TemporaryDirectory(dir="/tmp") as folder:
                result = asyncio.run(asyncio.wait_for(trial(folder, secure, sharing), 35))
                print("PASS", "WSS" if secure else "WS", result)
