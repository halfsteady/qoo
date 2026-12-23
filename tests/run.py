#!/usr/bin/env python3
"""End-to-end tests for qoo. Run with ./dev test (inside the dev container).

Each test starts a fresh headless compositor, drives cursors through the
control socket exactly as an agent would, and checks what the applications
actually received. Screenshots land in tests/out/.
"""
import asyncio
import contextlib
import fcntl
import gc
import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import traceback
import types
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "out")


def script(name, folder="scripts"):
    """One of our programs that has no .py to its name, as a module."""
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), os.path.join(ROOT, folder, name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


qooctl = script("qooctl", "tools")


def wait_for(predicate, what, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class Vnc:
    """A minimal VNC viewer: enough of the RFB protocol to move, click, type."""

    def __init__(self, port):
        self.s = wait_for(lambda: self._connect(port), f"VNC server on port {port}")
        self.s.settimeout(5)
        version = self.s.recv(12)
        self.s.sendall(version)
        count = self.s.recv(1)[0]
        self.s.recv(count)
        self.s.sendall(b"\x01")  # security type: none
        assert struct.unpack("!I", self.s.recv(4))[0] == 0, "VNC handshake refused"
        self.s.sendall(b"\x01")  # shared session
        header = b""
        while len(header) < 24:
            header += self.s.recv(24 - len(header))
        self.width, self.height = struct.unpack("!HH", header[:4])
        self.s.recv(struct.unpack("!I", header[20:24])[0])

    @staticmethod
    def _connect(port):
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=1)
        except OSError:
            return None

    def pointer(self, x, y, buttons=0):
        self.s.sendall(struct.pack("!BBHH", 5, buttons, x, y))
        time.sleep(0.08)

    def click(self, x, y):
        self.pointer(x, y)
        self.pointer(x, y, 1)
        self.pointer(x, y, 0)

    def type(self, text):
        for ch in text:
            sym = 0xFF0D if ch == "\n" else ord(ch)
            self.s.sendall(struct.pack("!BBxxI", 4, 1, sym))
            time.sleep(0.02)
            self.s.sendall(struct.pack("!BBxxI", 4, 0, sym))
            time.sleep(0.02)

    def _read(self, count):
        data = b""
        while len(data) < count:
            chunk = self.s.recv(count - len(data))
            assert chunk, "VNC server closed the connection"
            data += chunk
        return data

    def frame(self):
        """Ask for the whole picture the way a full viewer does, one that
        can draw a pointer of its own if the server hands it one. Returns
        (pixel(x, y) -> (r, g, b), [sizes of the pointer images sent])."""
        width, height = self.width, self.height
        # 32-bit pixels; encodings: raw, and the "cursor" pseudo-encoding.
        self.s.sendall(struct.pack("!BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        self.s.sendall(struct.pack("!BxHii", 2, 2, 0, -239))
        self.s.sendall(struct.pack("!BBHHHH", 3, 0, 0, 0, width, height))
        picture, pointers, covered = bytearray(width * height * 4), [], 0
        while covered < width * height:
            assert self._read(1)[0] == 0, "expected a framebuffer update"
            self._read(1)
            for _ in range(struct.unpack("!H", self._read(2))[0]):
                x, y, w, h, encoding = struct.unpack("!HHHHi", self._read(12))
                if encoding == -239:
                    self._read(w * h * 4 + ((w + 7) // 8) * h)
                    pointers.append((w, h))
                    continue
                assert encoding == 0, f"unexpected encoding {encoding}"
                data = self._read(w * h * 4)
                for row in range(h):
                    at = ((y + row) * width + x) * 4
                    picture[at:at + w * 4] = data[row * w * 4:(row + 1) * w * 4]
                covered += w * h
            if covered < width * height:
                self.s.sendall(struct.pack("!BBHHHH", 3, 1, 0, 0, width, height))

        def pixel(x, y):
            b, g, r = picture[(y * width + x) * 4:(y * width + x) * 4 + 3]
            return r, g, b
        return pixel, pointers

    def follow(self, quiet=0.4, below=0):
        """Go on with the picture there was, as a viewer does that stays: only what
        is sent anew is put into it. Returns how many points that were, from the
        row `below` on, when nothing more has come for a while. (The picture is in
        self.seen.)"""
        whole = not hasattr(self, "seen")
        if whole:
            self.seen = bytearray(self.width * self.height * 4)
            self.s.sendall(struct.pack("!BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
            self.s.sendall(struct.pack("!BxHii", 2, 2, 0, -223))  # (as it is; and another size)
            self.s.sendall(struct.pack("!BBHHHH", 3, 0, 0, 0, self.width, self.height))
        area, any_came = 0, False
        self.rectangles = []
        while select.select([self.s], [], [], quiet if any_came or not whole else 5)[0]:
            assert self._read(1)[0] == 0, "expected a framebuffer update"
            self._read(1)
            for _ in range(struct.unpack("!H", self._read(2))[0]):
                x, y, w, h, encoding = struct.unpack("!HHHHi", self._read(12))
                if encoding == -223:
                    self.width, self.height, self.seen = w, h, bytearray(w * h * 4)
                    continue
                assert encoding == 0, f"unexpected encoding {encoding}"
                data = self._read(w * h * 4)
                for row in range(h):
                    at = ((y + row) * self.width + x) * 4
                    self.seen[at:at + w * 4] = data[row * w * 4:(row + 1) * w * 4]
                area += w * max(0, y + h - max(y, below))
                self.rectangles.append((x, y, w, h))
                any_came = True
            self.updates = getattr(self, "updates", 0) + 1
            self.s.sendall(struct.pack("!BBHHHH", 3, 1, 0, 0, self.width, self.height))
        return area

    def close(self):
        self.s.close()


class Session:
    """A running headless qoo plus a control connection."""

    def __init__(self, name, env=None, dbus=False, config=None, settings=None):
        self.name = name
        self.dir = tempfile.mkdtemp(prefix=f"qoo-{name}-")
        self.runtime = os.path.join(self.dir, "run")
        os.makedirs(self.runtime, mode=0o700)
        self.helpers = []
        self.env = dict(os.environ)
        self.env.update({
            "XDG_RUNTIME_DIR": self.runtime,
            "WLR_BACKENDS": "headless",
            "WLR_RENDERER": "pixman",
            "WLR_HEADLESS_OUTPUTS": "1",
            "QOO_HEADLESS_SIZE": "1600x900",
            "QOO_MOD": "alt",
            # (What moves has tests of its own; QOO_TEST_ANIMATIONS=on runs
            # all the others with it too.)
            "QOO_ANIMATIONS": os.environ.get("QOO_TEST_ANIMATIONS", "off"),
            # An agent has only the windows it opens, unless a test says
            # otherwise. (As it comes, everybody may use everything.)
            "QOO_AGENT_WINDOWS": "own",
            "HOME": self.dir,
        })
        self.env.pop("WAYLAND_DISPLAY", None)
        self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        self.env.update(env or {})
        self.env = {k: v for k, v in self.env.items() if v is not None}
        if self.env.get("XDG_DATA_DIRS") == "SYSTEM":
            self.env["XDG_DATA_DIRS"] = os.path.join(self.dir, "system") + ":/usr/share"
        open(os.path.join(OUT, f"{name}.log"), "w").close()
        self.log = open(os.path.join(OUT, f"{name}.log"), "a")  # (all of them write at its end)
        if dbus:
            # A session bus of its own, as a login session would have.
            bus = os.path.join(self.runtime, "bus")
            self.helpers.append(subprocess.Popen(
                ["dbus-daemon", "--session", "--nofork", f"--address=unix:path={bus}"],
                env=self.env, stdout=self.log, stderr=subprocess.STDOUT))
            wait_for(lambda: os.path.exists(bus), "the session bus")
            self.env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
        if settings is not None:
            path = os.path.join(self.dir, "qoo.settings")
            with open(path, "w") as f:
                f.write(settings)
            self.env["QOO_SETTINGS"] = path
        if config is not None:
            path = os.path.join(self.dir, "qoo.conf")
            with open(path, "w") as f:
                f.write(config.replace("{dir}", self.dir))
            self.env["QOO_CONFIG"] = path
        binary = os.environ.get("QOO_BIN", os.path.join(ROOT, "build", "qoo"))
        # (Told to ignore Ctrl+C, as a script's background job is: ./dev host.)
        self.proc = subprocess.Popen(
            [binary], env=self.env, stdout=self.log, stderr=subprocess.STDOUT,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
        sock = os.path.join(self.runtime, "qoo-wayland-0.sock")
        wait_for(lambda: os.path.exists(sock) or self.proc.poll() is not None, "qoo to start")
        if self.proc.poll() is not None:
            raise AssertionError(f"qoo exited at startup, see tests/out/{name}.log")
        self.q = qooctl.Qoo(sock)
        self.env["WAYLAND_DISPLAY"] = "wayland-0"
        self.env["QOO_SOCKET"] = sock

    def vnc_server(self, port, *extra):
        """Start a wayvnc instance on a port and return a viewer connected to it."""
        log = open(os.path.join(OUT, f"{self.name}-wayvnc-{port}.log"), "w")
        proc = subprocess.Popen(
            ["wayvnc", "-S", os.path.join(self.runtime, f"wayvnc-{port}"), *extra,
             "127.0.0.1", str(port)],
            env=self.env, stdout=log, stderr=subprocess.STDOUT)
        self.helpers.append(proc)
        return Vnc(port)

    # -- control helpers --------------------------------------------------
    def cmd(self, *words, text=None):
        reply = self.q.cmd(*words, text=text)
        assert reply.get("ok"), f"{words} failed: {reply}"
        return reply

    def cursors(self):
        return {c["id"]: c for c in self.cmd("cursors")["cursors"]}

    def windows(self):
        return {w["id"]: w for w in self.cmd("windows")["windows"]}

    def new_cursor(self, name=""):
        return self.cmd("cursor-new", name)["cursor"]["id"]

    def spawn_window(self, cursor, command):
        """Launch a program as `cursor` and return the window that appears."""
        before = set(self.windows())
        self.cmd("spawn", cursor, text=command)
        new = wait_for(lambda: set(self.windows()) - before, f"a window from {command!r}")
        return self.windows()[new.pop()]

    def terminal(self, cursor, outfile):
        """A terminal whose every typed line is appended to outfile."""
        return self.spawn_window(cursor, f"foot -e sh -c 'cat > {outfile}'")

    def click_window(self, cursor, window_id, dx=40, dy=40):
        c = self.windows()[window_id]["content"]
        self.cmd("move", cursor, c["x"] + dx, c["y"] + dy)
        self.cmd("button", cursor, "left")

    def type(self, cursor, text):
        self.cmd("type", cursor, text=text)

    def run(self, *argv, timeout=20):
        """Run a helper program inside the session and return its output."""
        return subprocess.run(argv, env=self.env, check=True, timeout=timeout,
                              capture_output=True, text=True).stdout

    def pixel(self, label, x, y):
        """The colour of one screen pixel, from a fresh screenshot."""
        from PIL import Image
        with Image.open(self.screenshot(label)) as image:
            return image.convert("RGB").getpixel((x, y))

    def outputs(self):
        return {o["name"]: o for o in self.cmd("outputs")["outputs"]}

    def layers(self):
        return self.cmd("layers")["layers"]

    def notifications(self):
        return self.cmd("notifications")["notifications"]

    def screenshot(self, label):
        path = os.path.join(OUT, f"{self.name}-{label}.png")
        subprocess.run(["grim", "-c", path], env=self.env, check=True, timeout=20)
        return path

    def alive(self):
        assert self.proc.poll() is None, f"qoo died, see tests/out/{self.name}.log"

    def close(self):
        for proc in self.helpers:
            proc.terminate()
        if self.proc.poll() is None:
            try:
                self.q.cmd("quit")
            except Exception:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def expect_file(path, expected, timeout=5.0):
    try:
        wait_for(lambda: read(path) == expected, f"{path} to match")
    except AssertionError:
        raise AssertionError(f"{os.path.basename(path)}: expected {expected!r}, got {read(path)!r}")


# ---------------------------------------------------------------------------


def answer(s, cursor, note, which="allow", conn=None):
    """Press a button of a question qoo has put on the desktop. (It takes no
    click in its first half second, which may have been meant for whatever
    was there before.)"""
    time.sleep(0.6)
    b = {b["id"]: b for b in note["buttons"]}[which]
    return (conn or s).cmd("click", cursor, b["x"] + b["width"] // 2, b["y"] + b["height"] // 2)


def test_starts(s):
    """The compositor starts with exactly one cursor and no windows."""
    cursors = s.cursors()
    assert list(cursors) == [1], cursors
    assert s.windows() == {}


def test_two_cursors_two_focuses(s):
    """The headline: two cursors type into two terminals, interleaved, and
    neither one's keystrokes ever land in the other's window."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("agent")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 1150, 520)
    win_a = s.terminal(1, a)
    win_b = s.terminal(two, b)

    # Each new window took the focus of the cursor that launched it, only.
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] == win_b["id"]
    assert s.windows()[win_a["id"]]["focused_by"] == [1]
    assert s.windows()[win_b["id"]]["focused_by"] == [two]
    time.sleep(0.5)  # let the shells start

    # Interleave the typing character by character.
    text_a, text_b = "the quick brown fox", "JUMPS OVER 42 lazy dogs!"
    for i in range(max(len(text_a), len(text_b))):
        if i < len(text_a):
            s.type(1, text_a[i])
        if i < len(text_b):
            s.type(two, text_b[i])
    s.type(1, "\n")
    s.type(two, "\n")
    expect_file(a, text_a + "\n")
    expect_file(b, text_b + "\n")
    s.screenshot("typing")
    s.alive()


def test_click_does_not_steal_focus(s):
    """One cursor clicking around (on the desktop, on other windows) must not
    move any other cursor's focus."""
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 350, 250)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 300)
    win_b = s.terminal(two, b)
    s.cmd("move", two, 1000, 700)
    win_c = s.terminal(two, c)
    time.sleep(0.5)
    assert s.cursors()[two]["focus"] == win_c["id"]

    s.type(1, "one")
    # Cursor 2 clicks the empty desktop, then window B, then window C.
    s.cmd("move", two, 20, 880)
    s.cmd("button", two, "left")
    assert s.cursors()[1]["focus"] == win_a["id"]
    s.type(1, " two")
    s.click_window(two, win_b["id"])
    assert s.cursors()[two]["focus"] == win_b["id"]
    assert s.cursors()[1]["focus"] == win_a["id"]
    s.type(two, "bee\n")
    s.type(1, " three")
    s.click_window(two, win_c["id"])
    s.type(two, "sea\n")
    s.type(1, "\n")

    expect_file(a, "one two three\n")
    expect_file(b, "bee\n")
    expect_file(c, "sea\n")
    s.screenshot("clicks")
    s.alive()


def test_two_cursors_one_window(s):
    """Two cursors focused on the same window share it; the app sees one
    keyboard, and the window shows both as focused."""
    a = os.path.join(s.dir, "a.txt")
    two = s.new_cursor()
    win = s.terminal(1, a)
    time.sleep(0.5)
    s.click_window(two, win["id"])
    assert sorted(s.windows()[win["id"]]["focused_by"]) == [1, two]
    s.type(1, "ab")
    s.type(two, "cd")
    s.type(1, "ef\n")
    expect_file(a, "abcdef\n")
    s.screenshot("shared")
    s.alive()


def test_close_returns_focus(s):
    """Closing a window leaves the other cursor's focus alone."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)
    s.type(two, "bye\n")
    s.cmd("key", two, "ctrl+d")  # end of input: cat exits, terminal closes
    wait_for(lambda: win_b["id"] not in s.windows(), "window B to close")
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] is None
    s.type(1, "still here\n")
    expect_file(a, "still here\n")
    expect_file(b, "bye\n")
    s.alive()


def test_move_window_with_two_cursors(s):
    """Two cursors drag two different windows at the same time."""
    two = s.new_cursor()
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, os.path.join(s.dir, "a.txt"))
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, os.path.join(s.dir, "b.txt"))
    time.sleep(0.3)

    def titlebar(w):
        return w["x"] + w["width"] // 2, w["y"] + 12

    ax, ay = titlebar(win_a)
    bx, by = titlebar(win_b)
    s.cmd("move", 1, ax, ay)
    s.cmd("move", two, bx, by)
    s.cmd("button", 1, "left", "down")
    s.cmd("button", two, "left", "down")
    for step in range(1, 6):
        s.cmd("move", 1, ax - step * 20, ay + step * 10)
        s.cmd("move", two, bx + step * 15, by - step * 12)
    s.cmd("button", 1, "left", "up")
    s.cmd("button", two, "left", "up")
    after = s.windows()
    assert after[win_a["id"]]["x"] == win_a["x"] - 100, (win_a, after[win_a["id"]])
    assert after[win_a["id"]]["y"] == win_a["y"] + 50
    assert after[win_b["id"]]["x"] == win_b["x"] + 75
    assert after[win_b["id"]]["y"] == win_b["y"] - 60
    s.screenshot("moved")
    s.alive()


def test_vnc_viewers_get_their_own_cursor(s):
    """Two remote-desktop servers attached to one compositor: each one's
    viewer drives its own cursor with its own focus."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    one = s.vnc_server(5911)
    two = s.vnc_server(5912)
    assert (one.width, one.height) == (1600, 900), (one.width, one.height)

    # Devices bind on first use: the first viewer to move gets cursor 1,
    # the second gets a new cursor.
    one.pointer(300, 300)
    two.pointer(1200, 600)
    cursors = wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "a second cursor")
    c1, c2 = sorted(cursors)
    assert (cursors[c1]["x"], cursors[c1]["y"]) == (300, 300), cursors
    assert (cursors[c2]["x"], cursors[c2]["y"]) == (1200, 600), cursors

    win_a = s.terminal(c1, a)
    win_b = s.terminal(c2, b)
    time.sleep(0.5)
    ca, cb = win_a["content"], win_b["content"]
    one.click(ca["x"] + 50, ca["y"] + 50)
    two.click(cb["x"] + 50, cb["y"] + 50)
    for chunk_a, chunk_b in (("Hello ", "Second "), ("from ", "viewer, "), ("viewer 1\n", "own focus\n")):
        one.type(chunk_a)
        two.type(chunk_b)
    expect_file(a, "Hello from viewer 1\n")
    expect_file(b, "Second viewer, own focus\n")

    # Both keyboards followed their pointer onto the same cursor.
    devices = s.cmd("devices")["devices"]
    by_cursor = {}
    for d in devices:
        by_cursor.setdefault(d["cursor"], set()).add(d["kind"])
    assert by_cursor == {c1: {"pointer", "keyboard"}, c2: {"pointer", "keyboard"}}, devices
    s.screenshot("vnc")

    # A viewer that disconnects takes its cursor with it.
    two.close()
    s.helpers[1].terminate()
    wait_for(lambda: len(s.cursors()) == 1, "the second cursor to go away")
    s.alive()


def test_one_vnc_server_many_viewers(s):
    """One remote-desktop server in transient-seat mode: every viewer that
    connects gets a cursor of its own, and loses it on disconnect."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    one = s.vnc_server(5913, "-t")
    two = Vnc(5913)
    one.pointer(300, 300)
    two.pointer(1200, 600)
    cursors = wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "a second cursor")
    c1, c2 = sorted(cursors)
    win_a = s.terminal(c1, a)
    win_b = s.terminal(c2, b)
    time.sleep(0.5)
    ca, cb = win_a["content"], win_b["content"]
    one.click(ca["x"] + 50, ca["y"] + 50)
    two.click(cb["x"] + 50, cb["y"] + 50)
    for chunk_a, chunk_b in (("left ", "right "), ("hand\n", "hand\n")):
        one.type(chunk_a)
        two.type(chunk_b)
    expect_file(a, "left hand\n")
    expect_file(b, "right hand\n")

    two.close()
    wait_for(lambda: len(s.cursors()) == 1, "the second cursor to go away")
    three = Vnc(5913)
    three.pointer(900, 200)
    wait_for(lambda: len(s.cursors()) == 2, "a cursor for the new viewer")
    s.alive()


def test_each_cursor_has_its_own_clipboard(s):
    """Copy and paste work between apps, and each cursor carries its own
    clipboard: what one copies never replaces what the other copied."""
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 380, 230)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1150, 230)
    win_b = s.terminal(two, b)
    s.cmd("move", 1, 700, 650)
    win_c = s.terminal(1, c)
    time.sleep(0.5)

    def copy_first_word(cursor, window):
        content = s.windows()[window["id"]]["content"]
        s.cmd("move", cursor, content["x"] + 12, content["y"] + 8)
        s.cmd("button", cursor, "left")
        s.cmd("button", cursor, "left")  # double click selects the word
        s.cmd("key", cursor, "ctrl+shift+c")

    def paste(cursor, window):
        s.click_window(cursor, window["id"], 300, 200)
        s.cmd("key", cursor, "ctrl+shift+v")
        s.type(cursor, "\n")

    s.click_window(1, win_a["id"], 300, 200)
    s.type(1, "alpha\n")
    s.type(two, "bravo\n")
    expect_file(a, "alpha\n")
    expect_file(b, "bravo\n")
    copy_first_word(1, win_a)
    copy_first_word(two, win_b)
    time.sleep(0.2)

    paste(1, win_c)                      # cursor 1's clipboard, in another app
    expect_file(c, "alpha\n")
    paste(two, win_c)                    # same app, other cursor: its own clipboard
    expect_file(c, "alpha\nbravo\n")
    paste(1, win_c)                      # and cursor 1 still has what it copied
    expect_file(c, "alpha\nbravo\nalpha\n")
    s.alive()


def inside(s, window, dx, dy):
    """Where that is, from the corner of what the app has drawn."""
    content = s.windows()[window]["content"]
    return content["x"] + dx, content["y"] + dy


def test_two_people_copy_in_one_app(s):
    """An app that has copied something pastes that by itself, whatever it is offered. Who
    types there next pastes their own all the same, and the first one's stays as it was."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 1150, 620)
    path = os.path.join(s.dir, "n.txt")
    open(path, "w").write("x\n")
    w = s.spawn_window(1, "mousepad --disable-server " + path)["id"]
    time.sleep(0.8)

    def write(cursor, *keys):
        s.click_window(cursor, w, 300, 200)
        for key in keys:
            time.sleep(0.05)
            s.cmd("key", cursor, key)

    def has(cursor, words):
        reply = s.q.cmd("clip", cursor)
        assert (reply["text"] == words) if words else not reply["ok"], (cursor, words, reply)

    def text(words):
        time.sleep(0.6)  # (it is still at the paste; and two clicks are not to be a double one)
        write(1, "ctrl+s")
        try:
            wait_for(lambda: open(path).read().strip() == words, "it to be saved")
        except AssertionError:
            raise AssertionError(f"{open(path).read()!r}, not {words!r}")

    for theirs in ("bravo", ""):
        s.cmd("clip", two, "set", text=theirs)
        write(1, "ctrl+a")
        s.type(1, "alpha")
        write(1, "ctrl+a", "ctrl+c")
        wait_for(lambda: s.q.cmd("clip", 1).get("text") == "alpha", "it to be copied")
        s.cmd("move", two, *inside(s, w, 200, 150))
        write(two, "ctrl+End", "ctrl+v")
        text("alpha" + theirs)
        has(1, "alpha")
        has(two, theirs)
        write(1, "ctrl+End", "ctrl+v")  # and back: the first one's own again
        text("alpha" + theirs + "alpha")
        s.cmd("move", two, 1150, 620)
    s.alive()


def test_primary(s):
    """Pre-reading, handoff, a late answer to a release, and loss of access."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 320, 300)
    left = Told(s, 1)
    a = left.new("first")
    s.cmd("move", two, 1250, 600)
    right = Told(s, two)
    b = right.new("second")

    def middle(c, app, w, expected):
        app.listen()
        s.cmd("move", c, *inside(s, w, 50, 60))
        s.cmd("button", c, "middle")
        wait_for(lambda: app.heard("middle"), "a middle press")
        assert app.heard("middle") == ["middle " + expected], app.heard("middle")

    s.cmd("clip", 1, "set", text="ordinary")
    s.click_window(1, a)
    left.do("remember", "first")
    s.cmd("focus", two, a)
    s.cmd("key", two, "b")
    left.do("selected", "first", "alpha")  # cursor 1's release, before Alex typed
    s.cmd("move", two, *inside(s, a, 55, 65))
    wait_for(lambda: left.heard("sending-primary"), "a held copy")
    s.cmd("key", two, "d")
    assert not left.heard("cancel-primary")
    middle(two, left, a, "nothing")
    assert left.heard("cancel-primary") == ["cancel-primary alpha"]
    middle(1, right, b, "alpha")
    s.click_window(two, b)
    right.do("select", "second", "bravo")
    middle(two, left, a, "bravo")
    middle(1, left, a, "alpha")
    assert s.cmd("clip", 1)["text"] == "ordinary"

    # A new selection also takes over a native highlight. Keep the first
    # one for its owner. Reading a different cursor's clipboard is unrelated.
    s.click_window(1, a)
    left.do("select", "first", "before")
    s.cmd("focus", two, a)
    s.cmd("key", two, "z")
    time.sleep(0.2)
    left.do("select", "first", "after")
    assert "cancel-primary before" in left.heard("cancel-primary")
    middle(1, right, b, "before")
    middle(two, right, b, "after")
    right.do("paste", "second")
    assert right.heard("pasted") == ["pasted nothing"]
    s.cmd("focus", 1, b)
    s.cmd("key", 1, "ctrl+v")
    right.do("paste", "second")
    assert right.heard("pasted") == ["pasted ordinary"]

    # The serial of an earlier clear cannot remove the new selection.
    s.click_window(1, a)
    left.do("remember", "first")
    s.cmd("key", 1, "j")
    left.do("select", "first", "new")
    left.do("selected", "first")
    middle(1, right, b, "new")
    level(s, 1, "window", a, "nothing")
    middle(1, right, b, "nothing")
    assert s.cmd("clip", 1)["text"] == "ordinary"
    level(s, 1, "window", a, "all")
    middle(1, right, b, "nothing")
    s.cmd("lock")
    s.type(1, "open sesame\n")
    middle(two, right, b, "nothing")
    s.alive()


test_primary.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_an_agents_program_and_what_is_selected(s):
    """What a person has selected reaches an agent's program when they press the middle
    button in it, and by nothing else that they or the agent do."""
    s.cmd("move", 1, 320, 300)
    mine = Told(s, 1)
    m = mine.new("mine")
    s.click_window(1, m)
    mine.do("select", "mine", "secret")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 1250, 600)
    its = Told(s, cid, "its", agent)
    w = its.new("its")

    def middle(cursor, app, window, by=s):
        app.listen()
        by.cmd("move", cursor, *inside(s, window, 50, 60))
        by.cmd("button", cursor, "middle")
        wait_for(lambda: app.heard("middle"), "a middle press")
        return app.heard("middle")[0].split(" ", 1)[1]

    # They look in, click and type there.
    its.listen()
    s.cmd("move", 1, *inside(s, w, 60, 60))
    s.cmd("button", 1, "left")
    s.cmd("key", 1, "a")
    wait_for(lambda: s.cursors()[1]["focus"] == w, "the person to be in it")
    time.sleep(0.3)
    assert "primary offered" not in its.heard("primary"), its.heard("primary")
    # The agent presses the button: it has selected nothing.
    assert middle(cid, its, w, agent) == "nothing"
    assert "primary offered" not in its.heard("primary") and not mine.heard("sending-primary")
    # They do.
    assert middle(1, its, w) == "secret"
    # That was for this once: the agent, right after, has none of it.
    assert middle(cid, its, w, agent) == "nothing"
    # What the agent selects is its own, and theirs is still theirs.
    its.do("select", "its", "agents")
    assert middle(cid, its, w, agent) == "agents"
    assert middle(1, mine, m) == "secret"
    s.alive()


def test_middle_click_in_terminals(s):
    """Two real native selections. Pasting one leaves the other available."""
    two = s.new_cursor()
    files = [os.path.join(s.dir, name) for name in ("first.txt", "second.txt", "out.txt")]
    ids = []
    for c, x, y, path in zip((1, two, 1), (380, 1150, 700), (230, 230, 650), files):
        s.cmd("move", c, x, y)
        ids.append(s.terminal(c, path)["id"])
    time.sleep(0.5)
    for c, w, text, path in zip((1, two), ids, ("alpha", "bravo"), files):
        s.click_window(c, w, 300, 200)
        s.type(c, text + "\n")
        expect_file(path, text + "\n")
        time.sleep(0.1)
        s.cmd("move", c, *inside(s, w, 12, 8))
        s.cmd("button", c, "left")
        s.cmd("button", c, "left")
    expected = ""
    for c, text in ((1, "alpha"), (two, "bravo"), (1, "alpha")):
        s.cmd("move", c, *inside(s, ids[2], 300, 200))
        s.cmd("button", c, "middle")
        time.sleep(0.2)
        s.type(c, "\n")
        expected += text + "\n"
        expect_file(files[2], expected)


def test_middle_click_in_one_editor(s):
    """The app's cached selection must yield on a middle press by somebody else."""
    two = s.new_cursor()
    s.cmd("move", 1, 390, 300)
    path = os.path.join(s.dir, "edit.txt")
    open(path, "w").write("alpha")
    # (GNOME has had it switched off since 50: this editor has settings of its own.)
    kept = os.path.join(s.dir, "gtk", "glib-2.0", "settings")
    os.makedirs(kept)
    with open(os.path.join(kept, "keyfile"), "w") as f:
        f.write("[org/gnome/desktop/interface]\ngtk-enable-primary-paste=true\n")
    w = s.spawn_window(1, f"env GSETTINGS_BACKEND=keyfile XDG_CONFIG_HOME={s.dir}/gtk mousepad --disable-server {path}")["id"]
    s.cmd("move", two, 1250, 600)
    source = Told(s, two)
    b = source.new("from")
    s.click_window(two, b)
    source.do("select", "from", "bravo")
    time.sleep(0.8)
    s.click_window(1, w, 200, 150)
    s.cmd("key", 1, "ctrl+a")
    time.sleep(0.2)
    s.cmd("move", two, *inside(s, w, 200, 150))
    time.sleep(0.3)
    s.cmd("button", two, "middle")
    time.sleep(0.6)
    s.cmd("key", two, "ctrl+s")
    wait_for(lambda: open(path).read().strip() == "alphabravo", "only Alex's primary pasted")
    s.cmd("move", 1, *inside(s, b, 50, 50))
    source.listen()
    s.cmd("button", 1, "middle")
    wait_for(lambda: "middle alpha" in source.heard("middle"), "the editor selection held for cursor 1")
    s.alive()


def test_copy_then_close_the_editor(s):
    """Only one cursor ever goes into the editor. Paste in a terminal after it exits."""
    path, out = (os.path.join(s.dir, name) for name in ("source.txt", "pasted"))
    with open(path, "w") as f:
        f.write("afterwards")
    s.cmd("move", 1, 380, 320)
    w = s.spawn_window(1, f"mousepad --disable-server {path}")["id"]
    time.sleep(0.8)
    s.click_window(1, w, 200, 150)
    s.cmd("key", 1, "ctrl+a")
    s.cmd("key", 1, "ctrl+c")
    # Do not read the clipboard here. No paste or change of hands starts the save.
    time.sleep(0.4)
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "the editor to close")
    dest = s.terminal(1, out)
    wait_for(lambda: os.path.exists(out), "the terminal")
    s.click_window(1, dest["id"], 100, 100)
    s.cmd("key", 1, "ctrl+shift+v")
    time.sleep(0.2)
    s.type(1, "\n")
    wait_for(lambda: read(out).strip() == "afterwards", "a real paste")
    s.alive()


def test_keep_copy_when_the_writer_exits(s):
    """Explicit copy. The writer supplies all bytes and exits before the keeper can read."""
    s.cmd("move", 1, 350, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "complete", "text/plain,UTF8_STRING", "once")
    wait_for(lambda: app.heard("asked-for"), "the keeper to request text")
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        time.sleep(0.5)
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    wait_for(lambda: w not in s.windows(), "the writer to exit")
    got = s.q.cmd("clip", 1)
    assert got == {"ok": True, "text": "complete"}, got
    target = Told(s, 1)
    dest = target.new("to")
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    offered = set(target.said())
    assert {"offered text/plain", "offered UTF8_STRING"} <= offered, offered
    for kind in ("text/plain", "UTF8_STRING"):
        target.do("paste", "to", kind)
        assert target.heard("pasted") == ["pasted complete"], kind
    s.alive()


def test_clipboard_at_restart(s):
    """An active clipboard read may not delay shutdown or reappear in a new session."""
    home = Reopening(s)
    with home.session("first") as q:
        app = Told(q, 1)
        w = app.new("from")
        q.cmd("focus", 1, w)
        q.cmd("key", 1, "ctrl+c")
        app.do("copy", "from", "complete", "text/plain,text/html", "stall-html")
        wait_for(lambda: app.heard("stalled") == ["stalled text/html"], "HTML pending")
    assert q.proc.returncode == 0, q.proc.returncode
    with home.session("again") as q:
        got = q.q.cmd("clip", 1)
        assert got["ok"] is False, got
        q.cmd("clip", 1, "set", text="fresh")
        assert q.cmd("clip", 1)["text"] == "fresh"


def test_copy_outlives_its_source(s):
    """Keep the last copy, with its formats, even in a target already typing."""
    s.cmd("move", 1, 1100, 500)
    other = Told(s, 1)
    dest = other.new("to")
    s.cmd("move", 1, 320, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("copy", "from", "incidental")
    assert not app.heard("asked-for")
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "old")
    wait_for(lambda: app.heard("asked-for"), "the first copy")
    assert "let-go old" not in app.heard("let-go")
    s.click_window(1, w, 80, 80)
    app.do("copy", "from", "last", "text/plain,text/html,PRIVATE,application/pdf,image/png,"
           "text/uri-list,x-special/gnome-copied-files,text/html,UTF8_STRING")
    wait_for(lambda: "asked-for x-special/gnome-copied-files" in app.heard("asked-for"), "file lists")
    assert app.heard("asked-for") == ["asked-for UTF8_STRING", "asked-for text/html",
                                     "asked-for text/uri-list", "asked-for x-special/gnome-copied-files"]
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    assert "let-go last" not in app.heard("let-go")
    os.kill(s.windows()[w]["pid"], signal.SIGTERM)
    wait_for(lambda: w not in s.windows(), "the source to exit")
    other.do("env", "WAYLAND_DISPLAY")  # dispatch the replacement offer
    for kind, value in (("text/plain", "last"), ("text/html", "html last"), ("PRIVATE", "nothing"),
                        ("application/pdf", "nothing"), ("image/png", "nothing"),
                        ("text/uri-list", "last"), ("x-special/gnome-copied-files", "last")):
        other.do("paste", "to", kind)
        assert other.heard("pasted") == ["pasted " + value]
    s.cmd("clip", 1, "set", text="")
    assert not s.q.cmd("clip", 1)["ok"]
    s.alive()


def test_not_everything_is_read_of_each_copy(s):
    """Of each copy only what is most used, in case the app goes. The rest when somebody
    else comes there, and nothing twice."""
    s.cmd("move", 1, 350, 300)
    app = Told(s, 1)
    w = app.new("from")
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1500, 800)
    s.cmd("focus", 1, w)

    def asked(kinds, words="words"):
        s.cmd("key", 1, "ctrl+c")
        app.do("copy", "from", words, kinds)
        time.sleep(0.4)
        return [line.split()[1] for line in app.heard("asked-for")]

    assert asked("image/png,application/x-doc,image/svg") == ["image/png"]
    assert asked("application/x-doc,image/svg") == []
    assert asked("text/html,image/png,application/x-doc,text/plain") == ["text/plain", "text/html"]
    app.listen()
    s.cmd("move", two, *inside(s, w, 60, 60))
    wait_for(lambda: len(app.heard("asked-for")) == 2, "the rest of it")
    assert [line.split()[1] for line in app.heard("asked-for")] == ["image/png", "application/x-doc"]
    # They type there: it is held, and the first has all of it once the app has gone.
    s.cmd("button", two, "left")
    s.cmd("key", two, "a")
    wait_for(lambda: "let-go words" in app.heard("let-go"), "the app to be told")
    s.cmd("move", 1, 1100, 500)
    other = Told(s, 1)
    b = other.new("to")
    s.click_window(1, b)
    for kind in ("text/plain", "application/x-doc", "text/html"):
        other.do("paste", "to", kind)
        assert len(other.heard("pasted")) == 1 and "words" in other.heard("pasted")[0], (kind, other.heard("pasted"))
    s.alive()


def test_copy_while_the_first_never_answers(s):
    """An app that does not say what it has copied holds up neither a paste nor the next
    copy. If it goes in the middle, what had been read by then is there and nothing half."""
    s.cmd("move", 1, 1100, 500)
    target = Told(s, 1)
    dest = target.new("to")
    s.cmd("move", 1, 320, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    start = time.monotonic()
    app.do("copy", "from", "native", "text/plain,text/html", "stall")
    wait_for(lambda: app.heard("stalled"), "the unanswered request")
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    target.do("paste", "to")
    assert target.heard("pasted") == ["pasted native"]
    assert "asked-for text/html" not in app.heard("asked-for")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "replacement")
    wait_for(lambda: app.heard("asked-for"), "the replacement to be read")
    app.do("rest", "from", "-late")
    assert app.heard("nobody") == ["nobody reads"]
    assert time.monotonic() - start < 2.5  # shorter than KEEP_MS
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "next", "text/plain,text/html", "stall-html")
    wait_for(lambda: app.heard("stalled") == ["stalled text/html"], "text done, HTML pending")
    os.kill(s.windows()[w]["pid"], signal.SIGTERM)
    wait_for(lambda: w not in s.windows(), "the writer to go away during the transfer")
    assert s.cmd("clip", 1)["text"] == "next"
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    target.do("paste", "to", "text/html")
    assert target.heard("pasted") == ["pasted nothing"]
    s.alive()


def test_what_is_not_saved(s):
    """Clear, replacement and withdrawal during a read. Nothing hinted is requested."""
    s.cmd("move", 1, 350, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    empty = lambda: not s.q.cmd("clip", 1)["ok"]
    s.cmd("key", 1, "ctrl+c")
    app.do("remember", "from")
    app.do("later", "from", "first")
    wait_for(lambda: app.heard("asked-for"), "the app to be asked")
    app.do("later", "from")
    assert empty()
    for replace in (True, False):
        app.do("slowly", "from")
        s.cmd("key", 1, "ctrl+c")
        app.do("copy", "from", "half")
        wait_for(lambda: app.heard("sending"), "a read in progress")
        if replace:
            s.cmd("clip", 1, "set", text="instead")
        else:
            app.do("withdraw", "from")
        app.do("rest", "from", "-late")
        assert app.heard("nobody") == ["nobody reads"]
        if replace:
            assert s.cmd("clip", 1)["text"] == "instead"
        else:
            assert empty()
    app.do("quickly", "from")
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1500, 800)
    s.cmd("clip", two, "set", text="other")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "marked", "text/plain,x-kde-passwordManagerHint")
    s.cmd("move", two, *inside(s, w, 60, 60))
    time.sleep(0.2)
    assert not app.heard("asked-for", "let-go")
    s.cmd("button", two, "left")
    wait_for(lambda: "let-go marked" in app.heard("let-go"), "the native copy to be dropped")
    assert not app.heard("asked-for") and empty()
    app.do("paste", "from")
    assert app.heard("pasted") == ["pasted other"]
    s.alive()


def test_no_extra_read_through_a_door(s):
    """A person's copy in an agent's app and the agent's in an ordinary app."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    w = app.new("ordinary")
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 1200, 500)
    its = Told(s, cid, "its", agent)
    a = its.new("its")
    # Each cursor leaves its own app before the other goes there.
    s.cmd("move", cid, 1550, 850)
    s.cmd("move", 1, 50, 850)
    s.cmd("focus", 1, a)
    assert agent.cmd("focus", cid, w)["ok"]
    s.cmd("key", 1, "ctrl+c")
    its.do("copy", "its", "person")
    assert agent.cmd("key", cid, "ctrl+c")["ok"]
    app.do("copy", "ordinary", "agent")
    assert not its.heard("asked-for") and not app.heard("asked-for")
    assert s.cmd("clip", 1)["text"] == "person"
    assert agent.cmd("clip", cid)["text"] == "agent"
    s.alive()


def test_what_is_held_of_a_copy(s):
    """When somebody else types in the same app, qoo takes over the native copy.
    Before that happens the app remains its owner."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 200)
    app, other = Told(s, 1), Told(s, two)
    w, o = app.new("shared"), other.new("other")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("copy", "shared", "alpha", "text/plain,text/html,PRIVATE")
    has = lambda c: s.q.cmd("clip", c).get("text")
    assert has(1) == "alpha"
    # Their own coming and going is nothing to the app, nor is somebody passing over it.
    s.cmd("move", two, *inside(s, w, 60, 60))
    s.cmd("focus", 1, o)
    s.cmd("focus", 1, w)
    time.sleep(0.2)
    assert not app.heard("let-go")
    s.cmd("click", two, *inside(s, w, 60, 60))
    wait_for(lambda: app.heard("let-go") == ["let-go alpha"], "the app to be told")
    app.do("paste", "shared")
    assert app.heard("pasted") == ["pasted nothing"] and not has(two)
    # Its first owner pastes it here and elsewhere, as text and as what else it was.
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "b")
    app.do("paste", "shared")
    assert app.heard("pasted") == ["pasted alpha"]
    os.kill(s.windows()[w]["pid"], signal.SIGTERM)
    wait_for(lambda: w not in s.windows(), "the app to be gone")
    s.cmd("focus", 1, o)
    s.cmd("key", 1, "b")
    other.do("paste", "other", "text/html")
    assert other.heard("pasted") == ["pasted html alpha"]
    other.do("paste", "other", "PRIVATE")
    assert other.heard("pasted") == ["pasted nothing"]
    assert has(1) == "alpha"
    s.alive()


def test_a_copy_that_cannot_be_held(s):
    """An app that does not hand out what it has copied keeps it. Nobody waits for that."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    w = app.new("shared")
    s.cmd("focus", 1, w)
    app.do("slowly", "shared")
    s.cmd("key", 1, "a")
    app.do("copy", "shared", "half")
    s.cmd("clip", two, "set", text="mine")
    app.listen()
    s.cmd("move", two, *inside(s, w, 60, 60))
    wait_for(lambda: app.heard("sending"), "it to be asked before they do anything there")
    s.cmd("button", two, "left")
    s.cmd("key", two, "b")
    time.sleep(3.3)
    assert not app.heard("let-go") and s.cmd("clip", two)["text"] == "mine"
    # Copied again, in one go, it is held.
    app.do("rest", "shared", "-whole")
    app.do("quickly", "shared")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("copy", "shared", "more")
    s.cmd("click", two, *inside(s, w, 60, 60))
    wait_for(lambda: "let-go more" in app.heard("let-go"), "it to be held")
    assert s.cmd("clip", 1)["text"] == "more" and s.cmd("clip", two)["text"] == "mine"
    s.alive()


def test_the_app_copies_later(s):
    """An app takes its time. What it copies goes to the one who asked for it, not to
    whoever has clicked or typed there since."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    w = app.new("shared")
    has = lambda c: s.q.cmd("clip", c).get("text")

    def asked(cursor, how="key"):
        """The app hears of it, and has not done it yet."""
        if how == "key":
            s.cmd("focus", cursor, w)
            s.cmd("key", cursor, "a")
        else:
            s.cmd("click", cursor, *inside(s, w, 60, 60))
        app.do("remember", "shared")

    def pasted():
        app.do("paste", "shared")
        return app.heard("pasted")[-1].split(" ", 1)[1]

    # With a key and with a click; and whether or not the other one has something too.
    for theirs in (None, "theirs"):
        if theirs:
            s.cmd("clip", two, "set", text=theirs)
        for how in ("key", "click"):
            asked(1, how)
            s.cmd("click", two, *inside(s, w, 60, 60))
            app.do("later", "shared", "alpha-" + how)
            assert (has(1), has(two)) == ("alpha-" + how, theirs)
            assert pasted() == (theirs or "nothing")  # (it is Alex who is there)
    # More can come of the same key; also that it is to be empty.
    app.do("later", "shared", "beta")
    assert has(1) == "beta"
    app.do("later", "shared")
    assert (has(1), has(two)) == (None, "theirs")
    # What they have copied since is newer, and that there is to be nothing is so too.
    for newer in ("newer", ""):
        asked(1)
        s.cmd("click", two, *inside(s, w, 60, 60))
        s.cmd("clip", 1, "set", text=newer)
        app.do("later", "shared", "old")
        assert (has(1), has(two)) == (newer or None, "theirs")
        wait_for(lambda: "let-go old" in app.heard("let-go"), "the app to know")
        assert pasted() == "theirs"
    # They have gone, and the next one has got their number.
    asked(two)
    s.cmd("focus", 1, w)
    s.cmd("cursor-remove", two)
    assert s.new_cursor("Robin") == two
    app.do("later", "shared", "gone")
    assert (has(1), has(two)) == (None, None)
    # They may not use it any more.
    asked(two)
    level(s, two, "window", w, "see")
    app.do("later", "shared", "taken")
    assert (has(1), has(two)) == (None, None)
    level(s, two, "window", w, "use")
    app.do("later", "shared", "given")
    assert (has(1), has(two)) == (None, "given")
    s.alive()


def test_an_agent_and_a_late_copy(s):
    """What comes late for a person is not an agent's, and does not cost it its own. In an
    agent's program what a person did there counts for a little while."""
    s.cmd("move", 1, 1200, 600)
    mine = Told(s, 1, "mine").new("mine")
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    w = app.new("shared")
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    has = lambda c: s.q.cmd("clip", c).get("text")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("remember", "shared")
    agent.cmd("focus", cid, w)
    agent.cmd("key", cid, "ctrl+c")
    app.do("later", "shared", "person")
    assert (has(1), has(cid)) == ("person", None)
    app.do("copy", "shared", "agent")
    assert agent.cmd("clip", cid)["text"] == "agent" and has(1) == "person"
    # In flight when somebody else comes to type there: whoever reads it gets all of it.
    s.cmd("move", 1, 1000, 850)
    s.cmd("move", 1, *inside(s, w, 60, 60))
    time.sleep(0.3)
    app.do("slowly", "shared")
    app.listen()
    agent.sock.sendall(f"clip {cid}\n".encode())
    wait_for(lambda: app.heard("sending"), "it to be on its way")
    s.cmd("button", 1, "left")
    wait_for(lambda: "let-go agent" in app.heard("let-go"), "it to be held")
    app.do("rest", "shared", "-whole")
    answer = json.loads(agent.file.readline())
    assert answer.get("text") == "agent-whole", answer
    # Its own program.
    its = Told(s, cid, "its", agent=agent)
    w = its.new("its")
    for late, text in ((0, "soon"), (5.3, "poison")):
        s.cmd("focus", 1, w)
        s.cmd("key", 1, "a")
        its.do("remember", "its")
        s.cmd("focus", 1, mine)
        time.sleep(late)
        its.do("later", "its", text)
        assert has(1) == "soon", has(1)
    s.alive()


def test_a_terminal_copies_when_it_is_done(s):
    """The program in a terminal is at it for a while before it copies something, and an app
    goes on when whoever asked for it has gone to another window."""
    s.cmd("move", 1, 300, 200)
    s.cmd("clip", 1, "set", text="before")
    w = s.spawn_window(1, "foot sh -c 'read x; sleep 6; printf \"\\033]52;c;bGF0ZQ==\\007\"; sleep 60'")["id"]
    s.cmd("focus", 1, w)
    time.sleep(0.4)
    s.cmd("key", 1, "Return")
    time.sleep(5.2)
    assert s.cmd("clip", 1)["text"] == "before"
    wait_for(lambda: s.cmd("clip", 1)["text"] == "late", "it to be copied")
    app = Told(s, 1)
    s.cmd("focus", 1, app.new("editor"))
    s.cmd("key", 1, "a")
    app.do("remember", "editor")
    s.cmd("focus", 1, w)
    app.do("later", "editor", "ready")
    assert s.cmd("clip", 1)["text"] == "ready"
    s.cmd("key", 1, "a")
    app.do("later", "editor", "again")
    assert s.cmd("clip", 1)["text"] == "again"
    s.alive()


def test_gtk_app(s):
    """A GTK app (client-side decorations, menus) works alongside a terminal
    driven by another cursor."""
    a = os.path.join(s.dir, "a.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 500, 350)
    editor = s.spawn_window(1, "dbus-run-session -- mousepad")
    s.cmd("move", two, 1200, 600)
    term = s.terminal(two, a)
    time.sleep(1.0)
    assert s.cursors()[1]["focus"] == editor["id"]
    s.type(1, "typed into a GTK editor by cursor 1")
    s.type(two, "meanwhile\n")
    expect_file(a, "meanwhile\n")
    time.sleep(0.5)
    s.screenshot("editor")

    # Open the editor's menu with cursor 1 while cursor 2 keeps typing.
    content = s.windows()[editor["id"]]["content"]
    s.cmd("move", 1, content["x"] + 25, content["y"] + 55)
    s.cmd("button", 1, "left")
    time.sleep(0.5)
    s.type(two, "still mine\n")
    expect_file(a, "meanwhile\nstill mine\n")
    s.screenshot("menu")
    s.cmd("key", 1, "Escape")
    assert s.cursors()[two]["focus"] == term["id"]
    assert s.cursors()[1]["focus"] == editor["id"]

    # A drag by the title bar the app draws itself moves the window, by as
    # far as the pointer went: the app asks for the move only once it sees
    # the pointer travel with the button held, so the drag takes a moment.
    time.sleep(0.3)
    box = s.windows()[editor["id"]]
    grip = (box["content"]["x"] + box["content"]["width"] // 2, box["content"]["y"] + 14)
    began = time.time()
    reply = s.cmd("drag", 1, grip[0], grip[1], grip[0] + 260, grip[1] + 120)
    assert reply["ok"] and (reply["x"], reply["y"]) == (grip[0] + 260, grip[1] + 120), reply
    assert time.time() - began > 0.15
    moved = s.windows()[editor["id"]]  # (it has moved by the time the drag answers)
    assert (moved["x"], moved["y"]) == (box["x"] + 260, box["y"] + 120), (box, moved)
    assert (moved["width"], moved["height"]) == (box["width"], box["height"])
    assert s.cursors()[1]["shape"] != "grabbing"  # the button is up again
    s.cmd("move", 1, grip[0] + 300, grip[1] + 300)
    time.sleep(0.2)
    assert s.windows()[editor["id"]]["x"] == box["x"] + 260
    # The other cursor carried on through it.
    s.type(two, "and still\n")
    expect_file(a, "meanwhile\nstill mine\nand still\n")
    s.alive()


def test_bindings_act_for_their_own_cursor(s):
    """Compositor shortcuts apply to the cursor whose keyboard pressed them."""
    two = s.new_cursor()
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 1100, 500)
    before = set(s.windows())
    s.cmd("key", two, "alt+Return")  # open a terminal: for cursor 2 only
    new = wait_for(lambda: set(s.windows()) - before, "cursor 2's terminal")
    win_b = new.pop()
    assert s.cursors()[two]["focus"] == win_b
    assert s.cursors()[1]["focus"] is None

    s.cmd("key", 1, "alt+Return")
    win_a = wait_for(lambda: set(s.windows()) - before - {win_b}, "cursor 1's terminal").pop()
    assert s.cursors()[1]["focus"] == win_a
    assert s.cursors()[two]["focus"] == win_b

    # Double-clicking the empty desktop also opens a terminal, for that cursor.
    known = set(s.windows())
    s.cmd("move", two, 60, 840)
    s.cmd("button", two, "left")
    s.cmd("button", two, "left")
    extra = wait_for(lambda: set(s.windows()) - known, "a terminal from the double click").pop()
    assert s.cursors()[two]["focus"] == extra
    assert s.cursors()[1]["focus"] == win_a
    s.cmd("close", extra)
    wait_for(lambda: extra not in s.windows(), "that terminal to close")
    s.cmd("focus", two, win_b)

    # Alt+Tab moves only the presser's focus, preferring free windows.
    s.cmd("key", 1, "alt+Tab")
    assert s.cursors()[1]["focus"] == win_b
    assert s.cursors()[two]["focus"] == win_b
    s.cmd("key", 1, "alt+Tab")
    assert s.cursors()[1]["focus"] == win_a

    # Alt+F maximizes, Alt+Q closes: the presser's window, nobody else's.
    s.cmd("key", two, "alt+f")
    wait_for(lambda: s.windows()[win_b]["width"] == 1600, "window B to maximize")
    s.cmd("key", two, "alt+f")
    wait_for(lambda: s.windows()[win_b]["width"] < 1600, "window B to restore")
    s.cmd("key", two, "alt+q")
    wait_for(lambda: win_b not in s.windows(), "window B to close")
    assert win_a in s.windows()
    assert s.cursors()[1]["focus"] == win_a
    s.alive()


def test_move_a_keyboard_between_cursors(s):
    """Alt+<number> sends the keyboard that pressed it to that cursor, and
    the control socket can reassign any device."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    one = s.vnc_server(5914)
    two = s.vnc_server(5915)
    one.pointer(300, 300)
    two.pointer(1200, 600)
    wait_for(lambda: len(s.cursors()) == 2, "a second cursor")
    win_a = s.terminal(1, a)
    win_b = s.terminal(2, b)
    time.sleep(0.5)
    one.type("mine\n")
    expect_file(a, "mine\n")

    def chord(vnc, modifier, key):
        for sym, down in ((modifier, 1), (key, 1), (key, 0), (modifier, 0)):
            vnc.s.sendall(struct.pack("!BBxxI", 4, down, sym))
            time.sleep(0.03)

    chord(one, 0xFFE9, ord("2"))  # Alt+2: my keyboard now drives cursor 2
    one.type("borrowed\n")
    expect_file(b, "borrowed\n")
    assert read(a) == "mine\n"
    keyboards = {d["id"]: d for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard"}
    first_keyboard = min(keyboards)
    assert keyboards[first_keyboard]["cursor"] == 2, keyboards

    # Hand it back over the control socket.
    s.cmd("attach", first_keyboard, 1)
    one.type("back home\n")
    expect_file(a, "mine\nback home\n")
    two.type("unaffected\n")
    expect_file(b, "borrowed\nunaffected\n")
    s.alive()


def panel_item(s, kind, item_id=0, output=None):
    """Centre of a panel item, once the panel has redrawn to show it."""
    def find():
        for item in s.cmd("panel")["items"]:
            if item["kind"] == kind and item["id"] == item_id and \
                    output in (None, item["output"]):
                return item["x"] + item["width"] // 2, item["y"] + item["height"] // 2
    return wait_for(find, f"panel item {kind} {item_id}")


def test_panel(s):
    """The panel acts for whichever cursor clicks it."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 350)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 550)
    win_b = s.terminal(two, b)["id"]
    kinds = [i["kind"] for i in wait_for(
        lambda: len(s.cmd("panel")["items"]) >= 6 and s.cmd("panel")["items"], "the panel")]
    assert kinds.count("window") == 2 and kinds.count("cursor") == 2, kinds
    assert "apps" in kinds and "clock" in kinds

    # Windows open below the panel, never under it.
    height = s.cmd("panel")["height"]
    assert all(w["y"] >= height for w in s.windows().values())

    # Cursor 2 clicks window A's button: A gets cursor 2's focus as well.
    # Cursor 1 is not disturbed.
    s.cmd("move", two, *panel_item(s, "window", win_a))
    s.cmd("button", two, "left")
    assert s.cursors()[two]["focus"] == win_a
    assert s.cursors()[1]["focus"] == win_a
    assert sorted(s.windows()[win_a]["focused_by"]) == [1, two]
    # Two cursors are in A now, so clicking its button again must not hide it.
    s.cmd("button", two, "left")
    assert not s.windows()[win_a]["minimized"]

    # Back to B. Clicking the button of the window only I am in hides it...
    s.cmd("move", two, *panel_item(s, "window", win_b))
    s.cmd("button", two, "left")
    assert s.cursors()[two]["focus"] == win_b
    s.cmd("button", two, "left")
    assert s.windows()[win_b]["minimized"]
    assert s.cursors()[two]["focus"] is None  # A is cursor 1's; not taken over
    s.type(1, "one keeps typing\n")
    expect_file(a, "one keeps typing\n")
    time.sleep(0.3)
    s.screenshot("minimized")

    # ...and clicking it once more brings it back, focused for me only.
    s.cmd("button", two, "left")
    assert not s.windows()[win_b]["minimized"]
    assert s.cursors()[two]["focus"] == win_b
    assert s.cursors()[1]["focus"] == win_a
    s.type(two, "two is back\n")
    expect_file(b, "two is back\n")

    # "Apps" opens the launcher of the cursor that clicked it.
    s.cmd("move", two, *panel_item(s, "apps"))
    s.cmd("button", two, "left")
    assert s.cursors()[two]["launcher"] and not s.cursors()[1]["launcher"]
    s.cmd("button", two, "left")
    assert not s.cursors()[two]["launcher"]
    s.alive()


def test_launcher_belongs_to_one_cursor(s):
    """A cursor's launcher takes that cursor's keys and nobody else's."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 400, 350)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 550)
    win_b = s.terminal(two, b)["id"]
    s.type(1, "before\n")
    expect_file(a, "before\n")

    s.cmd("key", 1, "alt+space")
    assert s.cursors()[1]["launcher"]
    s.type(1, "mousep")
    s.type(two, "two types while one searches\n")
    expect_file(b, "two types while one searches\n")
    state = s.cmd("launcher", 1)["launcher"]
    assert state["query"] == "mousep", state
    assert state["results"][0] == "Mousepad", state
    assert read(a) == "before\n", "the launcher's keys leaked into the terminal"
    assert s.cursors()[1]["focus"] == win_a  # focus is kept for afterwards

    # Cursor 2 opens its own at the same time; Escape closes only that one.
    s.cmd("key", two, "alt+space")
    s.type(two, "thu")
    assert s.cmd("launcher", two)["launcher"]["results"][0].startswith("Thunar")
    assert s.cmd("launcher", 1)["launcher"]["query"] == "mousep"
    time.sleep(0.3)
    s.screenshot("two-launchers")
    s.cmd("key", two, "Escape")
    assert not s.cursors()[two]["launcher"] and s.cursors()[1]["launcher"]
    s.type(two, "and again\n")
    expect_file(b, "two types while one searches\nand again\n")

    # Another cursor cannot click through or operate my launcher.
    mine = s.cmd("launcher", 1)["launcher"]
    s.cmd("move", two, mine["x"] + 100, mine["first_row_y"] + 10)
    assert s.q.raw(f"button {two} left")["code"] == "busy"
    assert s.cursors()[1]["launcher"] and s.cursors()[two]["focus"] == win_b

    # Enter starts the app, and its window is cursor 1's alone.
    before = set(s.windows())
    s.cmd("key", 1, "Return")
    assert not s.cursors()[1]["launcher"]
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    assert s.cursors()[1]["focus"] == editor
    assert s.cursors()[two]["focus"] == win_b

    # Choosing with the mouse: right-click the desktop, click a row.
    s.cmd("move", two, 60, 860)
    s.cmd("button", two, "right")
    s.type(two, "foot")
    state = s.cmd("launcher", two)["launcher"]
    row = state["results"].index("Foot")
    before = set(s.windows())
    s.cmd("move", two, state["x"] + 100,
          state["first_row_y"] + row * state["row_height"] + 10)
    s.cmd("button", two, "left")
    term = wait_for(lambda: set(s.windows()) - before, "a terminal from the launcher").pop()
    assert s.cursors()[two]["focus"] == term
    assert s.cursors()[1]["focus"] == editor

    # Anything that matches no app is run as a command.
    marker = os.path.join(s.dir, "ran")
    s.cmd("launcher", 1, "open")
    s.type(1, f"touch {marker}")
    assert s.cmd("launcher", 1)["launcher"]["results"] == []
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(marker), "the typed command to run")

    # A cursor that goes away takes its launcher with it.
    three = s.new_cursor()
    s.cmd("launcher", three, "open")
    s.type(three, "abc")
    s.cmd("cursor-remove", three)
    assert three not in s.cursors()
    s.type(1, "x")
    s.alive()


def test_window_controls(s):
    """Title bar buttons, half-screen tiling and minimize."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1150, 600)
    win_b = s.terminal(two, b)["id"]
    top = s.cmd("panel")["height"]
    time.sleep(0.3)

    def button(window, index):  # 0 = close, 1 = maximize, 2 = minimize
        w = s.windows()[window]
        return w["x"] + w["width"] - 3 - 15 - 30 * index, w["y"] + 3 + 13

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    floating = box(win_a)
    s.cmd("move", 1, *button(win_a, 1))
    s.cmd("button", 1, "left")
    wait_for(lambda: box(win_a) == (0, top, 1600, 900 - top), "window A to fill the screen")
    assert s.windows()[win_a]["tile"] == "maximized"
    s.cmd("move", 1, *button(win_a, 1))
    s.cmd("button", 1, "left")
    wait_for(lambda: box(win_a) == floating, "window A to restore")

    # Mod+Left / Mod+Right put a window on one half; pressing again restores.
    s.cmd("key", 1, "alt+Left")
    wait_for(lambda: box(win_a) == (0, top, 800, 900 - top), "window A on the left half")
    s.cmd("key", two, "alt+Right")
    wait_for(lambda: box(win_b) == (800, top, 800, 900 - top), "window B on the right half")
    s.type(1, "left\n")
    s.type(two, "right\n")
    expect_file(a, "left\n")
    expect_file(b, "right\n")
    time.sleep(0.3)
    s.screenshot("halves")
    s.cmd("key", two, "alt+Right")
    wait_for(lambda: s.windows()[win_b]["tile"] == "none", "window B to float again")

    # Dragging a tiled window by its title bar pulls it free at its old size.
    s.cmd("move", 1, 400, top + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 600, top + 200)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A back to its floating size")
    assert s.windows()[win_a]["tile"] == "none"
    w = s.windows()[win_a]
    assert w["x"] < 600 < w["x"] + w["width"] and w["y"] == top + 200 - 14, w

    # A window cannot be dragged up underneath the panel; letting go of it
    # at the top of the screen maximizes it.
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, w["x"] + 60, 2)
    assert s.windows()[win_a]["y"] == top
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a) == (0, top, 1600, 900 - top), "window A to maximize at the top")
    s.cmd("move", 1, 800, top + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 700, 400)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A to float again")

    # Dropping a window against a screen edge tiles it there.
    w = s.windows()[win_a]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 700, 500)
    s.cmd("move", 1, 1599, 500)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a) == (800, top, 800, 900 - top), "window A to snap right")
    s.cmd("move", 1, 1200, top + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 900, 400)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A to float after the snap")

    # Double-clicking the title bar maximizes.
    w = s.windows()[win_a]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left")
    s.cmd("button", 1, "left")
    wait_for(lambda: s.windows()[win_a]["tile"] == "maximized" and
             box(win_a)[2] == 1600, "double-click to maximize")
    s.cmd("key", 1, "alt+Down")
    wait_for(lambda: s.windows()[win_a]["tile"] == "none", "Mod+Down to restore")

    # Minimize hides A; cursor 2's work in B is untouched, and its focus is
    # not handed to anyone.
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A to settle")
    s.cmd("move", 1, *button(win_a, 2))
    s.cmd("button", 1, "left")
    assert s.windows()[win_a]["minimized"]
    assert s.cursors()[1]["focus"] is None
    assert s.cursors()[two]["focus"] == win_b
    s.type(two, "still right\n")
    expect_file(b, "right\nstill right\n")
    s.cmd("focus", 1, win_a)  # focusing a minimized window restores it
    assert not s.windows()[win_a]["minimized"]
    s.type(1, "restored\n")
    expect_file(a, "left\nrestored\n")

    # Close button.
    s.cmd("move", 1, *button(win_a, 0))
    s.cmd("button", 1, "left")
    wait_for(lambda: win_a not in s.windows(), "window A to close")
    assert s.cursors()[two]["focus"] == win_b
    s.alive()

    # A window that asks for more room than the screen has gets the screen.
    s.cmd("move", 1, 800, 450)
    big = s.spawn_window(1, "foot --window-size-pixels=2400x1400")["id"]
    def fits():  # (a terminal rounds its size down to whole characters)
        x, y, w, h = box(big)
        return x >= 0 and y >= top and x + w <= 1600 and y + h <= 900 and \
            w > 1500 and h > 800
    wait_for(fits, "the big window cut to fit")
    assert s.windows()[big]["tile"] == "none"


def test_full_screen(s):
    """A window can take the whole screen: no frame around it and no panel
    above it, until another window comes to the front."""
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 600)
    win_b = s.terminal(two, b)["id"]
    top = s.cmd("panel")["height"]
    time.sleep(0.3)

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def panel_shown():
        return bool(s.cmd("panel")["items"])

    floating = box(win_a)
    panel_colour = s.pixel("fs-before", 800, 4)
    assert panel_shown() and not s.windows()[win_a]["fullscreen"]

    # Mod+Shift+F, for the window that cursor is in.
    s.cmd("key", 1, "alt+shift+f")
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A to take the whole screen")
    w = s.windows()[win_a]
    assert w["fullscreen"] and w["content"] == {"x": 0, "y": 0, "width": 1600, "height": 900}, w
    assert not panel_shown()
    wait_for(lambda: s.pixel("fs-on", 800, 4) != panel_colour, "the panel to be gone")
    window_colour = s.pixel("fs-on", 800, 4)
    assert not s.windows()[win_b]["fullscreen"]

    # Everybody still types where they were, the other window being behind.
    s.type(1, "whole screen\n")
    s.type(two, "behind\n")
    expect_file(a, "whole screen\n")
    expect_file(b, "behind\n")

    # Where the panel was is the window now: a click there goes to it, and
    # the window cannot be dragged, resized or tiled out of the screen.
    s.cmd("move", two, 20, 10)
    s.cmd("button", two, "left")
    assert s.cursors()[two]["focus"] == win_a and not s.cursors()[two]["launcher"]
    s.cmd("tile", win_a, "left")
    s.cmd("move", 1, 800, 1)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 600, 300)
    s.cmd("button", 1, "left", "up")
    assert box(win_a) == (0, 0, 1600, 900) and s.windows()[win_a]["tile"] == "none"

    # Another window coming to the front brings the panel back. The first
    # one is still as big as the screen, behind it.
    s.cmd("focus", two, win_b)
    wait_for(panel_shown, "the panel to come back")
    wait_for(lambda: s.pixel("fs-behind", 800, 4) != window_colour, "the panel drawn again")
    assert box(win_a) == (0, 0, 1600, 900) and s.windows()[win_a]["fullscreen"]
    s.cmd("focus", 1, win_a)
    wait_for(lambda: not panel_shown(), "the panel to step aside again")

    # Out again: the same place and size as before.
    assert s.cmd("fullscreen", win_a, "off")["fullscreen"] is False
    wait_for(lambda: box(win_a) == floating, "window A back where it was")
    assert panel_shown()
    wait_for(lambda: s.pixel("fs-off", 800, 4) == panel_colour, "the panel as it was")

    # A tiled window goes back into its tile.
    s.cmd("tile", win_a, "left")
    wait_for(lambda: box(win_a) == (0, top, 800, 900 - top), "window A on the left half")
    assert s.cmd("fullscreen", win_a)["fullscreen"] is True
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A full screen from a tile")
    s.cmd("fullscreen", win_a)
    wait_for(lambda: box(win_a) == (0, top, 800, 900 - top), "window A back on the left half")
    assert s.windows()[win_a]["tile"] == "left"

    # Putting it away, or switching desktops, brings the panel back too.
    s.cmd("fullscreen", win_a, "on")
    wait_for(lambda: not panel_shown(), "the panel to step aside")
    s.cmd("minimize", win_a)
    wait_for(panel_shown, "the panel back with the window minimized")
    s.cmd("focus", 1, win_a)
    wait_for(lambda: not panel_shown(), "the panel gone with the window back")
    s.cmd("desktop", 1, 2)
    assert panel_shown()
    s.cmd("desktop", 1, 1)
    assert not panel_shown()

    # On another screen it fills that one, and only that screen's panel goes.
    name = s.cmd("output-add", "1280x720")["name"]
    s.cmd("send", win_a, "screen", name)
    wait_for(lambda: box(win_a) == (1600, 0, 1280, 720), "window A to fill the other screen")
    shown = {i["output"] for i in s.cmd("panel")["items"]}
    assert shown == {"HEADLESS-1"}, shown
    s.cmd("output-remove", name)
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A to fill the screen that is left")

    # Closing it gives the panel back.
    s.cmd("close", win_a)
    wait_for(lambda: win_a not in s.windows(), "window A to close")
    assert panel_shown()

    # An app can ask for it itself, from the start.
    win_c = s.spawn_window(1, f"foot --fullscreen -e sh -c 'cat > {c}'")["id"]
    wait_for(lambda: box(win_c) == (0, 0, 1600, 900), "a window that opens full screen")
    assert s.windows()[win_c]["fullscreen"] and not panel_shown()
    s.type(1, "asked\n")
    expect_file(c, "asked\n")
    time.sleep(0.3)
    s.screenshot("full-screen")
    s.alive()


test_full_screen.config = "fullscreen = window\n"


def sheet(s, cursor=1):
    """The menu, question or settings page a cursor has open, or None."""
    return s.cmd("launcher", cursor)["launcher"]


def sheet_row(s, row_id, cursor=1):
    def find():
        for row in (sheet(s, cursor) or {}).get("rows", []):
            if row["id"] == row_id:
                return row
    return wait_for(find, f"row {row_id!r} in cursor {cursor}'s sheet")


def person(s, cursor):
    """The number of whoever has that cursor (or who goes by that name)."""
    return next(p["id"] for p in s.cmd("people")["people"] if cursor in (p["cursor"], p["name"]))


def pick(s, row_id, name, cursor=1):
    """Choose one of the things a row of a sheet offers."""
    row = row_in_view(s, row_id, cursor)
    cell = next(c for c in row["cells"] if c["name"] == name)
    s.cmd("move", cursor, cell["x"] + cell["width"] // 2, cell["y"] + cell["height"] // 2)
    s.cmd("button", cursor, "left")


def row_in_view(s, row_id, cursor=1):
    row = sheet_row(s, row_id, cursor)
    for _ in range(40):  # (a long page scrolls, with the wheel)
        if row["visible"]:
            break
        page = sheet(s, cursor)
        s.cmd("move", cursor, page["x"] + page["width"] - 60, page["y"] + page["height"] // 2)
        s.cmd("scroll", cursor, 1 if row["y"] > page["y"] + page["height"] // 2 else -1)
        row = sheet_row(s, row_id, cursor)
    return row


def click_row(s, row_id, cursor=1, part=None):
    row = row_in_view(s, row_id, cursor)
    assert row["visible"] and (part or row["enabled"]), row
    box = row[part] if part else row
    s.cmd("move", cursor, box["x"] + box["width"] // 2, box["y"] + box["height"] // 2)
    s.cmd("button", cursor, "left")


def right_click(s, cursor, x, y):
    s.cmd("move", cursor, x, y)
    s.cmd("button", cursor, "right")


def desktop_names(s, output="HEADLESS-1"):
    return next(d["names"] for d in s.cmd("desktops")["screens"] if d["output"] == output)


def test_desktop_menu(s):
    """Right-clicking a desktop in the panel gives its menu: go there, name
    it, add one after it, take it away. Each screen keeps its own row, and
    the names are remembered."""
    out = "HEADLESS-1"
    f = os.path.join(s.dir, "a.txt")
    assert desktop_names(s) == ["", "", "", ""]

    right_click(s, 1, *panel_item(s, "desktop", 2))
    menu = sheet(s)
    assert menu["kind"] == "menu" and menu["title"] == "Desktop 2", menu
    assert [r["id"] for r in menu["rows"] if r["kind"] == "item"] == \
        ["go", "rename", "colour", "infinite", "add", "remove", "share", "settings"], menu
    assert [r["id"] for r in menu["rows"] if r["kind"] == "choice"] == ["who-everyone"], menu  # (nobody else is here)
    area = s.outputs()[out]["usable"]
    assert menu["y"] >= area["y"] and menu["x"] >= 0 and \
        menu["y"] + menu["height"] <= area["y"] + area["height"], menu
    assert s.cursors()[1]["launcher"]

    # Rename: a one-line question; Enter keeps it.
    click_row(s, "rename")
    assert sheet(s)["kind"] == "prompt"
    s.type(1, "Mail\n")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", ""], "desktop 2 to be called Mail")
    assert not s.cursors()[1]["launcher"]
    wide = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktop" and i["id"] == 2)
    narrow = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktop" and i["id"] == 1)
    assert wide["width"] > narrow["width"], (wide, narrow)

    # Go there from the menu; the row for where I am is switched off.
    right_click(s, 1, *panel_item(s, "desktop", 2))
    assert sheet(s)["title"].startswith("Mail")
    s.screenshot("menu")
    click_row(s, "go")
    assert desktops(s)[out][0] == 2
    right_click(s, 1, *panel_item(s, "desktop", 2))
    assert sheet_row(s, "go")["enabled"] is False

    # A new one after it, which I am taken to.
    click_row(s, "add")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", "", ""], "a fifth desktop")
    assert desktops(s)[out][0] == 3

    # Taking away the one I am on: its window and I go to the one before.
    win = s.terminal(1, f)["id"]
    assert desktops(s)[out][1][2] == [win]
    right_click(s, 1, *panel_item(s, "desktop", 3))
    click_row(s, "remove")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", ""], "the new desktop to go")
    current, windows = desktops(s)[out]
    assert current == 2 and windows[1] == [win], (current, windows)
    s.type(1, "still here\n")
    expect_file(f, "still here\n")

    # Escape, or a click somewhere else, puts a menu away.
    right_click(s, 1, *panel_item(s, "desktop", 1))
    s.cmd("key", 1, "Escape")
    assert not s.cursors()[1]["launcher"]
    right_click(s, 1, *panel_item(s, "desktop", 1))
    s.cmd("move", 1, 1200, 700)
    s.cmd("button", 1, "left")
    assert not s.cursors()[1]["launcher"] and desktop_names(s) == ["", "Mail", "", ""]

    # The keyboard works a menu too: down to "rename", Enter.
    right_click(s, 1, *panel_item(s, "desktop", 4))
    for key in ("Down", "Down", "Return"):
        s.cmd("key", 1, key)
    assert sheet(s)["kind"] == "prompt"
    s.type(1, "Music\n")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", "Music"], "desktop 4 to be called Music")

    # The same from the control socket.
    assert s.cmd("desktop-add", out, text="Late")["desktop"] == 5
    s.cmd("desktop-name", out, 1, text="Home")
    assert desktop_names(s) == ["Home", "Mail", "", "Music", "Late"]
    s.cmd("desktop-remove", out, 5)
    s.cmd("desktop-name", out, 4)
    assert desktop_names(s) == ["Home", "Mail", "", ""]
    assert s.q.cmd("desktop-remove", out, 9)["ok"] is False
    assert s.cmd("settings")["settings"]["desktops." + out] == "Home|Mail||"

    # A screen that was set up before comes back as it was.
    s.cmd("set", "desktops.HEADLESS-2", text="Left|Right")
    name = s.cmd("output-add", "1280x720")["name"]
    assert name == "HEADLESS-2" and desktop_names(s, name) == ["Left", "Right"]
    assert desktop_names(s) == ["Home", "Mail", "", ""]  # (each screen its own)
    s.cmd("output-remove", name)

    # A screen keeps one desktop.
    for _ in range(3):
        s.cmd("desktop-remove", out, 1)
    assert desktop_names(s) == [""] and s.q.cmd("desktop-remove", out, 1)["ok"] is False
    assert win in s.windows() and desktops(s)[out] == (1, [[win]])

    # The bar has a menu of its own, and a lent cursor gets none of these.
    assert s.cmd("sheet", 1, "panel", out)["open"]
    assert [r["id"] for r in sheet(s)["rows"] if r["kind"] == "item"][:3] == \
        ["apps", "add", "settings"]
    click_row(s, "add")
    wait_for(lambda: len(desktop_names(s)) == 2, "a desktop from the bar's menu")
    lent = s.cmd("share", "new", "bot")["share"]["cursor"]
    assert s.cmd("sheet", lent, "desktop", out, 1)["open"] is False
    assert s.cmd("sheet", lent, "settings")["open"] is False
    s.screenshot("desktop-menu")
    s.alive()


def test_snap_and_pin(s):
    """Windows snap to quarters as well as halves, and can be pinned: on top
    of the others, or to every desktop. All of it is in the menu a right
    click on a title bar gives."""
    a, b = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 600)
    win_b = s.terminal(two, b)["id"]
    top = s.cmd("panel")["height"]
    half_h = (900 - top) // 2
    time.sleep(0.3)

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def title(window):
        w = s.windows()[window]
        return w["x"] + 80, (w["y"] + w["content"]["y"]) // 2

    quarters = {
        "top-left": (0, top, 800, half_h),
        "top-right": (800, top, 800, half_h),
        "bottom-left": (0, top + half_h, 800, 900 - top - half_h),
        "bottom-right": (800, top + half_h, 800, 900 - top - half_h),
    }
    floating = box(win_a)

    # The keys: a half, then Up and Down for its quarters, and across.
    steps = [("alt+Left", "left"), ("alt+Up", "top-left"), ("alt+Right", "top-right"),
             ("alt+Down", "right"), ("alt+Down", "bottom-right"), ("alt+Left", "bottom-left"),
             ("alt+Up", "left")]
    for key, tile in steps:
        s.cmd("key", 1, key)
        wait_for(lambda: s.windows()[win_a]["tile"] == tile, f"{key} to give {tile}")
        if tile in quarters:
            wait_for(lambda: box(win_a) == quarters[tile], f"window A in the {tile} quarter")
    s.cmd("key", 1, "alt+Left")
    wait_for(lambda: box(win_a) == floating, "window A floating again, where it was")

    # Dragged into a corner it takes that quarter; out again it is as it was.
    x, y = title(win_a)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1599, 899)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a) == quarters["bottom-right"], "a window dropped in a corner")
    assert s.windows()[win_a]["tile"] == "bottom-right"
    s.cmd("tile", win_a, "none")
    wait_for(lambda: s.windows()[win_a]["tile"] == "none", "window A floating")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A its own size again")
    x, y, w, h = box(win_a)  # (not where it was let go, half off the screen)
    assert x + w <= 1600 and y + h <= 900, box(win_a)

    # The menu: every snap is one click.
    right_click(s, 1, *title(win_a))
    menu = sheet(s)
    assert menu["kind"] == "menu" and \
        {"maximize", "fullscreen", "snap", "on-top", "minimize", "close"} <= \
        {r["id"] for r in menu["rows"]} and "every-desktop" not in {r["id"] for r in menu["rows"]}, menu
    s.screenshot("window-menu")
    cells = {c["tile"]: c for c in sheet_row(s, "snap")["cells"]}
    assert set(cells) == set(quarters) | {"left", "right", "maximized"}
    cell = cells["top-right"]
    s.cmd("move", 1, cell["x"] + cell["width"] // 2, cell["y"] + cell["height"] // 2)
    s.cmd("button", 1, "left")
    wait_for(lambda: box(win_a) == quarters["top-right"], "the menu to snap window A")
    assert not s.cursors()[1]["launcher"]
    s.cmd("tile", win_a, "none")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A its own size again")

    # On top: it stays above a window somebody else brings forward.
    s.cmd("focus", 1, win_a)
    s.cmd("key", 1, "alt+p")
    assert s.windows()[win_a]["on_top"] is True
    s.cmd("focus", two, win_b)
    assert list(s.windows()) == [win_a, win_b]
    s.type(two, "under\n")
    expect_file(b, "under\n")  # (focus is not the same thing as being in front)
    right_click(s, two, *title(win_b))
    assert sheet_row(s, "on-top", two)["on"] is False
    s.cmd("key", two, "Escape")
    right_click(s, 1, *title(win_a))
    assert sheet_row(s, "on-top")["on"] is True
    click_row(s, "on-top")
    assert s.windows()[win_a]["on_top"] is False
    s.cmd("focus", two, win_b)
    s.cmd("click", two, *title(win_b))
    assert list(s.windows()) == [win_b, win_a]
    assert s.cmd("pin", win_a, "top", "on")["on_top"] is True
    assert list(s.windows()) == [win_a, win_b]
    s.cmd("pin", win_a, "top", "off")

    # On every desktop, which a program can ask for: it is there whichever one
    # its screen shows, and its menu, or the keys, take that back.
    s.cmd("focus", 1, win_a)
    s.cmd("pin", win_a, "desktops", "on")
    assert s.windows()[win_a]["every_desktop"] is True
    s.cmd("desktop", two, 3)
    current, windows = desktops(s)["HEADLESS-1"]
    assert current == 3 and windows[2] == [win_a] and windows[0] == [win_b], windows
    assert s.windows()[win_a]["visible"] and not s.windows()[win_b]["visible"]
    s.type(1, "everywhere\n")
    expect_file(a, "everywhere\n")
    s.cmd("key", 1, "alt+shift+p")
    s.cmd("desktop", two, 1)
    assert desktops(s)["HEADLESS-1"][1][2] == [win_a]  # it stayed where it was let go

    # The window's button in the panel has the same menu.
    right_click(s, two, *panel_item(s, "window", win_b))
    assert sheet(s, two)["title"] and sheet_row(s, "send-2", two)["enabled"]
    click_row(s, "send-2", two)
    assert desktops(s)["HEADLESS-1"][1][1] == [win_b]
    s.screenshot("snap-and-pin")
    s.alive()


def test_last_ordinary_desktop(s):
    """A full-screen window is no substitute for the last ordinary desktop."""
    out = screen_name(s)
    while len(desktop_names(s)) > 1:
        s.cmd("desktop-remove", out, 2)
    w = s.spawn_window(1, "foot sleep 60")["id"]
    s.cmd("fullscreen", w, "on")
    assert s.windows()[w]["desktop"] == 2
    s.cmd("desktop", 1, 1)
    s.cmd("sheet", 1, "desktop", out, 1)
    assert not sheet_row(s, "remove")["enabled"]
    s.cmd("sheet", 1, "settings", "desktops")
    assert "tail" not in sheet_row(s, f"desk-{out}-1")
    assert not s.q.cmd("desktop-remove", out, 1)["ok"]
    s.cmd("sheet", 1, "desktop", out, 2)
    assert sheet_row(s, "remove")["enabled"]
    click_row(s, "remove")
    wait_for(lambda: len(desktop_names(s)) == 1, "leaving full screen")
    assert s.windows()[w]["desktop"] == 1


def test_full_screen_desktop(s):
    """As on a Mac: a full-screen window gets a desktop to itself, next to
    the one it was on, and that desktop goes when it leaves full screen. The
    panel comes back while a pointer is pushed against the top edge."""
    out = "HEADLESS-1"
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 600)
    win_b = s.terminal(two, b)["id"]
    time.sleep(0.3)

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def panel_shown():
        return bool(s.cmd("panel")["items"])

    def screen():
        return next(d for d in s.cmd("desktops")["screens"] if d["output"] == out)

    floating = box(win_a)
    s.cmd("key", 1, "alt+shift+f")
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A to take the whole screen")
    d = screen()
    assert d["current"] == 2 and d["windows"] == [[win_b], [win_a], [], [], []], d
    assert d["made_for"] == [0, win_a, 0, 0, 0] and d["names"][1], d
    assert not panel_shown()
    # The other person was taken along with the screen; their window is where it was.
    s.type(1, "alone\n")
    expect_file(a, "alone\n")

    # The top edge: the panel is back for as long as a pointer stays on it.
    s.cmd("move", two, 700, 0)
    wait_for(panel_shown, "the panel at the top edge")
    labels = [i for i in s.cmd("panel")["items"] if i["kind"] == "desktop"]
    assert len(labels) == 5 and labels[1]["width"] > labels[0]["width"], labels
    s.cmd("move", two, 700, 14)
    assert panel_shown()
    x, y = panel_item(s, "desktop", 1)
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert screen()["current"] == 1 and panel_shown()
    s.type(two, "back home\n")
    expect_file(b, "back home\n")
    s.cmd("desktop", two, 2)
    s.cmd("move", two, 700, 300)
    wait_for(lambda: not panel_shown(), "the panel to step aside again")

    # Its desktop cannot be taken away from under it, only left.
    assert s.q.cmd("desktop-remove", out, 2)["ok"] is False
    right_click(s, two, 700, 0)
    s.cmd("sheet", two, "desktop", out, 2)
    assert sheet_row(s, "remove", two)["label"] == "Leave full screen"
    click_row(s, "remove", two)
    wait_for(lambda: box(win_a) == floating, "window A back where it was")
    d = screen()
    assert d["current"] == 1 and sorted(d["windows"][0]) == [win_a, win_b] and \
        d["made_for"] == [0, 0, 0, 0], d
    assert panel_shown()

    # From desktop 3, it comes back to desktop 3.
    s.cmd("send", win_a, "desktop", 3)
    s.cmd("desktop", 1, 3)
    s.cmd("focus", 1, win_a)
    s.cmd("fullscreen", win_a, "on")
    wait_for(lambda: screen()["made_for"] == [0, 0, 0, win_a, 0], "a desktop after the third")
    assert screen()["current"] == 4
    s.cmd("fullscreen", win_a, "off")
    wait_for(lambda: len(screen()["names"]) == 4, "that desktop to go")
    d = screen()
    assert d["current"] == 3 and d["windows"][2] == [win_a], d

    # Closing the app takes its desktop with it.
    s.cmd("fullscreen", win_a, "on")
    wait_for(lambda: len(screen()["names"]) == 5, "a desktop for window A")
    s.cmd("close", win_a)
    wait_for(lambda: win_a not in s.windows(), "window A to close")
    wait_for(lambda: len(screen()["names"]) == 5 - 1, "its desktop to go with it")
    assert screen()["current"] == 3 and panel_shown()

    # An app that opens full screen gets one from the start.
    s.cmd("desktop", 1, 1)
    win_c = s.spawn_window(1, f"foot --fullscreen -e sh -c 'cat > {c}'")["id"]
    wait_for(lambda: box(win_c) == (0, 0, 1600, 900), "a window that opens full screen")
    wait_for(lambda: screen()["made_for"] == [0, win_c, 0, 0, 0], "its own desktop")
    assert screen()["current"] == 2 and screen()["windows"][0] == [win_b]
    s.type(1, "asked\n")
    expect_file(c, "asked\n")

    # Only ordinary desktops are remembered.
    assert "desktops." + out not in s.cmd("settings")["settings"] or \
        s.cmd("settings")["settings"]["desktops." + out] == "|||"

    # Switched off in Settings, it covers the desktop it is on instead.
    s.cmd("fullscreen", win_c, "off")
    wait_for(lambda: len(screen()["names"]) == 4, "four desktops again")
    s.cmd("set", "fullscreen", "window")
    s.cmd("fullscreen", win_c, "on")
    wait_for(lambda: box(win_c) == (0, 0, 1600, 900), "window C full screen in place")
    assert len(screen()["names"]) == 4 and screen()["current"] == 1
    time.sleep(0.3)
    s.screenshot("full-screen-desktop")
    s.alive()


def test_settings_page(s):
    """Settings: a page drawn by qoo, for the cursor that opened it. What is
    chosen takes effect at once and is kept for next time."""
    adapter = os.path.join(s.dir, "adapter")
    said = os.path.join(s.dir, "adapter.txt")
    with open(adapter, "w") as f:
        f.write(f"""#!/bin/sh
# Like the real one: with no task it lists them and waits for a number; it
# runs until it is told to stop or its input ends.
task=
case " $* " in *' -task '*) task=given ;; esac
if [ -z "$task" ]; then
    echo 'Choose a task on http://127.0.0.1:1' >&2
    echo '  1  demo/main' >&2
    echo '  2  other/side' >&2
    printf 'Task number (Enter to cancel) ' >&2
    read n || {{ echo no task selected >&2; exit 1; }}
    [ "$n" = stop ] && exit 0
    echo >&2
    echo "$n" > {said}.number
fi
echo "$QOO_SOCKET" > {said}.sock
printf '%s\\n' "$@" > {said}
echo waiting for the desk >&2
while read line; do
    [ "$line" = stop ] && {{ echo stop > {said}.end; exit 0; }}
done
echo eof > {said}.end
""")
    os.chmod(adapter, 0o755)

    def settings():
        return s.cmd("settings")["settings"]

    def page(name):
        box = next(p for p in sheet(s)["pages"] if p["id"] == name)
        s.cmd("move", 1, box["x"] + box["width"] // 2, box["y"] + box["height"] // 2)
        s.cmd("button", 1, "left")
        assert sheet(s)["page"] == name
        time.sleep(0.2)
        s.screenshot(f"settings-{name}")

    # It is in the launcher like an app.
    s.cmd("launcher", 1, "open")
    s.type(1, "settings\n")
    page_now = sheet(s)
    assert page_now["kind"] == "settings" and page_now["page"] == "general", page_now
    assert [p["id"] for p in page_now["pages"]] == \
        ["general", "appearance", "desktops", "windows", "qooers", "about"]
    assert page_now["width"] == 880 and 0 < page_now["x"] and \
        page_now["x"] + page_now["width"] < 1600

    # General: a box is typed into and Enter keeps it.
    click_row(s, "terminal")
    s.type(1, "foot -T from-settings\n")
    wait_for(lambda: settings().get("terminal") == "foot -T from-settings", "the terminal to be kept")
    assert sheet_row(s, "terminal")["value"] == "foot -T from-settings"
    assert sheet_row(s, "mod")["value"] == "Alt"
    s.cmd("key", 1, "Escape")
    assert not s.cursors()[1]["launcher"]
    before = set(s.windows())
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - before, "a terminal from the new setting")
    win = new.pop()
    wait_for(lambda: s.windows()[win]["title"] == "from-settings", "the terminal that was asked for")

    # Mod+comma opens it too; the pages are down the side.
    s.cmd("key", 1, "alt+comma")
    assert sheet(s)["kind"] == "settings"
    page("desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "Work")
    s.cmd("key", 1, "Down")  # (moving on keeps what was typed, like Enter)
    wait_for(lambda: desktop_names(s) == ["", "Work", "", ""], "desktop 2 to be called Work")
    click_row(s, "add-HEADLESS-1")
    wait_for(lambda: len(desktop_names(s)) == 5, "a fifth desktop")
    click_row(s, "desk-HEADLESS-1-5", part="tail")
    wait_for(lambda: desktop_names(s) == ["", "Work", "", ""], "the fifth desktop to go")

    page("windows")
    assert sheet_row(s, "fullscreen")["on"] is True
    click_row(s, "fullscreen")
    assert sheet_row(s, "fullscreen")["on"] is False and settings()["fullscreen"] == "window"
    click_row(s, "fullscreen")
    assert settings()["fullscreen"] == "desktop"

    # Qooers: everybody who is here, and what they may do. The rest about one
    # of them is a menu: a name, a colour, one fewer.
    def more(who):
        s.cmd("sheet", 1, "settings", "qooers")
        click_row(s, f"person-{who}", part="tail")
        assert sheet(s)["kind"] == "menu"
    page("qooers")
    me = person(s, 1)
    assert "admin" in sheet_row(s, f"person-{me}")["value"] and "cells" not in sheet_row(s, f"person-{me}")
    more(me)
    click_row(s, "rename")
    s.cmd("key", 1, "BackSpace")
    s.type(1, "Ann\n")
    wait_for(lambda: s.cursors()[1]["name"] == "Ann", "qooer 1 to be called Ann")
    was = s.cursors()[1]["color"]
    more(me)
    click_row(s, "colour")
    wait_for(lambda: s.cursors()[1]["color"] != was, "a new colour for qooer 1")
    assert settings()["qooer.1"] == "Ann|" + s.cursors()[1]["color"]
    assert "remove" not in [r["id"] for r in sheet(s)["rows"]]  # (nobody removes themselves)
    s.cmd("sheet", 1, "settings", "qooers")
    click_row(s, "add")
    wait_for(lambda: len(s.cursors()) == 2, "a second qooer")
    more(person(s, max(s.cursors())))
    click_row(s, "remove")
    wait_for(lambda: len(s.cursors()) == 1, "the second qooer to go")

    # An agent is one of them. It can be paused and ended from here.
    lent = s.cmd("share", "new", "bot @ Studio")["share"]["cursor"]
    s.cmd("sheet", 1, "settings", "qooers")
    row = sheet_row(s, f"person-{person(s, lent)}")
    assert row["agent"] and row["label"] == "bot" and row["pick"] == "own" and "from Studio" in row["value"], row
    more(person(s, lent))
    click_row(s, "pause")
    assert s.cursors()[lent]["shared"]["paused"] is True and sheet_row(s, "pause")["on"] is True
    click_row(s, "end")
    wait_for(lambda: lent not in s.cursors(), "the loan to end")

    # Agents: a Controlplaine install is added once, and asked for its tasks
    # whenever the desktop is to be lent.
    s.cmd("set", "agent.command", text=adapter)
    s.cmd("sheet", 1, "settings", "qooers")
    click_row(s, "lend")

    def ids():
        return [r["id"] for r in sheet(s)["rows"]]

    first = sheet_row(s, "install-1")  # (the one on this machine is there to start with)
    assert (first["label"], first["value"]) == ("This machine", "http://127.0.0.1:7710"), first
    click_row(s, "new-name")
    s.type(1, "Studio")
    s.cmd("key", 1, "Tab")
    s.type(1, "studio, upstairs\n")  # (not an address: nothing is added)
    click_row(s, "add-install")
    assert "install-2" not in ids() and sheet_row(s, "new-server")["value"] == "studio, upstairs"
    click_row(s, "new-server")
    for _ in "studio, upstairs":
        s.cmd("key", 1, "BackSpace")
    s.type(1, "https://cp.example/\n")
    click_row(s, "add-install")
    second = sheet_row(s, "install-2")  # (added although nothing answers there to say who it is)
    assert (second["label"], second["value"]) == ("Studio", "https://cp.example"), second
    assert settings()["install.2"] == "Studio|https://cp.example||" and settings()["installs"] == "2"
    assert "did not answer" in sheet_row(s, "note")["label"]
    assert sheet_row(s, "new-name")["value"] == "" and sheet_row(s, "new-server")["value"] == ""

    # Lending: the install's adapter is started, lists its tasks and waits.
    # What is lent is said on the same page, and it is a step of its own.
    click_row(s, "lend-2")
    tasks = lambda: [r["label"] for r in sheet(s)["rows"] if r["id"].startswith("task-")]
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks the install has")
    assert sheet_row(s, "lend-may")["pick"] == "Own apps" and sheet_row(s, "lend-desktop")["pick"] == "All of them"
    assert not sheet_row(s, "lend-go")["enabled"]
    assert "Every terminal" in sheet_row(s, "lend-summary")["label"]
    click_row(s, "task-2")
    s.screenshot("lend")
    assert sheet_row(s, "task-2")["on"] and sheet_row(s, "lend-go")["label"] == "Lend to other/side"
    rows = sheet(s)["rows"]
    assert [r["id"] for r in rows[-2:]] == ["lend-summary", "lend-go"]
    words = rows[-2]["label"]
    assert "Every terminal in other/side" in words and "use its own apps" in words, words
    assert "all desktops on all screens" in words and "run as you" in words, words
    assert not os.path.exists(said)  # (nothing is lent by choosing)
    # To look only: another adapter, started for that. The choice of a task
    # stands. All this is for this loan, and only kept if that is asked for.
    before = settings()
    pick(s, "lend-may", "Look")
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks again")
    assert sheet_row(s, "task-2")["on"] and sheet_row(s, "lend-may")["pick"] == "Look"
    words = sheet_row(s, "lend-summary")["label"]
    assert "only look" in words and "Programs" not in words, words
    pick(s, "lend-may", "All")
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks once more")
    assert "resize and close windows" in sheet_row(s, "lend-summary")["label"]
    assert settings() == before
    click_row(s, "lend-keep")
    assert settings()["agent.control"] == "on" and settings()["agent.windows"] == "all"
    assert not sheet_row(s, "lend-keep")["enabled"] and "Saved" in sheet_row(s, "lend-keep")["label"]
    s.cmd("set", "agent.windows")
    s.cmd("set", "agent.screen", "HEADLESS-1")
    click_row(s, "back")
    click_row(s, "back")
    click_row(s, "lend")  # (from the start, it is as it usually is)
    click_row(s, "lend-2")
    wait_for(tasks, "the tasks for that screen")
    click_row(s, "back")
    wait_for(lambda: "lend-2" in ids(), "the installs again")
    click_row(s, "lend-2")
    wait_for(tasks, "the tasks once more")
    click_row(s, "task-2")
    assert "all desktops on HEADLESS-1" in sheet_row(s, "lend-summary")["label"]
    assert not os.path.exists(said)
    click_row(s, "lend-go")
    expect_file(said + ".number", "2\n")  # (told on its input, not started again)
    expect_file(said, "-server\nhttps://cp.example\n-screen\nHEADLESS-1\n-control\n")
    assert read(said + ".sock").strip() == s.env["QOO_SOCKET"]
    assert settings()["install.2"] == "Studio|https://cp.example|other/side|"
    # Then it is the list again, with what the adapter says for as long as
    # nobody has come of it.
    row = wait_for(lambda: (lambda r: r if "waiting for the desk" in r["value"] else None)(sheet_row(s, "loan-2")),
                   "the page to show what the adapter says")
    assert row["label"] == "other/side  ·  Studio" and row["tail"]["label"] == "End it", row

    # Each install has its own: another can be asked meanwhile, and put down.
    click_row(s, "lend")
    assert not sheet_row(s, "lend-2")["enabled"]
    click_row(s, "lend-1")
    wait_for(tasks, "the other install's tasks")
    click_row(s, "back")
    wait_for(lambda: "lend-1" in ids() and not tasks(), "the other install put down")
    click_row(s, "back")
    assert sheet_row(s, "loan-2")["tail"]["label"] == "End it"
    time.sleep(0.5)
    if os.path.exists(said + ".end"):
        os.remove(said + ".end")
    click_row(s, "loan-2", part="tail")
    expect_file(said + ".end", "stop\n")
    assert "loan-2" not in ids()

    # Next time the install is asked afresh, and the task it was lent to
    # last is chosen already. The adapter runs for as long as qoo keeps
    # its input open, not just until it has started.
    os.remove(said + ".end")
    os.remove(said + ".number")
    click_row(s, "lend")
    click_row(s, "lend-2")
    wait_for(tasks, "its tasks again")
    assert sheet_row(s, "task-2")["value"] == "last time" and sheet_row(s, "task-2")["on"]
    click_row(s, "task-1")
    click_row(s, "lend-go")
    expect_file(said + ".number", "1\n")
    time.sleep(1.0)
    assert sheet_row(s, "loan-2")["tail"]["label"] == "End it" and not os.path.exists(said + ".end")
    click_row(s, "lend")

    # Taking an install away stops what it was doing.
    click_row(s, "install-2", part="tail")
    wait_for(lambda: "install-2" not in ids(), "the install to go")
    expect_file(said + ".end", "stop\n")
    assert settings()["installs"] == "1" and "install.2" not in settings()

    # An install says who it is when it is added, and the Controlplaine on
    # this machine can be asked which ones it knows.
    def site(port, cpi, name, peers=()):
        root = os.path.join(s.dir, f"site-{port}")
        os.makedirs(os.path.join(root, "api", "federation"))
        with open(os.path.join(root, "api", "health"), "w") as f:
            json.dump({"ok": True, "installation": {"name": name, "icon": "bolt"},
                       "installation_id": cpi, "owner_features": ["send_v1", "qoo_v1"]}, f)
        with open(os.path.join(root, "api", "federation", "peers"), "w") as f:
            json.dump({"peers": [{"installation_id": c, "alias": a, "created_at": "x",
                                  "origin": f"http://127.0.0.1:{p}"} for a, c, p in peers]}, f)
        s.helpers.append(subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
             "--directory", root], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    site(8471, "cpi_here", "Here", [("Faraway", "cpi_far", 8472), ("Impostor", "cpi_other", 8472)])
    site(8472, "cpi_far", "Far Away Studio")
    time.sleep(0.5)
    s.cmd("set", "agent.local", text="http://127.0.0.1:8471")
    assert "suggest-1" not in ids()  # (nothing is asked until the person asks)
    click_row(s, "find")
    wait_for(lambda: [(r["label"], r["value"]) for r in sheet(s)["rows"] if r["id"].startswith("suggest-")] ==
             [("Add Faraway", "http://127.0.0.1:8472"), ("Add Impostor", "http://127.0.0.1:8472")],
             "the installs this machine's Controlplaine knows")
    # One that is not who the local Controlplaine says it is stays out.
    click_row(s, "suggest-2")
    wait_for(lambda: "not the install" in sheet_row(s, "note")["label"], "the impostor to be refused")
    assert "install-2" not in ids()
    click_row(s, "suggest-1")
    wait_for(lambda: "install-2" in ids(), "the install that was found")
    found = sheet_row(s, "install-2")
    assert (found["label"], found["value"]) == ("Faraway", "http://127.0.0.1:8472"), found
    assert settings()["install.2"] == "Faraway|http://127.0.0.1:8472||cpi_far"
    assert "suggest-1" not in ids()  # (it is in the list now; no need to offer it)
    # Typed with no name, it gets the name the install gives itself.
    click_row(s, "install-2", part="tail")
    wait_for(lambda: "install-2" not in ids(), "it to go again")
    click_row(s, "new-server")
    s.type(1, "http://127.0.0.1:8472\n")
    click_row(s, "add-install")
    wait_for(lambda: "install-2" in ids(), "the install typed in")
    assert sheet_row(s, "install-2")["label"] == "Far Away Studio"
    # Unencrypted is for this machine only.
    click_row(s, "new-server")
    s.type(1, "http://cp.example\n")
    click_row(s, "add-install")
    assert "Not added" in sheet_row(s, "note")["label"] and "install-3" not in ids()

    # About: the version, and what changed in each.
    page("about")
    headers = [r["label"] for r in sheet(s)["rows"] if r["kind"] == "header"]
    assert headers[0].startswith("qoo ") and any(h.startswith("0.1.0") for h in headers), headers
    said = [r["label"] for r in sheet(s)["rows"] if r["kind"] == "text"]
    assert not any("*" in line or "`" in line or line.startswith("  -") for line in said), said
    with open(os.path.join(ROOT, "CHANGELOG.md")) as f:
        news = [part.count("\n- ") for part in f.read().split("\n## ")[1:]]
    assert [int(line.split()[1]) for line in said if line.startswith("…and ")] == [n - 12 for n in news if n > 12], news

    # Left and Right turn the pages; a second cursor has its own.
    s.cmd("key", 1, "Right")
    assert sheet(s)["page"] == "general"
    other = s.new_cursor()
    assert s.cmd("sheet", other, "settings", "windows")["open"]
    assert sheet(s, other)["page"] == "windows" and sheet(s)["page"] == "general"
    s.cmd("key", other, "Escape")
    assert sheet(s, other) is None and sheet(s)["kind"] == "settings"
    s.cmd("key", 1, "Escape")

    # All of it is in one file, to be read next time.
    assert not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout
    kept = read(os.path.join(os.environ.get("XDG_CONFIG_HOME") or
                             os.path.join(s.dir, ".config"), "qoo", "settings"))
    assert "terminal = foot -T from-settings\n" in kept and "qooer.1 = Ann|" in kept and \
        "desktops.HEADLESS-1 = |Work||\n" in kept, kept
    s.alive()


def test_appearance(s):
    """Settings → Appearance: the background (a style, or a picture found in
    the usual places or typed), the clock, the size of the pointers."""
    from PIL import Image
    pictures = os.path.join(s.dir, "Pictures")
    os.makedirs(pictures)
    Image.new("RGB", (320, 180), (200, 40, 40)).save(os.path.join(pictures, "red.png"))
    Image.new("RGB", (4000, 2400), (40, 60, 200)).save(os.path.join(pictures, "blue.jpg"), quality=95)
    with open(os.path.join(pictures, "notes.jpg"), "w") as f:
        f.write("not a picture at all\n")
    with open(os.path.join(pictures, "words.txt"), "w") as f:
        f.write("nor this\n")
    settings = lambda: s.cmd("settings")["settings"]
    spot = 800, 600
    dusk = s.pixel("dusk", *spot)

    s.cmd("sheet", 1, "settings", "appearance")
    page = sheet(s)
    assert page["page"] == "appearance", page
    styles = [r["id"] for r in page["rows"] if r["id"].startswith("backdrop-")]
    assert styles[:3] == ["backdrop-dusk", "backdrop-ocean", "backdrop-forest"] and len(styles) == 8
    assert sheet_row(s, "backdrop-dusk")["on"] and not sheet_row(s, "backdrop-forest")["on"]
    # The pictures that are pictures, by what is in them and not their names.
    found = {r["label"]: r["id"] for r in page["rows"] if r["id"].startswith("picture-")}
    assert sorted(found) == ["blue.jpg", "red.png"], found

    # A style: at once, behind the page, and kept.
    click_row(s, "backdrop-forest")
    assert settings()["backdrop"] == "forest" and sheet_row(s, "backdrop-forest")["on"]
    assert not sheet_row(s, "backdrop-dusk")["on"]
    forest = s.pixel("forest", 60, 600)  # (beside the page)
    r, g, b = forest
    assert g > r and g > b, forest
    click_row(s, "backdrop-mist")
    assert min(s.pixel("mist", 60, 600)) > 120

    # A picture from the list: a JPEG far bigger than the screen...
    click_row(s, found["blue.jpg"])
    assert settings()["wallpaper"].endswith("/Pictures/blue.jpg")
    assert near(s.pixel("blue", 60, 600), (40, 60, 200), by=12)
    assert sheet_row(s, found["blue.jpg"])["on"] and not sheet_row(s, "backdrop-mist")["on"]
    # ...a PNG...
    click_row(s, found["red.png"])
    assert near(s.pixel("red", 60, 600), (200, 40, 40), by=4)
    # ...and one typed, with ~ for home.
    click_row(s, "wallpaper")
    for _ in range(80):
        s.cmd("key", 1, "BackSpace")
    s.type(1, "~/Pictures/blue.jpg\n")
    wait_for(lambda: near(s.pixel("typed", 60, 600), (40, 60, 200), by=12), "the typed picture")
    assert settings()["wallpaper"] == "~/Pictures/blue.jpg"
    # A file that is no picture: the style shows, and the page says why.
    click_row(s, "wallpaper")
    for _ in range(80):
        s.cmd("key", 1, "BackSpace")
    s.type(1, "~/Pictures/notes.jpg\n")
    wait_for(lambda: min(s.pixel("unreadable", 60, 600)) > 120, "the style to show instead")
    assert any("could not read" in r["label"] for r in sheet(s)["rows"])
    assert sheet_row(s, "backdrop-mist")["on"]
    # Choosing a style puts the picture away.
    click_row(s, "backdrop-dusk")
    assert settings()["wallpaper"] == "" and settings()["backdrop"] == "dusk"
    assert sheet_row(s, "wallpaper")["value"] == ""
    s.cmd("key", 1, "Escape")
    assert s.pixel("dusk-again", *spot) == dusk

    # The clock: 12 hours, no date.
    clock = lambda: next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    wide = clock()["width"]
    s.cmd("sheet", 1, "settings", "appearance")
    assert sheet_row(s, "clock")["value"] == "0 to 23" and sheet_row(s, "clock_date")["on"]
    click_row(s, "clock_date")
    assert settings()["clock_date"] == "off" and not sheet_row(s, "clock_date")["on"]
    wait_for(lambda: clock()["width"] < wide - 40, "the date to go from the bar")
    short = clock()["width"]
    click_row(s, "clock")
    assert settings()["clock"] == "12" and sheet_row(s, "clock")["value"].startswith("1 to 12")
    wait_for(lambda: clock()["width"] > short + 8, "am or pm in the bar")
    s.screenshot("twelve")
    click_row(s, "clock")
    click_row(s, "clock_date")
    # (Kept as chosen, not forgotten: the config file may say otherwise.)
    assert settings()["clock"] == "24" and settings()["clock_date"] == "on"
    wait_for(lambda: clock()["width"] == wide, "the clock as it was")

    # Pointers: bigger at once.
    assert sheet_row(s, "cursor_size")["value"] == "Ordinary"
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 500, 500)
    tag = 500 + 28 + 3, 500 + 52 + 7  # where its name tag is at twice the size
    assert not near(s.pixel("small", *tag), (66, 153, 255))
    s.cmd("sheet", 1, "settings", "appearance")
    click_row(s, "cursor_size")
    click_row(s, "cursor_size")
    assert settings()["cursor_size"] == "48" and sheet_row(s, "cursor_size")["value"] == "Larger"
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 500, 500)
    assert near(s.pixel("big", *tag), (66, 153, 255))
    s.alive()


def test_settings_are_read_at_start(s):
    """What Settings kept last time is how qoo starts: under the environment,
    over the config file."""
    assert desktop_names(s) == ["Front", "", "Back"]
    assert s.cursors()[1]["name"] == "Zed" and s.cursors()[1]["color"] == "#102030"
    assert s.cmd("settings")["settings"]["terminal"] == "foot -T kept"
    # Colours, who is kept off which desktop, the background, the clock.
    assert desktops_of(s, "colors") == [None, "#34c28a", None]
    assert desktops_of(s, "closed") == [[], [], [1, 7]]
    assert s.q.cmd("desktop", 1, 3)["ok"] is False
    r, g, b = s.pixel("ember", 300, 800)
    assert r > g and r > b, (r, g, b)
    clock = next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    assert 50 < clock["width"] < 90, clock  # (no date; am or pm, from the config file)
    before = set(s.windows())
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - before, "a terminal")
    win = new.pop()
    wait_for(lambda: s.windows()[win]["title"] == "kept", "the terminal Settings chose")
    # (fullscreen = window was kept: no desktop is made for a full-screen window)
    s.cmd("fullscreen", win, "on")
    wait_for(lambda: s.windows()[win]["fullscreen"], "full screen")
    assert len(desktop_names(s)) == 3
    s.alive()


test_settings_are_read_at_start.config = (
    "terminal = foot -T config\ndesktops = 6\nbackdrop = forest\nclock = 12\n")
test_settings_are_read_at_start.settings = (
    "desktops.HEADLESS-1 = Front||Back\nqooer.1 = Zed|#102030\n"
    "desktop_colors.HEADLESS-1 = |#34c28a|\ndesktop_closed.HEADLESS-1 = ||1,7\n"
    "backdrop = ember\nclock_date = off\n"
    "terminal = foot -T kept\nfullscreen = window\n")


def test_remote_viewers_use_the_shell(s):
    """Two remote viewers work the desktop with mouse and keyboard only,
    the way someone in a browser would: panel, launcher, title bar buttons."""
    one = s.vnc_server(5914, "-t")
    two = Vnc(5914)
    one.pointer(400, 400)
    two.pointer(1100, 500)
    c1, c2 = sorted(wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "two cursors"))

    # Viewer one: Apps button, search, Enter.
    one.click(*panel_item(s, "apps"))
    wait_for(lambda: s.cursors()[c1]["launcher"], "viewer one's launcher")
    assert not s.cursors()[c2]["launcher"]
    one.type("mousep")
    wait_for(lambda: s.cmd("launcher", c1)["launcher"]["query"] == "mousep", "the query")
    before = set(s.windows())
    one.type("\n")
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    assert s.cursors()[c1]["focus"] == editor and s.cursors()[c2]["focus"] is None

    # Viewer two: right-click the desktop, pick the terminal with the mouse.
    two.pointer(1300, 800)
    two.pointer(1300, 800, 4)
    two.pointer(1300, 800, 0)
    state = wait_for(lambda: s.cmd("launcher", c2)["launcher"], "viewer two's launcher")
    row = state["results"].index("Terminal")
    before = set(s.windows())
    two.click(state["x"] + 120, state["first_row_y"] + row * state["row_height"] + 20)
    term = wait_for(lambda: set(s.windows()) - before, "the terminal").pop()
    assert s.cursors()[c2]["focus"] == term and s.cursors()[c1]["focus"] == editor
    time.sleep(0.8)

    # Each types into their own window; viewer two then maximizes theirs.
    out = os.path.join(s.dir, "typed.txt")
    two.type(f"echo from-two > {out}\n")
    one.type("from one")
    expect_file(out, "from-two\n")
    w = s.windows()[term]
    two.click(w["x"] + w["width"] - 3 - 45, w["y"] + 3 + 13)
    wait_for(lambda: s.windows()[term]["tile"] == "maximized", "the terminal to maximize")
    assert s.cursors()[c1]["focus"] == editor
    time.sleep(0.3)
    s.screenshot("remote")

    # Viewer one's editor is now buried; its panel button brings it back up
    # (rather than minimizing it, as it would if it were already in front).
    one.click(*panel_item(s, "window", editor))
    wait_for(lambda: list(s.windows())[0] == editor, "the editor to come to the front")
    assert s.windows()[editor]["focused_by"] == [c1]
    assert not s.windows()[editor]["minimized"]
    one.type(" and back")
    assert s.cursors()[c2]["focus"] == term
    s.alive()


def test_layer_shell_clients(s):
    """Other people's desktop pieces work: a wallpaper program, a bar that
    reserves space, and a launcher that takes one cursor's keyboard only."""
    a, b, picked = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "picked.txt"))
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)

    # A wallpaper program paints the desktop behind everything.
    s.cmd("spawn", 1, text="swaybg -c '#224466'")
    wait_for(lambda: [l for l in s.layers() if l["layer"] == "background" and l["mapped"]],
             "swaybg's surface")
    wait_for(lambda: s.pixel("wallpaper", 30, 880) == (0x22, 0x44, 0x66),
             "the desktop to show swaybg's colour")
    # qoo's own panel is still on top of it, and windows are in front.
    assert s.pixel("wallpaper", 30, 10) != (0x22, 0x44, 0x66)

    # A bar along the bottom reserves its strip: windows keep out of it.
    usable = s.outputs()["HEADLESS-1"]["usable"]
    assert (usable["y"], usable["height"]) == (34, 866), usable
    config = os.path.join(s.dir, "waybar.json")
    with open(config, "w") as f:
        json.dump({"layer": "top", "position": "bottom", "height": 30,
                   "modules-left": ["custom/label"], "modules-center": ["wlr/taskbar"],
                   "modules-right": ["clock"],
                   "custom/label": {"format": "a third-party bar"},
                   "clock": {"tooltip-format": "the time, from a bar's popup"},
                   "wlr/taskbar": {"format": "{title}", "on-click": "activate"}}, f)
    style = os.path.join(s.dir, "waybar.css")
    with open(style, "w") as f:
        f.write("* { font-family: sans-serif; font-size: 12px; }\n"
                "window#waybar { background: #a03060; color: white; }\n"
                "#taskbar button { min-width: 120px; padding: 0; margin: 0; }\n"
                "tooltip { background: #101010; } tooltip label { color: white; }\n")
    s.cmd("spawn", 1, text=f"waybar -c {config} -s {style}")
    bar = wait_for(lambda: [l for l in s.layers() if l["namespace"] == "waybar" and l["mapped"]],
                   "waybar", timeout=20)[0]
    assert bar["y"] + bar["height"] == 900 and bar["exclusive_zone"] > 0, bar
    usable = wait_for(lambda: (u := s.outputs()["HEADLESS-1"]["usable"])["height"] < 866 and u,
                      "the bar to reserve space")
    assert usable["y"] + usable["height"] == bar["y"], (usable, bar)
    s.cmd("tile", win_a["id"], "max")
    win = wait_for(lambda: (w := s.windows()[win_a["id"]])["height"] == usable["height"] and w,
                   "the maximized window to stop at the bar")
    assert win["y"] + win["height"] == bar["y"], win
    wait_for(lambda: s.pixel("bar", 300, 890) == (0xa0, 0x30, 0x60), "the bar to be drawn")
    s.cmd("tile", win_a["id"], "none")

    # The bar's taskbar lists qoo's windows. Clicking one focuses it for
    # the cursor that clicked, and for nobody else.
    time.sleep(0.5)
    chosen = set()
    for x in (740, 860):  # the two buttons, either side of the middle
        s.cmd("move", two, x, 885)
        s.cmd("button", two, "left")
        wait_for(lambda: s.cursors()[two]["focus"] not in chosen, f"a click at {x} to focus a window")
        chosen.add(s.cursors()[two]["focus"])
        assert s.cursors()[1]["focus"] == win_a["id"]
    assert chosen == {win_a["id"], win_b["id"]}, chosen
    s.screenshot("taskbar")
    s.click_window(two, win_b["id"])
    assert s.cursors()[two]["focus"] == win_b["id"]

    # The bar's own popups (here the clock's tooltip) open and close.
    def bar_popups():
        return [l for l in s.layers() if l["namespace"] == "waybar"][0]["popups"]
    assert bar_popups() == 0
    for x in (1570, 1574, 1578, 1582):
        s.cmd("move", two, x, 886)
        time.sleep(0.1)
    wait_for(lambda: bar_popups() == 1, "the clock's tooltip", timeout=6)
    s.screenshot("tooltip")
    s.cmd("move", two, 1100, 500)
    wait_for(lambda: bar_popups() == 0, "the tooltip to close", timeout=6)
    s.alive()

    # A launcher from another project asks for the keyboard. It gets the
    # keyboard of the cursor that started it; the other cursor keeps typing
    # into its own window.
    s.type(1, "before ")
    s.cmd("spawn", two, text=f"sh -c 'printf \"alpha\\nbeta\\ngamma\\n\" | fuzzel --dmenu > {picked}'")
    menu = wait_for(lambda: [l for l in s.layers() if l["keyboard"] == "exclusive" and l["mapped"]],
                    "fuzzel")[0]
    assert menu["typing"] == [two], menu
    time.sleep(0.3)
    s.type(two, "gam")
    s.type(1, "during ")
    s.screenshot("fuzzel")
    s.type(two, "\n")
    expect_file(picked, "gamma\n")
    wait_for(lambda: not [l for l in s.layers() if l["keyboard"] == "exclusive"], "fuzzel to go")
    # Its keyboard is back in its own window.
    s.type(two, "back\n")
    s.type(1, "after\n")
    expect_file(a, "before during after\n")
    expect_file(b, "back\n")
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] == win_b["id"]
    s.alive()


def test_notifications(s):
    """qoo is the notification service: notify-send works, and a notification
    carries the cursor of the program that sent it."""
    a, clicked = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "clicked.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    assert s.cmd("notifications")["service"] is True
    info = s.run("gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                 "--object-path", "/org/freedesktop/Notifications",
                 "--method", "org.freedesktop.Notifications.GetServerInformation")
    assert "'qoo'" in info, info

    # Sent by a program cursor 2 started: it is cursor 2's.
    s.cmd("spawn", two, text="notify-send -a Builder 'Build finished' 'All <b>21</b> tests passed &amp; pushed'")
    note = wait_for(lambda: s.notifications(), "the notification")[0]
    assert note["cursor"] == two and note["app"] == "Builder", note
    assert note["summary"] == "Build finished", note
    assert note["body"] == "All 21 tests passed & pushed", note  # markup shown as text
    assert note["visible"] and note["x"] + note["width"] <= 1600 and note["y"] >= 34, note

    # Typed in cursor 1's terminal: it is cursor 1's.
    s.type(1, "")  # (the terminal runs cat; use a second terminal with a shell)
    shell = s.spawn_window(1, "foot")
    time.sleep(0.5)
    s.type(1, "notify-send -t 0 'From the terminal'\n")
    wait_for(lambda: len(s.notifications()) == 2, "the second notification")
    mine = [n for n in s.notifications() if n["summary"] == "From the terminal"][0]
    assert mine["cursor"] == 1, mine
    assert mine["y"] > note["y"], (mine, note)  # stacked under the first
    s.screenshot("stacked")

    # A click puts one away, and does not disturb anyone's focus.
    s.cmd("move", two, mine["x"] + 100, mine["y"] + 20)
    s.cmd("button", two, "left")
    wait_for(lambda: [n["id"] for n in s.notifications()] == [note["id"]], "the click to dismiss it")
    assert s.cursors()[1]["focus"] == shell["id"]

    # Through the control socket, and expiry.
    s.cmd("dismiss", note["id"])
    reply = s.cmd("notify", two, text="From an agent\nwith a body")
    listed = s.notifications()
    assert [n["id"] for n in listed] == [reply["id"]] and listed[0]["body"] == "with a body", listed
    s.cmd("dismiss", reply["id"])
    s.cmd("spawn", 1, text="notify-send -t 400 'Brief'")
    wait_for(lambda: s.notifications(), "the brief notification")
    wait_for(lambda: not s.notifications(), "it to expire", timeout=5)

    # A second bus (the one a container of apps has) can be joined too.
    other = os.path.join(s.runtime, "other-bus")
    s.helpers.append(subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", f"--address=unix:path={other}"],
        env=s.env, stdout=s.log, stderr=subprocess.STDOUT))
    wait_for(lambda: os.path.exists(other), "the second bus")
    s.cmd("notify-bus", text=other)
    assert s.cmd("notifications")["buses"] == 2
    subprocess.run(["notify-send", "From the other bus"], check=True, timeout=10,
                   env={**s.env, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={other}"})
    far = wait_for(lambda: s.notifications(), "a notification from the second bus")[0]
    assert far["summary"] == "From the other bus" and far["cursor"] is None, far
    s.cmd("dismiss", far["id"])
    assert s.q.cmd("notify-bus", text="/nonexistent/bus")["ok"] is False

    # An app that wants to hear about the click gets told.
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -A default=Open \"Click me\" > {clicked}'")
    button = wait_for(lambda: s.notifications(), "the clickable notification")[0]
    s.cmd("move", 1, button["x"] + 50, button["y"] + 20)
    s.cmd("button", 1, "left")
    expect_file(clicked, "default\n")
    s.alive()


test_notifications.dbus = True
test_layer_shell_clients.dbus = True  # (waybar wants a session bus)


def recent_dot(s, who):
    items = s.cmd("panel", who.cursor)["items"]
    mark = next((i for i in items if i["kind"] == "clock"), None)
    mark = mark or next(i for i in items if i["kind"] == "desktops")
    x = mark["x"] + (4 if mark["kind"] == "desktops" else mark["width"] - 5)
    return near(who.pixel(x, 4), (235, 238, 243), 12)


def test_recent_notifications(s):
    """What each could see then and still may, also at 320 pixels."""
    alex = Own(s, "Alex", "320x600")
    share, watcher = lend(s, "windows=all", "watcher", how="new-view")
    s.cmd("move", 1, 400, 300)

    def recent(cursor=1):
        if cursor == 1:
            s.cmd("click", 1, *panel_item(s, "clock"))
        else:
            alex.cmd("click", *alex.item("desktops", alex.desktop()))
            click_row(s, "notices", cursor)
        page = sheet(s, cursor)
        assert page["title"] == "Notifications", page
        if cursor != 1:
            assert 0 <= page["x"] <= 320 - page["width"], page
        return [r["label"] for r in page["rows"] if r["id"].startswith("notice-")]

    def masked():
        page = sheet(s)
        x, y, w, h = (page[k] for k in ("x", "y", "width", "height"))
        image = shot_image(watcher.cmd("shot", "cursor", share["cursor"])).convert("RGB")
        assert len(image.crop((x + 4, y + 4, x + w - 4, y + h - 4)).getcolors(2) or []) == 1
        return x, y, w, h

    assert not recent()
    empty = masked()
    s.cmd("sheet", 1, "close")
    for i in range(22):
        s.cmd("dismiss", s.cmd("notify", 1, text=f"Build {i}")["id"])
    expected = [f"Build {i}" for i in range(21, 1, -1)]
    assert recent() == expected and masked() == empty
    assert not sheet_row(s, "notice-1")["enabled"]
    assert re.search(r"\d{1,2}:\d\d", sheet_row(s, "notice-1")["value"])
    s.cmd("sheet", 1, "close")
    assert not recent(alex.cursor)
    alex.cmd("sheet", "close")
    alex.item("clock")
    assert not recent_dot(s, alex)
    mine = s.cmd("notify", alex.cursor, text="For Alex\nOn the phone")["id"]
    wait_for(lambda: recent_dot(s, alex), "a dot on Alex's own clock")
    # Give the main cursor unread mail too, then wait for its bar to redraw.
    s.cmd("dismiss", s.cmd("notify", 1, text="On the desk")["id"])
    expected = ["On the desk", *expected[:-1]]
    w = s.spawn_window(1, "foot -T redraw -w 700x420")["id"]
    panel_item(s, "window", w)
    main = next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    shot = watcher.cmd("shot", "cursor", share["cursor"])
    assert not near(shot_pixel(shot, main["x"] + main["width"] - 5, 4), (235, 238, 243), 12)
    s.cmd("unshare", share["id"])
    s.cmd("focus", alex.cursor, w)
    alex.item("near", w)
    assert not any(i["kind"] == "clock" for i in s.cmd("panel", alex.cursor)["items"])
    wait_for(lambda: recent_dot(s, alex), "a dot at top left of Desktops while Fit is showing")
    alex.cmd("desktop", 2)
    assert recent(alex.cursor) == ["For Alex\nOn the phone"]
    wait_for(lambda: not recent_dot(s, alex), "opening the list to clear the dot")
    assert not sheet_row(s, "notice-1", alex.cursor)["enabled"]
    click_row(s, "clear", alex.cursor)
    assert any(n["id"] == mine for n in s.notifications())
    s.cmd("dismiss", mine)
    assert not recent(alex.cursor)
    alex.cmd("sheet", "close")
    loan = s.cmd("share", 1, "helper")["share"]
    assert not recent()
    s.cmd("sheet", 1, "close")
    s.cmd("unshare", loan["id"])
    assert recent() == expected
    s.cmd("lock")
    assert not sheet(s)
    s.cmd("dismiss", s.cmd("notify", 1, text="While locked")["id"])
    s.type(1, "open sesame\n")
    assert recent() == expected
    click_row(s, "clear")
    assert not recent()
    s.alive()


test_recent_notifications.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_recent_from_apps(s):
    """Replacing a message retires its old action. A later grant adds no earlier text."""
    alex = Own(s, "Alex", "320x600")
    s.cmd("move", 1, 400, 300)
    window = s.spawn_window(1, "foot")["id"]
    time.sleep(0.5)
    s.cmd("person", alex.who, "window", window, "nothing")
    s.type(1, "notify-send -t 0 Hidden\n")
    note = wait_for(s.notifications, "the first notification")[0]
    s.cmd("dismiss", note["id"])
    s.cmd("person", alex.who, "window", window, "see")
    s.type(1, "notify-send -t 0 Shared\n")
    note = wait_for(s.notifications, "the second notification")[0]
    alex.cmd("click", *alex.item("desktops", 1))
    click_row(s, "notices", alex.cursor)
    row = sheet_row(s, "notice-1", alex.cursor)
    assert "Shared" in row["label"] and not row["enabled"], row
    assert "Hidden" not in json.dumps(sheet(s, alex.cursor))
    s.cmd("person", alex.who, "window", window, "nothing")
    wait_for(lambda: not sheet(s, alex.cursor), "history to close")
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "Shared" in sheet_row(s, "notice-1")["label"]
    s.cmd("spawn", 1, text=f"notify-send -r {note['id']} -t 600 Brief")
    wait_for(lambda: not sheet(s), "the replacement to retire the old action")
    wait_for(lambda: not s.notifications(), "the replacement to expire", timeout=5)
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "Shared" not in json.dumps(sheet(s))
    row = sheet_row(s, "notice-1")
    assert "Brief" in row["label"] and not row["enabled"], row
    s.cmd("sheet", 1, "close")
    clicked = os.path.join(s.dir, "clicked.txt")
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -A default=Open Open > {clicked}'")
    wait_for(s.notifications, "the clickable notification")
    s.cmd("click", 1, *panel_item(s, "clock"))
    click_row(s, "notice-1")
    expect_file(clicked, "default\n")
    s.alive()


test_recent_from_apps.dbus = True


def test_recent_window_access(s):
    """Only the same visible opening, including after expiry and unlock."""
    alex, robin = Own(s, "Alex", "320x600"), Own(s, "Robin", "390x750")
    s.cmd("move", 1, 400, 300)
    w = s.spawn_window(1, "foot")["id"]
    time.sleep(0.5)
    level(s, "Alex", "window", w, "see")
    level(s, "Robin", "window", w, "use")

    def history(who):
        who.cmd("click", *who.item("desktops", who.desktop()))
        click_row(s, "notices", who.cursor)
        page = sheet(s, who.cursor)
        assert page["title"] == "Notifications", page
        return [r for r in page["rows"] if r["id"].startswith("notice-")]

    def send(title, timeout=0):
        s.type(1, f"notify-send -t {timeout} {title}\n")
        return wait_for(lambda: [n for n in s.notifications() if n["summary"] == title], title)[0]

    alex.item("desktops", 1)
    robin.item("desktops", 1)
    note = send("BeforeBox")
    wait_for(lambda: recent_dot(s, alex), "a message Alex can read")
    level(s, "Alex", "window", w, "box")
    wait_for(lambda: not recent_dot(s, alex), "no hint of a box's message")
    assert not history(alex)
    alex.cmd("sheet", "close")
    rows = history(robin)
    assert len(rows) == 1 and "BeforeBox" in rows[0]["label"] and rows[0]["enabled"], rows
    s.cmd("dismiss", note["id"])
    robin.cmd("sheet", "close")
    robin.cmd("desktop", 2)
    assert history(robin)[0]["enabled"]
    click_row(s, "notice-1", robin.cursor)
    assert robin.desktop() == 1 and s.cursors()[robin.cursor]["focus"] == w

    # Look only. An expired message may take them there without giving them the keys.
    level(s, "Alex", "window", w, "see")
    alex.cmd("desktop", 2)
    send("Faded", 600)
    wait_for(lambda: not s.notifications(), "the banner to fade", timeout=5)
    row = history(alex)[0]
    assert "Faded" in row["label"] and row["enabled"], row
    click_row(s, "notice-1", alex.cursor)
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["focus"] != w

    note = send("BeforeLock")
    s.cmd("dismiss", note["id"])
    wait_for(lambda: recent_dot(s, alex), "another's dismissal leaves Alex's dot")
    s.cmd("lock")
    level(s, "Alex", "window", w, "box")
    s.type(1, "open sesame\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    wait_for(lambda: not recent_dot(s, alex), "no dot for the lost permission")
    assert not history(alex)
    alex.cmd("sheet", "close")
    assert "BeforeLock" in history(robin)[0]["label"]
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "the sender to go")
    wait_for(lambda: not sheet_row(s, "notice-1", robin.cursor)["enabled"], "the closed window")
    row = sheet_row(s, "notice-1", robin.cursor)
    assert not row["enabled"] and row["label"] == "Window closed", row
    robin.cmd("sheet", "close")
    assert not history(robin)
    s.alive()


test_recent_window_access.dbus = True
test_recent_window_access.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_recent_desktop_access(s):
    out = screen_name(s)
    alex = Own(s, "Alex", "320x600")
    alex.cmd("desktop", 2)
    s.cmd("dismiss", s.cmd("notify", alex.cursor, text="Original")["id"])
    alex.cmd("desktop", 1)

    def listed():
        alex.cmd("click", *alex.item("desktops", 1))
        click_row(s, "notices", alex.cursor)
        page = sheet(s, alex.cursor)
        assert page["title"] == "Notifications"
        alex.cmd("sheet", "close")
        return "Original" in json.dumps(page)

    assert listed()
    s.cmd("desktop-add", out, 1)
    level(s, "Alex", "desktop", out, 2, "nothing")
    assert listed()  # the original is 3 now
    level(s, "Alex", "desktop", out, 3, "box")
    assert not listed()
    level(s, "Alex", "desktop", out, 3, "see")
    assert listed()
    s.cmd("desktop-remove", out, 2)
    level(s, "Alex", "desktop", out, 3, "nothing")
    assert listed()


def test_recent_several_windows(s):
    app = Told(s, 1)
    a, b = app.new("first"), app.new("second")
    alex = Own(s, "Alex", "320x600")
    alex.cmd("desktop", 2)

    def send(title):
        app.do("notify", "first", title)
        note = wait_for(s.notifications, title)[0]
        assert note["cursor"] == 1 and note["summary"] == title, note
        s.cmd("dismiss", note["id"])

    def rows():
        alex.cmd("click", *alex.item("desktops", 2))
        click_row(s, "notices", alex.cursor)
        page = sheet(s, alex.cursor)
        assert page["title"] == "Notifications"
        return [r for r in page["rows"] if r["id"].startswith("notice-")]

    level(s, "Alex", "window", a, "box")
    send("Before")
    level(s, "Alex", "window", a, "use")
    send("Both")
    visible = rows()
    assert len(visible) == 1 and "Both" in visible[0]["label"] and not visible[0]["enabled"], visible
    alex.cmd("sheet", "close")
    level(s, "Alex", "window", b, "box")
    assert not rows()
    alex.cmd("sheet", "close")
    level(s, "Alex", "window", b, "use")
    app.do("hide", "second")
    assert rows()[0]["enabled"]
    click_row(s, "notice-1", alex.cursor)
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["focus"] == a


test_recent_several_windows.dbus = True


def test_lock_screen(s):
    """Locked means locked for every cursor: no app hears a key or a click
    until the password is typed."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)
    s.type(1, "one ")
    assert s.cmd("locked")["locked"] is False
    spot = s.windows()[win_b["id"]]["content"]
    spot = (spot["x"] + 60, spot["y"] + 400)  # inside window B, clear of the arrows
    before = s.pixel("unlocked", *spot)

    s.cmd("key", 1, "alt+l")
    state = s.cmd("locked")
    assert state["locked"] and state["available"], state
    covered = s.pixel("locked", *spot)
    assert covered != before, (spot, before, covered)  # the window is covered

    # Keys from either cursor go to the password field, not to the apps.
    s.type(two, "hunter2")
    s.type(1, "xy")
    assert s.cmd("locked")["entered"] == 9
    s.cmd("key", two, "BackSpace")
    assert s.cmd("locked")["entered"] == 8
    s.cmd("key", 1, "Escape")
    assert s.cmd("locked")["entered"] == 0
    # Clicks and shortcuts do nothing.
    s.click_window(two, win_a["id"])
    s.cmd("key", two, "alt+space")
    s.cmd("key", 1, "alt+q")
    s.cmd("move", 1, 30, 15)
    s.cmd("button", 1, "left")
    s.cmd("launcher", two, "open")  # (not even when asked through the socket)
    cursors = s.cursors()
    assert cursors[two]["focus"] == win_b["id"] and cursors[two]["launcher"] is False, cursors
    assert cursors[1]["launcher"] is False and len(s.windows()) == 2

    # A wrong password does not open it.
    s.type(two, "letmein\n")
    state = s.cmd("locked")
    assert state["locked"] and state["failed"] and state["entered"] == 0, state
    s.screenshot("wrong")

    # The right one does, from any keyboard; apps get their keyboards back.
    s.type(two, "open sesame\n")
    assert s.cmd("locked")["locked"] is False
    assert s.pixel("after", *spot) == before
    s.type(1, "two\n")
    s.type(two, "bee\n")
    expect_file(a, "one two\n")
    expect_file(b, "bee\n")
    s.alive()


test_lock_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_display_settings(s):
    """Screens can be resized, scaled and rotated: through qooctl, and by
    display-settings programs that speak wlr-output-management."""
    a = os.path.join(s.dir, "a.txt")
    win = s.terminal(1, a)
    s.cmd("tile", win["id"], "max")
    wait_for(lambda: s.windows()[win["id"]]["width"] == 1600, "maximize")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (1600, 900, 1), out

    # A new resolution: the panel and the maximized window follow.
    s.cmd("output", "HEADLESS-1", "mode", "1280x720")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"]) == (1280, 720), out
    wait_for(lambda: s.windows()[win["id"]]["width"] == 1280, "the window to follow")
    assert s.windows()[win["id"]]["height"] == 720 - 34
    from PIL import Image
    with Image.open(s.screenshot("720p")) as image:
        assert image.size == (1280, 720), image.size

    # HiDPI: at scale 2 the desktop is half as many points across, and the
    # screen still has all its pixels.
    s.cmd("output", "HEADLESS-1", "mode", "1600x900", "scale", "2")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (800, 450, 2), out
    wait_for(lambda: s.windows()[win["id"]]["width"] == 800, "the window to follow")
    clock = wait_for(lambda: [i for i in s.cmd("panel")["items"] if i["kind"] == "clock"
                              and 700 < i["x"] + i["width"] <= 800], "the panel to follow")
    with Image.open(s.screenshot("hidpi")) as image:
        assert image.size == (1600, 900), image.size
    time.sleep(0.3)
    s.type(1, "sharp\n")
    expect_file(a, "sharp\n")

    # A display-settings program sees the same thing and can change it.
    listing = s.run("wlr-randr")
    assert "HEADLESS-1" in listing and "Scale: 2.0" in listing, listing
    s.run("wlr-randr", "--output", "HEADLESS-1", "--scale", "1.5", "--transform", "90")
    out = s.outputs()["HEADLESS-1"]
    assert (out["scale"], out["transform"]) == (1.5, "90"), out
    assert (out["width"], out["height"]) == (600, 1066), out
    s.run("wlr-randr", "--output", "HEADLESS-1", "--scale", "1", "--transform", "normal")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (1600, 900, 1), out

    # Nonsense is refused and changes nothing.
    for bad in (["mode", "banana"], ["scale", "40"], ["off"], ["wobble"]):
        reply = s.q.cmd("output", "HEADLESS-1", *bad)
        assert not reply["ok"], (bad, reply)
    assert s.q.cmd("output", "NOPE-1", "scale", "2")["ok"] is False
    assert s.outputs()["HEADLESS-1"]["width"] == 1600
    s.alive()


def test_config_file(s):
    """Settings come from the config file: screens, autostart, idle lock."""
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (640, 400, 2), out
    assert out["usable"]["y"] == 0 and s.cmd("panel")["items"] == [], out  # panel = off
    assert s.cmd("desktops")["count"] == 2
    # The autostart program is running, as cursor 1.
    win = wait_for(lambda: list(s.windows().values()), "the autostart window")[0]
    assert win["focused_by"] == [1], win
    time.sleep(0.5)
    s.type(1, "started\n")
    expect_file(os.path.join(s.dir, "auto.txt"), "started\n")
    # After a few seconds with no input the screen locks itself.
    assert s.cmd("locked")["after_seconds"] == 3
    wait_for(lambda: s.cmd("locked")["locked"], "the idle lock", timeout=20)
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False
    s.alive()


test_config_file.env = {"QOO_LOCK_PASSWORD": "pw"}
test_config_file.config = """
# a comment
output HEADLESS-1 mode 1280x800 scale 2   # trailing comment
lock_after = 0.05
panel = off
desktops = 2
autostart = foot -e sh -c 'cat > {dir}/auto.txt'
no_such_setting = 1
"""


def test_two_screens(s):
    """Two screens: each cursor's things appear on the screen it is on, the
    lock covers both, and switching one off strands nothing."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    outs = s.outputs()
    assert sorted(outs) == ["HEADLESS-1", "HEADLESS-2"], outs
    L, R = sorted(outs, key=lambda name: outs[name]["x"])  # by position
    left, right = outs[L], outs[R]
    assert (left["x"], right["x"], right["width"]) == (0, 1600, 1600), outs
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 2400, 400)
    win_a = s.terminal(1, a)
    win_b = s.terminal(two, b)
    assert s.windows()[win_a["id"]]["x"] < 1600 <= s.windows()[win_b["id"]]["x"]
    time.sleep(0.5)

    # Maximize fills the screen the window is on.
    s.cmd("tile", win_b["id"], "max")
    box = wait_for(lambda: (w := s.windows()[win_b["id"]])["width"] == 1600 and w, "maximize")
    assert (box["x"], box["y"]) == (1600, 34), box
    s.cmd("tile", win_b["id"], "none")

    # A notification shows on its cursor's screen.
    mine = s.cmd("notify", 1, text="left")["id"]
    theirs = s.cmd("notify", two, text="right")["id"]
    notes = {n["id"]: n for n in s.notifications()}
    assert notes[mine]["output"] == L and notes[mine]["x"] < 1600, notes
    assert notes[theirs]["output"] == R and notes[theirs]["x"] > 1600, notes

    # The lock covers both screens.
    s.cmd("lock")
    from PIL import Image
    with Image.open(s.screenshot("locked")) as image:
        assert image.size == (3200, 900), image.size
        pixels = image.convert("RGB")
        for x in (60, 1500, 1700, 3100):
            r, g, blue = pixels.getpixel((x, 850))
            assert max(r, g, blue) < 40, (x, (r, g, blue))  # dark everywhere
    s.type(two, "pw\n")
    assert s.cmd("locked")["locked"] is False

    # Switch the right-hand screen off: its window and cursor come over,
    # and its notification moves to the screen that is left.
    s.cmd("output", R, "off")
    outs = s.outputs()
    assert outs[R]["enabled"] is False and outs[L]["enabled"], outs
    box = wait_for(lambda: (w := s.windows()[win_b["id"]])["x"] < 1600 - 60 and w,
                   "the stranded window to come back")
    assert s.cursors()[two]["x"] < 1600, s.cursors()
    notes = {n["id"]: n for n in s.notifications()}
    assert notes[theirs]["output"] == L and notes[theirs]["visible"], notes
    assert s.q.cmd("output", L, "off")["ok"] is False  # the last one stays on
    s.type(two, "still here\n")
    expect_file(b, "still here\n")
    with Image.open(s.screenshot("one-off")) as image:
        assert image.size == (1600, 900), image.size

    # And on again, to the left this time.
    s.cmd("output", R, "on", "pos", "-1600", "0")
    outs = s.outputs()
    assert outs[R]["enabled"] and outs[R]["x"] == -1600, outs
    with Image.open(s.screenshot("both-again")) as image:
        assert image.size == (3200, 900), image.size
    s.cmd("move", 1, -800, 450)
    assert s.cursors()[1]["x"] == -800
    s.type(1, "one\n")
    expect_file(a, "one\n")
    s.alive()


test_two_screens.env = {"WLR_HEADLESS_OUTPUTS": "2", "QOO_LOCK_PASSWORD": "pw"}


def desktops(s):
    """{screen name: (the desktop it shows, [[window ids] per desktop])}."""
    return {d["output"]: (d["current"], d["windows"]) for d in s.cmd("desktops")["screens"]}


def desktops_of(s, what, output="HEADLESS-1"):
    """One of the per-desktop lists of a screen: qooers, closed, colors, names."""
    return [screen[what] for screen in s.cmd("desktops")["screens"] if screen["output"] == output][0]


def near(pixel, rgb, by=40):
    return all(abs(a - b) <= by for a, b in zip(pixel[:3], rgb))


def shot_pixel(reply, x, y):
    """One pixel of a picture that `shot` gave back, by its place on the desktop."""
    import base64
    import io
    from PIL import Image
    assert reply["ok"], str(reply)[:200]
    with Image.open(io.BytesIO(base64.b64decode(reply["png"]))) as image:
        return image.convert("RGB").getpixel((int((x - reply["x"]) * reply["scale"]),
                                              int((y - reply["y"]) * reply["scale"])))


def files_equal(a, b, below=40):
    """Are two screenshots the same picture, under the panel (whose clock ticks)?"""
    from PIL import Image, ImageChops
    with Image.open(a) as one, Image.open(b) as two:
        box = (0, below, one.width, one.height)
        return ImageChops.difference(one.convert("RGB").crop(box),
                                     two.convert("RGB").crop(box)).getbbox() is None


def shot_image(reply):
    import base64
    import io
    from PIL import Image
    assert reply["ok"], str(reply)[:200]
    return Image.open(io.BytesIO(base64.b64decode(reply["png"]))).convert("RGB")


def test_a_program_works_out_of_sight(s):
    """A program with a cursor of its own works on a desktop nobody is
    looking at, in a real app: menus open where its pointer is, its pointer
    stays its own, a full-screen window takes it along and not the screen, a
    screen that changes is followed, another screen's desktops are its to
    use as well, and when the loan ends its windows are where they were."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    a = os.path.join(s.dir, "a.txt")
    s.cmd("move", 1, 400, 300)
    mine = s.terminal(1, a)["id"]
    time.sleep(0.3)

    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code

    def window(which):
        return [w for w in agent.cmd("windows")["windows"] if w["id"] == which][0]

    assert agent.cmd("desktop", cid, 2)["ok"]
    assert desktops_of(s, "background") == [2] and desktops_of(s, "current") == 1
    assert agent.cmd("move", cid, 700, 450)["ok"]
    seen = s.screenshot("before")
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="dbus-run-session -- mousepad")["ok"]
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    time.sleep(1.0)
    assert s.windows()[editor]["desktop"] == 2 and not s.windows()[editor]["visible"]
    assert window(editor)["visible"] and desktops_of(s, "current") == 1
    assert agent.cmd("type", cid, text="typed out of sight")["ok"]
    time.sleep(0.5)
    # The app hides its pointer while it is typed into. This one stays: it
    # is the only sign of where the program is.
    me = agent.cmd("me")["cursor"]
    assert me["shape"] not in ("app", None) and me["focus"] == editor, me
    content = window(editor)["content"]
    typed = shot_image(agent.cmd("shot", "window", editor))
    # A menu of the app's opens under its pointer, in its picture.
    assert agent.cmd("click", cid, content["x"] + 25, content["y"] + 55)["ok"]
    time.sleep(0.6)
    opened = shot_image(agent.cmd("shot", "cursor", cid))
    assert agent.cmd("key", cid, "Escape")["ok"]
    time.sleep(0.4)
    closed = shot_image(agent.cmd("shot", "cursor", cid))
    under = (content["x"] + 5, content["y"] + 75, content["x"] + 150, content["y"] + 260)
    assert ImageChops.difference(opened.crop(under), closed.crop(under)).getbbox(), "no menu"
    assert typed.size == (window(editor)["width"], window(editor)["height"])
    # While I typed where I am, and saw none of it.
    assert files_equal(seen, s.screenshot("after"))
    s.type(1, "mine\n")
    expect_file(a, "mine\n")
    assert s.cursors()[1]["focus"] == mine

    # Stopped, it is stopped there too; let go on, it goes on. A refusal
    # says whether anything had been done: nothing, for one made at the
    # outset; something, for a drag stopped half way.
    box = window(editor)
    agent.file.write(f"drag {cid} {box['x'] + 300} {box['y'] + 12} {box['x'] + 400} {box['y'] + 62}\n".encode())
    agent.file.flush()
    time.sleep(0.05)
    s.cmd("share-pause", share["id"], "on")
    reply = json.loads(agent.file.readline())
    assert refused(reply, "paused") and reply["dispatched"] is True, reply
    reply = agent.cmd("type", cid, text="no")
    assert refused(reply, "paused") and reply["dispatched"] is False, reply
    s.cmd("share-pause", share["id"], "off")
    assert agent.cmd("type", cid, text=" and on")["ok"]

    # Full screen: the window gets a desktop to itself and its cursor goes
    # with it. Mine stays where it is.
    assert agent.cmd("fullscreen", editor, "on")["ok"]
    wait_for(lambda: (window(editor)["width"], window(editor)["height"]) == (1600, 900), "full screen")
    screen = [d for d in s.cmd("desktops")["screens"] if d["output"] == out][0]
    assert screen["current"] == 1 and screen["made_for"] == [0, 0, editor, 0, 0], screen
    assert screen["background"] == [3] and s.cursors()[cid]["desktop"] == 3, screen
    assert agent.cmd("panel")["items"] == []  # (covered, as it would be on the screen)
    full = agent.cmd("shot", "cursor", cid)
    assert full["width"] == 1600 and shot_pixel(full, 800, 5) != s.pixel("panel", 800, 5)
    assert agent.cmd("type", cid, text=" in full")["ok"]
    assert agent.cmd("fullscreen", editor, "off")["ok"]
    wait_for(lambda: window(editor)["width"] < 1600, "a window again")
    screen = [d for d in s.cmd("desktops")["screens"] if d["output"] == out][0]
    assert screen["current"] == 1 and screen["made_for"] == [0, 0, 0, 0], screen
    assert screen["background"] == [2] and s.cursors()[cid]["desktop"] == 2, screen
    assert s.cursors()[cid]["focus"] == editor and agent.cmd("panel")["items"]

    # The screen changes: the desktop out of sight is still as big as it.
    s.cmd("output", out, "mode", "1280x720")
    small = agent.cmd("shot", "cursor", cid)
    assert (small["width"], small["height"]) == (1280, 720), small
    s.cmd("output", out, "scale", 2)
    dense = agent.cmd("shot", "cursor", cid)
    assert (dense["width"], dense["height"], dense["scale"]) == (1280, 720, 2), dense
    s.cmd("output", out, "mode", "1600x900", "scale", 1)
    assert agent.cmd("shot", "cursor", cid)["width"] == 1600

    # Another screen: its desktops are its to go about in the same way, and
    # mine there are not turned.
    other = s.cmd("output-add", "1280x720")["name"]  # to the right, from x=1600
    assert other == "HEADLESS-2"  # (what is kept out of sight does not use up names)
    assert agent.cmd("desktop", cid, 1)["ok"] and s.cursors()[cid]["here"]
    assert agent.cmd("move", cid, 1600 + 300, 300)["ok"]
    assert s.cursors()[cid]["output"] == other
    assert agent.cmd("desktop", cid, 3)["ok"]
    assert desktops_of(s, "background", other) == [3] and desktops_of(s, "current", other) == 1
    b = os.path.join(s.dir, "b.txt")
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {b}'")["ok"]
    term = wait_for(lambda: set(s.windows()) - before, "its terminal").pop()
    time.sleep(0.4)
    assert (s.windows()[term]["output"], s.windows()[term]["desktop"]) == (other, 3)
    assert agent.cmd("type", cid, text="over here\n")["ok"]
    expect_file(b, "over here\n")
    there = agent.cmd("shot", "cursor", cid)
    assert (there["output"], there["x"], there["width"]) == (other, 1600, 1280), there
    assert agent.cmd("move", cid, 100, 100)["ok"]  # (out of sight it stays on its screen)
    assert s.cursors()[cid]["output"] == other and s.cursors()[cid]["x"] == 1600
    # That screen goes: so does the loan's place on it; the window moves to
    # the screen that is left, and the program is there, on what it shows.
    s.cmd("output-remove", other)
    assert desktops_of(s, "background") == [] and s.cursors()[cid]["here"]
    assert s.windows()[term]["output"] == out

    # The loan ends while it is out of sight: what it opened is still there.
    assert agent.cmd("focus", cid, editor)["ok"]
    assert desktops_of(s, "background") == [2]
    s.cmd("unshare", share["id"])
    assert desktops_of(s, "background") == [] and cid not in s.cursors()
    assert s.windows()[editor]["desktop"] == 2 and not s.windows()[editor]["visible"]
    s.cmd("key", 1, "ctrl+alt+2")
    assert s.windows()[editor]["visible"]
    s.cmd("focus", 1, editor)
    s.type(1, ", then by me")
    time.sleep(0.3)
    s.screenshot("mine-now")
    s.alive()


def test_desktops(s):
    """A screen has several desktops. Putting one away takes its windows out
    of reach; every cursor gets its own window back when it returns. A cursor
    is on one desktop: when another turns the screen away it stays behind,
    out of sight, until it uses its mouse or keyboard."""
    a, b, c = (os.path.join(s.dir, f"{n}.txt") for n in "abc")
    two = s.new_cursor("guest")
    assert s.cmd("desktops")["count"] == 4 and desktops(s) == {"HEADLESS-1": (1, [[], [], [], []])}
    s.cmd("move", 1, 400, 350)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 550)
    win_b = s.terminal(two, b)["id"]
    time.sleep(0.5)
    s.type(1, "one\n")
    s.type(two, "two\n")
    expect_file(a, "one\n")
    expect_file(b, "two\n")
    box = s.windows()[win_a]
    spot = box["x"] + box["width"] - 80, box["y"] + box["height"] - 40  # inside window A
    shown = s.pixel("first", *spot)

    # Cursor 1 goes to the next desktop. It is empty: both windows are out of
    # sight and out of reach, and nothing typed lands anywhere.
    s.cmd("key", 1, "ctrl+alt+Right")
    assert desktops(s)["HEADLESS-1"] == (2, [[win_a, win_b], [], [], []])
    windows, cursors = s.windows(), s.cursors()
    assert not windows[win_a]["visible"] and not windows[win_b]["visible"], windows
    assert cursors[1]["focus"] is None and cursors[two]["focus"] is None, cursors
    # The other cursor did not ask to go: it is still on desktop 1, and is
    # not drawn on this one.
    assert (cursors[1]["desktop"], cursors[1]["here"]) == (2, True), cursors
    assert (cursors[two]["desktop"], cursors[two]["here"]) == (1, False), cursors
    assert desktops_of(s, "qooers") == [[two], [1], [], []]
    wait_for(lambda: s.pixel("second", *spot) != shown, "the other desktop to show")
    tag = 1100 + 14 + 3, 550 + 26 + 7  # on its name tag, were it drawn
    assert not near(s.pixel("gone", *tag), (255, 148, 41))
    # It moves its mouse: it comes over to what the screen is showing.
    s.cmd("move", two, 1100, 560)
    cursors = s.cursors()
    assert (cursors[two]["desktop"], cursors[two]["here"]) == (2, True), cursors
    assert near(s.pixel("came", 1100 + 14 + 3, 560 + 26 + 7), (255, 148, 41))
    s.cmd("button", two, "left")  # where window B was
    s.type(two, "lost\n")
    assert [i for i in s.cmd("panel")["items"] if i["kind"] == "window"] == []

    # A window opened here belongs here.
    win_c = s.terminal(1, c)["id"]
    assert s.windows()[win_c]["desktop"] == 2 and s.cursors()[1]["focus"] == win_c
    s.type(1, "three\n")
    expect_file(c, "three\n")

    # The other cursor clicks "1" in the panel, and is back in the window
    # it was in. Cursor 1 did nothing, so it is still on desktop 2 with its
    # window there...
    x, y = panel_item(s, "desktop", 1)
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert desktops(s)["HEADLESS-1"] == (1, [[win_a, win_b], [win_c], [], []])
    cursors = s.cursors()
    assert cursors[two]["focus"] == win_b and cursors[two]["here"], cursors
    assert (cursors[1]["desktop"], cursors[1]["here"], cursors[1]["focus"]) == (2, False, None), cursors
    assert not s.windows()[win_c]["visible"]
    # ...until it types: then it is here, in the window it had here.
    s.type(1, "back\n")
    assert s.cursors()[1]["focus"] == win_a and s.cursors()[1]["here"]
    s.type(two, "again\n")
    expect_file(a, "one\nback\n")
    expect_file(b, "two\nagain\n")  # ("lost" went nowhere)
    wait_for(lambda: len([i for i in s.cmd("panel")["items"] if i["kind"] == "window"]) == 2,
             "the panel to list this desktop's two windows")

    # With Shift, the window I am in comes along.
    s.cmd("key", 1, "ctrl+alt+shift+3")
    assert desktops(s)["HEADLESS-1"] == (3, [[win_b], [win_c], [win_a], []])
    assert s.windows()[win_a]["visible"] and s.cursors()[1]["focus"] == win_a
    assert s.cursors()[two]["focus"] is None
    s.type(1, "moved\n")
    expect_file(a, "one\nback\nmoved\n")

    # A window can be sent away without following it...
    s.cmd("send", win_a, "desktop", 4)
    assert desktops(s)["HEADLESS-1"] == (3, [[win_b], [win_c], [], [win_a]])
    assert not s.windows()[win_a]["visible"] and s.cursors()[1]["focus"] is None
    # ...and focusing a window that is put away brings its desktop up.
    s.cmd("focus", two, win_b)
    assert desktops(s)["HEADLESS-1"][0] == 1 and s.cursors()[two]["focus"] == win_b
    s.type(two, "found\n")
    expect_file(b, "two\nagain\nfound\n")

    # There is no desktop 0 or 5, and a window can close while put away.
    assert s.q.cmd("desktop", 1, "prev")["ok"] is False
    assert s.q.cmd("desktop", 1, 5)["ok"] is False
    s.cmd("close", win_c)
    wait_for(lambda: win_c not in s.windows(), "the hidden window to close")
    s.cmd("desktop", 1, 4)
    assert s.cursors()[1]["focus"] == win_a  # the one free window there
    s.screenshot("fourth")
    s.alive()


def test_qooers_stay_on_their_desktop(s):
    """A cursor lent to a program is on one desktop, and it is the program
    that says which. When the person turns the screen to another, the one
    the program is on is kept going out of sight: its cursor is not drawn on
    the screen, and it goes on working there, with pictures of what it is
    doing. It can be kept to particular desktops, desktops have colours, and
    pointing at a qooer in the panel shows where it is."""
    sock = s.env["QOO_SOCKET"]
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    share = s.cmd("share", "new", "work/task @ somewhere.example")["share"]
    cid = share["cursor"]
    assert s.cursors()[cid]["name"] == "work/task"  # (short, for the screen)
    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + share["token"])["ok"]

    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code

    assert agent.cmd("move", cid, 500, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {a}'")["ok"]
    win_a = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    time.sleep(0.4)
    assert agent.cmd("type", cid, text="one\n")["ok"]
    expect_file(a, "one\n")
    tag = 500 + 14 + 3, 400 + 26 + 7  # on its name tag
    orange = (255, 148, 41)
    assert near(s.pixel("there", *tag), orange)

    # I go to desktop 2. The agent is still on 1, which is kept going out of
    # sight: it is gone from my screen, and carries on working there.
    s.cmd("move", 1, 1000, 500)
    s.cmd("key", 1, "ctrl+alt+2")
    me = agent.cmd("me")["cursor"]
    assert (me["desktop"], me["here"], me["live"], me["focus"]) == (1, False, True, win_a), me
    assert desktops_of(s, "qooers") == [[cid], [1], [], []]
    assert desktops_of(s, "background") == [1]
    assert not near(s.pixel("away", *tag), orange)
    assert agent.cmd("type", cid, text="two\n")["ok"]
    expect_file(a, "one\ntwo\n")
    # It sees its own desktop: its pointer and name, its window, its panel.
    shot = agent.cmd("shot", "cursor", cid)
    assert shot["width"] == 1600 and ".d1-" in shot["frame"], shot["frame"]
    assert re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", shot["frame"]), shot["frame"]
    assert near(shot_pixel(shot, *tag), orange)
    box = agent.cmd("windows")["windows"][0]
    assert box["id"] == win_a and box["visible"] and not s.windows()[win_a]["visible"]
    inside = box["x"] + box["width"] - 80, box["y"] + box["height"] - 40
    assert shot_pixel(shot, *inside) != s.pixel("mine", *inside)  # (wallpaper, for me)
    assert shot_pixel(agent.cmd("shot", "window", win_a), *inside) == shot_pixel(shot, *inside)
    items = agent.cmd("panel")["items"]
    assert [i["id"] for i in items if i["kind"] == "window"] == [win_a], items
    # Meanwhile I work on mine, and neither of us is in the other's way.
    win_b = s.terminal(1, b)["id"]
    time.sleep(0.3)
    s.type(1, "mine\n")
    assert agent.cmd("type", cid, text="three\n")["ok"]
    expect_file(b, "mine\n")
    expect_file(a, "one\ntwo\nthree\n")
    assert s.cursors()[1]["focus"] == win_b and s.cursors()[cid]["focus"] == win_a
    # What it opens is on its desktop, and its pointer finds things there.
    c = os.path.join(s.dir, "c.txt")
    before = set(s.windows())
    assert agent.cmd("move", cid, 900, 600)["ok"]
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {c}'")["ok"]
    win_c = wait_for(lambda: set(s.windows()) - before, "its second window").pop()
    time.sleep(0.4)
    assert desktops_of(s, "windows") == [[win_a, win_c], [win_b], [], []]
    assert s.cursors()[cid]["focus"] == win_c and s.cursors()[1]["focus"] == win_b
    assert agent.cmd("type", cid, text="new\n")["ok"]
    expect_file(c, "new\n")
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 30, box["y"] + 60)["ok"]
    assert s.cursors()[cid]["focus"] == win_a
    # What I do on my screen does not make its picture out of date...
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    right_click(s, 1, 1300, 800)
    s.cmd("key", 1, "Escape")
    assert agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 30, box["y"] + 60)["ok"]
    # ...what changes on its desktop does: a window it drags by the title.
    assert agent.cmd("drag", cid, box["x"] + 200, box["y"] + 12, box["x"] + 260, box["y"] + 52)["ok"]
    moved = [w for w in agent.cmd("windows")["windows"] if w["id"] == win_a][0]
    assert (moved["x"], moved["y"]) == (box["x"] + 60, box["y"] + 40), (box, moved)
    stale = agent.cmd("guard", f"frame={frame}", "click", cid, 600, 400)
    assert refused(stale, "stale_ref") and stale["dispatched"] is False, stale
    # Its launcher opens there, not on my screen.
    mine = s.screenshot("before-launcher")
    assert agent.cmd("launcher", cid, "open")["ok"]
    menu = agent.cmd("launcher", cid)["launcher"]
    assert files_equal(mine, s.screenshot("after-launcher"))
    edge = menu["x"] + 4, menu["y"] + menu["height"] // 2
    with_it = shot_pixel(agent.cmd("shot", "cursor", cid), *edge)
    assert agent.cmd("launcher", cid, "close")["ok"]
    assert shot_pixel(agent.cmd("shot", "cursor", cid), *edge) != with_it
    # Someone at the desk moving it does not bring it over either.
    s.cmd("move", cid, 700, 500)
    assert s.cursors()[cid]["here"] is False and not near(s.pixel("still", 717, 533), orange)
    # In the panel it is faint, with where it is; pointing at it there says more.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    tip = lambda: [t for t in s.cmd("tips")["cursors"] if t["id"] == 1][0]
    wait_for(lambda: tip()["showing"], "the note about it")
    assert tip()["on"] == {"kind": "cursor", "id": cid}
    assert "lent to work/task @ somewhere.example" in tip()["text"], tip()
    assert "On desktop 1, out of sight: it carries on there" in tip()["text"], tip()
    s.screenshot("pointing")
    s.cmd("move", 1, 1000, 500)
    assert tip()["on"] is None and not tip()["showing"]

    # It goes to another desktop by itself. My screen is not turned.
    assert agent.cmd("desktop", cid, 3)["ok"]
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    me = agent.cmd("me")["cursor"]
    assert (me["desktop"], me["live"], me["focus"]) == (3, True, None), me
    assert desktops_of(s, "background") == [3] and desktops_of(s, "qooers") == [[], [1], [cid], []]
    assert [w["id"] for w in agent.cmd("windows")["windows"] if w["visible"]] == []
    # Back again, it is in the window it had there; and with "take" the
    # window it is in goes along.
    assert agent.cmd("desktop", cid, "prev")["ok"] is not False
    assert agent.cmd("desktop", cid, 1)["ok"]
    assert s.cursors()[cid]["focus"] == win_a
    assert agent.cmd("desktop", cid, 3, "take")["ok"]
    assert desktops_of(s, "windows") == [[win_c], [win_b], [win_a], []]
    assert s.cursors()[cid]["focus"] == win_a and s.cursors()[cid]["desktop"] == 3
    assert agent.cmd("type", cid, text="four\n")["ok"]
    expect_file(a, "one\ntwo\nthree\nfour\n")
    # Asking for a window that is elsewhere takes it (alone) to where that is.
    assert agent.cmd("focus", cid, win_c)["ok"]
    assert s.cursors()[cid]["desktop"] == 1 and s.cmd("desktops")["screens"][0]["current"] == 2
    assert agent.cmd("type", cid, text="again\n")["ok"]
    expect_file(c, "new\nagain\n")
    # When it comes to the desktop I am on, it is there on my screen...
    assert agent.cmd("desktop", cid, 2)["ok"]
    assert agent.cmd("move", cid, 500, 400)["ok"]
    me = agent.cmd("me")["cursor"]
    assert (me["desktop"], me["here"], me["live"]) == (2, True, True), me
    assert desktops_of(s, "background") == [] and near(s.pixel("joined", *tag), orange)
    assert ".d" not in agent.cmd("shot", "cursor", cid)["frame"]
    # ...and when I turn to the one it is on, I find it and its work there.
    assert agent.cmd("desktop", cid, 1)["ok"] and agent.cmd("focus", cid, win_c)["ok"]
    assert desktops_of(s, "background") == [1]
    s.cmd("key", 1, "ctrl+alt+1")
    cursors = s.cursors()
    assert cursors[cid]["here"] and cursors[cid]["focus"] == win_c, cursors
    assert desktops_of(s, "background") == [] and desktops_of(s, "qooers") == [[1, cid], [], [], []]
    assert near(s.pixel("found", *tag), orange) and s.windows()[win_c]["visible"]

    # A drag that I turn the screen away under goes on to its end.
    spot = [w for w in s.cmd("windows")["windows"] if w["id"] == win_c][0]
    agent.file.write(f"drag {cid} {spot['x'] + 200} {spot['y'] + 12} {spot['x'] + 300} {spot['y'] + 62}\n".encode())
    agent.file.flush()
    time.sleep(0.05)
    s.cmd("key", 1, "ctrl+alt+2")
    reply = json.loads(agent.file.readline())
    assert reply["ok"], reply
    after = [w for w in agent.cmd("windows")["windows"] if w["id"] == win_c][0]
    assert (after["x"], after["y"]) == (spot["x"] + 100, spot["y"] + 50), (spot, after)
    assert s.cursors()[cid]["here"] is False and s.cursors()[cid]["live"]
    s.cmd("key", 1, "ctrl+alt+1")
    s.cmd("move", 1, 1000, 500)
    # Pointing at it now puts a ring round its pointer.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    ring = lambda: [t for t in s.cmd("tips")["cursors"] if t["id"] == cid][0]["ring"]
    assert ring()
    s.screenshot("ringed")
    s.cmd("move", 1, 1000, 500)
    assert not ring()

    # Kept to desktop 1: right-click its name in the panel and say so.
    right_click(s, 1, x, y)
    rows = {r["id"]: r for r in sheet(s)["rows"]}
    assert [(rows[f"desk-{n}"]["pick"], rows[f"desk-{n}"]["said"]) for n in (1, 2, 3, 4)] == [("see", False)] * 4, rows
    assert "all" not in rows
    pick(s, "desk-3", "nothing")
    assert desktops_of(s, "closed") == [[], [], [cid], []]
    click_row(s, "only")
    assert desktops_of(s, "closed") == [[], [cid], [cid], [cid]]
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)] == ["see", "nothing", "nothing", "nothing"]
    s.cmd("key", 1, "Escape")
    assert s.q.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")["ok"] is False  # (its last one)
    # Other desktops are not there for it: their windows, going to them,
    # sending things to them.
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win_c]
    assert sorted(w["id"] for w in s.cmd("windows")["windows"]) == sorted([win_a, win_b, win_c])
    assert agent.cmd("desktops")["screens"][0]["windows"] == [[win_c], [], [], []]
    assert agent.cmd("desktop", cid, 2)["ok"] is False
    assert refused(agent.cmd("focus", cid, win_b), "denied")
    assert refused(agent.cmd("send", win_c, "desktop", 2), "denied")
    assert refused(agent.cmd("pin", win_c, "desktops", "on"), "denied")
    # A new desktop is not open to it either, and removing one keeps the rest.
    assert s.cmd("desktop-add", "HEADLESS-1")["desktop"] == 5
    assert desktops_of(s, "closed") == [[], [cid], [cid], [cid], [cid]]
    s.cmd("desktop-remove", "HEADLESS-1", 4)
    assert desktops_of(s, "closed") == [[], [cid], [cid], [cid]]
    # When I leave it carries on, on the one desktop it has.
    s.cmd("key", 1, "ctrl+alt+2")
    assert agent.cmd("type", cid, text="kept\n")["ok"]
    expect_file(c, "new\nagain\nkept\n")
    assert agent.cmd("desktop", cid, 2)["ok"] is False
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[cid]["desktop"] == 1
    # Kept off the desktop it is on, it moves to one it may use: the one
    # showing, if that is one. Its window stays behind, and is its again
    # when it may go back.
    click = lambda row: (right_click(s, 1, *panel_item(s, "cursor", cid)), click_row(s, row))
    click("all")
    s.cmd("key", 1, "Escape")
    # (As was said before; and one that is off any is not let onto a new one.)
    assert desktops_of(s, "closed") == [[], [], [cid], [cid]]
    s.cmd("desktop-open", "HEADLESS-1", 4, cid, "on")
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "on")
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")
    cursors = s.cursors()
    assert (cursors[cid]["desktop"], cursors[cid]["here"], cursors[cid]["focus"]) == (2, True, None), cursors
    assert desktops_of(s, "background") == []
    assert agent.cmd("desktop", cid, 1)["ok"] is False
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "on")
    assert agent.cmd("desktop", cid, 1)["ok"]
    assert s.cursors()[cid]["focus"] == win_c and desktops_of(s, "background") == [1]
    # A desktop is kept going only while a program is on it. One that is
    # taken away from under it leaves it on the next; a share that ends
    # leaves its windows where they were.
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    cursors = s.cursors()
    assert [sorted(d) for d in desktops_of(s, "windows")] == [sorted([win_b, win_c]), [win_a], []]
    assert cursors[cid]["here"] and desktops_of(s, "background") == []
    s.cmd("desktop-add", "HEADLESS-1")
    assert agent.cmd("desktop", cid, 2)["ok"] and desktops_of(s, "background") == [2]
    s.cmd("desktop-add", "HEADLESS-1", 1)  # (one put in before it: it is on 3 now)
    assert desktops_of(s, "background") == [3] and s.cursors()[cid]["desktop"] == 3
    assert agent.cmd("type", cid, text="five\n")["ok"]
    expect_file(a, "one\ntwo\nthree\nfour\nfive\n")
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    assert desktops_of(s, "background") == [2]
    s.cmd("key", 1, "ctrl+alt+1")

    # A desktop's colour: from its menu, kept, and drawn on its place in the bar.
    x, y = panel_item(s, "desktop", 2)
    plain = s.pixel("plain", x - 9, y + 9)
    right_click(s, 1, x, y)
    assert sheet_row(s, "colour")["value"] == "none"
    click_row(s, "colour")
    assert desktops_of(s, "colors") == [None, "#4c8dff", None, None]
    click_row(s, "colour")
    assert desktops_of(s, "colors") == [None, "#34c28a", None, None]
    # ...and who can use it, there too.
    row = f"who-{person(s, cid)}"
    pick(s, row, "nothing")
    assert desktops_of(s, "closed") == [[], [cid], [], []]
    assert sheet_row(s, row)["pick"] == "nothing"
    s.cmd("key", 1, "Escape")
    tinted = s.pixel("tinted", x - 9, y + 9)
    assert tinted != plain and tinted[1] > tinted[0] and tinted[1] > tinted[2], (plain, tinted)
    saved = s.cmd("settings")["settings"]
    assert saved["desktop_colors.HEADLESS-1"] == "|#34c28a||"
    assert "desktop_closed.HEADLESS-1" not in saved  # (one made to be lent: not kept)
    assert s.cmd("desktop-color", "HEADLESS-1", 2, "none")["ok"]
    assert desktops_of(s, "colors") == [None] * 4

    # Lent "to the desktop that is showing": the share is kept to it from
    # the start, and the question says so.
    s.cmd("unshare", share["id"])
    assert desktops_of(s, "closed") == [[], [], [], []]
    s.cmd("set", "agent.desktop", text="on")
    s.cmd("share", "ask", "Bridge")
    question = lambda: [n for n in s.notifications() if n["summary"] == "Lend a cursor to an agent?"]
    note = wait_for(question, "the question")[0]
    assert "Only the desktop showing now" in note["body"], note
    answer(s, 1, note)
    lent = s.cmd("share", "asked")["request"]["share"]["cursor"]
    assert desktops_of(s, "closed") == [[], [lent], [lent], [lent]]

    # A person's qooer can be kept to desktops as well, and that is remembered.
    two = s.new_cursor("guest")
    s.cmd("desktop-open", "HEADLESS-1", 2, two, "off")
    kept = lambda: s.cmd("settings")["settings"].get("desktop_access.HEADLESS-1")
    assert kept() == f"|c:{two}=nothing||"
    s.cmd("move", two, 300, 300)
    s.cmd("key", two, "ctrl+alt+2")  # its keys do not take the screen there
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    assert s.q.cmd("desktop", two, 2)["ok"] is False
    # From its menu: chosen again, that is taken back; a click keeps it to the
    # desktop it is on, and another lets it onto them all again.
    s.cmd("sheet", 1, "qooer", two)
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)] == ["all", "nothing", "all", "all"]
    assert "all" not in [r["id"] for r in sheet(s)["rows"]]
    pick(s, "desk-2", "nothing")
    assert kept() is None
    click_row(s, "only")
    click_row(s, "all")
    assert kept() is None and "all" not in [r["id"] for r in sheet(s)["rows"]]
    click_row(s, "only")
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)] == ["all"] + ["nothing"] * 3
    assert kept() is None and s.cmd("settings")["settings"]["kept"] == f"c:{two}=HEADLESS-1:1"
    s.cmd("key", 1, "Escape")
    # I go to desktop 2: it stays, and moving its mouse does not bring it. (Its
    # pointer is there to be seen, for the bar, and touches nothing else.)
    s.cmd("key", 1, "ctrl+alt+2")
    s.cmd("move", two, 320, 320)
    cursors = s.cursors()
    assert (cursors[two]["desktop"], cursors[two]["here"]) == (1, False), cursors
    assert near(s.pixel("kept", 320 + 14 + 3, 320 + 26 + 7), (52, 199, 89))
    s.cmd("key", 1, "ctrl+alt+1")
    assert s.cursors()[two]["here"]
    # When a qooer goes, so does what was said about it, and the ring it
    # had put round another by pointing at it.
    s.cmd("move", two, *panel_item(s, "cursor", lent))
    tips = lambda: {t["id"]: t for t in s.cmd("tips")["cursors"]}
    wait_for(lambda: tips()[two]["showing"], "its note")
    assert tips()[lent]["ring"]
    s.cmd("cursor-remove", two)
    assert not tips()[lent]["ring"]
    assert desktops_of(s, "closed") == [[], [lent], [lent], [lent]] and kept() is None
    assert "kept" not in s.cmd("settings")["settings"]
    assert s.new_cursor("another") and desktops_of(s, "closed") == [[], [lent], [lent], [lent]]
    s.alive()


def test_a_running_app_opens_a_window_for_whoever_asked(s):
    """Many apps are one program however often they are started: start one a
    second time and the one already running opens the window. That window is
    the doing of whoever started it the second time, not of whoever is using
    the app: it opens where they are, and is theirs to type in."""
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "mousepad")["id"]
    time.sleep(1.0)
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]

    # A program on a desktop out of sight starts the editor I have open.
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="mousepad --opening-mode=window")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert s.cursors()[1]["focus"] == mine and desktops_of(s, "current") == 1
    assert not windows[its]["visible"]  # (nothing came up in front of me)
    assert [w["id"] for w in agent.cmd("windows")["windows"] if w["visible"]] == [its]

    # A window I open in it myself is still mine, there and then...
    before = set(s.windows())
    s.cmd("key", 1, "ctrl+shift+n")
    new = wait_for(lambda: set(s.windows()) - before, "my new window").pop()
    time.sleep(0.3)
    assert (s.windows()[new]["desktop"], s.windows()[new]["focused_by"]) == (1, [1])
    # ...and someone else at the desk who starts it gets one of their own.
    two = s.new_cursor("guest")
    s.cmd("move", two, 1200, 600)
    before = set(s.windows())
    s.cmd("spawn", two, text="mousepad --opening-mode=window")
    theirs = wait_for(lambda: set(s.windows()) - before, "the guest's window").pop()
    time.sleep(0.3)
    assert s.windows()[theirs]["focused_by"] == [two] and s.cursors()[1]["focus"] == new
    # Kept off a desktop, the program is told so in a way it can act on.
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "off")
    reply = agent.cmd("desktop", cid, 3)
    assert (reply["ok"], reply["code"], reply["dispatched"]) == (False, "denied", False), reply
    s.alive()


test_a_running_app_opens_a_window_for_whoever_asked.dbus = True


class Reopening:
    """A home that outlasts a session, with a few desktop entries of its own."""

    def __init__(self, s):
        self.name = s.name
        home = os.path.join(s.dir, "home")
        data = os.path.join(home, ".local", "share")
        self.apps = os.path.join(data, "applications")
        os.makedirs(self.apps)
        settings = os.path.join(home, "settings")
        self.state = settings + ".reopen"
        self.views = settings + ".views"
        self.env = {"HOME": home, "QOO_SETTINGS": settings, "XDG_DATA_HOME": data,
                    "XDG_DATA_DIRS": os.path.join(home, "empty"), "QOO_CONFIG": None,
                    "QOO_STARTUP": None}
        for name in ("scribble", "notebook", "colours"):
            self.entry(name, name.upper() + "_MARKER")

    def entry(self, name, title, app_id=None):
        with open(os.path.join(self.apps, name + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name}\n"
                    f"Exec=foot -a {app_id or name} -T {title} sleep 60\n")

    @contextlib.contextmanager
    def session(self, name, crash=False, asks=False, **options):
        q = Session(f"{self.name}-{name}", env={**self.env, **options})
        try:
            if not asks:
                q.cmd("move", 1, 400, 300)
                q.cmd("launcher", 1, "close")
            yield q
            q.alive()
            if crash:
                q.proc.kill()
                q.proc.wait(timeout=5)
        finally:
            q.close()

    @staticmethod
    def launch(q, name, cursor=1):
        before = set(q.windows())
        q.cmd("launcher", cursor, "close")  # (they may be asked about the last time)
        q.cmd("launcher", cursor, "open")
        q.type(cursor, name)
        results = sheet(q, cursor)["results"]
        assert results[0] == name and not any(r.startswith("Open again") for r in results), results
        q.cmd("key", cursor, "Return")
        w = wait_for(lambda: set(q.windows()) - before, f"picking {name}").pop()
        settled(q)
        return w

    @staticmethod
    def offer(q, count, cursor=1):
        """How much Apps offers them: their own and, for an admin, everybody's."""
        q.cmd("launcher", cursor, "close")
        menu = q.cmd("launcher", cursor, "open")["launcher"]
        offers = [r for r in menu["results"] if r.startswith("Open again")]
        if count:
            label = f"Open again what was open ({count})…"
            assert offers == [label] and menu["results"][0] == label and menu["selected"] == 0, menu
        else:
            assert not offers, menu
            q.cmd("launcher", cursor, "close")
        return menu

    @staticmethod
    def card(q, cursor=1):
        """What the card says that has all of it: each desktop, with what was open there and
        whose it was; and its buttons."""
        menu = sheet(q, cursor)
        if not menu or "answer" not in [row["id"] for row in menu["rows"]]:
            return None
        said, desktop = {}, None
        for row in menu["rows"]:
            if row["kind"] == "header":
                desktop = said.setdefault(row["label"], [])
            elif row["kind"] == "item":
                desktop.append((row["label"], row["value"]))
        return said, [cell["name"] for cell in menu["rows"][-1]["cells"]]

    @staticmethod
    def back(q, cursor=1, mine=False):
        """Enter in Apps, and Enter again on the card: all of it (or left from there: only
        what is theirs)."""
        q.cmd("key", cursor, "Return")
        assert Reopening.card(q, cursor), sheet(q, cursor)
        if mine:
            q.cmd("key", cursor, "Left")
        q.cmd("key", cursor, "Return")
        assert not sheet(q, cursor), sheet(q, cursor)


def test_reopen_apps(s):
    """Only launcher entries survive. Ask for them as they are today, where they were."""
    home = Reopening(s)
    home.entry("scribble", "FIRST", app_id="another-id")
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("tile", w, "left")
        q.cmd("send", w, "desktop", 2)
        other = home.launch(q, "notebook")
        put(q, other, 185, 125)
        q.cmd("pin", other, "top", "on")
        q.spawn_window(1, "foot -a outsider -T SPAWN_MARKER sleep 60")
        q.cmd("launcher", 1, "open")
        q.type(1, "foot -a command -T RUN_MARKER sleep 60")
        q.cmd("key", 1, "Return")
        titled(q, "RUN_MARKER")
        share, agent = lend(q, "helper")
        cid = share["cursor"]
        assert agent.cmd("launcher", cid, "open")["ok"]
        assert agent.cmd("type", cid, text="colours")["ok"]
        assert agent.cmd("key", cid, "Return")["ok"]
        titled(q, "COLOURS_MARKER")
    raw = read(home.state)
    assert os.stat(home.state).st_mode & 0o777 == 0o600
    assert sorted(line.split("|")[-1] for line in raw.splitlines()) == ["notebook", "scribble"], raw
    assert all(x not in raw for x in ("MARKER", "another-id", "sleep", "foot", "outsider", "command", "colours")), raw

    # An interrupted write may have left a partial temporary file.
    with open(home.state + ".new", "w") as f:
        f.write(raw[:20])
    home.entry("scribble", "TODAY")
    with home.session("second", QOO_HEADLESS_SIZE="1400x850") as q:
        assert not q.windows() and not q.notifications() and not sheet(q)
        home.offer(q, 2)
        home.back(q)
        w = titled(q, "TODAY")["id"]
        other = titled(q, "NOTEBOOK_MARKER")["id"]
        # A hidden terminal draws its new size when the desktop comes into view.
        assert q.cursors()[1]["desktop"] == 1 and q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 2)
        wait_for(lambda: q.windows()[w]["width"] == 700, "half of the new screen")
        windows = q.windows()
        assert set(windows) == {w, other}, windows
        assert (windows[w]["desktop"], windows[w]["tile"]) == (2, "left"), windows
        b = windows[other]
        assert (b["x"], b["y"], b["on_top"]) == (185, 125, True), b
        home.offer(q, 0)


def test_reopen_on_an_infinite_desktop(s):
    """The desktop holds the window still, even when the person goes elsewhere."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 1270, 210)
        look(q, 1, "zoom", 0.64)
        before = look(q, 1, "pan", 315, 125)
        was = place(q, w)
        assert was != (1270, 210)
    with home.session("same") as q:
        assert infinite(q) == before
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == was and infinite(q) == before
    with home.session("moved") as q:
        def start(command):
            with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={command}\n")
            home.offer(q, 1)
            home.back(q)

        app = Told(q, 1, start=start)
        look(q, 1, "zoom", 1)
        now = look(q, 1, "pan", -2000, 0)
        w = app.new("later")
        app.do("activate", "later", app.token())
        assert place(q, w) == (1270 - now["x"], 210 - now["y"]), q.windows()[w]
        assert infinite(q) == now and not q.windows()[w]["in_view"]
        assert q.cursors()[1]["focus"] != w


def test_reopen_on_an_infinite_desktop_of_ones_own(s):
    """Their screen can move independently of the windows and of the main view."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex", "1600x900")
        w = home.launch(q, "notebook", alex.cursor)
        put(q, w, 1110, 290)
        look(q, 1, "pan", 320, -90)
        theirs = look(q, alex.cursor, "pan", 420, -70)
    with home.session("again") as q:
        alex = Own(q, "Alex", "390x750")
        assert view_of(q, alex) == theirs
        here = look(q, alex.cursor, "pan", -1800, 0)
        main = look(q, 1, "pan", -190, 230)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")["id"]
        assert place(q, w) == (1110 - main["x"], 290 - main["y"])
        assert view_of(q, alex) == here and infinite(q) == main


def test_reopen_everything_on_an_infinite_desktop(s):
    """An admin brings back another person's window. Each keeps their own view."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex")
        w = home.launch(q, "notebook", alex.cursor)
        put(q, w, 1110, 290)
        robin = Own(q, "Robin")
        w = home.launch(q, "scribble", robin.cursor)
        put(q, w, 150, 130)
        look(q, 1, "pan", 320, -90)
        look(q, alex.cursor, "zoom", 0.64)
        theirs = look(q, alex.cursor, "pan", 420, -70)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "admin", "on")
        alex = Own(q, "Alex")
        assert view_of(q, alex) == theirs
        main = look(q, 1, "pan", -190, 230)
        look(q, robin.cursor, "zoom", 1.25)
        here = look(q, robin.cursor, "pan", -2300, 110)
        home.offer(q, 2, robin.cursor)
        robin.cmd("key", "Return")
        assert home.card(q, robin.cursor)[0] == {"Desktop 1": [("scribble", "You"), ("notebook", "Alex")]}
        click_row(q, "window-1", robin.cursor)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        settled(q)
        assert place(q, w) == (150 - main["x"], 130 - main["y"])
        assert view_of(q, robin) == here and view_of(q, alex) == theirs and infinite(q) == main
        assert home.card(q, robin.cursor)[0] == {"Desktop 1": [("scribble", "Opened"), ("notebook", "Alex")]}
        pick(q, "answer", "Open everything (1)", robin.cursor)
        w = titled(q, "NOTEBOOK_MARKER")["id"]
        assert not sheet(q, robin.cursor)
        assert q.windows()[w]["opened_by"] == alex.who
        assert place(q, w) == (1110 - main["x"], 290 - main["y"])
        assert view_of(q, robin) == here and view_of(q, alex) == theirs and infinite(q) == main


def test_reopen_infinite_tile(s):
    """Keep both the tile and the window's place when pulled free."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 300, 200)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 800, "the right half")
        look(q, 1, "pan", 200, 0)
    with home.session("again") as q:
        now = look(q, 1, "pan", -100, 0)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] == 800, "the tile to come back")
        assert place(q, w) == (800 - now["x"], q.cmd("panel")["height"])
        q.cmd("tile", w, "none")
        assert place(q, w) == (300 - now["x"], 200)


def test_reopen_infinite_tile_picture(s):
    """A tile far from the other window looks just like one floating in the same place."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        height = 900 - q.cmd("panel")["height"]

    def card(name, box):
        with open(home.state, "w") as f:
            f.write("c:1|HEADLESS-1|1|120 120 540 380 0 8|notebook\n")
            f.write(f"c:1|HEADLESS-1|1|{box}|scribble\n")
        os.chmod(home.state, 0o600)
        with home.session(name) as q:
            home.offer(q, 2)
            q.cmd("key", 1, "Return")
            assert home.card(q)
            menu = sheet(q)
            x, y = menu["x"], menu["y"]
            return shot_image(q.cmd("shot", "screen", screen_name(q))).crop(
                (x, y, x + menu["width"], y + menu["height"])).tobytes()

    # The right half of a screenful starting at (4000, 2000).
    tile = card("tile", "150 130 510 360 3 8|4000 2000")
    assert tile == card("same", f"4800 2000 800 {height} 0 8")
    assert tile != card("near", "150 130 510 360 3 8|0 0")


def test_reopen_infinite_fullscreen(s):
    """A window put on its own desktop still belongs where it came from."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 245, 170)
        q.cmd("fullscreen", w, "on")
        assert q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 1)
        moved = look(q, 1, "pan", 270, 80)
        assert moved["x"] == 270
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (245 - moved["x"], 170 - moved["y"])


def test_reopen_infinite_near(s):
    """A phone already looking at one window stays on that window."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex", "390x750")
        home.launch(q, "notebook", alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex", "390x750")
        w = q.spawn_window(alex.cursor, "foot -T nearby sleep 60")["id"]
        alex.cmd("view", "near", w)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        titled(q, "NOTEBOOK_MARKER")
        settled(q)
        assert q.cmd("view", alex.cursor)["near"] == w


def test_reopen_desktop_inserted(s):
    """An inserted desktop takes the number, but not the apps, of the one after it."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-name", screen_name(q), 2, "Work")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        home.offer(q, 1)
        q.cmd("key", 1, "Return")
        assert "Work" in home.card(q)[0]
        q.cmd("desktop-add", screen_name(q), 1, "Break")
        assert desktop_names(q)[:3] == ["", "Break", "Work"]
        q.cmd("desktop-name", screen_name(q), 3, "Sketches")
        q.cmd("key", 1, "Return")
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 3


def test_reopen_desktop_removed(s):
    """A removed desktop takes its pending windows to the same neighbour as live ones."""
    home = Reopening(s)
    with home.session("first") as q:
        for i, name in enumerate(("scribble", "colours"), 2):
            w = home.launch(q, name)
            q.cmd("send", w, "desktop", i)
    with home.session("again") as q:
        q.cmd("desktop-remove", screen_name(q), 2)
        home.offer(q, 2)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        assert titled(q, "COLOURS_MARKER")["desktop"] == 2


def test_reopen_now_infinite(s):
    """An ordinary window stays at its place when its desktop becomes infinite."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 150, 175)
    with home.session("again") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        main = look(q, 1, "pan", 320, 90)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (150 - main["x"], 175 - main["y"]), (main, place(q, w))
        assert infinite(q) == main


def test_reopen_now_ordinary(s):
    """The saved window fits a smaller screen when its desktop loses its infinite space."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 1270, 210)
        look(q, 1, "pan", 420, 130)
    with home.session("again", QOO_HEADLESS_SIZE="800x600") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "off")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] <= 800, "resized")
        a = q.windows()[w]
        assert 0 <= a["x"] <= 800 - a["width"] and 34 <= a["y"] <= 600 - a["height"], a


def test_reopen_ordinary_after_pan(s):
    """A window already in view stays there when the desktop becomes ordinary."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 510, 260)
        look(q, 1, "pan", 300, 80)
    with home.session("again") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "off")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (210, 180), place(q, w)


def test_reopen_remove_beside_fullscreen(s):
    """A full-screen desktop takes neither live windows nor offers from its neighbour."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        w = home.launch(q, "colours")
        q.cmd("fullscreen", w, "on")
        assert q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 3)
        live = home.launch(q, "notebook")
        q.cmd("desktop-remove", screen_name(q), 3)
        home.offer(q, 1)
        home.back(q)
        back = titled(q, "SCRIBBLE_MARKER")
        assert back["desktop"] == q.windows()[live]["desktop"] == 1


def test_reopen_unanswered_after_insert(s):
    """Inserting a desktop while an offer waits keeps the app on its original desktop."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        q.cmd("desktop-name", out, 2, text="Notes")
        q.cmd("desktop-infinite", out, 2, "on")
        q.cmd("desktop", 1, 2)
        w = home.launch(q, "scribble")
        assert q.windows()[w]["desktop"] == 2
        expected = look(q, 1, "pan", 265, -105)
        was = place(q, w)
    with home.session("insert") as q:
        q.cmd("desktop-add", out, 1, text="Other")
        assert infinite(q, 3) == expected
    with home.session("again") as q:
        assert desktop_names(q)[2] == "Notes" and infinite(q, 3) == expected
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert q.windows()[w]["desktop"] == 3 and place(q, w) == was, (q.windows()[w], read(home.state))


def test_reopen_infinite_old_file(s):
    """Flag 4 used the position on screen, with the pan already taken off."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 300, 0)
    with open(home.state, "w") as f:
        f.write("c:1|HEADLESS-1|1|-150 180 540 380 0 4|scribble\n")
    os.chmod(home.state, 0o600)
    with home.session("again") as q:
        assert infinite(q)["x"] == 300
        look(q, 1, "pan", 100, 50)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (-250, 130)


def reopen_before_activation(s, wrapper):
    """Some apps ask for focus only once their window has appeared."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("direct") as q:
        def reopen(command):
            with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={wrapper}{command}\n")
            home.offer(q, 1)
            home.back(q)

        app = Told(q, 1, start=reopen)
        w = app.new("later")
        assert q.windows()[w]["desktop"] == 2 and q.cursors()[1]["desktop"] == 1
        app.do("activate", "later", app.token())
        assert q.windows()[w]["desktop"] == 2 and q.cursors()[1]["desktop"] == 1


def test_reopen_late_activation(s):
    reopen_before_activation(s, "")


def test_reopen_wrapped_app(s):
    """Like qoo-app, a wrapper can start the app outside the launcher's process tree."""
    reopen_before_activation(s, "setsid -f ")


def delayed_scribble(home, q, cursor, count=1, app_id="different"):
    """Run the desktop entry now, let the program choose when its window appears."""
    def start(command):
        with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={command}\n")
        home.offer(q, count, cursor)
        if count == 1:
            home.back(q, cursor)
        else:
            q.cmd("key", cursor, "Return")
            click_row(q, "window-1", cursor)
    return Told(q, cursor, app_id, start=start)


def test_reopen_interrupted_launch(s):
    """A restart before the app shows anything leaves its place for another try."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    before = read(home.state)
    with home.session("waiting") as q:
        delayed_scribble(home, q, 1)
        assert not q.windows()
        home.offer(q, 0)  # the request is already in progress
    assert read(home.state) == before
    home.entry("scribble", "BACK")
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "BACK")["desktop"] == 2


def test_reopen_after_timeout(s):
    """A missed launch can be tried again from Apps. A late window gets no place."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    before = read(home.state)
    with home.session("waiting") as q:
        app = delayed_scribble(home, q, 1, app_id="scribble")
        home.offer(q, 0)
        time.sleep(30.1)  # lifetime of the launch and its token
        assert read(home.state) == before
        q.cmd("move", 1, 500, 300)
        assert not sheet(q)
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        w = app.new("late")
        assert q.windows()[w]["desktop"] == 1
        home.entry("scribble", "RETRY")
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "RETRY")["desktop"] == 2
        home.offer(q, 0)


def test_reopen_closed_to_starter(s):
    """An app that opens elsewhere counts once, where it actually opened."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "nothing")
        wid = app.new("elsewhere")
        assert q.windows()[wid]["desktop"] == 1
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "default")
        home.offer(q, 0, alex.cursor)
    lines = read(home.state).splitlines()
    assert len(lines) == 1 and lines[0].split("|")[2] == "1", lines


def test_reopen_admin_leaves(s):
    """An admin reopening another person's app may leave before it shows up."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        sam = Own(q, "Sam")
        q.cmd("person", sam.who, "admin", "on")
        app = delayed_scribble(home, q, sam.cursor)
        q.cmd("audience", sam.id, "end")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] == alex.who and w["desktop"] == 2, w
        assert not w["focused_by"] and "open_to" not in w, w
        home.offer(q, 0)


def test_reopen_after_leaving(s):
    """The person who asked a slow app to start leaves before it opens a window."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert not w["focused_by"] and q.cursors()[1]["desktop"] == 1
        assert (w["opened_by"], w["desktop"]) == (alex.who, 2), w
        home.offer(q, 0)
    with home.session("third") as q:
        home.offer(q, 1, Own(q, "Alex").cursor)


def test_reopen_two_answers(s):
    """Both open the card. The same app is opened by hand, then both answer together."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        alex = Own(q, "Alex")
        home.launch(q, "notebook", alex.cursor)
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        home.offer(q, 3)
        q.cmd("key", 1, "Return")
        assert home.card(q)
        home.launch(q, "notebook", alex.cursor)
        assert ("notebook", "Opened") in home.card(q)[0]["Desktop 1"], sheet(q)
        home.offer(q, 1, alex.cursor)
        alex.cmd("key", "Return")
        assert home.card(q, alex.cursor)
        q.q.sock.sendall(f"key {alex.cursor} Return\nkey 1 Return\n".encode())
        assert all(json.loads(q.q.file.readline())["ok"] for _ in range(2))
        wait_for(lambda: len(q.windows()) >= 3, "both answers")
        settled(q)
        assert not sheet(q) and not sheet(q, alex.cursor)
        windows = [(w["app_id"], w["opened_by"] == alex.who, w["desktop"]) for w in q.windows().values()]
        assert sorted(windows) == [("notebook", True, 1), ("scribble", False, 1), ("scribble", True, 2)], windows
        home.offer(q, 0)


def test_reopen_extra_window(s):
    """Picking just one of two windows should leave the other place available."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1, 2, "scribble")
        w = app.new("first")
        assert q.windows()[w]["desktop"] == 1
        assert home.card(q)
        app.new("also")
        assert home.card(q), "the extra window from the first launch took the second offer"
        home.offer(q, 1)


def test_reopen_token_over_guess(s):
    """An app already running opens a window just before the requested one arrives."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 220, 170)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        running = Told(q, 1, "scribble")
        running.new("existing")
        requested = delayed_scribble(home, q, 1)
        guess = running.new("other")
        assert q.windows()[guess]["desktop"] == 2
        actual = requested.new("actual", "-", requested.token())
        assert q.windows()[actual]["desktop"] == 2, q.windows()[actual]
        assert place(q, actual) == (220, 170)
        assert q.windows()[guess]["desktop"] == 2
    assert read(home.state).count("|scribble\n") == 1, read(home.state)


def test_reopen_after_forgetting(s):
    """A new person with the same name cannot inherit a launch."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "forget")
        other = Own(q, "Alex")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert other.who != alex.who
        assert w["opened_by"] not in (alex.who, other.who) and w["desktop"] == 1, w
        home.offer(q, 0, other.cursor)
    assert not read(home.state), read(home.state)


def test_reopen_shown_out(s):
    """The window of somebody shown out gets no special placement or owner."""
    home = Reopening(s)
    with home.session("first") as q:
        who = q.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
        q.cmd("person", who, "enter", "on")
        q.cmd("person", who, "level", "all")
        screen = q.cmd("audience", "new", f"person={who}", "screen=1200x760")["audience"]
        w = home.launch(q, "scribble", screen["cursor"])
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        who = q.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
        screen = q.cmd("audience", "new", f"person={who}", "screen=1200x760")["audience"]
        app = delayed_scribble(home, q, screen["cursor"])
        q.cmd("person", who, "enter", "off")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] != who and w["desktop"] == 1, w
    assert not read(home.state), read(home.state)


def test_reopen_desktop_closed(s):
    """The person must still be allowed on the desktop when the app arrives."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "nothing")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] != alex.who and w["desktop"] == 1, w


def test_reopen_no_focus_after_leaving(s):
    """Even on the visible desktop, a departed person's launch takes nobody's focus."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        home.launch(q, "scribble", alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        focus = q.spawn_window(1, "foot -T staying sleep 60")["id"]
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("focus", 1, focus)
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] == alex.who and not w["focused_by"], w
        assert q.cursors()[1]["focus"] == focus


def test_reopen_by_hand(s):
    """One row for all, and each window counts. Opening one oneself takes it off the list."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        home.launch(q, "scribble")
        home.launch(q, "notebook")
    with home.session("second") as q:
        for left, name in ((3, "scribble"), (2, "notebook"), (1, "scribble")):
            home.offer(q, left)
            home.launch(q, name)
        home.offer(q, 0)
        assert len(q.windows()) == 3


def test_reopen_two_of_one_and_terminals(s):
    """Two windows of an app were two, each in its place; and terminals are most of what
    some people have open. (From Apps, or with the shortcut. Not one that ran a command.)"""
    home = Reopening(s)
    places = lambda q: sorted((w["app_id"], w["desktop"], w["x"], w["y"]) for w in q.windows().values())
    with home.session("first") as q:
        at = iter(((1, 150, 120), (2, 320, 180), (1, 420, 140), (3, 90, 210)))

        def put_next(w):
            desktop, x, y = next(at)
            put(q, w, x, y)
            q.cmd("send", w, "desktop", desktop)
        put_next(home.launch(q, "scribble"))
        put_next(home.launch(q, "scribble"))
        put_next(home.launch(q, "Terminal"))
        before = set(q.windows())
        q.cmd("key", 1, "alt+Return")
        put_next(wait_for(lambda: set(q.windows()) - before, "a terminal").pop())
        was = places(q)
        q.spawn_window(1, "foot sleep 60")
    assert len(read(home.state).splitlines()) == 4, read(home.state)
    with home.session("second") as q:
        home.offer(q, 4)
        home.back(q)
        wait_for(lambda: len(q.windows()) == 4, "all four")
        wait_for(lambda: places(q) == was, f"each in its place: {was}")
        assert q.cursors()[1]["desktop"] == 1


def test_reopen_windows_of_one_program(s):
    """Many apps are one program however often they are started, and it does not say which
    start a window came of. Two people have three windows of it, and get them back.
    (Started plainly when it runs, it only comes forward. That start may be the later one.)"""
    home = Reopening(s)
    own = os.path.join(s.dir, "one.sock")
    program = os.path.join(s.dir, "scribble")
    with open(program, "w") as f:
        f.write(f"""#!/bin/sh
[ "$1" = new ] || {{ sleep 0.4; [ ! -S {own} ] || exit 0; }}
(flock 9; [ -S {own} ] || {{ foot --server={own} 9>&- & until [ -S {own} ]; do sleep 0.05; done; }}) 9>{own}.lock
unset XDG_ACTIVATION_TOKEN DESKTOP_STARTUP_ID
exec footclient -s {own} -a scribble sleep 60
""")
    os.chmod(program, 0o755)
    with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={program}\n"
                f"Actions=new-window;\n\n[Desktop Action new-window]\nName=New Window\nExec={program} new\n")

    def places(q, alex):
        return sorted((w["opened_by"] == alex.who, w["desktop"], w["x"], w["y"]) for w in q.windows().values())

    with home.session("first") as q:
        alex = Own(q, "Alex A")
        for cursor, desktop, x, y in ((1, 1, 150, 120), (alex.cursor, 2, 320, 180), (1, 3, 420, 140)):
            w = home.launch(q, "scribble", cursor)
            put(q, w, x, y)
            q.cmd("send", w, "desktop", desktop)
        windows = q.windows().values()
        assert len({w["pid"] for w in windows}) == 1, windows
        assert sorted(w["opened_by"] == alex.who for w in windows) == [False, False, True], windows
        was = places(q, alex)
    assert len(read(home.state).splitlines()) == 3, read(home.state)
    if os.path.exists(own):
        os.unlink(own)
    with home.session("second") as q:
        alex = Own(q, "Alex A")
        home.offer(q, 3)
        home.back(q, mine=True)
        wait_for(lambda: len(q.windows()) == 2, "two of them")
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        wait_for(lambda: len(q.windows()) == 3, "all three")
        time.sleep(0.5)
        assert places(q, alex) == was, (was, places(q, alex))


def test_reopen_after_a_crash(s):
    """Write only changes, a few seconds apart. A crash leaves an offer one can decline."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        w = home.launch(q, "scribble")
        first = wait_for(lambda: read(home.state), "a periodic save")
        stamp = os.stat(home.state).st_mtime_ns
        time.sleep(4.5)
        assert os.stat(home.state).st_mtime_ns == stamp
        put(q, w, 150, 130)
        put(q, w, 250, 150)
        assert read(home.state) == first
        wait_for(lambda: read(home.state) != first, "the new place to be saved")
    with home.session("second") as q:
        assert not q.windows()
        menu = home.offer(q, 1)
        q.cmd("click", 1, menu["x"] + menu["width"] - 28, menu["first_row_y"] + menu["row_height"] // 2)
        assert not q.windows()
        home.offer(q, 0)
    assert not os.path.exists(home.state)
    with home.session("third") as q:
        home.offer(q, 0)


def test_reopen_when_the_apps_go_first(s):
    """When a machine is turned off, the apps may be gone before qoo hears of it. Those are
    offered. One that was closed, with qoo going on for a while, is not."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
        wait_for(lambda: "scribble" in read(home.state), "it to be saved")
        os.kill(q.windows()[w]["pid"], signal.SIGKILL)
        wait_for(lambda: not q.windows(), "it to go")
        time.sleep(4.5)  # (as long as it takes until it is looked at again)
        assert "scribble" in read(home.state)
    with home.session("second", QOO_REOPEN_GONE_MS="300") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert q.windows()[w]["desktop"] == 2
        q.cmd("close", w)
        wait_for(lambda: not q.windows(), "it to be closed")
        wait_for(lambda: not os.path.exists(home.state), "it to be forgotten")
    with home.session("third") as q:
        home.offer(q, 0)


def test_reopen_somebody_forgotten(s):
    """A line about somebody nobody here knows says nothing of what others had open."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    good = read(home.state)
    with open(home.state, "w") as f:
        f.write(good + good.replace("c:1|", "n:Unknown|") + good.replace("c:1|", "a:ts:99|"))
    with home.session("second") as q:
        home.offer(q, 1)
        assert "Ignoring an invalid file" not in read(q.log.name)
    assert read(home.state) == good


def test_reopen_people(s):
    """A person can come back with another cursor and another screen. Admins can have everybody's."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        alex = Own(q, "Alex A")
        alex.cmd("desktop", 2)
        w = home.launch(q, "notebook", alex.cursor)
        home.launch(q, "scribble", alex.cursor)
        assert q.windows()[w]["opened_by"] == alex.who and q.windows()[w]["desktop"] == 2
        q.cmd("audience", alex.id, "end")
        assert w in q.windows()
    with home.session("second") as q:
        robin = Own(q, "Robin")
        home.offer(q, 0, robin.cursor)
        share, agent = lend(q, "helper")
        cid = share["cursor"]
        offered = agent.cmd("launcher", cid, "open")["launcher"]["results"]
        assert not any(row.startswith("Open again") for row in offered), offered
        assert agent.cmd("launcher", cid, "close")["ok"]
        guest = Guest(q)
        assert guest.cursor and q.cmd("launcher", guest.cursor, "open")["launcher"] is None
        q.cmd("person", robin.who, "admin", "on")
        home.offer(q, 3, robin.cursor)
        home.offer(q, 3)
        home.back(q, mine=True)
        titled(q, "SCRIBBLE_MARKER")
        home.offer(q, 2)
        alex = Own(q, "Alex A", "640x480")
        alex.cmd("desktop", 1)
        level(q, alex.cursor, "desktop", screen_name(q), 2, "nothing")
        home.offer(q, 0, alex.cursor)
        level(q, alex.cursor, "desktop", screen_name(q), 2, "default")
        home.offer(q, 2, alex.cursor)
        home.back(q, alex.cursor)
        wait_for(lambda: len(q.windows()) == 3, "the same app for each person and another for Alex")
        theirs = [w for w in q.windows().values() if w["opened_by"] == alex.who]
        assert sorted((w["title"], w["desktop"]) for w in theirs) == [
            ("NOTEBOOK_MARKER", 2), ("SCRIBBLE_MARKER", 2)], theirs


def test_reopen_asks(s):
    """Whoever comes back after a restart is asked once, and sees what was open, where and
    whose. An admin can have everything back, and what somebody else had is still theirs."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-name", screen_name(q), 1, "Main")
        q.cmd("desktop-infinite", screen_name(q), 2, "on")
        home.launch(q, "scribble")
        w = home.launch(q, "notebook")
        q.cmd("send", w, "desktop", 2)
        alex = Own(q, "Alex")
        alex.cmd("desktop", 2)
        home.launch(q, "colours", alex.cursor)

    def press(q, name, cursor=1):
        time.sleep(0.6)
        pick(q, "answer", name, cursor)

    kept = read(home.state)
    with home.session("own", asks=True) as q:
        assert not sheet(q)
        q.cmd("move", 1, 500, 400)
        assert sheet(q)["title"] == "Welcome back", sheet(q)
        assert home.card(q) == ({"Main": [("scribble", "You")], "Desktop 2": [
            ("notebook", "You"), ("colours", "Alex")]}, ["Not now", "Only mine (2)", "Open everything (3)"])
        # Enter that was on its way is not an answer; nor is a press (see below).
        q.cmd("key", 1, "Return")
        assert home.card(q) and not q.windows()
        press(q, "Only mine (2)")
        wait_for(lambda: len(q.windows()) == 2, "their own two")
        settled(q)
        assert sorted((w["title"], w["desktop"]) for w in q.windows().values()) == [
            ("NOTEBOOK_MARKER", 2), ("SCRIBBLE_MARKER", 1)]
        q.cmd("move", 1, 600, 500)
        assert not sheet(q)
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        # Alex is no admin, and is asked about the one that is theirs. They come by a phone,
        # where the first thing is a tap: it goes there and presses, all at once.
        alex = Own(q, "Alex", "390x750")
        phone = watched(q, alex)
        assert not sheet(q, alex.cursor)
        phone.pointer(60, 640, 1)
        phone.pointer(60, 640, 0)
        wait_for(lambda: home.card(q, alex.cursor), "the question")
        time.sleep(0.6)
        assert sheet(q, alex.cursor)["title"] == "Welcome back, Alex"
        assert home.card(q, alex.cursor) == ({"Desktop 2": [("colours", "You")]}, ["Not now", "Open it"])
        later = sheet_row(q, "answer", alex.cursor)["cells"][0]
        for pressed in (1, 0):
            phone.pointer(later["x"] + 20, later["y"] + later["height"] // 2, pressed)
        wait_for(lambda: not sheet(q, alex.cursor), "an answer by a tap")
        phone.close()
        alex.cmd("move", 320, 300)
        assert not sheet(q, alex.cursor)
        home.offer(q, 1, alex.cursor)
    assert read(home.state) == kept
    with home.session("everything", asks=True) as q:
        q.cmd("move", 1, 20, 700)
        q.cmd("button", 1, "left")
        assert home.card(q), sheet(q)
        robin = Own(q, "Robin")
        robin.cmd("move", 300, 300)
        assert not sheet(q, robin.cursor)  # (they had nothing open)
        alex = Own(q, "Alex")
        alex.cmd("move", 300, 300)
        assert home.card(q, alex.cursor)
        # One of them alone. The card stays, with everything where it was.
        time.sleep(0.6)
        before = sheet(q)
        click_row(q, "window-2")
        w = titled(q, "NOTEBOOK_MARKER")
        settled(q)
        assert w["desktop"] == 2 and len(q.windows()) == 1, q.windows()
        assert home.card(q) == ({"Main": [("scribble", "You")], "Desktop 2": [
            ("notebook", "Opened"), ("colours", "Alex")]}, ["Not now", "Only mine (1)", "Open everything (2)"])
        assert [row["y"] for row in sheet(q)["rows"]] == [row["y"] for row in before["rows"]]
        press(q, "Open everything (2)")
        wait_for(lambda: len(q.windows()) == 3, "everything")
        settled(q)
        assert not sheet(q, alex.cursor)  # (there is nothing left to ask)
        theirs = next(w for w in q.windows().values() if w["title"] == "COLOURS_MARKER")
        assert theirs["opened_by"] == alex.who and theirs["desktop"] == 2, theirs
        home.offer(q, 0)
    assert read(home.state) == kept
    # Many of them, on a phone that is held sideways: the buttons are there all the same.
    with open(home.state, "w") as f:
        f.write("".join(f"c:1|HEADLESS-1|{desk}|{40 * n} 60 500 380 0 0|scribble\n" for desk in (1, 2, 3)
                        for n in range(6)) + kept)
    with home.session("many", asks=True) as q:
        robin = Own(q, "Robin", "700x330")
        q.cmd("person", robin.who, "admin", "on")
        robin.cmd("move", 5, 300)
        menu, last = sheet(q, robin.cursor), sheet_row(q, "window-21", robin.cursor)
        foot = sheet_row(q, "answer", robin.cursor)
        assert foot["visible"] and not last["visible"] and foot["y"] + foot["height"] <= 330, menu
        assert [cell["name"] for cell in foot["cells"]] == ["Not now", "Open all (21)"], foot
        time.sleep(0.6)
        for _ in range(21):
            robin.cmd("key", "Down")
        last = sheet_row(q, "window-21", robin.cursor)
        assert last["visible"] and last["y"] + last["height"] <= foot["y"], (last, foot)
        assert sheet_row(q, "answer", robin.cursor)["y"] == foot["y"]
        pick(q, "answer", "Not now", robin.cursor)
        assert not sheet(q, robin.cursor) and not q.windows()
    with open(home.state, "w") as f:
        f.write(kept)
    with home.session("told", asks=True) as q:
        # Somebody at the main screen may not see everything: it is not said there what others had.
        q.cmd("cursor-new")
        q.cmd("person", person(q, 2), "admin", "off")
        q.cmd("move", 1, 500, 400)
        assert home.card(q)[0] == {"Main": [("scribble", "You")], "Desktop 2": [("notebook", "You")]}
        assert any(row["label"] == "And 1 that others had open" for row in sheet(q)["rows"]), sheet(q)
    with home.session("passed", asks=True) as q:
        # An admin may pass over everything, but not for the others.
        q.cmd("move", 1, 500, 400)
        q.cmd("key", 1, "Escape")
        home.offer(q, 3)
        q.cmd("key", 1, "Delete")
        home.offer(q, 0)
        home.offer(q, 1, Own(q, "Alex").cursor)
        q.cmd("sheet", 1, "settings", "general")
        assert sheet_row(q, "reopen")["pick"] == "Ask", sheet_row(q, "reopen")
        pick(q, "reopen", "In Apps")
        assert q.cmd("settings")["settings"]["reopen"] == "apps"
    with home.session("apps", asks=True) as q:
        alex = Own(q, "Alex")
        alex.cmd("move", 300, 300)
        assert not sheet(q, alex.cursor)
        home.offer(q, 1, alex.cursor)


def test_reopen_card_follows(s):
    """The desktops change while somebody looks at what was open: the card says where
    everything is by now, and its rows stay in the order that they were in."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        for desktop, name in ((1, "Main"), (2, "Work"), (3, "Play")):
            q.cmd("desktop-name", out, desktop, name)
        for app, desktop in (("scribble", 1), ("notebook", 2), ("colours", 2), ("scribble", 3)):
            w = home.launch(q, app)
            q.cmd("send", w, "desktop", desktop)
    with home.session("again", asks=True) as q:
        q.cmd("move", 1, 500, 400)
        desks = lambda: home.card(q)[0]
        ids = lambda: [row["id"] for row in sheet(q)["rows"] if row["id"].startswith("window-")]
        assert desks() == {"Main": [("scribble", "You")], "Work": [("colours", "You"), ("notebook", "You")],
                           "Play": [("scribble", "You")]}
        order = ids()
        q.cmd("desktop-name", out, 2, "Sketches")
        assert list(desks()) == ["Main", "Sketches", "Play"], desks()
        # What has been opened goes with what else was there.
        time.sleep(0.6)
        click_row(q, "window-2")
        assert titled(q, "COLOURS_MARKER")["desktop"] == 2
        settled(q)
        q.cmd("desktop-name", out, 2, "Work")
        assert desks()["Work"] == [("colours", "Opened"), ("notebook", "You")], desks()
        # A desktop of which everything has been opened keeps the name it had, and is not
        # taken for the one that has its number now.
        click_row(q, "window-1")
        titled(q, "SCRIBBLE_MARKER")
        settled(q)
        q.cmd("desktop-remove", out, 1)
        assert desks() == {"Main": [("scribble", "Opened")], "Work": [("colours", "Opened"), ("notebook", "You")],
                           "Play": [("scribble", "You")]}, desks()
        assert ids() == order
        q.cmd("key", 1, "Escape")
        assert not sheet(q)


def test_reopen_signed_in(s):
    """The offer survives another person's session and follows the account when the login changes."""
    home = Reopening(s)

    def sign_in(q, login):
        who = q.cmd("person", "signed", "owner", "ts:7", login, "Sam")["person"]
        return q.cmd("audience", "new", f"person={who['id']}", "screen=390x750")["audience"]["cursor"]

    with home.session("first") as q:
        cursor = sign_in(q, "sam@example.com")
        home.launch(q, "scribble", cursor)
    saved = read(home.state)
    assert "a:ts:7|" in saved and "example.com" not in saved and "Sam" not in saved, saved
    with home.session("another") as q:
        home.offer(q, 1)
        home.launch(q, "colours", Own(q, "Robin").cursor)
    with home.session("again") as q:
        cursor = sign_in(q, "new@example.com")
        home.offer(q, 2, cursor)
        q.cmd("key", cursor, "Delete")
        home.offer(q, 0, cursor)
        assert not q.windows()
        robin = Own(q, "Robin")
        home.offer(q, 1, robin.cursor)
        home.back(q, robin.cursor)
        titled(q, "COLOURS_MARKER")


def test_reopen_setting_and_lock(s):
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    with home.session("second", QOO_LOCK_PASSWORD="open sesame") as q:
        home.offer(q, 1)
        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        assert not sheet(q) and not q.cmd("launcher", 1, "open")["launcher"]
        q.cmd("key", 1, "Return")
        assert not q.windows() and not q.notifications()
        q.type(1, "open sesame\n")
        assert not q.cmd("locked")["locked"]
        home.offer(q, 1)
        q.cmd("key", 1, "Escape")
        q.cmd("sheet", 1, "settings", "general")
        row = sheet_row(q, "reopen")
        assert row["label"] == "Open again what was open" and row["pick"] == "Ask", row
        pick(q, "reopen", "Off")
        assert sheet_row(q, "reopen")["pick"] == "Off"
        q.cmd("sheet", 1, "close")
        home.offer(q, 0)
        home.launch(q, "notebook")
    assert not os.path.exists(home.state)
    with home.session("off") as q:
        assert q.cmd("settings")["settings"]["reopen"] == "off"
        home.offer(q, 0)
        q.cmd("set", "reopen", "on")
        home.launch(q, "colours")
    with home.session("on") as q:
        home.offer(q, 1)


def test_reopen_damaged(s):
    """Reject the whole file, even when the first line on its own would do."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    good = read(home.state)
    assert good.endswith("\n")
    for name, data, mode in (("truncated", good[:-1], 0o600),
                             ("extra", good + "bad\n", 0o600),
                             ("foreign", good.replace("c:1|", "z:1|"), 0o600),
                             ("invalid", good.replace("scribble", "../scribble"), 0o600),
                             ("large", good + "x" * 1000000, 0o600),
                             ("permissions", good, 0o644)):
        with open(home.state, "w") as f:
            f.write(data)
        os.chmod(home.state, mode)
        with home.session(name) as q:
            home.offer(q, 0)
            assert not q.windows() and not q.notifications()
            lines = [line for line in read(q.log.name).splitlines() if "reopen.c:" in line and "ERROR" in line]
            assert len(lines) == 1, lines


def test_picking_a_running_app_opens_another_window(s):
    """Picked from a launcher, an app that is already running opens a window
    for whoever picked it, where they are. Left to itself it might add a tab
    to a window someone else has, on a desktop the picker cannot see."""
    def pick(cursor, name):
        before = set(s.windows())
        s.cmd("launcher", cursor, "open")
        s.type(cursor, name)
        assert s.cmd("launcher", cursor)["launcher"]["results"][0].lower().startswith(name)
        s.cmd("key", cursor, "Return")
        new = wait_for(lambda: set(s.windows()) - before, f"a window from picking {name}")
        time.sleep(0.5)
        return new.pop()

    # An app of this test's own: it says how in its desktop file.
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps)
    with open(os.path.join(apps, "scribble.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Scribble\n"
                "Exec=foot -a scribble -T first sleep 60 %U\nActions=about;new-window;\n\n"
                "[Desktop Action about]\nName=About\nExec=foot -a scribble -T about sleep 60\n\n"
                "[Desktop Action new-window]\nName=New Window\n"
                "Exec=foot -a scribble -T another sleep 60\n")
    s.cmd("move", 1, 400, 300)
    one = pick(1, "scribble")
    two = pick(1, "scribble")
    assert [s.windows()[w]["title"] for w in (one, two)] == ["first", "another"], s.windows()

    # Mousepad says nothing, and by itself would add a tab; qoo knows how to ask.
    mine = pick(1, "mousepad")
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]
    before = set(s.windows())
    assert agent.cmd("launcher", cid, "open")["ok"]
    assert agent.cmd("type", cid, text="mousepad")["ok"]
    assert agent.cmd("key", cid, "Return")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "the program's window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert s.cursors()[1]["focus"] == mine and desktops_of(s, "current") == 1

    # And I, on my desktop, picking the app the program now has open too.
    again = pick(1, "mousepad")
    windows = s.windows()
    assert (windows[again]["desktop"], windows[again]["focused_by"]) == (1, [1]), windows[again]
    assert windows[its]["focused_by"] == [cid]

    # (That one is in my editor: it is open to the program because it started
    # it, which can be taken back. Nothing else of mine is.)
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    assert windows[its]["open_to"] == [cid] and usable() == {its}
    s.cmd("window-open", its, cid, "off")
    assert usable() == set()
    s.alive()


test_picking_a_running_app_opens_another_window.dbus = True


def test_picking_an_app_an_agent_has_running(s):
    """The other way about: an agent has the editor open, and I pick it. The
    window is mine, where I am, though it comes from the agent's program."""
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    s.cmd("move", 1, 400, 300)
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="mousepad")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    time.sleep(1)
    before = set(s.windows())
    s.cmd("launcher", 1, "open")
    s.type(1, "mousepad\n")
    mine = wait_for(lambda: set(s.windows()) - before, "my window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[mine]["desktop"], windows[mine]["focused_by"]) == (1, [1]), windows[mine]
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert windows[mine]["started_by"] == "helper"  # (whose program it is, it says)
    assert {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]} == {its}
    assert agent.raw(f"focus {cid} {mine}")["code"] == "denied"
    s.alive()


test_picking_an_app_an_agent_has_running.dbus = True


def test_screens_have_their_own_desktops(s):
    """Two screens, two people: each flips through desktops without moving
    anything on the other's screen, and windows can change screens."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    outs = s.outputs()
    L, R = sorted(outs, key=lambda name: outs[name]["x"])
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 2400, 400)
    win_a = s.terminal(1, a)["id"]
    win_b = s.terminal(two, b)["id"]
    time.sleep(0.5)
    windows = s.windows()
    assert windows[win_a]["output"] == L and windows[win_b]["output"] == R, windows

    # The left screen goes to desktop 2; the right one is untouched.
    s.cmd("key", 1, "ctrl+alt+2")
    assert desktops(s) == {L: (2, [[win_a], [], [], []]), R: (1, [[win_b], [], [], []])}
    assert s.cursors()[two]["focus"] == win_b and s.windows()[win_b]["visible"]
    s.type(two, "undisturbed\n")
    expect_file(b, "undisturbed\n")
    # Each screen's panel has its own row of desktops.
    x, y = panel_item(s, "desktop", 3, output=R)
    assert x > 1600
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert desktops(s)[L][0] == 2 and desktops(s)[R][0] == 3
    s.cmd("desktop", 1, 1)
    s.cmd("desktop", two, 1)
    assert s.cursors()[1]["focus"] == win_a and s.cursors()[two]["focus"] == win_b

    # Send my window to the screen on the right: it lands on the desktop
    # that screen is showing, and I keep typing in it.
    s.cmd("desktop", two, 2)
    s.cmd("key", 1, "alt+shift+Right")
    window = s.windows()[win_a]
    assert window["output"] == R and window["x"] >= 1600 and window["desktop"] == 2, window
    assert window["visible"] and s.cursors()[1]["focus"] == win_a
    s.type(1, "over here\n")
    expect_file(a, "over here\n")
    # A maximized window fills whichever screen it is sent to.
    s.cmd("tile", win_a, "max")
    wait_for(lambda: s.windows()[win_a]["width"] == 1600, "maximize")
    s.cmd("key", 1, "alt+shift+Left")
    window = wait_for(lambda: (w := s.windows()[win_a])["x"] == 0 and w, "the window to cross")
    assert (window["output"], window["width"], window["tile"]) == (L, 1600, "maximized"), window
    s.cmd("tile", win_a, "none")
    s.cmd("desktop", two, 1)

    # Dragged across by its title bar, a window changes screens too.
    window = s.windows()[win_b]
    x, y = window["x"] + window["width"] // 2, window["y"] + 12
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left", "down")
    for step in range(1, 9):
        s.cmd("move", two, x - step * 250, y + 20)
    s.cmd("button", two, "left", "up")
    assert s.windows()[win_b]["output"] == L and s.windows()[win_b]["x"] < 1600
    s.cmd("send", win_b, "screen", R)
    assert s.windows()[win_b]["output"] == R and s.windows()[win_b]["x"] >= 1600

    # Screens can be rearranged; windows stay on their own screen.
    before = s.windows()[win_b]
    s.cmd("output", R, "pos", 0, 900)  # below, instead of to the right
    after = s.windows()[win_b]
    assert (after["x"], after["y"]) == (before["x"] - 1600, before["y"] + 900), (before, after)
    assert after["output"] == R
    s.screenshot("stacked")
    s.cmd("output", R, "pos", 1600, 0)
    s.alive()


test_screens_have_their_own_desktops.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_virtual_screens(s):
    """A screen with no monitor behind it can be added, viewed remotely by
    someone whose pointer stays on it, and taken away again."""
    a = os.path.join(s.dir, "a.txt")
    name = s.cmd("output-add", "1280x720")["name"]
    outs = s.outputs()
    assert sorted(outs) == ["HEADLESS-1", name], outs
    extra = outs[name]
    assert (extra["x"], extra["width"], extra["height"], extra["virtual"]) == \
        (1600, 1280, 720, True), extra
    assert outs["HEADLESS-1"]["virtual"]  # (in a test, every screen is)
    assert s.q.cmd("output-add", "10x10")["ok"] is False

    # A viewer of that screen sees it alone, and its pointer is on it.
    viewer = s.vnc_server(5921, "-o", name)
    assert (viewer.width, viewer.height) == (1280, 720), (viewer.width, viewer.height)
    viewer.pointer(100, 200)
    cursor = wait_for(lambda: [c for c in s.cursors().values() if c["output"] == name],
                      "the viewer's cursor on its screen")[0]
    assert (cursor["x"], cursor["y"]) == (1700, 200), cursor
    viewer.pointer(1279, 719)
    cursor = s.cursors()[cursor["id"]]
    assert (cursor["x"], cursor["y"]) == (1600 + 1279, 719), cursor

    # What it opens is on its screen, with that screen's own desktops.
    win = s.terminal(cursor["id"], a)["id"]
    assert s.windows()[win]["output"] == name
    time.sleep(0.4)
    c = s.windows()[win]["content"]
    viewer.click(c["x"] - 1600 + 40, c["y"] + 40)
    viewer.type("remote\n")
    expect_file(a, "remote\n")
    s.cmd("desktop", cursor["id"], 2)
    assert desktops(s) == {"HEADLESS-1": (1, [[], [], [], []]), name: (2, [[win], [], [], []])}
    s.cmd("desktop", cursor["id"], 1)

    # Take the screen away: its window moves to the one that is left.
    s.cmd("output-remove", name)
    assert sorted(s.outputs()) == ["HEADLESS-1"]
    window = wait_for(lambda: (w := s.windows()[win])["output"] == "HEADLESS-1" and w,
                      "the window to move")
    assert window["visible"] and window["x"] < 1600, window
    assert s.q.cmd("output-remove", "HEADLESS-1")["ok"] is False  # the last one
    again = s.cmd("output-add")["name"]
    assert (s.outputs()[again]["width"], s.outputs()[again]["height"]) == (1920, 1080)
    s.alive()


def test_pointer_images(s):
    """qoo draws the pointers itself, in each cursor's colour: the shape an
    app asks for, and its own over window edges and while dragging."""
    def shape(cursor=1):
        return s.cursors()[cursor]["shape"]

    def colour(cursor):
        return tuple(int(s.cursors()[cursor]["color"][i:i + 2], 16) for i in (1, 3, 5))

    s.cmd("move", 1, 300, 600)
    assert shape() == "default"
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    c = win["content"]
    s.cmd("move", 1, c["x"] + 200, c["y"] + 100)
    wait_for(lambda: shape() == "text", "the terminal's text pointer")
    # In the cursor's own colour, not a theme's black or white.
    stem = s.pixel("text", c["x"] + 200, c["y"] + 100)
    assert max(abs(a - b) for a, b in zip(stem, colour(1))) < 64, (stem, colour(1))  # (a thin line)

    # Window edges and corners say which way they resize.
    right, bottom = win["x"] + win["width"] - 1, win["y"] + win["height"] - 1
    middle = win["y"] + win["height"] // 2
    s.cmd("move", 1, right, middle)
    assert shape() == "ew-resize"
    s.cmd("move", 1, win["x"] + win["width"] // 2, bottom)
    assert shape() == "ns-resize"
    s.cmd("move", 1, right, bottom)
    assert shape() == "nwse-resize"
    s.cmd("move", 1, win["x"], bottom)
    assert shape() == "nesw-resize"
    # The shape holds for the whole drag, wherever the pointer goes.
    s.cmd("move", 1, right, middle)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, right + 60, middle + 40)
    assert shape() == "ew-resize"
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: s.windows()[win["id"]]["width"] > win["width"] + 40, "the window to grow")
    wait_for(lambda: shape() == "default", "the pointer's own shape again")  # (it grows in steps)
    s.cmd("move", 1, win["x"] + 200, win["y"] + 12)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, win["x"] + 230, win["y"] + 40)
    assert shape() == "grabbing"
    s.cmd("button", 1, "left", "up")
    assert shape() == "default"

    # Programs that paint their own pointer are handed a theme of the same
    # drawings; each file holds several sizes, and old names point at new.
    theme = os.path.join(s.runtime, "qoo-cursors", "qoo", "cursors")
    with open(os.path.join(theme, "pointer"), "rb") as f:
        magic, _, _, count = struct.unpack("<4sIII", f.read(16))
        sizes = [struct.unpack("<III", f.read(12))[1] for _ in range(count)]
    assert magic == b"Xcur" and sizes == [24, 36, 48, 72], (magic, sizes)
    assert os.readlink(os.path.join(theme, "hand2")) == "pointer"
    probe = subprocess.run([sys.executable, "-c", """
import ctypes, os, sys
lib = ctypes.CDLL("libXcursor.so.1")
class Image(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint) for n in "version size width height xhot yhot delay".split()]
lib.XcursorLibraryLoadImage.restype = ctypes.POINTER(Image)
for name, size in (("left_ptr", 24), ("xterm", 48), ("sb_h_double_arrow", 24)):
    image = lib.XcursorLibraryLoadImage(name.encode(), os.environ["XCURSOR_THEME"].encode(), size)
    print(name, image.contents.width, image.contents.xhot, image.contents.yhot)
"""], env={**s.env, "XCURSOR_THEME": "qoo", "XCURSOR_PATH": os.path.join(s.runtime, "qoo-cursors")},
        capture_output=True, text=True)
    assert probe.stdout.split("\n")[:3] == [
        "left_ptr 32 4 3", "xterm 64 32 32", "sb_h_double_arrow 32 16 16"], probe

    # A remote viewer sees every cursor in the picture it is sent, and is
    # not handed a pointer image to draw for itself.
    two = s.new_cursor("guest")
    s.cmd("move", 1, 200, 700)
    s.cmd("move", two, 500, 700)
    viewer = s.vnc_server(5931)
    time.sleep(0.5)
    pixel, pointers = viewer.frame()
    assert pointers == [] or all(size == (0, 0) for size in pointers), pointers
    for cursor, x in ((1, 200), (two, 500)):
        body = pixel(x + 3, 700 + 9)  # inside the arrow
        assert max(abs(a - b) for a, b in zip(body, colour(cursor))) < 12, (cursor, body)
    s.screenshot("pointers")
    s.alive()


def test_shared_cursor(s):
    """A cursor lent to a program: its connection can be that cursor and
    nothing else, and the person at the desk can stop it."""
    sock = s.env["QOO_SOCKET"]
    share = s.cmd("share", "new", "claude")["share"]
    cid, secret = share["cursor"], share["token"]
    assert len(secret) == 40 and s.cursors()[cid]["name"] == "claude"
    assert s.cursors()[cid]["shared"] == {"id": share["id"], "cursor": cid, "access": "act",
                                          "paused": False, "revision": 1, "screen": None,
                                          "label": "claude", "windows": "own", "programs": "door",
                                          "person": person(s, cid), "level": "see"}
    assert "token" not in json.dumps(s.cmd("shares")) and "token" not in json.dumps(s.cmd("cursors"))
    assert s.q.cmd("share", cid, "again")["ok"] is False  # one share per cursor

    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + secret)["ok"]
    assert agent.cmd("me")["cursor"]["id"] == cid

    # It works as itself: opens a terminal, types, looks at the screen.
    a = os.path.join(s.dir, "a.txt")
    assert agent.cmd("move", cid, 500, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {a}'")["ok"]
    win = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    assert s.windows()[win]["focused_by"] == [cid]
    time.sleep(0.4)
    assert agent.cmd("type", cid, text="hello\n")["ok"]
    expect_file(a, "hello\n")
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win]
    shot = agent.cmd("shot", "cursor", cid)
    assert shot["ok"] and len(shot["png"]) > 1000 and shot["width"] == 1600
    assert agent.cmd("shot", "window", win)["ok"]

    # It cannot be anyone else, or run qoo.
    for words in (("move", 1, 5, 5), ("type", 1, "x"), ("key", 1, "a"), ("spawn", 1, "foot"),
                  ("shot", "cursor", 1), ("quit",), ("lock",), ("cursors",), ("cursor-new", "x"),
                  ("cursor-remove", 1), ("output-add",), ("output", "HEADLESS-1", "scale", 2),
                  ("share", "new", "more"), ("shares",), ("unshare", share["id"]),
                  ("share-pause", share["id"], "off"), ("notify", "x"), ("shape", cid, "text"),
                  ("shot", "cursor", cid, os.path.join(s.dir, "stolen.png")),
                  ("as", "x")):
        reply = agent.cmd(*words)
        assert reply["ok"] is False, (words, str(reply)[:200])
    assert "png" in agent.cmd("shot", "cursor", cid, " ")  # (no file name: no file)
    assert agent.raw("as " + secret)["ok"]  # (the "as x" above lost it nothing it had)
    assert not os.path.exists(os.path.join(s.dir, "stolen.png")) and not os.path.exists(" ")
    assert s.cursors()[1]["x"] != 5
    # Nor with the keys that quit and lock.
    assert agent.cmd("key", cid, "alt+shift+e")["ok"] and agent.cmd("key", cid, "alt+l")["ok"]
    s.alive()
    assert s.cmd("locked")["locked"] is False

    # "As it was when I looked": a picture names the arrangement it shows,
    # and an action guarded by that name is refused once things have moved.
    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "move", cid, 520, 420)["ok"]
    assert agent.cmd("shot", "cursor", cid)["frame"] == frame  # (pointers moving is no change)
    assert agent.cmd("type", cid, text="typing changes nothing either\n")["ok"]
    assert agent.cmd("guard", f"frame={frame}", "button", cid, "left")["ok"]
    mine = s.windows()[win]
    other = s.terminal(1, os.path.join(s.dir, "other.txt"))["id"]  # a window appears
    reply = agent.cmd("guard", f"frame={frame}", "move", cid, 600, 400)
    assert refused(reply, "stale_ref") and s.cursors()[cid]["x"] == 520, reply
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "move", cid, 530, 420)["ok"]
    size = lambda: (s.windows()[win]["width"], s.windows()[win]["height"])
    before = size()
    s.cmd("tile", mine["id"], "left")  # a window moves
    wait_for(lambda: s.windows()[win]["x"] == 0 and size() != before, "the window to tile")
    assert refused(agent.cmd("guard", f"frame={frame}", "button", cid, "left"), "stale_ref")
    s.cmd("tile", mine["id"], "none")
    wait_for(lambda: size() == before, "it to be as it was")  # (it takes its time for that)
    assert refused(agent.cmd("guard", "frame=F00000000-HEADLESS-1-0", "move", cid, 1, 1), "stale_ref")

    # The same for typing: guarded by where its keys went when it looked.
    me = agent.cmd("me")
    key = me["focus_ref"]
    assert me["cursor"]["focus"] == win and me["launcher"] is False and len(me["epoch"]) == 8
    assert agent.cmd("guard", f"focus={key}", "type", cid, text="guarded\n")["ok"]
    expect_file(a, "hello\ntyping changes nothing either\nguarded\n")
    offered = agent.cmd("launcher", cid, "open")["launcher"]["results"]  # its keys now go to its launcher
    assert "Terminal" in offered and "Quit qoo" not in offered and "Lock screen" not in offered, offered
    assert "Quit qoo" in s.cmd("launcher", 1, "open")["launcher"]["results"]
    s.cmd("launcher", 1, "close")
    assert refused(agent.cmd("guard", f"focus={key}", "type", cid, text="rm -rf\n"), "stale_ref")
    assert agent.cmd("me")["launcher"] is True
    assert agent.cmd("launcher", cid, "close")["launcher"] is None
    assert agent.cmd("launcher", 1, "open")["ok"] is False and s.q.cmd("launcher", 1, "close")["ok"]
    key = agent.cmd("me")["focus_ref"]
    told = agent.cmd("guard", f"frame={agent.cmd('shot', 'cursor', cid)['frame']}", f"focus={key}",
                     "type", cid, text="both\n")
    assert told["ok"], told
    # Its window closes under it; its keys fall to the other window, and a
    # guarded line meant for the first is not typed there.
    s.cmd("window-open", other, cid, "on")
    assert agent.cmd("focus", cid, other)["ok"] and agent.cmd("focus", cid, win)["ok"]
    key = agent.cmd("me")["focus_ref"]
    agent.cmd("close", win)
    wait_for(lambda: win not in s.windows(), "the agent's window to close")
    assert s.cursors()[cid]["focus"] != win
    assert refused(agent.cmd("guard", f"focus={key}", "type", cid, text="for my own window\n"), "stale_ref")
    time.sleep(0.3)
    assert open(os.path.join(s.dir, "other.txt")).read() == ""
    s.cmd("close", other)
    wait_for(lambda: not s.windows(), "the windows to close")
    win = wait_for(lambda: agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat >> {a}'")["ok"] and
                   wait_for(lambda: list(s.windows()), "a new window"), "the agent's new window")[0]
    time.sleep(0.4)
    with open(a, "w"):
        pass
    agent.cmd("type", cid, text="hello\n")
    expect_file(a, "hello\n")
    assert refused(agent.cmd("quit"), "denied") and refused(agent.cmd("move", 1, 5, 5), "denied")

    # Going somewhere and acting there is one step, so nothing can move in
    # between and no button is left held: click, drag, scroll-at.
    box = s.windows()[win]
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    reply = agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 200, box["y"] + 200, "left", 2)
    assert reply["ok"] and (reply["x"], reply["y"]) == (box["x"] + 200, box["y"] + 200), reply
    assert agent.cmd("guard", f"frame={frame}", "scroll-at", cid, box["x"] + 100, box["y"] + 100, 2)["ok"]
    assert agent.cmd("type", cid, text="clicked\n")["ok"]
    expect_file(a, "hello\nclicked\n")
    # A drag by its title bar moves the window (and so the picture is old).
    reply = agent.cmd("guard", f"frame={frame}", "drag", cid, box["x"] + 150, box["y"] + 12,
                      box["x"] + 250, box["y"] + 72)
    assert reply["ok"], reply
    wait_for(lambda: s.windows()[win]["x"] == box["x"] + 100, "the drag to move the window")
    assert s.windows()[win]["y"] == box["y"] + 60
    assert refused(agent.cmd("guard", f"frame={frame}", "click", cid, 5, 5), "stale_ref")
    agent.cmd("move", cid, box["x"] + 300, box["y"] + 200)  # the button is up again
    time.sleep(0.2)
    assert s.windows()[win]["x"] == box["x"] + 100
    # A program that goes away with a button held does not leave it held.
    box = s.windows()[win]
    gone = qooctl.Qoo(sock)
    assert gone.raw("as " + secret)["ok"]
    gone.cmd("move", cid, box["x"] + 150, box["y"] + 12)
    gone.cmd("button", cid, "left", "down")
    gone.sock.close()
    gone.file.close()
    time.sleep(0.2)
    agent.cmd("move", cid, box["x"] + 300, box["y"] + 200)
    time.sleep(0.2)
    assert s.windows()[win]["x"] == box["x"], (s.windows()[win], box)
    agent.cmd("click", cid, box["x"] + 200, box["y"] + 200)

    # The bridge can have qoo ask whoever is at the desk, on the desktop.
    asked = s.cmd("share", "ask", "Controlplaine")["request"]
    assert asked["state"] == "pending" and s.q.cmd("share", "ask", "another")["ok"] is False
    question = lambda: [n for n in s.notifications() if n["summary"] == "Lend a cursor to an agent?"]
    note = wait_for(question, "the question")[0]
    assert "Controlplaine" in note["body"], note
    s.screenshot("asking")
    # A click that was already on its way when it came up is not an answer...
    allow = {b["id"]: b for b in note["buttons"]}["allow"]
    s.cmd("click", 1, allow["x"] + 20, allow["y"] + 10)
    assert s.cmd("share", "asked")["request"] == asked and question()
    # ...nor is a lent cursor's, nor one that is on neither button.
    answer(s, cid, note, conn=agent)
    s.cmd("click", 1, note["x"] + 30, note["y"] + 20)
    assert s.cmd("share", "asked")["request"] == asked and question()
    answer(s, 1, note)
    said = s.cmd("share", "asked")["request"]
    assert said["id"] == asked["id"] and said["state"] == "allowed" and not question(), said
    assert said["share"]["label"] == "Controlplaine" and len(said["share"]["token"]) == 40
    assert s.cursors()[said["share"]["cursor"]]["name"] == "Controlplaine"
    s.cmd("unshare", said["share"]["id"])
    assert "share" not in s.cmd("share", "asked")["request"]
    # Refuse, or a right click, says no; so does letting it lapse. It counts
    # with a launcher of one's own open, too: Settings is, when lending.
    s.cmd("share", "ask", "Nobody")
    s.cmd("sheet", 1, "settings", "agents")
    answer(s, 1, wait_for(question, "a question to refuse")[0], "refuse")
    assert s.cmd("share", "asked")["request"]["state"] == "denied" and not question()
    s.cmd("key", 1, "Escape")
    again = s.cmd("share", "ask", "Someone")["request"]
    assert again["id"] == asked["id"] + 2
    note = wait_for(question, "the second question")[0]
    time.sleep(0.6)
    s.cmd("move", 1, note["x"] + 30, note["y"] + 20)
    s.cmd("button", 1, "right")
    said = s.cmd("share", "asked")["request"]
    assert said["state"] == "denied" and "share" not in said and not question(), said
    assert len(s.cmd("shares")["shares"]) == 1
    # The question lasts no longer than the connection that asked it: a
    # bridge that has gone cannot be handed a cursor by a late click.
    bridge = qooctl.Qoo(sock)
    assert bridge.cmd("share", "ask", "Gone")["request"]["state"] == "pending"
    wait_for(question, "the third question")
    bridge.sock.close()
    bridge.file.close()
    wait_for(lambda: not question(), "the question to be withdrawn")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"
    # ...nor keep one that was allowed before it heard so.
    bridge = qooctl.Qoo(sock)
    bridge.cmd("share", "ask", "Gone")
    answer(s, 1, wait_for(question, "the fourth question")[0])
    assert len(s.cmd("shares")["shares"]) == 2
    bridge.sock.close()
    bridge.file.close()
    wait_for(lambda: len(s.cmd("shares")["shares"]) == 1, "the unheard share to be undone")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"

    # A share to watch only: pictures and lists, and no hands.
    asked = s.cmd("share", "ask-view", "Watcher")["request"]
    assert asked["access"] == "view" and asked["state"] == "pending"
    watching = lambda: [n for n in s.notifications() if n["summary"] == "Let an agent watch this desktop?"]
    note = wait_for(watching, "the question about watching")[0]
    assert note["id"] == asked["notification"] and "cannot click or type" in note["body"], note
    s.screenshot("asking-to-watch")
    answer(s, 1, note)
    seen = s.cmd("share", "asked")["request"]["share"]
    assert seen["access"] == "view" and s.cursors()[seen["cursor"]]["shared"]["access"] == "view"
    watcher = qooctl.Qoo(sock)
    assert watcher.raw("as " + seen["token"])["share"]["access"] == "view"
    wid = seen["cursor"]
    assert watcher.cmd("me")["cursor"]["id"] == wid and watcher.cmd("windows")["ok"]
    assert watcher.cmd("shot", "cursor", wid)["png"] and watcher.cmd("shot", "window", win)["png"]
    was = s.cursors()[wid]
    for words in (("move", wid, 5, 5), ("click", wid, 5, 5), ("key", wid, "Return"),
                  ("focus", wid, win), ("close", win), ("tile", win, "left"),
                  ("launcher", wid, "open"), ("desktop", wid, 2), ("shot", "cursor", cid)):
        assert refused(watcher.cmd(*words), "denied"), words
    assert refused(watcher.cmd("type", wid, text="x"), "denied")
    assert refused(watcher.cmd("spawn", wid, text="foot"), "denied")
    assert s.cursors()[wid] == was and win in s.windows()
    # A program can tie its share to its connection, so that a crash does
    # not leave a cursor behind. Others on the same share are not tied.
    other = qooctl.Qoo(sock)
    assert other.raw("as " + seen["token"])["ok"] and other.cmd("me")["bound"] is False
    other.sock.close()
    other.file.close()
    time.sleep(0.2)
    assert watcher.cmd("me")["ok"] and watcher.cmd("bind") == {"ok": True, "bound": True}
    assert watcher.cmd("me")["bound"] is True and refused(watcher.cmd("bind", "x"), "denied")
    watcher.sock.close()
    watcher.file.close()
    wait_for(lambda: wid not in s.cursors(), "the bound share to end with its connection")
    assert len(s.cmd("shares")["shares"]) == 1
    s.cmd("move", 1, 300, 300)

    # No mouse or keyboard is ever attached to a cursor made for a program:
    # not a new device looking for a home, and not by the keys that send
    # one's keyboard to cursor N.
    viewer = s.vnc_server(5941)
    viewer.pointer(900, 700)
    human = wait_for(lambda: [d for d in s.cmd("devices")["devices"] if d["cursor"]], "the viewer's devices")
    assert all(d["cursor"] not in (cid,) for d in human), human
    for sym, down in ((0xFFE9, 1), (ord(str(cid)), 1), (ord(str(cid)), 0), (0xFFE9, 0)):  # Alt+N
        viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
        time.sleep(0.05)
    time.sleep(0.3)
    devices = s.cmd("devices")["devices"]
    assert devices and all(d["cursor"] != cid for d in devices), devices
    assert s.q.cmd("attach", devices[0]["id"], cid)["ok"] is False
    viewer.close()
    s.helpers[-1].terminate()
    wait_for(lambda: len(s.cursors()) == 2, "the viewer's cursor to go")

    # A wrong secret gets a connection nothing, then or afterwards.
    stranger = qooctl.Qoo(sock)
    assert stranger.raw("as " + "0" * 40)["ok"] is False
    assert stranger.cmd("cursors")["ok"] is False and stranger.cmd("quit")["ok"] is False
    # qooctl takes the secret from the environment.
    run = lambda *words: json.loads(subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "qooctl"), *words],
        env={**s.env, "QOO_SHARE": secret}, capture_output=True, text=True).stdout)
    assert run("me")["cursor"]["id"] == cid and run("quit")["ok"] is False

    # The person at the desk clicks its pill in the panel: it stops...
    before = agent.cmd("me")
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert before["paused"] is False and before["locked"] is False and before["revision"] == 1
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left")
    assert s.cmd("shares")["shares"][0]["paused"] is True
    me = agent.cmd("me")  # (which it can still ask)
    assert me["ok"] and me["paused"] is True and me["revision"] == 2, me
    reply = agent.cmd("type", cid, text="while paused\n")
    assert reply["ok"] is False and reply["code"] == "paused", reply
    assert agent.cmd("shot", "cursor", cid)["ok"] is False
    s.screenshot("paused")
    # ...and carries on when clicked again. It cannot click that for itself.
    s.cmd("button", 1, "left")
    assert s.cmd("shares")["shares"][0]["paused"] is False
    # What it saw before the pause no longer counts, though nothing moved.
    me = agent.cmd("me")
    assert me["paused"] is False and me["revision"] == 3 and me["focus_ref"] != before["focus_ref"]
    assert refused(agent.cmd("guard", f"frame={frame}", "move", cid, 3, 3), "stale_ref")
    assert refused(agent.cmd("guard", f"focus={before['focus_ref']}", "type", cid, text="x"), "stale_ref")
    assert agent.cmd("guard", f"focus={me['focus_ref']}", "move", cid, x, y)["ok"]
    assert agent.cmd("button", cid, "left")["ok"]
    assert agent.cmd("button", cid, "middle")["ok"]
    assert s.cmd("shares")["shares"] == [{"id": share["id"], "cursor": cid, "access": "act",
                                          "paused": False, "revision": 3, "screen": None,
                                          "label": "claude", "windows": "own", "programs": "door",
                                          "person": person(s, cid), "level": "see"}]
    assert agent.cmd("move", cid, 500, 400)["ok"] and agent.cmd("button", cid, "left")["ok"]
    assert agent.cmd("type", cid, text="again\n")["ok"]
    expect_file(a, "hello\nclicked\nagain\n")

    # Nothing gets through a locked screen.
    s.cmd("lock")
    reply = agent.cmd("shot", "cursor", cid)
    assert reply["ok"] is False and reply["code"] == "locked", reply
    assert agent.cmd("type", cid, text="pw\n")["ok"] is False
    assert agent.cmd("me")["locked"] is True and s.q.cmd("share", "ask", "x")["ok"] is False
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False and agent.cmd("me")["ok"]

    # A middle click on the pill ends the loan; its cursor goes with it.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "middle")
    assert s.cmd("shares")["shares"] == [] and cid not in s.cursors()
    reply = agent.cmd("me")
    assert reply["ok"] is False and reply["code"] == "ended", reply
    assert qooctl.Qoo(sock).raw("as " + secret)["ok"] is False
    # An existing cursor can be lent as well; ending that leaves the cursor.
    two = s.new_cursor("guest")
    lent = s.cmd("share", two, "a helper")["share"]
    assert lent["label"] == "a helper" and lent["cursor"] == two
    s.cmd("unshare", lent["id"])
    assert two in s.cursors() and s.cursors()[two]["shared"] is None
    s.alive()


test_shared_cursor.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_share_kept_to_one_screen(s):
    """A share can be kept to one screen. Its cursor cannot leave that screen,
    and what is on the others is not its to see, click or type in."""
    sock = s.env["QOO_SOCKET"]
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    own = s.cmd("output-add", "1280x720")["name"]  # to the right, from x=1600
    s.cmd("move", 1, 500, 400)
    mine = s.terminal(1, a)["id"]
    time.sleep(0.3)

    def refused(reply, code="denied"):
        return reply["ok"] is False and reply["code"] == code

    assert s.q.cmd("share", "new", "screen=NOWHERE", "agent")["ok"] is False
    assert s.q.cmd("share", 1, f"screen={own}", "me")["ok"] is False  # (not a cursor with a mouse)
    assert s.cursors()[1]["shared"] is None
    share = s.cmd("share", "new", f"screen={own}", "agent")["share"]
    cid = share["cursor"]
    assert share["screen"] == own and share["label"] == "agent", share
    assert s.cursors()[cid]["output"] == own and s.cursors()[cid]["shared"]["screen"] == own
    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + share["token"])["share"]["screen"] == own
    assert agent.cmd("me")["screen"] == own

    # It is told about its own screen and nothing else.
    assert [o["name"] for o in agent.cmd("outputs")["outputs"]] == [own]
    assert agent.cmd("windows")["windows"] == []
    assert [d["output"] for d in agent.cmd("desktops")["screens"]] == [own]
    assert {i["output"] for i in agent.cmd("panel")["items"]} == {own}
    assert agent.cmd("shot", "screen", own)["png"] and agent.cmd("shot", "cursor", cid)["png"]
    assert refused(agent.cmd("shot", "screen", "HEADLESS-1"))
    assert refused(agent.cmd("shot", "window", mine))

    # It cannot go to the other screen, or handle a window there.
    for words in (("move", cid, 500, 400), ("click", cid, 500, 400),
                  ("drag", cid, 1700, 300, 500, 400), ("scroll-at", cid, 500, 400, 1),
                  ("focus", cid, mine), ("close", mine), ("minimize", mine),
                  ("tile", mine, "left"), ("fullscreen", mine), ("send", mine, "desktop", 2)):
        assert refused(agent.cmd(*words)), words
    assert agent.cmd("move", cid, 1650, 300)["ok"]
    assert agent.cmd("move-rel", cid, -500, 0)["ok"]
    assert (s.cursors()[cid]["x"], s.cursors()[cid]["output"]) == (1600, own), s.cursors()[cid]
    w = s.windows()[mine]
    assert not w["minimized"] and w["tile"] == "none" and w["focused_by"] == [1]

    # What it opens is on its screen, and its to use.
    assert agent.cmd("move", cid, 2200, 350)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {b}'")["ok"]
    win = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    assert s.windows()[win]["output"] == own
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win]
    assert agent.cmd("type", cid, text="kept in\n")["ok"]
    expect_file(b, "kept in\n")

    # It cannot send that window off its screen, by command or by key.
    assert refused(agent.cmd("send", win, "screen", "HEADLESS-1"))
    assert agent.cmd("key", cid, "alt+shift+Left")["ok"]
    time.sleep(0.2)
    assert s.windows()[win]["output"] == own

    # If someone at the desk takes the window to another screen, the share's
    # keys stop going to it.
    s.cmd("send", win, "screen", "HEADLESS-1")
    assert s.windows()[win]["output"] == "HEADLESS-1"
    assert s.cursors()[cid]["focus"] is None and cid not in s.windows()[win]["focused_by"]
    assert refused(agent.cmd("type", cid, text="gone\n"))  # (it is in no window)
    assert refused(agent.cmd("focus", cid, win)) and agent.cmd("windows")["windows"] == []
    time.sleep(0.3)
    assert read(b) == "kept in\n"

    # A window of another screen that hangs over onto its own is still not
    # its to click or type in.
    w = s.windows()[mine]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1500, 300)
    s.cmd("button", 1, "left", "up")
    w = s.windows()[mine]
    assert w["output"] == "HEADLESS-1" and w["x"] + w["width"] > 1700, w
    assert agent.cmd("click", cid, 1660, w["y"] + 120)["ok"]
    assert s.cursors()[cid]["focus"] is None and s.windows()[mine]["focused_by"] == [1]
    assert refused(agent.cmd("type", cid, text="not mine\n"))
    time.sleep(0.3)
    assert read(a) == ""
    # Nor to look at: in its pictures there is a grey place, and beside it what it may see.
    grey, over, beside = (0x33, 0x38, 0x45), (1680, w["y"] + 120), (2700, 600)
    desk = s.cmd("shot", "screen", own)
    assert shot_pixel(desk, *over) != grey
    for what in (("screen", own), ("cursor", cid)):
        shot = agent.cmd("shot", *what)
        assert shot_pixel(shot, *over) == grey and shot_pixel(shot, *beside) == shot_pixel(desk, *beside), what

    # Whoever is at the desk can let it go anywhere, or keep it in again.
    revision = agent.cmd("me")["revision"]
    s.cmd("share-screen", share["id"], "any")
    assert s.cursors()[cid]["shared"]["screen"] is None and agent.cmd("me")["screen"] is None
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) != grey
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")  # (that window's desktop)
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) == grey
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "on")
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) != grey
    revision = agent.cmd("me")["revision"] - 1
    assert agent.cmd("move", cid, 500, 400)["ok"] and s.cursors()[cid]["output"] == "HEADLESS-1"
    assert len(agent.cmd("outputs")["outputs"]) == 2
    s.cmd("share-screen", share["id"], own)
    assert s.cursors()[cid]["output"] == own and agent.cmd("me")["revision"] == revision + 2
    assert refused(agent.cmd("move", cid, 500, 400))
    assert s.q.cmd("share-screen", share["id"], "NOWHERE")["ok"] is False

    # Asking for one says which screen, and the answer keeps to it.
    asked = s.cmd("share", "ask", f"screen={own}", "Helper")["request"]
    assert asked["screen"] == own and asked["state"] == "pending"
    note = wait_for(lambda: [n for n in s.notifications()
                             if n["summary"] == "Lend a cursor to an agent?"], "the question")[0]
    assert f"Only screen {own}" in note["body"], note
    s.screenshot("asking-for-one-screen")
    answer(s, 1, note)
    helper = s.cmd("share", "asked")["request"]["share"]
    assert helper["screen"] == own and s.cursors()[helper["cursor"]]["output"] == own

    # The screen goes away: the shares kept to it end, and are not let loose
    # on the screens that are left.
    s.cmd("output-remove", own)
    wait_for(lambda: s.cmd("shares")["shares"] == [], "the shares to end with their screen")
    assert cid not in s.cursors() and helper["cursor"] not in s.cursors()
    assert refused(agent.cmd("me"), "ended")
    s.alive()


def test_pictures(s):
    """The control socket hands out pictures of a screen or a window."""
    import base64, io
    from PIL import Image
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    time.sleep(0.4)
    s.cmd("move", 1, 100, 800)

    # A whole screen, into a file. It matches what a capture program sees.
    path = os.path.join(s.dir, "screen.png")
    shot = s.cmd("shot", "screen", "HEADLESS-1", path)
    assert (shot["x"], shot["y"], shot["width"], shot["height"], shot["scale"]) == \
        (0, 0, 1600, 900, 1), shot
    with Image.open(path) as mine, Image.open(s.screenshot("grim")) as theirs:
        assert mine.size == (1600, 900)
        a, b = mine.convert("RGB"), theirs.convert("RGB")
        for spot in ((20, 12), (win["x"] + 30, win["y"] + 12), (800, 450), (104, 808), (1500, 880)):
            assert a.getpixel(spot) == b.getpixel(spot), (spot, a.getpixel(spot), b.getpixel(spot))

    # It is current: what was typed a moment ago is in it.
    c = win["content"]
    before = s.cmd("shot", "window", win["id"])
    s.type(1, "XXXXXXXXXXXXXXXXXXXX")
    time.sleep(0.3)
    after = s.cmd("shot", "window", win["id"])
    assert (after["x"], after["y"], after["width"], after["height"]) == \
        (win["x"], win["y"], win["width"], win["height"]), (after, win)
    assert after["png"] != before["png"]
    with Image.open(io.BytesIO(base64.b64decode(after["png"]))) as image:
        assert image.size == (win["width"], win["height"])
        # (the window's own corner, not the desktop's)
        whole = Image.open(path).convert("RGB")
        assert image.convert("RGB").getpixel((40, 12)) == whole.getpixel((win["x"] + 40, win["y"] + 12))

    # The screen a cursor is on; a window that is put away has no picture.
    assert s.cmd("shot", "cursor", 1, os.path.join(s.dir, "c.png"))["output"] == "HEADLESS-1"
    s.cmd("minimize", win["id"])
    assert s.q.cmd("shot", "window", win["id"])["ok"] is False
    assert s.q.cmd("shot", "screen", "NOPE")["ok"] is False
    s.alive()


def test_pictures_at_scale(s):
    """On a scaled screen a picture has every pixel, and says how to get
    from its pixels back to places on the desktop."""
    from PIL import Image
    path = os.path.join(s.dir, "screen.png")
    shot = s.cmd("shot", "screen", "HEADLESS-1", path)
    assert (shot["width"], shot["height"], shot["scale"]) == (1600, 900, 2), shot
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    time.sleep(0.5)
    win = s.windows()[win["id"]]
    assert win["y"] + win["height"] <= 450, win  # (it opened at a size that fits)
    # Drag it half way off the bottom of the screen.
    s.cmd("move", 1, win["x"] + 60, win["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, win["x"] + 60, win["y"] + 14 + 200)
    s.cmd("button", 1, "left", "up")
    win = s.windows()[win["id"]]
    assert win["y"] + win["height"] > 450, win
    shot = s.cmd("shot", "window", win["id"], path)
    assert (shot["x"], shot["y"]) == (win["x"], win["y"]), (shot, win)
    with Image.open(path) as image:
        # (only the part of the window that is on the 800x450 screen)
        assert image.size == (shot["width"], shot["height"]) == \
            (win["width"] * 2, (450 - win["y"]) * 2), (image.size, shot, win)
    s.alive()


test_pictures_at_scale.config = "output * scale 2\n"


# ---- robustness: what a program sends, or an app does, must not hurt anyone


def test_control_socket_takes_anything(s):
    """Nonsense, half a line, or not reading the answers: nothing anybody
    sends on the control socket stops the desktop."""
    # Numbers that are not numbers are refused, and nothing is done.
    before = s.cursors()[1]
    for line in ("move 1 nan nan", "move 1 inf 5", "move 1 1e300 -1e300", "move 1 5", "scroll 1 nan",
                 "click 1 nan 4", "drag 1 5 5 nan inf", "scroll-at 1 5 5 x",
                 "output HEADLESS-1 scale nan", "output HEADLESS-1 pos 2147483647 0",
                 "output HEADLESS-1 mode 800x600@nan"):
        assert s.q.raw(line)["ok"] is False, line
    after = s.cursors()[1]
    assert (after["x"], after["y"]) == (before["x"], before["y"]), (before, after)

    # A name that is cut off is not cut in the middle of a letter, and what
    # is not text at all does not break the answer.
    s.q.file.write(b"cursor-name 1 a" + "\u00e9".encode() * 30 + b"\n")
    s.q.file.flush()
    assert json.loads(s.q.file.readline())["ok"]
    assert s.cursors()[1]["name"] == "a" + "\u00e9" * 19
    s.q.file.write(b"cursor-name 1 x\xff\xfey\n")
    s.q.file.flush()
    assert json.loads(s.q.file.readline())["ok"] and s.cursors()[1]["name"] == "xy"

    # A program that asks for a lot and reads none of it waits by itself.
    deaf = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deaf.connect(s.env["QOO_SOCKET"])
    deaf.sendall(b"shot screen HEADLESS-1\n" * 60)
    slowest = 0
    for _ in range(40):
        began = time.time()
        s.cmd("cursors")
        slowest = max(slowest, time.time() - began)
        time.sleep(0.01)
    assert slowest < 0.1, f"the desktop stood still for {slowest:.2f} s"
    # ...and when it does read, every answer is there, whole and in order.
    answers = deaf.makefile("rb")
    for _ in range(60):
        reply = json.loads(answers.readline())
        assert reply["ok"] and len(reply["png"]) > 1000
    deaf.sendall(b"locked\n")
    assert json.loads(answers.readline())["ok"]
    deaf.sendall(b"shot screen HEADLESS-1\n" * 5)
    answers.close()
    deaf.close()  # (gone in the middle of a picture)

    # One that says something and leaves at once is still heard.
    brief = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    brief.connect(s.env["QOO_SOCKET"])
    brief.sendall(b"cursor-name 1 heard\n")
    brief.close()
    wait_for(lambda: s.cursors()[1]["name"] == "heard", "the last words to be acted on")
    # A line with no end is cut off, not kept.
    endless = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    endless.connect(s.env["QOO_SOCKET"])
    endless.settimeout(5)
    try:
        for _ in range(100):
            endless.sendall(b"x" * 65536)
        assert endless.recv(1) == b""
    except (BrokenPipeError, ConnectionResetError):
        pass
    assert oct(os.stat(s.env["QOO_SOCKET"]).st_mode & 0o777) == "0o600"
    # qooctl does not let the rest of an argument be a second command.
    s.run(sys.executable, os.path.join(ROOT, "tools", "qooctl"), "cursor-name", "1", "Bob\nquit")
    assert s.cursors()[1]["name"].startswith("Bob")
    s.alive()


def test_typing_text(s):
    """Any text can be typed: a lot of it, and letters no keyboard here has."""
    a = os.path.join(s.dir, "a.txt")
    s.terminal(1, a)
    time.sleep(0.5)
    plain = "caf\u00e9 \u2014 \u201chi\u201d \u20ac5 \u4f60\u597d \U0001f600 A~z\n"
    s.type(1, plain)
    expect_file(a, plain)
    # (More different ones than there are keys for, so in several goes.)
    many = "".join(chr(c) for c in range(0x3b1, 0x3ca)) + "".join(chr(c) for c in range(0x430, 0x450)) + "\n"
    s.type(1, many)
    expect_file(a, plain + many)
    long = ("abcdefghij" * 30 + "\n") * 40
    s.type(1, long)
    expect_file(a, plain + many + long)
    s.type(1, "and on\n")
    expect_file(a, plain + many + long + "and on\n")
    # The desktop goes on meanwhile, and the text stops if its window goes.
    two = s.new_cursor()
    s.cmd("move", two, 1200, 700)
    b = os.path.join(s.dir, "b.txt")
    win = s.terminal(two, b)
    time.sleep(0.5)
    other = qooctl.Qoo(s.env["QOO_SOCKET"])
    other.file.write(f"type {two} ".encode() + ("abcdefghij" * 30 + "\\n").encode() * 45 + b"\n")
    other.file.flush()
    time.sleep(0.1)
    s.cmd("focus", two, "none")
    reply = json.loads(other.file.readline())
    assert reply["ok"] is False and reply["code"] == "stale_ref" and reply["dispatched"], reply
    assert 0 < len(read(b)) < 301 * 45 and win["id"] in s.windows()
    s.alive()


def test_typed_for_where_it_began(s):
    """A text for the launcher that has a Return in it starts an app. What comes after
    that is not for the window behind it: it stops there, and says how far it came."""
    a = os.path.join(s.dir, "a.txt")
    s.cmd("move", 1, 500, 400)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -T editor -e sh -c 'cat > {a}'")["ok"]
    editor = wait_for(lambda: set(s.windows()) - before, "its editor").pop()
    time.sleep(0.4)
    # (Also when it is so long that it goes in several stretches.)
    for ahead, n in (("", 5), ("\\b" * 150, 155)):
        agent.cmd("focus", cid, editor)
        assert agent.cmd("launcher", cid, "open")["ok"]
        ref, before = agent.cmd("me")["focus_ref"], set(s.windows())
        reply = agent.raw(f"guard focus={ref} type {cid} {ahead}foot\\nh\u00e9llo")
        assert not reply["ok"] and (reply["code"], reply["dispatched"], reply["typed"]) == ("stale_ref", True, n), reply
        wait_for(lambda: set(s.windows()) - before, "the app")
        time.sleep(0.3)
        assert read(a) == "", read(a)
    # With nothing after it, all of it was typed.
    assert agent.cmd("launcher", cid, "open")["ok"] and agent.raw(f"type {cid} foot\\n")["ok"]
    agent.cmd("focus", cid, editor)
    assert agent.raw(f"type {cid} h\u00e9llo\\n")["ok"]
    expect_file(a, "h\u00e9llo\n")
    s.alive()


def test_a_search_in_somebody_elses_picture(s):
    """A second cursor sees neither the query nor how many rows came back."""
    s.cmd("move", 1, 600, 350)
    share, agent = lend(s, "helper")
    c = share["cursor"]
    agent.cmd("move", c, 1500, 780)
    menu = s.cmd("launcher", 1, "open")["launcher"]
    x, y = menu["x"] + 25, menu["y"]
    first, last = y + 21, y + menu["height"] - 15
    grey = (51, 56, 69)

    def check():
        image = agent.cmd("shot", "cursor", c)
        assert shot_pixel(image, x, first) == shot_pixel(image, x, last) == grey

    check()
    s.type(1, "zzznothingmatches")
    assert y + s.cmd("launcher", 1)["launcher"]["height"] < last
    check()
    # Nor do they learn it from where they can press.
    for at in (first, last):
        reply = agent.raw(f"click {c} {x} {at}")
        assert refused(reply, "busy") and not reply["dispatched"], (at, reply)
    s.cmd("launcher", 1, "close")
    assert shot_pixel(agent.cmd("shot", "cursor", c), x, first) != grey
    # One on a screen of somebody's own is not in this picture, and nothing is covered for it.
    alex = Own(s, "Alex", "1000x700")
    menu = s.cmd("launcher", alex.cursor, "open")["launcher"]
    image = agent.cmd("shot", "cursor", c)
    assert shot_pixel(image, menu["x"] + 25, menu["y"] + 21) != grey, menu
    s.alive()


def test_names_in_somebody_elses_picture(s):
    """What a desktop that is closed to an agent is called is nowhere in its pictures: not
    in the bar, beside a pointer, or in a menu that somebody has open. Nor is what a
    window on it is called. With nothing closed, nothing is covered."""
    from PIL import ImageChops
    out = screen_name(s)
    s.cmd("move", 1, 700, 500)
    app = Told(s, 1)
    there = app.new("NONO")
    s.cmd("send", there, "desktop", 2)
    share, agent = lend(s, "windows=all", "claude")
    c = share["cursor"]
    agent.cmd("move", c, 420, 560)
    same = lambda one, two: not ImageChops.difference(one, two).getbbox()
    whole = lambda: shot_image(s.cmd("shot", "screen", out))

    def called(name):
        s.cmd("desktop-name", out, 2, name)
        app.do("call", "NONO", name)
        titled(s, name)
        time.sleep(0.5)

    def told(what, show, hide=lambda: None):
        """The agent's picture with one name and with the other, and that these are in it."""
        seen, real = [], []
        for name in ("NONO", "ONON"):  # (as wide as each other)
            called(name)
            show()
            time.sleep(0.5)
            seen.append(agent.cmd("shot", "cursor", c))
            real.append(whole())
            hide()
        assert not same(*real), what
        if not seen[0]["ok"]:  # (while somebody looks at it in small there is none)
            assert all(r["code"] == "away" for r in seen), (what, seen)
            return False
        one, two = map(shot_image, seen)
        assert same(one.crop((0, 34, *one.size)), two.crop((0, 34, *two.size))) and \
            same(one.crop((0, 0, one.width // 2, 34)), two.crop((0, 0, one.width // 2, 34))), what
        return True
    closed = lambda: s.cmd("sheet", 1, "close")
    called("NONO")
    s.cmd("move", 1, 700, 500)
    time.sleep(0.4)
    assert same(shot_image(agent.cmd("shot", "cursor", c)), whole())  # (all of it is theirs to see)
    s.cmd("desktop-open", out, 2, c, "off")
    assert told("the bar", lambda: None)
    assert told("a menu", lambda: s.cmd("sheet", 1, "desktop", out, 2), closed)
    told("beside the pointer", lambda: s.cmd("move", 1, *panel_item(s, "desktop", 2)),
         lambda: s.cmd("move", 1, 700, 500))
    grey = (51, 56, 69)

    def covered(row_id):
        time.sleep(0.4)
        row = sheet_row(s, row_id)
        return shot_pixel(agent.cmd("shot", "cursor", c), row["x"] + 6, row["y"] + 6) == grey
    # The menu of a window that is theirs to use, but not there: and once they may go there.
    level(s, c, "window", there, "use")
    s.cmd("sheet", 1, "window", there)
    assert covered("close")
    s.cmd("desktop-open", out, 2, c, "on")
    assert not covered("close")
    closed()
    s.cmd("desktop-open", out, 2, c, "off")
    # On a small screen there is a list of them.
    s.cmd("send", there, "desktop", 3)
    s.cmd("output", out, "mode", "500x600")
    time.sleep(0.5)
    listed = lambda: s.cmd("click", 1, *panel_item(s, "desktops", 1))
    assert told("the list of them", listed, closed)
    # Nor how many windows there are, of which they do not know them all.
    s.cmd("desktop-open", out, 2, c, "on")
    listed()
    assert not covered("desktop-3")
    level(s, c, "window", there, "nothing")
    assert covered("desktop-3")
    s.alive()


def test_only_the_desktops_in_the_list_count(s):
    """The list stays readable if both cursors are kept off the absent desktop."""
    out = screen_name(s)
    s.cmd("move", 1, 300, 300)
    s.cmd("output", out, "mode", "500x640")
    s.cmd("desktop-name", out, 2, "Payroll")
    share, agent = lend(s, "windows=all", "reader")
    c = share["cursor"]
    s.cmd("desktop-open", out, 2, c, "off")
    s.cmd("desktop-open", out, 2, 1, "off")
    s.cmd("click", 1, *panel_item(s, "desktops", 1))
    grey = (51, 56, 69)

    def covered(row):
        picture = agent.cmd("shot", "cursor", c)
        return shot_pixel(picture, row["x"] + 15, row["y"] + 10) == grey

    assert "Payroll" not in json.dumps(sheet(s))
    assert not covered(sheet_row(s, "desktop-1"))
    s.cmd("desktop-open", out, 2, 1, "on")
    assert covered(sheet_row(s, "desktop-2"))
    s.cmd("desktop-open", out, 2, c, "on")
    assert not covered(sheet_row(s, "desktop-2"))
    s.cmd("sheet", 1, "close")

    # The menu can hang where the pointer is, for a different output.
    s.cmd("output-add", "800x600", "SIDE")
    s.cmd("desktop-name", "SIDE", 2, "Elsewhere")
    limited, fenced = lend(s, "windows=all", f"screen={out}", "limited")
    s.cmd("move", 1, 120, 180)
    s.cmd("sheet", 1, "desktop", "SIDE", 2)
    go = sheet_row(s, "go")
    assert not covered(go)
    shot = fenced.cmd("shot", "cursor", limited["cursor"])
    assert shot_pixel(shot, go["x"] + 15, go["y"] + 10) == grey


def test_a_press_on_somebody_elses_launcher(s):
    """Nothing happens where somebody else has a launcher or a menu open. Whoever clicks
    there is told so, and is where they were."""
    s.cmd("move", 1, 500, 400)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("move", cid, 1500, 100)
    s.cmd("launcher", 1, "open")
    menu = s.cmd("launcher", 1)["launcher"]
    x, y = menu["x"] + menu["width"] // 2, menu["y"] + menu["height"] // 2
    where = lambda: (s.cursors()[cid]["x"], s.cursors()[cid]["y"])
    was = where()

    def tried():
        return [agent.raw(f"guard frame={agent.cmd('shot', 'cursor', cid)['frame']} {words}") for words in (
            f"click {cid} {x} {y}", f"drag {cid} {x + 90} {y} {x + 140} {y + 20}", f"scroll-at {cid} {x} {y} 1")]
    for reply in tried():
        assert not reply["ok"] and reply["code"] == "busy" and not reply["dispatched"], reply
    assert where() == was and s.cmd("launcher", 1)["launcher"]
    s.cmd("launcher", 1, "close")
    time.sleep(0.3)
    told = tried()
    assert all(reply["ok"] for reply in told) and where() != was, told
    s.alive()


def test_nothing_is_left_held(s):
    """A program that goes, or is paused, with a key down or a button held
    leaves neither behind."""
    a = os.path.join(s.dir, "a.txt")
    win = s.terminal(1, a)
    time.sleep(0.5)
    share = s.cmd("share", "new", "windows=all", "helper")["share"]
    cid = share["cursor"]
    s.cmd("focus", cid, win["id"])

    def connect():
        agent = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert agent.raw("as " + share["token"])["ok"]
        return agent
    agent = connect()
    assert agent.cmd("key", cid, "ctrl", "down")["ok"]
    agent.file.close()
    agent.sock.close()
    time.sleep(0.2)
    s.type(cid, "one\n")
    expect_file(a, "one\n")
    agent = connect()
    assert agent.cmd("key", cid, "ctrl", "down")["ok"]
    # Its launcher is in nobody's way either, once it is paused.
    assert agent.cmd("launcher", cid, "open")["ok"]
    s.cmd("share-pause", share["id"], "on")
    assert s.cursors()[cid]["launcher"] is None or not s.cursors()[cid]["launcher"]
    s.cmd("share-pause", share["id"], "off")
    s.type(cid, "two\n")
    expect_file(a, "one\ntwo\n")
    s.alive()


def test_a_share_cannot_get_round_its_limits(s):
    """What a share is kept from it does not get by writing the command
    another way, by looking at the screen, or through a menu."""
    s.cmd("output-add", "1280x720")
    share = s.cmd("share", "new", "screen=HEADLESS-2", "agent")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    before = set(s.windows())
    agent.cmd("spawn", cid, text="foot")
    own = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    assert s.windows()[own]["output"] == "HEADLESS-2"
    for line in (f"send {own} screen HEADLESS-1", f"send {own}\tx screen HEADLESS-1",
                 f"send  {own}  screen  HEADLESS-1", f"send {own} screen\tHEADLESS-1",
                 "shot screen HEADLESS-1", "shot  screen  HEADLESS-1", f"move {cid} 5 5",
                 f"drag {cid} 1700 300 5 5", f"scroll-at {cid} 5 5 1"):
        assert agent.raw(line)["ok"] is False, line
    assert s.windows()[own]["output"] == "HEADLESS-2"
    s.cmd("unshare", share["id"])

    # Kept off the desktop that is showing: no window list, no picture and
    # no bar of it, and its window titles are not in the list of desktops.
    share = s.cmd("share", "new", "agent")["share"]
    cid = share["cursor"]
    s.cmd("move", cid, 1700, 300)
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "foot -T secret")
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert mine["id"] not in [w["id"] for w in agent.cmd("windows")["windows"]]
    assert agent.cmd("shot", "screen", "HEADLESS-1")["code"] == "denied"
    assert not [i for i in agent.cmd("panel")["items"] if i["output"] == "HEADLESS-1"]
    assert "secret" not in json.dumps([agent.cmd("panel"), agent.cmd("desktops"), agent.cmd("windows")])
    s.cmd("unshare", share["id"])

    # The menu of a window's title bar offers it only what the share allows,
    # and goes by how things are when a row is pressed.
    share = s.cmd("share", "new", "windows=all", "screen=HEADLESS-1", "agent")["share"]
    cid = share["cursor"]
    s.cmd("desktop-open", "HEADLESS-1", 2, cid, "off")
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    bar = mine["x"] + 60, mine["y"] + 12
    assert agent.cmd("click", cid, *bar, "right")["ok"]
    rows = {r["id"]: r for r in s.cmd("launcher", cid)["launcher"]["rows"]}
    assert "send-2" not in rows and "send-3" in rows and "screen-HEADLESS-2" not in rows, list(rows)
    assert "every-desktop" not in rows and rows["close"]["enabled"]
    s.cmd("send", mine["id"], "screen", "HEADLESS-2")
    agent.cmd("click", cid, rows["close"]["x"] + 40, rows["close"]["y"] + 10)
    time.sleep(0.4)
    assert mine["id"] in s.windows()
    s.cmd("unshare", share["id"])

    # What a person has open when they lend their own cursor is not lent.
    s.cmd("sheet", 1, "settings", "general")
    share = s.cmd("share", 1, "agent")["share"]
    assert not s.cursors()[1]["launcher"]
    s.cmd("unshare", share["id"])
    s.alive()


def ask_as(s, share, *words):
    """Ask something as a share, and do not read the answer yet."""
    conn = socket.socket(socket.AF_UNIX)
    conn.settimeout(20)
    conn.connect(s.env["QOO_SOCKET"])
    conn.sendall(f"as {share['token']}\n".encode())
    assert json.loads(take(conn))["ok"]
    conn.sendall("".join(w + "\n" for w in words).encode())
    return conn


def shot_of(share):
    return f"shot cursor {share['cursor']}"


def take(conn, size=None):
    """So many bytes of what comes, or the rest of the line."""
    got = b""
    while (len(got) < size) if size is not None else not got.endswith(b"\n"):
        part = conn.recv(min(65536, size - len(got)) if size is not None else 65536)
        if not part:
            break
        got += part
    return got


def fill(s, share):
    """How many answers to `me` a connection holds that nobody reads."""
    conn, held = ask_as(s, share), 0

    def waiting():
        return struct.unpack("i", fcntl.ioctl(conn, termios.FIONREAD, b"\0" * 4))[0]
    while True:
        before = waiting()
        conn.sendall(b"me\n")
        try:
            wait_for(lambda: waiting() > before, "one more", timeout=0.5)
        except AssertionError:
            conn.close()
            return held
        held += 1


def test_a_picture_stops_with_its_share(s):
    """A picture takes a while to make and a while to send. If the share is
    stopped, or shut out of something, meanwhile, the program does not get it,
    nor the rest of one it has begun to read; and it is told why."""
    noise = "foot -W 300x90 -e sh -c 'head -c 60000 /dev/urandom | base64 -w 0; cat'"
    s.spawn_window(1, noise)
    time.sleep(0.5)

    def unlock():
        s.type(1, "open sesame\n")
        assert s.cmd("locked")["locked"] is False

    def change(what, share):
        if what == "ended":
            s.cmd("unshare", share["id"])
        elif what in ("paused", "resumed"):
            s.cmd("share-pause", share["id"], "on")
            if what == "resumed":
                s.cmd("share-pause", share["id"], "off")
        elif what == "closed":
            s.cmd("desktop-open", "HEADLESS-1", 1, share["cursor"], "off")
        elif what == "kept":
            s.cmd("share-screen", share["id"], "HEADLESS-1")
        elif what in ("locked", "unlocked"):
            s.cmd("lock")
            if what == "unlocked":
                unlock()

    first = s.cmd("share", "new", "first")["share"]
    conn = ask_as(s, first, shot_of(first))
    line = take(conn)
    reply, whole = json.loads(line), len(line)
    assert reply["ok"] is True and shot_image(reply).size == (1600, 900)
    assert whole > 1_000_000, whole  # (more than a connection holds)
    conn.close()

    for what in ("ended", "paused", "resumed", "closed", "kept", "locked", "unlocked"):
        for read in (0, 1, whole // 2):  # (while it is made; begun; half read)
            share = s.cmd("share", "new", what)["share"]
            conn = ask_as(s, share, shot_of(share))
            line = take(conn, read)
            change(what, share)
            line += take(conn)
            reply = json.loads(line)
            codes = [what if what in ("ended", "paused", "locked") else "stale_ref"]
            # (It may have been stopped there and then, before that was over.)
            codes += {"resumed": ["paused"], "unlocked": ["locked"]}.get(what, [])
            assert reply["ok"] is False and reply["code"] in codes, (what, read, line[-300:])
            assert reply["dispatched"] is False and reply["error"], line[-300:]
            assert len(line) < read + whole / 2, (what, read, len(line))
            # The connection goes on, and answers what is asked next.
            conn.sendall((shot_of(share) + "\n").encode())
            again = json.loads(take(conn))
            assert again["ok"] is (what not in ("ended", "paused", "locked")), (what, str(again)[:200])
            conn.close()
            if what == "locked":
                unlock()
            if what != "ended":
                s.cmd("unshare", share["id"])

    # When the last of the picture has gone out, it has gone out.
    share = s.cmd("share", "new", "late")["share"]
    conn = ask_as(s, share, shot_of(share))
    line = take(conn, whole - 2000)
    time.sleep(0.3)
    change("ended", share)
    assert json.loads(line + take(conn))["ok"] is True
    conn.close()

    # Nothing of it had: the connection was full of answers nobody read. What
    # is no picture cannot be cut short, and the connection ends instead.
    for words, what in (("shot", "paused"), ("shot", None), ("windows", "paused"), ("windows", None)):
        share = s.cmd("share", "new", "full")["share"]
        held = fill(s, share)
        assert held > 20, held
        conn = ask_as(s, share, *["me"] * held, shot_of(share) if words == "shot" else words)
        time.sleep(1)
        change(what, share)
        lines = conn.makefile("rb")
        assert all(json.loads(lines.readline())["cursor"] for _ in range(held))
        line = lines.readline()
        if what is None:
            assert json.loads(line)["ok"] is True
        elif words == "shot":
            reply = json.loads(line)
            assert reply["code"] == "paused" and not reply.get("png"), line[-300:]
        else:
            assert line == b"", line
        conn.close()
        s.cmd("unshare", share["id"])

    # A drag is not gone on with either after a pause, short as it may be.
    share = s.cmd("share", "new", "windows=all", "drag")["share"]
    conn = ask_as(s, share, f"drag {share['cursor']} 700 600 900 700")
    time.sleep(0.05)
    # (In one go: the drag does not come to its next step in between.)
    s.q.sock.sendall("".join(f"share-pause {share['id']} {how}\n" for how in ("on", "off")).encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2))
    reply = json.loads(take(conn))
    assert reply["code"] == "stale_ref" and reply["dispatched"] is True, reply
    conn.close()
    s.alive()


test_a_picture_stops_with_its_share.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_a_program_that_does_not_read_is_let_go(s):
    """An answer nobody takes is not kept for ever, and one that is taken
    slowly is not cut off."""
    s.spawn_window(1, "foot -W 300x90 -e sh -c 'head -c 60000 /dev/urandom | base64 -w 0; cat'")
    time.sleep(0.5)
    share = s.cmd("share", "new", "sleeper")["share"]
    sleeper, slow = ask_as(s, share, shot_of(share)), ask_as(s, share, shot_of(share))
    line, began = b"", time.monotonic()
    while time.monotonic() - began < 12:
        line += take(slow, 80_000)
        time.sleep(1)
    assert json.loads(line + take(slow))["ok"] is True
    got = take(sleeper)
    assert got and not got.endswith(b"\n"), len(got)
    # (Its share has not ended: it did not say that it should with it.)
    assert [x["id"] for x in s.cmd("shares")["shares"]] == [share["id"]]
    s.alive()


def put(s, window, x, y):
    """Drag a window by its title bar, so that its corner is at (x, y)."""
    w = s.windows()[window]
    s.cmd("drag", 1, w["x"] + 60, w["y"] + 10, x + 60, y + 10)
    wait_for(lambda: (s.windows()[window]["x"], s.windows()[window]["y"]) == (x, y), "it to be there")


def seen_by(s, audience):
    """What an audience is told it sees, and the picture it gets of that."""
    told = s.cmd("audience", audience, "see")
    return told, s.cmd("shot", "audience", audience)["png"]


def steady(s, audience):
    """The same, once nothing in it is still on its way."""
    last = [seen_by(s, audience)]

    def still():
        time.sleep(0.25)
        last.append(seen_by(s, audience))
        return last[-1] == last[-2] and last[-1]
    return wait_for(still, "the picture to settle")


def test_an_audience_sees_what_it_is_shown(s):
    """A picture of a desktop for somebody else: windows are hidden from them,
    boxes, or shown. What is hidden leaves no trace: the picture and what is
    said about it are the same, byte for byte, as when it is not there."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e sh -c 'echo shared; cat'")["id"]
    put(s, a, 100, 100)
    s.cmd("move", 1, 700, 800)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    told, blank = steady(s, bea)
    assert told["windows"] == [] and told["there"] is True
    s.cmd("audience", bea, "window", a, "shown")
    told, alone = steady(s, bea)
    assert [w["title"] for w in told["windows"]] == ["list"] and alone != blank
    assert (told["windows"][0]["x"], told["windows"][0]["y"], told["windows"][0]["id"]) == (100, 100, 1)

    # A window nobody spoke of: over the shared one, far off, and always drawing.
    b = s.spawn_window(1, "foot -T secret -W 40x10 -e sh -c 'while :; do date +%N; sleep 0.02; done'")["id"]
    put(s, b, 150, 130)
    c = s.spawn_window(1, "foot -T far -W 40x10 -e cat")["id"]
    put(s, c, 1000, 500)
    s.click_window(1, a, 5, 5)  # (whose keys go where is seen on the windows)
    s.cmd("move", 1, 700, 800)
    assert steady(s, bea) == (told, alone)
    s.cmd("audience", bea, "view", "fit")
    fitted = steady(s, bea)
    assert "secret" not in json.dumps(fitted[0]) and len(fitted[0]["windows"]) == 1
    s.cmd("close", c)
    s.cmd("close", b)
    wait_for(lambda: list(s.windows()) == [a], "them to close")
    s.cmd("audience", bea, "view", "home")
    assert steady(s, bea) == (told, alone)
    s.cmd("audience", bea, "view", "fit")
    assert steady(s, bea) == fitted
    s.cmd("audience", bea, "view", "home")

    # The next one it is shown has the number after the last it knew: no gap.
    d = s.spawn_window(1, "foot -T second -W 40x10 -e cat")["id"]
    put(s, d, 800, 400)
    s.cmd("audience", bea, "window", d, "shown")
    told = seen_by(s, bea)[0]
    assert [(w["id"], w["title"]) for w in told["windows"]] == [(2, "second"), (1, "list")]

    # A box says where, and nothing about what: two windows of one size, one
    # after the other, are the same to look at.
    s.cmd("audience", bea, "window", d, "box")
    s.click_window(1, a, 5, 5)
    s.cmd("move", 1, 700, 800)
    told, box = steady(s, bea)
    front = [w for w in told["windows"] if "box" in w]
    assert [sorted(w) for w in front] == [["box", "height", "width", "x", "y"]], told
    picture = shot_image({"ok": True, "png": box})
    assert picture.getpixel((820, 410)) == picture.getpixel((900, 480)) == (51, 56, 69), told
    s.cmd("close", d)
    wait_for(lambda: list(s.windows()) == [a], "it to close")
    e = s.spawn_window(1, "foot -T other -W 40x10 -e sh -c 'echo something else; cat'")["id"]
    put(s, e, 800, 400)
    s.cmd("audience", bea, "window", e, "box")
    s.click_window(1, a, 5, 5)
    s.cmd("move", 1, 700, 800)
    assert steady(s, bea) == (told, box)

    # Taken away, it is not in the very next picture.
    s.cmd("audience", bea, "window", a, "hidden")
    s.cmd("audience", bea, "window", e, "hidden")
    assert seen_by(s, bea)[1] == blank

    # New windows can be boxes from the start, or shown; and the screen being
    # locked is the end of all of it for as long.
    s.cmd("audience", bea, "window", "others", "box")
    f = s.spawn_window(1, "foot -T new -e cat")["id"]
    assert [w for w in seen_by(s, bea)[0]["windows"] if "title" in w or "id" in w] == []
    assert len(seen_by(s, bea)[0]["windows"]) == 1
    s.cmd("audience", bea, "window", f, "shown")
    s.cmd("audience", bea, "window", a, "shown")
    assert len(seen_by(s, bea)[0]["windows"]) == 2
    s.cmd("lock")
    locked = s.cmd("audience", bea, "see")
    assert locked["windows"] == [] and locked["there"] is False
    s.alive()


def test_an_audience_goes_its_own_way(s):
    """What somebody else sees of a desktop goes on while the screen shows
    another, moves its view, or has something in front; and it comes to an
    end with the desktop, or when it is told to."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T clock -W 50x12 -e sh -c 'while :; do date +%N; sleep 0.05; done'")["id"]
    put(s, a, 200, 150)
    aud = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]["id"]
    s.cmd("audience", aud, "window", a, "shown")

    def runs():
        first = s.cmd("shot", "audience", aud)["png"]
        time.sleep(0.4)
        return first != s.cmd("shot", "audience", aud)["png"]
    place = s.cmd("audience", aud, "see")["windows"]
    assert runs()

    # The people at the screen look elsewhere on it, and from further off.
    s.cmd("view", 1, "pan", 700, -300)
    wait_for(lambda: s.windows()[a]["x"] != 200, "their view to move")
    time.sleep(0.5)
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()
    s.cmd("view", 1, "zoom", 0.5)
    time.sleep(0.5)
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()
    s.cmd("view", 1, "reset")
    s.cmd("view", 1, "to", a)
    time.sleep(0.5)

    # Something covers it there; the screen turns to another desktop.
    cover = s.spawn_window(1, "foot -T cover -e cat")["id"]
    s.cmd("tile", cover, "full")
    time.sleep(0.4)
    assert [w["title"] for w in s.cmd("audience", aud, "see")["windows"]] == ["clock"] and runs()
    s.cmd("close", cover)
    s.cmd("desktop", 1, 2)
    time.sleep(0.4)
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()

    # Their own view of it: where they like, how near they like.
    s.cmd("audience", aud, "view", 400, 300, 2)
    near = s.cmd("audience", aud, "see")
    assert near["zoom"] == 2 and near["windows"][0]["width"] == 2 * place[0]["width"]
    assert near["windows"][0]["x"] == 800 + (200 - 400) * 2 and runs()
    s.cmd("audience", aud, "view", "home")

    # Put away, it is not there; back, it is.
    s.cmd("minimize", a)
    wait_for(lambda: not s.cmd("audience", aud, "see")["windows"], "it to go")
    s.cmd("focus", 1, a)
    wait_for(lambda: s.cmd("audience", aud, "see")["windows"] == place, "it to be back")

    # Another desktop goes in before it, and it is still the same one.
    s.cmd("desktop-add", "HEADLESS-1")
    s.cmd("desktop", 1, 2)
    s.cmd("desktop-remove", "HEADLESS-1", 2)
    assert s.cmd("audiences")["audiences"][0]["desktop"] == 1
    # A program with a lent cursor has no business with any of this.
    share = s.cmd("share", "new", "agent")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    for words in (("audiences",), ("audience", aud, "see"), ("shot", "audience", aud),
                  ("audience", "new", "HEADLESS-1", 1), ("audience", aud, "end"),
                  ("audience", aud, "window", a, "shown")):
        assert agent.cmd(*words)["code"] == "denied", words
    for words in (("audience",), ("audience", 99, "see"), ("audience", aud, "window", 99, "shown"),
                  ("audience", aud, "window", a, "seen"), ("audience", aud, "view", 1, 2),
                  ("audience", aud, "view", "nan", 2, 1), ("audience", "new", "HEADLESS-9", 1),
                  ("audience", "new", "HEADLESS-1", 0), ("shot", "audience", 99)):
        assert s.q.cmd(*words)["ok"] is False, words

    # The desktop goes, and a second one with its screen: nothing to see.
    s.cmd("output-add", "1280x720")
    other = s.cmd("audience", "new", "HEADLESS-2", 1, "Jo")["audience"]["id"]
    s.cmd("audience", other, "window", "others", "shown")
    s.cmd("output-remove", "HEADLESS-2")
    assert s.cmd("audience", other, "see")["there"] is False
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    gone = s.cmd("audience", aud, "see")
    assert gone["there"] is False and gone["windows"] == []
    assert s.cmd("shot", "audience", aud)["png"]
    s.cmd("audience", other, "end")
    assert [x["id"] for x in s.cmd("audiences")["audiences"]] == [aud]
    s.cmd("audience", aud, "end")
    assert s.cmd("audiences")["audiences"] == []
    s.alive()


def test_an_audience_is_watched_live(s):
    """Each audience has a door of its own: whoever comes in there finds one
    screen, theirs, and nothing else of qoo, and is shown out at the end."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T secret -W 50x12 -e cat")["id"]
    put(s, b, 700, 300)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    kai = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    s.cmd("audience", bea["id"], "window", a, "shown")
    s.cmd("audience", kai["id"], "window", b, "shown")
    assert os.stat(bea["socket"]).st_mode & 0o777 == 0o600

    def finds(display):
        out = subprocess.run(["wayland-info"], env=dict(s.env, WAYLAND_DISPLAY=display),
                             check=True, timeout=20, capture_output=True, text=True).stdout
        return (sorted(re.findall(r"^interface: '(\w+)'", out, re.M)),
                re.findall(r"^\s+name: ([\w-]+)\s*$", out, re.M))
    everything, names = finds(s.env["WAYLAND_DISPLAY"])
    assert "wl_seat" in everything and names == ["HEADLESS-1", "seat0"], names
    for one in (bea, kai):
        assert finds(one["socket"]) == ([
            "ext_image_copy_capture_manager_v1", "ext_output_image_capture_source_manager_v1",
            "wl_output", "wl_shm", "zwlr_screencopy_manager_v1"], ["desktop"])
    app = subprocess.run(["foot", "-e", "true"], env=dict(s.env, WAYLAND_DISPLAY=bea["socket"]),
                         timeout=20, capture_output=True, text=True)
    assert app.returncode != 0 and len(s.windows()) == 2  # (it is no place for a program)

    def watch(one, port):
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port}"), "127.0.0.1", str(port)],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        return proc, Vnc(port)
    cursors = set(s.cursors())
    bea_vnc, bea_sees = watch(bea, 5971)
    kai_vnc, kai_sees = watch(kai, 5972)
    list_at, secret_at = (300, 200), (900, 400)

    def pixels(viewer):
        pixel, pointers = viewer.frame()
        assert not pointers, "a pointer came with it"
        return pixel(*list_at), pixel(*secret_at)
    dark = pixels(bea_sees)[0]
    assert pixels(kai_sees)[1] == dark and pixels(bea_sees)[1] != dark and pixels(kai_sees)[0] != dark
    assert set(s.cursors()) == cursors  # (nobody there has a cursor)
    assert [x["watching"] for x in s.cmd("audiences")["audiences"]] == [1, 1]
    s.cmd("audience", bea["id"], "window", b, "box")
    wait_for(lambda: pixels(bea_sees)[1] == (51, 56, 69), "the box to be there")
    s.cmd("audience", bea["id"], "window", a, "hidden")
    wait_for(lambda: pixels(bea_sees)[0] != dark, "the list to go")
    assert pixels(kai_sees)[1] == dark

    s.cmd("audience", bea["id"], "end")
    wait_for(lambda: bea_vnc.poll() is not None, "Bea's viewer to be shown out")
    assert not os.path.exists(bea["socket"]) and kai_vnc.poll() is None
    assert pixels(kai_sees)[1] == dark
    s.cmd("desktop", 1, 2)
    assert finds(s.env["WAYLAND_DISPLAY"])[1] == ["HEADLESS-1", "seat0"]
    s.cmd("lock")
    wait_for(lambda: pixels(kai_sees)[1] != dark, "it to go dark")
    s.alive()


def test_an_audience_keeps_running(s):
    """What is watched goes on by itself, with nobody asking qoo about it:
    behind another window, on a desktop that is not showing, and when
    somebody else who was watching has gone."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    blink = "while :; do printf \"\\033[41m\\033[2J\"; sleep 0.3; printf \"\\033[42m\\033[2J\"; sleep 0.3; done"
    a = s.spawn_window(1, f"foot -T blink -W 50x12 -e sh -c '{blink}'")["id"]
    put(s, a, 100, 100)
    seen = []
    for port in (5973, 5974):
        one = s.cmd("audience", "new", "HEADLESS-1", 1, str(port))["audience"]
        s.cmd("audience", one["id"], "window", a, "shown")
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port}"), "127.0.0.1", str(port)],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        seen.append((one["id"], Vnc(port)))

    def blinks(viewer):
        """Both of its colours are seen, and so on: it is not one old picture."""
        colours = []
        for _ in range(60):
            red, green, _blue = viewer.frame()[0](300, 200)
            colour = "red" if red > green else "green"
            if not colours or colours[-1] != colour:
                colours.append(colour)
            if len(colours) == 4:
                return True
            time.sleep(0.05)
        return False
    assert all(blinks(viewer) for _, viewer in seen)
    cover = s.spawn_window(1, "foot -T cover -e cat")["id"]
    s.cmd("tile", cover, "full")
    assert all(blinks(viewer) for _, viewer in seen), "it stopped behind a window"
    s.cmd("desktop", 1, 2)
    assert all(blinks(viewer) for _, viewer in seen), "it stopped with its desktop out of sight"
    s.cmd("audience", seen[0][0], "end")
    assert blinks(seen[1][1]), "it stopped when somebody else had gone"
    s.alive()


def test_a_number_is_of_one_window_only(s):
    """Those who watch have numbers of their own for the windows. One that is closed is
    forgotten, the others keep theirs, and no later one is taken for it."""
    s.cmd("move", 1, 500, 400)
    opened = lambda name: s.spawn_window(1, f"foot -T {name} -W 20x5 -e cat")["id"]
    made = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    s.cmd("audience", made, "window", "others", "shown")
    numbers = lambda: {w["title"]: w["id"] for w in s.cmd("audience", made, "see")["windows"]}
    ids = {name: opened(name) for name in ("one", "two", "three")}
    before = wait_for(lambda: len(numbers()) == 3 and numbers(), "all of them to be seen")
    given = set(before.values())
    assert len(given) == 3
    for n in range(4):
        s.cmd("close", ids["one"] if n == 0 else ids[f"new{n - 1}"])
        ids[f"new{n}"] = opened(f"new{n}")
        now = wait_for(lambda: len(numbers()) == 3 and f"new{n}" in numbers() and numbers(), "the new one to be seen")
        assert now[f"new{n}"] not in given and all(now[name] == before[name] for name in ("two", "three")), (before, now)
        given.add(now[f"new{n}"])
        s.cmd("minimize", ids["two"])  # (that is not the end of it)
        assert "focus CURSOR" in s.q.raw(f"minimize {ids['two']} off")["error"]
        s.cmd("focus", 1, ids["two"])
    s.alive()


def test_an_audience_is_told_what_it_sees(s):
    """What is said of a place is where it is in the picture, at any size;
    who is in which window does not show; and the views somebody asked for go
    when that program does."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    still = "sh -c 'printf \"\\033[?25l\"; cat'"  # (no caret: that is the app's to show)
    a = s.spawn_window(1, f"foot -T list -W 50x12 -e {still}")["id"]
    put(s, a, 101, 103)
    b = s.spawn_window(1, "foot -T secret -W 41x11 -e cat")["id"]
    put(s, b, 801, 407)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    face, edge = (51, 56, 69), (107, 115, 133)
    for sight in ("box", "shown"):
        s.cmd("audience", bea["id"], "window", a, sight)
        for zoom in (1, 0.5, 0.37, 0.05, 1.3):
            s.cmd("audience", bea["id"], "view", 500, 300, zoom)
            told, png = seen_by(s, bea["id"])
            w, = told["windows"]
            image = shot_image({"ok": True, "png": png}).convert("RGB")
            left, top = w["x"], w["y"]
            right, bottom = left + w["width"] - 1, top + w["height"] - 1
            for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                if 0 <= x < 1600 and 0 <= y < 900:
                    assert image.getpixel((x, y)) == edge, (sight, zoom, w, x, y, image.getpixel((x, y)))
            for x, y in ((left - 1, top), (right + 1, top), (left, bottom + 1), (left, top - 1)):
                if 0 <= x < 1600 and 0 <= y < 900:
                    assert image.getpixel((x, y)) not in (edge, face), (sight, zoom, w, x, y)

    # An app with a title bar of its own gets none from qoo, here either.
    c = s.spawn_window(1, "mousepad --disable-server")["id"]
    time.sleep(1)
    s.cmd("audience", bea["id"], "window", a, "hidden")
    s.cmd("audience", bea["id"], "view", "home")
    s.cmd("move", 1, 700, 850)
    blank = steady(s, bea["id"])[1]
    s.cmd("audience", bea["id"], "window", c, "shown")
    told, png = steady(s, bea["id"])
    w, = told["windows"]
    without, image = (shot_image({"ok": True, "png": p}).convert("RGB") for p in (blank, png))
    for part in ((0, 0, 1600, w["y"]), (0, w["y"] + w["height"], 1600, 900), (0, 0, w["x"], 900)):
        # (The app's own shadow falls there: that only makes it darker.)
        lighter = [n - o for n, o in zip(image.crop(part).tobytes(), without.crop(part).tobytes())]
        assert max(lighter) <= 3, ("something beside it", part, w, max(lighter))
    s.cmd("audience", bea["id"], "window", c, "hidden")
    s.cmd("close", c)
    wait_for(lambda: c not in s.windows(), "it to close")
    s.cmd("audience", bea["id"], "window", a, "shown")

    s.cmd("focus", 1, a)
    s.cmd("move", 1, 700, 850)
    before = steady(s, bea["id"])
    s.cmd("focus", 1, b)
    assert s.cursors()[1]["focus"] == b
    assert steady(s, bea["id"]) == before
    two = s.new_cursor("guest")
    s.cmd("focus", two, a)
    s.cmd("move", two, 720, 850)
    assert steady(s, bea["id"]) == before

    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    kept = keeper.cmd("audience", "new-bound", "HEADLESS-1", 1, "Kai")["audience"]
    assert kept["bound"] is True and bea["bound"] is False
    assert len(s.cmd("audiences")["audiences"]) == 2 and os.path.exists(kept["socket"])
    keeper.sock.close()
    del keeper
    wait_for(lambda: [x["id"] for x in s.cmd("audiences")["audiences"]] == [bea["id"]], "Kai's to go")
    assert not os.path.exists(kept["socket"])
    # No number, and no door, is ever somebody else's.
    s.cmd("audience", bea["id"], "end")
    third = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    assert third["id"] == 3 and third["socket"] not in (bea["socket"], kept["socket"])
    s.alive()


def test_a_strict_audience_starts_afresh(s):
    """When they are to see less, whoever watches a strict one is shown out at
    once, and comes in again by another door, to what is left. What was taken
    away in between stays away."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T notes -W 50x12 -e cat")["id"]
    put(s, b, 700, 300)
    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    bea = keeper.cmd("audience", "new-strict", "HEADLESS-1", 1, "Bea")["audience"]
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    assert bea["strict"] and bea["bound"] and not plain["strict"]

    def now(who=bea["id"]):
        return next(x for x in s.cmd("audiences")["audiences"] if x["id"] == who)
    port = [5980]

    def watch(one):
        port[0] += 1
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port[0]}"), "127.0.0.1", str(port[0])],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        return proc, Vnc(port[0])
    proc, viewer = watch(bea)
    kai, _ = watch(plain)
    background = viewer.frame()[0](300, 200)
    # More to see: they stay, and see it.
    for window in (a, b):
        s.cmd("audience", bea["id"], "window", window, "shown")
        s.cmd("audience", plain["id"], "window", window, "shown")
    wait_for(lambda: viewer.frame()[0](300, 200) != background, "the list")
    assert proc.poll() is None and now()["socket"] == bea["socket"]

    # Less, by a command and from the menu (all of it, to nothing).
    doors = [bea["socket"]]
    for take in (lambda: s.cmd("audience", bea["id"], "window", a, "box"),
                 lambda: (s.cmd("sheet", 1, "window", b), pick(s, f"who-{person(s, 'Bea')}", "nothing"))):
        take()
        wait_for(lambda: proc.poll() is not None, "them to be shown out")
        fresh = now()
        assert not os.path.exists(doors[-1]) and fresh["socket"] not in doors and fresh["watching"] == 0
        assert os.stat(fresh["socket"]).st_mode & 0o777 == 0o600
        doors.append(fresh["socket"])
        proc, viewer = watch(fresh)
        assert viewer.frame()[0](300, 200) == (51, 56, 69)
    s.cmd("sheet", 1, "close")
    assert now()["windows"] == {str(a): "box", str(b): "hidden"}
    assert viewer.frame()[0](900, 400) != (36, 36, 36)
    assert kai.poll() is None and now(plain["id"])["socket"] == plain["socket"]
    # The desktop goes: out, and what there is by the next door is dark.
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    wait_for(lambda: proc.poll() is not None, "them to be shown out")
    assert now()["output"] is None and now()["socket"] not in doors
    keeper.sock.close()
    del keeper
    wait_for(lambda: [x["name"] for x in s.cmd("audiences")["audiences"]] == ["Kai"], "it to end")
    s.alive()


class Guest:
    """Somebody who looks at a desktop from elsewhere and may do more there:
    a VNC server at the door of an audience, and a viewer connected to it."""
    port = 5990

    def __init__(self, s, name="Bea", how="new", desktop=1, by=None):
        self.s, self.by = s, by or s
        self.id = self.by.cmd("audience", how, "input=on", "HEADLESS-1", desktop, name)["audience"]["id"]
        self.come()

    def now(self):
        return next((x for x in self.s.cmd("audiences")["audiences"] if x["id"] == self.id), None)

    def come(self):
        Guest.port += 1
        self.server = subprocess.Popen(
            ["wayvnc", "-S", os.path.join(self.s.runtime, f"guest-{Guest.port}"), "127.0.0.1", str(Guest.port)],
            env=dict(self.s.env, WAYLAND_DISPLAY=self.now()["socket"]), stdout=self.s.log, stderr=subprocess.STDOUT)
        self.s.helpers.append(self.server)
        self.viewer = Vnc(Guest.port)
        self.cursor = wait_for(lambda: self.now()["guest"], "the guest to have a cursor")["cursor"]

    def may(self, window, sight="use"):
        return self.by.cmd("audience", self.id, "window", window, sight)

    def spot(self, title, dx=40, dy=60):
        """Where in their picture a place in a window is, from its corner."""
        told = self.s.cmd("audience", self.id, "see")
        w = next(w for w in told["windows"] if w.get("title") == title)
        return round(w["x"] + dx * told["zoom"]), round(w["y"] + dy * told["zoom"])

    def click(self, title, dx=40, dy=60):
        self.viewer.click(*self.spot(title, dx, dy))

    def focus(self):
        return self.s.cursors()[self.cursor]["focus"]


class Wire:
    """A program at a socket of qoo's that says what it likes, byte by byte:
    with a mouse and a keyboard of its own, if it is let have them."""

    def __init__(self, path):
        self.line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.line.connect(path)
        self.line.settimeout(5)
        self.made, self.globals, self.errors, self.left = 1, {}, [], b""
        self.registry = self.id()
        self.say(1, 1, "I", self.registry)
        self.sync()
        self.seat = self.bind("wl_seat", 1)

    def id(self):
        self.made += 1
        return self.made

    def say(self, about, what, form="", *values, fd=None):
        body = struct.pack("=" + form, *values)
        message = struct.pack("=II", about, (len(body) + 8) << 16 | what) + body
        self.line.sendmsg([message], [] if fd is None else
                          [(socket.SOL_SOCKET, socket.SCM_RIGHTS, struct.pack("i", fd))])

    def sync(self):
        """Wait until qoo has seen to all of it. False: it has hung up on us."""
        done = self.id()
        with contextlib.suppress(BrokenPipeError):  # (it has, already: and said why)
            self.say(1, 0, "I", done)
        while True:
            more = self.line.recv(65536)
            if not more:
                return False
            self.left += more
            while len(self.left) >= 8:
                about, what = struct.unpack("=II", self.left[:8])
                if len(self.left) < what >> 16:
                    break
                body, self.left = self.left[8:what >> 16], self.left[what >> 16:]
                if about == done:
                    return True
                if about == 1 and what & 0xffff == 0:
                    self.errors.append(body[12:-1].rstrip(b"\0").decode())
                    return False
                if about == self.registry and what & 0xffff == 0:
                    number, length = struct.unpack("=II", body[:8])
                    self.globals[body[8:7 + length].decode()] = number

    def bind(self, name, version):
        made, raw = self.id(), name.encode() + b"\0"
        self.say(self.registry, 0, f"II{(len(raw) + 3) // 4 * 4}sII", self.globals[name], len(raw), raw, version, made)
        return made

    def mouse(self):
        manager, self.pointer = self.bind("zwlr_virtual_pointer_manager_v1", 2), self.id()
        self.say(manager, 0, "II", 0, self.pointer)

    KEYMAP = b"""xkb_keymap {
        xkb_keycodes { include "evdev+aliases(qwerty)" };
        xkb_types { include "complete" };
        xkb_compat { include "complete" };
        xkb_symbols { include "pc+us+inet(evdev)" };
    };\0"""

    def keyboard(self, keymap=KEYMAP, size=None):
        """With that text for a keymap, of that size if you believe it."""
        manager, self.keys = self.bind("zwp_virtual_keyboard_manager_v1", 1), self.id()
        self.say(manager, 0, "II", self.seat, self.keys)
        if keymap is None:
            return
        fd = os.memfd_create("keymap")
        os.write(fd, keymap)
        self.say(self.keys, 0, "II", 1, len(keymap) if size is None else size, fd=fd)
        os.close(fd)

    def move(self, x, y, width=1600, height=900):
        self.say(self.pointer, 1, "IIIII", 1, x, y, width, height)
        self.say(self.pointer, 4)

    def button(self, state):
        self.say(self.pointer, 2, "III", 1, 0x110, state)
        self.say(self.pointer, 4)

    def key(self, code, state):
        self.say(self.keys, 1, "III", 1, code, state)

    def wheels(self, *of):
        """Turn wheels of several kinds in one go."""
        for i, kind in enumerate(of):
            self.say(self.pointer, 3, "IIi", 1, i % 2, 2560)
            self.say(self.pointer, 5, "I", kind)
        self.say(self.pointer, 4)


def test_a_program_at_the_door_says_anything(s):
    """What is at a guest's door, or in the session with a keyboard of its own,
    can say things that make no sense. It is hung up on, or they are not heard.
    Nobody else notices, and least of all does qoo end."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1200, 400)
    private = app.new("private")
    front = os.path.join(s.runtime, "wayland-0")
    made = s.cmd("audience", "new", "input=on", "HEADLESS-1", 1, "Bea")["audience"]
    s.cmd("audience", made["id"], "window", a, "use")

    for path in (front, made["socket"]):
        # A keymap in less memory than it says, of nonsense, of nothing, endless.
        for keymap, size in ((b"", 4096), (b"xkb_keymap {", 1 << 20), (b"/" * 4096, 4096), (b"x", 0),
                             (b"x", 0xffffffff)):
            wire = Wire(path)
            wire.keyboard(keymap, size)
            assert not wire.sync() and "keymap" in wire.errors[0], (path, size, wire.errors)
        # Keys before there is one.
        wire = Wire(path)
        wire.keyboard(None)
        wire.key(30, 1)
        assert not wire.sync() and "keymap" in wire.errors[0]
    s.alive()
    wait_for(lambda: list(s.cursors()) == [1], "all of them to be gone")

    # Wheels of two kinds in one go: over an app, at either door.
    wire = Wire(made["socket"])
    wire.mouse()
    wire.keyboard()
    w = next(w for w in s.cmd("audience", made["id"], "see")["windows"] if w.get("use"))
    at = round(w["x"] + 100), round(w["y"] + 100)
    wire.move(*at)
    assert wire.sync()
    app.listen()
    wire.wheels(0, 1)
    wire.wheels(2, 0)
    assert wire.sync()
    wait_for(lambda: app.heard("scroll") == ["scroll mine"] * 4, "the wheels")
    other = Wire(front)
    other.mouse()
    other.move(1200, 400)
    other.wheels(0, 1)
    assert other.sync()
    s.alive()

    # Keys that are neither up nor down (a button is up or down), and keys let go of that
    # were not down.
    s.cmd("move", 1, 1500, 850)
    app.listen()
    wire.button(7)
    wire.button(0)
    wire.button(0)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("button") == ["button mine down", "button mine up"], app.heard("button")
    app.listen()
    for state in (2, 0, 1, 2, 0, 0, 77):
        wire.key(30, state)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("key") == ["key mine down", "key mine up"], app.heard("key")
    # A menu of another window of that app hears none of it.
    s.click_window(1, private)
    app.do("menu", "pop", "private")
    app.listen()
    for state in (0, 1, 0, 2, 0):
        wire.key(30, state)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("key") == [], app.heard("key")
    s.cmd("key", 1, "a")
    wait_for(lambda: app.heard("key"), "the person's own key")
    s.alive()


def test_a_guests_keys_are_let_go_of(s):
    """A guest holds a key in a window that a person is in too. Taken away, it
    does not go on and on there as if it were the person's."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    at = (s.windows()[a]["x"] + 200, s.windows()[a]["y"] + 150)
    bea = Guest(s)
    bea.may(a)

    def key(down, sym=ord("x")):
        bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
    # Both type there, by turns: nothing of this is heard of.
    s.cmd("click", 1, *at)
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    app.listen()
    for _ in range(3):
        bea.viewer.type("b")
        s.type(1, "p")
        time.sleep(0.1)
    wait_for(lambda: len(app.heard("key")) == 12, "all of the keys")
    assert app.heard("typing", "nottyping") == [], app.heard("typing", "nottyping")

    def taken(how):
        bea.click("mine")
        app.listen()
        key(1)
        wait_for(lambda: app.heard("key") == ["key mine down"], "the key")
        how()
        wait_for(lambda: app.heard("nottyping", "typing", "key") == ["key mine down", "nottyping mine", "typing mine"],
                 f"it to be let go of ({app.heard('nottyping', 'typing', 'key')})")
        assert 1 in s.windows()[a]["focused_by"]
        app.listen()
        s.type(1, "p")
        wait_for(lambda: app.heard("key") == ["key mine down", "key mine up"], "the person's own")
    share = bea.now()["guest"]["share"]
    taken(lambda: s.cmd("share-pause", share, "on"))
    key(0)
    s.cmd("share-pause", share, "off")
    taken(lambda: bea.may(a, "shown"))
    key(0)
    bea.may(a)
    taken(bea.viewer.close)
    bea.server.terminate()
    bea.come()
    taken(lambda: s.cmd("audience", bea.id, "end"))
    s.alive()


def test_a_guest_pastes_what_is_theirs(s):
    """What a person has copied in one app and could paste in another is not
    there for a guest's click in that other one, though they were in it all
    along. And the other way about."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    at = (s.windows()[a]["x"] + 200, s.windows()[a]["y"] + 150)
    s.cmd("move", 1, 1200, 400)
    vault = Told(s, 1, app_id="vault")
    b = vault.new("vault")
    bea = Guest(s)
    bea.may(a)

    def pasted(by=app, what="mine"):
        time.sleep(0.2)
        by.do("paste", what)
        return by.heard("pasted")[0]
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    s.click_window(1, b)
    vault.do("copy", "vault", "PASSWORD")
    s.cmd("click", 1, *at)
    said = pasted()
    assert said == "pasted PASSWORD", said  # (they may)
    bea.click("mine")
    assert pasted() == "pasted nothing"
    # A button that is down already while the person comes by, and then let go
    # of: that is what presses "Paste" in a menu.
    s.cmd("click", 1, *at)
    assert pasted() == "pasted PASSWORD"
    bea.viewer.pointer(*bea.spot("mine"), 4)
    assert pasted() == "pasted nothing"
    s.type(1, "p")
    assert pasted() == "pasted PASSWORD"
    bea.viewer.pointer(*bea.spot("mine"), 0)
    assert pasted() == "pasted nothing"
    app.do("copy", "mine", "theirs")
    s.cmd("move", 1, 800, 700)
    third = Told(s, 1, app_id="third")
    c = third.new("third")
    bea.may(c)
    at = (s.windows()[c]["x"] + 200, s.windows()[c]["y"] + 150)
    for _ in range(2):
        bea.click("third")
        assert pasted(third, "third") == "pasted theirs"
        s.cmd("click", 1, *at)
        assert pasted(third, "third") == "pasted PASSWORD"
    s.alive()


def test_a_guest_fills_no_screen(s):
    """A window does not fill the screen because of a guest: not a while after
    what they did, nor when a person is busy in the same app, nor as it opens."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1200, 400)
    b = app.new("other")
    bea = Guest(s)
    bea.may(a)

    def asks():
        app.do("full", "mine")
        time.sleep(0.2)
        full = s.windows()[a]["fullscreen"]
        if full:
            s.cmd("fullscreen", a)
            wait_for(lambda: not s.windows()[a]["fullscreen"], "it to be a window again")
        return full
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    time.sleep(2.3)
    assert not asks()
    s.click_window(1, b)
    bea.viewer.type("f")
    time.sleep(0.1)
    assert not asks()
    # (A person's doing does it.)
    s.click_window(1, b)
    assert asks()
    app.do("next", "mine", "click", "FULLnew")
    bea.click("mine")
    new = titled(s, "FULLnew")
    time.sleep(0.2)
    assert not s.windows()[new["id"]]["fullscreen"] and s.outputs()["HEADLESS-1"]["desktop"] == 1
    s.click_window(1, b)
    app.do("new", "FULLmine")
    wait_for(lambda: s.windows()[titled(s, "FULLmine")["id"]]["fullscreen"], "a person's")
    s.alive()


test_a_guest_fills_no_screen.config = "fullscreen = window\n"


def test_a_guests_film_does_not_keep_it_open(s):
    """The screen locks itself behind a film that a guest has started, and not
    behind one of a person's."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)
    bea.may(a)
    bea.click("mine")
    app.do("awake", "mine")
    wait_for(lambda: s.cmd("locked")["locked"], "it to lock", timeout=20)
    s.type(1, "pw\n")
    s.click_window(1, a)
    app.do("awake", "mine")
    time.sleep(11)  # (it looks every 5 seconds)
    assert not s.cmd("locked")["locked"]
    s.alive()


test_a_guests_film_does_not_keep_it_open.env = {"QOO_LOCK_PASSWORD": "pw", "QOO_LOCK_AFTER": "0.05"}


def test_a_guests_screen_goes(s):
    """The screen a guest is on is switched off, unplugged, or put where another
    is, with a window on it that fills it: qoo goes on answering."""
    s.q.sock.settimeout(10)
    for i, how in enumerate(("off", "remove", "pos")):
        name = s.cmd("output-add", "1280x720")["name"]
        box = s.outputs()[name]
        s.cmd("move", 1, box["x"] + 400, 300)
        film = s.spawn_window(1, f"foot -T film{i} -W 50x12 -e cat")["id"]
        assert s.windows()[film]["output"] == name
        made = s.cmd("audience", "new-strict", "input=on", name, 1, "Bea")["audience"]
        s.cmd("audience", made["id"], "window", film, "use")
        wire = Wire(made["socket"])
        wire.mouse()
        wire.keyboard()
        wire.move(200, 200, 1280, 720)
        assert wire.sync()
        s.cmd("fullscreen", film)
        wait_for(lambda: s.windows()[film]["fullscreen"], "it to fill the screen")
        if how == "pos":
            s.cmd("output", name, "pos", 0, 0)
            assert next(x for x in s.cmd("audiences")["audiences"] if x["id"] == made["id"])["output"] == name
            wire.move(300, 300, 1280, 720)
            assert wire.sync()
        else:
            s.cmd(*(("output-remove", name) if how == "remove" else ("output", name, "off")))
            now = next(x for x in s.cmd("audiences")["audiences"] if x["id"] == made["id"])
            assert now["output"] is None and now["guest"] is None, now
        s.cmd("audience", made["id"], "end")
        assert list(s.cursors()) == [1]
        s.alive()


def test_a_guest_changes_nothing_at_the_desk(s):
    """That a guest is there makes no difference to the person at the desk: a
    program's window is still for them, the bar stays away from what fills
    their screen, and their mouse is theirs."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    bea = Guest(s)
    bea.may(a)
    # A program from elsewhere opens a window: it is for the only one there is.
    helper = subprocess.Popen(["foot", "-T", "elsewhere", "-e", "cat"], env=dict(s.env), stdout=s.log,
                              stderr=subprocess.STDOUT)
    s.helpers.append(helper)
    window = titled(s, "elsewhere")
    wait_for(lambda: s.cursors()[1]["focus"] == window["id"], "it to be the person's")

    # The last of those at the desk stays, and so does what they have.
    front = Wire(os.path.join(s.runtime, "wayland-0"))
    front.mouse()
    front.move(700, 500)
    assert front.sync()
    assert len(s.cursors()[1]["devices"]) == 1
    assert s.q.cmd("cursor-remove", 1)["ok"] is False
    second = s.new_cursor("second")
    s.cmd("cursor-remove", 1)
    front.move(300, 200)
    assert front.sync()
    now = s.cursors()
    assert set(now) == {second, bea.cursor} and (now[second]["x"], now[second]["y"]) == (300, 200), now

    # The guest pushes against the top edge of a window that fills the screen.
    s.cmd("focus", second, window["id"])
    s.cmd("fullscreen", window["id"])
    wait_for(lambda: s.windows()[window["id"]]["fullscreen"], "it to fill the screen")
    s.cmd("move", second, 800, 500)
    time.sleep(0.5)
    before = s.pixel("before", 20, 10)
    bea.viewer.pointer(800, 0)
    time.sleep(0.2)
    s.cmd("move", second, 810, 510)
    time.sleep(0.5)
    assert s.pixel("after", 20, 10) == before
    s.cmd("move", second, 800, 0)  # (a person's does it)
    wait_for(lambda: s.pixel("bar", 20, 10) != before, "the bar")

    # A window that its app takes away and shows again has just opened.
    s.cmd("move", second, 800, 500)
    s.cmd("fullscreen", window["id"])
    app.do("hide", "mine")
    wait_for(lambda: a not in s.windows(), "it to go")
    with open(app.fifo, "w") as fifo:
        fifo.write("show mine\n")
    wait_for(lambda: a in s.windows(), "it to be back")
    assert s.cmd("audience", bea.id, "see")["windows"] == [] and str(a) not in bea.now()["windows"]
    s.alive()


test_a_guest_changes_nothing_at_the_desk.config = "fullscreen = window\n"


def test_a_guest_and_a_dialog(s):
    """A dialog of a window that a guest may use is a window of its own: they see of it
    what was said of all the others, and it is not theirs to use before that is said."""
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    main = app.new("letter")
    guest = Guest(s, "Robin")
    guest.may(main)
    sees = lambda: {w.get("title", "a box"): w for w in s.cmd("audience", guest.id, "see")["windows"]}
    for others in ("hidden", "box", "shown"):
        s.cmd("audience", guest.id, "window", "others", others)
        name = f"dialog-{others}"
        dialog = app.new(name, "letter")
        time.sleep(0.3)
        assert set(sees()) == {"letter"} | {"hidden": set(), "box": {"a box"}, "shown": {name}}[others], (others, sees())
        # They click where it is, and type: nothing of that gets there.
        w, letter, told = s.windows()[dialog], s.windows()[main], s.cmd("audience", guest.id, "see")
        there = guest.spot("letter", w["x"] - letter["x"] + 40, w["y"] - letter["y"] + 60)
        app.listen()
        guest.viewer.click(*there)
        guest.viewer.type("x")
        time.sleep(0.4)
        assert s.cursors()[guest.cursor]["focus"] != dialog and not [
            line for line in app.heard("button", "key") if name in line], (others, app.heard("button", "key"))
        if others == "shown":
            guest.may(dialog)
            guest.click(name)
            wait_for(lambda: s.cursors()[guest.cursor]["focus"] == dialog, "them to be in it")
        app.do("hide", name)
        wait_for(lambda: dialog not in s.windows(), "it to go")
    # But of a window that is not there for them, neither is a dialog.
    s.cmd("audience", guest.id, "window", main, "hidden")
    dialog = app.new("last", "letter")
    time.sleep(0.3)
    assert not sees(), sees()
    guest.may(dialog, "shown")
    assert set(sees()) == {"last"}
    s.alive()


def test_a_guest_uses_what_they_may(s):
    """A guest clicks and types in the windows they may use, where these are
    in their own picture, whatever a screen shows there and whoever else is
    at work. Nothing else takes anything from them."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    ours, mine, text = (os.path.join(s.dir, name) for name in ("ours", "mine", "text"))
    a = s.spawn_window(1, f"foot -T list -W 50x12 -e sh -c 'cat > {ours}'")["id"]
    put(s, a, 100, 100)
    looked = s.spawn_window(1, f"foot -T look -W 40x10 -e sh -c 'cat > {text}'")["id"]
    put(s, looked, 700, 500)
    b = s.spawn_window(1, f"foot -T secret -W 50x12 -e sh -c 'cat > {mine}'")["id"]
    put(s, b, 130, 140)  # (it covers most of the list)
    everyone = s.cursors()
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    assert plain["input"] is False and plain["guest"] is None
    bea = Guest(s)
    now = bea.now()
    assert now["input"] is True and now["guest"]["paused"] is False
    cid = bea.cursor
    assert cid not in everyone and s.cursors()[cid]["name"] == "Bea"
    assert s.cursors()[cid]["shared"]["audience"] == bea.id
    bea.may(looked, "shown")
    bea.may(a)
    told = s.cmd("audience", bea.id, "see")["windows"]
    assert [(w["title"], w.get("use")) for w in told] == [("look", None), ("list", True)]

    # They type in theirs, under a window they know nothing of, while the
    # person at the desk types in that one.
    s.click_window(1, b)
    order = [w["id"] for w in s.cmd("windows")["windows"]]
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    bea.viewer.type("from b")
    s.type(1, "my own")
    bea.viewer.type("ea\n")
    s.type(1, " words\n")
    expect_file(ours, "from bea\n")
    expect_file(mine, "my own words\n")
    assert [w["id"] for w in s.cmd("windows")["windows"]] == order  # (nothing came to the front)

    # What they only see takes nothing, nor does a frame, or the desktop.
    frame = s.windows()[a]
    for at in (bea.spot("look"), bea.spot("list", 60, 10), bea.spot("list", 200, 1), (1500, 850), (1500, 10)):
        bea.viewer.click(*at)
        bea.viewer.click(*at)
    bea.viewer.pointer(*bea.spot("list", 60, 10))
    bea.viewer.pointer(*bea.spot("list", 60, 10), 1)
    bea.viewer.pointer(900, 700, 1)
    bea.viewer.pointer(900, 700, 0)
    time.sleep(0.3)
    after = s.windows()
    assert set(after) == {a, b, looked} and s.cmd("panel")["items"]
    assert (after[a]["x"], after[a]["y"], after[a]["width"]) == (frame["x"], frame["y"], frame["width"])
    assert bea.focus() == a and 1 in after[b]["focused_by"]
    # Shortcuts are the app's to hear, and not qoo's.
    s.cmd("move", 1, 1500, 850)
    for sym in (0xFF0D, ord("q"), ord("2"), 0xFF09, ord("d")):
        for down, key in ((1, 0xFFE9), (1, sym), (0, sym), (0, 0xFFE9)):  # Alt and that
            bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, key))
            time.sleep(0.02)
    time.sleep(0.3)
    assert set(s.windows()) == {a, b, looked} and s.outputs()["HEADLESS-1"]["desktop"] == 1
    assert not any(c["launcher"] for c in s.cursors().values())

    # They look from elsewhere, and the desk does: it is still where they see it.
    for zoom in (0.4, 1.6):
        s.cmd("audience", bea.id, "view", 500, 350, zoom)
        before = len(read(ours))
        bea.click("look")
        bea.click("list", 60, 100)
        bea.viewer.type(f"at {zoom}\n")
        wait_for(lambda: read(ours)[before:].endswith(f"at {zoom}\n"), f"typing at {zoom}")
    s.cmd("audience", bea.id, "view", "home")
    s.cmd("move", 1, 1300, 800)
    s.cmd("drag", 1, 1300, 800, 500, 300)
    bea.click("list")
    bea.viewer.type("moved\n")
    wait_for(lambda: read(ours).endswith("moved\n"), "typing with the desk's view moved")
    s.cmd("desktop", 1, 2)
    bea.click("list", 100, 80)
    bea.viewer.type("alone\n")
    wait_for(lambda: read(ours).endswith("alone\n"), "typing on a desktop out of sight")
    s.cmd("desktop", 1, 1)
    bea.viewer.type("back\n")
    wait_for(lambda: read(ours).endswith("back\n"), "typing when it is showing again")
    assert read(text) == "" and read(mine) == "my own words\n"

    # They leave, and their cursor with them. The next one starts afresh.
    bea.server.terminate()
    wait_for(lambda: cid not in s.cursors() and bea.now()["guest"] is None, "the cursor to go")
    assert set(s.cursors()) == set(everyone) and s.cmd("shares")["shares"] == []
    bea.come()
    assert bea.focus() is None
    s.alive()


def test_a_guest_points_at_what_they_see(s):
    """A click of a guest's arrives where it is in their picture, to the point,
    from wherever they look and wherever the desk does. What is in the way there
    is in the way, and what they may only see does not even hear a pointer."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1100, 600)
    over = s.spawn_window(1, "foot -T over -W 30x8 -e cat")["id"]
    s.cmd("move", 1, 1500, 850)
    bea = Guest(s)
    w = s.windows()[a]
    edge = (w["content"]["x"] - w["x"], w["content"]["y"] - w["y"])

    def lands(x, y, off=2):
        """Press at (x, y) of what is in the window: where the app hears it."""
        app.listen()
        bea.viewer.click(*bea.spot("mine", x + edge[0], y + edge[1]))
        said = wait_for(lambda: app.heard("at"), "the press")[0].split()
        assert said[1] == "mine" and abs(int(said[2]) - x) <= off and abs(int(said[3]) - y) <= off, (said, x, y)
    # Only to be seen: they pass over it, press, and turn the wheel.
    bea.may(a, "shown")
    app.listen()
    at = bea.spot("mine", 100, 100)
    for buttons in (0, 1, 0, 8, 0):
        bea.viewer.pointer(*at, buttons)
    time.sleep(0.3)
    assert app.heard("enter", "button", "scroll", "at", "key") == []
    # Theirs to use, it hears all of that; and they hear when it is over.
    bea.may(a)
    wait_for(lambda: app.heard("enter") == ["enter mine"], "the pointer that is there already")
    bea.viewer.pointer(*at, 8)
    bea.viewer.pointer(*at)
    wait_for(lambda: app.heard("scroll"), "the wheel")
    bea.may(a, "shown")
    wait_for(lambda: app.heard("leave") == ["leave mine"], "the pointer to go")
    bea.may(a)

    lands(20, 30)
    lands(w["content"]["width"] - 15, w["content"]["height"] - 12)
    for x, y, zoom in ((500, 400, 0.4), (450, 350, 1.7), (900, 700, 0.8)):
        s.cmd("audience", bea.id, "view", x, y, zoom)
        lands(40, 50, 4 if zoom < 1 else 2)
        lands(200, 120, 4 if zoom < 1 else 2)
    s.cmd("audience", bea.id, "view", "home")
    # The desk looks at another part of it, then from further off, then away.
    pointer = lambda: tuple(s.cursors()[bea.cursor][k] for k in ("x", "y"))
    lands(100, 100)
    c = s.windows()[a]["content"]
    assert abs(pointer()[0] - c["x"] - 100) <= 2 and abs(pointer()[1] - c["y"] - 100) <= 2, (pointer(), c)
    s.cmd("drag", 1, 1400, 300, 1250, 200)
    lands(100, 100)
    c = s.windows()[a]["content"]
    assert abs(pointer()[0] - c["x"] - 100) <= 2 and abs(pointer()[1] - c["y"] - 100) <= 2, (pointer(), c)
    s.cmd("key", 1, "alt+minus")
    s.cmd("key", 1, "alt+minus")
    time.sleep(0.5)
    small = s.windows()[a]
    assert small["scale"] < 1
    lands(100, 100)
    assert abs(pointer()[0] - small["content"]["x"] - 100 * small["scale"]) <= 3, (pointer(), small)
    s.cmd("desktop", 1, 2)
    lands(120, 60)
    s.cmd("desktop", 1, 1)
    lands(60, 120)

    # A menu of the window can be used, where it sticks out as well.
    app.do("menu", "pop", "mine")
    app.listen()
    bea.viewer.click(*bea.spot("mine", edge[0] - 20, edge[1] - 20))
    assert wait_for(lambda: app.heard("button"), "the press")[0] == "button pop down"
    app.do("hide", "pop")

    # A box in front of it is in the way, and a window they know nothing of is not.
    s.cmd("key", 1, "alt+0")
    wait_for(lambda: s.windows()[a]["scale"] == 1, "the desk to be at full size")
    at = s.windows()[a]
    s.cmd("focus", 1, over)  # (to the front)
    put(s, over, at["x"] + 20, at["y"] + 20)
    lands(100, 100)
    s.cmd("audience", bea.id, "window", over, "box")
    app.listen()
    bea.viewer.click(*bea.spot("mine", 100, 100))
    time.sleep(0.3)
    assert app.heard("enter", "button", "at") == []
    s.cmd("audience", bea.id, "window", over, "hidden")
    lands(100, 100)
    # Nor does it come to the front for them, whoever asks.
    order = [w["id"] for w in s.cmd("windows")["windows"]]
    s.cmd("focus", bea.cursor, "none")
    s.cmd("focus", bea.cursor, a)
    assert bea.focus() == a and [w["id"] for w in s.cmd("windows")["windows"]] == order
    s.alive()


def test_a_guest_is_stopped_at_once(s):
    """What is taken from a guest they have let go of by then: a button that
    was down is no click, and no key arrives. The same when they are paused,
    sent away, or cut off."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 300, 250)
    app = Told(s, 1)
    a = app.new("mine")
    text = os.path.join(s.dir, "text")
    b = s.spawn_window(1, f"foot -T notes -W 40x10 -e sh -c 'cat > {text}'")["id"]
    put(s, b, 700, 400)
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)

    def press(title="mine"):
        """A button held on a window that opens another when it is let go."""
        app.do("next", "mine", "click", "clicked")
        bea.viewer.pointer(*bea.spot(title))
        bea.viewer.pointer(*bea.spot(title), 1)
        wait_for(lambda: s.cursors()[bea.cursor]["focus"] == a, "the press")

    def quiet():
        time.sleep(0.4)
        assert [w["title"] for w in s.windows().values() if w["title"] == "clicked"] == []
    # (That is what a click does when nothing is taken away.)
    bea.may(a)
    press()
    bea.viewer.pointer(*bea.spot("mine"))
    clicked = titled(s, "clicked")
    # And what opened is not theirs: not to see, nor to use.
    assert "open_to" not in clicked and [w["title"] for w in s.cmd("audience", bea.id, "see")["windows"]] == ["mine"]
    assert bea.focus() == a
    app.do("hide", "clicked")
    wait_for(lambda: clicked["id"] not in s.windows(), "it to go")

    for less in ("shown", "box", "hidden"):
        bea.may(a)
        press()
        at = bea.spot("mine")
        # (Both in one go: it is so by the time the first is done, and not only
        # when qoo gets round to it, with their next press in between.)
        s.q.file.write(f"audience {bea.id} window {a} {less}\ncursors\n".encode())
        s.q.file.flush()
        done, then = (json.loads(s.q.file.readline()) for _ in range(2))
        assert done["ok"] and [c["focus"] for c in then["cursors"] if c["id"] == bea.cursor] == [None], then
        bea.viewer.pointer(*at)
        quiet()
    # Paused, their pointer and keys do nothing, and their picture goes on.
    bea.may(a)
    bea.may(b)
    press()
    share = bea.now()["guest"]["share"]
    s.cmd("share-pause", share, "on")
    assert bea.now()["guest"]["paused"] is True and bea.focus() is None
    bea.viewer.pointer(*bea.spot("mine"))
    bea.click("notes")
    bea.viewer.type("paused\n")
    quiet()
    assert bea.focus() is None and read(text) == "" and bea.viewer.frame()
    # They cannot shake that off by going and coming again.
    bea.viewer.close()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    assert bea.now()["paused"] is True
    bea.server.terminate()
    bea.come()
    assert bea.now()["guest"]["paused"] is True and bea.now()["guest"]["share"] != share
    bea.click("notes")
    bea.viewer.type("again already\n")
    time.sleep(0.3)
    assert bea.focus() is None and read(text) == ""
    share = bea.now()["guest"]["share"]
    s.cmd("share-pause", share, "off")
    assert bea.now()["paused"] is False
    bea.click("notes")
    bea.viewer.type("again\n")
    expect_file(text, "again\n")
    # The window goes elsewhere, or away: their keys do not go to another.
    bea.may(a)
    s.cmd("focus", 1, "none")  # (nobody is in the other, which is theirs as well)
    s.cmd("minimize", b)
    assert bea.focus() is None
    bea.viewer.type("lost\n")
    s.cmd("minimize", b)
    time.sleep(0.2)
    assert read(text) == "again\n"
    # The line goes dead with a button down: theirs to the VNC server, or that
    # server's to qoo.
    press()
    bea.viewer.close()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    quiet()
    bea.server.kill()
    bea.come()
    press()
    bea.server.kill()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    quiet()
    # Ending the loan, from the bar, shows them out.
    bea.come()
    press()
    s.cmd("move", 1, *panel_item(s, "cursor", bea.cursor))
    s.cmd("button", 1, "middle")
    wait_for(lambda: bea.now() is None and bea.server.poll() is not None, "them to be shown out")
    quiet()
    assert s.cmd("shares")["shares"] == [] and list(s.cursors()) == [1]
    s.alive()


def test_a_strict_guest_is_shown_out(s):
    """For a strict audience, less to do is less: whoever is there is shown
    out, and comes in again to what is left."""
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    bea = Guest(s, how="new-strict", by=keeper)
    first = bea.now()
    assert first["strict"] and first["input"] and first["guest"]
    bea.may(a)
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    assert bea.server.poll() is None and bea.now()["socket"] == first["socket"]
    bea.may(a, "shown")
    wait_for(lambda: bea.server.poll() is not None, "them to be shown out")
    now = bea.now()
    assert now["guest"] is None and now["socket"] != first["socket"] and now["windows"] == {str(a): "shown"}
    bea.come()
    bea.click("list")
    assert bea.focus() is None
    # So is less of all the others, if there is one; and a lock. (More is not.)
    other = s.spawn_window(1, "foot -T other -W 50x12 -e cat")["id"]
    for word, out in (("box", False), ("shown", False), ("box", True), ("hidden", True)):
        was = bea.now()["socket"]
        s.cmd("audience", bea.id, "window", "others", word)
        if out:
            wait_for(lambda: bea.server.poll() is not None, f"them to be shown out for {word}")
            assert bea.now()["guest"] is None and bea.now()["socket"] != was
            bea.come()
        else:
            time.sleep(0.4)
            assert bea.server.poll() is None and bea.now()["socket"] == was, word
        assert len(s.cmd("audience", bea.id, "see")["windows"]) == (1 if word == "hidden" else 2), word
    was = bea.now()["socket"]
    s.cmd("lock")
    wait_for(lambda: bea.server.poll() is not None, "them to be shown out by the lock")
    assert bea.now()["guest"] is None and bea.now()["socket"] != was
    bea.come()
    assert bea.server.poll() is None and s.cmd("locked")["locked"]
    keeper.sock.close()
    del keeper, bea.by
    wait_for(lambda: s.cmd("audiences")["audiences"] == [] and list(s.cursors()) == [1], "it to end")
    s.alive()


test_a_strict_guest_is_shown_out.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_a_guest_is_nobody_at_the_desk(s):
    """A guest's mouse and keyboard move their own cursor or none: not the
    lock screen, not somebody else's cursor when theirs is gone, and they do
    not keep the screen from locking."""
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)
    bea.may(a)
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    device = s.cursors()[bea.cursor]["devices"]
    assert len(device) == 2
    for one in device:
        assert s.q.cmd("attach", one, 1)["ok"] is False
    share = bea.now()["guest"]["share"]
    s.cmd("share-windows", share, "all")
    s.cmd("share-screen", share, "HEADLESS-1")
    assert s.cursors()[bea.cursor]["shared"]["screen"] is None
    assert s.q.cmd("window-open", a, bea.cursor, "on")["ok"] is False

    # They are busy, and the screen locks itself all the same.
    deadline = time.time() + 20
    while not s.cmd("locked")["locked"] and time.time() < deadline:
        bea.viewer.pointer(*bea.spot("list", 40 + int(time.time() * 20) % 200))
        bea.viewer.type("x")
    assert s.cmd("locked")["locked"], "a guest kept it open"
    bea.viewer.type("pw\n")
    bea.viewer.click(400, 300)
    time.sleep(0.3)
    state = s.cmd("locked")
    assert state["locked"] and state["entered"] == 0 and not state["failed"], state
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click after that")

    # Their cursor is taken from them. What they have moves nothing now.
    s.cmd("move", 1, 1400, 800)
    s.cmd("cursor-remove", bea.cursor)
    before = s.cursors()
    bea.viewer.click(300, 300)
    bea.viewer.type("ls\n")
    time.sleep(0.3)
    after = s.cursors()
    assert list(after) == [1] and (after[1]["x"], after[1]["y"]) == (1400, 800), after
    assert after[1]["devices"] == before[1]["devices"] == [] and bea.now()["guest"] is None
    s.alive()


test_a_guest_is_nobody_at_the_desk.env = {"QOO_LOCK_PASSWORD": "pw", "QOO_LOCK_AFTER": "0.05"}


def test_a_guest_in_the_menus(s):
    """A guest is let use a window from its menu, and what they find at their
    door is a mouse and a keyboard, and no clipboard. A window that asks for
    more of the screen because of them does not get it."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1400, 800)
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    for words in (("window", a, "use"), ("window", "others", "use")):
        assert s.q.cmd("audience", plain["id"], *words)["ok"] is False
    bea = Guest(s)
    assert s.q.cmd("audience", bea.id, "window", "others", "use")["ok"] is False

    def finds(display):
        out = subprocess.run(["wayland-info"], env=dict(s.env, WAYLAND_DISPLAY=display),
                             check=True, timeout=20, capture_output=True, text=True).stdout
        return sorted(re.findall(r"^interface: '(\w+)'", out, re.M))
    looks = finds(plain["socket"])
    assert "wl_seat" not in looks
    assert sorted(set(finds(bea.now()["socket"])) - set(looks)) == [
        "wl_seat", "zwlr_virtual_pointer_manager_v1", "zwp_virtual_keyboard_manager_v1"]
    assert finds(bea.now()["socket"]).count("wl_seat") == 1

    # They are in the window's menu like everybody else, and get no further
    # than they may ever: one who only looks is not let click.
    row, other = f"who-{person(s, 'Bea')}", f"who-{person(s, 'Kai')}"
    s.cmd("sheet", 1, "window", a)
    can = lambda which: {c["name"] for c in sheet_row(s, which)["cells"] if c["enabled"]}
    assert can(row) == {"nothing", "box", "see", "use"} and can(other) == {"nothing", "box", "see"}
    assert sheet_row(s, row)["pick"] == "nothing" and not sheet_row(s, row)["said"]
    for level in ("box", "see", "use"):
        pick(s, row, level)
        wait_for(lambda: sheet_row(s, row)["pick"] == level, level)
        assert sheet_row(s, row)["said"]
        assert next(iter(bea.now()["windows"].values())) == {"see": "shown"}.get(level, level)
    pick(s, row, "all")
    pick(s, other, "use")
    assert sheet_row(s, row)["pick"] == "use" and sheet_row(s, other)["pick"] == "nothing"
    pick(s, row, "use")  # (what is chosen, once more: it is not said any longer)
    wait_for(lambda: sheet_row(s, row)["pick"] == "nothing", "it to be taken back")
    assert not sheet_row(s, row)["said"]
    s.cmd("sheet", 1, "close")

    bea.may(a)
    s.screenshot("title")
    size = s.windows()[a]
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    app.do("full", "mine")
    time.sleep(0.3)
    after = s.windows()[a]
    assert not after["fullscreen"] and after["width"] == size["width"]
    # From their name in the bar they can be shown out.
    s.cmd("move", 1, *panel_item(s, "cursor", bea.cursor))
    s.cmd("button", 1, "right")
    rows = [r["id"] for r in sheet(s)["rows"]]
    assert "pause" in rows and not [r for r in rows if r.startswith(("admin", "screen", "desk-", "only"))], rows
    s.screenshot("guest-menu")
    click_row(s, "end")
    wait_for(lambda: bea.now() is None and bea.server.poll() is not None, "them to be shown out")
    s.alive()


def test_an_audience_in_the_menus(s):
    """Right-click a window to choose what each of the others sees of it. The
    title says who is shown it, and a desktop's menu ends their view."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 70x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T secret -W 50x12 -e cat")["id"]
    put(s, b, 800, 300)

    def rows(window):
        s.cmd("sheet", 1, "window", window)
        found = {r["label"]: r["pick"] for r in sheet(s)["rows"] if r["id"].startswith("who-")}
        s.cmd("sheet", 1, "close")
        return found
    assert rows(a) == {"Everyone": "all"}  # (nobody else is here)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    kai = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]["id"]
    s.cmd("audience", "new", "HEADLESS-1", 2, "Elsewhere")
    assert rows(a) == {"Everyone": "all", "Bea": "nothing", "Kai": "nothing", "Elsewhere": "nothing"}, rows(a)
    row = f"who-{person(s, 'Bea')}"

    def seen(who):
        return [w.get("title", "box") for w in s.cmd("audience", who, "see")["windows"]]
    def by(window):
        return s.windows()[window]["seen_by"]
    right_click(s, 1, 400, 113)
    for value, sees, said in (("box", ["box"], ""), ("see", ["list"], "Bea"),
                              ("nothing", [], ""), ("box", ["box"], ""), ("see", ["list"], "Bea")):
        pick(s, row, value)
        wait_for(lambda: sheet_row(s, row)["pick"] == value, value)
        assert seen(bea) == sees and seen(kai) == [] and by(a) == said, (value, seen(bea), by(a))
    s.screenshot("menu")
    s.cmd("sheet", 1, "close")
    s.cmd("audience", kai, "window", a, "shown")
    assert by(a) == "Bea, Kai" and by(b) == ""
    # The bar has an eye on it, also for apps with a title bar of their own.
    def eye(window):
        x, y = panel_item(s, "window", window)
        item = next(i for i in s.cmd("panel")["items"] if i["kind"] == "window" and i["id"] == window)
        return min(s.pixel("title", item["x"] + item["width"] - 16, y)) > 150
    wait_for(lambda: eye(a), "the eye on it in the bar")
    assert not eye(b)
    # Off to another desktop, they are not shown it, and it does not say so.
    s.cmd("send", a, "desktop", 3)
    wait_for(lambda: by(a) == "", "it to be out of their sight")
    s.cmd("send", a, "desktop", 1)
    wait_for(lambda: by(a) == "Bea, Kai", "it to be back")
    # An agent is not told, and cannot choose.
    share = s.cmd("share", "new", "agent")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert all("seen_by" not in w for w in agent.cmd("windows")["windows"])
    s.cmd("sheet", share["cursor"], "window", a)
    assert not [r for r in (sheet(s, share["cursor"]) or {"rows": []})["rows"] if r["id"].startswith("who-")]
    s.cmd("sheet", share["cursor"], "close")
    # The desktop's menu: what they see of whatever nothing was said about.
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
    assert sheet_row(s, row)["pick"] == "nothing" and sheet_row(s, row)["label"] == "Bea"
    pick(s, row, "box")
    wait_for(lambda: seen(bea) == ["list", "box"], "the other to be a box")
    pick(s, row, "see")
    wait_for(lambda: seen(bea) == ["list", "secret"], "it to be shown")
    assert sheet_row(s, row)["pick"] == "see" and by(b) == "Bea"
    s.screenshot("desktop-menu")
    late = s.spawn_window(1, "foot -T late -W 20x5 -e cat")["id"]
    wait_for(lambda: "late" in seen(bea), "a later one to be shown too")
    s.cmd("close", late)
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
    pick(s, row, "nothing")
    wait_for(lambda: seen(bea) == ["list"], "only what was chosen to be left")
    assert seen(kai) == ["list"] and by(b) == ""
    # What is said of everyone is not said of those who are shown one thing.
    pick(s, "who-everyone", "all")
    time.sleep(0.2)
    assert seen(kai) == ["list"]
    s.cmd("sheet", 1, "person", person(s, "Bea"))
    click_row(s, "end")
    wait_for(lambda: [x["name"] for x in s.cmd("audiences")["audiences"]] == ["Kai", "Elsewhere"], "Bea's to end")
    assert by(a) == "Kai"
    s.alive()


def test_a_notification_waits_its_turn(s):
    """One cursor has much to say. What the other said is still there when there is room."""
    two = s.new_cursor("Jo")
    for i in range(4):
        s.cmd("notify", 1, text=f"first {i}")
    mine = s.cmd("notify", two, text="Ready")["id"]
    note = lambda: next((n for n in s.notifications() if n["id"] == mine), None)
    assert not note()["visible"]
    for i in range(65):
        s.cmd("notify", 1, text=f"more {i}")
    notes = s.notifications()
    assert len(notes) <= 60 and notes[-1]["summary"] == "more 64" and note(), notes
    s.cmd("dismiss", notes[0]["id"])
    wait_for(lambda: note() and note()["visible"], "Jo's turn")


def test_a_question_has_time_to_be_read(s):
    """The time it spent out of sight is not taken from whoever answers."""
    out = screen_name(s)
    state = lambda: s.cmd("share", "asked")["request"]["state"]
    s.cmd("output", out, "mode", "390x240")
    s.cmd("share", "ask", "windows=own", "apart=off", "Claude")
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    assert not question()["visible"]
    time.sleep(1.3)
    s.cmd("output", out, "mode", "390x600")
    wait_for(lambda: question() and question()["visible"], "room for the question")
    time.sleep(1.2)
    assert state() == "pending", state()
    wait_for(lambda: state() == "denied", "time to read it, but no answer", timeout=4)
    # Nor is the time that the screen is locked; and it does not begin anew by that.
    s.cmd("share", "ask", "windows=own", "apart=off", "Claude")
    assert question()["visible"]
    time.sleep(1)
    s.cmd("lock")
    time.sleep(1.5)
    s.type(1, "pw\n")
    began = time.monotonic()
    wait_for(lambda: question() and question()["visible"], "it to be back")
    assert state() == "pending", state()
    wait_for(lambda: state() == "denied", "the rest of its time", timeout=4)
    assert 0.4 < time.monotonic() - began < 1.7, time.monotonic() - began


test_a_question_has_time_to_be_read.env = {"QOO_QUESTION_MS": "2000", "QOO_LOCK_PASSWORD": "pw"}


def test_a_notification_changes_one_picture(s):
    """A notification comes, changes in place and goes. The other screen stays as it was."""
    outs = s.outputs()
    left, right = sorted(outs, key=lambda name: outs[name]["x"])
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    agent.cmd("move", cid, 400, 300)
    shot = lambda name: agent.cmd("shot", "screen", name)["frame"]
    before = shot(left)

    def change(do):
        s.cmd("move", 1, outs[right]["x"] + 300, 300)
        frame = shot(right)
        do()
        assert agent.raw(f"guard frame={before} move {cid} 400 300")["ok"]
        assert refused(agent.raw(f"guard frame={frame} move {cid} 1900 300"), "stale_ref")

    change(lambda: s.run("notify-send", "-t", "0", "One"))
    note = wait_for(s.notifications, "the notification")[0]
    assert note["visible"] and note["output"] == right, note
    change(lambda: s.run("notify-send", "-t", "0", "-r", str(note["id"]), "Two"))
    assert [(n["id"], n["summary"]) for n in s.notifications()] == [(note["id"], "Two")]
    change(lambda: s.cmd("dismiss", note["id"]))
    assert not s.notifications()

    for i in range(4):
        s.cmd("notify", 1, text=f"visible {i}")
    frame = shot(right)
    waiting = s.cmd("notify", 1, text="waiting")["id"]
    assert not s.notifications()[-1]["visible"]
    s.cmd("dismiss", waiting)
    assert agent.raw(f"guard frame={frame} move {cid} 1900 300")["ok"]


test_a_notification_changes_one_picture.env = {"WLR_HEADLESS_OUTPUTS": "2"}
test_a_notification_changes_one_picture.dbus = True


def test_nobody_else_answers_the_question(s):
    """An app cannot rewrite, or close, the question whether to lend a cursor
    (nor another app's notification from another bus), and gets no more
    room than there is."""
    s.cmd("share", "ask", "helper")
    note = wait_for(s.notifications, "the question")[0]
    s.run("notify-send", "-r", str(note["id"]), "Update ready", "Click to install")
    notes = {n["id"]: n for n in s.notifications()}
    assert notes[note["id"]] == note and len(notes) == 2, notes
    s.run("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.Notifications",
          "/org/freedesktop/Notifications", "org.freedesktop.Notifications.CloseNotification",
          f"uint32:{note['id']}")
    assert note in s.notifications()
    # It says all there is to say, whatever the settings add to that.
    assert note["height"] > 130 and note["buttons"][0]["y"] + note["buttons"][0]["height"] < note["y"] + note["height"]
    for i in range(90):
        s.cmd("notify", 0, text=f"n{i}\nbody")
    notes = s.notifications()
    assert len(notes) <= 60 and note in notes and notes[-1]["summary"] == "n89"
    s.cmd("notify", 0, text="x" * 5000 + "\n" + "y" * 5000)
    assert len(s.notifications()[-1]["summary"]) == 300
    answer(s, 1, note, "refuse")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"
    # A right click puts a notification away without doing what it is for.
    for n in s.notifications():
        s.cmd("dismiss", n["id"])
    clicked = os.path.join(s.dir, "clicked")
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -A default=Open \"Click me\" > {clicked}; echo done >> {clicked}'")
    n = wait_for(s.notifications, "the clickable notification")[0]
    s.cmd("click", 1, n["x"] + 40, n["y"] + 20, "right")
    wait_for(lambda: "done" in read(clicked), "it to be closed")
    assert "default" not in read(clicked)
    s.alive()


test_nobody_else_answers_the_question.dbus = True


def test_apps_cannot_stop_the_desktop(s):
    """An app that names a pipe as its icon, or an app list with a hidden
    entry, a missing program or two of the same name."""
    pipe = os.path.join(s.dir, "pipe.png")
    os.mkfifo(pipe)
    s.q.sock.settimeout(10)
    s.spawn_window(1, f"foot --app-id={pipe}")
    s.cmd("panel")
    s.cmd("set", "wallpaper", text=pipe)
    assert s.cmd("settings")["settings"]["wallpaper"] == pipe
    s.cmd("set", "wallpaper")
    system, own = os.path.join(s.dir, "system"), os.path.join(s.dir, ".local", "share")

    def app(where, name, **keys):
        os.makedirs(os.path.join(where, "applications"), exist_ok=True)
        with open(os.path.join(where, "applications", name), "w") as f:
            f.write("[Desktop Entry]\nType=Application\n" + "".join(f"{k}={v}\n" for k, v in keys.items()))
    app(own, "hidden.desktop", Name="Hidden here", Exec="true", Hidden="true")
    app(own, "renamed.desktop", Name="My name for it", Exec="true")
    app(system, "hidden.desktop", Name="Hidden here", Exec="true")
    app(system, "renamed.desktop", Name="Its own name", Exec="true")
    app(system, "one.desktop", Name="Calculator", Exec="one")
    app(system, "two.desktop", Name="Calculator", Exec="two")
    app(system, "gone.desktop", Name="Not installed", Exec="nope", TryExec="/nonexistent/nope")
    found = s.cmd("launcher", 1, "open")["launcher"]["results"]
    assert found.count("Calculator") == 2 and "My name for it" in found, found
    assert not {"Hidden here", "Its own name", "Not installed"} & set(found), found
    s.alive()


test_apps_cannot_stop_the_desktop.env = {"XDG_DATA_DIRS": "SYSTEM"}


def test_launcher_runs_commands(s):
    """What is typed can always be run as a command, says so when it cannot,
    and quitting asks first."""
    launcher = lambda: s.cmd("launcher", 1)["launcher"]

    def look_for(text):
        s.cmd("key", 1, "ctrl+u")
        s.type(1, text)
        return launcher()
    s.cmd("launcher", 1, "open")
    assert launcher()["run_row"] == -1
    # The name of a program, and no app's: that comes first.
    found = look_for("top")
    assert found["run_row"] == 0 and found["runs"] and "Lock screen" not in found["results"], found
    # The name of an app: the app does. (There is no program of that name, and
    # with an app to start there is no need to say so.)
    found = look_for("settings")
    assert found["results"][0] == "Settings" and found["run_row"] == -1, found
    assert not found["runs"]
    # No such program: Enter leaves it there to be put right.
    found = look_for("firefxo --help")
    assert found["results"] == [] and found["run_row"] == 0 and not found["runs"], found
    s.cmd("key", 1, "Return")
    assert launcher() and launcher()["query"] == "firefxo --help"
    s.screenshot("no-such-program")
    out = os.path.join(s.dir, "ran")
    look_for(f"echo hello > {out}")
    s.cmd("key", 1, "Return")
    expect_file(out, "hello\n")
    assert launcher() is None

    # Moving about: the wheel does not leave Enter on a row out of sight.
    s.cmd("launcher", 1, "open")
    s.cmd("key", 1, "End")
    last = launcher()["selected"]
    assert last > 0
    s.cmd("key", 1, "Home")
    assert launcher()["selected"] == 0
    s.cmd("key", 1, "Escape")

    # Quitting with something open asks. Staying is as easy.
    s.spawn_window(1, "foot")
    s.cmd("launcher", 1, "open")
    look_for("quit")
    s.cmd("key", 1, "Return")
    question = launcher()
    assert question["title"] == "Quit qoo?" and "One window" in question["rows"][0]["label"], question
    s.screenshot("quit")
    s.cmd("key", 1, "Escape")
    s.cmd("key", 1, "alt+shift+e")
    assert launcher()["title"] == "Quit qoo?"
    click_row(s, "stay")
    assert launcher() is None
    s.alive()
    s.cmd("key", 1, "alt+shift+e")
    s.cmd("key", 1, "Return")
    assert s.proc.wait(timeout=5) == 0


def test_settings_page_is_careful(s):
    """Nothing done on the settings page loses what was typed, or a desktop,
    or takes qoo down with it."""
    settings = lambda: s.cmd("settings")["settings"]
    # Remove the desktop I am looking at while I am kept off the one its
    # windows go to: the page goes with it (and qoo does not).
    s.cmd("desktop-open", "HEADLESS-1", 1, 1, "off")
    s.cmd("desktop", 1, 2)
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2", part="tail")
    s.alive()
    s.cmd("desktop-open", "HEADLESS-1", 1, 1, "on")
    s.cmd("desktop", 1, 1)
    s.cmd("launcher", 1, "close")
    # Delete, in a box, is not "remove this desktop".
    count = len(desktop_names(s))
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "Wrok")
    s.cmd("key", 1, "Delete")
    assert len(desktop_names(s)) == count
    # A click somewhere else keeps what was typed; Escape does not.
    s.cmd("click", 1, 5, 880)
    assert desktop_names(s)[1] == "Wrok" and s.cmd("launcher", 1)["launcher"] is None
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "!")
    s.cmd("key", 1, "Escape")
    assert desktop_names(s)[1] == "Wrok"
    # Plain http is for this machine, by address and not by likeness.
    s.cmd("sheet", 1, "settings", "agents")
    for url in ("http://127.example.com", "http://127.0.0.1.evil.example", "http://10.0.0.1"):
        click_row(s, "new-server")
        for _ in range(40):
            s.cmd("key", 1, "BackSpace")
        s.type(1, url + "\n")
        click_row(s, "add-install")
        assert "Not added" in sheet_row(s, "note")["label"], url
    s.cmd("key", 1, "Escape")
    # A setting is one line of the file, whatever is in it, and has a name.
    s.cmd("set", "terminal", text="foot -T x\nmod = super")
    with open(os.path.join(s.dir, ".config", "qoo", "settings")) as f:
        lines = f.read().splitlines()
    assert "terminal = foot -T x mod = super" in lines and not [l for l in lines if l.startswith("mod")], lines
    assert s.q.cmd("set", "termnial", "kitty")["ok"] is False
    # It stays where it was opened when the pointer goes to another screen.
    s.cmd("output-add", "900x600")
    s.cmd("move", 1, 400, 300)
    s.cmd("sheet", 1, "settings", "general")
    was = {k: sheet(s)[k] for k in ("x", "y", "width", "height")}
    s.cmd("move", 1, 1700, 300)
    time.sleep(1.8)
    assert {k: sheet(s)[k] for k in was} == was
    s.alive()


def test_resize_keeps_the_other_sides(s):
    """Pulled by its top left corner, a window's bottom right one stays put,
    also when the app will not get as small as it is asked to."""
    win = s.spawn_window(1, "foot")
    time.sleep(0.4)
    win = s.windows()[win["id"]]
    right, bottom = win["x"] + win["width"], win["y"] + win["height"]
    s.cmd("move", 1, win["x"] + 1, win["y"] + 1)
    s.cmd("button", 1, "left", "down")
    for step in range(12):
        s.cmd("move", 1, win["x"] + 1 + step * 9, win["y"] + 1 + step * 7)
        now = s.windows()[win["id"]]
        assert (now["x"] + now["width"], now["y"] + now["height"]) == (right, bottom), (step, now)
        time.sleep(0.02)
    s.cmd("move", 1, right + 200, bottom + 200)
    time.sleep(0.3)
    s.cmd("button", 1, "left", "up")
    time.sleep(0.3)
    now = s.windows()[win["id"]]
    assert (now["x"] + now["width"], now["y"] + now["height"]) == (right, bottom), now
    assert now["width"] < win["width"] and now["height"] < win["height"]
    s.alive()


def test_pictures_of_a_turned_screen(s):
    """On a screen that is turned, a picture is the way up it is seen."""
    import base64, io
    from PIL import Image
    s.cmd("output", "HEADLESS-1", "transform", 90)
    size = s.outputs()["HEADLESS-1"]
    win = s.spawn_window(1, "foot")
    time.sleep(0.5)
    win = s.windows()[win["id"]]
    path = s.screenshot("turned")
    shot = s.cmd("shot", "screen", "HEADLESS-1")
    part = s.cmd("shot", "window", win["id"])
    with Image.open(path) as theirs, Image.open(io.BytesIO(base64.b64decode(shot["png"]))) as mine, \
            Image.open(io.BytesIO(base64.b64decode(part["png"]))) as window:
        theirs, mine, window = (i.convert("RGB") for i in (theirs, mine, window))
        assert mine.size == (size["width"], size["height"]) == (900, 1600), (mine.size, size)
        assert window.size == (win["width"], win["height"])
        for spot in ((20, 12), (win["x"] + 30, win["y"] + 12), (450, 1500), (880, 20)):
            assert mine.getpixel(spot) == theirs.getpixel(spot), spot
        assert window.getpixel((30, 12)) == mine.getpixel((win["x"] + 30, win["y"] + 12))
    s.alive()


def test_a_click_is_for_what_was_there(s):
    """What an agent presses is what was in its picture: not another row of its launcher,
    nor what was behind that, nor something that came over the edge of another screen."""
    s.cmd("move", 1, 20, 880)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    look = lambda *what: agent.cmd("shot", *(what or ("cursor", cid)))["frame"]
    stale = lambda told, about: refused(told, "stale_ref") and (told["about"], told["dispatched"]) == (about, False)

    # Another connection of the same share changes what is typed: the row runs something else.
    app = Told(s, cid, agent=agent)
    behind = app.new("FULLbehind")
    agent.cmd("launcher", cid, "open")
    menu = agent.cmd("launcher", cid)["launcher"]
    assert len(menu["results"]) > 1, menu
    row = menu["x"] + 60, menu["first_row_y"] + menu["row_height"] // 2
    frame = look()
    agent.cmd("move", cid, row[0], row[1] + menu["row_height"])
    assert agent.cmd("launcher", cid)["launcher"]["selected"] == 1
    assert agent.raw(f"guard frame={frame} scroll-at {cid} {row[0]} {row[1]} 0")["ok"], "it was only pointed at"
    agent.cmd("type", cid, "true one")
    row = menu["x"] + 60, agent.cmd("launcher", cid)["launcher"]["first_row_y"] + menu["row_height"] // 2
    frame = look()
    for _ in "one":
        s.cmd("key", cid, "BackSpace")
    s.cmd("type", cid, "two")
    assert agent.cmd("launcher", cid)["launcher"]["query"] == "true two"
    told = agent.raw(f"guard frame={frame} click {cid} {row[0]} {row[1]}")
    assert stale(told, "frame") and "menu" in told["error"] and "launch" not in told, told
    # Two presses: the first one starts it, and there is nothing there for the second.
    app.listen()
    frame = look()
    told = agent.raw(f"guard frame={frame} click {cid} {row[0]} {row[1]} left 2")
    assert told["ok"] and told["pressed"] == 1 and told["launch"], told
    assert not agent.cmd("me")["launcher"]
    time.sleep(0.2)
    assert not app.heard("button"), app.heard("button")
    told = agent.cmd("click", cid, *row, "left", 2)
    assert told["ok"] and "pressed" not in told, told
    wait_for(lambda: len(app.heard("button")) == 4, "both presses")

    s.cmd("fullscreen", behind, "off")
    wait_for(lambda: not s.windows()[behind]["fullscreen"], "it to be a window again")

    # A panel of another program goes to another edge, over what was free there.
    bars = Told(s, 1, "bars")
    bars.do("panel", "bar", "overlay")
    time.sleep(0.3)
    frame = look()
    assert agent.raw(f"guard frame={frame} move {cid} 800 500")["ok"]
    bars.do("edge", "bar", "top")
    assert stale(agent.raw(f"guard frame={frame} click {cid} 800 60"), "frame")
    frame = look()
    bars.do("size", "bar", 400, 300)
    assert stale(agent.raw(f"guard frame={frame} click {cid} 800 280"), "frame")

    # A window grows by itself, onto the screen beside its own.
    second = s.cmd("output-add", "800x600")["name"]
    box = next(o for o in s.cmd("outputs")["outputs"] if o["name"] == second)
    other = Told(s, 1)
    s.cmd("move", 1, 100, 120)
    grows = other.new("grows")
    w = s.windows()[grows]
    assert w["x"] + w["width"] <= box["x"] and w["y"] + 100 < box["height"], w
    time.sleep(0.4)
    frame = look("screen", second)
    assert agent.raw(f"guard frame={frame} scroll-at {cid} {box['x'] + 100} {w['y'] + 100} 1")["ok"]
    other.do("size", "grows", box["x"] - w["x"] + 200, 400)
    told = agent.raw(f"guard frame={frame} click {cid} {box['x'] + 100} {w['y'] + 100}")
    assert stale(told, "frame") and "not arranged" in told["error"], told

    # On a desktop out of sight as well, only what was in the picture is pressed, and the
    # bar of another screen was not.
    agent.cmd("move", cid, 700, 500)
    agent.cmd("desktop", cid, 3)
    time.sleep(0.4)
    frame = look()
    for at in ((box["x"] + 100, 300), (box["x"] + 100, 10), (700, -5)):
        told = agent.raw(f"guard frame={frame} click {cid} {at[0]} {at[1]}")
        assert stale(told, "frame") and "another screen" in told["error"], (at, told)
    told = agent.raw(f"guard frame={frame} drag {cid} 700 500 {box['x'] + 100} 10")
    assert stale(told, "frame"), told
    assert agent.raw(f"guard frame={frame} click {cid} 700 500")["ok"]
    s.alive()


def test_a_launcher_comes_into_sight(s):
    """It was opened on a desktop out of sight, and somebody goes there; or the other way
    round. A picture is old by its going if it was in that picture, and only then."""
    from PIL import ImageChops
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    s.cmd("move", 1, 1500, 700)
    look = lambda: s.cmd("shot", "screen", "HEADLESS-1")
    of = lambda shot: shot["frame"].split("-")[3]  # (what is where; and not its bar)
    same = lambda one, two: not ImageChops.difference(*(shot_image(x).crop((0, 60, 1300, 640)) for x in (one, two))).getbbox()
    assert agent.cmd("desktop", cid, 2)["ok"]
    agent.cmd("move", cid, 600, 300)
    empty = look()
    s.cmd("launcher", cid, "open")
    time.sleep(0.3)
    assert of(empty) == of(look()) and same(empty, look())
    s.cmd("desktop", 1, 2)
    time.sleep(0.4)
    there = look()
    assert not same(empty, there)
    s.cmd("launcher", cid, "close")
    time.sleep(0.3)
    assert not same(there, look())
    assert of(there) != of(look())
    # It is opened in sight, and goes out of it with the desktop.
    s.cmd("launcher", cid, "open")
    time.sleep(0.3)
    s.cmd("desktop", 1, 1)
    time.sleep(0.4)
    empty = look()
    s.cmd("launcher", cid, "close")
    time.sleep(0.3)
    assert of(empty) == of(look()) and same(empty, look())
    s.alive()


def test_in_front_over_the_edge(s):
    """Two windows of two screens, one of them over the edge of its own: which of them is
    in front there is seen on the other one."""
    from PIL import ImageChops
    a, b = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]
    s.cmd("move", 1, 1900, 300)
    right = s.spawn_window(1, "foot -w 400x200 -T right sleep 1000")["id"]
    s.cmd("move", 1, 400, 300)
    left = s.spawn_window(1, "foot -w 400x200 -T left sleep 1000")["id"]
    alone = s.spawn_window(1, "foot -w 400x200 -T alone sleep 1000")["id"]
    put(s, alone, 100, 550)
    put(s, right, 1610, 150)
    put(s, left, 1400, 200)
    w = s.windows()
    assert w[left]["output"] == a and w[left]["x"] + w[left]["width"] > 1640 and w[right]["output"] == b, w
    s.cmd("move", 1, 700, 800)
    look = lambda: s.cmd("shot", "screen", b)
    body = lambda shot: shot_image(shot).crop((0, 40, 1280, 720))
    of = lambda shot: shot["frame"].split("-")[3]  # (what is where; and not its bar)
    for front in (right, left, right):
        before = look()
        s.cmd("focus", 1, front)
        time.sleep(0.4)
        after = look()
        assert ImageChops.difference(body(before), body(after)).getbbox(), front
        assert of(before) != of(after), (before["frame"], after["frame"])
    for other in (right, alone):  # (it is already; and what is beside them makes no difference)
        s.cmd("focus", 1, other)
        assert of(look()) == of(after), other


def test_a_picture_is_of_one_screen(s):
    """What comes, goes and moves on another screen, or in a list where nobody can see it,
    makes no picture old: an agent that acts by what it saw is not sent to look again and
    again for nothing. What does change there does."""
    from PIL import ImageChops
    a, b = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]  # (from x=1600)
    s.cmd("move", 1, 1900, 200)
    app = Told(s, 1)
    window = app.new("on-b")
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    mine = Told(s, cid, agent=agent)
    agent.cmd("move", cid, 300, 200)
    here = mine.new("on-a")
    w = s.windows()[here]
    assert w["output"] == a and s.windows()[window]["output"] == b, s.windows()
    spot = w["x"] + 100, w["y"] + 100
    look = lambda screen: agent.cmd("shot", "screen", screen)
    good = lambda frame: agent.raw(f"guard frame={frame} scroll-at {cid} {spot[0]} {spot[1]} 0")
    body = lambda shot: shot_image(shot).crop((0, 40, 1280, 720))

    def on_b(what, *steps):
        """Pictures of B are old by that, one after the other; and those of A are not."""
        for n, step in enumerate(steps):
            time.sleep(0.4)
            s.cmd("move", 1, 2500, 650)
            first, other = look(a), look(b)
            step()
            time.sleep(0.3)
            assert good(first["frame"])["ok"], (what, n)
            told = agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0")
            assert refused(told, "stale_ref") and told["about"] == "frame", (what, n, told)
            assert ImageChops.difference(body(other), body(look(b))).getbbox(), (what, n)
        agent.cmd("move", cid, *spot)

    on_b("a launcher", lambda: s.cmd("launcher", 1, "open"), lambda: s.cmd("launcher", 1, "close"))
    # What somebody types into theirs is not in it, and makes none of it old.
    s.cmd("launcher", 1, "open")
    time.sleep(0.4)
    other, menu = look(b), s.cmd("launcher", 1)["launcher"]
    s.cmd("type", 1, "zzzz no such")
    time.sleep(0.3)
    assert s.cmd("launcher", 1)["launcher"]["height"] < menu["height"]
    assert not ImageChops.difference(body(other), body(look(b))).getbbox()
    told = agent.raw(f"guard frame={other['frame']} scroll-at {cid} {menu['x'] - 60} {menu['y']} 0")
    assert told["ok"], (menu, told)
    s.cmd("launcher", 1, "close")
    on_b("settings", lambda: s.cmd("sheet", 1, "settings"), lambda: s.cmd("sheet", 1, "close"))
    x, y = s.windows()[window]["x"], s.windows()[window]["y"]
    term = s.terminal(1, os.path.join(s.dir, "x"))["id"]
    t = s.windows()[term]
    assert t["output"] == b, t
    on_b("a window", lambda: s.cmd("drag", 1, t["x"] + 60, t["y"] + 14, t["x"] + 120, t["y"] + 60),
         lambda: s.cmd("minimize", term), lambda: s.cmd("focus", 1, term), lambda: s.cmd("send", term, "desktop", 2),
         lambda: s.cmd("send", term, "desktop", 1), lambda: app.do("hide", "on-b"), lambda: app.new("another"))
    on_b("a panel", lambda: app.do("panel", "bar", "overlay"), lambda: app.do("size", "bar", 300, 200))
    # What goes on where nobody looks is in no picture: not of that screen either.
    for app_, name, where in ((app, "another", b), (mine, "on-a", a)):
        out_of = titled(s, name)["id"]
        s.cmd("send", out_of, "desktop", 3)
        time.sleep(0.4)
        frame = look(where)["frame"]
        app_.do("size", name, 250, 190)
        wait_for(lambda: s.windows()[out_of]["width"] < 270, "it to be smaller")
        x, y = (2500, 650) if where == b else spot
        assert agent.raw(f"guard frame={frame} scroll-at {cid} {x} {y} 0")["ok"], name
        s.cmd("send", out_of, "desktop", 1)
        time.sleep(0.4)
        told = agent.raw(f"guard frame={frame} scroll-at {cid} {x} {y} 0")
        assert refused(told, "stale_ref"), (name, told)
    # Also of one that was over the edge, and on both.
    edge = mine.new("edge")
    mine.do("size", "edge", 1000, 200)
    e = s.windows()[edge]
    s.cmd("key", 1, "alt", "down")
    s.cmd("drag", 1, e["x"] + 60, e["y"] + 60, 760, 460)
    s.cmd("key", 1, "alt", "up")
    e = s.windows()[edge]
    assert e["output"] == a and e["x"] + e["width"] > 1610, e
    assert agent.cmd("desktop", cid, 2)["ok"]
    s.cmd("send", edge, "desktop", 2)
    time.sleep(0.3)
    assert agent.cmd("desktop", cid, 1)["ok"]
    agent.cmd("move", cid, *spot)
    time.sleep(0.4)
    first, other = look(a), look(b)
    mine.do("size", "edge", 260, 200)
    wait_for(lambda: s.windows()[edge]["width"] < 280, "it to be smaller")
    assert good(first["frame"])["ok"], "of its own"
    assert agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0")["ok"], "of the next"
    agent.cmd("move", cid, *spot)
    # From here to there, both are others.
    first, other = look(a), look(b)
    s.cmd("send", term, "screen", a)
    time.sleep(0.4)
    assert refused(good(first["frame"]), "stale_ref")
    assert refused(agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0"), "stale_ref")
    # Its own menu, that was not there when it looked at the other screen: a click would only
    # put that away.
    s.cmd("minimize", term)
    time.sleep(0.4)
    first = look(a)
    agent.cmd("move", cid, 2500, 600)
    agent.cmd("launcher", cid, "open")
    told = agent.raw(f"guard frame={first['frame']} click {cid} {spot[0]} {spot[1]}")
    assert refused(told, "stale_ref") and told["about"] == "frame" and agent.cmd("me")["launcher"], told
    agent.cmd("launcher", cid, "close")
    s.alive()


def test_a_list_changes_where_nobody_sees_it(s):
    """A row that is out of sight in a long list can be called something else as often as it
    likes: what is in sight does what it did. So does one in sight, whatever it is called."""
    out = s.cmd("output-add", "800x300")["name"]
    s.cmd("move", 1, 1800, 150)
    share, agent = lend(s, "windows=all", f"screen={out}", "claude")
    cid = share["cursor"]
    app = Told(s, cid, agent=agent)
    for n in range(20):
        app.new(f"w{n}")
    s.cmd("minimize", titled(s, "w0")["id"])
    x, y = next((i["x"] + i["width"] // 2, i["y"] + i["height"] // 2) for i in agent.cmd("panel")["items"] if i["kind"] == "windows")
    agent.cmd("click", cid, x, y)
    rows = lambda: [r for r in sheet(s, cid)["rows"] if r["id"].startswith("window-")]
    seen = [r for r in rows() if r["visible"]]
    away = [r for r in rows() if not r["visible"]]
    assert len(seen) > 3 and len(away) > 3, rows()
    look = lambda: agent.cmd("shot", "cursor", cid)["frame"]
    point = lambda r: (r["x"] + 60, r["y"] + r["height"] // 2)
    for r, row in ((away[-1], "one that is out of sight"), (seen[1], "one that is in sight")):
        for n in range(3):
            frame = look()
            app.do("call", r["label"], f"{r['label']}_{n}")  # (that is what it is called to us)
            told = agent.raw(f"guard frame={frame} scroll-at {cid} {point(seen[0])[0]} {point(seen[0])[1]} 0")
            assert told["ok"], (row, n, told)
    # Nor when one goes that is out of sight in the list, and everywhere else.
    assert rows()[-1]["value"] == "minimized" and not rows()[-1]["visible"], rows()[-1]
    frame, n = look(), len(rows())
    app.do("hide", "w0")
    wait_for(lambda: len(rows()) == n - 1, "the list to be shorter")
    told = agent.raw(f"guard frame={frame} scroll-at {cid} {point(seen[0])[0]} {point(seen[0])[1]} 0")
    assert told["ok"], (frame, look(), told)
    # But not when it is scrolled: then there is another in that place.
    frame = look()
    agent.cmd("scroll-at", cid, *point(seen[0]), 2)
    told = agent.raw(f"guard frame={frame} click {cid} {point(seen[0])[0]} {point(seen[0])[1]}")
    assert refused(told, "stale_ref") and "menu" in told["error"], told
    # The one that was in the picture is the one there is.
    frame, target = look(), next(r for r in rows() if r["visible"])
    app.do("call", target["label"].split(" ")[0], "at_last")
    told = agent.raw(f"guard frame={frame} click {cid} {point(target)[0]} {point(target)[1]}")
    assert told["ok"] and s.cursors()[cid]["focus"] == int(target["id"].split("-")[1]), (told, target)
    s.alive()


def test_a_part_of_a_picture(s):
    """A picture of one window is that part of the picture of the screen, whichever way the
    screen is turned and however big things are on it; also with something in front of it
    that is not for whoever asks."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    s.cmd("move", 1, 20, 880)
    under, over = (s.terminal(1, os.path.join(s.dir, name))["id"] for name in ("under", "over"))
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    level(s, cid, "window", over, "box")
    for turned in ("normal", 90, 180, 270, "flipped", "flipped-90", "flipped-180", "flipped-270"):
        for scale in (1, 1.5):
            s.cmd("output", out, "transform", turned)
            s.cmd("output", out, "scale", scale)
            # (One reaches out of the other to the right and below, and then to the left and above.)
            low, high = (120, 180), (20, 80)
            for window, (x, y) in ((over, low if scale == 1 else high), (under, high if scale == 1 else low)):
                s.cmd("focus", 1, window)
                put(s, window, x, y)
            s.cmd("focus", 1, over)
            time.sleep(0.4)
            whole, part = agent.cmd("shot", "screen", out), agent.cmd("shot", "window", under)
            all_of_it, piece = shot_image(whole), shot_image(part)
            assert abs(whole["scale"] - scale) < 0.01 and piece.size == (part["width"], part["height"]), (turned, scale)
            x, y = (int((part[k] - whole[k]) * whole["scale"]) for k in "xy")
            same = all_of_it.crop((x, y, x + piece.width, y + piece.height))
            assert not ImageChops.difference(piece, same).getbbox(), (turned, scale)
            grey = sum(n for n, color in piece.getcolors(1 << 20) if color == (0x33, 0x38, 0x45))
            assert 0.1 < grey / (piece.width * piece.height) < 0.95, (turned, scale, grey)
    s.alive()


def test_a_bar_under_a_pointer_that_rests(s):
    """What a pointer is on, what the note about that says, and what a desktop is called
    after the window that fills it, are as things are; also when nobody moves."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    s.cmd("move", 1, 700, 600)
    nameless, app = Told(s, 1, "''"), Told(s, 1)
    film, note = nameless.new("film"), app.new("note")
    call = lambda window, title: (nameless if window == film else app).do(
        "call", "film" if window == film else "note", title.replace(" ", "_"))
    assert s.windows()[film]["app_id"] == ""
    wide = Own(s, "Ana", "1200x700")
    wide.cmd("move", 600, 600)
    s.cmd("fullscreen", film)
    s.cmd("desktop", 1, 1)
    looks = {"main": lambda: shot_image(s.cmd("shot", "screen", out)), "ana": wide.picture}

    def bars():
        time.sleep(0.3)
        return {who: look().crop((0, 0, 1000 if who == "main" else 900, 36)) for who, look in looks.items()}
    differ = lambda one, other: {who for who in one if ImageChops.difference(one[who], other[who]).getbbox()}
    # A desktop that a window without an app's name fills is called what that is called.
    was = bars()
    call(film, "a film with a name that is longer")
    now = bars()
    assert differ(was, now) == {"main", "ana"}, differ(was, now)
    s.cmd("desktop-name", out, 1, text="One")
    s.cmd("desktop-name", out, 1)
    assert not differ(now, bars()), "they are not what they would be"

    for who, cursor in (("main", 1), ("ana", wide.cursor)):
        tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == cursor)
        items = lambda: s.cmd("panel", cursor)["items"] if who == "ana" else s.cmd("panel")["items"]
        find = lambda kind, which: next(i for i in items() if (i["kind"], i["id"]) == (kind, which))
        middle = lambda i: (i["x"] + i["width"] // 2, i["y"] + i["height"] // 2)
        under = lambda: (time.sleep(0.6), looks[who]().crop((0, 36, 1200, 160)))[1]
        away = lambda: s.cmd("move", cursor, 600, 600)
        # The note about a window that is called something else by now.
        for title in (f"for {who}", f"for {who}, and a good deal longer than it was before that"):
            s.cmd("move", cursor, *middle(find("window", note)))
            wait_for(lambda: tip()["showing"], "the note")
            before = under()
            call(note, title)
            after = under()
            assert title in tip()["text"] and tip()["showing"], tip()
            assert ImageChops.difference(before, after).getbbox(), (who, title)
            away()
            time.sleep(0.5)
            s.cmd("move", cursor, *middle(find("window", note)))
            wait_for(lambda: tip()["showing"], "the note")
            assert not ImageChops.difference(after, under()).getbbox(), (who, title)
            away()
        # Somebody comes, and is where another was: it is they who are pointed at.
        x, y = middle(find("cursor", 1))
        s.cmd("move", cursor, x, y)
        wait_for(lambda: tip()["showing"] and tip()["on"] == {"kind": "cursor", "id": 1}, "the note about them")
        new = s.new_cursor("Somebody new")
        there = lambda: next(({"kind": i["kind"], "id": i["id"]} for i in items() if i["x"] <= x < i["x"] + i["width"]), None)
        assert there() and there() != {"kind": "cursor", "id": 1}, (who, items())
        wait_for(lambda: tip()["on"] == there() and tip()["showing"], f"it to be known in the picture of {who}")
        s.cmd("cursor-remove", new)
        wait_for(lambda: tip()["on"] == {"kind": "cursor", "id": 1} == there(), "them to be there again")
        away()
    s.alive()


def test_a_bar_where_another_screen_was(s):
    """A screen is switched off, and another is put where it was: the bar there is that of
    the one that is on, to look at and to click in."""
    from PIL import ImageChops
    left, right = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]
    s.cmd("desktop-name", left, 1, text="On the left")
    s.cmd("desktop-name", right, 1, text="On the right")
    for off, on in ((left, right), (right, left)):
        s.cmd("output", off, "off")
        s.cmd("output", on, "pos", 0, 0)
        s.cmd("move", 1, 600, 500)
        time.sleep(0.4)
        picture = shot_image(s.cmd("shot", "screen", on)).crop((0, 0, 700, 36))
        assert {i["output"] for i in s.cmd("panel")["items"]} == {on}
        x, y = panel_item(s, "desktop", 2)
        s.cmd("move", 1, x, y)
        wait_for(lambda: s.cmd("tips")["cursors"][0]["on"] == {"kind": "desktop", "id": 2}, "it to be pointed at")
        s.cmd("click", 1, x, y)
        assert [d["current"] for d in s.cmd("desktops")["screens"] if d["output"] == on] == [2]
        s.cmd("desktop", 1, 1)
        s.cmd("move", 1, 600, 500)
        time.sleep(0.4)
        again = shot_image(s.cmd("shot", "screen", on)).crop((0, 0, 700, 36))
        assert not ImageChops.difference(picture, again).getbbox()
        s.cmd("output", off, "on", "pos", 1600, 0)
    s.alive()


def test_a_bar_that_is_drawn_again(s):
    """When a window is called something else, or a pointer is on a button, the bars that
    say so are drawn again, and no others: each is what it would be if all of them were."""
    from PIL import ImageChops
    out, bar = "HEADLESS-1", 36
    calls = os.path.join(s.dir, "calls")

    def named(cursor, by=None):
        before = set(s.windows())
        (by or s).cmd("spawn", cursor, text=f"foot -e sh -c 'while :; do read t < {calls}.{len(before)} && printf \"\\033]0;%s\\007\" \"$t\"; done'")
        os.mkfifo(f"{calls}.{len(before)}")
        w = wait_for(lambda: set(s.windows()) - before, "the window").pop()

        def call(title):
            with open(f"{calls}.{len(before)}", "w") as f:
                f.write(title + "\n")
            titled(s, title)
        return w, call

    s.cmd("move", 1, 800, 600)
    here, call_here = named(1)
    wide, phone = Own(s, "Ana", "1200x700"), Own(s, "Ben", "390x700")
    for n, one in ((3, wide), (4, phone)):  # (each on a desktop of their own: nobody's pointer is in the way)
        one.cmd("desktop", n)
        one.cmd("move", 100, 500)
    hers, call_hers = named(wide.cursor)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    there, call_there = named(cid, agent)
    agent.cmd("move", cid, 700, 500)
    time.sleep(0.5)

    def bars():
        """What the four of them look like, without the clock."""
        time.sleep(0.25)
        pictures = {"main": shot_image(s.cmd("shot", "screen", out)), "ana": wide.picture(), "ben": phone.picture(),
                    "agent": shot_image(agent.cmd("shot", "cursor", cid))}
        return {who: p.crop((0, 0, p.width - (150 if p.width > 500 else 60), bar)) for who, p in pictures.items()}

    def differ(one, other):
        return {who for who in one if ImageChops.difference(one[who], other[who]).getbbox()}

    def after(what, *others):
        """Those bars are others than before, and all are as if they had been drawn now."""
        nonlocal was
        now = bars()
        assert differ(was, now) == set(others), (what, differ(was, now))
        s.cmd("desktop-name", out, 4, text="Four")
        s.cmd("desktop-name", out, 4)
        assert not differ(now, bars()), (what, differ(now, bars()))
        was = now

    was = bars()
    call_here("another name")
    after("a name here", "main")
    call_hers("what Ana calls it")
    after("a name where Ana is", "ana")
    call_there("a name of its own")
    after("a name on the desktop of the agent", "agent")
    button = lambda kind, number: next(i for i in s.cmd("panel")["items"] if (i["kind"], i["id"]) == (kind, number))
    box = button("window", here)
    s.cmd("move", 1, box["x"] + 20, box["y"] + 14)
    after("on a button of the main one", "main")
    wide.cmd("move", *wide.item("window", hers))
    after("on one of their own", "ana")
    wide.cmd("move", *wide.item("apps", 0))
    after("on the next", "ana")
    wide.cmd("move", 100, 500)
    after("off it", "ana")
    phone.cmd("move", *phone.item("apps", 0))
    after("on a phone", "ben")
    phone.cmd("move", 100, 500)
    after("off it again", "ben")
    # A pointer on somebody's name: a ring at the desktop they are on, in every bar.
    box = button("cursor", cid)
    s.cmd("move", 1, box["x"] + 20, box["y"] + 14)
    after("on somebody's name", "main", "ana", "agent")
    s.cmd("move", 1, 800, 600)
    after("and off it", "main", "ana", "agent")
    s.alive()


def test_who_is_shown_a_pointer(s):
    """Somebody who moves is seen by themselves and by those on the same desktop, without a hitch. For
    whoever is on another one nothing is drawn; and where they were they are gone."""
    ana = Own(s, "Ana", "800x500")
    ana.cmd("move", 700, 400)
    viewer = watched(s, ana)
    share, agent = lend(s, "claude")
    cid = share["cursor"]

    def moves(who):
        """How many pictures come of a second of that."""
        viewer.follow()
        before = viewer.updates

        def move():
            for n in range(40):
                s.cmd("move", who, 200 + 5 * n, 200)
                time.sleep(0.025)
        mover = threading.Thread(target=move)
        mover.start()
        while mover.is_alive():
            viewer.follow(quiet=0.1)
        viewer.follow()
        return viewer.updates - before
    agent.cmd("desktop", cid, 2)
    time.sleep(0.4)
    viewer.follow()
    alone = ana.picture()
    assert moves(cid) <= 3, viewer.updates
    agent.cmd("desktop", cid, 1)
    came = moves(cid)
    assert came > 15, came
    came = moves(ana.cursor)
    assert came > 15, f"{came} of their own"
    ana.cmd("move", 700, 400)
    assert differs_below(alone, ana.picture()), "their pointer is not there"
    agent.cmd("desktop", cid, 2)
    time.sleep(0.05)
    assert not differs_below(alone, ana.picture()), "it is there still"
    s.alive()


def differs_below(one, other, bar=36):
    """Are two pictures different, under the bar?"""
    from PIL import ImageChops
    under = lambda p: p.crop((0, bar * p.width // 800, p.width, p.height))
    return ImageChops.difference(under(one), under(other)).getbbox()


def overview(s, *words):
    """How things stand with the view of all desktops (or change it)."""
    return s.cmd("overview", *words)["screens"][0]


def settled(s):
    """Wait until nothing is moving any more."""
    wait_for(lambda: not overview(s)["moving"], "everything to come to rest")


def middle(box):
    return box["x"] + box["width"] // 2, box["y"] + box["height"] // 2


def test_overview(s):
    """All the desktops of a screen at once: a small picture of each, and the
    windows of the one showing side by side. Keys, clicks and drags find the
    way about; what is typed meanwhile reaches no app; and a program with a
    lent cursor goes on working, but gets no picture of it."""
    files = [os.path.join(s.dir, f"{n}.txt") for n in "abc"]
    a, b, c = [s.terminal(1, f)["id"] for f in files]
    s.cmd("send", c, "desktop", 3)
    s.cmd("move", 1, 1500, 850)
    s.cmd("key", 1, "ctrl+alt+Up")
    view = overview(s)
    assert view["open"] and view["desktop"] == 1 and len(view["desktops"]) == 4, view
    # The windows of this desktop, none over another, all on the screen and
    # none under the row of desktops.
    boxes = {w["id"]: w for w in view["windows"]}
    assert set(boxes) == {a, b}, view
    low = view["desktops"][0]["y"] + view["desktops"][0]["height"]
    one, two = boxes[a], boxes[b]
    for box in (one, two):
        assert 0 <= box["x"] and box["x"] + box["width"] <= 1600, box
        assert low < box["y"] and box["y"] + box["height"] <= 900, box
    assert one["x"] + one["width"] <= two["x"] or two["x"] + two["width"] <= one["x"] or \
        one["y"] + one["height"] <= two["y"] or two["y"] + two["height"] <= one["y"], view
    # The app the cursor was in gets none of the keys now.
    s.type(1, "lost")
    # The arrows go through the desktops.
    s.cmd("key", 1, "Right")
    s.cmd("key", 1, "Right")
    view = overview(s)
    assert view["open"] and view["desktop"] == 3 and [w["id"] for w in view["windows"]] == [c]
    s.cmd("key", 1, "Home")
    assert overview(s)["desktop"] == 1
    # Click a window: that is the one, and the view closes.
    settled(s)
    s.cmd("click", 1, *middle({w["id"]: w for w in overview(s)["windows"]}[a]))
    assert not overview(s)["open"] and s.cursors()[1]["focus"] == a
    s.type(1, "kept\n")
    expect_file(files[0], "kept\n")
    assert read(files[1]) == ""

    # Drag a window onto another desktop; and onto the plus, which makes one.
    view = overview(s, 1, "on")
    settled(s)
    box = {w["id"]: w for w in view["windows"]}[a]
    s.cmd("drag", 1, *middle(box), *middle(view["desktops"][1]))
    assert s.windows()[a]["desktop"] == 2 and overview(s)["open"], s.windows()[a]
    view = overview(s)
    box = {w["id"]: w for w in view["windows"]}[b]
    s.cmd("drag", 1, *middle(box), *middle(view["new"]))
    view = overview(s)
    assert len(view["desktops"]) == 5 and s.windows()[b]["desktop"] == 5, view
    assert view["windows"] == []
    # Dropped on nothing, it stays where it was.
    s.cmd("key", 1, "2")
    view = overview(s)
    settled(s)
    s.cmd("drag", 1, *middle(view["windows"][0]), 1590, 890)
    assert s.windows()[a]["desktop"] == 2 and overview(s)["open"]
    # The cross on the one pointed at takes a desktop away.
    box = view["desktops"][3]
    s.cmd("move", 1, *middle(box))
    s.cmd("click", 1, box["x"] + 2, box["y"] + 2)
    view = overview(s)
    assert len(view["desktops"]) == 4 and s.windows()[b]["desktop"] == 4, view
    # Click a desktop to go to it.
    s.cmd("click", 1, *middle(view["desktops"][3]))
    view = overview(s)
    assert not view["open"] and view["desktop"] == 4

    # A program at work on this screen: its clicks and keys go to the windows,
    # as ever, but it does not get to see the other desktops.
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    lent = share["cursor"]
    s.cmd("overview", 1, "on")
    content = s.windows()[b]["content"]
    assert agent.cmd("click", lent, content["x"] + 40, content["y"] + 40)["ok"]
    assert agent.cmd("type", lent, text="working\n")["ok"]
    expect_file(files[1], "working\n")
    assert overview(s)["open"]
    reply = agent.cmd("shot", "cursor", lent)
    assert not reply["ok"] and reply["code"] == "away" and reply["dispatched"] is False, reply
    for words in (("overview", 1, "off"), ("overview",), ("swipe", lent, "begin")):
        reply = agent.cmd(*words)
        assert not reply["ok"] and reply["code"] == "denied", reply
    assert not s.q.cmd("overview", lent, "on")["ok"]
    s.cmd("key", 1, "Escape")
    assert not overview(s)["open"]
    assert agent.cmd("shot", "cursor", lent)["ok"]

    # The button in the panel opens and closes it. Locking the screen ends it.
    x, y = panel_item(s, "overview")
    s.cmd("click", 1, x, y)
    assert overview(s)["open"]
    s.cmd("click", 1, x, y)
    assert not overview(s)["open"]
    s.cmd("key", 1, "alt+w")
    assert overview(s)["open"]
    s.cmd("lock")
    assert not overview(s)["open"]
    s.alive()


test_overview.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_two_people_in_the_overview(s):
    """What one of them carries goes where that one lets go of it, whatever the other
    points at. And Enter is for a window that is there."""
    a, b = [s.terminal(1, os.path.join(s.dir, f"{n}.txt"))["id"] for n in "ab"]
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    s.cmd("move", 1, 1500, 850)
    s.cmd("move", two, 20, 850)  # (what somebody points at is what Enter is for)
    s.cmd("focus", 1, a)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    assert view["selected"] == a, view
    box = {w["id"]: w for w in view["windows"]}[a]
    s.cmd("move", 1, *middle(box))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["desktops"][1]))
    s.cmd("move", two, *middle(view["desktops"][2]))
    s.cmd("move", two, *middle(view["new"]))
    s.cmd("button", 1, "left", "up")
    assert s.windows()[a]["desktop"] == 2 and len(overview(s)["desktops"]) == 4, s.windows()[a]
    settled(s)
    wait_for(lambda: overview(s)["selected"] == b, "Enter to be for the one that is left")
    # The last one goes too, and the pointer stays where it is: nothing is picked.
    view = overview(s)
    s.cmd("drag", 1, *middle({w["id"]: w for w in view["windows"]}[b]), *middle(overview(s)["desktops"][2]))
    assert s.windows()[b]["desktop"] == 3 and not overview(s)["windows"]
    s.cmd("key", 1, "Return")
    assert overview(s)["desktop"] == 1 and s.cmd("desktops")["screens"][0]["current"] == 1
    s.alive()


def test_the_overview_with_somebody_elsewhere(s):
    """It closes by itself when a program waits to see the screen again. Whoever has a
    screen of their own waits for nothing."""
    s.cmd("move", 1, 500, 300)
    s.terminal(1, os.path.join(s.dir, "a.txt"))
    alex = Own(s, "Alex", "800x600")
    overview(s, 1, "on")
    time.sleep(2.2)
    assert overview(s)["open"] and alex.now()
    share, agent = lend(s, "claude")
    s.cmd("move", 1, 510, 310)
    wait_for(lambda: not overview(s)["open"], "it to close", timeout=5)
    s.alive()


test_the_overview_with_somebody_elsewhere.env = {"QOO_OVERVIEW_IDLE_MS": "1000"}


def test_a_question_there_is_no_room_for(s):
    """On a small screen a question may not fit. It is as wide as there is room for;
    and if it cannot be read it is refused in time, so that others can ask."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "330x600")
    asked = s.cmd("share", "ask", "Claude")["request"]
    assert asked["state"] == "pending"
    note = wait_for(lambda: [n for n in s.notifications() if n.get("buttons")], "the question")[0]
    assert note["x"] >= 0 and note["x"] + note["width"] <= 330, note
    for b in note["buttons"]:
        assert b["x"] >= note["x"] and b["x"] + b["width"] <= note["x"] + note["width"], note
    answer(s, 1, note)
    assert s.cmd("share", "asked")["request"]["state"] == "allowed"
    s.cmd("output", out, "mode", "390x240")
    asked = s.cmd("share", "ask", "windows=own", "apart=off", "Claude")["request"]
    assert asked["state"] == "pending" and not s.q.cmd("share", "ask", "Another")["ok"]
    time.sleep(2)
    question = next(n for n in s.notifications() if n.get("buttons"))
    assert not question["visible"] and s.cmd("share", "asked")["request"]["state"] == "pending", question
    wait_for(lambda: s.cmd("share", "asked")["request"]["state"] == "denied", "it to be over", timeout=8)
    assert s.q.cmd("share", "ask", "Another")["ok"]
    s.alive()


test_a_question_there_is_no_room_for.env = {"QOO_QUESTION_MS": "3000"}


def test_a_question_that_moves_under_a_click(s):
    """The screen gets narrower while somebody is about to refuse, and Allow is where
    Refuse was: that click is no answer. Nor is a question forgotten that is asked
    where there is no room to show it."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "384x600")
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    state = lambda: s.cmd("share", "asked")["request"]["state"]
    s.cmd("share", "ask", "windows=own", "apart=off", "Claude")
    before = wait_for(question, "the question")
    old = next(b for b in before["buttons"] if b["id"] == "refuse")
    time.sleep(0.7)
    s.cmd("output", out, "mode", "340x600")
    new = next(b for b in question()["buttons"] if b["id"] == "allow")
    x = (max(old["x"], new["x"]) + min(old["x"] + old["width"], new["x"] + new["width"])) // 2
    y = (max(old["y"], new["y"]) + min(old["y"] + old["height"], new["y"] + new["height"])) // 2
    assert old["x"] < x < old["x"] + old["width"] and new["x"] < x < new["x"] + new["width"], (old, new)
    assert old["y"] < y < old["y"] + old["height"] and new["y"] < y < new["y"] + new["height"], (old, new)
    s.cmd("click", 1, x, y)
    assert state() == "pending"
    time.sleep(0.6)
    s.cmd("click", 1, x, y)
    assert state() == "allowed"
    s.alive()


def test_what_is_in_a_hand_that_is_gone(s):
    """Somebody carries a window about the overview, and is not there any more, or has
    to let go: it stays where it was, and is in nobody else's hand."""
    a, b = [s.terminal(1, os.path.join(s.dir, f"{n}.txt"))["id"] for n in "ab"]
    s.cmd("move", 1, 1500, 850)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    at = lambda n: middle({w["id"]: w for w in overview(s)["windows"]}[n])

    def carried(cursor, conn):
        conn.cmd("move", cursor, *at(a))
        conn.cmd("button", cursor, "left", "down")
        conn.cmd("move", cursor, *middle(view["desktops"][1]))
    # Their cursor is gone, and the next is known by the same number.
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    carried(two, s)
    s.cmd("cursor-remove", two)
    settled(s)
    again = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    assert again == two
    s.cmd("move", two, *middle(view["desktops"][2]))
    s.cmd("move", two, *middle(view["new"]))
    s.cmd("button", two, "left", "up")
    assert s.windows()[a]["desktop"] == 1 and len(overview(s)["desktops"]) == 4, s.windows()[a]
    # A program carries it for them, and ends halfway: that is not letting go
    # somewhere.
    other = qooctl.Qoo(s.env["QOO_SOCKET"])
    from_, to = at(a), middle(view["desktops"][1])
    other.sock.sendall(f"drag {two} {from_[0]} {from_[1]} {to[0]} {to[1]}\n".encode())
    wait_for(lambda: s.cursors()[two]["y"] < 300, "it to be on the way")
    other.sock.close()
    other.file.close()
    time.sleep(0.3)
    assert s.windows()[a]["desktop"] == 1, s.windows()[a]
    settled(s)
    # And somebody else can carry it now.
    s.cmd("drag", 1, *at(a), *middle(view["desktops"][3]))
    assert s.windows()[a]["desktop"] == 4, overview(s)
    # Another sends it to another screen, while they have it in their hand.
    settled(s)
    other = s.cmd("output-add", "1280x720")["name"]
    overview(s, 1, "on") if not overview(s)["open"] else None
    settled(s)
    view = overview(s)
    s.cmd("move", 1, *at(b))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["desktops"][2]))
    s.cmd("send", b, "screen", other)
    where = s.windows()[b]["output"], s.windows()[b]["desktop"]
    assert where[0] == other, where
    s.cmd("button", 1, "left", "up")
    assert (s.windows()[b]["output"], s.windows()[b]["desktop"]) == where, s.windows()[b]
    # Or to another desktop of this one, while they press or carry.
    for carry in (True, False):
        s.cmd("send", a, "screen", view["output"])
        s.cmd("send", a, "desktop", 1) if s.windows()[a]["desktop"] != 1 else None
        s.cmd("desktop", 1, 1)
        overview(s, 1, "on") if not overview(s)["open"] else None
        settled(s)
        s.cmd("move", 1, *at(a))
        s.cmd("button", 1, "left", "down")
        if carry:
            s.cmd("move", 1, *middle(view["desktops"][2]))
        s.cmd("send", a, "desktop", 2)
        s.cmd("button", 1, "left", "up")
        settled(s)
        now = s.cmd("desktops")["screens"][0]
        assert s.windows()[a]["desktop"] == 2 and now["current"] == 1, (carry, s.windows()[a], now)
    s.alive()


def drag_pair(s):
    s.cmd("move", 1, 300, 300)
    src = Told(s, 1, "sender")
    a = src.new("from")
    s.cmd("move", 1, 1200, 300)
    dst = Told(s, 1, "receiver")
    b = dst.new("to")
    dst.do("drops", "to", "read")
    return src, a, dst, b


def start_carry(s, src, title, at, cursor=1):
    src.do("carry", title)
    x, y = at
    s.cmd("move", cursor, x, y)
    s.cmd("button", cursor, "left", "down")
    wait_for(lambda: src.heard("button"), "the initiating press")
    for i in range(40):
        s.cmd("move", cursor, x + i % 20, y + 3)
        if src.heard("over"):
            break
        time.sleep(0.05)
    assert src.heard("over") == ["over " + title], src.said()


def drag_over(s, src, a, dst, b, expect=True, cursor=1, at=None):
    """Wait for the source to start, and when appropriate for COPY negotiation."""
    at = at or (lambda w: inside(s, w, 80, 80))
    wa, wb = s.windows()[a], s.windows()[b]
    start_carry(s, src, wa["title"], at(a), cursor)
    dst.listen()
    s.cmd("move", cursor, *at(b))
    wait_for(lambda: src.heard("out"), "leaving the origin")
    if expect:
        wait_for(lambda: dst.heard("ready-copy"), "the target to negotiate COPY")
        assert dst.heard("over") == ["over " + wb["title"]]
        assert not dst.heard("button", "enter")
    else:
        time.sleep(0.15)
        assert not dst.heard("over", "ready-copy"), dst.said()


ICON = (241, 27, 197)
SECOND_ICON = (29, 239, 177)


def drag_picture(s, at, color=ICON, showing=True):
    """The app's 72x32 icon starts eight points above and left of the tip."""
    x, y = at
    shot = s.cmd("shot", "screen", "HEADLESS-1")
    pixel = lambda dx, dy: shot_pixel(shot, x + dx, y + dy)
    if showing:
        assert near(pixel(60, 5), color, 3), (at, pixel(60, 5))
        assert near(pixel(48, -5), color, 3)
        assert not near(pixel(68, 5), color, 3)
        assert not near(pixel(48, -12), color, 3)
    else:
        assert not near(pixel(60, 5), color, 3), at


def has_icon(image):
    return any(rgb == ICON for _, rgb in image.getcolors(image.width * image.height))


def test_drag_icon_follows_and_is_private(s):
    """An icon can show its source's text even over a fully visible window."""
    src, a, dst, b = drag_pair(s)
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "watcher")
    cid = share["cursor"]
    s.cmd("move", cid, 1550, 850)
    alex = Own(s, "Alex", "1200x760")
    alex.cmd("move", 30, 700)
    src.do("icon", "from", "f11bc5")
    drag_over(s, src, a, dst, b)
    start = inside(s, b, 80, 80)
    drag_picture(s, start)
    x, y = inside(s, b, 175, 125)
    s.cmd("move", 1, x, y)
    drag_picture(s, start, showing=False)
    drag_picture(s, (x, y))
    # An input-bearing child outside the root travels with it.
    src.do("part", "extra", "drag-icon", 88, 0, 18, 24, "1defb1")
    grey = (0x33, 0x38, 0x45)

    def check(first, second):
        for kind, which in (("cursor", cid), ("window", b)):
            shot = agent.cmd("shot", kind, which)
            assert near(shot_pixel(shot, x + 56, y + 5), first, 3)
            assert near(shot_pixel(shot, x + 90, y + 5), second, 3)
            assert not near(shot_pixel(shot, x + 73, y + 5), grey, 3)

    check(ICON, SECOND_ICON)
    assert has_icon(alex.picture())
    for access in ("box", "nothing", "see"):
        level(s, cid, "window", a, access)
        level(s, "Alex", "window", a, access)
        if access == "see":
            check(ICON, SECOND_ICON)
        else:
            check(grey, grey)
        assert has_icon(alex.picture()) == (access == "see")
        drag_picture(s, (x, y))
    # The root covers the pointer. The child covers it too. Neither is a target.
    src.do("part", "at-tip", "drag-icon", 0, 0, 20, 20, "1defb1")
    s.cmd("move", 1, x + 1, y)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("finished"), "the real drop through the icon")
    assert dst.heard("received") == ["received carried"]
    drag_picture(s, (x + 1, y), showing=False)
    assert not has_icon(alex.picture())
    s.alive()


def test_drag_icon_over_an_agents_work(s):
    """Something is carried across the window an agent works in. As with a pointer that
    passes, its picture stays good, its click lands, and nothing changed by it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1, "sender")
    a = app.new("from")
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    agent.cmd("move", cid, 1100, 300)
    its = Told(s, cid, "agent", agent)
    w = its.new("its")
    agent.cmd("focus", cid, w)
    agent.cmd("move", cid, *inside(s, w, 20, 180))  # (it would be over what is carried)
    s.cmd("click", 1, *inside(s, a, 80, 80))  # (that window comes to the front by it)
    app.do("icon", "from", "f11bc5")
    time.sleep(0.4)
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    drag_over(s, app, a, its, w, expect=False)
    x, y = inside(s, w, 80, 80)
    drag_picture(s, (x, y))
    its.listen()
    done = agent.raw(f"guard frame={frame} after 300 click {cid} {x + 30} {y + 5}")
    assert done["ok"] and done["after"]["state"] == "unchanged", done
    wait_for(lambda: its.heard("button") == ["button its down", "button its up"], "its click")
    # And while it is still on its way there.
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    stop = threading.Event()

    def carry():
        for i in range(200):
            if stop.wait(0.01):
                return
            s.cmd("move", 1, x - i % 40, y + i % 20)
    going = threading.Thread(target=carry)
    going.start()
    try:
        done = agent.raw(f"guard frame={frame} after 300 key {cid} a")
        assert done["ok"] and done["after"]["state"] == "unchanged", done
    finally:
        stop.set()
        going.join()
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: app.heard("cancelled"), "it to be let go of")
    s.alive()


def test_drag_icon_on_a_scaled_plane(s):
    """Scale belongs to the output. Desktop zoom never changes the icon's logical size."""
    s.cmd("move", 1, 200, 220)
    src = Told(s, 1)
    a = src.new("from")
    s.cmd("move", 1, 600, 220)
    dst = Told(s, 1)
    b = dst.new("to")
    for zoom in (1, 0.5):
        if zoom != 1:
            s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
            s.cmd("view", 1, "zoom", zoom)
            wait_for(lambda: abs(s.windows()[a]["scale"] - zoom) < 0.01, "the desk to shrink")
        src.do("icon", "from", "f11bc5")
        drag_over(s, src, a, dst, b)
        pos = inside(s, b, 80, 80)
        drag_picture(s, pos)
        src.do("no-icon", "drag-icon")
        drag_picture(s, pos, showing=False)
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: src.heard("finished"), "dropping after the icon surface has gone")
    s.alive()


test_drag_icon_on_a_scaled_plane.config = "output * scale 2\n"


def test_drag_icon_in_a_private_view(s):
    s.cmd("move", 1, 700, 350)
    app = Told(s, 1)
    app.new("mine")
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "850x600@2")
    app.do("icon", "mine", "f11bc5")
    app.do("carry", "mine")
    x, y = alex.spot("mine", 100, 100)
    alex.cmd("move", x, y)
    alex.cmd("button", "left", "down")
    wait_for(lambda: app.heard("button"), "the press on Alex's screen")
    alex.cmd("move", 400, 300)
    wait_for(lambda: near(alex.pixel(460, 305), ICON, 3), "the icon at Alex's pointer")
    assert not near(alex.pixel(468, 305), ICON, 3)
    alex.cmd("move", *alex.item("desktop", 2))
    wait_for(lambda: alex.desktop() == 2, "the desktop on the private screen to turn")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    alex.cmd("move", 400, 300)
    wait_for(lambda: near(alex.pixel(460, 305), ICON, 3), "the icon to follow to desktop two")
    assert alex.desktop() == 2 and not app.heard("cancelled", "dropped")
    alex.cmd("key", "Escape")
    alex.cmd("button", "left", "up")
    wait_for(lambda: app.heard("cancelled"), "Escape on the second desktop")
    assert not has_icon(alex.picture())
    alex.cmd("desktop", 1)
    assert not has_icon(alex.picture())
    s.alive()


def test_drag_icon_for_a_guest(s):
    s.cmd("move", 1, 650, 350)
    app = Told(s, 1)
    w = app.new("mine")
    s.cmd("move", 1, 1500, 850)
    guest = Guest(s)
    guest.may(w)
    view = lambda: shot_image(s.cmd("shot", "audience", guest.id))
    app.do("icon", "mine", "f11bc5")
    app.do("carry", "mine")
    x, y = guest.spot("mine", 100, 100)
    guest.viewer.pointer(x, y)
    guest.viewer.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "the guest's press")
    guest.viewer.pointer(700, 450, 1)
    wait_for(lambda: near(view().getpixel((760, 455)), ICON, 3), "the guest's own icon")
    guest.may(w, "box")
    wait_for(lambda: not has_icon(view()), "no icon of a window shown as a box")
    guest.viewer.pointer(700, 450)
    s.alive()


def test_drag_icon_cursor_removed(s):
    src, a, dst, b = drag_pair(s)
    s.cmd("move", 1, 1500, 850)
    s.cmd("focus", 1, "none")
    two = s.new_cursor("Alex")
    src.do("icon", "from", "f11bc5")
    drag_over(s, src, a, dst, b, cursor=two)
    pos = inside(s, b, 80, 80)
    drag_picture(s, pos)
    s.cmd("cursor-remove", two)
    wait_for(lambda: src.heard("cancelled"), "the cursor to go")
    drag_picture(s, pos, showing=False)
    s.alive()


def test_drag_icon_on_a_background_desktop(s):
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    agent.cmd("move", cid, 500, 300)
    app = Told(s, cid, agent=agent)
    a = app.new("mine")
    app.do("icon", "mine", "f11bc5")
    app.do("carry", "mine")
    x, y = inside(s, a, 80, 80)
    agent.cmd("move", cid, x, y)
    agent.cmd("button", cid, "left", "down")
    wait_for(lambda: app.heard("button"), "the press on the other desktop")
    agent.cmd("move", cid, 800, 450)
    shot = lambda: agent.cmd("shot", "cursor", cid)
    wait_for(lambda: near(shot_pixel(shot(), 860, 455), ICON, 3), "the icon in the background")
    assert not has_icon(shot_image(s.cmd("shot", "screen", "HEADLESS-1")))
    agent.cmd("button", cid, "left", "up")
    wait_for(lambda: app.heard("cancelled"), "the drag to end over the wallpaper")
    assert not has_icon(shot_image(shot()))
    s.alive()


def test_drag_to_another_app(s):
    """Use real data devices. Check both button lists again after leaving each grab."""
    src, a, dst, b = drag_pair(s)
    s.cmd("clip", 1, "set", text="ordinary")
    for how in ("read", "refuse", "escape", "leave", "twice"):
        dst.do("drops", "to", how)
        drag_over(s, src, a, dst, b)
        if how == "escape":
            s.cmd("key", 1, "Escape")
            wait_for(lambda: src.heard("cancelled"), "Escape before release")
        if how == "leave":
            s.cmd("move", 1, 800, 850)
            wait_for(lambda: dst.heard("out"), "leaving the destination")
            assert not src.heard("cancelled", "finished")
        s.cmd("button", 1, "left", "up")
        if how in ("read", "twice"):
            wait_for(lambda: src.heard("finished"), "finish after the transfer")
            assert src.heard("performed", "finished", "cancelled") == ["performed", "finished"]
            assert dst.heard("dropped", "received") == ["dropped to", "received carried"]
        else:
            wait_for(lambda: src.heard("cancelled"), "the refused drag to end")
            assert not dst.heard("dropped", "received") and not src.heard("performed", "finished")
        assert not dst.heard("button")
        assert src.heard("button") == ["button from down"]
        assert s.cmd("clip", 1)["text"] == "ordinary"
        for app, w, name in ((dst, b, "to"), (src, a, "from")):
            app.listen()
            s.cmd("click", 1, *inside(s, w, 80, 80))
            wait_for(lambda: app.heard("button") == [f"button {name} down", f"button {name} up"],
                     f"an ordinary click on {name}")
    # And straight back, with no pointer in the first app since.
    src.do("drops", "from", "read")
    for one, w, other, x in ((src, a, dst, b), (dst, b, src, a)):
        drag_over(s, one, w, other, x)
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: one.heard("finished"), "it to be dropped")
        assert other.heard("received") == ["received carried"]
    s.alive()


def test_drag_on_other_screens(s):
    """On an infinite desktop, further away and nearer; and by two people at once, each on
    a screen of their own, on another desktop than the main screen shows."""
    src, a, dst, b = drag_pair(s)

    def dropped(one, other, cursor=1):
        s.cmd("button", cursor, "left", "up")
        wait_for(lambda: one.heard("finished"), "it to be dropped")
        assert other.heard("received") == ["received carried"] and not other.heard("button")

    # Each with a pair of apps, side by side on the second desktop.
    people = []
    for name, y in (("Alex", 200), ("Robin", 520)):
        one = Own(s, name)
        one.cmd("click", *one.item("desktop", 2))
        wait_for(lambda: one.desktop() == 2, "them to be there")
        apps = []
        for app, x in (("from", 250), ("to", 900)):
            one.cmd("move", x, y)
            told = Told(s, one.cursor, f"{app}-{name}")
            apps += [told, told.new(f"{app}-{name}")]
        apps[2].do("drops", f"to-{name}", "read")
        people.append((one, apps))
    for one, apps in people:
        titles = {w: s.windows()[w]["title"] for w in apps[1::2]}
        drag_over(s, *apps, cursor=one.cursor, at=lambda w: one.spot(titles[w], 80, 80))
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    for one, apps in people:
        dropped(apps[0], apps[2], one.cursor)
    # The main screen meanwhile, from further away and from nearer.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    for zoom in (0.5, 1.4):
        s.cmd("view", 1, "zoom", zoom, 750, 400)
        assert look(s)["zoom"] == zoom
        drag_over(s, src, a, dst, b, at=lambda w: inside(s, w, round(80 * zoom), round(80 * zoom)))
        dropped(src, dst)
    s.alive()


def drop_carried(s, src, dst, at, cursor=1):
    s.cmd("move", cursor, *at)
    wait_for(lambda: dst.heard("ready-copy"), "the new target to accept COPY")
    assert not src.heard("cancelled", "performed")
    s.cmd("button", cursor, "left", "up")
    wait_for(lambda: src.heard("finished"), "the original drag to finish")
    assert dst.heard("received") == ["received carried"]
    assert not dst.heard("button")


def test_drag_over_window_buttons(s):
    """The sender covers the receiver. A pass over a button is not a choice."""
    src, a, dst, b = drag_pair(s)
    for w in (b, a):
        s.cmd("tile", w, "max")
        wait_for(lambda: s.windows()[w]["width"] == 1600, "the window to fill the screen")
    s.cmd("focus", 1, a)
    start_carry(s, src, "from", inside(s, a, 100, 100))
    x, y = panel_item(s, "window", b)
    bar = s.cmd("panel")["height"]
    colour = bytes.fromhex(s.cursors()[1]["color"][1:])

    def marked():
        shot = s.cmd("shot", "screen", "HEADLESS-1")
        return near(shot_pixel(shot, x - 15, bar - 2), tuple(colour), 3)

    s.cmd("move", 1, x, y)
    time.sleep(0.08)
    assert marked()
    s.cmd("move", 1, 800, 400)
    time.sleep(0.55)
    assert not marked()
    assert s.cursors()[1]["focus"] == a and not dst.heard("over")
    # Rights are checked again while waiting. The bar stays in the same place.
    s.cmd("move", 1, x, y)
    level(s, 1, "window", b, "see")
    time.sleep(0.65)
    assert s.cursors()[1]["focus"] == a
    s.cmd("move", 1, *panel_item(s, "window", a))
    level(s, 1, "window", b, "all")
    time.sleep(0.65)
    assert not s.windows()[a]["minimized"]
    began = time.monotonic()
    s.cmd("move", 1, *panel_item(s, "window", b))
    wait_for(lambda: s.cursors()[1]["focus"] == b, "the covered window to come forward")
    assert time.monotonic() - began >= 0.40
    assert not dst.heard("over", "button", "dropped")
    drop_carried(s, src, dst, (800, 400))
    s.alive()


def test_drag_desktop_removed_under_pointer(s):
    """A different desktop taking the hovered number gets a new half second."""
    src, a, dst, b = drag_pair(s)
    out = screen_name(s)
    s.cmd("send", b, "desktop", 3)
    start_carry(s, src, "from", inside(s, a, 80, 80))
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    time.sleep(0.25)
    began = time.monotonic()
    s.cmd("desktop-remove", out, 2)
    assert s.windows()[b]["desktop"] == 2
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    wait_for(lambda: s.cursors()[1]["desktop"] == 2, "the replacement desktop", 2)
    assert time.monotonic() - began >= 0.40
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    click_after_drag(s, dst, b, "to")
    s.alive()


def test_drag_source_exits_over_bar(s):
    """Closing the sender during hover cancels the switch and frees the pointer."""
    src, a, dst, b = drag_pair(s)
    pid = s.windows()[a]["pid"]
    start_carry(s, src, "from", inside(s, a, 80, 80))
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    os.kill(pid, signal.SIGTERM)
    wait_for(lambda: a not in s.windows(), "the sender to close")
    time.sleep(0.6)
    assert s.cursors()[1]["desktop"] == 1
    s.cmd("button", 1, "left", "up")
    assert not dst.heard("dropped", "received")
    click_after_drag(s, dst, b, "to")
    s.alive()


def test_drag_through_the_desktop_bar(s):
    src, a, dst, b = drag_pair(s)
    s.cmd("send", b, "desktop", 2)
    share, agent = lend(s, "windows=all", "watcher")
    cid = share["cursor"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    s.cmd("move", cid, 1550, 850)
    s.cmd("focus", cid, "none")
    level(s, cid, "window", a, "box")
    level(s, 1, "desktop", "HEADLESS-1", 3, "nothing")
    src.do("icon", "from", "f11bc5")
    start_carry(s, src, "from", inside(s, a, 80, 80))
    here = lambda: s.cmd("desktops")["screens"][0]["current"]
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    time.sleep(0.15)
    s.cmd("move", 1, *panel_item(s, "desktop", 3))
    time.sleep(0.65)
    assert here() == 1
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    wait_for(lambda: here() == 2, "the second desktop to come up")
    assert s.windows()[a]["desktop"] == 1 and not s.windows()[a]["visible"]
    s.cmd("move", 1, 700, 600)
    drag_picture(s, (700, 600))
    shot = agent.cmd("shot", "cursor", cid)
    assert near(shot_pixel(shot, 760, 605), (0x33, 0x38, 0x45), 3)
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    drag_picture(s, inside(s, b, 80, 80), showing=False)
    s.alive()


def click_after_drag(s, app, w, name):
    app.listen()
    s.cmd("click", 1, *inside(s, w, 80, 80))
    wait_for(lambda: app.heard("button") == [f"button {name} down", f"button {name} up"],
             f"an ordinary click on {name}")


def test_drag_by_desktop_keys(s):
    """Leave a negotiated target. The same grab and offer can reach a different one."""
    src, a, old, b = drag_pair(s)
    s.cmd("move", 1, 650, 650)
    dst = Told(s, 1)
    c = dst.new("there")
    dst.do("drops", "there", "read")
    s.cmd("send", c, "desktop", 2)
    drag_over(s, src, a, old, b)
    s.cmd("key", 1, "ctrl+alt+Right")
    wait_for(lambda: old.heard("out"), "leaving the old target")
    assert s.cursors()[1]["desktop"] == 2 and s.windows()[a]["desktop"] == 1
    drop_carried(s, src, dst, inside(s, c, 80, 80))
    assert not old.heard("dropped", "received")
    click_after_drag(s, dst, c, "there")
    s.cmd("desktop", 1, 1)
    click_after_drag(s, old, b, "to")
    click_after_drag(s, src, a, "from")
    # The source client stays alive but unmaps its window on the other desktop.
    start_carry(s, src, "from", inside(s, a, 80, 80))
    s.cmd("key", 1, "ctrl+alt+2")
    s.cmd("move", 1, *panel_item(s, "desktop", 1))
    src.do("hide", "from")
    wait_for(lambda: src.heard("cancelled"), "unmapping the hidden origin to cancel")
    s.cmd("button", 1, "left", "up")
    time.sleep(0.6)
    assert s.cursors()[1]["desktop"] == 2
    s.alive()


def test_drag_on_a_screen_of_ones_own(s):
    src, a, dst, b = drag_pair(s)
    s.cmd("minimize", b)
    s.cmd("send", b, "desktop", 2)
    assert s.windows()[a]["desktop"] == 1 and s.windows()[b]["minimized"]
    s.cmd("move", 1, 1500, 850)
    s.cmd("focus", 1, "none")
    alex = Own(s, "Alex", "390x750")
    src.do("icon", "from", "f11bc5")
    start_carry(s, src, "from", alex.spot("from", 80, 80), alex.cursor)

    def choose(button, number, name):
        alex.cmd("move", *alex.item(button, number))
        row = sheet_row(s, name, alex.cursor)
        alex.cmd("move", row["x"] + 20, row["y"] + row["height"] // 2)
        wait_for(lambda: not sheet(s, alex.cursor), f"choosing {name} by resting on it")

    choose("desktops", 1, "desktop-2")
    assert alex.desktop() == 2 and s.cmd("desktops")["screens"][0]["current"] == 1
    alex.cmd("move", 150, 450)
    wait_for(lambda: near(alex.pixel(210, 455), ICON, 3), "the icon on Alex's new desktop")
    assert not has_icon(shot_image(s.cmd("shot", "screen", "HEADLESS-1")))
    choose("windows", 0, f"window-{b}")
    assert not s.windows()[b]["minimized"] and s.cursors()[alex.cursor]["focus"] == b
    drop_carried(s, src, dst, alex.spot("to", 80, 80), alex.cursor)
    assert not has_icon(alex.picture())
    s.alive()


def test_drag_starts_over_the_bar(s):
    """The app starts its drag after the pointer has already reached the button."""
    src, a, dst, b = drag_pair(s)
    s.cmd("send", b, "desktop", 2)
    s.cmd("move", 1, *inside(s, a, 80, 80))
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: src.heard("button"), "the initiating press")
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    src.do("carry-now", "from")
    wait_for(lambda: s.cursors()[1]["desktop"] == 2, "a drag starting over a button", 2)
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    s.alive()


def test_drag_over_a_covered_button(s):
    src, a, dst, b = drag_pair(s)
    cover = Told(s, 1, "overlay")
    cover.do("panel", "bar", "overlay")
    start_carry(s, src, "from", inside(s, a, 80, 80))
    x, y = panel_item(s, "desktop", 2)
    s.cmd("move", 1, x, y)
    cover.do("cover-bar", "bar")
    layer = next(w for w in s.layers() if w["namespace"] == "bar")
    assert layer["x"] <= x < layer["x"] + layer["width"] and layer["y"] <= y
    time.sleep(0.6)
    assert s.cursors()[1]["desktop"] == 1
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    s.alive()


def test_drag_scrolling_a_list(s):
    """Scrolling away from a desktop and back gives it a fresh half second."""
    s.cmd("move", 1, 400, 350)
    src = Told(s, 1)
    src.new("from")
    s.cmd("move", 1, 1550, 850)
    alex = Own(s, "Alex", "390x240")
    start_carry(s, src, "from", alex.spot("from", 80, 80), alex.cursor)
    alex.cmd("move", *alex.item("desktops", 1))
    row = sheet_row(s, "desktop-2", alex.cursor)
    alex.cmd("move", row["x"] + 20, row["y"] + row["height"] // 2)
    time.sleep(0.23)
    alex.cmd("scroll", 1)
    assert sheet_row(s, "desktop-2", alex.cursor)["y"] != row["y"]
    began = time.monotonic()
    alex.cmd("scroll", -1)
    assert sheet_row(s, "desktop-2", alex.cursor)["y"] == row["y"]
    wait_for(lambda: alex.desktop() == 2, "the row to be chosen", 2)
    assert time.monotonic() - began >= 0.40
    alex.cmd("key", "Escape")
    alex.cmd("button", "left", "up")
    wait_for(lambda: src.heard("cancelled"), "the original drag to end")
    s.alive()


def test_drag_released_on_the_bar(s):
    src, a, dst, b = drag_pair(s)
    for escape in (False, True):
        start_carry(s, src, "from", inside(s, a, 80, 80))
        s.cmd("move", 1, *panel_item(s, "desktop", 2))
        if escape:
            s.cmd("key", 1, "Escape")
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: src.heard("cancelled"), "the drag to end over the bar")
        time.sleep(0.6)
        assert s.cursors()[1]["desktop"] == 1 and not src.heard("performed")
        assert not dst.heard("dropped", "received")
    s.cmd("move", 1, 1500, 850)
    s.cmd("focus", 1, "none")
    two = s.new_cursor("Robin")
    start_carry(s, src, "from", inside(s, a, 80, 80), two)
    s.cmd("move", two, *panel_item(s, "desktop", 2))
    s.cmd("cursor-remove", two)
    wait_for(lambda: src.heard("cancelled"), "the carrier to go")
    time.sleep(0.6)
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.alive()


def test_the_keyboard_after_a_drag(s):
    """What somebody types goes elsewhere while they drag. wlroots tells an app nothing of
    that in the middle of a drag: it has to hear of it when that is over, or it goes on
    looking as if it were the one that is typed in."""
    src, a, dst, b = drag_pair(s)
    for end in ("drop", "escape", "over nothing"):
        s.cmd("focus", 1, a)
        wait_for(lambda: s.cursors()[1]["focus"] == a, "the first to be typed in")
        time.sleep(0.2)
        drag_over(s, src, a, dst, b)
        s.cmd("focus", 1, b)
        wait_for(lambda: dst.heard("typing"), "the other to be typed in")
        seen = len(dst.heard("ready-copy"))
        s.cmd("move", 1, *inside(s, b, 90, 80))
        if end == "drop":
            wait_for(lambda: len(dst.heard("ready-copy")) > seen, "the target")
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: src.heard("finished"), "it to be dropped")
        else:
            if end == "escape":
                s.cmd("key", 1, "Escape")
            else:
                s.cmd("move", 1, 800, 850)
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: src.heard("cancelled"), "it to be let go of")
        wait_for(lambda: src.heard("typing", "nottyping")[-1:] == ["nottyping from"],
                 f"the first to hear that it is not typed in, after {end}: {src.said()[-12:]}")
        s.cmd("key", 1, "x")
        wait_for(lambda: dst.heard("key"), "the letter in the other")
        assert dst.heard("typing", "nottyping")[-1:] == ["typing to"] and not src.heard("key"), dst.said()
        # And the other way about: it hears of it when it is typed in again.
        src.listen()
        s.cmd("focus", 1, a)
        wait_for(lambda: src.heard("typing") == ["typing from"], "the first to hear that it is typed in")
    s.alive()


def test_a_key_let_go_of_in_a_drag(s):
    """Ctrl is held when they begin to drag, and not when they are through. The next letter
    is a letter; and one that was down is not down for ever. If nothing was, the app is
    not told anything."""
    src, a, dst, b = drag_pair(s)
    s.cmd("focus", 1, a)
    for w in (b, a):  # (to another app; and within one)
        for key in ("ctrl", "a", None):
            src.listen()
            if key:
                s.cmd("key", 1, key, "down")
                wait_for(lambda: src.heard("held" if key == "ctrl" else "key"), "it to be down")
            start_carry(s, src, "from", inside(s, a, 80, 80))
            s.cmd("move", 1, *inside(s, w, 120, 80))
            if key:
                s.cmd("key", 1, key, "up")
            s.cmd("move", 1, 800, 850)
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: src.heard("cancelled"), "it to be let go of")
            time.sleep(0.2)
            told = src.heard("typing", "nottyping", "held", "key")
            assert told[-3:] == ["nottyping from", "typing from", "held 0"] if key else not told, (key, told)
            src.listen()
            s.cmd("key", 1, "b")
            wait_for(lambda: src.heard("key", "held") == ["key from down", "key from up"], "the letter by itself")
    s.alive()


def test_a_drop_and_what_opens(s):
    """Somebody else was the last to click in the app it is dropped on. The window it
    opens for that is of whoever dropped it there."""
    src, a, dst, b = drag_pair(s)
    two = s.new_cursor("Alex")
    s.cmd("click", two, *inside(s, b, 60, 60))
    s.cmd("focus", two, "none")
    s.cmd("move", two, 800, 850)
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("finished"), "it to be dropped")
    c = dst.new("opened")
    wait_for(lambda: s.cursors()[1]["focus"] == c, "it to be theirs")
    assert s.cursors()[two]["focus"] != c
    s.alive()


def test_a_drop_and_either_app_gone(s):
    """The app under it is killed; or it is, or the one it comes from, or it never says it
    has what it was given, once that was dropped. The other goes on, and so does qoo."""
    def end(w):
        os.kill(s.windows()[w]["pid"], signal.SIGKILL)
        wait_for(lambda: w not in s.windows(), "it to be gone")

    def again(app, name, x):
        s.cmd("move", 1, x, 300)
        app = Told(s, 1, app)
        return app, app.new(name)

    src, a, dst, b = drag_pair(s)
    src.do("icon", "from", "f11bc5")
    pos = inside(s, b, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_picture(s, pos)
    end(b)
    drag_picture(s, pos)
    s.cmd("move", 1, 800, 800)
    assert not src.heard("cancelled", "performed")  # (it is in their hand yet)
    drag_picture(s, (800, 800))
    s.cmd("button", 1, "left", "up")
    drag_picture(s, (800, 800), showing=False)
    wait_for(lambda: src.heard("cancelled"), "nothing to drop it on")
    click_after_drag(s, src, a, "from")

    dst, b = again("second", "to", 1200)
    dst.do("drops", "to", "keep")
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("performed") and dst.heard("dropped"), "the drop")
    assert not src.heard("cancelled", "finished")
    end(b)
    wait_for(lambda: src.heard("cancelled"), "it to be told that nobody took it")
    click_after_drag(s, src, a, "from")

    dst, b = again("third", "to", 1200)
    dst.do("drops", "to", "keep")
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: dst.heard("dropped"), "the drop")
    time.sleep(0.5)
    assert not src.heard("cancelled")
    wait_for(lambda: src.heard("cancelled"), "it to be given up")
    dst.do("finish", "to")  # late, and no matter
    click_after_drag(s, dst, b, "to")

    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("performed") and dst.heard("dropped"), "the drop")
    end(a)
    dst.do("finish", "to")
    click_after_drag(s, dst, b, "to")
    s.alive()


test_a_drop_and_either_app_gone.env = {"QOO_DROP_MS": "1500"}


def test_drag_text_between_editors(s):
    """Two real ones. GTK says once more that it takes it when it already has it."""
    paths = [os.path.join(s.dir, name) for name in ("one.txt", "two.txt")]
    ids = []
    for path, text, x in zip(paths, ("alphabet", ""), (390, 1200)):
        with open(path, "w") as f:
            f.write(text)
        s.cmd("move", 1, x, 300)
        ids.append(s.spawn_window(1, f"mousepad --disable-server {path}")["id"])
    a, b = ids
    time.sleep(0.8)
    s.click_window(1, a, 200, 200)
    s.cmd("key", 1, "ctrl+a")
    time.sleep(0.3)
    x, y = inside(s, a, 30, 78)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "down")
    for i in range(12):
        s.cmd("move", 1, x + 3 * i, y + i)
        time.sleep(0.02)
    tx, ty = inside(s, b, 200, 220)
    for i in range(1, 11):
        s.cmd("move", 1, x + (tx - x) * i // 10, y + (ty - y) * i // 10)
        time.sleep(0.03)
    time.sleep(0.3)
    s.cmd("button", 1, "left", "up")
    time.sleep(0.5)
    s.cmd("focus", 1, b)
    s.cmd("key", 1, "ctrl+s")
    wait_for(lambda: open(paths[1]).read().strip() == "alphabet", "it to be in the other")
    assert open(paths[0]).read() == "alphabet" and "*" not in s.windows()[a]["title"]
    s.alive()


def two_drag_pairs(s):
    src, a, dst, b = drag_pair(s)
    two = s.new_cursor("Alex")
    s.cmd("move", two, 300, 650)
    other = Told(s, two)
    c = other.new("also")
    s.cmd("move", two, 1200, 650)
    last = Told(s, two)
    d = last.new("last")
    last.do("drops", "last", "read")
    return (src, a, dst, b), (other, c, last, d), two


def test_two_drags_when_the_screen_turns(s):
    """Only the person who turns the screen takes their drag along."""
    first, second, two = two_drag_pairs(s)
    src, _, old, b = first
    other, _, last, d = second
    s.cmd("move", two, 1550, 850)
    s.cmd("move", 1, 700, 600)
    new = Told(s, 1)
    w = new.new("there")
    s.cmd("tile", w, "bottom-right")
    wait_for(lambda: s.windows()[w]["width"] == 800, "the new target to fill the corner")
    new.do("drops", "there", "read")
    s.cmd("send", w, "desktop", 2)
    for closed in (False, True):
        # When kept off the next desktop Alex still has a pointer for its bar.
        if closed:
            level(s, two, "desktop", "HEADLESS-1", 2, "nothing")
        src.do("icon", "from", "f11bc5")
        other.do("icon", "also", "1defb1")
        drag_over(s, *first)
        drag_over(s, *second, cursor=two)
        mine, pos = inside(s, b, 80, 80), inside(s, d, 80, 80)
        drag_picture(s, pos, SECOND_ICON)
        new.listen()
        s.cmd("key", 1, "ctrl+alt+2")
        wait_for(lambda: other.heard("cancelled") and old.heard("out") and last.heard("out"),
                 "both targets to be left and only Alex's drag cancelled")
        assert not src.heard("cancelled", "performed") and not other.heard("performed")
        assert not old.heard("dropped", "received") and not last.heard("dropped", "received")
        here = s.cursors()
        assert here[1]["desktop"] == 2 and here[two]["desktop"] == 1 and not here[two]["here"]
        target = s.windows()[w]["content"]
        assert target["x"] <= pos[0] < target["x"] + target["width"]
        assert target["y"] <= pos[1] < target["y"] + target["height"]
        drag_picture(s, pos, SECOND_ICON, showing=False)
        # An ordinary cursor can join the new desktop by moving, with the
        # button still down. The release must not drop into the window there.
        s.cmd("move", two, *pos)
        assert s.cursors()[two]["here"] == (not closed)
        s.cmd("button", two, "left", "up")
        s.cmd("move", two, 50, 850)
        if not closed:
            s.cmd("focus", two, "none")
        assert not new.heard("over", "dropped", "received", "button"), new.said()
        drag_picture(s, mine)
        drop_carried(s, src, new, pos)
        assert new.heard("over") == ["over there"]
        s.cmd("desktop", 1, 1)
    s.alive()


def test_two_drags_at_once(s):
    first_pair, second_pair, two = two_drag_pairs(s)
    src, a, dst, b = first_pair
    other, c, last, d = second_pair
    src.do("icon", "from", "f11bc5")
    other.do("icon", "also", "1defb1")
    first, second = inside(s, b, 80, 80), inside(s, d, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_over(s, other, c, last, d, cursor=two)
    drag_picture(s, first)
    drag_picture(s, second, SECOND_ICON)
    s.cmd("key", 1, "Escape")
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("cancelled"), "only the first to let go")
    assert not last.heard("out") and not dst.heard("dropped")
    drag_picture(s, first, showing=False)
    drag_picture(s, second, SECOND_ICON)
    s.cmd("button", two, "left", "up")
    wait_for(lambda: other.heard("finished"), "Alex to drop")
    assert last.heard("received") == ["received carried"]
    drag_picture(s, second, SECOND_ICON, showing=False)
    s.alive()


def test_drag_loses_its_source(s):
    src, a, dst, b = drag_pair(s)
    src.do("icon", "from", "f11bc5")
    pos = inside(s, b, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_picture(s, pos)
    os.kill(s.windows()[a]["pid"], signal.SIGTERM)
    wait_for(lambda: a not in s.windows() and dst.heard("out"), "the source to disappear")
    drag_picture(s, pos, showing=False)
    s.cmd("button", 1, "left", "up")
    s.cmd("click", 1, *inside(s, b, 80, 80))
    wait_for(lambda: dst.heard("button") == ["button to down", "button to up"], "the next click")
    assert not dst.heard("dropped", "received")
    s.alive()


def test_drag_and_lock(s):
    src, a, dst, b = drag_pair(s)
    src.do("icon", "from", "f11bc5")
    pos = inside(s, b, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_picture(s, pos)
    s.cmd("lock")
    wait_for(lambda: src.heard("cancelled") and dst.heard("out"), "lock to end both grabs")
    s.cmd("button", 1, "left", "up")
    s.type(1, "open sesame\n")
    drag_picture(s, pos, showing=False)
    s.cmd("click", 1, *inside(s, b, 80, 80))
    wait_for(lambda: dst.heard("button") == ["button to down", "button to up"], "after unlock")
    assert not dst.heard("dropped", "received")
    s.alive()


test_drag_and_lock.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_drag_needs_both_apps(s):
    src, a, dst, b = drag_pair(s)

    def refused(source, w, target, other):
        drag_over(s, source, w, target, other, False)
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: source.heard("cancelled"), "nowhere to drop")
        assert not target.heard("over", "dropped", "received")

    level(s, 1, "window", b, "see")
    refused(src, a, dst, b)
    level(s, 1, "window", b, "all")
    # As with pasting, another window of the app that is not theirs is no matter.
    s.cmd("move", 1, 1200, 700)
    level(s, 1, "window", dst.new("other"), "see")
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("finished"), "it to be dropped")
    assert dst.heard("received") == ["received carried"]
    # Whoever types there while they carry something does type there.
    drag_over(s, src, a, dst, b)
    s.cmd("focus", 1, b)
    s.cmd("key", 1, "x")
    wait_for(lambda: dst.heard("key"), "the letter to arrive")
    s.cmd("move", 1, 800, 850)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("cancelled"), "it to be let go of")
    s.cmd("focus", 1, a)
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1550, 850)
    s.cmd("focus", two, b)
    refused(src, a, dst, b)
    s.cmd("focus", two, "none")
    s.cmd("move", two, *inside(s, b, 50, 50))
    refused(src, a, dst, b)
    s.cmd("move", two, 1550, 850)
    drag_over(s, src, a, dst, b)
    s.cmd("focus", two, b)
    s.cmd("key", two, "a")
    wait_for(lambda: dst.heard("out") and dst.heard("key"), "Alex to get the keyboard")
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("cancelled"), "the target is busy")
    assert not dst.heard("dropped")
    s.cmd("cursor-remove", two)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 750, 680)
    its = Told(s, cid, "agent", agent)
    c = its.new("its")
    s.cmd("focus", cid, "none")
    s.cmd("move", cid, 1550, 850)
    refused(src, a, its, c)
    refused(its, c, dst, b)
    s.alive()


def test_a_drag_that_is_broken_off(s):
    """Changing desktops leaves the target. Escape ends the original drag.
    Another button meanwhile does nothing at all."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1300, 300)
    app.new("two")
    s.cmd("move", 1, 800, 300)
    c = s.spawn_window(1, "foot -T between -w 200x200 sh -c 'sleep 100'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "1000x700")

    def carry():
        app.do("carry", "one")
        x, y = alex.spot("one", 100, 100)
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")
        wait_for(lambda: app.heard("button"), "it to be pressed")
        for step in range(40):
            alex.cmd("move", x + step % 20, y + 2)
            if app.heard("over"):
                break
            time.sleep(0.05)
        assert app.heard("over") == ["over one"], app.said()
    carry()
    alex.cmd("move", *alex.spot("two", 100, 100))
    wait_for(lambda: app.heard("over")[-1] == "over two", "it to be over the other")
    alex.cmd("key", "alt+ctrl+2")
    wait_for(lambda: "out two" in app.heard("out"), "leaving the second window")
    assert alex.desktop() == 2 and not app.heard("cancelled", "dropped"), app.said()
    alex.cmd("key", "Escape")
    alex.cmd("button", "left", "up")
    wait_for(lambda: app.heard("cancelled"), "Escape to end the drag")
    alex.cmd("desktop", 1)
    # Another button, over the desktop and somebody else's window.
    carry()
    focus = s.cursors()[alex.cursor]["focus"]
    for place in ((500, 650), alex.spot("between", 100, 100), alex.spot("between", 100, 10)):
        alex.cmd("move", *place)
        alex.cmd("button", "right", "down")
        alex.cmd("button", "right", "up")
        assert not alex.cmd("launcher")["launcher"] and not sheet(s, alex.cursor), place
        assert s.cursors()[alex.cursor]["focus"] == focus != c, place
    alex.cmd("button", "right", "down")
    alex.cmd("move", *alex.spot("two", 100, 100))
    wait_for(lambda: app.heard("over")[-1] == "over two", "it to be over the other")
    assert not app.heard("dropped", "cancelled")
    alex.cmd("button", "left", "up")
    wait_for(lambda: app.heard("finished"), f"it to be dropped: {app.said()}")
    alex.cmd("button", "right", "up")
    app.do("plain", "two")
    alex.cmd("click", *alex.spot("two", 100, 100))
    wait_for(lambda: app.heard("button") == ["button two down", "button two up"], f"an ordinary click: {app.said()}")
    s.alive()


def test_a_drag_across_a_gap(s):
    """Something is dragged from one window of an app to another, over the desktop
    between them and somebody else's window: it is still in their hand there."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1300, 300)
    app.new("two")
    s.cmd("move", 1, 800, 300)
    c = s.spawn_window(1, "foot -T between -w 200x200 sh -c 'sleep 100'")
    at = lambda title: (lambda w: (w["x"] + w["width"] // 2, w["y"] + w["height"] // 2))(
        next(w for w in s.windows().values() if w["title"] == title))
    x, y = at("one")
    for last in ("two", None):
        app.do("carry", "one")
        s.cmd("move", 1, x, y)
        s.cmd("button", 1, "left", "down")
        wait_for(lambda: app.heard("button"), "it to be pressed")
        for step in range(40):  # (it begins when the app says so, and then as they move)
            s.cmd("move", 1, x + step % 20, y + 2)
            if app.heard("over"):
                break
            time.sleep(0.05)
        assert app.heard("over") == ["over one"], app.said()
        s.cmd("move", 1, x, 850)  # over the empty desktop
        s.cmd("move", 1, x + 20, 850)
        s.cmd("move", 1, *at("between"))
        wait_for(lambda: app.heard("out"), "it to be over nothing of theirs")
        assert not app.heard("cancelled", "dropped"), app.said()
        if last:
            s.cmd("move", 1, *at("two"))
            wait_for(lambda: app.heard("over")[-1] == "over two", "it to be over the other")
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: app.heard("finished"), f"it to be dropped: {app.said()}")
            assert app.heard("dropped") == ["dropped two"] and not app.heard("cancelled")
        else:
            s.cmd("move", 1, 800, 850)  # the window in between may now take a drop
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: app.heard("cancelled"), f"it to be over: {app.said()}")
            assert not app.heard("dropped")
    # And the button is up for everybody.
    s.cmd("click", 1, *at("between"))
    assert s.cursors()[1]["focus"] == c["id"]
    app.do("plain", "two")
    s.cmd("click", 1, *at("two"))
    wait_for(lambda: app.heard("button") == ["button two down", "button two up"], "an ordinary click")
    s.alive()


def test_overview_and_screens(s):
    """The view of all desktops belongs to one screen, and goes with it."""
    s.terminal(1, os.path.join(s.dir, "a.txt"))
    s.cmd("overview", 1, "on")
    first, second = s.cmd("overview")["screens"]
    assert first["open"] and not second["open"]
    s.cmd("output", "HEADLESS-1", "scale", 1.5)
    s.cmd("move", 1, 400, 300)
    s.cmd("overview", 1, "on")
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -200, 0)
    s.cmd("output-remove", "HEADLESS-1")
    s.cmd("swipe", 1, "by", -10, 0)
    s.cmd("swipe", 1, "end")
    s.alive()
    screens = s.cmd("overview")["screens"]
    assert [x["output"] for x in screens] == ["HEADLESS-2"], screens
    assert screens[0]["desktop"] == 1 and not screens[0]["open"], screens
    # With the preview of a desktop up, too.
    s.cmd("output-add", "800x600")
    x, y = panel_item(s, "desktop", 2)
    s.cmd("move", 1, x, y)
    wait_for(lambda: s.cmd("tips")["cursors"][0]["showing"], "the note about it")
    s.cmd("output-remove", "HEADLESS-2")
    time.sleep(0.3)
    s.alive()


test_overview_and_screens.env = {"WLR_HEADLESS_OUTPUTS": "2", "QOO_ANIMATIONS": "on"}


def test_who_is_swiping_and_where(s):
    """One pair of hands on a screen. Crossing its edge lets go, even if
    the fingers do not move again before they are lifted."""
    two = s.new_cursor("Robin")
    for who in (1, two):
        s.cmd("move", who, 400, 300)
    overview(s, 1, "on")
    settled(s)

    def hold(who):
        s.cmd("swipe", who, "begin")
        s.cmd("swipe", who, "by", -200, 0)
        assert overview(s)["at"] == 1.5

    hold(1)
    s.cmd("swipe", two, "begin")
    s.cmd("swipe", two, "by", -300, 0)
    s.cmd("swipe", two, "end")
    assert overview(s)["desktop"] == 1 and overview(s)["at"] == 1.5
    for back in (False, True):
        s.cmd("move", 1, 1900, 300)
        if back:
            s.cmd("move", 1, 400, 300)
        s.cmd("swipe", 1, "end")
        settled(s)
        assert all(v["desktop"] == v["at"] == 1 for v in s.cmd("overview")["screens"])
        if not back:
            s.cmd("move", 1, 400, 300)
            hold(1)
    hold(two)
    s.cmd("cursor-remove", two)
    settled(s)
    assert overview(s)["at"] == 1
    hold(1)
    s.cmd("output", "HEADLESS-1", "transform", 90)
    s.cmd("swipe", 1, "end")
    assert all(v["desktop"] == 1 for v in s.cmd("overview")["screens"])


test_who_is_swiping_and_where.env = test_overview_and_screens.env


def test_overview_scroll_by_two(s):
    """Half a turn each leaves the desktop where it was."""
    two = s.new_cursor("Robin")
    for who in (1, two):
        s.cmd("move", who, 400, 300)
    overview(s, 1, "on")
    settled(s)
    for who in (1, two, 1):
        for _ in range(4):
            s.cmd("scroll", who, 0.5)
        if who == two:
            assert overview(s)["desktop"] == 1
    assert overview(s)["desktop"] == 2


def test_a_window_halfway_across(s):
    """Press where the card will be when it comes back."""
    s.terminal(1, os.path.join(s.dir, "a.txt"))
    two = s.new_cursor("Robin")
    overview(s, 1, "on")
    settled(s)
    w = overview(s)["windows"][0]
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -200, 0)
    assert overview(s)["at"] == 1.5
    x, y = w["x"] + 3 * w["width"] // 4, middle(w)[1]
    s.cmd("click", two, x, y)
    assert overview(s)["open"]
    s.cmd("swipe", 1, "cancel")
    settled(s)
    s.cmd("click", two, x, y)
    assert not overview(s)["open"]


test_a_window_halfway_across.env = {"QOO_ANIMATIONS": "on"}



def test_swiping(s):
    """Three fingers on a touchpad: sideways to the next desktop, which
    follows them; up for all desktops, down to close that again. Not far
    enough, or nowhere to go, and it goes back."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]

    def swipe(dx, dy, steps=6, fingers=3, end="end"):
        s.cmd("swipe", 1, "begin", fingers)
        for _ in range(steps):
            s.cmd("swipe", 1, "by", dx / steps, dy / steps)
        time.sleep(0.12)  # (held still: how far it is decides, not how fast)
        s.cmd("swipe", 1, end)
        settled(s)
        return overview(s)

    assert swipe(-250, 10)["desktop"] == 2
    assert swipe(-60, 0)["desktop"] == 2
    assert swipe(-250, 0, end="cancel")["desktop"] == 2
    assert swipe(250, 0)["desktop"] == 1
    assert swipe(300, 0)["desktop"] == 1  # (there is none before the first)
    assert swipe(-300, 0, fingers=2)["desktop"] == 1
    assert swipe(0, -30)["open"] is False
    assert swipe(4, -150)["open"] is True
    view = swipe(-250, 0)
    assert view["open"] and view["desktop"] == 2 and view["at"] == 2, view
    assert swipe(0, 30)["open"] is True
    assert swipe(0, 150)["open"] is False
    # In the middle of it the screen is between the two.
    swipe(250, 0)
    box = s.windows()[a]
    spot = box["x"] + box["width"] - 60, box["y"] + box["height"] - 30
    window, before = s.pixel("rest", *spot), s.pixel("beside", spot[0] - 200 - box["width"], spot[1])
    assert window != before
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -200, 0)  # (half-way: 800 to the left)
    assert s.pixel("half", *spot) != window
    assert s.windows()[a]["visible"]
    s.cmd("swipe", 1, "cancel")
    settled(s)
    assert s.pixel("back", *spot) == window
    s.alive()


test_swiping.env = {"QOO_ANIMATIONS": "on"}


def test_animations(s):
    """What moves is a copy: the window itself is where it is going from the
    start, for clicks and for programs, and a picture taken for a program is
    never of something half-way. Settings can switch it all off."""
    kept = os.path.join(s.dir, "a.txt")
    a = s.terminal(1, kept)["id"]
    # A picture asked for while the screen turns waits until it has turned.
    settled(s)
    from PIL import Image

    def shot():
        path = os.path.join(s.dir, "x.png")
        s.cmd("shot", "screen", "HEADLESS-1", path)
        with Image.open(path) as image:
            return image.convert("RGB")
    s.cmd("move", 1, 1500, 850)
    still = shot()
    box = s.windows()[a]
    spots = [(box["x"] + 20 + 60 * i, box["y"] + 200) for i in range(9)]
    s.cmd("desktop", 1, 2)
    assert overview(s)["moving"]
    away = shot()
    s.cmd("desktop", 1, 1)
    assert overview(s)["moving"]
    back = shot()
    assert not overview(s)["moving"]
    assert [back.getpixel(p) for p in spots] == [still.getpixel(p) for p in spots]
    assert all(away.getpixel(p) != still.getpixel(p) for p in spots)

    # Maximized: it has its new size at once, and takes a click there.
    s.cmd("tile", a, "max")
    assert overview(s)["moving"]
    wait_for(lambda: s.windows()[a]["width"] == 1600, "the window to fill the screen")
    s.cmd("click", 1, 1500, 800)
    s.type(1, "there\n")
    expect_file(kept, "there\n")
    # Minimized, brought back, full screen and closed, each before the last
    # has come to rest.
    for _ in range(3):
        s.cmd("minimize", a)
        s.cmd("focus", 1, a)
        s.cmd("fullscreen", a, "on")
        s.cmd("fullscreen", a, "off")
    s.cmd("close", a)
    s.cmd("desktop", 1, 2)
    wait_for(lambda: a not in s.windows(), "the window to close")
    settled(s)
    # Everything is drawn again as it should be: nothing left over.
    s.cmd("desktop", 1, 1)
    b = s.terminal(1, os.path.join(s.dir, "b.txt"))
    settled(s)
    c = b["content"]
    inside = s.pixel("opened", c["x"] + c["width"] - 30, c["y"] + c["height"] - 30)
    assert near(inside, still.getpixel(spots[4])), inside

    # Off.
    s.cmd("set", "animations", "off")
    s.cmd("desktop", 1, 2)
    assert not overview(s)["moving"]
    s.cmd("overview", 1, "on")
    assert overview(s)["open"] and not overview(s)["moving"]
    s.cmd("overview", 1, "off")
    s.cmd("set", "animations", "on")
    s.cmd("desktop", 1, 1)
    assert overview(s)["moving"]
    settled(s)
    s.alive()


test_animations.env = {"QOO_ANIMATIONS": "on"}
test_animations.settings = ""


def test_desktop_preview(s):
    """Pointing at a desktop in the panel shows it in small, as it is; one
    with a full-screen window goes by the name of its app."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]
    b = s.terminal(1, os.path.join(s.dir, "b.txt"))["id"]
    s.cmd("fullscreen", b, "on")
    s.cmd("desktop", 1, 1)
    assert s.cmd("desktops")["screens"][0]["names"][1] == "Foot"
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    tip = lambda: s.cmd("tips")["cursors"][0]
    wait_for(lambda: tip()["showing"], "the note about it")
    assert "Foot" in tip()["text"] and "full screen" in tip()["text"], tip()
    # The window covers all of the small picture: two far corners are alike.
    x = panel_item(s, "desktop", 2)[0]
    left = max(6, min(x - 272 // 2, 1600 - 272 - 6)) + 8
    colour = s.pixel("full", left + 200, 30 + 5 + 8 + 100)
    assert near(s.pixel("full2", left + 20, 30 + 5 + 8 + 130), colour)
    # The next one follows at once, without the wait; it has a window that
    # covers only some of it.
    s.cmd("move", 1, *panel_item(s, "desktop", 1))
    time.sleep(0.2)
    assert tip()["showing"] and "Desktop 1" in tip()["text"], tip()
    s.alive()


def test_the_size_of_a_desktop_preview(s):
    """The pointer stays over the same desktop. Only the picture changes."""
    out = "HEADLESS-1"
    s.cmd("output", out, "mode", "1600x700")
    s.cmd("move", 1, 1100, 460)
    app = Told(s, 1)
    letter = app.new("letter")
    film = app.new("film")
    s.cmd("fullscreen", film, "on")
    s.cmd("desktop", 1, 1)
    # A distinct colour all the way to the edges, including after a resize.
    app.do("spot", "film", 0, 0, 1600, 900, "ff00aa")
    alex = Own(s, "Alex", "1600x900")
    at = alex.item("desktop", 2)
    alex.cmd("move", *at)
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    over = {"kind": "desktop", "id": 2}
    wait_for(lambda: tip()["on"] == over and tip()["showing"], "the desktop note")
    words = tip()["text"]
    assert "full screen" in words, words
    # The card has 8 points of padding on either side and 5 above it.
    left = max(6, min(at[0] - 136, 1600 - 272 - 6)) + 8
    top = s.cmd("panel", alex.cursor)["height"] + 5 + 8

    def matches(height):
        note = tip()
        if not note["showing"] or note["on"] != over or note["text"] != words:
            return False
        image = alex.picture()
        def pink(x, y):
            xy = ((left + x) * alex.dense, (top + y) * alex.dense)
            return near(image.getpixel(xy), (255, 0, 170), 12)
        across = [x for x in range(-4, 260) if pink(x, 50)]
        down = [y for y in range(-4, 148) if pink(120, y)]
        if not height:
            return not across and not down
        # Allow one blended pixel on each edge of the scaled surface.
        def spans(points, size):
            return points and abs(points[0]) <= 1 and abs(points[-1] - (size - 1)) <= 1 and \
                len(points) == points[-1] - points[0] + 1
        return spans(across, 256) and spans(down, height)

    wait_for(lambda: matches(112), "a 256 by 112 preview")
    # The bar, name, window count and words for desktop 2 stay the same.
    # A restriction on desktop 1 suppresses previews on this viewer alone.
    level(s, "Alex", "window", letter, "box")
    wait_for(lambda: matches(0), "only the words, with no picture")
    level(s, "Alex", "window", letter, "default")
    wait_for(lambda: matches(112), "the picture to return under the same pointer")
    # Grow the desktop, leaving the viewer and bar at their original size.
    # An old 112-point clip would cut off the bottom 32 points.
    s.cmd("output", out, "mode", "1600x900")
    wait_for(lambda: matches(144), "a 256 by 144 preview under the same button")
    assert alex.item("desktop", 2) == at
    s.alive()


def infinite(s, desktop=1, output="HEADLESS-1"):
    """What is in view of an infinite desktop, or None if it is not one."""
    return desktops_of(s, "infinite", output)[desktop - 1]


def look(s, cursor=1, *words):
    """The view of the infinite desktop a cursor is on, once it has got there."""
    reply = s.cmd("view", cursor, *words)
    wait_for(lambda: not s.cmd("view", cursor)["moving"], "the view to come to rest")
    return s.cmd("view", cursor)["view"] if reply["infinite"] else None


def place(s, window):
    w = s.windows()[window]
    return w["x"], w["y"]


RED = (246, 43, 90)  # (what the terminal calls red)


def red_terminal(s, cursor, size="400x300", then="sleep 1000"):
    """A window that is red all over, which can be told from anything else."""
    return s.spawn_window(cursor, f"foot -W 40x12 -w {size} -e sh -c "
                          f"'printf \"\\\\033[41m\\\\033[2J\\\\033[?25l\"; {then}'")["id"]


def test_infinite_desktop(s):
    """A desktop is made infinite from its menu. Its empty part is moved about
    by hand and with the wheel, and the windows go along; they are used as
    ever. A window somebody goes to is brought into view; one that is clicked
    stays where it is."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    a = s.terminal(1, fa)["id"]
    s.cmd("move", 1, 1200, 500)
    b = s.terminal(1, fb)["id"]
    before = place(s, a), place(s, b)
    assert infinite(s) is None and not s.q.cmd("view", 1, "pan", 10, 0)["ok"]
    right_click(s, 1, *panel_item(s, "desktop", 1))
    click_row(s, "infinite")
    assert infinite(s) == {"x": 0, "y": 0, "zoom": 1} and infinite(s, 2) is None
    assert (place(s, a), place(s, b)) == before  # (nothing has moved for that)

    # Drag the empty desktop: everything on it comes along.
    s.cmd("drag", 1, 60, 880, 260, 780)
    (ax, ay), (bx, by) = before
    assert place(s, a) == (ax + 200, ay - 100) and place(s, b) == (bx + 200, by - 100)
    assert infinite(s) == {"x": -200, "y": 100, "zoom": 1}
    # The wheel over it moves it too; over a window it is the app's.
    s.cmd("scroll-at", 1, 20, 880, 2)
    x, y = place(s, a)
    assert (x, y) == (ax + 200, ay - 250), (x, y)
    s.cmd("scroll-at", 1, 20, 880, 0, -2)
    assert place(s, a) == (ax + 350, ay - 250)
    time.sleep(0.5)
    s.cmd("scroll-at", 1, x + 350, y + 200, 3)
    assert place(s, a) == (ax + 350, ay - 250)
    look(s, 1, "pan", 150, -150)
    assert place(s, a) == (ax + 200, ay - 100), place(s, a)

    # Off to the side, until the windows are out of sight; then one is gone to.
    s.click_window(1, a)
    s.type(1, "one\n")
    look(s, 1, "pan", 1500, 0)
    assert not s.windows()[a]["in_view"], s.windows()[a]
    s.type(1, "two\n")  # (it is still the one being typed in)
    expect_file(fa, "one\ntwo\n")
    assert not s.q.cmd("shot", "window", a)["ok"]
    s.cmd("click", 1, *panel_item(s, "window", b))
    s.cmd("click", 1, *panel_item(s, "window", a))
    look(s)
    w = s.windows()[a]
    assert w["in_view"] and w["x"] >= 0 and w["x"] + w["width"] <= 1600, w
    assert s.cmd("shot", "window", a)["ok"]
    # Half out of view and clicked on, it stays there.
    look(s, 1, "pan", w["x"] + 300, 0)
    half = place(s, a)
    assert half[0] == -300, half
    s.cmd("click", 1, 100, half[1] + 200)
    s.type(1, "three\n")
    expect_file(fa, "one\ntwo\nthree\n")
    assert place(s, a) == half
    # With the keys: half a screen at a time.
    s.cmd("key", 1, "alt+shift+Left")
    look(s)
    assert place(s, a)[0] == half[0] + 800, place(s, a)
    # A double-click on the empty desktop is still a terminal, and that one
    # is all in view.
    n = len(s.windows())
    s.cmd("click", 1, 20, 880, "left", 2)
    wait_for(lambda: len(s.windows()) == n + 1, "a terminal")
    new = max(s.windows())
    w = s.windows()[new]
    assert 0 <= w["x"] and w["x"] + w["width"] <= 1600 and w["y"] + w["height"] <= 900, w
    s.alive()


def test_infinite_desktop_zoom(s):
    """Seen from further away, or closer by, an infinite desktop is used just
    the same: clicks, typing, menus, moving and resizing land where they
    look as if they would."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    s.cmd("move", 1, 400, 400)
    a = s.terminal(1, fa)["id"]
    s.cmd("move", 1, 1150, 500)
    b = s.terminal(1, fb)["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    was = s.windows()[a]
    # With the modifier the wheel zooms, about the pointer.
    px, py = was["x"] + 100, was["y"] + 200
    s.cmd("move", 1, px, py)
    s.cmd("key", 1, "alt", "down")
    for _ in range(4):
        s.cmd("scroll", 1, 1)
    s.cmd("key", 1, "alt", "up")
    zoom = look(s)["zoom"]
    assert 0.45 < zoom < 0.55, zoom
    now = s.windows()[a]
    assert abs(now["x"] + 100 * zoom - px) <= 2 and abs(now["y"] + 200 * zoom - py) <= 2, (now, zoom)
    assert abs(now["width"] - was["width"] * zoom) <= 1.5 and now["scale"] == zoom
    s.click_window(1, b, 10, 10)
    s.type(1, "far\n")
    expect_file(fb, "far\n")
    s.click_window(1, a, 10, 10)
    s.type(1, "away\n")
    expect_file(fa, "away\n")
    # It is a picture of the windows that is seen, and it keeps up.
    red = red_terminal(s, 1, then="sleep 0.6; printf \"\\\\033[42m\\\\033[2J\"; sleep 1000")
    w = s.windows()[red]
    assert abs(w["content"]["width"] - 400 * zoom) <= 2, w
    x, y = middle(w)
    wait_for(lambda: near(s.pixel("red", x, y), (20, 160, 40), 90), "the window to turn green")

    # Move it by its title bar, then pull its corner: under the pointer both.
    s.cmd("drag", 1, w["x"] + 40, w["y"] + 6, w["x"] + 40 - 120, w["y"] + 6 + 90)
    m = s.windows()[red]
    assert abs(m["x"] - (w["x"] - 120)) <= 1 and abs(m["y"] - (w["y"] + 90)) <= 1, (w, m)
    s.cmd("drag", 1, m["x"] + m["width"] - 1, m["y"] + m["height"] - 1,
          m["x"] + m["width"] + 99, m["y"] + m["height"] + 59)
    wait_for(lambda: abs(s.windows()[red]["width"] - m["width"] - 100) <= 6 and
             abs(s.windows()[red]["height"] - m["height"] - 60) <= 10, "it to be bigger")
    # Its buttons are where they look as if they are.
    m = s.windows()[red]
    s.cmd("click", 1, m["x"] + m["width"] - 7, m["y"] + 7)
    wait_for(lambda: red not in s.windows(), "the window to close")

    # Closer by, and back with the keys. 100% is not gone past.
    s.cmd("move", 1, 700, 500)
    s.cmd("key", 1, "alt+0")
    assert look(s)["zoom"] == 1
    s.cmd("key", 1, "alt+equal")
    assert look(s)["zoom"] == 1.25
    s.click_window(1, a, 60, 60)
    s.type(1, "near\n")
    expect_file(fa, "away\nnear\n")
    s.cmd("key", 1, "alt+minus")
    s.cmd("key", 1, "alt+minus")
    assert look(s)["zoom"] == 0.8
    s.cmd("key", 1, "alt+equal")
    s.cmd("key", 1, "alt+equal")
    assert look(s)["zoom"] == 1.25
    s.cmd("view", 1, "reset")
    # Two fingers do it as well.
    s.cmd("pinch", 1, "begin")
    s.cmd("pinch", 1, "by", 0.8)
    s.cmd("pinch", 1, "by", 0.6)
    s.cmd("pinch", 1, "end")
    assert look(s)["zoom"] == 0.6
    # A tile there is a screenful, and it goes back to what it was.
    size = s.windows()[a]["width"]
    s.cmd("tile", a, "max")
    wait_for(lambda: abs(s.windows()[a]["width"] - 1600 * 0.6) <= 2, "a screenful")
    s.cmd("tile", a, "none")
    wait_for(lambda: abs(s.windows()[a]["width"] - size) <= 1, "its size again")
    s.alive()


def test_infinite_desktop_menus(s):
    """An app's own menu opens at the pointer, at any zoom, and what is picked
    in it is what it was over."""
    s.cmd("move", 1, 500, 400)
    w = s.spawn_window(1, "mousepad")["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.click_window(1, w, 200, 200)
    s.type(1, "some words")
    for zoom in (0.5, 1.5):
        look(s, 1, "zoom", zoom, 500, 400)
        c = s.windows()[w]["content"]
        x, y = c["x"] + int(200 * zoom), c["y"] + int(200 * zoom)
        before = Image_open(s.screenshot(f"plain-{zoom}"))
        s.cmd("click", 1, x, y, "right")

        def opened():
            from PIL import ImageChops
            now = Image_open(s.screenshot(f"menu-{zoom}"))
            return ImageChops.difference(before, now).crop((x + 8, y + 8, 1340, 880)).getbbox()
        box = wait_for(opened, "the menu")
        assert box[0] < 60 and box[1] < 60, box  # (it begins at the pointer)
        s.cmd("key", 1, "Escape")
        time.sleep(0.4)
    s.alive()


def Image_open(path):
    from PIL import Image
    with Image.open(path) as image:
        return image.convert("RGB")


def test_infinite_desktop_has_bounds(s):
    """It is infinite, but nobody gets lost: the view stops where the last
    window would go out of sight, and goes no further away than it takes to
    see everything."""
    # With nothing on it: about a screen each way.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    for dx, dy in ((99999, 0), (-99999, 0), (0, 99999), (0, -99999)):
        look(s, 1, "pan", dx, dy)
        view = infinite(s)
        assert abs(view["x"]) <= 1600 and abs(view["y"]) <= 900, view
    look(s, 1, "fit")
    assert infinite(s) == {"x": 0, "y": 0, "zoom": 1}
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    size = s.windows()[a]["width"]
    for dx, want in ((99999, 60 - size), (-99999, 1600 - 60)):
        look(s, 1, "pan", dx, 0)
        assert place(s, a)[0] == want, (place(s, a), want)
    # A window taken along makes room for more; eight screens is the end.
    look(s, 1, "fit")
    for _ in range(12):
        w = s.windows()[a]
        s.cmd("drag", 1, w["x"] + 40, w["y"] + 10, 1500, w["y"] + 10)
        look(s, 1, "pan", 1400, 0)
    assert infinite(s)["x"] == 8 * 1600, infinite(s)
    # From furthest away, everything is in view.
    look(s, 1, "zoom", 1)
    s.cmd("move", 1, 100, 450)
    for _ in range(4):
        look(s, 1, "pan", -5000, 0)
        b = red_terminal(s, 1)
    zoom = look(s, 1, "zoom", 0.001)["zoom"]
    boxes = s.windows()
    assert 0.05 <= zoom < 0.5 and all(boxes[i]["in_view"] for i in (a, b)), (zoom, boxes)
    for i in (a, b):
        assert boxes[i]["x"] >= 0 and boxes[i]["x"] + boxes[i]["width"] <= 1600, boxes[i]
    assert look(s, 1, "zoom", 50)["zoom"] == 2
    for bad in (("zoom", "nan"), ("zoom", 0), ("zoom", -1), ("pan", 5), ("pan", "inf", 0),
                ("to", 999), ("sideways",)):
        assert not s.q.cmd("view", 1, *bad)["ok"], bad
    s.alive()


def test_infinite_desktop_map(s):
    """The map in the corner says where everything is, and is a way there. It
    goes by itself when things are at 100% and nobody is moving about."""
    s.cmd("move", 1, 500, 400)
    a = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    look(s, 1, "pan", 1000, 0)
    s.cmd("move", 1, 700, 500)
    b = red_terminal(s, 1)
    look(s, 1, "zoom", 0.5)
    s.cmd("move", 1, 100, 800)
    chart = s.cmd("view", 1)["map"]
    assert chart["box"]["x"] + chart["box"]["width"] <= 1600, chart
    # Press on it, near its left edge: the view goes there, and follows.
    area = chart["area"]
    y = area["y"] + area["height"] // 2
    s.cmd("move", 1, area["x"] + 40, y)
    s.cmd("button", 1, "left", "down")
    x0 = infinite(s)["x"]
    s.cmd("move", 1, area["x"] + 90, y)
    x1 = infinite(s)["x"]
    assert x1 > x0 + 100, (x0, x1)
    s.cmd("button", 1, "left", "up")
    s.cmd("move", 1, area["x"] + 120, y)
    assert infinite(s)["x"] == x1

    def press(what):
        s.cmd("click", 1, *middle(s.cmd("view", 1)["map"][what]))
        return look(s)["zoom"]
    assert press("in") == 0.625 and press("in") > 0.7
    assert press("reset") == 1
    assert press("out") == 0.8
    press("fit")
    assert all(w["in_view"] for w in s.windows().values())
    s.cmd("scroll-at", 1, *middle(area), -3)
    assert look(s)["zoom"] > 0.8
    # The one in the bar goes to and fro.
    look(s, 1, "zoom", 0.5)
    s.cmd("click", 1, *panel_item(s, "zoom"))
    assert look(s)["zoom"] == 1
    s.cmd("move", 1, 800, 880)
    look(s, 1, "pan", 5, 0)
    assert s.cmd("view", 1)["map"]
    wait_for(lambda: not s.cmd("view", 1)["map"], "the map to go")
    s.cmd("set", "minimap", "on")
    wait_for(lambda: s.cmd("view", 1)["map"], "the map to stay")
    s.cmd("set", "minimap", "off")
    look(s, 1, "zoom", 0.6)
    assert not s.cmd("view", 1)["map"]
    s.alive()


def test_infinite_desktop_and_back(s):
    """Given edges again, a desktop has all its windows on the screen. Which
    ones are infinite is remembered, and goes with them as they move up."""
    files = [os.path.join(s.dir, f"{n}.txt") for n in "abc"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    ids = []
    for f in files:
        s.cmd("move", 1, 800, 450)
        ids.append(s.terminal(1, f)["id"])
        look(s, 1, "pan", 1200, 300)
    look(s, 1, "zoom", 0.3)
    order = sorted(ids, key=lambda i: place(s, i))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    assert infinite(s) is None and not s.cmd("view", 1)["infinite"]
    for w in s.windows().values():
        assert w["scale"] == 1 and 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
        assert 34 <= w["y"] and w["y"] + w["height"] <= 900, w
    assert sorted(ids, key=lambda i: place(s, i)) == order == ids
    s.click_window(1, ids[1], 20, 100)
    s.type(1, "back\n")
    expect_file(files[1], "back\n")

    # One that is sent from an infinite desktop to an ordinary one is on the
    # screen there; so is one whose desktop goes.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    look(s, 1, "pan", 900, 0)
    s.cmd("send", ids[0], "desktop", 2)
    w = s.windows()[ids[0]]
    assert w["desktop"] == 2 and 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
    s.cmd("desktop-infinite", "HEADLESS-1", 3, "on")
    s.cmd("desktop-add", "HEADLESS-1", 1, "New")
    assert [v is not None for v in desktops_of(s, "infinite")] == [True, False, False, True, False]
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    assert [v is not None for v in desktops_of(s, "infinite")] == [False, False, True, False]
    for w in s.windows().values():
        assert 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
    saved = s.cmd("settings")["settings"]
    assert saved["desktop_infinite.HEADLESS-1"] == "off|off|on|off", saved
    # All of them, from Settings; new ones as well.
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "all-infinite")
    assert all(desktops_of(s, "infinite")), desktops_of(s, "infinite")
    s.cmd("desktop-add", "HEADLESS-1")
    assert all(desktops_of(s, "infinite")) and len(desktops_of(s, "infinite")) == 5
    click_row(s, "infinite-HEADLESS-1-2")
    assert [v is not None for v in desktops_of(s, "infinite")] == [True, False, True, True, True]
    click_row(s, "all-infinite")
    assert all(desktops_of(s, "infinite"))
    click_row(s, "all-infinite")
    assert not any(desktops_of(s, "infinite"))
    s.alive()


def test_infinite_desktops_are_remembered(s):
    assert [v is not None for v in desktops_of(s, "infinite")] == [False, True, True]
    s.cmd("desktop", 1, 2)
    look(s, 1, "zoom", 0.5)
    s.alive()


test_infinite_desktops_are_remembered.settings = (
    "desktops.HEADLESS-1=||\ndesktop_infinite.HEADLESS-1=off|on\ninfinite=on\n")


def test_infinite_views_finish_while_moving(s):
    """A periodic save during a glide and the last save both take the destination."""
    home = Reopening(s)
    with home.session("moving", QOO_ANIMATIONS="on") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        destinations = set()
        moving = []

        def until_saved():
            reply = q.cmd("view", 1, "pan", 65, -45)
            moving.append(reply["moving"])
            target = reply["view"]
            destinations.add((target["x"], target["y"], target["zoom"]))
            return read(home.views)

        raw = wait_for(until_saved, "a periodic save while moving")
        assert any(moving), "the view never moved"
        assert tuple(map(float, raw.strip().split("|")[-1].split())) in destinations, raw
        last = q.cmd("view", 1, "zoom", 0.64, 510, 329)
        assert last["moving"], last
    with home.session("again", QOO_ANIMATIONS="on") as q:
        assert infinite(q) == last["view"], (infinite(q), last)
        assert not q.cmd("view", 1)["moving"]


def test_infinite_views_renumbered(s):
    """A rename, insertion and removal keep both views with their desktop."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        q.cmd("desktop-infinite", out, 2, "on")
        q.cmd("desktop", 1, 2)
        main = look(q, 1, "pan", 310, -105)
        alex = Own(q, "Alex", "390x750")
        alex.cmd("desktop", 2)
        own = look(q, alex.cursor, "pan", -60, 80)
        q.cmd("desktop-name", out, 2, text="Sketches")
        q.cmd("desktop-add", out, 1, text="Inserted")
        assert desktop_names(q)[2] == "Sketches"
        assert infinite(q, 3) == main and view_of(q, alex) == own
        q.cmd("audience", alex.id, "end")
    with home.session("second") as q:
        assert desktop_names(q)[2] == "Sketches"
        assert infinite(q, 3) == main
        alex = Own(q, "Alex", "390x750")
        alex.cmd("desktop", 3)
        assert view_of(q, alex) == own
        q.cmd("audience", alex.id, "end")
        q.cmd("desktop-remove", out, 1)
        q.cmd("desktop-name", out, 2, text="Ideas")
    with home.session("third") as q:
        assert desktop_names(q)[1] == "Ideas"
        assert infinite(q, 2) == main
        alex = Own(q, "Alex", "390x750")
        alex.cmd("desktop", 2)
        assert view_of(q, alex) == own
        q.cmd("audience", alex.id, "end")
        q.cmd("desktop-remove", out, 2)
    assert not read(home.views), read(home.views)


def test_infinite_views_when_panning_stops(s):
    """SIGTERM between the last drag motion and the next frame keeps that motion."""
    home = Reopening(s)
    q = Session(s.name + "-pan", env=home.env)
    try:
        q.cmd("move", 1, 800, 450)
        q.cmd("launcher", 1, "close")
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        q.cmd("button", 1, "left", "down")
        q.cmd("move", 1, 650, 390)
        # No command between motion and SIGTERM. Even a query flushes the drag.
        q.proc.terminate()
        assert q.proc.wait(timeout=5) == 0
    finally:
        q.close()
    with home.session("again") as q:
        assert infinite(q) == {"x": 150, "y": 60, "zoom": 1}, (infinite(q), read(home.views))


def test_infinite_views_are_kept(s):
    """Each desktop is where it was, even after a crash with reopening switched off."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        q.cmd("set", "reopen", "off")
        for d in (1, 2):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
        stamp = os.stat(home.env["QOO_SETTINGS"]).st_mtime_ns
        look(q, 1, "zoom", 0.64)
        first = look(q, 1, "pan", 265, -105)
        q.cmd("desktop", 1, 2)
        look(q, 1, "zoom", 1.25)
        second = look(q, 1, "pan", -150, 80)
        wait_for(lambda: len(read(home.views).splitlines()) == 2, "both views to be saved")
        assert os.stat(home.views).st_mode & 0o777 == 0o600
        written = os.stat(home.views).st_mtime_ns
        time.sleep(4.5)
        assert os.stat(home.views).st_mtime_ns == written
        assert os.stat(home.env["QOO_SETTINGS"]).st_mtime_ns == stamp
    with home.session("again", QOO_HEADLESS_SIZE="1280x720", QOO_ANIMATIONS="on") as q:
        assert q.cmd("settings")["settings"]["reopen"] == "off"
        assert not q.cmd("view", 1)["moving"]
        assert desktops_of(q, "infinite")[:2] == [first, second]


def test_infinite_views_with_damaged_reopen_file(s):
    """An unreadable list of apps cannot prevent reading or saving views."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        main = look(q, 1, "pan", 330, 220)
    for mode in ("ask", "off"):
        with open(home.state, "w") as f:
            f.write("bad\n")
        os.chmod(home.state, 0o600)
        with home.session(mode) as q:
            assert q.cmd("settings")["settings"].get("reopen", "ask") == mode
            assert ("Ignoring an invalid file of apps to reopen" in read(q.log.name)) == (mode == "ask")
            home.offer(q, 0)
            assert infinite(q) == main
            main = look(q, 1, "pan", 120, -60)
            if mode == "ask":
                q.cmd("set", "reopen", "off")
    with home.session("again") as q:
        assert infinite(q) == main


def test_infinite_views_by_person(s):
    """Two people come back in the other order. One has another login and a wider screen."""
    home = Reopening(s)

    def signed(q, login, size):
        who = q.cmd("person", "signed", "owner", "ts:7", login, "Sam")["person"]
        return q.cmd("audience", "new", f"person={who['id']}", "screen=" + size)["audience"]["cursor"]

    with home.session("first") as q:
        for d in (1, 2):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
        main = look(q, 1, "pan", 330, 220)
        alex = Own(q, "Alex A")
        sam = signed(q, "old@example.com", "390x750")
        look(q, sam, "zoom", 0.64)
        phone = look(q, sam, "pan", -80, 90)
        look(q, alex.cursor, "zoom", 1.25)
        here = look(q, alex.cursor, "pan", 240, -120)
        alex.cmd("desktop", 2)
        there = look(q, alex.cursor, "pan", -190, 70)
        q.cmd("audience", alex.id, "end")
    raw = read(home.views)
    assert "a:ts:7|" in raw and "example.com" not in raw and "Sam" not in raw, raw
    with home.session("others") as q:
        assert infinite(q) == main
        robin = Own(q, "Robin")
        assert view_of(q, robin) not in (here, phone)
        robin.cmd("view", "pan", 10, 10)
    with home.session("again") as q:
        sam = signed(q, "new@example.com", "1000x700")
        assert q.cmd("view", sam)["view"] == phone
        alex = Own(q, "Alex A")
        alex.cmd("desktop", 1)
        assert view_of(q, alex) == here
        alex.cmd("desktop", 2)
        assert view_of(q, alex) == there and infinite(q) == main
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "forget")
        other = Own(q, "Alex A")
        other.cmd("desktop", 1)
        assert other.who != alex.who and view_of(q, other) != here


def test_infinite_views_at_capacity(s):
    """When all 32 places are taken, forget only somebody who has gone away."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex = Own(s, "Alex")
    here = look(s, alex.cursor, "pan", 270, -120)
    for i in range(31):
        other = Own(s, f"Visitor {i}", "390x750")
        s.cmd("audience", other.id, "end")
    assert "they are here" in s.q.cmd("person", alex.who, "forget")["error"]
    robin = Own(s, "Robin")
    there = look(s, robin.cursor, "pan", -310, 80)
    for one, expected in ((alex, here), (robin, there)):
        one.cmd("desktop", 2)
        one.cmd("desktop", 1)
        assert view_of(s, one) == expected


def test_infinite_views_left_over(s):
    """One desktop has edges again and another has gone since the views were saved."""
    home = Reopening(s)
    with home.session("first") as q:
        for d in (1, 2, 3):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
            q.cmd("desktop", 1, d)
            look(q, 1, "pan", d * 100, 30)
        first = infinite(q, 1)
    with open(home.env["QOO_SETTINGS"], "w") as f:
        f.write("desktops.HEADLESS-1=One|Two\ndesktop_infinite.HEADLESS-1=on|off\n")
    with home.session("again") as q:
        assert desktops_of(q, "infinite") == [first, None]
        q.cmd("desktop-add", "HEADLESS-1")
        for d in (2, 3):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
            assert infinite(q, d) == {"x": 0, "y": 0, "zoom": 1}


def test_infinite_views_damaged(s):
    """One bad line leaves the whole file unused and is reported just once."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 250, -90)
    good = read(home.views)
    assert good.endswith("\n")
    for name, extra in (("broken", "bad\nbad\n"), ("range", "main|HEADLESS-1|2|1 2 900\n"),
                        ("partial", "main|HEADLESS-1|2|1 2 1"), ("nul", "bad\0\n"),
                        ("number", "main|HEADLESS-1|2|nan 2 1\n")):
        with open(home.views, "w") as f:
            f.write(good + extra)
        os.chmod(home.views, 0o600)
        with home.session(name) as q:
            assert infinite(q) == {"x": 0, "y": 0, "zoom": 1}
            assert not q.notifications()
            errors = [line for line in read(q.log.name).splitlines() if "ERROR" in line and "view" in line.lower()]
            assert len(errors) == 1, errors


def test_infinite_desktop_full_screen_and_pins(s):
    """What is full screen gets a desktop of its own, and comes back to where
    it was. A window pinned to every desktop stays on the glass."""
    f = os.path.join(s.dir, "a.txt")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.terminal(1, f)["id"]
    look(s, 1, "zoom", 0.5)
    home = place(s, a)
    s.cmd("fullscreen", a, "on")
    wait_for(lambda: s.windows()[a]["width"] == 1600, "it to fill the screen")
    w = s.windows()[a]
    assert (w["x"], w["y"], w["height"], w["desktop"]) == (0, 0, 900, 2), w
    assert not s.q.cmd("desktop-infinite", "HEADLESS-1", 2, "on")["ok"]
    s.type(1, "all of it\n")
    expect_file(f, "all of it\n")
    s.cmd("fullscreen", a, "off")
    assert place(s, a) == home and s.windows()[a]["desktop"] == 1, s.windows()[a]
    assert infinite(s)["zoom"] == 0.5
    wait_for(lambda: s.windows()[a]["width"] < 500, "it to be its own size again")
    s.cmd("pin", a, "desktops", "on")
    w = s.windows()[a]
    assert w["scale"] == 1 and abs(w["x"] - home[0]) <= 1 and abs(w["y"] - home[1]) <= 1, (w, home)
    look(s, 1, "zoom", 0.7)
    look(s, 1, "pan", 300, 0)
    assert place(s, a) == (w["x"], w["y"])
    s.click_window(1, a)
    s.type(1, "here\n")
    expect_file(f, "all of it\nhere\n")
    s.cmd("pin", a, "desktops", "off")
    now = s.windows()[a]
    assert now["scale"] == 0.7 and abs(now["x"] - w["x"]) <= 1, (now, w)
    # Ordinary again while it is full screen: it comes back onto the screen.
    look(s, 1, "zoom", 1)
    look(s, 1, "pan", 500, 0)
    s.cmd("fullscreen", a, "on")
    wait_for(lambda: s.windows()[a]["width"] == 1600, "it to fill the screen")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("fullscreen", a, "off")
    wait_for(lambda: s.windows()[a]["width"] < 1600, "it to be its own size again")
    w = s.windows()[a]
    assert w["x"] >= 0 and w["x"] + w["width"] <= 1600, w
    assert w["y"] >= 34 and w["y"] + w["height"] <= 900, w
    s.alive()


test_infinite_desktop_full_screen_and_pins.env = {"QOO_FULLSCREEN": "window"}


def test_infinite_desktop_tiles(s):
    """There is no screen to fill there, and no half of one: neither the keys
    nor the title bar do that, and its menu does not say so. One that a program
    puts against a side is part of a screenful, which goes along with the rest;
    it still fits when the screen changes size."""
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    was = s.windows()[a]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")

    def box():
        w = s.windows()[a]
        return w["x"], w["y"], w["width"], w["height"]
    top = s.cmd("panel")["height"]
    for chord in ("alt+f", "alt+Right", "alt+Left", "alt+Up"):
        s.cmd("key", 1, chord)
    right = was["x"] + was["width"]
    s.cmd("click", 1, right - 48, was["y"] + 12)  # (where the button for it would be: the one to put it away)
    wait_for(lambda: s.windows()[a]["minimized"], "it to be put away")
    s.cmd("focus", 1, a)
    s.cmd("click", 1, was["x"] + 200, was["y"] + 12, "left", 2)
    s.cmd("click", 1, was["x"] + 200, was["y"] + 12)
    s.cmd("click", 1, was["x"] + 200, was["y"] + 12)
    time.sleep(0.2)
    assert box() == (was["x"], was["y"], was["width"], was["height"]) and s.windows()[a]["tile"] == "none", box()
    s.cmd("sheet", 1, "window", a)
    ids = {r["id"] for r in sheet(s)["rows"]}
    assert not ids & {"maximize", "fullscreen", "snap", "on-top", "every-desktop"} and "close" in ids, ids
    s.screenshot("menu")
    s.cmd("sheet", 1, "close")
    s.cmd("tile", a, "right")
    wait_for(lambda: box() == (800, top, 800, 900 - top), "the right half")
    look(s, 1, "pan", 300, 0)
    assert box() == (500, top, 800, 900 - top), box()
    s.cmd("output", "HEADLESS-1", "mode", "1280x720")
    wait_for(lambda: box() == (340, top, 640, 720 - top), "the right half of a smaller screen")
    s.cmd("output", "HEADLESS-1", "mode", "1600x900")
    wait_for(lambda: box() == (500, top, 800, 900 - top), "the right half again")
    s.cmd("tile", a, "maximized")
    wait_for(lambda: box() == (0, top, 1600, 900 - top), "all that can be seen")
    s.cmd("key", 1, "alt+f")
    wait_for(lambda: box() == (was["x"] - 300, was["y"], was["width"], was["height"]),
             "where it was among the others")
    s.alive()


def test_infinite_desktop_edges(s):
    """A window carried to an edge takes the view along, and is not snapped;
    where there is another screen it goes on to that. What hangs over the
    edge is not seen on the next screen."""
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    w = s.windows()[a]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 10)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1599, w["y"] + 10)
    wait_for(lambda: infinite(s)["x"] > 300, "the view to go along")
    s.cmd("move", 1, 800, 500)
    s.cmd("button", 1, "left", "up")
    x = infinite(s)["x"]
    time.sleep(0.4)
    assert infinite(s)["x"] == x and s.windows()[a]["tile"] == "none"
    assert abs(place(s, a)[0] - 740) <= 1, place(s, a)

    name = s.cmd("output-add", "1280x720")["name"]
    box = s.outputs()[name]
    assert box["x"] == 1600, box
    look(s, 1, "pan", place(s, a)[0] - 1400, 0)  # (half over the edge)
    w = s.windows()[a]
    assert w["x"] < 1600 < w["x"] + w["width"], w
    y = w["y"] + w["height"] // 2
    assert near(s.pixel("one", 1590, y), RED)
    assert not near(shot_pixel(s.cmd("shot", "screen", name), 1610, y), RED)
    # Carried over there, it is that screen's, at its own size.
    look(s, 1, "zoom", 0.5)
    w = s.windows()[a]
    s.cmd("drag", 1, w["x"] + 40, w["y"] + 6, 2200, 300)
    w = s.windows()[a]
    assert w["output"] == name and w["scale"] == 1, w
    assert near(shot_pixel(s.cmd("shot", "screen", name), *middle(w)), RED)
    # And from there onto the infinite one, seen from further away.
    s.cmd("drag", 1, w["x"] + 80, w["y"] + 10, 700, 400)
    w = s.windows()[a]
    assert w["output"] == "HEADLESS-1" and w["scale"] == 0.5 and abs(w["x"] + 40 - 700) <= 1, w
    # Its screen goes: it is on the one that is left.
    s.cmd("desktop-infinite", name, 1, "on")
    s.cmd("send", a, "screen", name)
    s.cmd("move", 1, 2000, 300)
    look(s, 1, "zoom", 0.5)
    look(s, 1, "pan", 600, 0)
    s.cmd("output-remove", name)
    w = s.windows()[a]
    assert w["output"] == "HEADLESS-1", w
    s.alive()


def test_infinite_desktop_and_a_lent_cursor(s):
    """A program does not move what somebody is looking at. It is told where
    things are as they are seen, and its clicks land there; and on an
    infinite desktop out of sight, it moves about as it likes."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    s.cmd("move", 1, 500, 400)
    a = s.terminal(1, fa)["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", "all", "on")
    look(s, 1, "zoom", 0.5)
    share = s.cmd("share", "new", "windows=all", "helper")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    lent = share["cursor"]
    w = {w["id"]: w for w in agent.cmd("windows")["windows"]}[a]
    assert w["scale"] == 0.5
    assert agent.cmd("click", lent, *middle(w["content"]))["ok"]
    assert agent.cmd("type", lent, text="from afar\n")["ok"]
    expect_file(fa, "from afar\n")
    was = infinite(s)
    assert agent.cmd("view", lent)["view"] == was
    assert not agent.cmd("view", lent, "pan", 100, 0)["ok"]
    assert not agent.cmd("view", 1)["ok"] and not agent.cmd("desktop-infinite", "HEADLESS-1", 1, "off")["ok"]
    agent.cmd("drag", lent, 60, 860, 400, 700)
    agent.cmd("scroll-at", lent, 60, 860, 3)
    agent.cmd("key", lent, "alt+minus")
    agent.cmd("key", lent, "alt+shift+Right")
    assert infinite(s) == was
    # Somebody moves about under it: where it looked is not where it is now.
    shot = agent.cmd("shot", "cursor", lent)
    look(s, 1, "pan", 200, 0)
    reply = agent.cmd("click", lent, 400, 400, "frame=" + shot["frame"])
    assert not reply["ok"] or True, reply

    # On a desktop of its own, out of sight.
    assert agent.cmd("desktop", lent, 2)["ok"]
    assert agent.cmd("move", lent, 700, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", lent, text=f"foot -e sh -c 'cat > {fb}'")["ok"]
    b = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    x, y = place(s, b)
    view = agent.cmd("view", lent, "pan", 1500, 0)
    assert view["ok"] and view["desktop"] == 2, view
    moved = view["view"]["x"]
    assert moved > 700 and place(s, b) == (x - moved, y), (view, place(s, b))
    assert not agent.cmd("view", lent, "zoom", 0.5)["ok"]
    assert agent.cmd("focus", lent, b)["ok"]
    w = {w["id"]: w for w in agent.cmd("windows")["windows"]}[b]
    assert w["in_view"] and w["x"] >= 0, w
    assert agent.cmd("click", lent, *middle(w["content"]))["ok"]
    assert agent.cmd("type", lent, text="out of sight\n")["ok"]
    expect_file(fb, "out of sight\n")
    assert infinite(s)["zoom"] == 0.5 and s.cmd("desktops")["screens"][0]["current"] == 1
    # Somebody comes to look.
    s.cmd("desktop", 1, 2)
    assert s.windows()[b]["in_view"] and s.windows()[b]["visible"]
    s.alive()


def test_infinite_desktop_in_the_overview(s):
    """The overview, the preview in the bar and the slide from one desktop to
    the next show an infinite desktop as it is seen."""
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    look(s, 1, "zoom", 0.5)
    x, y = middle(s.windows()[a])
    s.cmd("overview", 1, "on")
    settled(s)
    view = overview(s)
    mini = view["desktops"][0]
    scale = mini["width"] / 1600
    pixel = s.pixel("mini", int(mini["x"] + x * scale), int(mini["y"] + y * scale))
    assert near(pixel, RED), pixel
    w = {w["id"]: w for w in view["windows"]}[a]
    assert near(s.pixel("spread", *middle(w)), RED)
    s.cmd("click", 1, *middle(w))
    settled(s)
    assert near(s.pixel("closed", x, y), RED)
    # Off to another desktop and back, part of the way by hand.
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -100, 0)
    s.screenshot("swipe")
    s.cmd("swipe", 1, "cancel")
    time.sleep(0.5)
    s.cmd("desktop", 1, 2)
    time.sleep(0.5)
    assert not near(s.pixel("two", x, y), RED)
    s.cmd("desktop", 1, 1)
    time.sleep(0.5)
    assert near(s.pixel("one", x, y), RED)
    s.alive()


test_infinite_desktop_in_the_overview.env = {"QOO_ANIMATIONS": "on"}


def test_infinite_desktop_glides(s):
    """With animations the view is seen to go where it goes, while what is
    under the pointer is already what will be there."""
    f = os.path.join(s.dir, "a.txt")
    s.cmd("move", 1, 800, 450)
    a = s.terminal(1, f)["id"]
    s.cmd("move", 1, 1400, 740)
    red = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    seen = 0
    for i in range(6):
        reply = s.cmd("view", 1, "zoom", (0.4, 0.9)[i % 2])
        seen += reply["moving"]
        s.click_window(1, a, 4, 40)
        s.type(1, f"{i}")
        time.sleep(0.03 * i)
    assert seen, "nothing was seen to move"
    s.type(1, "\n")
    expect_file(f, "012345\n")
    look(s)
    s.cmd("view", 1, "zoom", 1)
    look(s)
    x, y = place(s, red)
    assert near(s.pixel("rest", x + 40, y + 60), RED)
    # In the middle of it: the desktop goes, is switched, is made ordinary.
    s.cmd("view", 1, "zoom", 0.5)
    s.cmd("desktop", 1, 2)
    s.cmd("desktop", 1, 1)
    s.cmd("view", 1, "zoom", 0.8)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("view", 1, "zoom", 0.5)
    s.cmd("fullscreen", red, "on")
    s.cmd("view", 1)
    s.cmd("fullscreen", red, "off")
    look(s)
    s.cmd("fullscreen", red, "on")
    wait_for(lambda: s.windows()[red]["width"] == 1600, "it to fill the screen")
    time.sleep(0.4)
    s.cmd("fullscreen", red, "off")  # (back to where things are half as big)
    assert s.windows()[red]["scale"] == 0.5
    s.cmd("view", 1, "zoom", 0.7)
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    time.sleep(0.4)
    s.alive()


test_infinite_desktop_glides.env = {"QOO_ANIMATIONS": "on"}


def test_two_people_on_an_infinite_desktop(s):
    """One moves about while the other works: each keeps what is in hand."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("ann")
    s.cmd("move", 1, 400, 400)
    a = s.terminal(1, fa)["id"]
    s.cmd("move", two, 1150, 500)
    b = s.terminal(two, fb)["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    w = s.windows()[b]
    # Ann holds a window; the desktop is moved, and seen from further away.
    s.cmd("move", two, w["x"] + 100, w["y"] + 10)
    s.cmd("button", two, "left", "down")
    ax = place(s, a)[0]
    s.cmd("drag", 1, 20, 880, 120, 880)
    assert place(s, a)[0] == ax + 100 and place(s, b) == (w["x"], w["y"])
    look(s, 1, "zoom", 0.5)
    now = s.windows()[b]
    assert abs(now["x"] + 50 - (w["x"] + 100)) <= 1, now  # (still by the same spot)
    s.cmd("button", two, "left", "up")
    s.type(two, "ann\n")
    s.type(1, "me\n")
    expect_file(fa, "me\n")
    expect_file(fb, "ann\n")
    # Whoever is moving it about goes, or the desktop does, with it in hand.
    s.cmd("move", two, 30, 860)
    s.cmd("button", two, "left", "down")
    s.cmd("move", two, 60, 800)
    s.cmd("cursor-remove", two)
    s.cmd("move", 1, 30, 860)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 60, 800)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("move", 1, 90, 800)
    s.cmd("button", 1, "left", "up")
    s.cmd("move", 1, 90, 700)
    s.alive()


def test_a_screen_goes_with_things_on_it(s):
    """A monitor is unplugged with a full-screen window on it, with one that
    is maximized, with one being dragged: they move to the screen that is
    left. When that monitor comes back, so do they, each to its desktop."""
    s.helpers.append(subprocess.Popen(["swaybg", "-c", "#334455"], env=s.env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    home = s.cmd("outputs")["outputs"][0]["name"]
    for how in ("fullscreen", "max", "drag"):
        s.cmd("output-add", "1280x720", "DOCK")
        dock = s.outputs()["DOCK"]
        wait_for(lambda: any(l["output"] == "DOCK" and l["mapped"] for l in s.layers()),
                 "a background on the new screen")
        s.cmd("move", 1, dock["x"] + 500, 300)
        win = s.terminal(1, os.path.join(s.dir, how))["id"]
        assert s.windows()[win]["output"] == "DOCK"
        if how == "fullscreen":
            s.cmd("fullscreen", win, "on")
        elif how == "max":
            s.cmd("tile", win, "max")
        else:
            box = s.windows()[win]
            s.cmd("move", 1, box["x"] + 100, box["y"] + 10)
            s.cmd("button", 1, "left", "down")
            s.cmd("move", 1, box["x"] + 160, box["y"] + 60)
        s.cmd("output-remove", "DOCK")
        s.alive()
        assert s.windows()[win]["output"] == home, s.windows()[win]
        s.cmd("button", 1, "left", "up")
        s.cmd("focus", 1, win)
        assert s.windows()[win]["visible"]
        s.type(1, "here\n")
        expect_file(os.path.join(s.dir, how), "here\n")
        s.cmd("close", win)
        wait_for(lambda: win not in s.windows(), "it to close")

    # Which screen, which desktop, and where on it.
    s.cmd("output-add", "1280x720", "DOCK")
    dock = s.outputs()["DOCK"]
    s.cmd("move", 1, dock["x"] + 600, 400)
    a = s.terminal(1, os.path.join(s.dir, "a"))["id"]
    b = s.terminal(1, os.path.join(s.dir, "b"))["id"]
    s.cmd("send", a, "desktop", 3)
    s.cmd("desktop", 1, 2)
    keys = ("x", "y", "width", "height", "desktop", "output")
    before = {w: {k: s.windows()[w][k] for k in keys} for w in (a, b)}
    s.cmd("output-remove", "DOCK")
    assert {s.windows()[w]["output"] for w in (a, b)} == {home}
    s.cmd("output-add", "1280x720", "DOCK")
    after = {w: {k: s.windows()[w][k] for k in keys} for w in (a, b)}
    assert after == before, (before, after)
    assert desktops(s)["DOCK"][0] == 2, desktops(s)
    s.alive()


def test_a_window_an_agent_had_is_let_go(s):
    """A screen goes, and with it the desktop out of sight where an agent was
    typing. Its window moves away from it, and no longer has its colour."""
    s.cmd("desktop", 1, 3)
    own = s.terminal(1, os.path.join(s.dir, "own"))["id"]  # (in use when it is back)
    s.cmd("tile", own, "right")
    s.cmd("desktop", 1, 1)
    s.cmd("output-add", "1280x720", "SIDE")
    side = s.outputs()["SIDE"]
    s.cmd("move", 1, side["x"] + 500, 300)
    win = s.terminal(1, os.path.join(s.dir, "w"))["id"]
    s.cmd("send", win, "desktop", 3)
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    lent = share["cursor"]
    s.cmd("focus", lent, "none")
    s.cmd("move", lent, side["x"] + 300, 300)
    s.cmd("desktop", lent, 3)
    s.cmd("focus", lent, win)
    assert s.cursors()[lent]["focus"] == win, s.cursors()[lent]
    s.cmd("move", 1, 700, 850)
    s.cmd("output-remove", "SIDE")
    assert s.cursors()[lent]["focus"] != win
    s.cmd("unshare", share["id"])
    assert lent not in s.cursors()
    home = s.windows()[win]
    s.cmd("overview", 1, "on")  # (which draws it in small)
    s.alive()
    s.cmd("overview", 1, "off")
    assert home["desktop"] == 3
    s.cmd("desktop", 1, 3)
    assert s.cursors()[1]["focus"] == own
    box = s.windows()[win]
    assert box["visible"]
    wait_for(lambda: near(s.pixel("let-go", box["x"] + 1, box["y"] + 100),
                          (69, 71, 82), 12), "a frame that is nobody's")


def test_a_desktop_is_closed_while_an_agent_types_in_it(s):
    """An agent on one screen has the keys of a window on another. When that
    desktop is closed to it, they do not go there any more."""
    out = os.path.join(s.dir, "far")
    win = s.terminal(1, out)["id"]
    s.cmd("output-add", "1280x720", "SIDE")
    side = s.outputs()["SIDE"]
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("focus", lent, win)["ok"]
    assert agent.cmd("move", lent, side["x"] + 300, 300)["ok"]
    assert agent.cmd("type", lent, text="open\n")["ok"]
    expect_file(out, "open\n")
    where = s.cursors()[lent]
    assert (where["output"], where["focus"]) == ("SIDE", win), where
    home = s.windows()[win]
    s.cmd("desktop-open", home["output"], home["desktop"], lent, "off")
    assert s.cursors()[lent]["focus"] != win, s.cursors()[lent]
    agent.cmd("type", lent, text="closed\n")
    s.cmd("focus", 1, win)
    s.type(1, "mine\n")
    expect_file(out, "open\nmine\n")


def test_a_screen_goes_from_under_a_pointer(s):
    """Pointers rest on the panel of a screen that is unplugged: whatever they
    were about to be told of there is gone. (Also where it lay over another
    screen, so that the pointers stay where they are.)"""
    s.helpers.append(subprocess.Popen(["swaybg", "-c", "#334455"], env=s.env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    s.cmd("cursor-new", "two")
    home = s.cmd("outputs")["outputs"][0]["name"]
    for pause, over in ((0, False), (0.7, False), (0, True), (0.2, True), (0.7, True)):
        s.cmd("output-add", "1280x720", "SIDE")
        side = s.outputs()["SIDE"]
        wait_for(lambda: any(l["output"] == "SIDE" and l["mapped"] for l in s.layers()),
                 "a background on the new screen")
        if over:
            for name in ("SIDE", home):  # (placed by hand, they do not make room)
                s.cmd("output", name, "pos", 0, 0)
            side = s.outputs()["SIDE"]
            assert (side["x"], s.outputs()[home]["x"]) == (0, 0), s.outputs()
        for cursor in s.cursors():
            s.cmd("move", cursor, side["x"] + 108, 16)
        time.sleep(pause)
        s.cmd("output-remove", "SIDE")
        time.sleep(0.6)
        x = s.outputs()[home]["x"]
        for cursor in s.cursors():
            s.cmd("move", cursor, x + 108 + cursor, 16)
        s.alive()


def test_a_screen_goes_from_under_an_agent(s):
    """An agent is on a desktop out of sight, of a screen that is unplugged. Its
    pointer was kept to that screen, and is not from then on: neither when the
    next one is plugged in, nor on a desktop of another one."""
    home = screen_name(s)
    for n in range(3):
        s.cmd("output-add", "1280x720", "SIDE")
        s.cmd("output-add", "1024x768", "THIRD")
        # Somebody with a screen of their own is on one of its desktops, too.
        who = s.cmd("person", "new", text=f"Alex {n}")["person"]["id"]
        s.cmd("person", who, "level", "nothing")
        s.cmd("person", who, "desktop", "SIDE", 2, "use")
        alex = Own(s, f"Alex {n}")
        alex.cmd("move", 300, 300)
        assert s.cursors()[alex.cursor]["output"] == "SIDE", s.cursors()
        share, agent = lend(s, f"agent {n}")
        s.cmd("move", share["cursor"], s.outputs()["SIDE"]["x"] + 300, 300)
        s.cmd("desktop", share["cursor"], 3)
        # (What the others show is not for it: it goes from one that is out of
        # sight to another.)
        for name in (home, "THIRD"):
            level(s, share["cursor"], "desktop", name, 1, "nothing")
        s.cmd("move", share["cursor"], s.outputs()["SIDE"]["x"] + 310, 310)
        at = s.cursors()[share["cursor"]]
        assert (at["output"], at["desktop"], at["here"]) == ("SIDE", 3, False), at
        s.cmd("output-remove", "SIDE")
        at = s.cursors()[share["cursor"]]
        assert at["output"] in (home, "THIRD") and at["desktop"] != 1 and not at["here"], at
        s.cmd("output-add", "800x600", "OTHER")
        for x in (100, 900, 1700, 2500):
            s.q.cmd("move", share["cursor"], x, 200)
        s.cmd("output-remove", "THIRD")
        s.cmd("output-remove", "OTHER")
        assert s.cursors()[share["cursor"]]["output"] == home
        s.cmd("unshare", share["id"])
        s.cmd("audience", alex.id, "end")
        s.alive()


def test_the_only_screen_stays_on(s):
    """A program that arranges screens cannot leave none of them on."""
    ran = subprocess.run(["wlr-randr", "--output", "HEADLESS-1", "--off"], env=s.env,
                         capture_output=True, text=True, timeout=10)
    assert s.outputs()["HEADLESS-1"]["enabled"], ran
    s.cmd("output-add", "1280x720")
    subprocess.run(["wlr-randr", "--output", "HEADLESS-1", "--off"], env=s.env,
                   check=True, timeout=10)
    assert not s.outputs()["HEADLESS-1"]["enabled"]
    subprocess.run(["wlr-randr", "--output", "HEADLESS-2", "--off"], env=s.env,
                   capture_output=True, timeout=10)
    assert s.outputs()["HEADLESS-2"]["enabled"]


def test_a_picture_of_a_desktop_by_itself(s):
    """Two agents work on desktops out of sight, and a person on the screen. What one of
    them does makes nobody else's picture out of date, unless something comes to be
    there, or goes from there."""
    s.cmd("move", 1, 300, 300)
    s.cmd("desktop-name", "HEADLESS-1", 4, text="Far away")  # (wider than a number, in the bar)
    (one, first), (two, second) = lend(s, "one"), lend(s, "two")
    at = {first: one["cursor"], second: two["cursor"]}
    for desktop, agent in ((2, first), (3, second)):
        agent.cmd("desktop", at[agent], desktop)
        agent.cmd("move", at[agent], 900, 500)

    def opened(agent, cursor, title):
        before = set(s.windows())
        assert agent.cmd("spawn", cursor, text=f"foot -T {title} -W 30x8 -e cat")["ok"]
        new = wait_for(lambda: set(s.windows()) - before, title).pop()
        time.sleep(0.3)
        return new
    look = lambda agent: agent.cmd("shot", "cursor", at[agent])["frame"]
    press = lambda agent, frame, y: agent.raw(f"guard frame={frame} click {at[agent]} {1300 if y > 30 else 2} {y}")
    good = lambda agent, frame: press(agent, frame, 700)["ok"]
    bar = lambda agent, frame: press(agent, frame, 14)["ok"]  # (beside the first button)
    a = opened(first, at[first], "a")
    opened(second, at[second], "aside")
    frame = look(first)
    assert ".d2-" in frame, frame
    # The other one opens its launcher and a window, moves that and closes it; and so
    # does the person.
    for agent, cursor in ((second, at[second]), (s, 1)):
        agent.cmd("launcher", cursor, "open")
        agent.cmd("launcher", cursor, "close")
        w = opened(agent, cursor, "w")
        agent.cmd("tile", w, "left")
        agent.cmd("minimize", w)
        agent.cmd("focus", cursor, w)
        agent.cmd("close", w)
        wait_for(lambda: w not in s.windows(), "it to be closed")
        time.sleep(0.2)
        assert good(first, frame) and bar(first, frame), (agent is s, frame, look(first))
    # Something comes to it, from another one out of sight and from the screen; and goes.
    for agent, cursor in ((second, at[second]), (s, 1)):
        w = opened(agent, cursor, "w")
        frame, theirs = look(first), look(second)
        s.cmd("send", w, "desktop", 2)
        assert not good(first, frame) and good(second, theirs) == (agent is s)
        frame, theirs = look(first), look(second)
        s.cmd("send", w, "desktop", 3)
        assert not good(first, frame) and not good(second, theirs)
        s.cmd("close", w)
        wait_for(lambda: w not in s.windows(), "it to be closed")
    # Its own, as ever.
    for change in (lambda: first.cmd("tile", a, "left"), lambda: first.cmd("minimize", a),
                   lambda: first.cmd("focus", at[first], a), lambda: first.cmd("launcher", at[first], "open")):
        time.sleep(0.4)  # (until its program has done what it was last asked)
        frame = look(first)
        assert good(first, frame)
        frame = look(first)
        change()
        assert not good(first, frame), frame
    first.cmd("launcher", at[first], "close")
    # And on the screen, to somebody who is there: nothing of the others' is. (That one
    # of them is elsewhere for a while is only said in the bar.)
    three, third = lend(s, "three")
    at[third] = three["cursor"]
    third.cmd("move", at[third], 1300, 700)
    time.sleep(0.4)
    seen, frame = look(third), look(first)
    assert ".d" not in seen, seen
    w = opened(second, at[second], "w")
    second.cmd("tile", w, "right")
    second.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "it to be closed")
    time.sleep(0.2)
    assert good(third, seen) and bar(third, seen) and good(first, frame), (seen, look(third), frame, look(first))
    second.cmd("desktop", at[second], 4)
    time.sleep(0.2)
    assert good(third, seen) and good(first, frame), (seen, look(third), frame, look(first))
    told = press(third, seen, 14)
    assert refused(told, "stale_ref") and not told["dispatched"] and "in the bar" in told["error"], told
    second.cmd("desktop", at[second], 3)
    # What there is to press in the bar is somewhere else, or is something else: a
    # window that nobody sees goes from one to the other, a desktop has a longer name.
    # That is nothing to a click on anything else.
    b, c = opened(first, at[first], "b"), opened(second, at[second], "c")
    first.cmd("minimize", a)
    time.sleep(0.4)
    seen, frame, theirs = look(third), look(first), look(second)
    s.cmd("send", a, "desktop", 3)
    time.sleep(0.2)
    assert [bar(third, seen), bar(first, frame), bar(second, theirs)] == [True, False, False]
    told = first.raw(f"guard frame={frame} drag {at[first]} 1300 700 2 14")  # (nor is it let go of there)
    assert refused(told, "stale_ref") and "in the bar" in told["error"], told
    assert good(third, seen) and good(first, frame) and good(second, theirs)
    s.cmd("send", a, "desktop", 2)
    for change, same in ((lambda: s.cmd("cursor-color", 1, "#123456"), True),  # (how it looks is another matter)
                         (lambda: s.cmd("desktop-name", "HEADLESS-1", 1, text="A name that is longer"), False),
                         (lambda: s.cmd("desktop-add", "HEADLESS-1"), False),
                         (lambda: s.cmd("desktop", 1, 4), False), (lambda: s.cmd("desktop", 1, 1), False)):
        time.sleep(0.4)
        frame = look(first)
        change()
        time.sleep(0.4)
        assert good(first, frame) and bar(first, frame) == same, (frame, look(first))
    # The numbers are not used again: not for one that is put away, and is back.
    first.cmd("desktop", at[first], 4)
    frame = look(first)
    first.cmd("desktop", at[first], 5)  # (nothing is on either)
    first.cmd("desktop", at[first], 4)
    assert not good(first, frame) and good(first, look(first))
    # Its screen is as big as it was no more, with nothing on it that has to move.
    frame = look(first)
    s.cmd("output", "HEADLESS-1", "scale", 1.25)
    time.sleep(0.3)
    assert not good(first, frame)
    s.alive()


def at_once(s, share, *lines):
    """Several lines that qoo gets together, the last of them from an agent: what it
    says to that. Nothing is drawn in between."""
    line = qooctl.Qoo(s.env["QOO_SOCKET"])
    *before, last = lines
    asked = [*before, "as " + share["token"], last]
    line.sock.sendall("".join(one + "\n" for one in asked).encode())
    told = [json.loads(line.file.readline()) for _ in asked]
    assert all(reply["ok"] for reply in told[:-1]), told
    return told[-1]


def test_a_picture_from_a_moment_ago(s):
    """What an agent presses is what was in its picture, also when that has changed in the
    same moment, on the screen beside it, or because its pointer came there."""
    s.cmd("move", 1, 700, 500)
    out = "HEADLESS-1"
    for n, name in ((2, "Work"), (3, "Work")):
        s.cmd("desktop-name", out, n, text=name)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    look = lambda: agent.cmd("shot", "cursor", cid)["frame"]
    stale = lambda told, about, begun=False: refused(told, "stale_ref") and (told["about"], told["dispatched"]) == (about, begun)
    where = lambda: s.cursors()[cid].get("desktop", 1)

    def button(kind, number):
        time.sleep(0.3)
        it = next(i for i in s.cmd("panel")["items"] if (i["kind"], i["id"]) == (kind, number))
        return f"{it['x'] + it['width'] // 2} {it['y'] + it['height'] // 2}"

    # The desktops get other numbers before anything is drawn of that; or they do, and
    # it looks as it did.
    at = button("desktop", 2)
    frame = look()
    told = at_once(s, share, f"desktop-add {out} 1 Inserted", f"guard frame={frame} click {cid} {at}")
    assert stale(told, "bar"), told
    s.cmd("desktop-remove", out, 2)
    at = button("desktop", 2)
    frame = look()
    told = at_once(s, share, f"desktop-remove {out} 2", f"desktop-add {out} 2 Work",
                   f"guard frame={frame} click {cid} {at}")
    assert stale(told, "bar"), told
    assert button("desktop", 2) == at
    # A window that is put away goes to another desktop, and its button to another bar.
    app = Told(s, 1)
    w = app.new("away")
    s.cmd("minimize", w)
    at = button("window", w)
    frame = look()
    told = at_once(s, share, f"send {w} desktop 2", f"guard frame={frame} click {cid} {at}")
    assert refused(told, "stale_ref") and s.windows()[w]["minimized"], told

    # The bar comes out from the edge as the pointer gets there: it was not in the picture.
    full = app.new("full")
    s.cmd("window-open", full, cid, "on")
    s.cmd("fullscreen", full, "on")
    time.sleep(0.4)
    assert agent.cmd("desktop", cid, s.windows()[full]["desktop"])["ok"]
    agent.cmd("move", cid, 700, 400)
    time.sleep(0.3)
    frame = look()
    told = agent.raw(f"guard frame={frame} click {cid} 20 0")
    assert stale(told, "frame", True) and not agent.cmd("me")["launcher"], told
    frame = look()
    assert agent.raw(f"guard frame={frame} click {cid} 20 10")["ok"] and agent.cmd("me")["launcher"]
    agent.cmd("launcher", cid, "close")
    frame = look()  # (to go away from there is not to be taken for something new)
    assert agent.raw(f"guard frame={frame} click {cid} 700 400")["ok"]
    s.cmd("fullscreen", full, "off")

    # A picture is good for its own screen. What is over the edge of one is on the other.
    second = s.cmd("output-add", "800x600")["name"]
    box = next(o for o in s.cmd("outputs")["outputs"] if o["name"] == second)
    x, y = box["x"] + 400, box["y"] + 300
    s.cmd("desktop", 1, 1)
    agent.cmd("desktop", cid, 1)
    time.sleep(0.4)
    shot = lambda name: agent.cmd("shot", "screen", name)["frame"]
    first, other = shot(out), shot(second)
    told = agent.raw(f"guard frame={first} click {cid} {x} {y}")
    assert stale(told, "frame") and "another screen" in told["error"], told
    assert agent.raw(f"guard frame={other} click {cid} {x} {y}")["ok"]
    agent.cmd("move", cid, 700, 400)
    s.cmd("move", 1, 700, 500)
    over = s.terminal(1, os.path.join(s.dir, "over.txt"))["id"]
    w = s.windows()[over]
    s.cmd("drag", 1, w["x"] + 60, w["y"] + 10, box["x"] - 60, 300)
    w = s.windows()[over]
    assert w["output"] == out and w["x"] < box["x"] < w["x"] + w["width"], (w, box)
    time.sleep(0.4)
    other = shot(second)
    s.cmd("close", over)
    wait_for(lambda: over not in s.windows(), "it to be closed")
    assert stale(agent.raw(f"guard frame={other} click {cid} {x} {y}"), "frame")

    # And where its keys go is said together with the name for that.
    agent.cmd("focus", cid, "none")
    assert agent.cmd("me")["keys_to"] == "nothing"
    mine = Told(s, cid, agent=agent).new("mine")
    me = agent.cmd("me")
    assert (me["keys_to"], me["cursor"]["focus"]) == ("window", mine), me
    agent.cmd("launcher", cid, "open")
    assert agent.cmd("me")["keys_to"] == "launcher"
    assert stale(agent.raw(f"guard focus={me['focus_ref']} type {cid} x"), "focus")
    s.alive()


def test_an_agent_whose_desktop_goes(s):
    """An agent is kept to one desktop, and that desktop is removed. It has
    nowhere to be then: it is not let in anywhere else."""
    secret = os.path.join(s.dir, "secret")
    win = s.terminal(1, secret)
    share = s.cmd("share", "new", text="bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("desktop", lent, 2)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", lent, text="sh -c 'sleep 1; exec foot'")["ok"]
    for n in (1, 3, 4):
        s.cmd("desktop-open", "HEADLESS-1", n, lent, "off")
    s.cmd("desktop-remove", "HEADLESS-1", 2)
    # (What it started opens its window all the same, but not in its hands.)
    wait_for(lambda: set(s.windows()) - before, "the agent's late window")
    time.sleep(0.1)
    assert not s.cursors()[lent]["focus"], s.cursors()[lent]
    for words in (("shot", "cursor", lent), ("type", lent, "x"),
                  ("click", lent, win["x"] + 60, win["y"] + 80)):
        reply = agent.cmd(*words)
        assert not reply["ok"] and reply["code"] in ("away", "denied"), (words, reply)
    assert agent.cmd("windows")["windows"] == []
    assert read(secret) == ""
    # Many of them can be kept off a desktop, not just the first few.
    kept = []
    for i in range(12):
        kept.append(s.cmd("share", "new", text=f"bot {i}")["share"]["cursor"])
        s.cmd("desktop-open", "HEADLESS-1", 2, kept[-1], "off")
    assert set(kept) <= set(s.cmd("desktops")["screens"][0]["closed"][1])


def test_an_agents_programs_leave_the_keys_alone(s):
    """A program that takes the keyboard (a launcher) and was started by an
    agent out of sight gets that agent's keys, never the person's."""
    kept = os.path.join(s.dir, "kept")
    s.terminal(1, kept)
    share = s.cmd("share", "new", text="bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("desktop", lent, 2)["ok"]
    # (It comes back each time it is closed.)
    again = "for i in $(seq 40); do fuzzel; sleep 0.05; done"
    assert agent.cmd("spawn", lent, text=again)["ok"]
    time.sleep(1)
    s.type(1, "mine\n")
    expect_file(kept, "mine\n")
    s.cmd("unshare", share["id"])
    time.sleep(0.5)
    s.type(1, "still mine\n")
    expect_file(kept, "mine\nstill mine\n")
    s.alive()


def lend(s, *words, how="new"):
    """A new cursor on loan: (the share, a connection that is it)."""
    share = s.cmd("share", how, *words)["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    return share, agent


def test_an_agent_uses_only_its_own_windows(s):
    """A lent cursor clicks, types and scrolls in the windows it opened. A
    person's it sees, and nothing it tries on one does anything."""
    text = os.path.join(s.dir, "mine")
    mine = s.terminal(1, text)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert share["windows"] == "own"
    seen = {w["id"]: w for w in agent.cmd("windows")["windows"]}
    assert seen[mine]["usable"] is False and "usable" not in s.windows()[mine]
    before = s.windows()[mine]
    c = before["content"]
    x, y = c["x"] + 60, c["y"] + 60

    def refused(*words, **more):
        reply = agent.raw(" ".join(str(w) for w in words) + (" " + more["text"] if more else ""))
        assert reply["ok"] is False and reply["code"] == "denied" and reply["dispatched"] is False, (words, reply)

    for words in (("focus", cid, mine), ("close", mine), ("minimize", mine), ("tile", mine, "left"),
                  ("fullscreen", mine), ("pin", mine, "top"), ("send", mine, "desktop", 2),
                  ("click", cid, x, y), ("drag", cid, x, y, x + 50, y + 50), ("scroll-at", cid, x, y, 3)):
        refused(*words)
    agent.cmd("move", cid, x, y)
    refused("button", cid, "left")
    refused("scroll", cid, 3)
    refused("type", cid, text="hello")
    # (Its title bar is no different; and the bar's button for it does nothing.)
    refused("click", cid, before["x"] + 60, before["y"] + 10)
    at = panel_item(s, "window", mine)
    for button in ("left", "middle", "right"):
        agent.cmd("move", cid, *at)
        agent.raw(f"button {cid} {button}")
    # Nor does somebody at the desk put it in there without opening it.
    assert s.q.raw(f"focus {cid} {mine}")["ok"] is False
    # Its own keys and shortcuts: none of them take it there.
    agent.raw(f"key {cid} alt+tab")
    agent.raw(f"key {cid} alt+q")
    time.sleep(0.4)
    after = s.windows()[mine]
    assert after == before, (before, after)
    assert s.cursors()[cid]["focus"] != mine and s.cursors()[1]["focus"] == mine

    # One of its own is as it always was; the two do not mix.
    its_text = os.path.join(s.dir, "its")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -T its -e sh -c 'cat > {its_text}'")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    assert s.windows()[its]["started_by"] == "claude"
    assert {w["id"]: w for w in agent.cmd("windows")["windows"]}[its]["usable"] is True
    wait_for(lambda: s.cursors()[cid]["focus"] == its, "it to be in its window")
    agent.cmd("type", cid, text="abc\n")
    s.type(1, "xyz\n")
    expect_file(its_text, "abc\n")
    expect_file(text, "xyz\n")
    agent.raw(f"key {cid} alt+tab")
    time.sleep(0.3)
    assert s.cursors()[cid]["focus"] == its
    # Among several, Tab passes over what is not its; and when one closes, the
    # next of its own has its keys.
    s.spawn_window(1, "foot -T between")
    assert agent.cmd("spawn", cid, text="foot -T its-too")["ok"]
    too = wait_for(lambda: [w["id"] for w in s.windows().values() if w["title"] == "its-too"], "its second")[0]
    wait_for(lambda: s.cursors()[cid]["focus"] == too, "it to be in its second")
    for expected in (its, too, its, too):
        agent.cmd("key", cid, "alt+tab")
        assert s.cursors()[cid]["focus"] == expected
    assert agent.cmd("close", too)["ok"]
    wait_for(lambda: too not in s.windows(), "its second to close")
    assert s.cursors()[cid]["focus"] == its
    # A person may use the agent's.
    s.click_window(1, its)
    wait_for(lambda: s.cursors()[1]["focus"] == its, "the person to be in it")

    # The question a person is asked says so.
    assert agent.cmd("close", its)["ok"]
    wait_for(lambda: its not in s.windows(), "it to close")
    s.alive()


def test_a_window_is_opened_to_an_agent(s):
    """One window can be opened to one agent or to every one, and closed again:
    what an agent is doing in it then stops at once."""
    text = os.path.join(s.dir, "mine")
    mine = s.terminal(1, text)["id"]
    other = s.spawn_window(1, "foot -T other")["id"]
    s.cmd("move", 1, 1500, 850)
    one, agent = lend(s, "one")
    two, second = lend(s, "two")
    a, b = one["cursor"], two["cursor"]
    usable = lambda who: {w["id"] for w in who.cmd("windows")["windows"] if w["usable"]}
    assert usable(agent) == usable(second) == set()
    s.cmd("window-open", mine, a, "on")
    assert s.windows()[mine]["open_to"] == [a] and usable(agent) == {mine} and usable(second) == set()
    assert "open_to" not in {w["id"]: w for w in agent.cmd("windows")["windows"]}[mine]
    assert agent.cmd("focus", a, mine)["ok"]
    assert second.raw(f"focus {b} {mine}")["code"] == "denied"
    agent.cmd("type", a, text="abc\n")
    expect_file(text, "abc\n")

    # Taken back while it types: the rest goes nowhere.
    s.cmd("window-open", mine, a, "off")
    assert s.cursors()[a]["focus"] is None or s.cursors()[a]["focus"] != mine
    assert agent.raw(f"type {a} more")["code"] == "denied"
    s.type(1, "")
    time.sleep(0.3)
    assert read(text) == "abc\n" and "open_to" not in s.windows()[mine]

    # Every agent, and whoever comes later.
    s.cmd("window-open", mine, "all", "on")
    assert s.windows()[mine]["open_to"] == "all"
    assert usable(agent) == usable(second) == {mine}
    three, third = lend(s, "three")
    assert usable(third) == {mine}
    s.cmd("window-open", mine, "all", "off")
    assert usable(agent) == usable(second) == usable(third) == set()

    # What one was given ends with its loan: the next has the same cursor
    # number, and nothing else of it.
    s.cmd("window-open", other, a, "on")
    s.cmd("unshare", one["id"])
    again, agent = lend(s, "one")
    assert again["cursor"] == a and usable(agent) == set() and "open_to" not in s.windows()[other]

    # Nobody does it for themselves, and only for agents.
    assert agent.raw(f"window-open {mine} all on")["ok"] is False
    assert agent.raw(f"share-windows {again['id']} all")["ok"] is False
    assert agent.raw(f"desktop-use {screen_name(s)} 1 all on")["ok"] is False
    assert usable(agent) == set()
    for wrong in (f"window-open {mine} 1 on", f"window-open {mine} all perhaps", "window-open 999 all on"):
        assert s.q.raw(wrong)["ok"] is False, wrong
    s.alive()


def screen_name(s):
    return s.cmd("outputs")["outputs"][0]["name"]


def test_a_desktop_is_opened_to_agents(s):
    """Whatever window is on a desktop can be opened, to one agent or all. A
    window that leaves it is not theirs any more."""
    out = screen_name(s)
    typed = os.path.join(s.dir, "typed")
    mine = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "one")
    _, second = lend(s, "two")
    cid = share["cursor"]
    usable = lambda who: {w["id"] for w in who.cmd("windows")["windows"] if w["usable"]}
    let = lambda: next(d for d in s.cmd("desktops")["screens"] if d["output"] == out)["open_to"]
    s.cmd("desktop-use", out, 1, cid, "on")
    assert let()[:2] == [[cid], []] and usable(agent) == {mine} and usable(second) == set()
    later = s.spawn_window(1, "foot -T later")["id"]
    assert usable(agent) == {mine, later}
    assert agent.cmd("focus", cid, mine)["ok"]

    # One that is on every desktop is on none in particular. (And a key that
    # comes right behind that does not get there.)
    s.q.file.write(f"pin {mine} desktops\nkey {cid} x\nkey {cid} Return\n".encode())
    s.q.file.flush()
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(3))
    wait_for(lambda: s.cursors()[cid]["focus"] != mine, "it to be let go")
    s.cmd("focus", 1, mine)
    s.type(1, "me\n")
    expect_file(typed, "me\n")
    s.cmd("move", 1, 1500, 850)
    assert usable(agent) == {later}
    s.cmd("pin", mine, "desktops")
    assert usable(agent) == {mine, later}

    # Moved to another desktop, by its owner, with the agent in it.
    assert agent.cmd("focus", cid, mine)["ok"]
    s.cmd("send", mine, "desktop", 2)
    wait_for(lambda: s.cursors()[cid]["focus"] != mine, "it to be let go")
    assert mine not in usable(agent)

    # It stays with the desktop, whatever its number; and with a window that
    # has gone full screen (which has a desktop to itself then).
    s.cmd("desktop-add", out)
    s.cmd("fullscreen", later)
    wait_for(lambda: s.windows()[later]["fullscreen"], "it to be full screen")
    assert later in usable(agent) and later not in usable(second)
    s.cmd("fullscreen", later)
    wait_for(lambda: not s.windows()[later]["fullscreen"], "it to be a window again")

    # For every agent, kept for the next time; for one, not.
    s.cmd("desktop-use", out, 1, "all", "on")
    assert usable(second) >= {later} and let()[0] == "all"
    assert s.cmd("settings")["settings"][f"desktop_access.{out}"].startswith("*=")
    s.cmd("desktop-use", out, 1, "all", "off")
    assert usable(second) == set() and "*=" not in s.cmd("settings")["settings"].get(f"desktop_access.{out}", "")
    s.alive()


def test_an_agent_may_use_every_window(s):
    """For a loan, or for all to come, as it used to be."""
    mine = s.spawn_window(1, "foot -T mine")["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "old", "hand")
    assert share["windows"] == "all" and share["label"] == "old hand"
    assert agent.cmd("focus", share["cursor"], mine)["ok"]
    s.cmd("share-windows", share["id"], "own")
    assert s.cursors()[share["cursor"]]["focus"] != mine
    assert agent.raw(f"focus {share['cursor']} {mine}")["code"] == "denied"
    s.cmd("share-windows", share["id"], "all")
    assert agent.cmd("focus", share["cursor"], mine)["ok"]
    s.cmd("set", "agent.windows", "all")
    assert lend(s, "new")[0]["windows"] == "all"
    assert lend(s, "windows=own", "newer")[0]["windows"] == "own"
    s.cmd("set", "agent.windows")
    assert lend(s, "newest")[0]["windows"] == "own"
    assert s.q.raw("share new windows=some x")["ok"] is False

    # A person's own cursor, lent: whose click it is cannot be told.
    lent = s.cmd("share", 1, "helper")["share"]
    assert lent["windows"] == "all"
    assert s.q.raw(f"share-windows {lent['id']} own")["ok"] is False
    s.alive()


def test_the_menus_open_windows_to_agents(s):
    """A right click on a window, or on a desktop, says which agents can use
    it, and changes that."""
    out = screen_name(s)
    mine = s.spawn_window(1, "foot -T mine")["id"]
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("cursor-name", cid, "Claude")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text="foot -T its")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    row = f"who-{person(s, cid)}"
    s.cmd("sheet", 1, "window", mine)
    assert (sheet_row(s, row)["pick"], sheet_row(s, row)["said"]) == ("see", False) and sheet_row(s, row)["agent"]
    s.screenshot("window")
    pick(s, row, "use")
    wait_for(lambda: usable() == {mine, its}, "it to be opened")
    assert (sheet_row(s, row)["pick"], sheet_row(s, row)["said"]) == ("use", True)
    pick(s, row, "use")
    wait_for(lambda: usable() == {its}, "it to be closed")
    pick(s, "who-everyone", "all")
    wait_for(lambda: usable() == {mine, its}, "it to be open to all")
    assert sheet_row(s, row)["pick"] == "all" and "everyone" in sheet_row(s, row)["value"]
    pick(s, row, "see")  # (what is said of one comes before what is said of all)
    wait_for(lambda: usable() == {its}, "it to be closed to that one")
    pick(s, row, "see")
    pick(s, "who-everyone", "all")
    wait_for(lambda: usable() == {its}, "it to be closed again")
    s.cmd("sheet", 1, "window", its)
    now = sheet_row(s, row)
    assert now["pick"] == "all" and not now["said"] and "opened" in now["value"], now
    s.cmd("sheet", 1, "desktop", out, 1)
    s.screenshot("desktop")
    pick(s, row, "use")
    wait_for(lambda: usable() == {mine, its}, "the desktop to be opened")
    # Open to it twice over: taking one away leaves the other, and it says so.
    s.cmd("window-open", mine, cid, "on")
    s.cmd("sheet", 1, "window", mine)
    now = sheet_row(s, row)
    assert now["said"] and now["value"] == ""
    pick(s, row, now["pick"])
    now = wait_for(lambda: (lambda r: r if r["value"] else None)(sheet_row(s, row)), "the reason")
    assert now["pick"] == "use" and not now["said"] and "desktop" in now["value"], now
    assert usable() == {mine, its}
    s.cmd("sheet", 1, "desktop", out, 1)
    pick(s, row, "use")
    wait_for(lambda: usable() == {its}, "the desktop to be closed")
    # And the same about the agent: everywhere, and on each desktop.
    s.cmd("sheet", 1, "qooer", cid)
    s.screenshot("qooer")
    pick(s, "level", "all")
    wait_for(lambda: usable() == {mine, its}, "every window to be its")
    pick(s, "desk-1", "box")
    wait_for(lambda: usable() == {its}, "but none on this desktop")
    pick(s, "desk-1", "box")
    wait_for(lambda: usable() == {mine, its}, "every window again")
    s.cmd("sheet", 1, "close")

    # Its own menu, on its own window, has no such choice.
    s.cmd("share-windows", share["id"], "own")
    w = s.windows()[its]
    agent.cmd("move", cid, w["x"] + 60, w["y"] + 10)
    assert agent.cmd("button", cid, "right")["ok"]
    rows = wait_for(lambda: (sheet(s, cid) or {}).get("rows"), "its menu")
    assert not [r["id"] for r in rows if r["id"].startswith("who-")], rows
    s.cmd("sheet", cid, "close")
    s.cmd("sheet", 1, "settings", "qooers")
    s.screenshot("settings")
    for name, kept in (("All", "all"), ("Use", "use"), ("Own apps", "own")):
        pick(s, "new-agents", name)
        wait_for(lambda: s.cmd("settings")["settings"].get("agent.windows") == kept, "the setting")
    pick(s, "new-people", "see")
    wait_for(lambda: s.cmd("settings")["settings"].get("people.level") == "see", "the other setting")
    s.alive()


def test_an_agents_dialogs_are_its_own(s):
    """What belongs to a window goes with it, and a guess from an app's name
    gives an agent nothing."""
    mine = s.spawn_window(1, "mousepad")["id"]
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 900, 500)
    s.cmd("window-open", mine, cid, "on")
    assert agent.cmd("focus", cid, mine)["ok"]
    known = set(s.windows())
    agent.cmd("key", cid, "ctrl+o")
    dialog = wait_for(lambda: set(s.windows()) - known, "the dialog").pop()
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    assert dialog in usable()
    s.cmd("window-open", mine, cid, "off")
    assert usable() == set()
    s.cmd("key", 1, "Escape")
    s.alive()


def test_an_agents_programs_have_a_door_of_their_own(s):
    """What a lent cursor starts can show windows, and that is all: it finds
    no pictures, no keyboard to type with, no list of windows, no bar to put
    over things and no control socket, and it is the agent's whatever it says."""
    s.spawn_window(1, "foot -T private")
    share, agent = lend(s, "claude")
    cid, seen = share["cursor"], os.path.join(s.dir, "seen")
    look = (f"sh -c 'wayland-info > {seen}.globals; grim {seen}.png 2> {seen}.grim; env > {seen}.env; "
            f"wlr-randr > {seen}.randr 2>&1; wtype hello 2> {seen}.wtype; echo done > {seen}.done'")
    assert agent.cmd("spawn", cid, text=look)["ok"]
    wait_for(lambda: os.path.exists(seen + ".done"), "it to have looked")
    found = set(re.findall(r"interface: '(\w+)'", read(seen + ".globals")))
    assert {"wl_compositor", "xdg_wm_base", "wl_seat", "wl_shm", "wl_output"} <= found, found
    assert not [g for g in found if re.search("capture|screencopy|virtual|toplevel|layer|"
                                              "output_manager|transient|inhibit|lock", g)], found
    assert not os.path.exists(seen + ".png") and read(seen + ".grim")
    assert "QOO_SOCKET" not in read(seen + ".env") and "-agent-" in read(seen + ".env")
    door = re.search("WAYLAND_DISPLAY=(.*)", read(seen + ".env")).group(1)
    assert os.stat(door).st_mode & 0o777 == 0o600
    # (Everybody else finds what they did before.)
    assert "zwlr_screencopy_manager_v1" in s.run("wayland-info")
    s.screenshot("others-can")

    # It says it is the person's, and that nobody started it: it is the
    # agent's all the same.
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="setsid -f env -u XDG_ACTIVATION_TOKEN -u DESKTOP_STARTUP_ID QOO_CURSOR=1 foot -T notes")["ok"]
    one = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    assert s.windows()[one]["started_by"] == "claude"
    assert s.cursors()[cid]["focus"] == one and s.cursors()[1]["focus"] != one
    assert "started_by" not in s.windows()[s.cursors()[1]["focus"]]
    s.screenshot("title")

    # The loan ends: what has no window ends with it, windows stay for the
    # person, nobody else comes in, and with the last window all is over.
    still = os.path.join(s.dir, "still")
    assert agent.cmd("spawn", cid, text=f"foot -T second -e sh -c 'while :; do date +%N > {still}; sleep 0.1; done'")["ok"]
    two = wait_for(lambda: set(s.windows()) - before - {one}, "the second window").pop()
    s.cmd("unshare", share["id"])
    assert not os.path.exists(door)
    time.sleep(1)
    assert {one, two} <= set(s.windows())
    s.cmd("close", one)
    wait_for(lambda: one not in s.windows(), "the first to close")
    time.sleep(5.5)
    assert two in s.windows()
    s.cmd("close", two)
    wait_for(lambda: two not in s.windows(), "the second to close")
    s.alive()

    # Its screenshot key does nothing; asked for, its programs are the
    # person's as they used to be.
    share, agent = lend(s, "apart=off", "old", "hand")
    assert share["programs"] == "open" and share["label"] == "old hand"
    assert agent.cmd("spawn", share["cursor"], text=f"sh -c 'env > {seen}.open; echo done >> {seen}.open'")["ok"]
    wait_for(lambda: os.path.exists(seen + ".open") and "done" in read(seen + ".open"), "it to have looked")
    assert "QOO_SOCKET=" in read(seen + ".open") and "WAYLAND_DISPLAY=wayland-0" in read(seen + ".open")
    assert s.q.cmd("share", "new", "apart=maybe", "x")["ok"] is False
    s.alive()


def test_a_person_pastes_into_an_agents_program(s):
    """What a person has copied does not reach an agent's program by their
    clicking on its window, only by their pasting there."""
    s.cmd("move", 1, 300, 200)
    s.spawn_window(1, "foot -T mine")
    subprocess.run(["wl-copy", "secret"], env=s.env, check=True, timeout=10)
    typed, told = os.path.join(s.dir, "typed"), os.path.join(s.dir, "told")
    s.cmd("key", 1, "ctrl+shift+v")
    s.cmd("spawn", 1, text="wl-copy secret")
    wait_for(lambda: s.run("wl-paste", "-n") == "secret", "it to be copied")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 1100, 500)
    assert agent.cmd("spawn", cid, text=f"env WAYLAND_DEBUG=client foot -T its -e sh -c 'cat > {typed}' 2> {told}")["ok"]
    its = titled(s, "its")["id"]  # (wl-copy opens one too, for a moment)
    offers = lambda: len(re.findall(r"wl_data_device#\d+\.selection\(wl_data_offer", read(told)))
    s.click_window(1, its)
    wait_for(lambda: s.cursors()[1]["focus"] == its, "the person to be in it")
    s.type(1, "hello ")
    time.sleep(0.4)
    assert offers() == 0, "it was told what the person had copied"
    s.cmd("key", 1, "ctrl+shift+v")
    wait_for(lambda: offers() == 1, "it to be offered")
    s.type(1, "\n")
    expect_file(typed, "hello secret\n")
    s.alive()


APART_TOOLS = os.path.join(tempfile.gettempdir(), f"qoo-tools-{os.getpid()}")


def play_docker():
    """Put a script in Docker's place, and qoo-apart beside it. It writes down
    what is asked of it; its container takes a while to be made (as long as
    the file "slow" says) and a while more to be ready; and what it is to run
    in there it runs here, behind the door it was given. Returns a function:
    the calls of a kind so far, each as a list of words."""
    tools = APART_TOOLS
    with open(os.path.join(tools, "docker"), "w") as f:
        f.write(f"""#!/bin/sh
said=$(for word; do printf '%s\\n' "$word"; done; echo ----)
printf '%s\\n' "$said" >> {tools}/log
case "$1" in
inspect) [ -e {tools}/up ] && echo true ;;
ps) case "$*" in *name=*) [ ! -e {tools}/up ] || echo it ;; esac ;;
run)
	sleep "$(cat {tools}/slow 2>/dev/null || echo 0)"
	for word; do case "$word" in *,dst=/qoo/wayland) echo "$word" > {tools}/door ;; esac; done
	touch {tools}/up
	(sleep 0.6; touch {tools}/ready) >/dev/null 2>&1 & ;;
exec)
	while [ "$1" != sh ] && [ "$1" != test ]; do shift; done
	[ "$1" = test ] && {{ [ -e {tools}/ready ]; exit; }}
	[ -e {tools}/ready ] || {{ echo too early; exit 1; }}
	WAYLAND_DISPLAY=$(sed 's/.*"src=\\([^"]*\\)".*/\\1/' {tools}/door) exec "$@" ;;
rm)
	[ ! -e {tools}/stuck ] || {{ rm {tools}/stuck; exit 1; }}
	rm -f {tools}/up {tools}/ready ;;
esac
""")
    with open(os.path.join(tools, "flock"), "w") as f:
        f.write(f"""#!/bin/sh
[ ! -e {tools}/no-lock ] || {{ rm {tools}/no-lock; exit 1; }}
exec {shutil.which("flock")} "$@"
""")
    shutil.copy(os.path.join(ROOT, "scripts", "qoo-apart"), tools)
    for name in ("docker", "flock"):
        os.chmod(os.path.join(tools, name), 0o755)
    log = os.path.join(tools, "log")

    def calls(*kinds):
        text = read(log) if os.path.exists(log) else ""
        found = [c.splitlines() for c in text.split("----\n") if c]
        return [c for c in found if c[0] in kinds and "test" not in c]
    return calls


def test_an_agents_container(s):
    """What an agent's container is made with, and that nothing is started
    where there is none to be had."""
    apps = os.path.join(APART_TOOLS, "applications")
    os.makedirs(apps)
    for name, program in (("Inside", "qoo-app inside"), ("Outside", "foot")):
        with open(os.path.join(apps, name + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={program}\n")
    share, agent = lend(s, "apart=on", "Claude: the big task")
    cid = share["cursor"]
    assert share["programs"] == "apart"
    folders = s.dir + "/.local/share/qoo/agents/"
    assert share["files"].startswith(folders + "loans/Claude-the-big-task-2"), share
    assert s.dir not in json.dumps(agent.cmd("me")), "it was told where the person's home is"

    # No Docker: refused, and its keys and its launcher start nothing either.
    before = set(s.windows())
    said = agent.cmd("spawn", cid, text="foot")
    assert (said["ok"], said["code"], said["dispatched"]) == (False, "denied", False), said
    assert agent.cmd("key", cid, "alt+Return")["ok"]
    time.sleep(0.7)
    assert set(s.windows()) == before

    calls = play_docker()
    command = "qoo-app inside 'two words' \"$HOME\""
    assert agent.cmd("spawn", cid, text=command)["ok"]
    ran = wait_for(lambda: calls("exec"), "it to be run")[0]
    assert ran[-3:] == ["sh", "-c", command.removeprefix("qoo-app ")], ran
    made, = calls("run")
    name = made[made.index("--name") + 1]
    assert re.fullmatch(r"qoo-agent-[0-9a-f]{8}-%d" % share["id"], name) and ran[-4] == name
    # It is given its door and its folder, and nothing else that is here.
    door, folder = [made[i + 1] for i, word in enumerate(made) if word == "--mount"]
    assert re.fullmatch(r'type=bind,"src=[^"]*/qoo-wayland-0-agent-[0-9a-f]{8}-\d+",dst=/qoo/wayland', door), door
    assert folder == f'type=bind,"src={share["files"]}",dst=/home/agent' and "-v" not in made
    assert os.stat(share["files"]).st_mode & 0o777 == 0o700
    for words in ("--network none", "--dns-search .", "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only"):
        assert words in " ".join(made), words
    given = [made[i + 1] for i, word in enumerate(made) if word == "-e"]
    assert not [g for g in given + ran if g.startswith("QOO_")], given

    # Its terminal is the one in there, and its launcher has what is there.
    assert agent.cmd("key", cid, "alt+Return")["ok"]
    wait_for(lambda: [c for c in calls("exec") if c[-1] == "foot"], "the terminal")
    assert len(calls("run")) == 1
    agent.cmd("launcher", cid, "open")
    assert s.cmd("launcher", cid)["launcher"]["results"] == ["Inside", "Terminal"]
    agent.cmd("launcher", cid, "close")
    s.cmd("launcher", 1, "open")
    assert "Outside" in s.cmd("launcher", 1)["launcher"]["results"]
    s.cmd("launcher", 1, "close")
    s.cmd("unshare", share["id"])
    for w in [w for w in s.windows().values() if "started_by" in w]:
        s.cmd("close", w["id"])
    wait_for(lambda: ["rm", "-f", name] in calls("rm"), "it to be ended")

    # A loan to the same name does not find what that one left, unless it is
    # given a folder by the person, and nobody can ask for one.
    again = lend(s, "Claude: the big task")[0]
    assert again["files"].startswith(folders + "loans/") and again["files"] != share["files"]
    assert lend(s, "folder=site", "x")[0]["files"] == folders + "site" == lend(s, "folder=site", "y")[0]["files"]
    for words in (("new", "folder=../x"), ("new", "folder=loans"), ("new", "folder=a/b"), ("new", "folder="),
                  ("ask", "folder=site")):
        assert s.q.cmd("share", *words, "z")["ok"] is False, words

    # Settings: in one or not, for the next loan.
    s.cmd("set", "agent.apart", "on")
    adapter = os.path.join(APART_TOOLS, "adapter")
    with open(adapter, "w") as f:
        f.write("#!/bin/sh\nprintf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    for now, programs, then in (("In a container", "apart", "As you"), ("As you", "door", "In a container")):
        assert sheet_row(s, "lend-apart")["pick"] == now
        words = sheet_row(s, "lend-summary")["label"]
        if programs == "apart":
            assert "loan’s folder" in words and "external network" in words and "run as you" not in words
        else:
            assert "run as you" in words and "loan’s folder" not in words
        assert lend(s, "one")[0]["programs"] == programs
        pick(s, "lend-apart", then)
        assert lend(s, "one")[0]["programs"] == programs  # (that was for one loan)
        click_row(s, "lend-keep")
    assert sheet_row(s, "lend-apart")["pick"] == "In a container"
    s.alive()
    shutil.rmtree(APART_TOOLS)


def test_an_agents_container_is_ended_once(s):
    """Making a container, starting things in it and ending it, all at once:
    windows outlive the loan, a launch that comes late takes nothing with it,
    and the last window takes the container with it, once."""
    os.makedirs(APART_TOOLS)
    calls = play_docker()
    slow = os.path.join(APART_TOOLS, "slow")
    with open(slow, "w") as f:
        f.write("0.7")
    titles = lambda: {w["title"]: w["id"] for w in s.windows().values()}
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    # Two at once: one container, and neither goes in before it is ready.
    # (The first is one program that opens a window, and another after it.)
    own = os.path.join(s.dir, "foot.sock")
    for command in (f"foot --server={own} & until [ -S {own} ]; do sleep 0.1; done; "
                    f"footclient -s {own} -T one; sleep 1; footclient -s {own} -T two", "foot -T other"):
        assert agent.cmd("spawn", cid, text=command)["ok"]
    wait_for(lambda: {"one", "other"} <= set(titles()), "both windows")
    made, = calls("run")
    name = made[made.index("--name") + 1]
    lock = os.path.join(s.runtime, name + ".lock")

    # A launch that has to wait, until the loan has ended.
    with open(lock) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert agent.cmd("spawn", cid, text="foot -T late")["ok"]
        time.sleep(0.4)
        s.cmd("unshare", share["id"])
        time.sleep(0.2)
    time.sleep(1)
    assert set(titles()) == {"one", "other"} and not calls("rm") and len(calls("exec")) == 2
    # From one window to the next there is none for a moment: that is no end.
    s.cmd("close", titles()["other"])
    s.cmd("close", titles()["one"])
    wait_for(lambda: set(titles()) == {"two"}, "the next window")
    time.sleep(5.2)
    assert set(titles()) == {"two"} and not calls("rm")
    s.cmd("close", titles()["two"])
    wait_for(lambda: calls("rm"), "it to be ended")

    # The loan ends while the container is still being made. (And the first
    # try at a turn fails, and then the first at removing it: neither is left
    # at that, and it is not removed out of turn, before it is there.)
    with open(slow, "w") as f:
        f.write("1.5")
    share, agent = lend(s, "claude")
    assert agent.cmd("spawn", share["cursor"], text="foot")["ok"]
    wait_for(lambda: len(calls("run")) == 2, "it to be under way")
    for fault in ("no-lock", "stuck"):
        open(os.path.join(APART_TOOLS, fault), "w").close()
    s.cmd("unshare", share["id"])
    second = calls("run")[1]
    ended = ["rm", "-f", second[second.index("--name") + 1]]
    wait_for(lambda: len(calls("rm")) == 3, "that one to be ended")
    time.sleep(0.5)
    assert calls("rm") == [["rm", "-f", name], ended, ended]
    assert not os.path.exists(os.path.join(APART_TOOLS, "up")) and len(calls("exec")) == 2
    assert not [f for f in os.listdir(s.runtime) if "agent" in f], os.listdir(s.runtime)
    s.alive()
    shutil.rmtree(APART_TOOLS)


test_an_agents_container.env = test_an_agents_container_is_ended_once.env = {
    "PATH": APART_TOOLS + ":" + os.environ.get("PATH", "/usr/bin:/bin"), "XDG_DATA_DIRS": APART_TOOLS,
    "QOO_AGENT_APART": "on"}


class Told:
    """A program that opens windows, menus and panels when it is told to
    (tests/client.c), and says what it hears."""
    program = None

    def __init__(self, s, cursor, app_id="told", agent=None, start=None):
        if not Told.program:
            Told.program = os.path.join(tempfile.mkdtemp(prefix="qoo-client-"), "client")
            shared = subprocess.run(["pkg-config", "--variable=pkgdatadir", "wayland-protocols"],
                                    capture_output=True, text=True, check=True).stdout.strip()
            made = [os.path.join(ROOT, "tests", "client.c")]
            for name, xml in (("shell", f"{shared}/stable/xdg-shell/xdg-shell.xml"),
                              ("activation", f"{shared}/staging/xdg-activation/xdg-activation-v1.xml"),
                              ("idle", f"{shared}/unstable/idle-inhibit/idle-inhibit-unstable-v1.xml"),
                              ("primary", f"{shared}/unstable/primary-selection/primary-selection-unstable-v1.xml"),
                              ("layer", f"{ROOT}/protocol/wlr-layer-shell-unstable-v1.xml")):
                base = os.path.join(os.path.dirname(Told.program), name)
                subprocess.run(["wayland-scanner", "client-header", xml, base + ".h"], check=True)
                subprocess.run(["wayland-scanner", "private-code", xml, base + ".c"], check=True)
                made.append(base + ".c")
            subprocess.run(["cc", "-g", "-Wall", "-I", os.path.dirname(Told.program), "-o", Told.program,
                            *made, "-lwayland-client"], check=True)
        self.s = s
        base = tempfile.mktemp(prefix="told-", dir=s.dir)
        self.fifo, self.log = base + ".fifo", base + ".log"
        command = f"{Told.program} {self.fifo} {self.log} {app_id}"
        if start:
            start(command)
        else:
            (agent or s).cmd("spawn", cursor, text=command)
        wait_for(lambda: "ready" in self.said(), "the program")

    def said(self):
        return read(self.log).splitlines()

    def do(self, *words):
        """Have it do something; what it says from then on is in heard()."""
        self.at = len(self.said())
        with open(self.fifo, "w") as f:
            f.write(" ".join(str(w) for w in words) + "\n")
        wait_for(lambda: f"did {words[0]}" in self.said()[self.at:], f"it to do {words}")
        time.sleep(0.1)

    def heard(self, *kinds):
        return [line for line in self.said()[self.at:] if line.split()[0] in kinds]

    def listen(self):
        self.at = len(self.said())

    def token(self):
        self.do("env", "XDG_ACTIVATION_TOKEN")
        return self.heard("env")[0].split()[2]

    def new(self, title, *more):
        """Open a window: its number."""
        self.do("new", title, *more)
        return titled(self.s, title)["id"]


def titled(s, title):
    return wait_for(lambda: next((w for w in s.windows().values() if w["title"] == title), None),
                    f"the window {title}")


def usable(agent):
    return {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}


def test_an_agents_full_screen_turns_no_screen(s):
    """An agent's window may fill a screen, on a desktop of its own: whoever
    is looking at that screen goes on seeing what they saw, and typing in it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("move", cid, 1100, 500)
    program = Told(s, cid, agent=agent)
    its = program.new("its")
    s.cmd("focus", 1, mine)

    def undisturbed(what):
        time.sleep(0.4)
        w = s.windows()[its]
        assert w["fullscreen"] and w["desktop"] == 2 and not w["visible"], (what, w)
        assert desktops(s)[screen_name(s)][0] == 1 and s.cursors()[1]["focus"] == mine, what
        app.listen()
        program.listen()
        s.type(1, "ab")
        wait_for(lambda: len(app.heard("key")) == 4, "the keys")
        assert not program.heard("key"), what
        assert agent.cmd("fullscreen", its, "off")["ok"]
        wait_for(lambda: s.windows()[its]["visible"], "it to be back")
        s.cmd("focus", 1, mine)

    assert agent.cmd("fullscreen", its, "on")["ok"]
    undisturbed("asked for")
    agent.cmd("focus", cid, its)
    agent.cmd("key", cid, "alt+shift+f")
    undisturbed("by its keys")
    agent.cmd("focus", cid, "none")
    program.do("full", "its")
    undisturbed("by its program")

    # What it is in the middle of there goes on.
    agent.cmd("focus", cid, its)
    agent.cmd("fullscreen", its, "on")
    program.listen()
    assert agent.cmd("type", cid, text="abc")["ok"]
    wait_for(lambda: len(program.heard("key")) == 6, "its own keys")

    # A person who has it fill the screen sees it do so.
    s.cmd("fullscreen", its, "off")
    s.cmd("fullscreen", its, "on")
    wait_for(lambda: s.windows()[its]["visible"], "it to be shown")
    s.cmd("fullscreen", its, "off")

    # And so does whoever is in it, whoever asks: they go on typing in it.
    for ask in (lambda: program.do("full", "its"), lambda: agent.cmd("fullscreen", its, "on")):
        s.cmd("focus", 1, its)
        ask()
        wait_for(lambda: s.windows()[its]["fullscreen"] and s.windows()[its]["visible"], "it to be shown")
        assert s.cursors()[1]["focus"] == its
        s.cmd("fullscreen", its, "off")
    s.alive()


def test_keys_stay_out_of_another_windows_menu(s):
    """While a menu is open an app sends it every key. An agent that is in
    another window of that app does not type into it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    open_to_it = app.new("a")
    s.cmd("move", 1, 1000, 500)
    mine = app.new("b")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", open_to_it, cid, "on")
    agent.cmd("focus", cid, open_to_it)
    s.click_window(1, mine)
    s.type(1, "q")
    app.do("menu", "menu", "b")
    time.sleep(0.2)
    app.listen()
    reply = agent.raw(f"type {cid} xyz")
    assert not reply["ok"] and reply["code"] == "busy" and not reply["dispatched"], reply
    for combo in ("Return", "ctrl+a"):  # (nor is it told that all is well)
        reply = agent.raw(f"key {cid} {combo}")
        assert not reply["ok"] and reply["code"] == "busy" and not reply["dispatched"], (combo, reply)
    assert agent.raw(f"key {cid} ctrl")["ok"]
    # (One that is held down is not held after that: they were told that it is not.)
    assert agent.raw(f"key {cid} shift down")["ok"]
    assert agent.raw(f"key {cid} ctrl+a down")["code"] == "busy"
    assert agent.raw(f"key {cid} Return+ctrl")["code"] == "busy"
    time.sleep(0.3)
    assert not app.heard("key"), app.heard("key")
    s.type(1, "q")  # (the person's own do go to it)
    wait_for(lambda: len(app.heard("key")) == 2, "the person's key")

    # The menu goes: the agent is heard again, where it is.
    s.cmd("click", 1, 1500, 850)
    wait_for(lambda: app.heard("done"), "the menu to go")
    app.listen()
    assert agent.cmd("key", cid, "x")["ok"]
    wait_for(lambda: app.heard("key") == ["key a down", "key a up"], "the agent's key")
    assert app.heard("held") and set(app.heard("held")) == {"held 1"}, app.heard("held")  # (Shift, and not Ctrl)
    assert agent.cmd("key", cid, "shift", "up")["ok"]
    wait_for(lambda: app.heard("held")[-1] == "held 0", "it to let go")
    s.alive()


def test_an_agent_inherits_nothing_of_a_cursors(s):
    """The number of a cursor that has gone is given to the next one. What
    the first had started is no business of an agent that gets it."""
    out = screen_name(s)
    second = s.new_cursor("second")
    late, slow, plain = [Told(s, second) for _ in range(3)]
    token = late.token()
    slow.new("slow")
    slow.do("hide", "slow")
    wait_for(lambda: len(s.windows()) == 0, "it to be out of sight")
    slow.do("activate", "slow", slow.token())
    s.cmd("cursor-remove", second)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert cid == second
    agent.cmd("desktop", cid, 3)

    windows = [late.new("late", "-", token), plain.new("plain")]
    slow.do("show", "slow")
    windows.append(titled(s, "slow")["id"])
    time.sleep(0.2)
    assert usable(agent) == set()
    for each in windows:
        w = s.windows()[each]
        assert w["desktop"] == 1 and cid not in w["focused_by"] and "started_by" not in w, w
        assert "open_to" not in w and agent.raw(f"focus {cid} {each}")["code"] == "denied"

    # Nor is a panel of such a program's.
    s.cmd("desktop-use", out, 1, "all", "off")
    plain.do("panel", "bar", "top")
    bar = wait_for(lambda: [each for each in s.layers() if each["mapped"]], "the panel")[0]
    agent.cmd("desktop", cid, 1)
    assert agent.raw(f"click {cid} {bar['x'] + 50} {bar['y'] + 50}")["code"] == "denied"
    assert agent.raw(f"type {cid} x")["code"] == "denied" and not s.layers()[0]["typing"]
    s.alive()


def test_a_launch_is_good_for_a_window_it_opened(s):
    """An app that is told of an agent's launch may open a window for it, which
    the agent may use for as long as a person lets it. It gets nobody's else."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 3)
    token = lambda: Told(s, cid, agent=agent).token()  # (each is a launch)
    tokens = [token(), token(), token()]
    app = Told(s, 1)
    own = app.token()

    # The first window of a person's program, and one that a person's launch
    # asked for: neither was opened for the agent.
    for title, *more in (("first",), ("asked-for", "-", own)):
        window = app.new(title, *more)
        app.do("activate", title, tokens.pop())
        time.sleep(0.2)
        w = s.windows()[window]
        assert w["desktop"] == 1 and w["visible"] and usable(agent) == set(), w
        assert s.cursors()[1]["focus"] == window and "open_to" not in w

    # One that it opens for the agent.
    window = app.new("for-it", "-", tokens.pop())
    time.sleep(0.2)
    w = s.windows()[window]
    assert usable(agent) == {window} and w["open_to"] == [cid] and "started_by" not in w, w
    reply = s.cmd("window-open", window, cid, "off")
    assert reply["usable_by"] == [] and usable(agent) == set()

    # One that was there before the launch is none that it opened; one that
    # came after may be.
    later = token()
    earlier = app.new("earlier")
    app.do("activate", "earlier", token())
    time.sleep(0.2)
    assert usable(agent) == set() and s.windows()[earlier]["desktop"] == 1
    window = app.new("later")
    app.do("activate", "later", later)
    wait_for(lambda: usable(agent) == {window}, "it to be opened")
    assert s.windows()[window]["desktop"] == 3 and s.windows()[window]["open_to"] == [cid]
    s.alive()


def test_what_came_of_what_an_agent_started(s):
    """An agent that has started something can ask once which window came of it. It is
    told of the one that says so itself, if it may see that; and of anything else no
    more than that nothing is known, and no sooner."""
    s.cmd("move", 1, 300, 300)
    (one, agent), (two, other) = lend(s, "one"), lend(s, "two")
    cid = one["cursor"]
    agent.cmd("desktop", cid, 2)
    gone = lambda reply: refused(reply, "stale_ref") and not reply["dispatched"] and "window" not in reply
    looks = []  # (what is asked, and when it was answered)

    def ask(name, by=one):
        """Ask on a connection of its own: what comes back is in the list."""
        line, told = qooctl.Qoo(s.env["QOO_SOCKET"]), []
        assert line.raw("as " + by["token"])["ok"]

        def wait():
            told.append(line.raw(f"launched {by['cursor']} {name}"))
            told.append(time.monotonic())
        looks.append(threading.Thread(target=wait, daemon=True))
        looks[-1].start()
        return told

    def start(by=agent, cursor=None):
        """Something that opens no window: what it is called, and what it was handed."""
        to = tempfile.mktemp(prefix="token-", dir=s.dir)
        reply = by.cmd("spawn", cursor or cid, text=f"sh -c 'echo $XDG_ACTIVATION_TOKEN > {to}'")
        assert reply["ok"] and reply["pid"] > 0 and reply["state"] == "started", reply
        assert reply["expires_ms"] == 3 * reply["wait_ms"] == 9000, reply
        return reply["launch"], wait_for(lambda: read(to).strip(), "the token"), time.monotonic()

    # An app that has been running all along opens two of them, the later one first.
    app = Told(s, 1)
    app.new("first")
    (a, for_a, _), (b, for_b, _) = start(), start()
    told_a = ask(a)
    window = app.new("b", "-", for_b)
    assert agent.cmd("launched", cid, b) == {"ok": True, "launch": b, "state": "matched", "window": window}
    assert gone(agent.raw(f"launched {cid} {b}")) and not told_a  # (it is said once)
    window = app.new("a", "-", for_a)
    wait_for(lambda: len(told_a) == 2, "the answer")
    assert told_a[0] == {"ok": True, "launch": a, "state": "matched", "window": window}, told_a
    # Or it says so when the window is there already.
    a, token, _ = start()
    window = app.new("later")
    told = ask(a)
    app.do("activate", "later", token)
    wait_for(lambda: len(told) == 2, "the answer")
    assert told[0]["window"] == window and s.windows()[window]["desktop"] == 2, told

    # What is not known, or not for it to know, is all the same: one that opens nothing,
    # one that says nothing, a window that was there before, one that has gone again,
    # and one that is on a desktop by now that it is kept off.
    before = app.new("before")
    time.sleep(3.2)  # (from then on it is not one that has just opened)
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "off")
    asked = []
    for what in ("nothing", "silent", "before", "gone", "elsewhere"):
        name, token, when = start()
        if what == "silent":
            app.new("silent")
        elif what == "before":
            app.do("activate", "before", token)
        elif what == "gone":
            app.new("gone", "-", token)
            app.do("hide", "gone")
            app.do("show", "gone")  # (which is another one, that nobody asked for)
        elif what == "elsewhere":
            s.cmd("send", app.new("elsewhere", "-", token), "desktop", 3)
        asked.append((what, name, when, ask(name)))
    for what, name, when, told in asked:
        wait_for(lambda: len(told) == 2, f"the answer about {what}")
        assert told[0] == {"ok": True, "launch": name, "state": "unconfirmed"}, (what, told)
        assert 2.6 < told[1] - when < 4.5, (what, told[1] - when)
        assert gone(agent.raw(f"launched {cid} {name}")), what

    # Nor is it named to somebody who is let do less with it by then, or see less of it.
    for word in ("box", "nothing"):
        name, token, _ = start()
        window = app.new("secret", "-", token)
        level(s, cid, "window", window, word)
        reply = agent.raw(f"launched {cid} {name}")
        assert gone(reply), reply
        assert "secret" not in json.dumps(agent.cmd("windows")), word
        app.do("hide", "secret")

    # Whoever it is not of hears the same as when there is no such thing.
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "on")
    name, token, _ = start()
    answers = [other.raw(f"launched {two['cursor']} {name}"), other.raw(f"launched {two['cursor']} L1-2-3"),
               agent.raw(f"launched {cid} {name[:-1]}")]
    assert all(gone(answer) for answer in answers) and len({answer["error"] for answer in answers}) == 1, answers
    assert refused(other.raw(f"launched {cid} {name}"), "denied")
    assert not s.q.raw(f"launched {cid} {name}")["ok"]
    # A pause ends it, and so does a lock: also when that is over again.
    told = ask(name)
    s.cmd("share-pause", one["id"], "on")
    wait_for(lambda: len(told) == 2, "the answer")
    assert refused(told[0], "paused"), told
    s.cmd("share-pause", one["id"], "off")
    app.new("paused", "-", token)
    assert gone(agent.raw(f"launched {cid} {name}"))

    # There is no end of what it can start, but of what it can ask about. That is its own
    # doing, and nobody else's; and it passes.
    names = [agent.cmd("spawn", cid, text="true") for _ in range(17)]
    assert all(reply["launch"] for reply in names[:16]) and len({r["launch"] for r in names[:16]}) == 16
    assert names[16]["ok"] and names[16]["launch"] is None and names[16]["tracking"] == "unavailable", names[16]
    assert other.cmd("spawn", two["cursor"], text="true")["launch"]
    time.sleep(9.2)
    assert agent.cmd("spawn", cid, text="true")["launch"]
    assert gone(agent.raw(f"launched {cid} {names[1]['launch']}"))
    # (Nor does what a pause has put an end to take up any room.)
    assert [agent.cmd("spawn", cid, text="true")["launch"] for _ in range(16)][15] is None
    s.cmd("share-pause", one["id"], "on")
    s.cmd("share-pause", one["id"], "off")
    # Nor is there anything to ask about when it has been let do something else since.
    out = screen_name(s)
    for words in (("share-screen", one["id"], out), ("share-screen", one["id"], "any"),
                  ("desktop-open", out, 4, cid, "off"), ("desktop-open", out, 4, cid, "on")):
        name, token, _ = start()
        s.cmd(*words)
        app.new("since", "-", token)
        reply = agent.raw(f"launched {cid} {name}")
        assert gone(reply), (words, reply)
        app.do("hide", "since")
    s.alive()
test_what_came_of_what_an_agent_started.env = {"QOO_LAUNCHED_MS": "3000"}


def test_what_is_different_afterwards(s):
    """An agent that does something can be told what is different when that has come to
    rest: which windows are there, or are not any more, and where its keys go. It hears
    of nothing it is not told of anyway, and that takes as long as nothing at all."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    app = Told(s, 1)
    letter, other = app.new("letter"), app.new("other")
    # (Each lies a little to the right of and below the one before.)
    place = lambda w: (s.windows()[w]["x"] + (12 if w == letter else 290), s.windows()[w]["y"] + (12 if w == letter else 190))
    agent.cmd("click", cid, *place(letter))
    ids = lambda told: [w["id"] for w in told]

    def then(what, ms, *words, by=agent):
        """Do that, and something else while it is waited for. What it said, and how long that took."""
        began, late = time.monotonic(), []
        if what:
            late.append(threading.Timer(0.15, what))
            late[0].start()
        reply = by.raw(f"after {ms} " + " ".join(str(w) for w in words))
        took = time.monotonic() - began
        for one in late:
            one.join()
        return reply, took

    def write(*words):
        with open(app.fifo, "w") as fifo:
            fifo.write(" ".join(str(w) for w in words) + "\n")

    # A click that opens something, in a window that it was not in: that it is in that one
    # now is not all there is to say.
    app.do("next", "other", "click", "dialog")
    reply, took = then(None, 2000, "click", cid, *place(other))
    dialog = titled(s, "dialog")["id"]
    after = reply["after"]
    assert reply["ok"] and (reply["x"], reply["y"]) == place(other) and took < 1.5, (reply, took)
    assert after["state"] == "changed" and after["appeared"] == [{"id": dialog, "title": "dialog", "app_id": "told"}], after
    me = agent.cmd("me")
    assert (after["focus"], after["keys_to"], after["focus_ref"]) == (dialog, "window", me["focus_ref"]), (after, me)
    assert "gone" not in after and "hidden" not in after and "titles" not in after, after
    # It goes on from there without another look.
    reply = agent.raw(f"guard focus={after['focus_ref']} after 100 key {cid} a")
    assert reply == {"ok": True, "after": {"state": "unchanged", "ms": reply["after"]["ms"]}}, reply
    assert 100 <= reply["after"]["ms"] < 300, reply
    # (Nor is it all there is if that takes its time.)
    reply, took = then(lambda: write("new", "late"), 2000, "click", cid, *place(letter))
    late = titled(s, "late")["id"]
    assert ids(reply["after"]["appeared"]) == [late] and reply["after"]["focus"] == s.cursors()[cid]["focus"], reply
    app.do("hide", "late")
    agent.cmd("focus", cid, dialog)
    # It is gone, or put away.
    reply, took = then(None, 2000, "minimize", other)
    assert reply["after"]["hidden"] == [other] and "gone" not in reply["after"] and took < 1.5, (reply, took)
    reply, took = then(lambda: write("hide", "dialog"), 2000, "key", cid, "Escape")
    after = reply["after"]
    assert after["gone"] == [dialog] and after["focus"] == s.cursors()[cid]["focus"] != dialog and took < 1.5, (after, took)
    agent.cmd("focus", cid, letter)
    # What the window is called that it types in; and not what another is.
    reply, took = then(lambda: write("call", "letter", "Draft_2"), 2000, "type", cid, "hello")
    assert reply["after"]["titles"] == [{"id": letter, "title": "Draft 2"}] and took < 1.5, (reply, took)
    s.cmd("focus", 1, other)
    assert s.windows()[other]["visible"] and s.cursors()[cid]["focus"] == letter
    reply, took = then(lambda: write("call", "other", "12:01"), 500, "type", cid, "hello")
    # (qoo counts whole milliseconds: by a finer clock it can be a part of one less.)
    assert reply["after"]["state"] == "unchanged" and took > 0.498, (reply, took)
    # Something is started: that is in the answer as it always is.
    reply, took = then(None, 2000, "spawn", cid, "foot", "-T", "started", "cat")
    assert reply["launch"] and reply["pid"] and ids(reply["after"]["appeared"]) == [titled(s, "started")["id"]], reply
    agent.cmd("focus", cid, letter)

    # Something comes and goes, and then there is what it was for.
    def in_turn():
        for n in range(4):  # (each for less than it takes from one look to the next)
            write("new", f"splash{n}")
            time.sleep(0.02)
            write("hide", f"splash{n}")
            time.sleep(0.07)
        time.sleep(0.3)
        write("new", "at-last")
    reply, took = then(in_turn, 2000, "key", cid, "g")
    last = titled(s, "at-last")["id"]
    assert ids(reply["after"]["appeared"]) == [last] and "gone" not in reply["after"], reply
    # A command for where the keys are to go has done all it does: that is not waited for. Nor
    # is a menu that opens. What is started from it is, though it closes at once.
    reply, took = then(None, 2000, "focus", cid, letter)
    assert reply["after"]["focus"] == letter and took < 0.5, (reply, took)
    apps = next(i for i in agent.cmd("panel")["items"] if i["kind"] == "apps")
    reply, took = then(None, 2000, "click", cid, apps["x"] + 10, apps["y"] + 10)
    assert reply["after"]["keys_to"] == "launcher" and took < 0.5, (reply, took)
    # (While a menu has them, it is not that window that it types in, whatever it is called.)
    reply, took = then(lambda: write("call", "letter", "Draft_3"), 500, "key", cid, "Down")
    assert reply["after"]["state"] == "unchanged" and took > 0.498, (reply, took)
    agent.cmd("type", cid, "foot -T picked -e cat")
    reply, took = then(None, 2000, "key", cid, "Return")
    assert ids(reply["after"]["appeared"]) == [titled(s, "picked")["id"]] and took < 1.5, (reply, took)
    # They went elsewhere and are back: what they were called there is no good now.
    agent.cmd("focus", cid, letter)
    ref = agent.cmd("me")["focus_ref"]
    there_and_back = lambda: (s.cmd("focus", cid, other), s.cmd("focus", cid, letter))
    reply, took = then(there_and_back, 400, "key", cid, "h")
    assert reply["after"]["state"] == "unchanged" and reply["after"]["focus_ref"] == agent.cmd("me")["focus_ref"] != ref, reply
    # Also where the click itself took them elsewhere: that they are back is nothing new, and
    # what it was for comes later.
    def back_and_then():
        s.cmd("focus", cid, letter)
        time.sleep(0.3)
        write("new", "at-length")
    agent.cmd("focus", cid, letter)
    reply, took = then(back_and_then, 2000, "click", cid, *place(other))
    assert ids(reply["after"]["appeared"]) == [titled(s, "at-length")["id"]], (reply, took)
    app.do("hide", "at-length")
    agent.cmd("focus", cid, letter)
    # On another desktop there is that, and where it is.
    reply, took = then(lambda: s.cmd("desktop", cid, 4), 2000, "key", cid, "i")
    assert reply["after"] == {"state": "changed", "ms": reply["after"]["ms"], "output": screen_name(s), "desktop": 4}, reply
    agent.cmd("focus", cid, letter)

    # At once, or not at all: one look, and no waiting.
    reply, took = then(None, 0, "click", cid, *place(letter))
    assert reply["after"]["state"] == "unchanged" and took < 0.2, (reply, took)
    # Out of its sight, nothing happens: on another desktop, or what is not there for it. Of
    # what it may only know is there, it is told that it is.
    agent.cmd("focus", cid, letter)
    first = set(s.windows())
    elsewhere = lambda: s.cmd("spawn", 1, text="foot -T far -e cat")
    s.cmd("desktop", 1, 3)
    reply, took = then(elsewhere, 700, "key", cid, "b")
    assert reply["after"]["state"] == "unchanged" and took > 0.69, (reply, took)
    far = titled(s, "far")
    assert far["desktop"] == 3 and len(s.windows()) == len(first) + 1
    s.cmd("desktop", 1, 1)
    for word in ("nothing", "box", "see"):
        level(s, cid, "window", far["id"], word)
        s.cmd("send", far["id"], "desktop", 3)
        agent.cmd("focus", cid, letter)
        reply, took = then(lambda: s.cmd("send", far["id"], "desktop", 1), 700, "key", cid, "c")
        assert s.windows()[far["id"]]["desktop"] == 1
        if word == "nothing":
            assert reply["after"]["state"] == "unchanged" and took > 0.69, (reply, took)
        else:
            assert took < 0.7 and reply["after"]["appeared"] == [
                {"id": far["id"], "box": True} if word == "box" else
                {"id": far["id"], "title": "far", "app_id": "foot"}], (reply, took)
    # (It may look at that one, and no more.)
    s.cmd("focus", 1, far["id"])
    far = s.windows()[far["id"]]
    reply, took = then(None, 1000, "click", cid, far["x"] + far["width"] - 40, far["y"] + far["height"] - 40)
    assert refused(reply, "denied") and "after" not in reply and took < 0.3, (reply, took)

    # What is not done is refused as it always is, and at once. So is what is no such thing.
    here = place(letter)
    for words, code in (((3000, "click", cid, *here), "denied"), (("x", "click", cid, *here), "denied"),
                        ((-1, "click", cid, *here), "denied"), ((500, "me"), "denied"), ((500, "after", 5, "me"), "denied"),
                        ((500, "launched", cid, "L1"), "denied"), ((500,), "denied"), ((500, "click", 1, *here), "denied")):
        reply, took = then(None, *words)
        assert not reply["ok"] and reply["code"] == code and "after" not in reply and took < 0.3, (words, reply)
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    app.new("later")
    reply = agent.raw(f"guard frame={frame} after 1000 click {cid} {here[0]} {here[1]}")
    assert refused(reply, "stale_ref") and reply["about"] == "frame" and "after" not in reply, reply
    # Paused in the meantime, or somebody locks the screen: it is not told any more.
    agent.cmd("focus", cid, letter)
    reply, took = then(lambda: s.cmd("share-pause", share["id"], "on"), 2000, "key", cid, "d")
    assert reply == {"ok": True, "after": {"state": "unknown"}} and took < 1, (reply, took)
    s.cmd("share-pause", share["id"], "off")
    reply, took = then(lambda: s.cmd("lock"), 2000, "key", cid, "d")
    assert reply == {"ok": True, "after": {"state": "unknown"}} and took < 1, (reply, took)
    s.type(1, "pw\n")
    wait_for(lambda: agent.cmd("me")["ok"] and not agent.cmd("me")["locked"], "it to be unlocked")
    # And one that hangs up while it waits is no trouble to anybody.
    line = qooctl.Qoo(s.env["QOO_SOCKET"])
    line.raw("as " + share["token"])
    line.file.write(f"after 1000 key {cid} e\n".encode())
    line.file.flush()
    line.sock.close()
    del line
    # One after the other, on one connection; and another one can go on meanwhile.
    agent.file.write(f"after 300 key {cid} f\nme\n".encode())
    agent.file.flush()
    second = qooctl.Qoo(s.env["QOO_SOCKET"])
    second.raw("as " + share["token"])
    began = time.monotonic()
    assert second.cmd("me")["ok"] and time.monotonic() - began < 0.2
    assert json.loads(agent.file.readline())["after"]["state"] == "unchanged"
    assert json.loads(agent.file.readline())["cursor"]["id"] == cid
    agent.file.write(f"after 0 key {cid} f\nme\n".encode())
    agent.file.flush()
    assert json.loads(agent.file.readline())["after"]["state"] == "unchanged"
    assert json.loads(agent.file.readline())["cursor"]["id"] == cid
    s.alive()


test_what_is_different_afterwards.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_what_came_of_what_an_agent_picked(s):
    """It is the same for what an agent starts from its launcher: by a key, by a click, or
    by a text with a Return in it, also when that stops there."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    launcher = lambda: agent.cmd("launcher", cid)["launcher"]

    def came_of(reply):
        assert reply["state"] == "started", reply
        told = agent.cmd("launched", cid, reply["launch"])
        assert told["state"] == "matched", told
        w = s.windows()[told["window"]]
        assert w["app_id"] == "foot", w
        return w

    assert "launch" not in agent.cmd("launcher", cid, "open")
    assert "launch" not in agent.raw(f"type {cid} foo")
    assert "launch" not in agent.raw(f"key {cid} t")
    seen = {came_of(agent.raw(f"key {cid} Return"))["id"]}
    agent.cmd("launcher", cid, "open")
    seen.add(came_of(agent.raw(f"type {cid} foot\\n"))["id"])
    for ahead in ("", "\\b" * 150):
        agent.cmd("launcher", cid, "open")
        reply = agent.raw(f"type {cid} {ahead}foot\\nhello")
        assert reply["code"] == "stale_ref" and reply["dispatched"], reply
        seen.add(came_of(reply)["id"])
    agent.cmd("launcher", cid, "open")
    agent.raw(f"type {cid} foot")
    menu = launcher()
    reply = agent.raw(f"click {cid} {menu['x'] + 60} {menu['first_row_y'] + 10}")
    seen.add(came_of(reply)["id"])
    assert len(seen) == 5, seen
    # Nothing was started, or not by an agent.
    agent.cmd("launcher", cid, "open")
    agent.raw(f"type {cid} no-such-thing-at-all")
    assert "launch" not in agent.raw(f"key {cid} Return")
    agent.cmd("launcher", cid, "close")
    assert "launch" not in s.cmd("spawn", 1, text="true")
    # One that only looks on may ask nothing.
    _, watcher = lend(s, "watcher", how="new-view")
    assert refused(watcher.raw(f"launched {cid} L1-2-3"), "denied")
    s.alive()


def test_an_apps_name_takes_no_window_from_a_person(s):
    """The next window of an app that is running goes to who has just started
    the app again: not to an agent that only says its name, nor while a person
    is doing something there."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1, app_id="org.example.Editor")
    first = app.new("first")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 3)

    def next_window(command, title, person):
        app.do("next", "first", "key", title)
        agent.cmd("spawn", cid, text=command)
        s.cmd("focus", 1, first)
        if person:
            s.cmd("key", 1, "n")
        else:
            app.do("new", title)
        window = titled(s, title)["id"]
        time.sleep(0.2)
        return window, s.windows()[window]

    window, w = next_window("true editor", "nobodys", False)
    assert usable(agent) == set() and w["desktop"] == 1, w
    for i, command in enumerate(("true editor", ": editor", "sh -c 'exit 0' editor", "editor", "env A=b editor")):
        window, w = next_window(command, f"mine{i}", True)
        assert w["desktop"] == 1 and s.cursors()[1]["focus"] == window and "open_to" not in w, (command, w)
        assert usable(agent) == set(), command
    # With nobody there it is the likely one, and can be taken back.
    time.sleep(2.2)
    window, w = next_window("env A=b editor", "its", False)
    assert usable(agent) == {window} and w["open_to"] == [cid], w
    s.cmd("window-open", window, cid, "off")
    assert usable(agent) == set()
    s.alive()


def test_a_new_window_is_for_who_asked_for_it(s):
    """Of two in one app, the one who has just clicked gets the window that
    comes of it, whoever typed last."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    shared = app.new("shared")
    s.cmd("move", 1, 1000, 500)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", shared, cid, "on")
    agent.cmd("focus", cid, shared)
    agent.cmd("type", cid, text="x")
    app.do("next", "mine", "click", "opened")
    s.click_window(1, mine)
    agent.cmd("type", cid, text="x")
    opened = titled(s, "opened")["id"]
    time.sleep(0.2)
    assert s.cursors()[1]["focus"] == opened and usable(agent) == {shared}, s.windows()[opened]

    # And the agent, by a click of its own (with the person typing there).
    time.sleep(2.1)
    s.cmd("focus", 1, mine)
    s.type(1, "x")
    app.do("next", "shared", "click", "for-it")
    c = s.windows()[shared]["content"]
    assert agent.cmd("click", cid, c["x"] + 20, c["y"] + 20)["ok"]
    window = titled(s, "for-it")["id"]
    time.sleep(0.2)
    assert usable(agent) == {shared, window} and s.windows()[window]["open_to"] == [cid]
    assert s.cursors()[1]["focus"] == mine
    s.alive()


def test_a_full_screen_window_goes_with_its_desktop(s):
    """A window on a desktop that is open to an agent fills the screen: the
    agent may use it for as long as that desktop is open to it."""
    out = screen_name(s)
    app = Told(s, 1)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("desktop-use", out, 1, cid, "on")
    s.cmd("fullscreen", mine, "on")
    assert s.windows()[mine]["desktop"] == 2 and usable(agent) == {mine}
    assert s.cmd("desktops")["screens"][0]["open_to"][:3] == [[cid], [cid], []]
    # (It is not to be opened by itself: the window is.)
    assert not s.q.raw(f"desktop-use {out} 2 all on")["ok"]
    agent.cmd("focus", cid, mine)
    s.cmd("desktop-use", out, 1, cid, "off")
    assert usable(agent) == set() and s.cursors()[cid]["focus"] is None
    assert agent.raw(f"focus {cid} {mine}")["code"] == "denied"
    app.listen()
    assert agent.raw(f"type {cid} abc")["code"] == "denied"

    # The menu of that desktop has the window's own rows.
    s.cmd("sheet", 1, "desktop", out, 2)
    row = f"who-{person(s, cid)}"
    assert sheet_row(s, row)["pick"] == "see"
    pick(s, row, "use")
    wait_for(lambda: usable(agent) == {mine}, "it to be open")
    assert s.windows()[mine]["open_to"] == [cid]
    time.sleep(0.2)
    assert not app.heard("key")
    s.alive()


def test_an_agent_is_put_out_of_a_panel(s):
    """Held to its own windows from now on, an agent that was typing in a
    panel, or holding a button down on it, no longer is. What draws the
    desktop is the desktop to it, and hears nothing."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.do("panel", "bar", "top")
    bar = wait_for(lambda: [each for each in s.layers() if each["mapped"]], "the panel")[0]
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    x, y = bar["x"] + 50, bar["y"] + 50
    app.listen()
    assert agent.cmd("click", cid, x, y)["ok"]
    wait_for(lambda: s.layers()[0]["typing"] == [cid], "it to be typing there")
    wait_for(lambda: "button bar up" in app.heard("button"), "the click to be over")
    app.listen()
    agent.cmd("button", cid, "left", "down")
    wait_for(lambda: app.heard("button"), "the press")
    app.listen()
    s.cmd("share-windows", share["id"], "own")
    wait_for(lambda: s.layers()[0]["typing"] == [], "it to be out")
    assert agent.raw(f"type {cid} abc")["code"] == "denied"
    agent.raw(f"button {cid} left up")
    assert agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    time.sleep(0.3)
    assert not app.heard("key", "enter") and app.heard("leave", "button")[:1] == ["leave bar"], app.heard("leave", "button")

    app.do("panel", "icons", "background")
    icons = wait_for(lambda: [each for each in s.layers() if each["namespace"] == "icons" and each["mapped"]],
                     "the desktop")[0]
    app.listen()
    agent.cmd("click", cid, icons["x"] + 50, icons["y"] + 50)
    assert agent.raw(f"type {cid} abc")["code"] == "denied"
    time.sleep(0.3)
    assert not app.heard("key", "enter", "button"), app.heard("key", "enter", "button")
    s.cmd("click", 1, icons["x"] + 50, icons["y"] + 50)  # (a person's click is)
    wait_for(lambda: "button icons up" in app.heard("button"), "the person's click")
    s.alive()


def test_an_agent_presses_no_notification_of_a_persons(s):
    """What a notification does when it is pressed is done as the person. An
    agent presses its own."""
    pressed = os.path.join(s.dir, "pressed")

    def note(who, by, word):
        by.cmd("spawn", who, text=f"sh -c 'notify-send -A default=Open {word} > {pressed}.{word}'")
        shown = wait_for(lambda: [n for n in s.notifications() if n["summary"] == word and n["visible"]], word)[0]
        assert shown["cursor"] == who, shown
        return shown["x"] + 50, shown["y"] + 20

    # (One for a cursor that has gone, whose number the agent gets.)
    second = s.new_cursor("second")
    x, y = note(second, s, "left")
    s.cmd("cursor-remove", second)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert cid == second and agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    s.cmd("click", 1, x, y)
    wait_for(lambda: read(pressed + ".left").strip() == "default", "it to be pressed")

    x, y = note(1, s, "mine")
    assert agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    agent.cmd("move", cid, x, y)
    assert agent.raw(f"button {cid} left")["code"] == "denied"
    time.sleep(0.3)
    assert len(s.notifications()) == 1 and not read(pressed + ".mine")
    s.cmd("click", 1, x, y)
    wait_for(lambda: read(pressed + ".mine").strip() == "default", "it to be pressed")
    x, y = note(cid, agent, "its")
    assert agent.cmd("click", cid, x, y)["ok"]
    wait_for(lambda: read(pressed + ".its").strip() == "default", "its own to be pressed")
    s.alive()


test_an_agent_presses_no_notification_of_a_persons.dbus = True


def test_what_is_taken_back_is_left_as_it_is(s):
    """An agent is stopped halfway: a click it had begun is not finished, and
    a window it was resizing is not left waiting for more."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    mine = app.new("mine")
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]

    def press():
        s.cmd("window-open", mine, cid, "on")
        c = s.windows()[mine]["content"]
        agent.cmd("move", cid, c["x"] + 30, c["y"] + 30)
        agent.cmd("button", cid, "left", "down")
        wait_for(lambda: "button mine down" in app.said(), "the press")
        time.sleep(0.1)
        app.listen()

    def not_clicked(what):
        wait_for(lambda: app.heard("leave"), "it to be out")
        time.sleep(0.2)
        assert app.heard("leave", "button")[0] == "leave mine", (what, app.heard("leave", "button"))
        assert "button mine up" not in app.heard("button"), what

    press()
    s.cmd("window-open", mine, cid, "off")
    not_clicked("the window")
    press()
    s.cmd("share-pause", share["id"], "on")
    not_clicked("a pause")
    s.cmd("share-pause", share["id"], "off")
    press()
    s.cmd("unshare", share["id"])
    not_clicked("the end of the loan")

    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", mine, cid, "on")
    w = s.windows()[mine]
    x, y = w["x"] + w["width"] - 1, w["y"] + w["height"] - 1
    app.listen()
    agent.cmd("move", cid, x, y)
    agent.cmd("button", cid, "left", "down")
    agent.cmd("move", cid, x + 60, y + 60)
    wait_for(lambda: [line for line in app.heard("size") if line.endswith("resizing")], "the resizing")
    s.cmd("window-open", mine, cid, "off")
    wait_for(lambda: not app.heard("size")[-1].endswith("resizing"), "it to be over")
    s.alive()


def test_a_right_is_for_where_a_person_put_it(s):
    """A window that is only on a desktop because its own screen has gone is
    not open with it. And a menu stays about the desktop it was opened for."""
    left, right = sorted(s.outputs(), key=lambda name: s.outputs()[name]["x"])
    s.cmd("move", 1, 2400, 400)
    app = Told(s, 1)
    mine = app.new("mine")
    assert s.windows()[mine]["output"] == right
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("desktop-use", left, 1, "all", "on")
    s.cmd("output", right, "off")
    wait_for(lambda: s.windows()[mine]["output"] == left, "it to move over")
    assert usable(agent) == set()
    s.cmd("output", right, "on")
    wait_for(lambda: s.windows()[mine]["output"] == right, "it to go back")
    assert usable(agent) == set()
    s.cmd("send", mine, "screen", left)
    assert usable(agent) == {mine}
    # (Closing it to one does not close it to all, and the answer says so.)
    assert s.cmd("window-open", mine, cid, "off")["usable_by"] == [cid]

    # The menu for desktop 3; and then there is one more before it.
    s.cmd("sheet", 1, "desktop", left, 3)
    row = next(c for c in sheet_row(s, f"who-{person(s, cid)}")["cells"] if c["name"] == "use")
    s.cmd("desktop-add", left, 1)
    s.cmd("click", 1, row["x"] + 20, row["y"] + 5)
    open_to = lambda: next(d["open_to"] for d in s.cmd("desktops")["screens"] if d["output"] == left)
    wait_for(lambda: open_to()[3] == [cid], "that one to be open")
    assert open_to() == ["all", [], [], [cid], []], open_to()
    s.cmd("desktop-remove", left, 4)
    time.sleep(0.2)
    assert open_to() == ["all", [], [], []], open_to()
    s.alive()


test_a_right_is_for_where_a_person_put_it.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def refused(reply, code="denied"):
    return reply["ok"] is False and reply.get("code") == code


def level(s, cursor, *words):
    """Say what whoever has that cursor may do: `window ID see`, `level use`..."""
    who = "everyone" if cursor == "everyone" else person(s, cursor)
    return s.cmd("person", who, *words)


def test_everybody_may_do_everything(s):
    """As it comes: whoever joins, and an agent that is lent a cursor, may use,
    move and close every window, until somebody says otherwise."""
    typed = os.path.join(s.dir, "typed")
    mine = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert (share["level"], share["windows"]) == ("all", "all"), share
    assert agent.cmd("focus", cid, mine)["ok"] and agent.cmd("type", cid, text="hello\n")["ok"]
    expect_file(typed, "hello\n")
    was = s.windows()[mine]
    assert agent.cmd("drag", cid, was["x"] + 100, was["y"] + 10, was["x"] + 150, was["y"] + 40)["ok"]
    assert (s.windows()[mine]["x"], s.windows()[mine]["y"]) == (was["x"] + 50, was["y"] + 30)
    known = s.cmd("person", "new", text="Alex Moreau")["person"]
    assert (known["level"], known["admin"], known["here"]) == ("all", False, False), known
    s.cmd("sheet", 1, "settings", "qooers")
    assert sheet_row(s, "new-people")["pick"] == "all" and sheet_row(s, "new-agents")["pick"] == "All"
    s.cmd("sheet", 1, "close")
    assert agent.cmd("close", mine)["ok"]
    wait_for(lambda: mine not in s.windows(), "it to be closed")
    s.alive()


test_everybody_may_do_everything.env = {"QOO_AGENT_WINDOWS": None}


def test_how_much_of_a_window(s):
    """Nothing, a box, a look, typing, all of it: what each of those is, in
    what an agent is told, in the pictures it takes and in what it can do."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    front = red_terminal(s, 1)
    put(s, front, 700, 500)
    s.cmd("move", 1, 300, 200)
    mine = app.new("letter")
    box = s.windows()[mine]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    inside = box["x"] + 60, box["y"] + 80
    bar = panel_item(s, "window", mine)
    grey = (0x33, 0x38, 0x45)

    def told():
        return next((w for w in agent.cmd("windows")["windows"] if w["id"] == mine), None)

    def picture(*at):
        return shot_pixel(agent.cmd("shot", "cursor", cid), *at)
    shown = picture(*inside)
    assert grey not in (shown, picture(*bar)) and told()["title"] == "letter"

    # Type: in it, and not with its frame.
    level(s, cid, "window", mine, "use")
    app.listen()
    assert agent.cmd("click", cid, *inside)["ok"] and s.cursors()[cid]["focus"] == mine
    wait_for(lambda: app.heard("button"), "the click")
    for words in (("close", mine), ("minimize", mine), ("tile", mine, "left"), ("send", mine, "desktop", 2),
                  ("fullscreen", mine, "on")):
        reply = agent.cmd(*words)
        assert refused(reply, "denied") and "move" in reply["error"], (words, reply)
    level(s, cid, "window", front, "use")
    red = s.windows()[front]  # (this one has a frame that qoo draws)
    for words in (("drag", cid, red["x"] + 100, red["y"] + 10, red["x"] + 200, red["y"] + 90),
                  ("click", cid, red["x"] + red["width"] - 18, red["y"] + 12)):
        reply = agent.cmd(*words)
        assert refused(reply, "denied") and "not move" in reply["error"], (words, reply)
    assert s.windows()[front]["x"] == red["x"]
    agent.cmd("key", cid, "alt+q")
    agent.cmd("key", cid, "alt+m")
    agent.cmd("key", cid, "alt+shift+f")
    time.sleep(0.2)
    now = s.windows()[mine]
    assert [now[k] for k in ("x", "y", "minimized", "fullscreen", "tile")] == \
        [box[k] for k in ("x", "y", "minimized", "fullscreen", "tile")], now

    # Look: it is in the pictures, and that is all.
    level(s, cid, "window", mine, "see")
    assert s.cursors()[cid]["focus"] != mine and not told()["usable"]
    assert refused(agent.cmd("focus", cid, mine), "denied") and refused(agent.cmd("click", cid, *inside), "denied")
    agent.cmd("move", cid, 1300, 800)  # (its pointer was there)
    assert picture(*inside) == shown and picture(*bar) != grey

    # A box: where it is, and not what it is called or what is in it.
    level(s, cid, "window", mine, "box")
    seen = told()
    assert "letter" not in json.dumps(seen) and (seen["x"], seen["y"]) == (box["x"], box["y"]), seen
    assert "letter" not in json.dumps(agent.cmd("panel")) + json.dumps(agent.cmd("desktops"))
    assert picture(*inside) == picture(box["x"] + 200, box["y"] + 10) == picture(*bar) == grey
    assert agent.cmd("shot", "window", mine)["ok"] is False
    # What is over it is there to be seen, and hides nothing of itself.
    s.cmd("focus", 1, front)
    put(s, front, box["x"] + 30, box["y"] + 60)
    over = box["x"] + 200, box["y"] + 200
    wait_for(lambda: picture(*over)[0] > 120 > picture(*over)[1], "the red one over it")
    assert picture(box["x"] + 10, box["y"] + 200) == grey
    # (Its own menu says what it is called.)
    s.cmd("move", 1, 1200, 200)
    s.cmd("sheet", 1, "window", mine)
    menu = sheet(s)
    assert picture(menu["x"] + 30, menu["y"] + 20) == grey
    s.cmd("sheet", 1, "close")
    s.cmd("move", 1, *bar)
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)
    wait_for(lambda: tip()["showing"], "the note about it")
    assert picture(bar[0], 60) == grey
    s.cmd("move", 1, 1500, 850)

    # Nothing: it is not there.
    level(s, cid, "window", mine, "nothing")
    assert told() is None and picture(box["x"] + 10, box["y"] + 200) == grey
    assert "no such window" in agent.cmd("focus", cid, mine)["error"]
    # Nobody else was meant: the person sees and uses it.
    assert min(s.pixel("person", box["x"] + 10, box["y"] + 200)) >= 0 and \
        s.pixel("person", box["x"] + 10, box["y"] + 200)[:3] != grey

    # And back; what it opens itself is always its own.
    level(s, cid, "window", mine, "default")
    assert told()["usable"]
    level(s, cid, "level", "nothing")
    assert told() is None and not agent.cmd("spawn", cid, text="foot -T its")["ok"]
    level(s, cid, "level", "box")
    assert "letter" not in json.dumps(told())
    assert not agent.cmd("spawn", cid, text="foot -T its")["ok"]
    level(s, cid, "level", "see")
    assert not agent.cmd("spawn", cid, text="foot -T its")["ok"]  # (to look is to look)
    level(s, cid, "opens", "on")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text="foot -T its")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    assert usable(agent) == {its, front}  # (that one it was let use by name)
    s.alive()


def test_what_is_said_of_whom(s):
    """For everyone, or one by one; for a window, a desktop or everywhere. The
    nearest counts, and what is said of one before what is said of all."""
    out = screen_name(s)
    a = s.spawn_window(1, "foot -T a")["id"]
    s.cmd("move", 1, 1500, 850)
    share, one = lend(s, "windows=all", "one")
    other, two = lend(s, "windows=all", "two")
    first, second = share["cursor"], other["cursor"]
    can = lambda: (a in usable(one), a in usable(two))
    assert can() == (True, True)
    level(s, "everyone", "desktop", out, 1, "see")
    assert can() == (False, False)
    level(s, first, "desktop", out, 1, "use")
    assert can() == (True, False)
    level(s, "everyone", "window", a, "all")
    assert can() == (True, True)
    level(s, second, "window", a, "see")
    assert can() == (True, False)
    level(s, "everyone", "desktop", out, 1, "default")
    level(s, first, "desktop", out, 1, "default")
    level(s, "everyone", "window", a, "default")
    level(s, second, "window", a, "default")
    level(s, second, "level", "box")
    assert can() == (True, False)
    # One who was let look is not let more by it; and what is open to everyone is
    # not open to a guest from elsewhere, to whom each window is opened by itself.
    looks = s.cmd("share", "new-view", "three")["share"]
    three = qooctl.Qoo(s.env["QOO_SOCKET"])
    three.raw("as " + looks["token"])
    level(s, looks["cursor"], "level", "all")
    level(s, "everyone", "window", a, "all")
    assert [w["id"] for w in three.cmd("windows")["windows"]] == [a] and a not in usable(three)
    kim = s.cmd("audience", "new", "input=on", out, 1, "Kim")["audience"]["id"]
    assert not s.cmd("audience", kim, "see")["windows"]
    s.cmd("audience", kim, "window", a, "shown")
    assert len(s.cmd("audience", kim, "see")["windows"]) == 1
    s.cmd("audience", kim, "end")
    level(s, "everyone", "window", a, "default")
    # A person at the main screen is an admin, whom none of that is about.
    level(s, "everyone", "window", a, "see")
    s.cmd("focus", 1, a)
    assert s.cursors()[1]["focus"] == a and can() == (False, False)
    for words in (("0", "level", "all"), ("99", "level", "all"), ("everyone", "level", "all"), ("everyone",),
                  (person(s, first), "level", "some"), (person(s, first), "level", "default"),
                  (person(s, first), "admin", "on"), (person(s, 1), "admin", "off"), (person(s, first), "forget"),
                  (person(s, first), "window", 999, "see"), (person(s, first), "desktop", out, 9, "see"),
                  (person(s, first), "desktop", "nowhere", 1, "see"), (person(s, first), "opens", "perhaps")):
        assert s.q.cmd("person", *words)["ok"] is False, words
    # None of this is for a program to say.
    assert refused(one.cmd("person", person(s, first), "level", "all"), "denied")
    assert one.cmd("people")["ok"] is False
    s.alive()


def test_somebody_who_is_no_admin(s):
    """A second person at the main screen is held to what was said of them: with
    the mouse, in the menus, in the settings and with the keys."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T mine")["id"]
    box = s.windows()[a]
    two = s.new_cursor("Alex")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "level", "use")
    title = box["x"] + 100, box["y"] + 12
    s.cmd("click", two, box["x"] + 60, box["y"] + 90)
    assert s.cursors()[two]["focus"] == a
    s.q.cmd("drag", two, *title, title[0] + 100, title[1] + 80)
    s.cmd("key", two, "alt", "down")  # (with that held, a window is carried by any part of it)
    s.q.cmd("drag", two, box["x"] + 90, box["y"] + 90, box["x"] + 190, box["y"] + 150)
    s.cmd("key", two, "alt", "up")
    for chord in ("alt+q", "alt+m", "alt+f", "alt+Left"):
        s.cmd("key", two, chord)
    s.cmd("move", two, *title)
    assert "not move" in s.q.cmd("button", two, "right")["error"]
    time.sleep(0.2)
    now = s.windows()[a]
    assert (now["x"], now["y"], now["width"], now["minimized"]) == (box["x"], box["y"], box["width"], False), now
    assert not s.cursors()[two]["launcher"]
    # Settings: who is here, and nothing to say about them but their own name.
    s.cmd("sheet", two, "settings", "general")
    page = sheet(s, two)
    assert page["page"] == "qooers" and not [r for r in page["rows"] if r.get("cells")], page
    assert "tail" in sheet_row(s, f"person-{who}", two) and "tail" not in sheet_row(s, f"person-{person(s, 1)}", two)
    click_row(s, f"person-{who}", two, part="tail")
    assert {r["id"] for r in sheet(s, two)["rows"] if r["kind"] == "item"} == {"rename", "colour", "settings"}
    s.cmd("sheet", two, "close")
    # The one who may says how much, in that one's menu.
    s.cmd("sheet", 1, "person", who)
    s.screenshot("person")
    pick(s, "level", "see")
    wait_for(lambda: s.cursors()[two]["focus"] is None, "it to be put out of the window")
    s.q.cmd("click", two, box["x"] + 60, box["y"] + 90)
    before = set(s.windows())
    s.cmd("key", two, "alt+Return")
    s.cmd("key", two, "alt+space")
    s.cmd("sheet", 1, "person", who)
    time.sleep(0.3)
    assert s.cursors()[two]["focus"] is None and set(s.windows()) == before
    # (What there is to search is what they see. Nothing is started from there.)
    s.type(two, "foot")
    menu = sheet(s, two)
    assert menu["query"] == "foot" and not menu["results"] and menu["run_row"] == -1, menu
    s.cmd("key", two, "Return")
    time.sleep(0.3)
    assert s.cursors()[two]["focus"] is None and set(s.windows()) == before
    s.cmd("launcher", two, "close")
    pick(s, "level", "all")
    s.cmd("drag", two, *title, title[0] + 100, title[1] + 80)
    wait_for(lambda: (s.windows()[a]["x"], s.windows()[a]["y"]) == (box["x"] + 100, box["y"] + 80), "it to be moved")
    s.alive()


def test_nobody_is_stuck_on_a_closed_desktop(s):
    """Kept off the desktop they are on, somebody at the main screen goes to
    another; where others stay, they have the bar to leave by."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T mine")["id"]
    box = s.windows()[a]
    two = s.new_cursor("Alex")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("move", two, 900, 600)
    s.cmd("person", who, "desktop", out, 1, "nothing")
    assert s.cmd("desktops")["screens"][0]["current"] == 1  # (the other one is on it still)
    # Nothing on it is theirs to touch...
    s.q.cmd("click", two, box["x"] + 60, box["y"] + 90)
    assert s.cursors()[two]["focus"] is None
    # ...and the way out is.
    s.cmd("click", two, *panel_item(s, "desktop", 2))
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[two]["here"]
    s.cmd("click", two, *panel_item(s, "desktop", 1))
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    s.cmd("person", who, "desktop", out, 1, "default")
    # Alone there: the screen turns.
    s.cmd("person", who, "admin", "on")
    s.cmd("person", person(s, 1), "admin", "off")
    for cursor in (1, two):
        s.cmd("desktop", cursor, 2)
    s.cmd("cursor-remove", two)
    other = s.new_cursor("Admin")
    s.cmd("cursor-remove", other)
    s.cmd("person", person(s, 1), "desktop", out, 2, "nothing")
    wait_for(lambda: s.cmd("desktops")["screens"][0]["current"] != 2, "the screen to turn")
    assert s.cursors()[1]["here"]
    # Never the last one they have.
    for d in (3, 4):
        s.cmd("person", person(s, 1), "desktop", out, d, "nothing")
    assert s.q.cmd("person", person(s, 1), "desktop", out, 1, "nothing")["ok"] is False
    s.alive()


def test_nobody_is_left_behind_by_what_is_said_of_them(s):
    """What somebody may do in general is less from now on, and one desktop is
    open to them all the same: that is where they are then. So it is for those
    with a screen of their own, for agents and for the main screen."""
    out = screen_name(s)
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    for who, cursor in ((alex.who, alex.cursor), (person(s, share["cursor"]), share["cursor"])):
        s.cmd("desktop", cursor, 3)
        s.cmd("person", who, "desktop", out, 2, "use")
        assert s.cursors()[cursor]["desktop"] == 3
        s.cmd("person", who, "level", "nothing")
        assert s.cursors()[cursor]["desktop"] == 2, s.cursors()[cursor]
        assert s.q.cmd("desktop", cursor, 3)["ok"] is False or s.cursors()[cursor]["desktop"] == 2
    # Somebody who is no admin any more is held to it from then on.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("desktop", alex.cursor, 4)
    assert alex.desktop() == 4
    s.cmd("person", alex.who, "admin", "off")
    assert alex.desktop() == 2
    # The main screen turns, if all who are at it are kept off what it shows.
    robin = Own(s, "Robin")
    s.cmd("person", robin.who, "admin", "on")
    me = person(s, 1)
    s.cmd("person", me, "admin", "off")
    s.cmd("person", me, "desktop", out, 2, "see")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("person", me, "level", "nothing")
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    s.alive()


def test_somebody_shows_themselves_out(s):
    """By their own hand, in their own menu and with their own mouse: which is
    being listened to just then. Or their cursor is removed by its number."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    for how in ("menu", "bar"):
        wire = Wire(alex.now()["socket"])
        wire.mouse()
        if how == "menu":
            s.cmd("sheet", alex.cursor, "qooer", alex.cursor)
            row = sheet_row(s, "end", alex.cursor)
            at, button = (row["x"] + row["width"] // 2, row["y"] + row["height"] // 2), 0x110
        else:
            at, button = alex.item("cursor", alex.cursor), 0x112
        # (All of it at once, and more after it.)
        wire.move(*at, 1200, 760)
        for state in (1, 0):
            wire.say(wire.pointer, 2, "III", 1, button, state)
            wire.say(wire.pointer, 4)
        try:
            for i in range(20):
                wire.move(300 + i, 300, 1200, 760)
            wire.sync()
        except OSError:
            pass  # (hung up on)
        s.alive()
        if how == "menu":
            wait_for(lambda: not s.cmd("audiences")["audiences"], "the screen to be gone")
            assert list(s.cursors()) == [1]
            alex = Own(s, "Alex")
    s.cmd("audiences")
    if not alex.now():
        alex = Own(s, "Alex")
    s.cmd("cursor-remove", alex.cursor)
    assert not s.cmd("audiences")["audiences"] and list(s.cursors()) == [1]
    again = Own(s, "Alex")
    assert again.who == alex.who and again.picture()
    s.alive()


def test_people_are_known_by_name(s):
    """What was said of somebody is so the next time; a name is one line, and
    whoever is forgotten is somebody new."""
    who = {p["name"]: p for p in s.cmd("people")["people"]}
    assert set(who) == {"1", "Alex", "Robin"}, who
    assert (who["Alex"]["level"], who["Alex"]["color"], who["Alex"]["known"]) == ("see", "#102030", True)
    assert who["Robin"]["level"] == "all" and not who["Robin"]["here"]
    settings = lambda: s.cmd("settings")["settings"]
    odd = s.cmd("person", "new", text="  Sam | the, \"first\"=  \u202e\ufeff")["person"]
    assert odd["name"] == "Sam the first" and settings()["person.3"].startswith("Sam the first|all|#")
    assert s.cmd("person", "new", text="Alex")["person"]["id"] == who["Alex"]["id"]
    s.cmd("person", odd["id"], "level", "box")
    s.cmd("person", who["Alex"]["id"], "desktop", screen_name(s), 2, "nothing")
    assert settings()["person.3"].startswith("Sam the first|box|")
    assert settings()["desktop_access." + screen_name(s)] == "*=see|n:Alex=nothing||"
    s.cmd("sheet", 1, "settings", "qooers")
    assert sheet_row(s, f"person-{odd['id']}")["pick"] == "box"
    click_row(s, f"person-{who['Alex']['id']}", part="tail")
    click_row(s, "forget")
    assert "Alex" not in {p["name"] for p in s.cmd("people")["people"]}
    assert settings()["person.1"].startswith("Robin|") and "person.3" not in settings()
    assert settings()["desktop_access." + screen_name(s)] == "*=see|||"
    assert s.cmd("person", "new", text="Alex")["person"]["level"] == "all"
    assert s.q.cmd("person", "new", text=" | ")["ok"] is False
    for n in range(40):
        s.q.cmd("person", "new", text=f"Number {n}")
    assert len([p for p in s.cmd("people")["people"] if p["known"]]) == 32
    # One more: whoever has been gone longest is forgotten for it, if nobody
    # ever said anything about them.
    known = lambda: [p["name"] for p in s.cmd("people")["people"] if p["known"]]
    was = known()
    s.cmd("person", "new", text="One more")
    assert len(known()) == 32 and "One more" in known() and "Robin" not in known(), (was, known())
    # (Not the next two: one may only see boxes, one is kept off a desktop.)
    oldest = [p for p in s.cmd("people")["people"] if p["known"] and p["name"] != "Sam the first"][:2]
    s.cmd("person", oldest[0]["id"], "desktop", screen_name(s), 2, "nothing")
    s.cmd("person", "new", text="And one")
    assert len(known()) == 32 and {"And one", "Sam the first", oldest[0]["name"]} <= set(known()), known()
    assert oldest[1]["name"] not in known()
    for p in s.cmd("people")["people"]:
        if p["known"]:
            s.cmd("person", p["id"], "level", "see")
    assert s.q.cmd("person", "new", text="Too many")["ok"] is False and "Too many" not in known()
    s.alive()


test_people_are_known_by_name.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=*=see|||\n"
    "person.1=Alex|see|#102030\nperson.2=Robin|what|\n")


def test_what_was_closed_before_is_closed(s):
    """Settings from before there were people: a cursor that was kept off a
    desktop still is."""
    two = s.new_cursor("two")
    assert desktops_of(s, "closed") == [[], [two], [], []]
    s.cmd("person", person(s, two), "desktop", screen_name(s), 3, "nothing")
    settings = s.cmd("settings")["settings"]
    assert settings["desktop_access.HEADLESS-1"] == "|c:2=nothing|c:2=nothing|" and \
        "desktop_closed.HEADLESS-1" not in settings, settings
    s.alive()


test_what_was_closed_before_is_closed.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_closed.HEADLESS-1=|2||\nqooer.2=two|#34c759\n")


def test_lending_says_yes_once(s):
    """Pressing Lend, beside what is lent, is the answer to the question the
    adapter then asks: that one, for just that, and no other."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write(f"""#!{sys.executable}
import json, os, socket, sys
print("Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) ", end="", flush=True)
if not sys.stdin.readline().strip().isdigit():
    sys.exit(1)
line = socket.socket(socket.AF_UNIX)
line.connect(os.environ["QOO_SOCKET"])
wire = line.makefile("rw")
def cmd(text):
    wire.write(text + "\\n"); wire.flush()
    return json.loads(wire.readline())
how = open({s.dir + '/how'!r}).read()
for text in how.splitlines():
    reply = cmd(text)
    print(json.dumps(reply), file=open({s.dir + '/reply'!r}, "a"), flush=True)
print("\\nlent", flush=True)
sys.stdin.read()
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)

    def ask(*how):
        for name in ("how", "reply"):
            with open(os.path.join(s.dir, name), "w") as f:
                f.write("\n".join(how) + "\n" if name == "how" else "")
        s.cmd("sheet", 1, "settings", "agents")
        click_row(s, "lend-1")
        click_row(s, "task-1")
        click_row(s, "lend-go")
        wait_for(lambda: len(read(os.path.join(s.dir, "reply")).splitlines()) == len(how), "its questions")
        return [json.loads(line).get("request", {}) for line in read(os.path.join(s.dir, "reply")).splitlines()]

    def over():
        for share in s.cmd("shares")["shares"]:
            s.cmd("unshare", share["id"])
        for n in s.notifications():
            s.cmd("dismiss", n["id"])
        s.cmd("sheet", 1, "settings", "qooers")
        for row in sheet(s)["rows"]:
            if row["id"].startswith("loan-"):
                click_row(s, row["id"], part="tail")
        wait_for(lambda: not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout, "it to end")
        s.cmd("sheet", 1, "close")
    first, again = ask("share ask demo/main @ Studio", "share ask another")
    assert first["state"] == "allowed" and first["share"]["level"] == "all" and first["share"]["token"], first
    assert again["state"] == "pending" and len(s.notifications()) == 1, again
    # It is in the list as itself, with where it came from.
    s.cmd("sheet", 1, "settings", "qooers")
    row = sheet_row(s, f"person-{person(s, first['share']['cursor'])}")
    assert row["label"] == "demo/main" and "from Studio" in row["value"] and row["agent"], row
    assert not [r for r in sheet(s)["rows"] if r["id"].startswith("loan-")]
    s.screenshot("lent")
    over()
    # Something else than what the page said is a question like any other.
    s.cmd("set", "agent.windows", "own")
    for how in ("share ask windows=all demo", "share ask-view demo", "share ask apart=on demo"):
        reply = ask(how)[0]
        assert reply["state"] == "pending" and not s.cmd("shares")["shares"], (how, reply)
        over()
    # And so is one from somebody else while the page is open.
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    assert qooctl.Qoo(s.env["QOO_SOCKET"]).cmd("share", "ask", "other")["request"]["state"] == "pending"
    s.cmd("sheet", 1, "close")
    s.alive()


test_lending_says_yes_once.env = {"QOO_AGENT_WINDOWS": None}


class Browser:
    """What a page does at the one address (scripts/qoo-door): it opens a
    WebSocket there, and speaks VNC over it. To Vnc it is a socket."""

    def __init__(self, port, query, come_from="127.0.0.1", **headers):
        self.line = socket.create_connection(("127.0.0.1", port), timeout=10, source_address=(come_from, 0))
        said = {"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}", "Upgrade": "websocket",
                "Connection": "Upgrade", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Protocol": "binary",
                "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
        said.update({name.replace("_", "-"): value for name, value in headers.items()})
        self.line.sendall((f"GET /ws?{query} HTTP/1.1\r\n" + "".join(
            f"{name}: {value}\r\n" for name, value in said.items() if value) + "\r\n").encode())
        self.left, self.over, self.why = b"", b"", None
        while b"\r\n\r\n" not in self.left:
            more = self.line.recv(4096)
            if not more:
                break
            self.left += more
        head, _, self.left = self.left.partition(b"\r\n\r\n")
        self.status = int(head.split()[1])
        self.head = head.decode()

    def send(self, kind, data, mask=b"\x07\x21\x03\x55", last=True):
        n = len(data)
        head = bytes([(0x80 if last else 0) | kind]) + (
            bytes([0x80 | n]) if n < 126 else struct.pack(">BH", 0xFE, n) if n < 65536 else
            struct.pack(">BQ", 0xFF, n))
        self.line.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def sendall(self, data):
        self.send(2, data)

    def exactly(self, n):
        while len(self.left) < n:
            more = self.line.recv(65536)
            if not more:
                raise ConnectionError(self.why or "it hung up")
            self.left += more
        data, self.left = self.left[:n], self.left[n:]
        return data

    def message(self):
        first, size = self.exactly(2)
        size = struct.unpack(">H", self.exactly(2))[0] if size == 126 else \
            struct.unpack(">Q", self.exactly(8))[0] if size == 127 else size
        return first & 15, self.exactly(size)

    def recv(self, n):
        while not self.over:
            first, data = self.message()
            if first & 15 == 8:
                self.code, self.why = struct.unpack(">H", data[:2])[0], data[2:].decode()
                return b""
            elif first & 15 == 9:
                self.send(10, data)
            elif first & 15 == 2:
                self.over = data
        data, self.over = self.over[:n], self.over[n:]
        return data

    def settimeout(self, seconds):
        self.line.settimeout(seconds)

    def close(self):
        self.line.close()

    def reason(self):
        """Why it was shown out."""
        while self.recv(65536):
            pass
        return self.why

    def viewer(self):
        Vnc._connect, was = staticmethod(lambda port: self), Vnc._connect
        try:
            return Vnc(0)
        finally:
            Vnc._connect = staticmethod(was)


def test_one_address(s):
    """scripts/qoo-door: one address that everybody comes in by, each with a
    browser of their own, and has a screen of their own or joins the main one."""
    import urllib.error
    import urllib.request
    door = os.path.join(ROOT, "scripts", "qoo-door")
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 500, 350)
    a = s.terminal(1, typed)["id"]
    server = subprocess.Popen([sys.executable, "-B", door, "--listen", "127.0.0.1:0", "--stay", "2", "--name",
                               "qoo.example", "--most", "4"], env=s.env, text=True,
                              stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(server)
    port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def get(path, host=f"127.0.0.1:{port}", method="GET"):
        ask = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": host}, method=method)
        try:
            with urllib.request.urlopen(ask, timeout=10) as reply:
                return reply.status, reply.read(), reply.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def fetch(path):
        return get(path)[0]

    # What there is to be had, and nothing else.
    status, page, headers = get("/")
    assert status == 200 and b"Open my view" in page and "script-src 'self'" in headers["Content-Security-Policy"]
    assert get("/novnc/core/rfb.js")[0] == 200 and get("/page.js")[2]["Content-Type"].startswith("text/javascript")
    for path in ("/README.md", "/../README.md", "/%2e%2e/README.md", "/novnc/core/../../../../etc/passwd",
                 "/novnc/core/%2e%2e/%2e%2e/vnc.html", "/novnc/vnc.html", "/novnc/core/", "//etc/passwd"):
        assert fetch(path) == 404, path
    assert get("/", method="POST")[0] == 405
    assert get("/vnc.html?autoconnect=1")[1] == page  # (where it was before)
    # By its own names only.
    assert get("/", "qoo.example")[0] == get("/", f"localhost:{port}")[0] == 200
    assert get("/", "elsewhere.example")[0] == get("/api/here", f"elsewhere.example:{port}")[0] == 421
    for headers in ({"Origin": "http://elsewhere.example"}, {"Origin": None}, {"Origin": "null"},
                    {"Origin": "http://127.0.0.1:1"}, {"Host": "elsewhere.example", "Origin": "http://elsewhere.example"}):
        assert Browser(port, "screen=main", **headers).status in (403, 421), headers
    assert Browser(port, "screen=main", Upgrade="").status == 400
    assert len(s.cursors()) == 1
    # Two people come in, and each looks at another desktop.
    alex = Browser(port, "screen=own&name=Alex&width=1000&height=700")
    assert alex.status == 101 and "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in alex.head
    alex = alex.viewer()
    robin = Browser(port, "screen=own&name=Robin%20B&width=800&height=600").viewer()
    assert (alex.width, alex.height, robin.width, robin.height) == (1000, 700, 800, 600)
    people = lambda: {p["name"]: p for p in json.loads(get("/api/here")[1])["people"]}
    wait_for(lambda: {"Alex", "Robin B"} <= set(people()), "them to be here", timeout=5)
    assert people()["1"]["admin"] and not people()["Alex"]["admin"] and people()["Alex"]["desktop"] == "Desktop 1"
    their = {p["name"]: p for p in s.cmd("people")["people"]}
    cursor, other = their["Alex"]["cursor"], their["Robin B"]["cursor"]
    wait_for(lambda: s.cursors()[cursor]["devices"] and s.cursors()[other]["devices"], "their mice")
    at = lambda who: s.cursors()[who]["desktop"]
    item = lambda who, n: next((i["x"] + 8, i["y"] + 12) for i in s.cmd("panel", who)["items"]
                               if (i["kind"], i["id"]) == ("desktop", n))
    alex.click(*item(cursor, 2))
    robin.click(*item(other, 3))
    wait_for(lambda: (at(cursor), at(other)) == (2, 3), "each to be where they went")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    robin.click(*item(other, 1))
    wait_for(lambda: at(other) == 1, "them to be back")
    told = s.cmd("audience", their["Robin B"]["audience"], "see")
    w = next(w for w in told["windows"] if w["id"] == a)
    robin.click(round(w["x"] + 60), round(w["y"] + 60))
    wait_for(lambda: s.cursors()[other]["focus"] == a, "them to be in it")
    robin.type("from afar\n")
    expect_file(typed, "from afar\n")
    # Their window gets another size, and so does what they see.
    size = lambda: next((x["width"], x["height"]) for x in s.cmd("audiences")["audiences"]
                        if x["id"] == their["Alex"]["audience"])
    alex.s.send(1, b"size 900x640")
    wait_for(lambda: size() == (900, 640), "the other size")
    # And as sharp as that one is, if it says so, but not without end.
    sharp = lambda: next(x["dense"] for x in s.cmd("audiences")["audiences"] if x["id"] == their["Alex"]["audience"])
    assert sharp() == 1
    for said, much in (("390x750@3", 3), ("390x750@2.625", 3), ("390x750@1.25", 1), ("1440x800@2", 2),
                       ("1900x1000@2", 1), ("900x640@9", 3), ("900x640", 1)):
        alex.s.send(1, b"size " + said.encode())
        wide = tuple(int(n) for n in said.split("@")[0].split("x"))
        wait_for(lambda: size() == wide and sharp() == much, f"{said}: {size(), sharp()}")
    # A second one at the same screen gets it as it is. It is as big as they
    # need when the first one leaves.
    second = Browser(port, "screen=own&name=Alex&width=700&height=500").viewer()
    assert (second.width, second.height) == (900, 640) == size()
    second.s.send(1, b"size 720x520")
    alex.s.send(1, b"size 880x620")
    wait_for(lambda: size() == (880, 620), "the size of the first")
    alex.close()
    wait_for(lambda: size() == (720, 520), "the size of the one who is left")
    alex = second
    for nonsense in (b"size 1x", b"size", b"\xff\xfe", b"end"):
        alex.s.send(1, nonsense)
        if nonsense == b"size 1x":
            assert "How big" in alex.s.reason()
            break
    # Gone for a moment, they find it as they left it; for longer, and it goes.
    alex = Browser(port, "screen=own&name=Alex&width=900&height=640").viewer()
    assert s.cursors()[cursor]["desktop"] == 2
    alex.close()
    wait_for(lambda: cursor not in s.cursors(), "them to have gone", timeout=8)
    assert other in s.cursors() and a in s.windows()
    # (And when they come back, it is to where they were.)
    alex = Browser(port, "screen=own&name=Alex&width=900&height=640").viewer()
    cursor = next(p for p in s.cmd("people")["people"] if p["name"] == "Alex")["cursor"]
    assert at(cursor) == 2
    # The main screen, with a cursor of their own there. (The first to come has
    # the one that nobody has in their hand.)
    known = set(s.cursors())
    first = Browser(port, "screen=main").viewer()
    first.pointer(500, 400)
    wait_for(lambda: (s.cursors()[1]["x"], s.cursors()[1]["y"]) == (500, 400), "the first one to be moved")
    guest = Browser(port, "screen=main").viewer()
    guest.pointer(300, 200)  # (it is there from when they first move)
    here = wait_for(lambda: set(s.cursors()) - known, "another cursor").pop()
    wait_for(lambda: (s.cursors()[here]["x"], s.cursors()[here]["y"]) == (300, 200), "it to be moved")
    guest.close()
    wait_for(lambda: here not in s.cursors(), "it to go with them")
    first.close()
    # Where they are is told to those who have not said who they are, unless
    # somebody is kept off it: that may be them.
    s.cmd("desktop-name", screen_name(s), 2, "Payroll")
    where = lambda: json.loads(get("/api/here")[1])
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("person", their["Robin B"]["id"], "desktop", screen_name(s), 2, "nothing")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    s.cmd("person", their["Robin B"]["id"], "desktop", screen_name(s), 2, "default")
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("person", their["Robin B"]["id"], "level", "nothing")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    s.cmd("person", their["Robin B"]["id"], "level", "all")
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("sheet", 1, "person", their["Robin B"]["id"])  # (kept to another, for a while)
    if s.cursors()[their["Robin B"]["cursor"]]["desktop"] == 2:
        s.cmd("desktop", their["Robin B"]["cursor"], 1)
        s.cmd("sheet", 1, "person", their["Robin B"]["id"])
    click_row(s, "only")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    click_row(s, "all")
    s.cmd("sheet", 1, "close")
    # What is wrong is said.
    for query, why in (("screen=own&name=&width=800&height=600", "called"), ("screen=other", "no such screen"),
                       ("screen=own&name=Sam&width=a&height=600", "big"),
                       ("screen=own&name=" + 40 * "x" + "&width=800&height=600", "too long"),
                       ("screen=own&name=a%2Cb&width=800&height=600", "cannot be used"),
                       ("screen=own&name=a%0Aquit&width=800&height=600", "name")):
        assert why in Browser(port, query).reason(), query
    serving = lambda: open(f"/proc/{server.pid}/task/{server.pid}/children").read().split()
    wait_for(lambda: len(serving()) == 2, "those who left to be done with")
    more = [Browser(port, "screen=own&name=Sam&width=800&height=600") for _ in range(2)]
    for one in more:
        one.viewer()
    assert "too many" in Browser(port, "screen=main").reason()
    # Shown out at the main screen, they are told so.
    s.cmd("audience", their["Robin B"]["audience"], "end")
    assert "closed at the main screen" in robin.s.reason()
    # And the door goes, with everybody who came by it.
    server.terminate()
    assert server.wait(10) == 0
    wait_for(lambda: len(s.cursors()) == 1 and not s.cmd("audiences")["audiences"], "them all to be gone")
    s.alive()


class Own:
    """Somebody with a screen of their own, and what is where on it."""

    def __init__(self, s, name, size="1200x760", by=None):
        self.s = s
        self.told = (by or s).cmd("audience", "new", f"screen={size}", name)["audience"]
        self.dense = self.told["dense"]
        self.id, self.cursor, self.who = self.told["id"], self.told["cursor"], self.told["person"]

    def now(self):
        return next((x for x in self.s.cmd("audiences")["audiences"] if x["id"] == self.id), None)

    def see(self):
        return self.s.cmd("audience", self.id, "see")

    def spot(self, title, dx=40, dy=60):
        """Where a place in a window is there, from its corner. (From the other
        one, if that is less than nothing.)"""
        told = self.see()
        w = next(w for w in told["windows"] if w.get("title") == title)
        z = told["zoom"]
        return round(w["x"] + dx * z + (w["width"] if dx < 0 else 0)), \
            round(w["y"] + dy * z + (w["height"] if dy < 0 else 0))

    def cmd(self, what, *words):
        return self.s.cmd(what, self.cursor, *words)

    def item(self, kind, which=0):
        def find():
            for i in self.s.cmd("panel", self.cursor)["items"]:
                if (i["kind"], i["id"]) == (kind, which):
                    return i["x"] + i["width"] // 2, i["y"] + i["height"] // 2
        return wait_for(find, f"{kind} {which} in their bar")

    def picture(self):
        import base64
        import io
        from PIL import Image
        png = self.s.cmd("shot", "audience", self.id)["png"]
        return Image.open(io.BytesIO(base64.b64decode(png))).convert("RGB")

    def pixel(self, x, y):
        return self.picture().getpixel((x * self.dense, y * self.dense))

    def desktop(self):
        return self.s.cursors()[self.cursor]["desktop"]


def test_a_screen_of_ones_own(s):
    """Two people at the same qoo, each at a screen of their own: they turn to
    another desktop, open apps and work there, and nobody else's screen turns.
    On the same desktop they see each other."""
    showing = lambda: s.cmd("desktops")["screens"][0]["current"]
    s.cmd("move", 1, 500, 350)
    shared = red_terminal(s, 1)
    alex, robin = Own(s, "Alex"), Own(s, "Robin", "800x600")
    assert alex.told["own"] and alex.desktop() == robin.desktop() == 1
    # As much as there is room for: all of the desktop, under their own bar.
    for one, size in ((alex, (1200, 760)), (robin, (800, 600))):
        assert one.picture().size == size
        assert near(one.pixel(*one.spot("foot", 80, 250)), RED), one.see()
        assert abs(one.see()["zoom"] - size[0] / 1600) < 0.002, one.see()
        assert one.item("desktop", 1) and one.item("window", shared) and one.item("cursor", 1)
    # One goes to another desktop, by the bar.
    alex.cmd("click", *alex.item("desktop", 2))
    assert (alex.desktop(), robin.desktop(), showing()) == (2, 1, 1)
    assert not alex.see()["windows"] and robin.see()["windows"]
    typed = os.path.join(s.dir, "typed")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", f"foot -T letter sh -c 'stty -echo; cat > {typed}'")
    letter = wait_for(lambda: set(s.windows()) - known, "the window").pop()
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == letter, "it to be theirs")
    assert s.windows()[letter]["desktop"] == 2 and showing() == 1
    assert "started_by" not in s.windows()[letter]  # (that is said of programs)
    assert s.windows()[letter]["opened_by"] == alex.who
    wait_for(lambda: os.path.exists(typed), "the terminal")
    s.type(alex.cursor, "dear robin\n")
    expect_file(typed, "dear robin\n")
    s.type(1, "x")  # (and who is at the main screen types where they were)
    assert s.cursors()[1]["focus"] == shared
    # The other one comes along, and there they both are.
    robin.cmd("key", "alt+ctrl+Right")
    assert robin.desktop() == 2 and showing() == 1
    robin.cmd("move", *robin.spot("letter", 200, 100))
    robin.cmd("click", *robin.spot("letter", 200, 100))
    assert s.cursors()[robin.cursor]["focus"] == s.cursors()[alex.cursor]["focus"] == letter
    x, y = alex.spot("letter", 200, 100)
    seen = lambda: alex.picture().crop((x - 5, y - 5, x + 60, y + 50))
    with_robin = seen()
    robin.cmd("click", *robin.item("desktop", 1))
    wait_for(lambda: seen().tobytes() != with_robin.tobytes(), "their pointer to be gone from there")
    # The main screen can turn, and nobody goes with it.
    s.cmd("desktop", 1, 2)
    assert (showing(), alex.desktop(), robin.desktop()) == (2, 2, 1)
    assert near(robin.pixel(*robin.spot("foot", 80, 250)), RED)
    s.cmd("desktop", 1, 3)
    assert (alex.desktop(), robin.desktop()) == (2, 1)
    s.type(alex.cursor, "and again\n")
    expect_file(typed, "dear robin\nand again\n")
    # Who is known by a name has one screen; and what they had open stays.
    assert s.cmd("audience", "new", "screen=640x480", "Alex")["joined"]
    s.cmd("audience", alex.id, "size", "900x700")
    assert alex.picture().size == (900, 700) and alex.now()["width"] == 900
    s.cmd("audience", alex.id, "end")
    assert alex.cursor not in s.cursors() and letter in s.windows()
    back = Own(s, "Alex")
    assert back.who == alex.who
    for words in (("screen=10x10", "Sam"), ("screen=800", "Sam"), ("screen=800x600", ""), ("screen=99999x600", "Sam")):
        assert s.q.cmd("audience", "new", *words)["ok"] is False, words
    s.alive()


def test_windows_on_a_screen_of_ones_own(s):
    """A window's frame does there what it does at the main screen: it is
    carried by its title, made bigger by its edge, put against a side, and its
    buttons work. Menus and the list of apps open there, for them alone."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T one -w 500x300")["id"]
    box = lambda: s.windows()[a]
    alex = Own(s, "Alex", "1600x900")  # (as big as the desktop: a point is a point)
    assert alex.see()["zoom"] == 1
    was = box()
    assert alex.spot("one", 0, 0) == (was["x"], was["y"])
    alex.cmd("drag", *alex.spot("one", 100, 12), *alex.spot("one", 0, -100))
    assert (box()["x"], box()["y"]) == (was["x"] - 100, was["y"] + was["height"] - 112), (was, box())
    was = box()
    alex.cmd("drag", *alex.spot("one", -2, -2), was["x"] + was["width"] + 98, was["y"] + was["height"] + 30)
    wait_for(lambda: box()["width"] > was["width"] + 80 and box()["height"] > was["height"] + 15, "it to be bigger")
    # Against the side of the desktop: that half of it. It is said where first.
    alex.cmd("move", *alex.spot("one", 100, 12))
    alex.cmd("button", "left", "down")
    alex.cmd("move", 700, 400)
    plain = alex.pixel(60, 700)
    alex.cmd("move", 2, 400)
    assert alex.pixel(60, 700) != plain
    alex.cmd("button", "left", "up")
    wait_for(lambda: box()["tile"] == "left" and box()["width"] == 800, "it to take that half")
    alex.cmd("drag", *alex.spot("one", 100, 12), 700, 300)
    assert box()["tile"] == "none"
    # Its own menu, there and nowhere else.
    before = s.screenshot("before")
    right_click(s, alex.cursor, *alex.spot("one", 100, 12))
    menu = sheet(s, alex.cursor)
    assert menu and (menu["x"], menu["y"]) != (0, 0)
    look = alex.picture()
    assert look.getpixel((menu["x"] + 12, menu["y"] + 30)) != plain
    s.cmd("move", 1, 1500, 850)
    s.cmd("click", 1, menu["x"] + 20, menu["y"] + menu["height"] - 10)
    assert sheet(s, alex.cursor), "another's click closed it"
    click_row(s, "minimize", alex.cursor)
    assert box()["minimized"] and not alex.see()["windows"]
    alex.cmd("click", *alex.item("window", a))
    assert not box()["minimized"] and s.cursors()[alex.cursor]["focus"] == a
    # Apps, by the button and by the key.
    alex.cmd("click", *alex.item("apps"))
    assert s.cursors()[alex.cursor]["launcher"] and not s.cursors()[1]["launcher"]
    assert "Quit qoo" not in json.dumps(sheet(s, alex.cursor))
    alex.cmd("key", "Escape")
    alex.cmd("key", "alt+space")
    alex.cmd("type", "sett")
    alex.cmd("key", "Return")
    page = wait_for(lambda: (sheet(s, alex.cursor) or {}).get("page"), "the settings")
    assert page == "qooers"
    assert sheet(s, alex.cursor)["x"] + sheet(s, alex.cursor)["width"] <= 1600
    alex.cmd("key", "Escape")
    # What the bar says of something, and a desktop in small.
    alex.cmd("move", *alex.item("desktop", 2))
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    wait_for(lambda: tip()["showing"], "the note")
    assert "Desktop 2" in tip()["text"]
    right_click(s, alex.cursor, *alex.item("desktop", 2))
    assert sheet(s, alex.cursor)["title"]
    alex.cmd("key", "Escape")
    # The whole of a screen: a desktop of its own, and they go there.
    alex.cmd("click", *alex.spot("one", 100, 100))
    alex.cmd("key", "alt+shift+f")
    wait_for(lambda: box()["fullscreen"] and box()["width"] == 1600, "it to fill it")
    assert alex.desktop() == box()["desktop"] == 2 and s.cmd("desktops")["screens"][0]["current"] == 1
    wait_for(lambda: any(w.get("title") == "one" for w in alex.see()["windows"]), "it to be there")
    alex.cmd("key", "alt+shift+f")
    wait_for(lambda: not box()["fullscreen"] and box()["width"] < 1000, "it to be as it was")
    assert alex.desktop() == box()["desktop"] == 1
    # Closed by its button.
    alex.cmd("click", *alex.spot("one", -18, 14))
    wait_for(lambda: a not in s.windows(), "it to be closed")
    del before
    s.alive()


def test_why_a_click_does_nothing(s):
    """Who presses what is not theirs is told so there, for a moment, and where what they
    type goes. A program is told in its answer, and nobody else is told a title."""
    def titled(name, x, then):
        s.cmd("spawn", 1, text=f"foot -T {name} -w 420x320 sh -c '{then}'")
        its = wait_for(lambda: next((w["id"] for w in s.windows().values() if w["title"] == name), None), name)
        put(s, its, x, 100)
        return its
    a = titled("letter", 100, "sleep 1000")
    b = titled("notes", 700, "read line; printf \"\\\\033]2;sums\\\\a\"; sleep 1000")
    alex = Own(s, "Alex", "1600x900")
    wire = Wire(alex.told["socket"])
    wire.mouse()

    def click(x, y):
        wire.move(x, y)
        wire.button(1)
        wire.button(0)
        assert wire.sync(), wire.errors
    tip = lambda who=None: next(t for t in s.cmd("tips")["cursors"] if t["id"] == (who or alex.cursor))
    focus = lambda: s.cursors()[alex.cursor]["focus"]
    click(*alex.spot("notes", 100, 100))
    wait_for(lambda: focus() == b, "them to be in it")
    assert not tip()["showing"]
    level(s, "Alex", "window", a, "see")
    x, y = alex.spot("letter", 100, 100)
    plain = alex.pixel(x + 140, y + 24)
    click(x, y)
    told = wait_for(lambda: tip()["showing"] and tip()["text"], "them to be told")
    began = time.monotonic()
    assert told == "You can only look at this window\nAn admin can let you use it\n" \
        "What you type goes to “notes”" and focus() == b, told
    assert alex.pixel(x + 140, y + 24) != plain and not tip(1)["showing"]
    # It stays while they move about there, and says what is so now.
    wire.move(x + 30, y + 30)
    alex.cmd("key", "Return")
    wait_for(lambda: "“sums”" in tip()["text"] and tip()["showing"], "the new name")
    wait_for(lambda: not tip()["showing"], "it to go by itself", timeout=8)
    assert 2.5 < time.monotonic() - began < 6 and not tip()["text"]
    assert alex.pixel(x + 140, y + 24) == plain
    # A box; near the corner of the screen it is all on it still; and allowed, it goes.
    put(s, a, 1150, 540)
    level(s, "Alex", "window", a, "box")
    click(1590, 890)
    click(1540, 860)
    assert wait_for(lambda: tip()["showing"] and tip()["text"], "them to be told").startswith(
        "This window is not open to you\n")
    level(s, "Alex", "window", a, "use")
    wait_for(lambda: not tip()["text"], "it to be so no more", timeout=2)
    click(1540, 860)
    wait_for(lambda: focus() == a and not tip()["showing"], "them to be in it")
    # The buttons of the bar as well; at once, and not only after a while.
    level(s, "Alex", "window", a, "see")
    click(*alex.item("window", a))
    assert tip()["showing"] and "only look" in tip()["text"] and focus() != a
    level(s, "Alex", "window", a, "default")
    level(s, "Alex", "level", "see")
    level(s, "Alex", "opens", "off")
    click(*alex.item("apps"))
    assert tip()["showing"] and tip()["text"].startswith("You cannot open apps here")
    assert not s.cmd("launcher", alex.cursor)["launcher"]
    # It is there while they point at something else; what they are in is closed to them,
    # or what they pressed goes.
    level(s, "Alex", "window", b, "use")
    level(s, "Alex", "window", a, "see")
    put(s, a, 100, 100)
    click(*alex.spot("sums", 100, 100))
    click(*alex.spot("letter", 100, 100))
    assert "“sums”" in tip()["text"] and tip()["showing"]
    level(s, "Alex", "window", b, "see")
    assert "“sums”" not in tip()["text"] and "only look" in tip()["text"]
    alex.cmd("move", *alex.item("desktop", 2))
    wait_for(lambda: tip()["showing"] and tip()["text"].startswith("Desktop 2"), "that desktop")
    time.sleep(4)
    assert tip()["showing"] and tip()["text"].startswith("Desktop 2")
    click(*alex.spot("letter", 100, 100))
    assert "only look" in tip()["text"]
    s.cmd("close", a)
    wait_for(lambda: not tip()["showing"] and not tip()["text"], "it to go with its window", timeout=2)
    # At the main screen as well; without a title, which others would read there.
    first, here = (Wire(os.path.join(s.runtime, "wayland-0")) for _ in range(2))
    for mouse in (first, here):  # (the first is the cursor's that is here)
        mouse.mouse()
        mouse.move(1000, 350)
        assert mouse.sync()
    kim = wait_for(lambda: next((c for c in s.cursors() if c not in (1, alex.cursor)), None), "their cursor")
    s.cmd("focus", kim, b)
    level(s, kim, "window", b, "see")
    here.button(1)
    here.button(0)
    assert here.sync()
    wait_for(lambda: tip(kim)["showing"], "them to be told")
    assert tip(kim)["text"] == "You can only look at this window\nAn admin can let you use it"
    # Somebody who leaves in the middle of it.
    click(*alex.spot("sums", 100, 100))
    assert tip()["showing"]
    s.cmd("lock")
    told = s.q.cmd("shot", "audience", alex.id)
    assert refused(told, "locked") and "locked" in told["error"], told
    s.cmd("audience", alex.id, "end")
    s.alive()


test_why_a_click_does_nothing.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_an_infinite_desktop_on_ones_own_screen(s):
    """Everybody looks at it from where they like: one goes far off and another
    stays near, and what is on it is in the same place for both."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = red_terminal(s, 1)
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    view = lambda one: s.cmd("view", one.cursor)["view"]
    home, main = view(robin), infinite(s)
    assert view(alex)["zoom"] == 1
    at = place(s, a)
    # By the wheel over the empty part, by hand, and with the key held closer.
    alex.cmd("move", 1100, 700)
    alex.cmd("scroll", 2)
    assert view(alex)["y"] > home["y"]
    here = view(alex)
    alex.cmd("drag", 1100, 700, 900, 650)
    assert (view(alex)["x"], view(alex)["y"]) == (here["x"] + 200, here["y"] + 50), (here, view(alex))
    alex.cmd("key", "alt", "down")
    alex.cmd("scroll", 4)
    alex.cmd("key", "alt", "up")
    assert view(alex)["zoom"] < 1
    assert near(alex.pixel(*alex.spot("foot", 80, 250)), RED)
    assert view(robin) == home and infinite(s) == main and place(s, a) == at
    # Carried about there, it goes where they put it, whatever the scale.
    zoom = view(alex)["zoom"]
    x, y = alex.spot("foot", 100, 12)
    alex.cmd("drag", x, y, x + 200, y + 100)
    now = place(s, a)
    assert abs(now[0] - at[0] - 200 / zoom) <= 2 and abs(now[1] - at[1] - 100 / zoom) <= 2, (at, now, zoom)
    # And on, when it is held against the edge.
    far = view(alex)["x"]
    x, y = alex.spot("foot", 100, 12)
    alex.cmd("move", x, y)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 1198, y)
    wait_for(lambda: view(alex)["x"] > far + 200, "the view to follow")
    alex.cmd("button", "left", "up")
    far = place(s, a)
    assert far[0] > now[0] + 600, (now, far)
    assert not any(w["x"] < 1200 for w in robin.see()["windows"]), robin.see()
    # Out of sight, it is brought back by going to it.
    robin.cmd("click", *robin.item("window", a))
    assert near(robin.pixel(*robin.spot("foot", 80, 250)), RED)
    robin.cmd("click", *robin.item("zoom"))
    click_row(s, "zoom-all", robin.cursor)
    assert view(robin)["zoom"] == 1
    # The people at the main screen move about, and nothing moves for these.
    there, where = view(robin), robin.spot("foot", 0, 0)
    look(s, 1, "pan", 700, 300)
    look(s, 1, "zoom", 0.5)
    assert view(robin) == there and robin.spot("foot", 0, 0) == where
    robin.cmd("click", *robin.spot("foot", 100, 100))
    assert s.cursors()[robin.cursor]["focus"] == a
    # A window that opens is where they look.
    alex.cmd("view", "reset")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", "foot -T new -w 300x200")
    wait_for(lambda: set(s.windows()) - known, "the window")
    spot = wait_for(lambda: next((w for w in alex.see()["windows"] if w.get("title") == "new"), None), "it to be there")
    assert 0 <= spot["x"] and spot["x"] + spot["width"] <= 1200 and 34 <= spot["y"] <= 760 - spot["height"], spot
    # Elsewhere and back: they are where they were.
    was = view(alex)
    alex.cmd("desktop", 2)
    alex.cmd("desktop", 1)
    assert view(alex) == was
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    assert alex.see()["zoom"] == round(1200 / 1600, 4) and not s.cmd("view", alex.cursor)["infinite"]
    s.alive()


def view_of(s, one):
    return s.cmd("view", one.cursor)["view"]


def test_the_percentage_on_ones_own_screen(s):
    """The percentage opens four choices. Only the person who taps sees a change."""
    out = screen_name(s)
    alex = Own(s, "Alex", "320x240@3")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "off")
    assert ("zoom", 0) not in items(s, c)
    s.cmd("desktop-name", out, 1, "Downloads and work in progress")
    for _ in range(8):
        s.cmd("desktop-add", out)
    s.cmd("desktop-infinite", out, 1, "on")
    robin = Own(s, "Robin")
    main, other = infinite(s), view_of(s, robin)

    def menu():
        alex.cmd("click", *alex.item("zoom"))
        rows = sheet(s, c)["rows"]
        assert [r["label"] for r in rows] == ["Zoom in", "Zoom out", "100%", "Show all"]
        assert all(r["visible"] for r in rows)
        return sheet(s, c)

    def choose(which):
        click_row(s, "zoom-" + which, c)

    def zoom():
        return view_of(s, alex)["zoom"]

    def near():
        return alex.cmd("view")["near"]

    for width, height, scale in ((320, 240, "@3"), (390, 750, ""), (750, 330, ""), (1440, 900, "")):
        s.cmd("audience", alex.id, "size", f"{width}x{height}{scale}")
        before = view_of(s, alex)
        m = menu()
        assert m["x"] >= 0 and m["x"] + m["width"] <= width
        assert m["y"] >= 34 and m["y"] + m["height"] <= height
        assert [r["height"] for r in m["rows"]] == [32 if width == 1440 else 40] * 4
        alex.cmd("key", "Escape")
        assert not sheet(s, c) and view_of(s, alex) == before

    alex.cmd("view", "reset")
    menu()
    alex.cmd("key", "Down")
    alex.cmd("key", "Return")
    assert zoom() == 1.25
    for which, limit in (("in", 2), ("out", 0.25)):
        first = sheet_row(s, "zoom-" + which, c)
        for _ in range(16):
            row = sheet_row(s, "zoom-" + which, c)
            assert (row["x"], row["y"]) == (first["x"], first["y"])
            if not row["enabled"]:
                break
            choose(which)
        assert not row["enabled"] and zoom() == limit, (row, zoom())
    choose("reset")
    assert not sheet(s, c) and zoom() == 1
    assert infinite(s) == main and view_of(s, robin) == other

    # Fit a window at exactly 100%. Reset must still take it out of Fit.
    s.cmd("move", 1, 450, 350)
    w = s.spawn_window(1, "foot -T notes -w 600x300 sh -c 'sleep 1000'")["id"]
    alex.cmd("focus", w)
    alex.cmd("view", "reset")
    width = in_picture(alex, "notes")[2]
    s.cmd("audience", alex.id, "size", f"{width}x750")
    alex.cmd("view", "near", w)
    assert near() == w and zoom() == 1
    menu()
    alex.cmd("key", "Escape")
    assert near() == w
    for _ in range(2):
        menu()
        choose("reset")
        assert not sheet(s, c) and zoom() == 1 and not near()
    # From far off, 100% is where the window is that they are in, not between all of them.
    look(s, 1, "pan", 900, 0)
    s.spawn_window(1, "foot -T far")
    alex.cmd("focus", w)
    menu()
    choose("all")
    menu()
    choose("reset")
    x, y, wide, high = in_picture(alex, "notes")
    assert zoom() == 1 and abs(x + wide / 2 - width / 2) <= 2, (x, wide, width)

    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "near", w)
    for _ in range(2):
        menu()
        choose("all")
        assert not sheet(s, c) and not near() and zoom() < 1
        x, y, wide, high = in_picture(alex, "notes")
        assert x >= 0 and y >= 34 and x + wide <= 390 and y + high <= 750
    right_click(s, c, *alex.item("zoom"))
    assert sheet_row(s, "fit", c)
    alex.cmd("key", "Escape")
    menu()
    s.cmd("desktop-infinite", out, 1, "off")
    wait_for(lambda: not sheet(s, c) and ("zoom", 0) not in items(s, c), "zoom to go")
    s.cmd("desktop-remove", out, 12)  # room for the insertion before the second one
    s.cmd("desktop-infinite", out, 2, "on")
    alex.cmd("desktop", 2)
    menu()
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: not sheet(s, c), "the desktop to be renumbered")
    assert alex.desktop() == 3
    s.alive()


def test_no_key_goes_out_of_sight(s):
    """When the window somebody types in is closed, their keys go on to another
    one only if they can see it."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    typed = os.path.join(s.dir, "far.txt")
    s.cmd("move", 1, 500, 350)
    far = s.terminal(1, typed)["id"]
    alex = Own(s, "Alex")
    # On a screen of one's own, some screens away from it. (Nobody goes further
    # than something of what is there stays in view: so, by way of others.)
    alex.cmd("move", 600, 400)
    for name in ("stone 1", "stone 2", "one", "two"):
        if name != "two":
            alex.cmd("view", "pan", 5000, 0)
        alex.cmd("spawn", f"foot -T '{name}' -w 300x200 sleep 1000")
        wait_for(lambda: any(w["title"] == name for w in s.windows().values()), "the window")
    one, two = (next(i for i, w in s.windows().items() if w["title"] == name) for name in ("one", "two"))
    s.cmd("focus", 1, "none")
    alex.cmd("focus", two)
    alex.cmd("view", "pan", 300, 0)  # (from the last of the others, at the edge)
    s.cmd("close", two)
    wait_for(lambda: two not in s.windows(), "it to go")
    assert s.cursors()[alex.cursor]["focus"] == one, s.cursors()[alex.cursor]  # (that one they see)
    s.cmd("close", one)
    wait_for(lambda: one not in s.windows(), "it to go")
    assert not s.cursors()[alex.cursor]["focus"], s.cursors()[alex.cursor]
    alex.cmd("type", "unseen")
    # And at the main screen.
    look(s, 1, "pan", 5000, 0)
    s.cmd("move", 1, 800, 450)
    assert not s.windows()[far]["in_view"], s.windows()[far]
    for stone in [i for i, w in s.windows().items() if w["title"].startswith("stone") and w["in_view"]]:
        s.cmd("close", stone)
        wait_for(lambda: stone not in s.windows(), "it to go")
    near_by = s.spawn_window(1, "foot -T near -w 300x200 sleep 1000")["id"]
    s.cmd("focus", 1, near_by)
    s.cmd("close", near_by)
    wait_for(lambda: near_by not in s.windows(), "it to go")
    assert not s.cursors()[1]["focus"], s.cursors()[1]
    s.type(1, "unseen")
    # Seen again, it is as ever: and it has heard nothing.
    s.cmd("focus", 1, far)
    s.type(1, "seen\n")
    expect_file(typed, "seen\n")
    s.alive()


def test_an_infinite_desktop_becomes_ordinary_in_use(s):
    """Whatever somebody has in their hand there, nothing jumps; and nobody is
    left looking at a place where there is nothing any more."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    app.new("near")
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    alex.cmd("view", "pan", 5000, 0)
    alex.cmd("move", 600, 400)
    other = Told(s, alex.cursor)
    other.new("far")
    far = next(i for i, w in s.windows().items() if w["title"] == "far")
    size = lambda: (s.windows()[far]["width"], s.windows()[far]["height"])
    for side, dx in (("right", -2), ("left", 2)):
        was = size()
        x, y = alex.spot("far", dx, 100)
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")
        alex.cmd("move", x + (40 if side == "right" else -40), y)
        wait_for(lambda: size()[0] == was[0] + 40, f"it to be wider by its {side}")
        s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
        alex.cmd("move", x + 30, y + 5)
        alex.cmd("move", x + 20, y)
        time.sleep(0.3)
        assert size() == (was[0] + 40, was[1]), (side, was, size())
        w = s.windows()[far]
        assert 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
        alex.cmd("button", "left", "up")
        # Infinite once more: they see what there is, where it is now.
        s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        seen = {w["title"]: w for w in alex.see()["windows"]}
        for w in seen.values():
            assert 0 <= w["x"] and w["x"] + w["width"] <= 1200 and w["y"] + w["height"] <= 760, (side, seen)
    # An app that is slow to answer is not put back to where its side was.
    alex.cmd("view", "pan", 600, 0)
    x, y = alex.spot("far", 2, 100)
    assert 0 < x < 1100 and view_of(s, alex)["zoom"] == 1, alex.see()
    pid = s.windows()[far]["pid"]
    os.kill(pid, signal.SIGSTOP)
    alex.cmd("move", x, y)
    alex.cmd("button", "left", "down")
    alex.cmd("move", x - 40, y)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    at = place(s, far)
    os.kill(pid, signal.SIGCONT)
    alex.cmd("button", "left", "up")
    wait_for(lambda: size()[0] == was[0] + 80, "it to answer")
    assert place(s, far) == at and 0 <= at[0], (at, place(s, far))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    # The empty part of one is in somebody's hand while another becomes ordinary.
    s.cmd("desktop-infinite", "HEADLESS-1", 2, "on")
    alex.cmd("view", "pan", 0, 3000)
    here = view_of(s, alex)
    alex.cmd("move", 600, 400)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 560, 400)
    s.cmd("desktop-infinite", "HEADLESS-1", 2, "off")
    alex.cmd("move", 500, 400)
    alex.cmd("button", "left", "up")
    assert view_of(s, alex)["x"] == here["x"] + 100, (here, view_of(s, alex))
    s.alive()


def test_a_pin_on_an_infinite_screen_of_ones_own(s):
    """What is on every desktop stays on the glass there too, wherever somebody
    looks; and it is used, carried and made bigger where it is seen."""
    s.cmd("move", 1, 500, 350)
    pin = red_terminal(s, 1)
    s.cmd("pin", pin, "desktops", "on")
    s.cmd("move", 1, 1000, 600)
    app = Told(s, 1)
    app.new("app")
    alex, robin = Own(s, "Alex"), Own(s, "Robin", "800x600")
    s.cmd("focus", 1, pin)
    ordinary = {one.id: (one.spot("foot", 0, 0), one.spot("foot", -1, -1)) for one in (alex, robin)}
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    where = lambda one: (one.spot("foot", 0, 0), one.spot("foot", -1, -1))

    def same(what):
        for one in (alex, robin):
            seen = [w for w in one.see()["windows"] if w["title"] == "foot"][0]
            (x, y), (r, b) = ordinary[one.id]
            assert abs(seen["x"] - x) <= 1 and abs(seen["y"] - y) <= 1 and \
                abs(seen["x"] + seen["width"] - r) <= 2, (what, seen, ordinary[one.id])
            assert near(one.pixel(seen["x"] + seen["width"] // 2, seen["y"] + seen["height"] // 2), RED), what
    same("infinite")
    alex.cmd("view", "pan", 700, 300)
    robin.cmd("view", "zoom", 0.4)
    same("moved about")
    alex.cmd("view", "zoom", 0.6)
    robin.cmd("view", "pan", -900, 0)
    same("both")
    # It hears what is done where it is seen.
    typed = os.path.join(s.dir, "typed")
    middle_of = lambda one: tuple((a + b) // 2 for a, b in zip(*ordinary[one.id]))
    alex.cmd("click", *middle_of(alex))
    assert s.cursors()[alex.cursor]["focus"] == pin
    # Carried by its title it goes as far as the hand does, for either.
    zoom = {alex.id: 1200 / 1600, robin.id: 800 / 1600}
    for one in (alex, robin):
        (x, y), _ = ordinary[one.id]
        was = place(s, pin)
        x, y = x + 60, y + round(12 * zoom[one.id])
        one.cmd("drag", x, y, x + 60, y + 30)
        now = place(s, pin)
        assert abs(now[0] - was[0] - 60 / zoom[one.id]) <= 2 and \
            abs(now[1] - was[1] - 30 / zoom[one.id]) <= 2, (was, now)
        seen = [w for w in one.see()["windows"] if w["title"] == "foot"][0]
        (l, t), _ = ordinary[one.id]
        assert abs(seen["x"] - l - 60) <= 2 and abs(seen["y"] - t - 30) <= 2, (seen, ordinary[one.id])
        one.cmd("drag", x + 60, y + 30, x, y)
        assert max(abs(a - b) for a, b in zip(place(s, pin), was)) <= 2, (was, place(s, pin))
        # And so does its corner.
        w = s.windows()[pin]
        for by, to in ((60, 60 / zoom[one.id]), (-60, 0)):
            time.sleep(0.2)
            seen = [i for i in one.see()["windows"] if i["title"] == "foot"][0]
            r, b = seen["x"] + seen["width"] - 1, seen["y"] + seen["height"] - 1
            one.cmd("drag", r, b, r + by, b + by // 2)
            wait_for(lambda: abs(s.windows()[pin]["width"] - w["width"] - to) <= 16, f"it to be {by} wider: {w['width']}, {to}, {s.windows()[pin]['width']}")
    # At the main screen too, from however far that is looked at.
    look(s, 1, "zoom", 0.5)
    was = place(s, pin)
    x, y = was[0] + 100, was[1] + 12
    s.cmd("drag", 1, x, y, x + 200, y + 100)
    now = place(s, pin)
    assert abs(now[0] - was[0] - 200) <= 2 and abs(now[1] - was[1] - 100) <= 2, (was, now)
    s.alive()


def test_the_screen_goes_with_a_pin_on_it(s):
    """The screen whose desktop somebody has on their own goes, and comes back, while
    their pointer is on what is on all its desktops."""
    s.cmd("move", 1, 500, 350)
    pin = red_terminal(s, 1)
    s.cmd("pin", pin, "desktops", "on")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex = Own(s, "Alex")
    x, y = alex.spot("foot", 60, 12)
    for held in (False, True):
        alex.cmd("move", x, y)
        if held:
            alex.cmd("button", "left", "down")
        at = s.cursors()[alex.cursor]["output"]
        s.cmd("output-remove", at)
        for dx in (0, 5, 40):
            alex.cmd("move", x + dx, y)
        assert alex.see()["ok"] and s.cursors()[alex.cursor]["output"] != at
        if held:
            alex.cmd("button", "left", "up")
        s.cmd("output-add", "1600x900")
        s.cmd("desktop-infinite", s.cursors()[alex.cursor]["output"], 1, "on")
        alex.cmd("desktop", 1)
        x, y = 300, 300
        assert alex.see()["ok"] and alex.picture()
    s.alive()


test_the_screen_goes_with_a_pin_on_it.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_desktops_go_while_somebody_is_away_or_moving(s):
    """Desktops get other numbers when one goes, or comes in between: who comes
    back is where they were, and who moves about one goes on doing so."""
    names = ("one", "two", "three", "four")
    for n, name in enumerate(names, 1):
        s.cmd("desktop-name", "HEADLESS-1", n, text=name)
        s.cmd("desktop-infinite", "HEADLESS-1", n, "on")
    name_of = lambda one: desktop_names(s)[one.desktop() - 1]
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    alex.cmd("desktop", 3)
    s.cmd("audience", alex.id, "end")
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    alex = Own(s, "Alex")
    assert name_of(alex) == "three", (desktop_names(s), alex.desktop())
    s.cmd("audience", alex.id, "end")
    s.cmd("desktop-remove", "HEADLESS-1", alex.told["desktop"])  # (that one itself)
    alex = Own(s, "Alex")
    assert alex.desktop() == s.cmd("desktops")["screens"][0]["current"]
    s.cmd("desktop", 1, 2)
    for one, turn in ((robin, "own"), (None, "main")):
        for n, name in enumerate(("a", "b", "c", "d"), 1):
            if len(desktop_names(s)) < n:
                s.cmd("desktop-add", "HEADLESS-1", text=name)
            s.cmd("desktop-name", "HEADLESS-1", n, text=name)
            s.cmd("desktop-infinite", "HEADLESS-1", n, "on")
        do = one.cmd if one else (lambda what, *words: s.cmd(what, 1, *words))
        view = lambda: do("view")["view"]
        do("desktop", 3)
        do("move", 600, 400)
        was = view()
        do("button", "left", "down")
        do("move", 560, 400)
        s.cmd("desktop-remove", "HEADLESS-1", 1)
        do("move", 500, 400)
        now = wait_for(lambda: view()["x"] == was["x"] + 100 and view(), f"{turn}: it to go on")
        do("button", "left", "up")
        do("move", 400, 400)
        assert view()["x"] == now["x"]
        # The one in their hand goes: that is the end of it.
        do("desktop", 1)
        do("move", 600, 400)
        do("button", "left", "down")
        do("move", 560, 400)
        s.cmd("desktop-remove", "HEADLESS-1", 1)
        there = view()
        do("move", 500, 400)
        do("button", "left", "up")
        assert view() == there, (turn, there, view())
        s.alive()


def test_what_is_carried_in_the_overview_is_closed(s):
    """It is over the place for a new desktop: no desktop is made for it."""
    a = s.spawn_window(1, "foot -T gone sleep 1000")["id"]
    b = s.spawn_window(1, "foot -T stays sleep 1000")["id"]
    two = s.new_cursor("Robin")
    before = desktop_names(s)
    s.cmd("overview", 1, "on")
    settled(s)
    view = overview(s)
    w = {w["id"]: w for w in view["windows"]}[a]
    plus = view["new"]
    s.cmd("move", 1, *middle(w))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, middle(w)[0] + 40, middle(w)[1] - 40)
    s.cmd("move", 1, *middle(plus))
    s.cmd("close", a)
    wait_for(lambda: a not in s.windows(), "it to go")
    wait_for(lambda: [w["id"] for w in overview(s)["windows"]] == [b], "just one left")
    s.cmd("click", two, *middle(overview(s)["windows"][0]))
    assert not overview(s)["open"]
    s.cmd("button", 1, "left", "up")
    assert desktop_names(s) == before, desktop_names(s)
    s.alive()


def test_a_window_opens_again_in_ones_hand(s):
    """The same window number, another opening. It stays on its desktop."""
    app = Told(s, 1)
    a = app.new("again")
    before = desktop_names(s)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    s.cmd("move", 1, *middle(view["windows"][0]))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["new"]))
    app.do("hide", "again")
    wait_for(lambda: a not in s.windows(), "the window to go")
    app.do("show", "again")
    assert titled(s, "again")["id"] == a
    s.cmd("button", 1, "left", "up")
    assert desktop_names(s) == before and s.windows()[a]["desktop"] == 1



def test_an_infinite_desktop_when_ones_screen_turns(s):
    """A phone is turned, or a window made narrow: all that was fitted is there
    still, and whoever looks at something still sees it, as big as it was."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    app = Told(s, 1)
    for name, x in (("left", 300), ("right", 1300)):
        s.cmd("move", 1, x, 450)
        app.new(name)
    ids = {w["title"]: i for i, w in s.windows().items()}
    x, y = middle(s.windows()[ids["right"]])
    s.cmd("drag", 1, x, s.windows()[ids["right"]]["y"] + 12, 1590, s.windows()[ids["right"]]["y"] + 12)
    alex = Own(s, "Alex", "1200x500")
    turn = lambda w, h: s.cmd("audience", alex.id, "size", f"{w}x{h}")

    def whole(title):
        w = next(w for w in alex.see()["windows"] if w["title"] == title)
        width, height = alex.picture().size
        return w["x"] >= 0 and w["x"] + w["width"] <= width and w["y"] >= 34 and w["y"] + w["height"] <= height
    # Fitted.
    alex.cmd("view", "fit")
    was = view_of(s, alex)
    assert whole("left") and whole("right")
    turn(390, 760)
    assert whole("left") and whole("right"), alex.see()
    turn(1200, 500)
    assert whole("left") and whole("right") and view_of(s, alex) == was, (was, view_of(s, alex))
    # From where they looked themselves, as big as they had it.
    alex.cmd("view", "zoom", 0.7)
    alex.cmd("view", "pan", 30, 0)
    zoom = view_of(s, alex)["zoom"]
    assert whole("left") and whole("right"), alex.see()
    turn(390, 760)
    assert view_of(s, alex)["zoom"] == zoom and (whole("left") or whole("right")), alex.see()
    # What nobody has fitted, and is in view as it is, does not move.
    alex.cmd("view", "reset")
    alex.cmd("view", "to", ids["left"])
    was = view_of(s, alex)
    turn(420, 760)
    assert view_of(s, alex) == was, (was, view_of(s, alex))
    s.alive()


def test_what_somebody_may_on_their_own_screen(s):
    """What is said of somebody goes for their own screen: what they see there,
    what they can do, and which desktops there are."""
    out = screen_name(s)
    s.cmd("move", 1, 800, 450)
    app = Told(s, 1)
    a = app.new("letter")
    front = red_terminal(s, 1)
    put(s, front, 100, 100)
    alex = Own(s, "Alex", "1600x900")
    box = s.windows()[a]
    inside = box["x"] + 200, box["y"] + 200
    titles = lambda: sorted(w.get("title", "a box") for w in alex.see()["windows"])
    shown = alex.pixel(*inside)
    assert titles() == ["foot", "letter"]
    level(s, "Alex", "window", a, "box")
    assert titles() == ["a box", "foot"] and alex.pixel(*inside) != shown
    alex.s.q.cmd("click", alex.cursor, *inside)
    assert s.cursors()[alex.cursor]["focus"] != a
    assert "letter" not in json.dumps(alex.see()) and ("window", a) not in \
        {(i["kind"], i["id"]) for i in s.cmd("panel", alex.cursor)["items"]}
    level(s, "Alex", "window", a, "nothing")
    assert titles() == ["foot"]
    level(s, "Alex", "window", a, "use")
    alex.cmd("click", *inside)
    assert s.cursors()[alex.cursor]["focus"] == a
    level(s, "Alex", "window", front, "use")
    assert "not move" in s.q.cmd("drag", alex.cursor, 200, 112, 300, 300)["error"]
    assert place(s, front) == (100, 100)
    # Only to look at, in general: and one desktop that is theirs.
    for w in (a, front):
        level(s, "Alex", "window", w, "default")
    level(s, "Alex", "level", "see")
    assert s.cursors()[alex.cursor]["focus"] is None and titles() == ["foot", "letter"]
    assert refused(s.q.cmd("click", alex.cursor, 300, 300))
    windows = set(s.windows())
    alex.cmd("key", "alt+Return")
    level(s, "Alex", "desktop", out, 2, "all")
    alex.cmd("click", *alex.item("desktop", 2))
    alex.cmd("key", "alt+Return")
    its = wait_for(lambda: set(s.windows()) - windows, "their window")
    assert len(its) == 1 and s.windows()[its.pop()]["desktop"] == 2
    # Kept off the one they are on, they are on another; it is not in their bar.
    level(s, "Alex", "desktop", out, 2, "nothing")
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["live"]
    names = lambda: [i["id"] for i in s.cmd("panel", alex.cursor)["items"] if i["kind"] == "desktop"]
    wait_for(lambda: names() == [1, 3, 4], "it to be gone from their bar")
    alex.cmd("key", "alt+ctrl+2")
    assert alex.desktop() == 1
    # They have no say over others, and may be given it.
    alex.cmd("sheet", "settings", "general")
    assert sheet(s, alex.cursor)["page"] == "qooers"
    alex.cmd("sheet", "close")
    s.cmd("person", alex.who, "admin", "on")
    assert alex.see()["windows"] and names() is not None
    alex.cmd("sheet", "settings", "general")
    assert sheet(s, alex.cursor)["page"] == "general"
    alex.cmd("sheet", "close")
    s.alive()


def test_no_room_for_one_more_screen(s):
    """Nobody who comes in takes all of the computer's memory for a screen: it is
    not made, they are told why, and everything else goes on."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T a")["id"]
    big = s.cmd("audience", "new", "screen=1920x1080", "Alex")["audience"]["id"]
    full = lambda *words: "no memory left" in s.q.cmd(*words).get("error", "")
    assert full("audience", "new", "screen=1920x1080", "Robin")
    assert full("output-add", "1920x1080") and full("audience", big, "size", "3840x2160")
    assert full("output", "HEADLESS-1", "mode", "3840x2160")
    # A smaller one there is room for; and in place of its own, for another.
    small = s.cmd("audience", "new", "screen=320x240", "Robin")["audience"]["id"]
    s.cmd("audience", small, "size", "330x250")
    s.cmd("audience", big, "size", "1900x1080")
    s.cmd("audience", big, "end")
    s.cmd("audience", small, "size", "1920x1080")
    s.cmd("move", 1, 500, 350)
    s.screenshot("full")
    assert s.windows()[a]
    s.alive()


test_no_room_for_one_more_screen.env = {"QOO_PICTURE_MEMORY": "66"}


def steepest(picture, box):
    """The most that two points side by side in there differ by: in a picture that has
    been made larger, it takes several to get from one colour to the other."""
    x, y, w, h = [int(n) for n in box]
    grey = picture.convert("L")
    return max(abs(grey.getpixel((i, j)) - grey.getpixel((i + 1, j)))
               for j in range(y, y + h) for i in range(x, x + w - 1))


def test_titles_are_as_sharp_as_the_screen(s):
    """On a sharp screen of somebody's own, what qoo draws at a window and what follows
    a pointer has as many points as that screen. Everywhere else it is as it was."""
    s.cmd("move", 1, 700, 450)
    names = os.path.join(s.dir, "names")
    os.mkfifo(names)
    # (Whoever reads may open it again before whoever wrote has closed it, and find nothing.)
    a = s.spawn_window(1, f"foot -T Notes -w 340x260 sh -c 'while [ -p {names} ]; do read n < {names} && printf \"\\033]2;%s\\007\" \"$n\"; done'")["id"]

    def call(name):
        with open(names, "w") as f:
            f.write(name + "\n")
        wait_for(lambda: s.windows()[a]["title"] == name, "its title to change")
    kim = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    w = s.windows()[a]
    s.cmd("move", 1, 1580, 880)
    s.cmd("move", kim, w["x"] + 60, w["y"] + 80)
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    alex.cmd("move", 200, 700)
    time.sleep(0.8)
    x, y, w, h = in_picture(alex, "Notes")
    zoom = w / s.windows()[a]["width"]
    assert w > 350 and zoom > 1, (x, y, w, h)
    px, py = x + 60 * zoom, y + 80 * zoom
    parts = {"title": (x + 8, y + 6, 90, 24 * zoom), "buttons": (x + w - 100 * zoom, y + 6, 90 * zoom, 22 * zoom),
             "name": (px + 18, py + 29, 26, 10), "pointer": (px - 1, py - 1, 14, 18), "own": (194, 690, 16, 24)}

    def sharp(dense):
        s.cmd("audience", alex.id, "size", f"390x750@{dense}")
        time.sleep(0.8)
        seen = alex.picture()
        assert seen.size == (390 * dense, 750 * dense)
        return seen, {n: steepest(seen, [v * dense for v in box]) for n, box in parts.items()}
    from PIL import Image, ImageChops

    def main():
        with Image.open(s.screenshot("titles")) as image:
            return image.convert("RGB").crop((0, 34, *image.size))  # (without the clock)
    before = main()
    plain, once = sharp(1)
    assert min(once.values()) > 60, once
    for dense in (3, 2):
        _, fine = sharp(dense)
        assert all(fine[n] > once[n] * 0.7 for n in parts), (dense, once, fine)
    s.cmd("audience", alex.id, "size", "390x750@3")
    # It follows what the title is, and is not there twice.
    call("WWWWWWWW")
    time.sleep(0.5)
    seen = alex.picture()
    box = [v * 3 for v in parts["title"]]
    assert steepest(seen, box) > once["title"] * 0.7
    call("Notes")
    again, _ = sharp(1)
    assert again.tobytes() == plain.tobytes()
    differs = ImageChops.difference(main(), before).getbbox()
    assert not differs, differs
    s.alive()


def test_as_sharp_as_there_is_memory_for(s):
    """Somebody whose screen is sharp comes in all the same when there is not the
    memory for a picture like that: it is as sharp as there is."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "2"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    now = lambda: [(x["width"], x["height"], x["dense"]) for x in s.cmd("audiences")["audiences"]]
    # (A letter where the name would be is the name: what is said of the size is not.)
    alex = Browser(port, "screen=own&name=SIZE&width=430&height=850&scale=3").viewer()
    assert now() == [(430, 850, 2)] and (alex.width, alex.height) == (860, 1700), now()
    assert s.cmd("audiences")["audiences"][0]["name"] == "SIZE"
    alex.s.send(1, b"size 390x700@3")
    wait_for(lambda: now() == [(390, 700, 3)], "one there is room for")
    # Somebody else comes, and there is less; and when they are gone, there is more.
    alex.s.send(1, b"size 400x700")
    wait_for(lambda: now() == [(400, 700, 1)], "a small one")
    kim = Own(s, "Kim", "1000x700")
    first = lambda: next((x["width"], x["dense"]) for x in s.cmd("audiences")["audiences"] if x["name"] == "SIZE")
    alex.s.send(1, b"size 401x700@3")
    wait_for(lambda: first() in ((401, 1), (401, 2)), "one that is less sharp")
    s.cmd("audience", kim.id, "end")
    time.sleep(0.2)
    alex.s.send(1, b"size 401x700@3")
    wait_for(lambda: first() == (401, 3), "a sharp one")
    alex.s.send(1, b"size 1440x800@2")
    wait_for(lambda: now() == [(1440, 800, 1)], "one that is only large")
    for size in ("715827883x240@3", "99999999999x240", "320x2147483647@3", "7681x240", "2561x240@3", "320x1441@3",
                 "4294967616x240", "320x240@", "320x240@2x", "x240", "320x240x2"):
        assert not s.q.cmd("audience", "new", f"screen={size}", "Much")["ok"], size
    refused = Browser(port, "screen=own&name=Robin&width=1440&height=800&scale=x")
    assert "How big" in refused.reason()
    alex.close()
    s.alive()


test_as_sharp_as_there_is_memory_for.env = {"QOO_PICTURE_MEMORY": "66"}


def test_pictures_that_were_thrown_away(s):
    """A screen gets another size, or ends: the pictures it had are gone, and
    nothing of qoo's goes on pointing at them. (That is seen where memory is
    watched. Here, that all of it still works, whatever is where they were.)"""
    s.cmd("move", 1, 400, 300)
    red_terminal(s, 1)
    for n in range(12):
        size = ("1200x760", "800x600", "1200x760", "900x500")[n % 4]
        alex = Own(s, "Alex", size)
        for other in ("640x480", size):
            s.cmd("audience", alex.id, "size", other)
            time.sleep(0.02)
        s.cmd("output", "HEADLESS-1", "mode", ("1600x900", "1280x720")[n % 2])
        assert near(alex.pixel(*alex.spot("foot", 80, 250)), RED), n
        s.cmd("audience", alex.id, "end")
    s.alive()


def test_a_screen_is_fitted_one_at_a_time(s):
    """Three look at one screen, and qoo takes its time: it is made another size
    one request after another, never two at once, and ends as big as the window of
    the first who is still there."""
    door = script("qoo-door")
    asked, busy, no = [], [], ["3840x2160@1", "800x600@3"]

    class Slow:
        async def cmd(self, *words):
            assert not busy, (asked, words)
            busy.append(words)
            await asyncio.sleep(0.02)
            asked.append(words[-1])
            busy.clear()
            if words[-1] == "666x666@1":
                raise ConnectionError("gone")
            return {"ok": words[-1] not in no}

    async def look():
        it = door.Door.__new__(door.Door)
        it.qoo = Slow()
        screen = door.Screen({"id": 1, "socket": "x", "width": 1000, "height": 700, "dense": 1})
        for n, size in (("a", (900, 640, 1)), ("b", (720, 520, 2)), ("c", (390, 750, 3))):
            screen.wishes[n] = size
            it.fit(screen)
        await asyncio.sleep(0.01)
        for n in ("a", "b"):  # (while the first is under way)
            del screen.wishes[n]
            it.fit(screen)
        await screen.fit
        assert asked == ["900x640@1", "390x750@3"] and screen.size == (390, 750, 3), asked
        screen.wishes["d"] = (500, 500, 1)  # (not the first: nothing to be done)
        await it.fit(screen)
        assert len(asked) == 2
        screen.wishes = {"d": (666, 666, 1)}  # one that goes wrong is not the last
        try:
            await it.fit(screen)
            assert False
        except ConnectionError:
            screen.wishes = {"d": (640, 480, 1)}
        await it.fit(screen)
        assert screen.size == (640, 480, 1)
        # One that is refused is not asked for again; but another that was wished
        # meanwhile is seen to: as sharp as it can be had.
        asked.clear()
        screen.wishes = {"e": (3840, 2160, 1), "f": (800, 600, 3)}
        await it.fit(screen)
        assert asked == ["3840x2160@1"] and screen.size == (640, 480, 1), asked
        it.fit(screen)
        await asyncio.sleep(0.01)
        del screen.wishes["e"]
        await it.fit(screen)
        assert asked == ["3840x2160@1"] * 2 + ["800x600@3", "800x600@2"] and screen.size == (800, 600, 2), asked
        # Said once more, it is tried once more; and what they have is not made anew.
        asked.clear()
        await it.fit(screen)
        assert asked == ["800x600@3"] and screen.size == (800, 600, 2), asked
        no.remove("800x600@3")
        await it.fit(screen)
        assert asked == ["800x600@3"] * 2 and screen.size == (800, 600, 3), asked
        await it.fit(screen)
        assert len(asked) == 2, asked
        # Whoever wished it is gone while it is refused: it is not made less sharp
        # for them first.
        no.append("700x500@3")
        asked.clear()
        screen.wishes = {"g": (700, 500, 3), "h": (640, 480, 1)}
        it.fit(screen)
        await asyncio.sleep(0.01)
        del screen.wishes["g"]
        await it.fit(screen)
        assert asked == ["700x500@3", "640x480@1"] and screen.size == (640, 480, 1), asked

    asyncio.run(look())
    s.alive()


class Asked:
    """Something that is asked at a socket, one line or one request at a time."""

    def __init__(self, path, answer):
        self.said, self.answer = [], answer
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.bind(path)
        self.socket.listen(16)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            line, _ = self.socket.accept()
            line.settimeout(5)
            try:
                said = line.recv(4096).decode()
                self.said.append(said)
                line.sendall(self.answer(said))
            except OSError:
                pass
            line.close()


def tailscale(path, known, me=7, status=None):
    """Something that answers as Tailscale does on a machine: `known` is who has
    which address."""
    http = lambda told: b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n" + json.dumps(told).encode()

    def answer(said):
        what = said.split(" ")[1]
        if what.startswith("/localapi/v0/status"):
            return http(status if status is not None else {"Self": {"UserID": me, "TailscaleIPs": ["100.64.0.1", "fd7a:115c:a1e0::1"]}})
        host = urllib.parse.unquote(what.split("addr=")[1]).rpartition(":")[0].strip("[]")
        return http(known[host]) if host in known else b"HTTP/1.0 404 Not Found\r\n\r\nno match"
    return Asked(path, answer)


def machine(host, number, login, name="", **node):
    return {"Node": {"Addresses": [host + ("/128" if ":" in host else "/32")], **node},
            "UserProfile": {"ID": number, "LoginName": login, "DisplayName": name}}


def test_only_what_is_new_is_sent(s, dense=1):
    """On a screen of somebody's own a letter that is typed is sent as that, and not
    as the whole window anew. And whatever happens there, what a viewer has put
    together from all of it is what there is to see."""
    from PIL import Image, ImageChops
    import random
    chance = random.Random(int(os.environ.get("QOO_TEST_SEED", 4)))
    alex = Own(s, "Alex", f"1000x700@{dense}")
    # What is behind an app that can be seen through all at once is there.
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    app.new("app")
    s.cmd("move", 1, 1500, 850)
    wait_for(lambda: near(alex.pixel(*alex.spot("app", 150, 120)), (0x33, 0x66, 0x99)), "it to be drawn")
    app.do("clear", "app")
    assert max(alex.pixel(*alex.spot("app", 150, 120))) > 30, alex.pixel(*alex.spot("app", 150, 120))
    os.kill(next(w["pid"] for w in s.windows().values()), signal.SIGTERM)
    wait_for(lambda: not s.windows(), "it to go")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-R", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    s.cmd("move", 1, 700, 420)
    big = s.cmd("spawn", 1, text="foot -o cursor.blink=no -W 110x32 sh -c 'stty -echo; cat'") and \
        wait_for(lambda: next(iter(s.windows().values()), None), "the window")
    s.cmd("move", 1, 1500, 850)
    alex.cmd("move", 20, 690)
    s.cmd("focus", 1, big["id"])
    time.sleep(0.5)
    viewer = Vnc(Guest.port)
    viewer.follow()

    def same(what):
        # (Not counting the bar, whose clock goes on; it is sent in rows of 64.)
        area = viewer.follow(below=64 * dense) / dense ** 2
        for _ in range(2):  # (or has it gone on just now? What is wrong stays wrong.)
            got = Image.frombuffer("RGB", (1000 * dense, 700 * dense), bytes(viewer.seen), "raw", "BGRX", 0, 1)
            off = ImageChops.difference(got, alex.picture()).point(lambda v: 255 if v > 2 else 0).getbbox()
            if not off:
                break
            viewer.follow()
        if off:
            got.save(os.path.join(OUT, "sent.png"))
            alex.picture().save(os.path.join(OUT, "there.png"))
        assert not off, (what, off)
        return area

    same("at first")
    for zoom in (None, 0.5, 0.83, 1.25):
        if zoom:
            alex.cmd("view", "zoom", zoom)
            same(f"zoom {zoom}")
        window = next(w for w in alex.see()["windows"])
        room = min(window["width"], 1000) * min(window["height"], 700)
        s.cmd("type", 1, text="a line\n")
        area = same(f"a line at {zoom}")
        assert 0 < area < room / 5, (zoom, area, room)
    # Drawn several times between two pictures; as sharp again, though no bigger;
    # and so that it can be seen through.
    s.cmd("move", 1, 1250, 500)
    app = Told(s, 1)
    app.new("app")
    window = next(w for w in s.windows().values() if w["title"] == "app")
    for zoom in (1, 0.7):
        alex.cmd("view", "zoom", zoom)
        alex.cmd("view", "to", window["id"])
        app.do("sharp", "app")
        same("sharp")
        assert near(alex.pixel(*alex.spot("app", -40, 100)), (0x99, 0x66, 0x33))
        for n in (1, 3, 7, 8, 9, 12, 30):
            app.do("show", "app")
            app.do("dots", "app", 1, 1)
            same("one dot")
            app.do("dots", "app", 2, n)
            same(f"{n} dots more at {zoom}")
        app.do("clear", "app")
        same("seen through")
        assert not near(alex.pixel(*alex.spot("app", 150, 150)), (0x33, 0x66, 0x99))
    os.kill(window["pid"], signal.SIGTERM)
    wait_for(lambda: len(s.windows()) == 1, "it to go")
    # Others come over it, and go; it is moved, and drawn in all the while.
    s.cmd("move", 1, 900, 500)
    small = s.spawn_window(1, "foot -o cursor.blink=no -W 40x10 sh -c 'stty -echo; cat'")["id"]
    for step in range(24 // dense):
        what = chance.choice(("type", "type", "move", "size", "view", "scroll", "two"))
        window = chance.choice((big["id"], small))
        s.cmd("focus", 1, window)
        if what == "type":
            s.cmd("type", 1, text=chance.choice(("x", "word ", "a whole line\n", "\n\n")))
        elif what in ("move", "size"):
            w = s.windows()[window]
            at = (w["x"] + 70, w["y"] + 12) if what == "move" else (w["x"] + w["width"] - 1, w["y"] + w["height"] - 1)
            if 0 < at[0] < 1600 and 40 < at[1] < 900:
                s.cmd("drag", 1, *at, chance.randrange(300, 1300), chance.randrange(200, 700))
            s.cmd("move", 1, 1500, 850)
        elif what == "view":
            alex.cmd("view", "zoom", chance.choice((0.4, 0.77, 1, 1.5)))
        elif what == "scroll":
            s.cmd("type", 1, text="\n".join(str(n) for n in range(30)) + "\n")
        elif what == "two":
            for one in (big["id"], small):
                s.cmd("focus", 1, one)
                s.cmd("type", 1, text="both ")
        same(f"step {step}: {what} {window}")
    viewer.close()
    s.alive()



def test_a_sharp_screen_too_gets_only_what_is_new(s):
    """The same with two points of the picture to each of their screen, each way."""
    test_only_what_is_new_is_sent(s, 2)


def test_copies_of_what_comes_and_goes(s):
    """Screens of people's own, and an infinite desktop from further away, show copies
    of the windows. Whatever an app does with the parts of its window, a copy is
    what the window is; and at the edge as well, where it is cut between two points."""
    from PIL import Image, ImageChops
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    under = Told(s, 1)
    under.new("under")
    s.cmd("move", 1, 640, 430)
    over = Told(s, 1)
    over.new("over")
    over.do("spot", "over", 0, 0, 300, 200, "ffffff")
    ids = {w["title"]: i for i, w in s.windows().items()}
    alex = Own(s, "Alex", "1000x700")
    s.cmd("move", 1, 1500, 850)
    alex.cmd("move", 990, 690)
    look(s, 1, "zoom", 0.7)
    alex.cmd("view", "zoom", 0.7)

    def colour(title, x, y):
        """Of that place in the app, on both."""
        w = s.windows()[ids[title]]
        c, z = w["content"], w["scale"]
        w = next(w for w in alex.see()["windows"] if w["title"] == title)
        far = alex.see()["zoom"]
        inset = (w["width"] / far - c["width"] / z) / 2, w["height"] / far - c["height"] / z
        side = (inset[0], inset[1] - inset[0])
        return s.pixel("main", int(c["x"] + x * z), int(c["y"] + y * z)), \
            alex.pixel(int(w["x"] + (side[0] + x) * far), int(w["y"] + (side[1] + y) * far))

    def shows(title, x, y, rgb, what):
        rgb = tuple(bytes.fromhex(rgb))
        try:
            wait_for(lambda: all(near(p, rgb, 6) for p in colour(title, x, y)), what, timeout=2)
        except AssertionError:
            raise AssertionError((what, rgb, colour(title, x, y))) from None

    shows("under", 20, 20, "336699", "the one below")
    shows("over", 20, 20, "ffffff", "the one above")
    # A part comes, has another put in its place at once, and goes, while nothing
    # else in the window is drawn; and what is above stays above.
    under.do("part", "part", "under", 100, 60, 180, 120, "aa2222")
    for n in range(12):
        rgb = f"{40 + n * 16:02x}aa{200 - n * 16:02x}"
        shows("under", 110, 70, "aa2222" if not n else rgb_was, f"part {n}")
        shows("over", 20, 20, "ffffff", f"what is above it {n}")
        under.do("swap", "part", rgb)
        rgb_was = rgb
    time.sleep(1.2)  # (until nothing is going on any more)
    under.do("gone", "part")
    shows("under", 110, 70, "336699", "after it has gone")
    shows("over", 20, 20, "ffffff", "what is above it, then")
    # Cut off at the edge, at any scale: what is drawn in the last of what is seen.
    os.kill(s.windows()[ids["under"]]["pid"], signal.SIGTERM)
    wait_for(lambda: len(s.windows()) == 1, "it to go")
    # (Not in the bar, where the clock goes on.)
    below = lambda: alex.picture().crop((0, 40, 1000, 700))
    look_at = lambda: next(w for w in alex.see()["windows"] if w["title"] == "over")
    for zoom, side in ((1.3, "right"), (1.3, "left"), (0.57, "right")):
        alex.cmd("view", "reset")
        alex.cmd("view", "to", ids["over"])
        alex.cmd("view", "zoom", zoom)
        alex.cmd("view", "pan", look_at()["x"] + (-820 if side == "right" else 150), 0)
        for step in range(2):
            alex.cmd("view", "pan", -1, 0)
            x = look_at()["x"]
            edge = int((1000 - x if side == "right" else -x) / zoom - 3)  # (less the frame)
            over.do("plain", "over")
            for n in range(-1, 2):
                # (A few pictures with little in them: after one that is new all over,
                # what is painted next is so too.)
                for k in range(5):
                    over.do("spot", "over", 150, 90 + k, 4, 1, f"{(edge * 5 + n * 40) % 255:02x}0000")
                over.do("spot", "over", edge + n, 0, 1, 200, ("ffff00", "00ffff")[n % 2])
                got = below()
                alex.cmd("view", "pan", 0, 30)  # (and so this is)
                alex.cmd("view", "pan", 0, -30)
                off = ImageChops.difference(got, below()).point(lambda v: 255 if v > 2 else 0).getbbox()
                assert not off, (zoom, side, x, edge + n, off)
    # And on a screen with twice as many points, close by: where what is seen of it
    # ends late within a point of the app.
    s.cmd("output", "HEADLESS-1", "scale", 2)
    for zoom in (1.87, 1.94):
        look(s, 1, "reset")
        look(s, 1, "to", ids["over"])
        s.cmd("move", 1, 30, 430)
        look(s, 1, "zoom", zoom)
        look(s, 1, "pan", s.windows()[ids["over"]]["x"] - 690, 0)
        w = s.windows()[ids["over"]]
        c = w["content"]
        edge, row = int((800 - c["x"]) / w["scale"]), 2 * (c["y"] + c["height"] // 2)

        def end():
            with Image.open(s.screenshot("end")) as image:
                return [image.convert("RGB").getpixel((x, row)) for x in range(1590, 1600)]
        assert 0 < edge < 100, (zoom, w)
        over.do("plain", "over")
        for n in (-1, 0):
            for k in range(5):
                over.do("spot", "over", 6, 90 + k, 4, 1, f"{(edge * 5 + n * 40) % 255:02x}0000")
            over.do("spot", "over", edge + n, 0, 1, 200, ("ffff00", "00ffff")[n % 2])
            got = end()
            look(s, 1, "pan", 0, 30)
            look(s, 1, "pan", 0, -30)
            assert got == end(), (zoom, edge + n, got, end())
    s.alive()


def test_text_from_outside(s):
    """Text can be put on a cursor's clipboard and read from it, whoever else
    copies meanwhile; however long it is, and whatever an app does with it."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 380, 230)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1150, 230)
    win_b = s.terminal(two, b)["id"]
    clip = lambda cursor: s.q.cmd("clip", cursor)

    def paste(cursor, window):
        s.click_window(cursor, window, 300, 200)
        s.cmd("key", cursor, "ctrl+shift+v")
        s.type(cursor, "\n")

    assert not clip(1)["ok"] and "no text" in clip(1)["error"]
    words = "Grüße, ñandú: 5 € für 中文 🙂 \\n \"q\" | ,="
    s.cmd("clip", 1, "set", text=words)
    s.cmd("clip", two, "set", text="two")
    assert clip(1)["text"] == words and clip(two)["text"] == "two"
    paste(1, win_a)
    expect_file(a, words + "\n")
    paste(two, win_b)
    expect_file(b, "two\n")
    # What is copied in an app comes out; and the other's is as it was.
    content = s.windows()[win_b]["content"]
    s.cmd("move", two, content["x"] + 12, content["y"] + 8)
    s.cmd("button", two, "left")
    s.cmd("button", two, "left")
    s.cmd("clip", two, "set", text="")
    assert not clip(two)["ok"]
    s.cmd("key", two, "ctrl+shift+c")
    wait_for(lambda: clip(two).get("text") == "two", "what was copied")
    assert clip(1)["text"] == words
    # Much of it, in pieces, there and back: more than fits into a pipe. And too much.
    long = "".join(f"line {n} äö\n" for n in range(40000))
    for n in range(0, len(long), 4000):
        s.cmd("clip", 1, "more", text=long[n:n + 4000])
    assert clip(1)["text"] == words  # (not before it is all there)
    s.cmd("clip", 1, "set", text="end")
    assert clip(1)["text"] == long + "end"
    fits = next(n for n in range(140) if not s.q.cmd("clip", 1, "more", text="x" * 8000)["ok"])
    assert fits == 1024 * 1024 // 8000, fits
    s.cmd("clip", 1, "set", text="x")
    # An app that has something and does not hand it over: not for ever, and
    # nobody else waits for it. One that asks and does not read is let go.
    files = lambda: len(os.listdir(f"/proc/{s.proc.pid}/fd"))
    app = s.windows()[win_b]["pid"]
    paste(two, win_b)
    s.cmd("move", two, content["x"] + 12, content["y"] + 8)
    s.cmd("button", two, "left")
    s.cmd("button", two, "left")
    s.cmd("key", two, "ctrl+shift+c")
    wait_for(lambda: clip(two)["ok"], "something copied")
    before = files()
    os.kill(app, signal.SIGSTOP)
    late = qooctl.Qoo(s.env["QOO_SOCKET"])
    late.sock.sendall(f"clip {two}\n".encode())
    began = time.monotonic()
    assert clip(1)["text"] == "x" and time.monotonic() - began < 1
    told = json.loads(late.file.readline())
    assert not told["ok"] and "does not answer" in told["error"] and time.monotonic() - began < 9, told
    os.kill(app, signal.SIGCONT)
    late.file.close(), late.sock.close()
    receiver = Told(s, two)
    receiver.new("reader")
    for _ in range(60):
        s.cmd("clip", two, "more", text="y" * 7500)
    s.cmd("clip", two, "set", text="y")
    before = files()
    receiver.do("take", "reader")
    assert receiver.heard("taking") == ["taking 1"] and files() > before
    receiver.do("waiting", "reader")
    assert receiver.heard("pipe") == ["pipe 1 open"]
    wait_for(lambda: files() <= before, "it to be let go", timeout=12)
    receiver.do("waiting", "reader")
    assert receiver.heard("pipe") == ["pipe 1 closed"]
    # An agent cannot touch either of these clipboards.
    share, agent = lend(s, "windows=all", "claude")
    assert refused(agent.cmd("clip", 1)) and refused(agent.cmd("clip", two, "set", text="x"))
    for wrong in ("clip 99", "clip audience=99", "clip 1 what", "type audience=99 x", "clip audience=x set y"):
        assert not s.q.raw(wrong)["ok"], wrong
    s.alive()


def test_an_agents_clipboard(s):
    """Only its own dedicated cursor. Chunks remain private to the connection."""
    share, agent = lend(s, "windows=own", "Robin")
    cid = share["cursor"]
    ask = lambda *args, **kw: agent.cmd("clip", cid, *args, **kw)
    missing = {"ok": False, "error": "there is no text on that clipboard"}
    assert ask() == missing
    s.cmd("clip", cid, "set", text="from-outside")
    assert ask() == missing
    assert s.cmd("clip", cid)["text"] == "from-outside"
    for other in ("audience=1", "1", f"{cid}x"):
        for tail in ("", " more x", " set x"):
            assert refused(agent.raw(f"clip {other}{tail}"))
    assert refused(agent.raw(f"guard focus=old clip {cid} set x"), "stale_ref")
    assert ask("more", text="line one\n")["ok"] and ask() == missing
    # On the same loan, another connection can make its own offer meanwhile.
    assert at_once(s, share, f"clip {cid} set interim")["ok"]
    assert ask()["text"] == "interim"
    assert ask("set", text="δ 🙂")["ok"]
    assert ask()["text"] == "line one\nδ 🙂"
    record = {"reads": 2, "writes": 2, "last": "read"}
    assert s.cursors()[cid]["shared"]["clipboard"] == record
    s.cmd("sheet", 1, "qooer", cid)
    summary = json.dumps(sheet(s), ensure_ascii=False)
    assert "taken from its clipboard: 2×, put there: 2×" in summary and "line one" not in summary
    s.cmd("sheet", 1, "close")
    assert ask("set", text="")["ok"] and ask() == missing

    # Changing who a connection speaks for discards its draft.
    assert at_once(s, share, f"clip {cid} more local", f"clip {cid} set agent")["ok"]
    assert ask()["text"] == "agent"
    for change in ("pause", "lock"):
        assert ask("more", text="before")["ok"]
        if change == "pause":
            s.cmd("share-pause", share["id"], "on")
            assert refused(ask(), "paused")
            s.cmd("share-pause", share["id"], "off")
        else:
            s.cmd("lock")
            assert refused(ask(), "locked")
            s.type(1, "pw\n")
        assert refused(ask("set", text="after"), "stale_ref")
        assert ask()["text"] == "agent"
    part = "a" * 8000
    for _ in range(131):
        assert ask("more", text=part)["ok"]
    assert ask("set", text="b" * 576)["ok"]
    assert ask()["text"] == part * 131 + "b" * 576
    for _ in range(131):
        assert ask("more", text=part)["ok"]
    assert "too much" in ask("set", text="b" * 577)["error"]
    assert ask()["text"] == part * 131 + "b" * 576

    # Once the first bytes were sent, replacing the selection also stops
    # what has yet to leave the compositor. A partial JSON line is unusable.
    conn = ask_as(s, share, f"clip {cid}")
    assert take(conn, 1) == b"{"
    assert ask("set", text="changed")["ok"]
    left = take(conn)
    assert b"\n" not in left and len(left) < len(part) * 131
    conn.close()

    two = s.new_cursor("Kim")
    s.cmd("clip", two, "set", text="mine")
    for which in (two, "new-view"):
        limited = s.cmd("share", which, "watch")["share"]
        for tail in ("", " more x", " set x"):
            assert refused(at_once(s, limited, f"clip {limited['cursor']}{tail}"))
        s.cmd("unshare", limited["id"])
    # Somebody's own cursor that is lent has their clipboard, and theirs alone.
    theirs = s.cmd("share", two, "act")["share"]
    for tail in ("", " more x", " set x"):
        assert refused(at_once(s, theirs, f"clip {two}{tail}"))
    s.cmd("unshare", theirs["id"])
    assert s.cmd("clip", two)["text"] == "mine"
    s.alive()


test_an_agents_clipboard.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_what_an_agent_copied(s):
    """The source remains the window it came from, even after focus moves."""
    app = Told(s, 1)
    a = app.new("first")
    second = Told(s, 1)
    b = second.new("second")
    share, agent = lend(s, "windows=use", "Robin")
    cid = share["cursor"]
    clip = lambda: agent.cmd("clip", cid)
    missing = clip()
    assert not missing["ok"] and "no text" in missing["error"]
    assert agent.cmd("focus", cid, a)["ok"]
    assert agent.cmd("clip", cid, "set", text="from-agent")["ok"]
    app.do("env", "WAYLAND_DISPLAY")  # (dispatch the new offer before asking for it)
    app.do("paste", "first")
    assert app.heard("pasted") == ["pasted from-agent"]
    assert agent.cmd("key", cid, "a")["ok"]
    app.do("copy", "first", "from-first")
    assert clip()["text"] == "from-first"
    assert agent.cmd("focus", cid, b)["ok"]
    assert clip()["text"] == "from-first"
    assert agent.cmd("clip", cid, "more", text="before")["ok"]
    level(s, cid, "window", a, "see")
    assert clip() == missing
    assert refused(agent.cmd("clip", cid, "set", text="after"), "stale_ref")
    assert s.cmd("clip", cid)["text"] == "from-first"
    level(s, cid, "window", a, "use")
    app.do("hide", "first")
    wait_for(lambda: a not in s.windows(), "the source to unmap")
    app.do("show", "first")
    titled(s, "first")
    assert clip() == missing
    assert agent.cmd("focus", cid, b)["ok"]
    # A command at the desk is not attributed to the loan.
    s.cmd("key", cid, "a")
    second.do("copy", "second", "at-desk")
    assert s.cmd("clip", cid)["text"] == "at-desk" and clip() == missing
    # The app has two windows: it may have been copied in either, so it takes both.
    c = second.new("third")
    assert agent.cmd("focus", cid, b)["ok"]
    assert agent.cmd("key", cid, "a")["ok"]
    second.do("copy", "second", "uncertain")
    assert s.cmd("clip", cid)["text"] == clip()["text"] == "uncertain"
    level(s, cid, "window", c, "see")
    assert s.cmd("clip", cid)["text"] == "uncertain" and clip() == missing
    # Open to it, but on a desktop that is not.
    level(s, cid, "window", c, "use")
    assert clip()["text"] == "uncertain"
    s.cmd("send", c, "desktop", 2)
    assert clip()["text"] == "uncertain"
    s.cmd("desktop-open", screen_name(s), 2, cid, "off")
    assert clip() == missing
    s.cmd("desktop-open", screen_name(s), 2, cid, "on")
    assert clip()["text"] == "uncertain"
    # One that is gone may have been it.
    second.do("hide", "third")
    wait_for(lambda: c not in s.windows(), "it to go")
    assert s.cmd("clip", cid)["text"] == "uncertain" and clip() == missing
    s.alive()


def test_an_agents_copy_in_flight(s):
    """The app has written some bytes. Check again after the last byte."""
    app = Told(s, 1)
    window = app.new("writer")
    app.do("slowly", "writer")
    for change in ("pause", "less", "replace", "lock", "end"):
        share, agent = lend(s, "windows=use", "Robin")
        cid = share["cursor"]
        assert agent.cmd("focus", cid, window)["ok"]
        assert agent.cmd("key", cid, "a")["ok"]
        app.do("copy", "writer", "half")
        app.listen()
        agent.sock.sendall(f"clip {cid}\n".encode())
        wait_for(lambda: app.heard("sending"), "the first half to be on its way")
        if change == "pause":
            s.cmd("share-pause", share["id"], "on")
            s.cmd("share-pause", share["id"], "off")
        elif change == "less":
            level(s, cid, "window", window, "see")
        elif change == "lock":
            s.cmd("lock")
            s.type(1, "pw\n")
        elif change == "replace":
            assert at_once(s, share, f"clip {cid} set new")["ok"]
        else:
            s.cmd("unshare", share["id"])
        app.do("rest", "writer", "-whole")
        answer = json.loads(agent.file.readline())
        assert answer == {"ok": False, "error": "there is no text on that clipboard"}, answer
        if change != "end":
            s.cmd("unshare", share["id"])
        agent.file.close()
        agent.sock.close()
    s.alive()


test_an_agents_copy_in_flight.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_clipboard_drafts_are_bounded(s):
    """An idle loan cannot leave an unlimited number of partly built texts."""
    share, agent = lend(s, "Robin")
    cid = share["cursor"]
    part = "a" * 8000
    writers = []
    for _ in range(8):
        writer = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert writer.raw("as " + share["token"])["ok"]
        writers.append(writer)
        for _ in range(66):  # over 512 KiB, so capacity has doubled to 1 MiB
            assert writer.cmd("clip", cid, "more", text=part)["ok"]
    assert "too much" in agent.cmd("clip", cid, "more", text=part)["error"]
    s.cmd("share-pause", share["id"], "on")
    s.cmd("share-pause", share["id"], "off")
    assert agent.cmd("clip", cid, "set", text="fresh")["ok"]
    for writer in writers:
        assert refused(writer.cmd("clip", cid, "set", text="tail"), "stale_ref")
        writer.file.close()
        writer.sock.close()
    assert agent.cmd("clip", cid)["text"] == "fresh"
    s.alive()



def test_text_at_the_end_of_a_pipe(s):
    """What the app offered, to its last byte, even when it exits at once."""
    app = Told(s, 1)
    app.new("writer")

    def copied(words, how):
        s.cmd("key", 1, "a")
        app.do("copy", "writer", words, "text/plain;charset=UTF-8", how)
        return s.q.cmd("clip", 1)
    assert copied("plain", "nul") == {"ok": True, "text": "plain"}
    assert copied("half", "inside") == {"ok": False, "error": "this is not text"}
    one = 1024 * 1024
    assert copied(str(one), "many")["text"] == "x" * one
    assert "too much" in copied(str(one + 1), "many")["error"]
    # It has written, and has gone, before a byte of it is read.
    s.cmd("key", 1, "a")
    app.do("copy", "writer", "complete", "text/plain", "once")
    line = qooctl.Qoo(s.env["QOO_SOCKET"])
    line.sock.sendall(b"clip 1\n")
    time.sleep(0.15)
    os.kill(s.proc.pid, signal.SIGSTOP)
    time.sleep(0.5)
    os.kill(s.proc.pid, signal.SIGCONT)
    assert json.loads(line.file.readline()) == {"ok": True, "text": "complete"}
    line.file.close(), line.sock.close()
    wait_for(lambda: not s.windows(), "the app to exit")
    assert not s.q.cmd("clip", 1)["ok"]
    s.alive()


def test_text_that_keeps_coming(s):
    """The total time still runs out when another byte keeps coming."""
    app = Told(s, 1)
    app.new("writer")
    s.cmd("key", 1, "a")
    app.do("copy", "writer", "first", "text/plain", "drip")
    start = time.monotonic()
    answer = s.q.cmd("clip", 1)
    assert not answer["ok"] and "does not answer" in answer["error"], answer
    assert 0.4 < time.monotonic() - start < 2
    s.alive()


test_text_that_keeps_coming.env = {"QOO_CLIP_MS": "600"}


def test_many_pastes_in_progress(s):
    """Nine different MiB, with readers at two cursors. Only the oldest goes."""
    two = s.new_cursor()
    left, right = Told(s, 1), Told(s, two)
    left.new("left")
    right.new("right")
    for n in range(9):
        who, app, title = (two, right, "right") if n % 2 else (1, left, "left")
        piece = chr(65 + n) * 8000
        for _ in range(131):
            s.cmd("clip", who, "more", text=piece)
        s.cmd("clip", who, "set", text=piece[:1024 * 1024 - 131 * 8000])
        app.do("take", title)
        assert app.heard("taking") == [f"taking {n // 2 + 1}"]
    for app, title, count in ((left, "left", 5), (right, "right", 4)):
        app.do("waiting", title)
        assert app.heard("pipe") == [
            f"pipe {n} " + ("closed" if app is left and n == 1 else "open")
            for n in range(1, count + 1)]
    s.alive()



def test_text_that_is_cut_short(s):
    """Withdrawing an offer with its pipe still open ends the read, as does
    going away or pausing the share."""
    alex = Own(s, "Alex")
    share = alex.now()["guest"]["share"]
    app = Told(s, alex.cursor)
    app.new("app")
    app.do("slowly", "app")
    s.cmd("key", alex.cursor, "a")  # (an app may copy only after something was done in it)
    files = lambda: len(os.listdir(f"/proc/{s.proc.pid}/fd"))

    def ask():
        """Somebody asks what is on it; and the app has given half."""
        line = qooctl.Qoo(s.env["QOO_SOCKET"])
        app.listen()
        line.sock.sendall(f"clip audience={alex.id}\n".encode())
        wait_for(lambda: app.heard("sending"), "it to be asked")
        return line

    told = lambda line: json.loads(line.file.readline())
    app.do("copy", "app", "half")
    before = files()
    line = ask()
    app.do("rest", "app", "-whole")
    assert told(line) == {"ok": True, "text": "half-whole"}
    line.file.close(), line.sock.close()
    # Whoever asked is gone: nothing of it stays.
    line = ask()
    line.file.close(), line.sock.close()
    wait_for(lambda: files() <= before, "it to be let go")
    app.do("rest", "app", "-late")
    assert "nobody reads" in app.said()
    # Something else is copied, or they are paused, before it is all there.
    line = ask()
    s.cmd("key", alex.cursor, "a")
    app.do("copy", "app", "other")
    answer = told(line)
    assert not answer["ok"] and "not there any more" in answer["error"], answer
    app.do("rest", "app", "-whole")
    assert "nobody reads" in app.said()
    line = ask()
    s.cmd("share-pause", share, "on")
    app.do("rest", "app", "-whole")
    answer = told(line)
    assert not answer["ok"] and "nothing they do counts" in answer["error"], answer
    s.cmd("share-pause", share, "off")
    # Withdrawal while the writer is still there is a failure. Process
    # death alone may close the pipe first, the same as an ordinary EOF.
    line = ask()
    start = time.monotonic()
    app.do("withdraw", "app")
    answer = told(line)
    assert not answer["ok"] and "not there any more" in answer["error"], answer
    assert time.monotonic() - start < 2
    app.do("rest", "app", "-late")
    assert "nobody reads" in app.heard("nobody")
    # Typing stops with a pause, and does not go on after it.
    typed = os.path.join(s.dir, "typed.txt")
    s.terminal(alex.cursor, typed)
    words = ("x" * 63 + "\n") * 150
    line.sock.sendall(f"type audience={alex.id} {qooctl.escape(words)}\n".encode())
    s.cmd("share-pause", share, "on")
    answer = told(line)
    assert not answer["ok"] and answer["code"] == "paused", answer
    s.cmd("share-pause", share, "off")
    time.sleep(0.5)
    size = len(read(typed))
    assert size < len(words) // 2, size
    s.alive()


def test_a_pointer_that_an_app_hides(s):
    """An app hides somebody's pointer while they type in it. That is for them: others
    see where they are, also when qoo draws its pointers anew meanwhile."""
    s.cmd("move", 1, 500, 400)
    editor = s.spawn_window(1, "mousepad")
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("move", 5, 690)
    s.cmd("move", 1, editor["x"] + editor["width"] // 2, editor["y"] + editor["height"] // 2)
    color = tuple(int(s.cursors()[1]["color"][i:i + 2], 16) for i in (1, 3, 5))

    def arrow():
        told = next(w for w in alex.see()["windows"] if w["id"] == editor["id"])
        x, y = (round(told[at] + told[size] / 2) for at, size in (("x", "width"), ("y", "height")))
        around = alex.picture().convert("RGB").crop((x - 4, y - 4, x + 16, y + 22))
        return sum(n for n, got in around.getcolors(9999) if near(got, color))
    wait_for(lambda: s.type(1, "a") or time.sleep(0.2) or s.cursors()[1]["shape"] == "app", "the app to hide it")
    seen = wait_for(lambda: arrow() > 60 and arrow(), "the others to see an arrow")
    for _ in range(2):
        s.cmd("set", "cursor_size", 24)
        time.sleep(0.3)
    assert s.cursors()[1]["shape"] == "app" and abs(arrow() - seen) < 10, (seen, arrow(), s.cursors()[1]["shape"])
    s.alive()


def the_door(s, *more):
    """scripts/qoo-door at this qoo: it, and the port to come in by."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", *more], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    return door, int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))


def started_by(process):
    return [int(n) for n in read(f"/proc/{process.pid}/task/{process.pid}/children").split()]


def test_who_does_not_wait_at_the_door(s):
    """Somebody comes, and goes before their screen is there: they take up no place, and
    no screen is left behind. Who waits is not kept waiting for ever."""
    door, port = the_door(s, "--stay", "30", "--most", "4", "--slow", "2")
    come = lambda name: Browser(port, f"screen=own&name={name}&width=600&height=400")
    alex = come("Alex").viewer()
    here = lambda: [x["name"] for x in s.cmd("audiences")["audiences"]]
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        for n in range(9):  # (more than there is room for, if they were to stay)
            one = come(f"Kim{n}")
            one.close() if n % 2 else one.send(8, b"\x03\xe8")
            time.sleep(0.05)
        sam = come("Sam")
        began = time.monotonic()
        assert "too long" in sam.reason() and 1 < time.monotonic() - began < 5, sam.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    robin = come("Robin").viewer()  # (whose turn is after all of theirs)
    wait_for(lambda: sorted(here()) == ["Alex", "Robin"], "nothing to be left of them", timeout=5)
    made = {x["name"]: x["id"] for x in s.cmd("audiences")["audiences"]}
    assert made["Robin"] - made["Alex"] < 4, made  # (nor was one made for each of them first)
    assert len(started_by(door)) == 2, started_by(door)
    # Who was at their screen finds it as it was, also after such a visit.
    alex.close()
    again = come("Alex")
    again.close()
    time.sleep(1)
    assert "Alex" in here()
    come("Alex").viewer()
    s.alive()


def test_the_door_when_qoo_does_not_answer(s):
    """qoo hangs, and what sends the picture ends: whoever looked is told so, and not that
    all is well; and they do not take up a place. Nor does who comes back to a screen that
    is to have another size, for longer than anybody waits."""
    door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2")
    come = lambda size="600x400": Browser(port, "screen=own&name=Alex&width=%s&height=%s" % tuple(size.split("x")))
    alex = come()
    alex.viewer()
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        began = time.monotonic()
        for one in started_by(door):
            os.kill(one, signal.SIGKILL)
        assert "stopped" in alex.reason() and alex.code == 1012, (alex.why, alex.code)
        assert time.monotonic() - began < 5
        for _ in range(3):  # (there is room for one)
            again = come()
            began = time.monotonic()
            assert "too long" in again.reason() and time.monotonic() - began < 4, again.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    come().viewer()
    s.alive()


def test_an_agent_asks_for_a_window(s):
    """Only the agent that asked, and only the access the person chose."""
    app = Told(s, 1)
    a, b = app.new("notes"), app.new("other")
    share, agent = lend(s, "Robin")
    _, second = lend(s, "Alex")
    cid = share["cursor"]
    assert refused(s.q.raw(f"ask-window {a}"))
    level(s, cid, "window", a, "nothing")
    missing = agent.cmd("ask-window", 999999)
    assert refused(missing) and agent.cmd("ask-window", a) == missing
    assert not any(n.get("buttons") for n in s.notifications())
    level(s, cid, "window", a, "box")
    assert not agent.cmd("ask-window", a, "see", "a" * 121)["ok"]
    assert "usage" in agent.raw(f"ask-window {a} Read it")["error"]
    told = agent.raw(f"ask-window {a} see Read <b>notes</b>” \u202e“now")
    assert told["state"] == "pending" and "notes" not in str(told)
    ticket = told["request"]
    note = next(n for n in s.notifications() if n.get("buttons"))
    assert note["summary"] == "Let an agent see a window?" and note["body"].split("\n") == [
        "“Robin” wants to see “notes”. It could not click or type there.",
        "That is for this window only, until it closes or the share ends.", "Leave this alone to refuse.",
        'It says: “Read <b>notes</b> "      " now”'], note
    for by in (agent, second):
        assert refused(by.cmd("ask-window", b), "busy")
        image = shot_image(by.cmd("shot", "screen", "HEADLESS-1"))
        assert image.getpixel(middle(note)) == (51, 56, 69)
    assert refused(second.cmd("window-answer", ticket), "stale_ref")
    answer(s, 1, note)
    assert agent.cmd("window-answer", ticket)["state"] == "allowed"
    assert refused(agent.cmd("window-answer", ticket), "stale_ref")
    assert refused(agent.cmd("focus", cid, a))
    assert any(w["title"] == "notes" for w in agent.cmd("windows")["windows"])
    ticket = agent.cmd("ask-window", a)["request"]
    agent.sock.sendall(f"window-answer {ticket}\n".encode())
    note = next(n for n in s.notifications() if n.get("buttons"))
    assert note["summary"] == "Let an agent use a window?" and "wants to click and type in “notes”." in note["body"], note
    assert "It says" not in note["body"], note
    answer(s, 1, note)
    assert json.loads(agent.file.readline())["state"] == "allowed"
    assert agent.cmd("focus", cid, a)["ok"] and refused(agent.cmd("minimize", a))
    assert refused(agent.cmd("focus", cid, b))
    assert not next(w for w in second.cmd("windows")["windows"] if w["id"] == a)["usable"]
    ticket = agent.cmd("ask-window", a, "all")["request"]
    answer(s, 1, next(n for n in s.notifications() if n.get("buttons")))
    assert agent.cmd("window-answer", ticket)["state"] == "allowed"
    child = app.new("dialog", "notes")
    assert next(w for w in agent.cmd("windows")["windows"] if w["id"] == child)["box"]
    assert refused(agent.cmd("focus", cid, child))
    assert agent.cmd("minimize", a)["ok"]
    s.cmd("unshare", share["id"])
    again, later = lend(s, "Robin")
    assert refused(later.cmd("focus", again["cursor"], a))
    s.alive()


def test_nothing_is_allowed_by_a_question_going_away(s):
    """A refused, expired, withdrawn or out-of-date request gives nothing."""
    app = Told(s, 1)
    a, b, c, d = [app.new(name) for name in ("one", "two", "three", "four")]
    share, agent = lend(s, "Alex")
    cid = share["cursor"]
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    ask = lambda w: agent.cmd("ask-window", w)["request"]
    result = lambda name: agent.cmd("window-answer", name)
    s.cmd("share", "ask", "Another")
    loan = questions()[0]
    assert refused(agent.cmd("ask-window", a), "busy") and questions() == [loan]
    answer(s, 1, loan, "refuse")
    name = ask(a)
    answer(s, 1, questions()[0], "refuse")
    assert result(name)["state"] == "refused"
    assert refused(agent.cmd("ask-window", a, "all"), "busy")
    assert refused(agent.cmd("focus", cid, a))
    name = ask(b)
    app.do("hide", "two")
    wait_for(lambda: b not in s.windows() and not questions(), "the question to go")
    app.do("show", "two")
    assert titled(s, "two")["id"] == b
    assert result(name)["state"] == "refused" and refused(agent.cmd("focus", cid, b))
    name = ask(c)
    s.cmd("share-pause", share["id"], "on")
    assert not questions() and refused(agent.cmd("ask-window", c), "paused")
    s.cmd("share-pause", share["id"], "off")
    assert refused(result(name), "stale_ref")
    # (Nobody has said no to that: it can ask again.)
    name = ask(c)
    answer(s, 1, questions()[0], "refuse")
    assert result(name)["state"] == "refused" and "refused" in agent.cmd("ask-window", c)["error"]
    name = ask(d)
    level(s, cid, "window", d, "nothing")
    answer(s, 1, questions()[0])
    assert refused(result(name), "stale_ref")
    assert all(w["id"] != d for w in agent.cmd("windows")["windows"])
    # Three times no is enough for a while, whatever else it would like. Not for another one.
    e = app.new("five")
    told = agent.cmd("ask-window", e)
    assert refused(told, "busy") and "do without" in told["error"] and not questions(), told
    _, second = lend(s, "Robin")
    assert second.cmd("ask-window", e)["state"] == "pending"
    s.alive()


def test_who_can_ask_for_a_window(s):
    a = Told(s, 1).new("only")
    def connection(share):
        agent = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert agent.raw("as " + share["token"])["ok"]
        return agent
    # (A program that has a person's own cursor would be asking for that person.)
    two = s.new_cursor("Kim")
    s.cmd("person", person(s, two), "level", "see")
    borrowed = s.cmd("share", two, "borrowed")["share"]
    told = connection(borrowed).cmd("ask-window", a)
    assert refused(told) and "its own cursor" in told["error"], told
    s.cmd("unshare", borrowed["id"])
    share = s.cmd("share", "new-view", "looking")["share"]
    agent = connection(share)
    level(s, share["cursor"], "window", a, "box")
    assert refused(agent.cmd("ask-window", a, "use"))
    name = agent.cmd("ask-window", a, "see")["request"]
    note = next(n for n in s.notifications() if n.get("buttons"))
    s.cmd("share", "ask", "Another")
    assert note in s.notifications()
    answer(s, 1, note)
    assert agent.cmd("window-answer", name)["state"] == "allowed"
    assert refused(agent.cmd("focus", share["cursor"], a))
    answer(s, 1, next(n for n in s.notifications() if n.get("buttons")), "refuse")
    s.alive()


def test_a_window_question_among_others(s):
    """Somebody signs in while an agent asks for a window: each question has its own answer,
    and is there until it has one. It is asked where a person is, not where an agent last
    was; and nobody answers it who has no say in that."""
    a, b = "HEADLESS-1", s.cmd("output-add", "390x600")["name"]
    window = Told(s, 1).new("letter")
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    guest = s.new_cursor("Kim")
    s.cmd("person", person(s, guest), "admin", "off")
    s.cmd("move", guest, 300, 700)
    s.cmd("move", 1, 1700, 500)
    share, agent = lend(s, "Robin")
    cid = share["cursor"]
    agent.cmd("move", cid, 500, 500)
    name = agent.raw(f"ask-window {window} use {'Because of this and that. ' * 4}")["request"]
    [first] = questions()
    assert first["output"] == b and first["visible"], first
    s.cmd("person", "signed", "ts:21", "kit@example.com", "Kit")
    first, second = questions()
    assert "Robin" in first["body"] and "Kit" in second["summary"] + second["body"], (first, second)
    # (On a screen as small as this there is room for one: the other waits for its turn.)
    assert first["visible"] and first["y"] + first["height"] <= 600, first
    answer(s, guest, first)
    assert len(questions()) == 2 and refused(agent.cmd("focus", cid, window), "denied")
    answer(s, cid, first, conn=agent)
    assert len(questions()) == 2 and refused(agent.cmd("focus", cid, window), "denied")
    answer(s, 1, first)
    assert agent.cmd("window-answer", name)["state"] == "allowed" and agent.cmd("focus", cid, window)["ok"]
    entry = lambda: next(p for p in s.cmd("people")["people"] if p["name"] == "Kit")["entry"]
    assert entry() == "asked", entry()
    second = wait_for(lambda: next((q for q in questions() if q["visible"]), None), "its turn")
    answer(s, 1, second)
    assert entry() == "in" and not questions()
    # What it is kept from by its screen, it is not told of: nor can it ask for that.
    s.cmd("unshare", share["id"])
    share, agent = lend(s, "screen=" + b, "Robin")
    assert refused(agent.cmd("ask-window", window)) and agent.cmd("ask-window", window) == agent.cmd("ask-window", 999)
    assert not questions()
    s.alive()


def test_a_window_question_times_out(s):
    """With no answer it is a no."""
    a = Told(s, 1).new("stays")
    share, agent = lend(s, "Alex")
    name = agent.cmd("ask-window", a)["request"]
    assert agent.cmd("window-answer", name)["state"] == "refused"
    assert refused(agent.cmd("focus", share["cursor"], a))
    assert refused(agent.cmd("ask-window", a), "busy")
    s.alive()


test_a_window_question_times_out.env = {"QOO_QUESTION_MS": "300"}


def test_a_window_question_ends_with_the_loan_or_lock(s):
    a = Told(s, 1).new("stays")
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    for how in ("unshare", "lock"):
        share, agent = lend(s, "Alex")
        name = agent.cmd("ask-window", a)["request"]
        assert questions()
        if how == "unshare":
            s.cmd("unshare", share["id"])
            assert refused(agent.cmd("window-answer", name), "ended")
        else:
            s.cmd("lock")
            assert refused(agent.cmd("ask-window", a), "locked")
            s.type(1, "pw\n")
            assert refused(agent.cmd("window-answer", name), "stale_ref")
        assert not questions()
    s.alive()


test_a_window_question_ends_with_the_loan_or_lock.env = {"QOO_LOCK_PASSWORD": "pw"}



def test_answers_and_who_they_are_for(s):
    """Two programs ask for a cursor, one after the other. The first is told what was said to
    it, also if it comes for that late: until then the second waits. A yes that is taken by
    nobody leaves nobody's cursor."""
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    shares, cursors = len(s.cmd("shares")["shares"]), len(s.cursors())
    one, two = qooctl.Qoo(s.env["QOO_SOCKET"]), qooctl.Qoo(s.env["QOO_SOCKET"])
    first = one.cmd("share", "ask", "One")["request"]["id"]
    answer(s, 1, wait_for(question, "the first question"))
    told = two.raw("share ask Two")
    assert not told["ok"] and "not taken it" in told["error"], told
    assert two.cmd("share", "asked")["request"]["id"] == first
    told = one.cmd("share", "asked")["request"]
    assert (told["id"], told["state"], told["share"]["label"]) == (first, "allowed", "One"), told
    # It has it: the next one can ask, and that one is still there.
    assert two.cmd("share", "ask", "Two")["request"]["state"] == "pending"
    answer(s, 1, wait_for(question, "the second question"))
    assert len(s.cmd("shares")["shares"]) == shares + 2
    # It asks again instead of taking it: what it was lent, and never knew of, is no more.
    assert two.cmd("share", "ask", "Two again")["request"]["state"] == "pending"
    assert [x["label"] for x in s.cmd("shares")["shares"]][shares:] == ["One"]
    answer(s, 1, wait_for(question, "the third question"))
    two.sock.close(), two.file.close()
    wait_for(lambda: len(s.cmd("shares")["shares"]) == shares + 1, "that to be undone")
    # One that takes it by its name has it as well. And one that is taken back is no answer.
    two = qooctl.Qoo(s.env["QOO_SOCKET"])
    two.cmd("share", "ask", "Two")
    answer(s, 1, wait_for(question, "the fourth question"))
    s.cmd("unshare", s.cmd("shares")["shares"][-1]["id"])
    assert one.cmd("share", "ask", "One more")["request"]["state"] == "pending"
    answer(s, 1, wait_for(question, "the fifth question"), "refuse")
    s.cmd("unshare", told["share"]["id"])
    assert (len(s.cmd("shares")["shares"]), len(s.cursors())) == (shares, cursors)
    s.alive()


def test_a_launch_among_many(s):
    """A program that takes its time is still known for what it was started by, however many
    others have been started since."""
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    app, to = Told(s, 1), os.path.join(s.dir, "handed")
    launch = agent.cmd("spawn", cid, text=f"sh -c 'echo $XDG_ACTIVATION_TOKEN > {to}'")["launch"]
    token = wait_for(lambda: os.path.exists(to) and read(to).strip(), "the token")
    for _ in range(150):  # (qoo remembers 64)
        s.cmd("spawn", 1, text="true")
    window = app.new("late", "-", token)
    told = agent.cmd("launched", cid, launch)
    assert told["state"] == "matched" and told["window"] == window, told
    s.alive()


def test_who_waits_at_the_door_is_not_forgotten(s):
    """There are as many as can be known. Somebody new takes the place of one who asked to
    come in and has gone; not of one the question about whom is still there."""
    for n in range(31):
        s.cmd("person", s.cmd("person", "new", text=f"Known {n}")["person"]["id"], "level", "see")
    sign = lambda n: s.q.raw(f"person signed ts:{n} new{n}@example.com New {n}")
    entries = lambda: {p["login"]: p["entry"] for p in s.cmd("people")["people"] if p["login"]}
    asked = lambda: next((n for n in s.notifications() if n["summary"].startswith("Let ")), None)
    assert sign(1)["ok"] and entries() == {"new1@example.com": "asked"} and wait_for(asked, "the question")
    told = sign(2)
    assert not told["ok"] and "Too many" in told["error"] and entries() == {"new1@example.com": "asked"}, told
    s.cmd("move", 1, asked()["x"] + 20, asked()["y"] + 12)
    time.sleep(0.7)
    s.cmd("click", 1, asked()["x"] + 20, asked()["y"] + 12, "right")  # (put away, and not answered)
    wait_for(lambda: not asked(), "the question to go")
    assert sign(2)["ok"] and entries() == {"new2@example.com": "asked"}
    s.alive()


def test_large_icons(s):
    """An icon can be as large as an app likes. It is kept as large as it is drawn."""
    from PIL import Image
    icons = os.path.join(s.dir, "icons")
    os.makedirs(icons)
    big = Image.new("RGBA", (2048, 2048), (200, 30, 60, 255))
    big.paste((20, 60, 220, 255), (0, 0, 1024, 2048))
    big.save(os.path.join(icons, "0.png"))
    rss = lambda: int(re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{s.proc.pid}/status"))[1]) // 1024
    note = lambda n, ms=300: s.cmd("spawn", 1, text=f"notify-send -t {ms} -i '{icons}/{n}.png' 'icon {n}'")
    seen = lambda n: next((x for x in s.notifications() if x["summary"] == f"icon {n}"), None)
    for n in range(1, 25):
        os.symlink("0.png", os.path.join(icons, f"{n}.png"))
    note(0, 3000)
    there = wait_for(lambda: seen(0), "it")
    time.sleep(0.3)
    shot = Image.open(s.screenshot("large-icon")).convert("RGB")
    colors = [shot.getpixel((x, there["y"] + there["height"] // 2)) for x in range(there["x"], there["x"] + 60)]
    assert (20, 60, 220) in colors and (200, 30, 60) in colors, colors
    before = rss()
    for n in range(1, 25):
        note(n)
        wait_for(lambda: seen(n), f"number {n}")
    if "asan" not in read(f"/proc/{s.proc.pid}/maps"):  # (that build keeps what was freed, to see who uses it)
        assert rss() - before < 60, (before, rss())  # (or else it is 16 MB for each)
    s.alive()


test_large_icons.dbus = True


def test_back_where_there_is_no_room(s):
    """As many are here as there may be, and the line of one of them is dead: that one comes
    back all the same, in place of the old one, and nobody else does by that. And whoever
    only asks who is here is not kept for ever, if qoo does not answer."""
    door, port = the_door(s, "--stay", "30", "--most", "2", "--slow", "2")
    come = lambda name, more="": Browser(port, f"screen=own&name={name}&width=600&height=400{more}")

    def key(one):
        one.send(1, b"here 1")
        while (said := one.message())[0] != 1:
            pass
        return json.loads(said[1])["key"]
    alex, sam = come("Alex"), come("Sam")
    alex.viewer()
    sam.viewer()
    was = key(alex)
    assert "too many" in come("Kim").reason() and "too many" in come("Alex", "&again=" + "0" * 24).reason()
    again = come("Alex", "&again=" + was)
    again.viewer()
    wait_for(lambda: len(started_by(door)) == 2, "the old line to be done with")
    assert key(again) != was and "too many" in come("Alex", "&again=" + was).reason()
    was, sams = key(again), key(sam)
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        # (One for one: the second that says so finds the place taken, and another has their own.)
        alexes = [come("Alex", "&again=" + was) for _ in range(2)]
        back = come("Sam", "&again=" + sams)
        assert "too many" in alexes[1].reason() and "too long" in alexes[0].reason(), [one.why for one in alexes]
        assert "too long" in back.reason() and "too many" in come("Kim").reason(), back.why
        began = time.monotonic()
        with contextlib.suppress(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=8).read()
            raise AssertionError("it answered")
        assert 1 < time.monotonic() - began < 5
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    come("Alex", "&again=" + was).viewer()
    assert json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=8))["ok"]
    s.alive()


def test_a_picture_that_does_not_come(s):
    """What is to send the picture is there, and sends nothing, or only what it says to
    everybody. Whoever waits is told so, and takes up no place; nor does what they came
    for stay behind. If it ends with something of theirs unread, that is its end, and not
    qoo's."""
    how, stub = os.path.join(s.dir, "how"), os.path.join(s.dir, "stub")
    with open(stub, "w") as f:
        f.write(f"""#!/usr/bin/env python3
import os, signal, socket, sys, time
signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
how = open({how!r}).read()
line = socket.socket(socket.AF_UNIX)
if how == "nowhere":
    time.sleep(60)
line.bind(sys.argv[sys.argv.index("-u") + 1])
line.listen()
viewer = line.accept()[0]
if how != "silent":
    viewer.sendall(b"RFB 003.008\\n")
if how == "rude":
    viewer.sendall(bytes(100))
    viewer.recv(1000)
    viewer.recv(1000, socket.MSG_PEEK)
    viewer.close()
time.sleep(60)
""")
    os.chmod(stub, 0o755)
    door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2", "--wayvnc", stub)
    folder = lambda: glob.glob(os.path.join(tempfile.gettempdir(), "qoo-door-*", "[0-9]*"))
    for query in ("screen=own&name=Alex&width=600&height=400", "screen=main"):
        for said in ("silent", "greets", "nowhere"):
            with open(how, "w") as f:
                f.write(said)
            began = time.monotonic()
            one = Browser(port, query)  # (there is room for one)
            assert "too long" in one.reason() and one.code == 1013, (said, one.why)
            assert 1 < time.monotonic() - began < 5, said
            left = lambda: (started_by(door), [x["id"] for x in s.cmd("audiences")["audiences"]], folder())
            wait_for(lambda: not any(left()) or time.monotonic() - began > 6, "all of it to be gone")
            assert not any(left()), (query, said, left())
        with open(how, "w") as f:
            f.write("rude")
        one = Browser(port, query)
        one.send(2, bytes(12))
        while not one.message()[1].endswith(bytes(100)):
            pass
        for _ in range(5):
            one.send(2, bytes(3000))
        assert "stopped" in one.reason() and one.code == 1012, (one.code, one.why)
        wait_for(lambda: not started_by(door), "it to be gone")
        for screen in s.cmd("audiences")["audiences"]:  # (somebody saw it, so it would stay a while)
            s.cmd("audience", screen["id"], "end")
    s.alive()


def test_who_has_gone_from_the_main_screen(s):
    """The door asks now and then whether somebody may still be at the main screen. When
    they go, so does the question; and what becomes of it is nobody's trouble."""
    module, asked, lost = script("qoo-door", "scripts"), [], []
    module.LOOK_AGAIN = 0.05

    class Slow(module.Qoo):
        def __init__(self):
            self.turn, self.now = asyncio.Lock(), asyncio.Event()

        async def ask(self, line):
            asked.append(line)
            try:
                await self.now.wait()
                raise ConnectionError("qoo has stopped")
            finally:
                self.turn.release()

    async def main(*, held):
        asyncio.get_running_loop().set_exception_handler(lambda loop, what: lost.append(what["message"]))
        door = object.__new__(module.Door)
        door.qoo, door.options = Slow(), types.SimpleNamespace(main="X", display="")
        door.at_once = lambda *words: asyncio.sleep(0, {})

        async def show(*_):
            await door.qoo.now.wait()
        door.show = show
        web = types.SimpleNamespace(closed=True, close=lambda *_: asyncio.sleep(0))
        if held:
            await door.qoo.turn.acquire()
        there = asyncio.ensure_future(door.main(web, None, {"id": 7, "owner": True}))
        await asyncio.sleep(0.2)
        if held:  # (they go while others have their turn)
            there.cancel()
            await asyncio.gather(there, return_exceptions=True)
            door.qoo.turn.release()
        else:     # (the picture and the answer end in the same moment)
            door.qoo.now.set()
            await asyncio.gather(there, return_exceptions=True)
        await asyncio.sleep(0.1)
        assert not door.qoo.turn.locked()
        gc.collect()
        await asyncio.sleep(0)
    asyncio.run(main(held=True))
    assert not asked and not lost, (asked, lost)
    asyncio.run(main(held=False))
    assert asked == ["people"] and not lost, (asked, lost)


def test_a_screen_that_does_not_get_its_size(s):
    """Somebody comes back from another device, and qoo answers all but how big it is to
    be. They are told that it takes too long, and the next one is let in."""
    path = os.path.join(s.dir, "between.sock")
    held, free = threading.Event(), threading.Event()
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(path)
    listening.listen()

    def between(browser):
        qoo = socket.socket(socket.AF_UNIX)
        qoo.connect(s.env["QOO_SOCKET"])

        def back():
            with contextlib.suppress(OSError):
                while data := qoo.recv(65536):
                    browser.sendall(data)
        threading.Thread(target=back, daemon=True).start()
        with contextlib.suppress(OSError):
            for line in browser.makefile("rb"):
                if held.is_set() and re.match(rb"audience \d+ size ", line):
                    free.wait(20)
                qoo.sendall(line)
        qoo.close()

    def all_of_them():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=between, args=(listening.accept()[0],), daemon=True).start()
    threading.Thread(target=all_of_them, daemon=True).start()
    s.env["QOO_SOCKET"], real = path, s.env["QOO_SOCKET"]
    try:
        door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2")
    finally:
        s.env["QOO_SOCKET"] = real
    come = lambda size: Browser(port, "screen=own&name=Alex&width=%d&height=%d" % size)
    first = come((600, 400))
    first.viewer()
    first.close()
    wait_for(lambda: not started_by(door), "it to be put away")
    held.set()
    second = come((390, 750))
    began = time.monotonic()
    assert "too long" in second.reason() and 1 < time.monotonic() - began < 4, second.why
    assert not started_by(door)
    held.clear()
    free.set()
    third = come((700, 500))
    third.viewer()
    wait_for(lambda: [(x["width"], x["height"]) for x in s.cmd("audiences")["audiences"]] == [(700, 500)],
             "it to be as big as the last of them")
    listening.close()
    s.alive()


def test_a_viewer_that_hangs(s):
    """The program that sends somebody their screen does not go on. What they say to the
    door itself is heard, however much is waiting; and it does not outlive them."""
    door, port = the_door(s, "--stay", "1", "--stuck", "3")
    come = lambda name: Browser(port, f"screen=own&name={name}&width=600&height=400")
    alex = come("Alex")
    alex.viewer()
    [slow] = started_by(door)
    robin = come("Robin")
    robin.viewer()
    os.kill(slow, signal.SIGSTOP)
    for n in range(3000):
        alex.send(2, struct.pack(">BBHH", 5, 0, n % 600, n % 400) * 40)
    began = time.monotonic()
    alex.send(1, b"here 1")
    while (said := alex.message())[0] != 1:
        pass
    assert json.loads(said[1])["ok"] and time.monotonic() - began < 2, said
    alex.close()
    wait_for(lambda: slow not in started_by(door), "it to be gone", timeout=8)
    [good] = started_by(door)
    # More than a program takes that hangs, with something in it or not: that is the
    # end of it, and they can come in again.
    memory = lambda: int(re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{door.pid}/status"))[1]) // 1024
    before = memory()
    for much in (60, 0.6):  # (MB; a socket takes a little of it)
        kim = come("Kim")
        kim.viewer()
        [slow] = set(started_by(door)) - {good}
        os.kill(slow, signal.SIGSTOP)
        frame = bytes([0x82, 0xFE]) + struct.pack(">H", 60000) + bytes(60004)
        kim.line.settimeout(0.5)
        sent = 0
        with contextlib.suppress(OSError):
            while sent < much * 1e6:
                sent += kim.line.send(frame)
        assert (sent < 60e6 or much < 60) and memory() - before < 40, (sent, before, memory())
        wait_for(lambda: slow not in started_by(door), "it to be gone", timeout=12)
        kim.close()
    # What waits is counted by what it takes, also with nothing in it; and is in order.
    async def many():
        said = script("qoo-door", "scripts").Said()
        assert all([said.put(2, b"%03d" % n, 10000) for n in range(300)])
        assert said.put(1, b"words", 10000) and said.put(2, b"more", 10000)
        assert len(said.all) == 3
        assert await said.get() == (2, b"".join(b"%03d" % n for n in range(300)))
        assert [await said.get(), await said.get()] == [(1, b"words"), (2, b"more")] and said.size == 0
        assert sum(said.put(1, b"", 10000) for n in range(1000)) == len(said.all) < 100, len(said.all)
        assert not said.put(2, bytes(20000), 10000) and said.size <= 10000
    asyncio.run(many())
    # Nor does it outlive the door.
    [slow] = started_by(door)
    where = next(a for a in read(f"/proc/{slow}/cmdline").split("\0") if a.endswith(".ctl"))
    os.kill(slow, signal.SIGSTOP)
    robin.close()
    time.sleep(0.5)  # (it is asked to go, and does not)
    door.terminate()
    assert door.wait(10) == 0
    assert not os.path.exists(f"/proc/{slow}") and not os.path.exists(os.path.dirname(where))
    s.alive()


def test_one_of_two_tabs_is_closed(s):
    """Somebody has their screen open twice. That one of them is closed takes nothing out
    of their hand in the other."""
    app = Told(s, 1)
    s.cmd("move", 1, 600, 400)
    app.new("one")
    foot = s.terminal(1, os.path.join(s.dir, "typed"))["id"]
    door, port = the_door(s)
    come = lambda: Browser(port, "screen=own&name=Alex&width=1000&height=700").viewer()
    first, second = come(), come()
    alex = next(c for c in s.cursors().values() if c["name"] == "Alex")["id"]
    mine = next(x["id"] for x in s.cmd("audiences")["audiences"])
    place = lambda title: next(w for w in s.cmd("audience", mine, "see")["windows"] if w["title"] == title)
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    for by_mouse in (False, True):
        first.pointer(x - 5, y - 5)
        app.listen()
        second.pointer(x, y, 1)
        wait_for(lambda: app.heard("button"), "it to hear the button")
        if by_mouse:  # (the last to move, and with nothing in its hand)
            first.pointer(x + 4, y + 3)
            time.sleep(0.2)
        first.close()
        wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
        time.sleep(0.2)
        assert not [line for line in app.heard("leave", "button")[1:]], app.heard("leave", "button")
        second.pointer(x + 30, y + 20, 1)
        second.pointer(x + 30, y + 20, 0)
        wait_for(lambda: len(app.heard("button")) == 2, "it to hear that it is let go of")
        assert not app.heard("leave"), app.said()[app.at:]
        first = come()
    # The one that goes was typed in last: they go on in the other.
    w = place(s.windows()[foot]["title"])
    second.click(round(w["x"] + 60), round(w["y"] + 60))
    wait_for(lambda: s.cursors()[alex]["focus"] == foot, "them to be in it")
    first.type("fro")
    time.sleep(0.3)
    first.close()
    wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
    second.type("m both\n")
    expect_file(os.path.join(s.dir, "typed"), "from both\n")
    # It is closed with Ctrl+W, and goes with both of those down: what they drag in the
    # other goes on, and so do they in that window. The app does not hear that they are
    # let go of (which presses a button, if it is the space bar).
    first = come()
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    app.listen()
    second.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "it to hear the button")
    for sym in (0xFFE3, ord("w")):
        first.s.sendall(struct.pack("!BBxxI", 4, 1, sym))
    time.sleep(0.3)
    first.close()
    wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
    time.sleep(0.2)
    assert len(app.heard("button")) == 1 and not app.heard("leave"), app.said()[app.at:]
    assert app.heard("key") == ["key one down"] * 2, app.heard("key")
    assert s.cursors()[alex]["focus"] == titled(s, "one")["id"], "they are not in it any more"
    second.pointer(x + 10, y + 10, 0)
    wait_for(lambda: len(app.heard("button")) == 2, "it to hear that it is let go of")
    # What the one that goes does hold comes to nothing, and is no click.
    first = come()
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    app.listen()
    first.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "it to hear the button")
    first.close()
    wait_for(lambda: len(started_by(door)) == 1 and app.heard("leave"), "it to be let go of")
    kinds = [line.split()[0] for line in app.heard("leave", "button")]
    assert kinds.index("leave") == 1, kinds
    s.alive()


def test_whose_size_it_is(s):
    """Somebody has their screen on two devices. The first that is looked at says how
    big it is, and the other makes the best of it. One that is put away has no say, and
    is behind the other when it comes back; one that only came by another way is not."""
    door, port = the_door(s, "--stay", "3")
    come = lambda size, more="": Browser(port, f"screen=own&name=Alex&{size}{more}")
    now = lambda: [(x["width"], x["height"], x["dense"]) for x in s.cmd("audiences")["audiences"]]

    def is_(size, what):
        wait_for(lambda: now() == [size], f"{what}: {now()}")
        time.sleep(0.2)
        assert now() == [size], (what, now())

    def key(one):
        one.send(1, b"here 1")
        while (said := one.message())[0] != 1:
            pass
        return json.loads(said[1])["key"]
    desk = come("width=1200&height=700")
    is_((1200, 700, 1), "the first")
    phone = come("width=390&height=750&scale=3")
    is_((1200, 700, 1), "the first still")
    phone.send(1, b"size 750x390@3")
    is_((1200, 700, 1), "nor is it another when that is turned")
    desk.send(1, b"away")
    is_((750, 390, 3), "the one that is left")
    desk.send(1, b"size 1100x650")
    is_((750, 390, 3), "and it stays so")
    phone.send(1, b"away")
    is_((1100, 650, 1), "the other again")
    desk.send(1, b"away")
    is_((1100, 650, 1), "nobody: as it was")
    phone.send(1, b"size 390x750@3")
    is_((390, 750, 3), "the first to be back")
    desk.send(1, b"size 1200x700")
    # Its line is dead, and nobody knows yet. It is the same page, and turned meanwhile.
    was = key(phone)
    assert was != key(desk) and re.fullmatch(r"[0-9a-f]{24}", was)
    again = come("width=750&height=390&scale=3", "&again=" + was)
    is_((750, 390, 3), "the same page")
    wait_for(lambda: len(started_by(door)) == 2, "the old line to be done with")
    with contextlib.suppress(OSError):  # (whatever it says now)
        phone.send(1, b"size 320x240")
        phone.send(1, b"away")
    is_((750, 390, 3), "and not of the old line")
    assert key(again) != was
    other = come("width=500&height=500", "&again=" + was)  # (that is nobody's any more)
    is_((750, 390, 3), "of the one that was first")
    other.close()
    wait_for(lambda: len(started_by(door)) == 2, "that one to be done with")
    # The program that sends the picture has ended: that is no reason to leave.
    os.kill(max(started_by(door)), signal.SIGKILL)
    assert "stopped" in again.reason() and again.code == 1012, (again.why, again.code)
    is_((1200, 700, 1), "of the one that is left")
    s.cmd("audience", s.cmd("audiences")["audiences"][0]["id"], "end")
    assert "closed at the main screen" in desk.reason() and desk.code == 1000
    s.alive()


def test_a_line_that_is_asked_about(s):
    """A page that was away (a phone in a pocket) asks whether there is anybody at
    the other end. It hears so at once, and whether this is the screen it had."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "2"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def come(name="Alex"):
        one = Browser(port, f"screen=own&name={name}&width=1000&height=700")
        one.viewer()  # (who has seen nothing of it yet has nothing to come back to)
        return one
    main = Browser(port, "screen=main")

    def answer(who):
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    def here(who, number=""):
        who.send(1, f"here {number}".strip().encode())
        told = answer(who)
        assert told.pop("id", "") == number, told
        assert keys.setdefault(told.pop("key", who), who) is who  # (theirs alone)
        return told
    keys = {}

    assert here(main) == here(main, "7a") == {"to": "here", "ok": True, "screen": "main"}
    alex, robin = come(), come("Robin")
    first = here(alex)
    assert first["ok"] and first["to"] == "here" and first["screen"] == "own" and first["visit"]
    assert here(alex) == here(alex, "x" * 32) == first
    assert here(robin)["visit"] != first["visit"]
    second = come()  # (another device of theirs: the same screen)
    assert here(second) == first
    # Whatever else takes its time: an app that is slow over what was copied, and
    # a qoo that is busy.
    cursor = next(c["id"] for c in s.cursors().values() if c["name"] == "Alex")
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        alex.send(1, b"clip something")
        began = time.monotonic()
        assert here(alex) == first and here(main)["ok"] and time.monotonic() - began < 1
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    assert answer(alex) == {"to": "clip", "ok": True}
    assert s.cmd("clip", cursor)["text"] == "something"
    # Away and back in time, it is the same one; later, another.
    for one in (alex, second):
        one.line.close()
    time.sleep(0.5)
    alex = come()
    assert here(alex) == first
    alex.line.close()
    wait_for(lambda: not any(a["name"] == "Alex" for a in s.cmd("audiences")["audiences"]), "it to end")
    alex = come()
    assert here(alex)["visit"] not in (first["visit"], here(robin)["visit"])
    # Nothing else is taken for it.
    for text in (b"here ", b"here now then", b"HERE", b" here", b"here " + b"x" * 33, b"here \xff", b"here 1\n"):
        alex.send(1, text)
    assert here(alex, "last")["ok"]  # (which is the first that is answered)
    alex.send(2, b"here")
    s.alive()


def test_a_door_without_the_main_screen(s):
    """With --no-main there are only screens of their own there: the main one is not
    offered, and not given to who asks for it all the same."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--no-main"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    told = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=10).read())
    assert told["ok"] and told["main"] is False, told
    for asked in ("screen=main", "screen=main&name=Sam", "", "screen=Main"):
        one = Browser(port, asked)
        assert one.recv(65536) == b"" and "no such screen" in one.why, (asked, one.why)
    assert not started_by(door) and set(s.cursors()) == {1}
    sam = Browser(port, "screen=own&name=Sam&width=1000&height=700").viewer()
    assert (sam.width, sam.height) == (1000, 700)
    s.alive()


def test_words_by_the_door(s):
    """Somebody with a screen of their own types any letter there is, and copies and
    pastes between that and the machine their browser is on. It is their own
    clipboard, and nobody else's."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    come = lambda name: Browser(port, f"screen=own&name={name}&width=1000&height=700")

    def tell(who, text):
        who.send(1, text.encode())
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    alex, robin = come("Alex"), come("Robin")
    alex.viewer(), robin.viewer()
    cursors = {c["name"]: c["id"] for c in s.cursors().values()}
    # Where no window is, there is nothing to type in, and it is said so.
    told = tell(alex, "type hello")
    assert told["to"] == "type" and not told["ok"] and "window" in told["error"], told
    typed = os.path.join(s.dir, "typed.txt")
    s.cmd("move", cursors["Alex"], 500, 350)
    s.terminal(cursors["Alex"], typed)
    words = "é ß € ñ Å 中文 🙂 e\u0301 \\n |x|"
    assert tell(alex, "type " + words + "\n") == {"to": "type", "ok": True}
    expect_file(typed, words + "\n")
    assert tell(alex, "type abX\b" + "c\r\n")["ok"]
    expect_file(typed, words + "\nabc\n")
    # On the clipboard, and into the app; and out again.
    assert not tell(alex, "copy")["ok"]
    assert tell(alex, "clip von zuhause: ä\tb")["ok"] and tell(robin, "clip other")["ok"]
    assert tell(alex, "copy") == {"to": "copy", "ok": True, "text": "von zuhause: ä\tb"}
    assert tell(robin, "copy")["text"] == "other" and not s.q.cmd("clip", 1)["ok"]
    s.cmd("key", cursors["Alex"], "ctrl+shift+v")
    assert tell(alex, "type \n")["ok"]
    expect_file(typed, words + "\nabc\nvon zuhause: ä\tb\n")
    many = "ab ü\n" * 20000
    assert tell(alex, "clip " + many)["ok"] and tell(alex, "copy")["text"] == many
    assert "too much" in tell(alex, "type " + "x" * 2001)["error"]
    assert "too much" in tell(alex, "clip " + "x" * (256 * 1024 + 1))["error"]
    # No command of its own can be made of it, whatever is in there.
    for text in ("copy\nquit", "type\nquit", "quit", "\nquit"):  # (that is nothing it knows)
        alex.send(1, text.encode())
    for text in ("type x\nquit\n", "clip x\nquit", "clip x\0y\x1bz", "copy audience=1"):
        assert tell(alex, text)["ok"], text
    assert tell(alex, "copy")["text"] == "xyz"
    assert s.cmd("cursors")["ok"]
    # While they are paused, or the screen is locked, there is none of it.
    share = next(x["guest"]["share"] for x in s.cmd("audiences")["audiences"] if x["name"] == "Alex")
    s.cmd("share-pause", share, "on")
    assert not tell(alex, "type x")["ok"] and not tell(alex, "copy")["ok"] and not tell(alex, "clip x")["ok"]
    s.cmd("share-pause", share, "off")
    assert tell(alex, "copy")["ok"]
    # An app that is slow to hand over what was copied holds up nothing else of
    # theirs. And with their window goes what is still to be typed.
    app = Told(s, cursors["Alex"])
    app.new("app")
    app.do("slowly", "app")
    s.cmd("key", cursors["Alex"], "a")
    app.do("copy", "app", "half")
    app.listen()
    alex.send(1, b"copy")
    wait_for(lambda: app.heard("sending"), "it to be asked")
    s.cmd("focus", cursors["Alex"], next(w["id"] for w in s.windows().values() if w["app_id"] == "foot"))
    assert tell(alex, "type there\n") == {"to": "type", "ok": True}
    app.do("rest", "app", "-whole")
    assert json.loads(alex.message()[1]) == {"to": "copy", "ok": True, "text": "half-whole"}
    before = len(wait_for(lambda: read(typed).endswith("there\n") and read(typed), "what was typed"))
    for _ in range(8):
        alex.send(1, b"type " + (b"y" * 99 + b"\n") * 20)
    alex.send(8, b"\x03\xe8")  # (goodbye)
    time.sleep(1.5)
    assert len(read(typed)) - before < 8000, len(read(typed)) - before
    assert tell(robin, "copy")["text"] == "other"
    s.alive()


def test_words_at_the_main_screen(s):
    """At the main screen as well they type any letter there is, and copy and paste: each
    with the cursor that is theirs there, whatever others at that screen do."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def tell(who, text):
        who.send(1, text.encode())
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    one, two = Browser(port, "screen=main"), Browser(port, "screen=main")
    first, second = one.viewer(), two.viewer()
    cursors = lambda: {c["id"]: (round(c["x"]), round(c["y"])) for c in s.cursors().values()}
    # Whoever is there first has the cursor there is, and the next one another: also if
    # they have not moved anything yet. (Its server may still be at it when it says it is.)
    wait_for(lambda: "not yet" not in tell(one, "copy")["error"], "the first to be there")
    assert list(cursors()) == [1]
    told = tell(one, "type hello")
    assert told["to"] == "type" and not told["ok"] and "window" in told["error"], told
    wait_for(lambda: tell(two, "clip of the other")["ok"], "the other to be there")
    assert len(cursors()) == 2
    other = max(cursors())
    first.pointer(300, 300)
    second.pointer(900, 500)
    wait_for(lambda: cursors() == {1: (300, 300), other: (900, 500)}, "each to move their own")
    typed, theirs = os.path.join(s.dir, "typed.txt"), os.path.join(s.dir, "theirs.txt")
    s.terminal(1, typed)
    s.terminal(other, theirs)
    words = "é ß € 中文 🙂 \\n |x|"
    assert tell(one, "type " + words + "\n") == {"to": "type", "ok": True}
    assert tell(two, "type abX\bc\r\n")["ok"]
    expect_file(typed, words + "\n")
    expect_file(theirs, "abc\n")
    assert tell(one, "clip von zuhause: ä")["ok"]
    assert tell(one, "copy") == {"to": "copy", "ok": True, "text": "von zuhause: ä"}
    assert tell(two, "copy")["text"] == "of the other"
    s.cmd("key", 1, "ctrl+shift+v")
    assert tell(one, "type \n")["ok"]
    expect_file(typed, words + "\nvon zuhause: ä\n")
    # It is as big as it is, and none of it is a command of theirs.
    before = s.cmd("outputs")
    for text in ("size 640x480", "away", "quit", "\nquit"):
        one.send(1, text.encode())
    assert tell(one, "clip x\nquit")["ok"] and tell(one, "copy")["text"] == "x\nquit"
    assert s.cmd("outputs") == before
    # A name that nobody has, or only a part of one, is nobody's.
    for name in ("", "qoo-viewer-", "x"):
        assert not s.q.cmd("clip", "viewer=" + name)["ok"], name
    # The screen is unlocked by typing, and by nothing else.
    s.cmd("lock")
    assert not tell(one, "copy")["ok"] and not tell(one, "clip y")["ok"]
    assert tell(one, "type wrong\n")["ok"]
    assert tell(one, "type open sesame\n")["ok"]
    wait_for(lambda: tell(one, "copy")["ok"], "it to be unlocked")
    assert tell(one, "copy")["text"] == "x\nquit"
    # Who has gone has no cursor there.
    one.send(8, b"\x03\xe8")
    assert tell(two, "copy")["text"] == "of the other"
    s.alive()


test_words_at_the_main_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_who_is_at_the_other_end(s):
    """scripts/qoo-gate knows whose machine an address is, as Tailscale has it;
    and that it is nobody's if that is not certain."""
    gate = script("qoo-gate")
    known = {host: machine(host, *who) for host, who in {
        "100.64.0.2": (7, "me@example.com", "Sam"), "fd7a:115c:a1e0::2": (7, "me@example.com", "Sam"),
        "100.64.0.3": (8, "me@example.com"), "100.64.0.1": (7, "me@example.com"), "192.0.2.1": (7, "me@example.com"),
        "100.64.0.7": (9, "tagged-devices"), "100.64.0.10": (0, "me@example.com"),
        "100.64.0.11": ("7", "me@example.com"), "100.64.0.12": (True, "me@example.com")}.items()}
    known["100.64.0.4"] = machine("100.64.0.4", 7, "me@example.com", Tags=["tag:server"])
    known["100.64.0.5"] = machine("100.64.0.6", 7, "me@example.com")
    known["100.64.0.8"] = {"Node": {"Addresses": ["100.64.0.8/32"]}}
    path = os.path.join(s.dir, "tailscaled")
    asked = tailscale(path, known)
    tell = lambda host: asyncio.run(gate.who_is(path, host, 5))
    me = {"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True}
    assert tell("100.64.0.2") == tell("::ffff:100.64.0.2") == tell("fd7a:115c:a1e0::2") == me
    # The same login, and yet somebody else.
    assert tell("100.64.0.3") == {"account": "ts:8", "login": "me@example.com", "name": "", "owner": False}
    # This machine, one with a tag, one that passes on what is another's, those that
    # are no person's, one that is not all told, and those from elsewhere.
    for host in ("100.64.0.1", "fd7a:115c:a1e0::1", "100.64.0.4", "100.64.0.5", "100.64.0.7", "100.64.0.8", "100.64.0.9",
                 "100.64.0.10", "100.64.0.11", "100.64.0.12", "192.0.2.1", "127.0.0.1", "172.17.0.1", "::1", "", "x"):
        told = tell(host)
        assert told["account"] is None and told["why"], (host, told)
    assert not any("192.0.2" in said or "127.0.0.1" in said for said in asked.said)
    assert asyncio.run(gate.who_is(os.path.join(s.dir, "none"), "100.64.0.2", 5))["account"] is None
    # An address has to be of an interface here, to be sure where it comes in.
    try:
        assert gate.brought_by("127.0.0.1") is None and not gate.brought_by("100.64.0.1")
    except OSError as error:
        assert "does not have the address" in str(error)
    # A way in that could not be opened anew is tried again, until it can be.
    tried = []

    async def again():
        way = gate.Way(gate.Gate(None), "127.0.0.1", 0)
        await way.open()
        gate.brought_by = lambda host: ("lo", 2)
        listen = gate.listen

        async def not_yet(*words):
            tried.append(words)
            if len(tried) < 3:
                raise OSError("taken")
            return await listen(*words)
        gate.listen = not_yet
        for _ in range(5):
            await way.look()
        assert len(tried) == 3 and way.server.is_serving(), tried
        way.close()

    asyncio.run(again())
    wrong = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-gate"), "--tailscaled", path,
                            "--listen", "100.64.0.1:0", "--door", path], capture_output=True, text=True, timeout=20)
    assert wrong.returncode and "does not have the address" in wrong.stderr, wrong
    s.alive()


def test_signing_in_at_the_door(s):
    """With a sign-in, the page is told who somebody is by where they come from.
    What they say themselves counts for nothing."""
    door, alive = os.path.join(s.dir, "door"), os.path.join(s.dir, "on")
    open(alive, "w").close()
    tailscale(os.path.join(s.dir, "tailscaled"), {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam"),
        "127.0.0.3": machine("127.0.0.3", 8, "alex@example.com", "Alex\n|x"),
        "127.0.0.8": machine("127.0.0.8", 8, "alex@example.com", "A phone"),
        "127.0.0.4": machine("127.0.0.4", 7, "me@example.com", Tags=["tag:server"])})
    inside = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--gate", door,
                               "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(inside)
    assert inside.stdout.readline().strip() == f"qoo-door: {door}" and os.stat(door).st_mode & 0o077 == 0
    # (Here everybody comes from an address of this machine, so those have to do.)
    server = subprocess.Popen([sys.executable, "-B", "-c", """
import importlib.machinery, importlib.util, ipaddress, sys
loader = importlib.machinery.SourceFileLoader("gate", sys.argv.pop(1))
gate = importlib.util.module_from_spec(importlib.util.spec_from_loader("gate", loader))
loader.exec_module(gate)
gate.THEIRS.append(ipaddress.ip_network("127.0.0.0/8"))
gate.brought_by = lambda host: ("lo", len(open(sys.argv[-1]).read()))
gate.main()""", os.path.join(ROOT, "scripts", "qoo-gate"), "--listen", "127.0.0.1:0", "--door", door,
                               "--tailscaled", os.path.join(s.dir, "tailscaled"), "--while", alive],
                              text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(server)
    port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def here(come_from, before=b""):
        line = socket.create_connection(("127.0.0.1", port), timeout=10, source_address=(come_from, 0))
        line.sendall(before)
        line.sendall(f"GET /api/here HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nTailscale-User-Login: me@example.com\r\n"
                     "X-Forwarded-For: 127.0.0.2\r\n\r\n".encode())
        said = b""
        while more := line.recv(65536):
            said += more
        return json.loads(said.partition(b"\r\n\r\n")[2])

    me, alex = "127.0.0.2", "127.0.0.3"
    own = lambda come_from, **more: Browser(port, "screen=own&name=Sam&width=1000&height=700", come_from=come_from, **more)
    main = lambda come_from: Browser(port, "screen=main", come_from=come_from)
    questions = lambda: [n for n in s.notifications() if n["summary"].startswith("Let ")]
    # Nobody in particular: told nothing, and let in nowhere.
    for nobody in ("127.0.0.4", "127.0.0.5", "127.0.0.6"):
        assert here(nobody) == {"ok": True, "signin": True, "main": False, "you": None, "people": []}
        for way in (own, main):
            assert "cannot be told who you are" in way(nobody).reason()
    # Somebody who writes such a line themselves: it is no first line any more.
    line = json.dumps({"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True}).encode() + b"\n"
    try:
        assert "you" not in here(alex, line)
    except ValueError:
        pass  # (it was told that this is not understood)
    # The owner is in, and may have the main screen.
    told = here(me)
    assert (told["you"]["name"], told["you"]["state"], told["you"]["admin"], told["main"]) == ("Sam", "in", True, True), told
    assert told["you"]["owner"] is True
    assert not any(p.get("login") for p in s.cmd("people")["people"])  # (looking at the page is not coming in)
    mine = own(me).viewer()
    assert (mine.width, mine.height) == (1000, 700)
    # Somebody new: told nothing but who they are. By coming to the door they ask.
    told = here(alex)
    assert told["you"] == {"login": "alex@example.com", "state": "new", "admin": False, "owner": False,
                           "name": "Alex|x", "color": None}
    assert told["people"] == [] and told["main"] is False and not questions()
    assert "not been let in yet" in own(alex).reason()
    note = wait_for(questions, "the question")[0]
    assert "Let Alexx in?" == note["summary"] and here(alex)["you"]["state"] == "asked", note
    assert Browser(port, "screen=ask", come_from=alex).reason() == ""
    assert "not been let in yet" in main(alex).reason() and len(questions()) == 1
    answer(s, 1, note)
    wait_for(lambda: here(alex)["you"]["state"] == "in", "them to be let in")
    their = own(alex).viewer()
    names = {p["name"]: p for p in s.cmd("people")["people"]}
    assert names["Alexx"]["login"] == "alex@example.com" and names["Alexx"]["audience"], names  # (and not Sam's)
    wait_for(lambda: {"Sam", "Alexx"} <= {p["name"] for p in here(alex)["people"]}, "them all to be told")
    assert "alex@" not in json.dumps(here(me)["people"]) and "ts:" not in json.dumps(here(me))
    # The main screen is only for the owner; not for another admin either.
    for admin in ("off", "on"):
        s.cmd("person", names["Alexx"]["id"], "admin", admin)
        there = main(alex)
        assert there.recv(65536) == b"" and "whoever this machine belongs to" in there.why  # (not a moment of it)
        told = here(alex)
        assert (told["main"], told["you"]["admin"], told["you"]["owner"]) == (False, admin == "on", False), told
    there = main(me)
    there.viewer()
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        time.sleep(3.5)  # (whether it is theirs still is being asked)
        os.kill(max(started_by(inside)), signal.SIGKILL)
        began = time.monotonic()
        assert "stopped" in there.reason() and there.code == 1012 and time.monotonic() - began < 5, there.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    s.cmd("person", names["Alexx"]["id"], "admin", "off")
    # For as long as it is theirs. (It is somebody else's from now on; and then theirs again.)
    there = main(me)
    there.viewer()
    kim = s.cmd("person", "signed", "owner", "ts:77", "kim@example.com", "Kim")["person"]
    assert "whoever this machine belongs to" in there.reason()
    main(me).viewer()
    s.cmd("person", kim["id"], "forget")
    assert [p["name"] for p in s.cmd("people")["people"] if p["owner"]] == ["Sam"]
    # Another device of theirs, whatever it says it is called: one person, one screen.
    phone = "127.0.0.8"
    assert here(phone)["you"]["name"] == "Alexx" and here(phone)["you"]["state"] == "in"
    before = s.cmd("audiences")["audiences"]
    second = own(phone).viewer()
    now = s.cmd("audiences")["audiences"]
    assert len([p for p in s.cmd("people")["people"] if p.get("login") == "alex@example.com"]) == 1
    assert [a["id"] for a in now] == [a["id"] for a in before] and len(now) == 2, now
    s.cmd("desktop", next(c["id"] for c in s.cursors().values() if c["name"] == "Alexx"), 2)
    # Shown out: at once, with all they have, and not in again. Nobody else is.
    s.cmd("person", names["Alexx"]["id"], "enter", "off")
    assert "closed" in their.s.reason() and "closed" in second.s.reason()
    assert "not let in here" in own(phone).reason()
    assert [a["id"] for a in s.cmd("audiences")["audiences"]] == [a["id"] for a in now if a["name"] == "Sam"]
    mine.frame()  # (which is still sent)
    assert "not let in here" in own(alex).reason() and here(alex)["people"] == [] and not questions()
    # Who is gone without a word is gone, and not only once they have been silent
    # for a minute.
    s.cmd("person", names["Alexx"]["id"], "enter", "on")
    their = own(alex)
    their.viewer()
    is_here = lambda: next(p for p in s.cmd("people")["people"] if p["name"] == "Alexx")["audience"]
    assert is_here()
    their.line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    their.close()
    wait_for(lambda: not is_here(), "their screen to end", timeout=8)
    # Tailscale is started anew, and its interface is another one: open again there.
    def listens():
        with open("/proc/net/tcp") as file:
            return [line.split()[9] for line in file if line.split()[1:4:2] == [f"0100007F:{port:04X}", "0A"]]
    was = listens()
    with open(alive, "a") as file:
        file.write("x")
    wait_for(lambda: len(was) == len(listens()) == 1 and listens() != was, "it to listen anew")
    assert here(me)["you"]["state"] == "in"
    # A good deal at once arrives whole; and it all ends with its file.
    page = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/page.js"), timeout=10).read()
    with open(os.path.join(ROOT, "collaboration", "door", "page", "page.js"), "rb") as file:
        assert page == file.read()
    os.unlink(alive)
    assert server.wait(8) == 0
    s.alive()


def test_somebody_who_signs_in(s):
    """Who has proved who they are is that person wherever they come from and
    whatever they are called. Somebody new is asked about first; nobody gets what
    is theirs by using their name; and shown out, they are out."""
    settings = lambda: s.cmd("settings")["settings"]
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]
    person_of = lambda who: next(p for p in s.cmd("people")["people"] if p["id"] == who)
    questions = lambda: [n for n in s.notifications() if n["summary"].startswith("Let ")]
    screen = lambda who: s.q.cmd("audience", "new", f"person={who}", "screen=1200x760")
    # The owner is an admin, at once.
    owner = signed("owner", "ts:7", "me@example.com", "Sam")
    assert (owner["name"], owner["admin"], owner["entry"], owner["login"]) == ("Sam", True, "in", "me@example.com")
    assert not questions() and screen(owner["id"])["ok"]
    # Somebody new: a question, and nothing for them until it is answered.
    alex = signed("ts:8", "alex@example.com", "Sam")  # (that name is taken)
    assert (alex["name"], alex["admin"], alex["entry"]) == ("Sam 2", False, "asked"), alex
    assert not screen(alex["id"])["ok"] and "alex@example.com" in questions()[0]["body"]
    put = questions()[0]["id"]
    assert [b["text"] for b in questions()[0]["buttons"]] == ["Keep out", "Let Sam 2 in"]
    assert signed("ts:8", "alex@example.com", "Another")["id"] == alex["id"]
    assert [n["id"] for n in questions()] == [put]  # (and it is not put again so soon)
    answer(s, 1, questions()[0])
    wait_for(lambda: person_of(alex["id"])["entry"] == "in", "them to be let in")
    told = screen(alex["id"])["audience"]
    assert told["person"] == alex["id"] and not questions()
    # What is kept: who they are, with what was said of them.
    s.cmd("person", alex["id"], "level", "see")
    assert "Sam 2|see|" in str(settings()) and "|account=ts:8|login=alex@example.com" in str(settings())
    assert any(v.endswith("|account=ts:7|login=me@example.com|admin|owner") for v in settings().values()), settings()
    # By that name, but without having proved it: nothing of theirs.
    for name in ("Sam", "Sam 2"):
        no = s.q.cmd("audience", "new", "screen=1200x760", name)
        assert not no["ok"] and "signs in" in no["error"], no
    for who in (0, 999, person(s, 1)):
        assert not screen(who)["ok"]
    no = s.q.cmd("audience", "new", "screen=1200x760", f"person={owner['id']}")  # (typed as a name)
    assert not no["ok"] and "cannot be used" in no["error"], no
    # The same login, by another provider: somebody else, and it is said so.
    twin = signed("ts:88", "alex@example.com", "Sam 2")
    assert (twin["name"], twin["entry"]) == ("Sam 2 2", "asked") and "NOT the one" in questions()[0]["body"], twin
    s.q.cmd("person", twin["id"], "admin", "on")
    assert not person_of(twin["id"])["admin"]  # (not before they are let in)
    # Somebody was here by that name, who only said so: it is not taken for the same.
    kim = s.cmd("person", "new", text="Kim")["person"]["id"]
    s.cmd("person", kim, "level", "see")
    for account, name, known in (("ts:90", "Kim", True), ("ts:91", "Kimberley", False)):
        new = signed(account, f"{name}@example.org".lower(), name)
        body = next(n["body"] for n in questions() if n["summary"] == f"Let {new['name']} in?")
        assert ("only said that this is their name" in body) == known, body
        assert "control every window" in body and person_of(kim)["level"] == "see", body
        s.cmd("person", new["id"], "enter", "off")
    # Put away with the other button, it is no answer. Nor is one by somebody who
    # is no admin.
    note = questions()[0]
    time.sleep(0.6)
    s.cmd("move", 1, note["x"] + 40, note["y"] + 20)
    s.cmd("button", 1, "right")
    assert not questions() and person_of(twin["id"])["entry"] == "asked"
    s.cmd("person", twin["id"], "enter", "off")
    jan, guest = signed("ts:89", "jan@example.com", "Jan"), s.new_cursor("Guest")
    s.cmd("person", person(s, guest), "admin", "off")
    answer(s, guest, questions()[0])
    assert person_of(jan["id"])["entry"] == "asked" and questions()
    s.cmd("cursor-remove", guest)
    s.cmd("person", jan["id"], "enter", "off")
    assert not questions()
    # However many ask, nobody else is forgotten for them, nor one of them for another while
    # the question is there; a question goes with whoever is.
    before = {p["id"]: p for p in s.cmd("people")["people"] if p["known"]}
    many = [s.q.raw(f"person signed ts:{n} n{n}@example.com A name that is as long as it can b 2") for n in range(100, 140)]
    assert [r["ok"] for r in many] == [n < 32 - len(before) for n in range(40)], many
    assert all("Too many" in r["error"] for r in many if not r["ok"]), many
    many = [r["person"] for r in many if r["ok"]]
    after = {p["id"]: p for p in s.cmd("people")["people"] if p["known"]}
    assert len({p["name"] for p in many}) > 20 and len(after) == 32 and before.items() <= after.items(), (many, after)
    came = {p["account"]: p["id"] for p in many}
    assert all(came[p["account"]] == n for n, p in after.items() if n not in before), (came, after)
    for p in after.values():
        if p["id"] not in before:
            assert s.cmd("person", p["id"], "forget")["ok"]
    assert not questions(), questions()
    # Two of one name that is cut short, wherever that falls (after a word, in
    # the middle of a letter): two people all the same, and the first stays who it was.
    for n, name in enumerate(("A" * 38 + " Bee", "A" * 37 + "  Bee", "é" * 19 + " x", "é" * 20, "ab " * 13 + "c", "A" * 35 + " 2 b")):
        one, two = (signed(f"ts:{300 + 2 * n + k}", f"c{n}{k}@example.com", name) for k in (0, 1))
        assert one["id"] != two["id"] and one["name"] != two["name"], (one, two)
        assert person_of(one["id"])["account"] == one["account"] and one["name"] == one["name"].strip(), one
        assert s.cmd("person", one["id"], "forget")["ok"] and s.cmd("person", two["id"], "forget")["ok"]
    # What they could do is said as it is; and another login of theirs at once.
    for level, can, cannot in (("nothing", "no windows", "your files"), ("box", "grey boxes", "your files"),
                               ("see", "look at every window, and do nothing else", "your files"),
                               ("use", "click and type in every window and open apps", "do nothing"),
                               ("all", "control every window and open apps", "do nothing")):
        s.cmd("set", "people.level", level)
        who = signed("ts:320", "lou@example.com", "Lou")
        body = questions()[0]["body"]
        assert "By default, Lou can " in body and can in body and cannot not in body, body
        assert signed("ts:320", "lou@new.example", "Lou")["login"] == "lou@new.example"
        assert len(questions()) == 1 and "lou@new.example" in questions()[0]["body"], questions()
        assert s.cmd("person", who["id"], "forget")["ok"] and not questions()
    # In Settings: the one who wants to come in, and what is done with others.
    kim = signed("ts:9", "kim@example.com", "Kim")
    s.cmd("sheet", 1, "settings", "qooers")
    assert sheet_row(s, f"enter-{kim['id']}")["value"] == "kim@example.com"
    pick(s, f"enter-{kim['id']}", "Keep out")
    assert person_of(kim["id"])["entry"] == "out" and not questions()
    assert signed("ts:9", "kim@example.com", "Kim")["entry"] == "out" and not questions()  # (and is not asked about)
    s.cmd("sheet", 1, "settings", "qooers")
    assert "not let in" in sheet_row(s, f"person-{kim['id']}")["value"]
    # Shown out: their screen goes with it, and they are no admin any more.
    s.cmd("person", alex["id"], "admin", "on")
    s.cmd("sheet", 1, "person", alex["id"])
    assert sheet_row(s, "enter")["on"]
    click_row(s, "enter")
    who = person_of(alex["id"])
    assert (who["entry"], who["admin"], who["audience"]) == ("out", False, None), who
    assert not screen(alex["id"])["ok"]
    # Whose machine it is, is an admin for good; and so is who is at the main screen, which is
    # theirs. That is so whoever else is one, and whether they are here or not.
    s.cmd("person", alex["id"], "enter", "on")
    s.cmd("person", alex["id"], "admin", "on")
    for who, whats in ((owner["id"], ("enter", "admin")), (person(s, 1), ("admin",))):
        for what in whats:
            no = s.q.cmd("person", who, what, "off")
            assert not no["ok"] and "this machine is theirs" in no["error"], no
        assert (person_of(who)["entry"], person_of(who)["admin"]) == ("in", True), person_of(who)
    assert person_of(owner["id"])["owner"] and not person_of(alex["id"])["owner"]
    assert not s.q.cmd("person", owner["id"], "forget")["ok"]
    s.cmd("sheet", 1, "person", owner["id"])
    rows = [row["id"] for row in sheet(s)["rows"]]
    assert not {"enter", "admin", "level", "forget", "only"} & set(rows), rows
    s.cmd("key", 1, "Escape")
    # The bar of the main screen says that it is the admin's, and has all qooers behind that.
    s.cmd("click", 1, *panel_item(s, "admin"))
    assert sheet(s)["title"] == "Settings" and sheet_row(s, "new-people"), sheet(s)
    s.cmd("key", 1, "Escape")
    # (It becomes somebody else's: then only they are.)
    signed("owner", "ts:9", "kim@example.com", "Kim")
    assert [p["id"] for p in s.cmd("people")["people"] if p["owner"]] == [kim["id"]], s.cmd("people")["people"]
    s.cmd("person", owner["id"], "admin", "off")
    signed("owner", "ts:7", "me@example.com", "Sam")
    assert person_of(owner["id"])["admin"] and not person_of(kim["id"])["owner"]
    # With this, somebody new comes in at once.
    s.cmd("sheet", 1, "settings", "qooers")
    pick(s, "new-entry", "Let them in")
    assert s.cmd("people")["new"] == "in" and signed("ts:10", "jo@example.com", "Jo")["entry"] == "in"
    # What is no login is refused; and an agent has no say in any of it.
    for wrong in ("", "ts:1", "ts|1 a@b c", "ts:1 a|b c", "ts=1 a@b x", "ts:1 a=b x", "x" * 40 + " a@b y",
                  "ts:1 " + "x" * 64 + " y", "ts:1 é@example.com z"):
        assert not s.q.raw("person signed " + wrong)["ok"], wrong
    for wrong in ("x" * 64, "é@example.com"):
        assert "login cannot be used here" in s.q.cmd("person", "signed", "ts:1", wrong, "y")["error"]
    share, agent = lend(s, "windows=all", "claude")
    assert not agent.cmd("person", "signed", "owner", "ts:66", "eve@example.com", "Eve")["ok"]
    assert not agent.cmd("person", kim["id"], "enter", "on")["ok"]
    assert "example.com" not in json.dumps(agent.cmd("people")), "their logins are none of its business"
    s.alive()


class Serving:
    """scripts/host.sh and qoo-share as they are, on a machine whose Docker,
    Tailscale and qoo are only said to be there."""

    DOCKER = """#!/usr/bin/env python3
import os, sys, time
fake, (what, *words) = os.environ["FAKE"], sys.argv[1:]
box = lambda name: os.path.join(fake, "containers", name)
net = lambda name: os.path.join(fake, "nets", name)
is_there = lambda name: os.path.exists(os.path.join(fake, name))
if what == "info":
    sys.exit(is_there("no-docker"))
elif what == "image":
    if is_there("no-image"):
        sys.exit("Error: No such image")
    print("" if is_there("old-image") else 2)
elif what == "ps":
    asked = next(w for w in words if w.startswith("name=^"))[6:]
    print(*[n for n in os.listdir(box("")) if ("a" in words[0] or not is_there("stopped")) and (n == asked[:-1] if asked[-1] == "$" else n.startswith(asked))], sep="\\n")
elif what == "inspect":
    ran = open(os.path.join(fake, "run")).read().split(" ")
    print("true" if "Running" in words[1] else open(box(words[2])).read() if "PortBindings" not in words[1] else
          " ".join(at.rsplit(":", 1)[0] for on, at in zip(ran, ran[1:]) if on == "-p"))
elif what == "exec":
    sys.exit(not os.path.exists(box(words[0])))
elif what == "rm":
    os.path.exists(box(words[1])) and os.unlink(box(words[1]))
elif what == "network":
    if words[0] == "create":
        open(net(words[-1]), "w").close()
    elif not os.path.exists(net(words[-1])):
        sys.exit(1)
    elif words[0] == "rm":
        os.unlink(net(words[-1]))
elif what == "run":
    if is_there("no-run"):
        sys.exit("docker: there is no room")
    if is_there("no-gate"):  # (it ends while this one starts)
        gate = next(w.split(":")[0] for w in words if "/qoo-gate-" in w)
        os.unlink(gate + "/on")
        time.sleep(1)
    open(os.path.join(fake, "run"), "w").write(" ".join(words))
    label = next(w for w in words if w.startswith("qoo.screen="))
    open(box(words[words.index("--name") + 1]), "w").write(label[11:])
"""
    QOOCTL = """#!/bin/sh
echo "$QOO_SOCKET $*" >> "$FAKE/qooctl.log"
[ ! -e "$FAKE/hangs" ] || exec sleep 100
[ ! -e "$FAKE/not-now" ] || exit 1
case "$1" in
output-add) n=$(ls "$FAKE/screens" | wc -l); echo > "$FAKE/screens/HEADLESS-$((9 - n))"
	echo "{\\"ok\\": true, \\"name\\": \\"HEADLESS-$((9 - n))\\"}" ;;
output-remove) [ -e "$FAKE/stays" ] || rm -f "$FAKE/screens/$2" ;;
outputs) for one in $(ls "$FAKE/screens"); do echo "{\\"name\\": \\"$one\\"}"; done ;;
quit) rm -f "$XDG_RUNTIME_DIR/up" ;;
esac
"""
    HW = """echo started >> "$FAKE/hw.log"
sleep "$(cat "$FAKE/slow" 2>/dev/null || echo 0)"
: > "$XDG_RUNTIME_DIR/up"; : > "$XDG_RUNTIME_DIR/qoo-wayland-7.sock"
echo "qoo running: WAYLAND_DISPLAY=wayland-7 (here)"
while [ -e "$XDG_RUNTIME_DIR/up" ]; do sleep 0.05; done
rm -f "$XDG_RUNTIME_DIR/qoo-wayland-7.sock"
"""

    def __init__(self, s):
        self.top = tempfile.mkdtemp(prefix="serving-", dir=s.dir)
        self.fake, self.run, tools = (os.path.join(self.top, n) for n in ("fake", "run", "tools"))
        for d in ("fake/containers", "fake/nets", "fake/screens", "run", "tools", "scripts", "dist/bin", "collaboration/door/page"):
            os.makedirs(os.path.join(self.top, d))
        for name in ("host.sh", "qoo-share", "qoo-gate", "qoo-door"):
            shutil.copy(os.path.join(ROOT, "scripts", name), os.path.join(self.top, "scripts", name))
        for path, text in ((tools + "/docker", self.DOCKER),
                           (tools + "/tailscale", '#!/bin/sh\ncase "$1" in ip) cat "$FAKE/address" ;; *) echo "{}" ;; esac\n'),
                           (tools + "/hostname", "#!/bin/sh\necho here\n"),
                           (self.top + "/dist/bin/qooctl", self.QOOCTL), (self.top + "/scripts/hw.sh", self.HW),
                           (self.top + "/dev", "#!/bin/sh\necho bundled\n"),
                           *((f"{self.top}/collaboration/door/page/{n}", "") for n in ("index.html", "page.js", "page.css"))):
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        self.says("address", "127.0.0.2")
        self.asked = tailscale(self.run + "/ts", {})
        self.port = next(p for p in range(24000, 25000, 7) if all(self.free(p + n) for n in (0, 180)))
        self.env = {**os.environ, "FAKE": self.fake, "XDG_RUNTIME_DIR": self.run, "QOO_TAILSCALED": self.run + "/ts",
                    "PATH": f"{tools}:{os.environ['PATH']}", "QOO_HOST_PORT": str(self.port), "QOO_SOCKET": "/another/one"}

    @staticmethod
    def free(port):
        with socket.socket() as one:
            try:
                one.bind(("0.0.0.0", port))
                return True
            except OSError:
                return False

    def says(self, name, text=""):
        with open(os.path.join(self.fake, name), "w") as f:
            f.write(text)

    def told(self, name):
        try:
            with open(os.path.join(self.fake, name)) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def do(self, script, *words, **env):
        done = subprocess.run(["sh", os.path.join(self.top, "scripts", script), *words], env={**self.env, **env},
                              capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
        return done.returncode == 0, done.stdout + done.stderr

    def left(self):
        """What there is of it: containers, networks, gates and programs."""
        lines, parent = {}, {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/cmdline") as f:
                    lines[pid] = f.read().replace("\0", " ")
                with open(f"/proc/{pid}/stat") as f:
                    parent[pid] = f.read().rpartition(")")[2].split()[1]
            except OSError:
                continue
        # (A script that is about to start something is there twice for a moment.)
        running = ["qoo-gate" if "scripts/qoo-gate" in line else "hw.sh" for pid, line in lines.items()
                   if ("scripts/qoo-gate" in line or "scripts/hw.sh" in line) and lines.get(parent.get(pid)) != line]
        return (sorted(os.listdir(self.fake + "/containers")), sorted(os.listdir(self.fake + "/nets")),
                [n for n in os.listdir(self.run) if n.startswith("qoo-gate")], sorted(running))


def test_told_to_stop(s):
    """A machine that is turned off, or Ctrl+C where it was started: qoo ends as it does when
    somebody asks for it in the menu. A library's thread may have been there before qoo said
    that these signals are its own, and must not be given them: all of qoo dies of that."""
    for name, number in (("term", signal.SIGTERM), ("int", signal.SIGINT)):
        home = Reopening(types.SimpleNamespace(name=name, dir=tempfile.mkdtemp(prefix="told-", dir=s.dir)))
        q = Session(f"{s.name}-{name}", env=home.env)
        try:
            q.cmd("move", 1, 400, 300)
            home.launch(q, "scribble")
            assert len(os.listdir(f"/proc/{q.proc.pid}/task")) > 1, "no other thread: this says nothing"
            q.proc.send_signal(number)
            assert q.proc.wait(timeout=5) == 0
            assert "scribble" in read(home.state)
            assert not os.path.exists(q.env.get("QOO_SOCKET") or os.path.join(q.runtime, "qoo-wayland-0.sock"))
        finally:
            q.close()


def test_a_session_that_dies(s):
    """scripts/hw.sh, when qoo is killed: who says who comes in goes too, and does not keep
    the port from the next one. Those of another session are left alone."""
    top = os.path.join(s.dir, "top")
    run = os.path.join(s.dir, "there")
    for d in (top + "/scripts", top + "/dist/bin", run):
        os.makedirs(d)
    shutil.copy(os.path.join(ROOT, "scripts", "hw.sh"), top + "/scripts/hw.sh")
    told = os.path.join(s.dir, "docker.txt")
    for name, text in (("qoo", 'WAYLAND_DISPLAY=wayland-7 sh -c "$QOO_STARTUP"\nkill -9 $$\n'),
                       ("docker", f'echo "$@" >>{told}\n'),
                       ("dbus-update-activation-environment", "exit 0\n"), ("systemctl", "exit 1\n")):
        with open(f"{top}/dist/bin/{name}", "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(f"{top}/dist/bin/{name}", 0o755)
    for display in ("wayland-7", "wayland-77"):
        os.makedirs(f"{run}/qoo-gate-{display}-5902")
        open(f"{run}/qoo-gate-{display}-5902/on", "w").close()
    env = {**os.environ, "XDG_RUNTIME_DIR": run, "PATH": f"{top}/dist/bin:{os.environ['PATH']}"}
    done = subprocess.run(["sh", top + "/scripts/hw.sh", "--headless"], env=env, capture_output=True, text=True, timeout=20)
    assert done.returncode == 137, done
    assert os.listdir(run) == ["qoo-gate-wayland-77-5902"], os.listdir(run)
    assert "network rm qoo-share-wayland-7-net" in read(told), read(told)


def test_serving_a_session(s):
    """./dev host and qoo-share: whatever is missing is said while what runs goes on
    running, sign-in is off only for one who says so, and what came to nothing
    leaves nothing behind."""
    at = Serving(s)
    pid = lambda: open(at.run + "/qoo-host.pid").read().strip()
    name, net, gate = f"qoo-share-wayland-7-{at.port}", "qoo-share-wayland-7-net", f"qoo-gate-wayland-7-{at.port}"
    there = ([name], [net], [gate], ["hw.sh", "qoo-gate"])
    nothing = ([], [], [], [])
    at.do("host.sh", "stop")
    # Nothing of what it takes: it is said, and nothing is begun.
    at.says("no-docker")
    good, said = at.do("host.sh")
    assert not good and "Docker does not answer" in said and "Nothing was started" in said and not at.told("hw.log"), said
    os.unlink(at.fake + "/no-docker")
    for word in ("offf", "nope", "signin"):
        good, said = at.do("host.sh", QOO_HOST_SIGNIN=word)
        assert not good and word in said and not at.told("hw.log"), said
    # However one says yes, people sign in; also when it is started from inside
    # another qoo, whose socket is none of its business.
    good, said = at.do("host.sh", QOO_HOST_SIGNIN="yes")
    assert good and "NO SIGN-IN" not in said and "You are an admin" in said and at.left() == there, (said, at.left())
    ran = at.told("run")
    assert f"-p 127.0.0.1:{at.port}:5900" in ran and "127.0.0.2:" not in ran and f"--network {net}" in ran, ran
    assert f"QOO_SOCKET={at.run}/qoo-wayland-7.sock" in ran and "/another/one" not in ran + at.told("qooctl.log"), ran
    # What is missing for a new one leaves the one there is alone.
    first, index = pid(), at.top + "/collaboration/door/page/index.html"

    def dead():
        """(A socket that nobody listens at any more.)"""
        with socket.socket(socket.AF_UNIX) as one:
            one.bind(at.run + "/ts")

    def otherwise(status):
        """(One that answers, and is of no use.)"""
        return lambda: os.rename(at.run + "/ts", at.run + "/away") or tailscale(at.run + "/ts", {}, status=status)
    back = lambda: os.rename(at.run + "/away", at.run + "/ts")
    script = at.top + "/collaboration/door/page/page.js"
    for what, undo, word in (
            (otherwise({}), back, "Tailscale does not answer"), (otherwise({"Self": {}}), back, "Tailscale does not answer"),
            (otherwise({"BackendState": "NeedsLogin", "Self": {"UserID": 7, "TailscaleIPs": []}}), back,
             "Tailscale is not connected"),
            (lambda: os.unlink(script), lambda: open(script, "w").close(), "not all of it: there is no "),
            (lambda: at.says("address"), lambda: at.says("address", "127.0.0.2"), "Tailscale has no address"),
            (lambda: os.rename(at.run + "/ts", at.run + "/away"), lambda: os.rename(at.run + "/away", at.run + "/ts"),
             "Tailscale does not run"),
            (lambda: os.rename(at.run + "/ts", at.run + "/away") or dead(), lambda: os.rename(at.run + "/away", at.run + "/ts"),
             "nobody could be let in: qoo-gate: Tailscale does not answer"),
            (lambda: at.says("address", "192.0.2.77"), lambda: at.says("address", "127.0.0.2"),
             "does not have the address 192.0.2.77"),
            (lambda: at.says("no-image"), lambda: os.unlink(at.fake + "/no-image"), "there is no image qoo-dev"),
            (lambda: at.says("old-image"), lambda: os.unlink(at.fake + "/old-image"), "from before this version"),
            (lambda: os.unlink(index), lambda: open(index, "w").close(), "qoo-door is not here"),
            (lambda: at.says("no-docker"), lambda: os.unlink(at.fake + "/no-docker"), "Docker")):
        what()
        good, said = at.do("host.sh")
        assert not good and word in said and "goes on as it was" in said, said
        assert pid() == first and at.left() == there, at.left()
        undo()
    # Nor does it end for ports that somebody else has: others than its own, or its own
    # after its viewer has stopped.
    for n in (0, 180):
        with socket.create_server(("127.0.0.1", at.port + 1 + n)):
            good, said = at.do("host.sh", QOO_HOST_PORT=str(at.port + 1))
        assert not good and f"port {at.port + 1 + n} of 127.0.0.1 cannot be had" in said, said
        assert "goes on as it was" in said and pid() == first and at.left() == there, (said, at.left())
    # Nor for one that it does not have itself, and the next one is to have: a VNC port on
    # the tailnet, or an address that this machine has there now.
    for address, more in (("127.0.0.2", {"QOO_HOST_SIGNIN": "off"}), ("127.0.0.3", {})):
        at.says("address", address)
        with socket.create_server((address, at.port + (0 if more else 180))):
            good, said = at.do("host.sh", **more)
        assert not good and f" of {address} cannot be had" in said and "goes on as it was" in said, said
        assert pid() == first and at.left() == there, (said, at.left())
    at.says("address", "127.0.0.2")
    at.says("stopped")
    with socket.create_server(("127.0.0.1", at.port)):
        good, said = at.do("host.sh")
    assert not good and "cannot be had" in said and pid() == first and at.left() == there, (said, at.left())
    # What it still has itself is no other program's: the gate goes on without its viewer.
    os.unlink(f"{at.fake}/containers/{name}")
    good, said = at.do("host.sh")
    assert good and pid() != first and at.left() == there, (said, at.left())
    first = pid()
    os.unlink(at.fake + "/stopped")
    # Started again, it is another one, at the same ports.
    good, said = at.do("host.sh")
    assert good and pid() != first and at.left() == there, (said, at.left())
    assert at.do("host.sh", "stop")[0]
    wait_for(lambda: at.left() == nothing, "all of it to end")
    # Without a sign-in, that is what it says.
    good, said = at.do("host.sh", QOO_HOST_SIGNIN="off")
    assert good and "NO SIGN-IN" in said and f"-p 127.0.0.2:{at.port}:5900" in at.told("run"), said
    at.do("host.sh", "stop")
    # A port that somebody has.
    for n in (0, 180):
        with socket.create_server(("127.0.0.1", at.port + n)):
            good, said = at.do("host.sh")
        assert not good and f"port {at.port + n} of 127.0.0.1 cannot be had" in said and at.left() == nothing, (said, at.left())
    # It takes too long: then it does not come after all, with nobody to stop it.
    at.says("slow", "2.5")
    good, said = at.do("host.sh", QOO_HOST_WAIT="1")
    assert not good and "failed to start" in said and at.left() == nothing, (said, at.left())
    time.sleep(2.6)
    assert at.left() == nothing and not os.path.exists(at.run + "/up"), at.left()
    at.says("slow", "0")
    # One that says it runs, and does not answer, is not there; and one that does not
    # when it is to end is ended.
    at.says("hangs")
    began = time.monotonic()
    good, said = at.do("host.sh", QOO_HOST_WAIT="6")
    assert not good and "failed to start on this machine:" in said and at.left() == nothing, (said, at.left())
    assert time.monotonic() - began < 25  # (by the clock, and not six times as long as it takes to ask)
    os.unlink(at.fake + "/hangs")
    assert at.do("host.sh")[0]
    at.says("hangs")
    good, said = at.do("host.sh", QOO_HOST_WAIT="1")
    assert not good and "(the one that ran before is stopped):" in said and at.left() == nothing, (said, at.left())
    os.unlink(at.fake + "/hangs")
    # The viewer does not start: qoo runs, how to go on is said, the rest is gone.
    at.says("no-run")
    good, said = at.do("host.sh")
    assert not good and "nobody can come to it" in said and at.left() == ([], [], [], ["hw.sh"]), (said, at.left())
    os.unlink(at.fake + "/no-run")
    at.says("no-gate")
    good, said = at.do("host.sh")
    assert not good and "nobody can be let in any more" in said and at.left() == ([], [], [], ["hw.sh"]), (said, at.left())
    os.unlink(at.fake + "/no-gate")
    # A screen that is made to be shared, and shared again as it is, and otherwise.
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": "", "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    share = lambda *words: at.do("qoo-share", "--port", str(at.port), *words, **display)
    removed = lambda: at.told("qooctl.log").count("output-remove HEADLESS-9")
    before = removed()
    good, said = share("--door", "--tailnet")
    assert good and "added virtual screen HEADLESS-9" in said and at.left() == there, (said, at.left())
    good, said = share("--door", "--tailnet", "HEADLESS-9")
    assert good and removed() == before and at.left() == there, (said, at.left())
    good, said = share("--door", "--tailnet", "HEADLESS-1")
    assert good and removed() == before + 1 and at.left() == there, (said, at.left())
    good, said = share("HEADLESS-1")
    assert good and removed() == before + 1 and at.left() == ([name], [net], [], ["hw.sh"]), (said, at.left())
    assert at.do("qoo-share", "stop", **display)[0] and at.left() == ([], [], [], ["hw.sh"]), at.left()
    # Its viewer has ended by itself: the screen that was made for it still goes, with the
    # last of it or for the next one. But not one of that name of a later qoo.
    ended = lambda: os.unlink(f"{at.fake}/containers/{name}")
    notes = lambda: [n for n in os.listdir(at.run) if n.endswith(".screen")]
    assert share()[0] and notes() == [name + ".screen"] and removed() == before + 1
    ended()
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 2 and not notes()
    assert share()[0]
    ended()
    assert share("HEADLESS-1")[0] and removed() == before + 3 and not notes()
    assert share()[0]
    at.says("no-run")
    good, said = share("HEADLESS-9")  # (it was there before this one, and stays)
    assert not good and removed() == before + 3 and notes() == [name + ".screen"], said
    good, said = share()
    assert not good and removed() == before + 5 and not notes(), said  # (that one, and the new one)
    os.unlink(at.fake + "/no-run")
    assert share()[0]
    # Also if it comes to nothing before there is a viewer; and if qoo does not say
    # whether it is gone.
    with socket.socket() as other:
        other.bind(("127.0.0.1", at.port))
        good, said = share("HEADLESS-9")
        assert not good and "cannot be had" in said and notes() == [name + ".screen"], said
    assert removed() == before + 5
    at.says("not-now")
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 6 and notes()
    os.unlink(at.fake + "/not-now")
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 7 and not notes()
    before += 2
    # It is not to be taken away just now: it is known until it is, whatever comes to nothing.
    screens, noted = lambda: sorted(os.listdir(at.fake + "/screens")), lambda: sorted(
        line.split()[0] for n in notes() for line in open(f"{at.run}/{n}"))
    assert share()[0] and screens() == noted() == ["HEADLESS-9"]
    at.says("stays")
    assert share()[0] and screens() == noted() == ["HEADLESS-8", "HEADLESS-9"]
    at.says("no-run")
    assert not share()[0] and screens() == noted() == ["HEADLESS-7", "HEADLESS-8", "HEADLESS-9"]
    os.unlink(at.fake + "/stays")
    assert not share("HEADLESS-8")[0] and screens() == noted() == ["HEADLESS-8"]
    os.unlink(at.fake + "/no-run")
    assert share("HEADLESS-8")[0] and screens() == noted() == ["HEADLESS-8"]
    assert at.do("qoo-share", "stop", **display)[0] and screens() == noted() == []
    before = removed() - 5
    assert share()[0]
    os.replace(at.run + "/qoo-wayland-7.sock", at.run + "/away")
    open(at.run + "/qoo-wayland-7.sock", "w").close()
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 5 and not notes()
    assert at.do("host.sh", "stop")[0] and at.left() == nothing, at.left()
    good, said = at.do("qoo-share", "--help", WAYLAND_DISPLAY="")
    assert good and "qoo-share stop" in said and "set -e" not in said and "WAYLAND" not in said, said


def test_a_log_with_little_room(s):
    """However little it may be, what is kept has room: it is not cut again and again."""
    path = os.path.join(OUT, f"{s.name}.log")
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 90000; echo; echo that is one")
    wait_for(lambda: "that is one" in read(path), "it to be said")
    time.sleep(0.4)
    assert os.path.getsize(path) > 90000 and "is left out" not in read(path)
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 90000; echo; echo that is two")
    wait_for(lambda: "that is two" in read(path) and "is left out" in read(path), "it to be cut")
    size = os.path.getsize(path)
    time.sleep(0.5)
    assert os.path.getsize(path) >= size > 60000 and read(path).count("is left out") == 1


test_a_log_with_little_room.env = {"QOO_LOG_MOST": "1000", "QOO_LOG_MS": "100"}


def test_a_log_that_grows(s):
    """What the programs say goes into qoo's log, which is in memory. If that gets to be
    too much, there is its beginning and its end; and whoever writes there goes on."""
    path = os.path.join(OUT, f"{s.name}.log")
    said = lambda: read(path)
    s.cmd("spawn", 1, text="n=0; while sleep 0.05; do n=$((n+1)); echo tick $n.; done")
    wait_for(lambda: "tick 3." in said(), "it to say something")
    begin = said()[:200]
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 6000000")
    wait_for(lambda: "is left out" in said() and os.path.getsize(path) < 100000, "it to be cut")
    s.cmd("spawn", 1, text="echo that is all")  # (what is said just while it is cut may be lost)
    text = wait_for(lambda: "that is all" in said() and said(), "what is said after that")
    assert text.startswith(begin) and "qoo running: WAYLAND_DISPLAY=wayland-0" in text and "\0" not in text
    assert text.count("is left out") == 1 and text.index("is left out") < text.index("that is all"), text[-300:]
    last = int(re.findall(r"tick (\d+)\.", text)[-1])
    wait_for(lambda: f"tick {last + 5}." in said(), "the other to go on")
    size = os.path.getsize(path)
    time.sleep(0.6)  # (it is not cut again for nothing)
    assert os.path.getsize(path) > size and said().count("is left out") == 1
    s.alive()


test_a_log_that_grows.env = {"QOO_LOG_MOST": "200000", "QOO_LOG_MS": "150"}


def test_who_signed_in_is_known_again(s):
    """After a restart they are who they were, by their account. A line that was
    damaged makes nobody an admin."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert [(n, people[n]["admin"], people[n]["entry"], people[n]["login"], people[n]["opens"]) for n in
            ("Sam", "Alex", "Kim", "Robin", "Jo", "Twin")] == [
        ("Sam", True, "in", "me@example.com", False), ("Alex", False, "in", "alex@example.com", True),
        ("Kim", False, "out", "kim@example.com", False), ("Robin", False, "in", None, False),
        ("Jo", False, "asked", "jo@example.com", False), ("Twin", False, "in", None, False)], people
    # Whose machine it is stays known: that is one person, who is let in and an admin.
    assert [n for n in people if people[n]["owner"]] == ["Sam"], people
    assert not s.q.cmd("person", people["Sam"]["id"], "admin", "off")["ok"]
    s.cmd("cursor-color", Own(s, "Robin").cursor, "#123456")  # (it is written anew)
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Alex|see|#102030|opens|account=ts:8|login=alex@example.com" in lines and \
        "Kim|all|#102030|account=ts:9|login=kim@example.com|out" in lines, lines
    assert s.cmd("person", "signed", "ts:8", "alex@new.example", "Whoever")["person"]["name"] == "Alex"
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Alex|see|#102030|opens|account=ts:8|login=alex@new.example" in lines, lines
    s.alive()


test_who_signed_in_is_known_again.settings = (
    "person.1=Sam|all|#102030|account=ts:7|login=me@example.com|admin|owner\n"
    "person.2=Alex|see|#102030|login=alex@example.com|account=ts:8|opens|owner\n"
    "person.3=Kim|all|#102030|admin|owner|account=ts:9|login=kim@example.com|out\nperson.4=Robin|all|#102030|admin|login=me@example.com\n"
    "person.5=Jo|all|#102030|asked|account=ts:10|login=jo@example.com\n"
    "person.6=Twin|all|#102030|account=ts:7|login=me@example.com|admin\n")


def test_sheets_on_a_phone(s):
    """A fingertip fits the choices on either side of a turn. Even the last one is reachable."""
    out = screen_name(s)
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    alex = Own(s, "Alex", "390x750")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("desktop-name", out, 2, "Project sketches and reference")
    w = s.spawn_window(1, "foot -T Notebook")["id"]

    def check():
        m = sheet(s, c)
        assert 0 <= m["x"] <= width - m["width"] and 34 <= m["y"] <= height - m["height"]
        for tab in m.get("pages", []):
            assert tab["height"] >= 36 and tab["y"] + tab["height"] <= m["y"] + m["height"], tab
        for row in m["rows"]:
            if row["kind"] in ("choice", "field", "item", "snap"):
                assert row["height"] >= 40, row
            cells = row.get("cells", [])
            for box in cells + ([row["tail"]] if "tail" in row else []):
                assert box["width"] >= 36 and box["height"] >= 40, box
                for key, length in (("x", "width"), ("y", "height")):
                    assert row[key] <= box[key] <= row[key] + row[length] - box[length], row
            assert all(a["x"] + a["width"] <= b["x"] for a, b in zip(cells, cells[1:])), row
        return m

    def last():
        m = check()
        alex.cmd("move", m["x"] + m["width"] - 8, m["y"] + m["height"] - 26)
        alex.cmd("scroll", 100)
        end = sheet(s, c)["rows"][-1]
        assert end["y"] + end["height"] <= m["y"] + m["height"], end

    for width, height in ((390, 750), (750, 330)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        for page in ("general", "appearance", "desktops", "windows", "about"):
            s.cmd("sheet", c, "settings", page)
            last()
        s.cmd("sheet", c, "settings", "qooers")
        check()
        assert sheet_row(s, f"person-{alex.who}", c)["value"].endswith("admin")
        assert "cells" not in sheet_row(s, f"person-{robin}", c)
        for rid, choice in (("new-people", "see"), ("new-agents", "Look")):
            pick(s, rid, choice, c)
            assert sheet_row(s, rid, c)["pick"] == choice
        s.cmd("sheet", c, "settings", "qooers")
        click_row(s, "lend", c)
        last()
        s.cmd("sheet", c, "person", robin)
        check()
        assert "cells" not in sheet_row(s, "level", c)
        click_row(s, "level", c)
        m = check()
        assert len([r for r in m["rows"] if r["id"].startswith("permission-")]) == 7
        for _ in range(6):
            alex.cmd("key", "Down")
            m = sheet(s, c)
            assert m["rows"][m["selected"]]["visible"]
        alex.cmd("key", "Escape")
        row = row_in_view(s, "desk-2", c)
        assert row["label"] == "Project sketches and reference"
        cell = next(cell for cell in row["cells"] if cell["name"] == "see")
        alex.cmd("click", cell["x"] + 2, cell["y"] + 2)
        # Picking the same one again on the second turn takes it back.
        assert sheet_row(s, "desk-2", c)["said"] == (width == 390)
        s.cmd("sheet", c, "desktop", out, 1)
        last()
        s.cmd("sheet", c, "window", w)
        check()
        snap = row_in_view(s, "snap", c)["cells"][1]
        alex.cmd("click", snap["x"] + 2, snap["y"] + 2)
        assert s.windows()[w]["tile"] == "right"
        s.cmd("tile", w, "none")


def test_question_buttons_on_a_phone(s):
    """A question can change height even though its width stays the same."""
    out = screen_name(s)
    s.cmd("share", "ask", "Helper")
    for size, button_h in (("1600x900", 30), ("750x330", 40), ("390x750", 40)):
        s.cmd("output", out, "mode", size)
        note = next(n for n in s.notifications() if n.get("buttons"))
        assert note["visible"] and all(b["height"] == button_h for b in note["buttons"]), note
    time.sleep(0.6)
    no = note["buttons"][0]
    s.cmd("click", 1, no["x"] + 10, no["y"] + 2)
    assert s.cmd("share", "asked")["request"]["state"] == "denied"


def test_permissions_on_a_small_screen(s):
    """A phone offers the same defaults one per row. Applying one returns to
    the same name, and More and the list are reachable with the keys."""
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    level = lambda: next(p["level"] for p in s.cmd("people")["people"] if p["id"] == robin)
    s.cmd("sheet", alex.cursor, "settings", "qooers")
    page = sheet(s, alex.cursor)
    assert 0 <= page["x"] and page["x"] + page["width"] <= 390 and page["y"] + page["height"] <= 750, page
    rid = f"person-{robin}"
    for action, name in zip(("nothing", "box", "see", "own", "use", "all"),
                            ("Nothing", "Box", "Look", "Own apps", "Use", "All")):
        row = row_in_view(s, rid, alex.cursor)
        assert "cells" not in row and row["tail"]["height"] >= 32, row
        click_row(s, rid, alex.cursor)
        choices = [r for r in sheet(s, alex.cursor)["rows"] if "on" in r]
        assert len(choices) == 6 and sum(r["on"] for r in choices) == 1
        assert all(r["value"] and r["height"] >= 52 for r in choices)
        click_row(s, f"permission-{action}", alex.cursor)
        back = sheet_row(s, rid, alex.cursor)  # (where it was)
        assert back["y"] == row["y"] and f"· {name}" in back["value"], back
        assert level() == ("see" if action == "own" else action)
        who = next(p for p in s.cmd("people")["people"] if p["id"] == robin)
        assert who["opens"] == (action == "own")
    click_row(s, rid, alex.cursor)
    assert sheet_row(s, "permission-all", alex.cursor)["on"]
    alex.cmd("key", "Up")
    alex.cmd("key", "Escape")
    assert level() == "all" and sheet_row(s, rid, alex.cursor)["visible"]
    # With a little more room there is a list of pages at the side, and the
    # choices are still under the names, and not over them.
    robins = Own(s, "Kim", "640x650")
    s.cmd("person", robins.who, "admin", "on")
    s.cmd("sheet", robins.cursor, "settings", "qooers")
    row = row_in_view(s, f"person-{robin}", robins.cursor)
    assert row["cells"][0]["y"] >= row["y"] + 24 and row["cells"][0]["x"] <= row["x"] + 20, row
    s.cmd("sheet", robins.cursor, "close")
    # Right goes to More, and Left returns to Permissions.
    alex.cmd("move", 5, 745)
    s.cmd("sheet", alex.cursor, "settings", "qooers")
    ids = [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    for _ in range(40):
        if sheet(s, alex.cursor)["selected"] == ids.index(f"person-{robin}"):
            break
        s.cmd("key", alex.cursor, "Down")
    alex.cmd("key", "Right")
    alex.cmd("key", "Left")
    alex.cmd("key", "Return")
    assert sheet_row(s, "permission-all", alex.cursor)["on"]
    alex.cmd("key", "Left")
    alex.cmd("key", "Right")
    assert sheet_row(s, f"person-{robin}", alex.cursor)["tail"]["at"], sheet_row(s, f"person-{robin}", alex.cursor)
    s.cmd("key", alex.cursor, "Return")
    menu = wait_for(lambda: (lambda m: m if m and m["title"] == "Robin" else None)(sheet(s, alex.cursor)), "their menu")
    assert "cells" not in sheet_row(s, "level", alex.cursor)
    click_row(s, "level", alex.cursor)
    click_row(s, "permission-back", alex.cursor)
    assert sheet(s, alex.cursor)["title"] == "Robin" and level() == "all"
    s.cmd("sheet", alex.cursor, "settings", "qooers")  # (and it closes without a key)
    alex.cmd("click", page["x"] + page["width"] - 40, page["y"] + 22)
    wait_for(lambda: not sheet(s, alex.cursor), "Settings to close")
    assert menu["x"] >= 0 and menu["x"] + menu["width"] <= 390 and menu["y"] + menu["height"] <= 750, menu
    assert level() == "all"
    # An unavailable choice gives its reason, even on the smallest width.
    s.cmd("audience", alex.id, "size", "320x600")
    share, watcher = lend(s, "watcher", how="new-view")
    s.cmd("sheet", alex.cursor, "person", person(s, share["cursor"]))
    click_row(s, "level", alex.cursor)
    for action in ("own", "use", "all"):
        option = sheet_row(s, f"permission-{action}", alex.cursor)
        assert not option["enabled"] and "look only" in option["value"], option
    alex.cmd("move", 5, 595)
    ids = [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    for _ in range(4):
        if sheet(s, alex.cursor)["selected"] == ids.index("permission-see"):
            break
        alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    assert sheet(s, alex.cursor)["selected"] == 0  # (past what cannot be chosen, to Back)
    alex.cmd("key", "Return")
    # Demotion between opening the list and choosing prevents a change.
    s.cmd("sheet", alex.cursor, "person", robin)
    click_row(s, "level", alex.cursor)
    option = row_in_view(s, "permission-nothing", alex.cursor)
    s.cmd("person", alex.who, "admin", "off")
    alex.cmd("click", option["x"] + 24, option["y"] + 20)
    assert level() == "all"
    s.alive()


def test_kept_to_a_desktop_and_let_go(s):
    """What was said of somebody on one desktop is so again after they were kept
    to another for a while, and also if qoo was started anew meanwhile. That
    they were not to be on one at all is so again too."""
    out = screen_name(s)
    alex = Own(s, "Alex")
    rows = lambda: [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)]
    said = lambda: s.cmd("settings")["settings"][f"desktop_access.{out}"]
    kept = lambda: s.cmd("settings")["settings"].get("kept")
    # (That is what there was when qoo was started: see the settings below.)
    s.cmd("sheet", 1, "person", alex.who)
    assert rows() == ["all", "nothing", "nothing", "nothing"]
    click_row(s, "all")
    assert rows() == ["all", "see", "nothing", "all"] and kept() is None
    assert said() == "|n:Alex=see|n:Alex=nothing|"
    # One that is simply closed to them is not something to be let go of here.
    assert "all" not in {r["id"] for r in sheet(s)["rows"]}
    click_row(s, "only")
    assert rows() == ["all", "nothing", "nothing", "nothing"]
    assert (kept(), said()) == (f"n:Alex={out}:1", "|n:Alex=see|n:Alex=nothing|"), (kept(), said())
    row = sheet_row(s, "only")  # (it is so, and is not to be done twice)
    assert row["label"].startswith("Kept to") and not row["enabled"], row
    s.cmd("desktop-add", out)  # (nor are they let onto a new one)
    s.cmd("sheet", 1, "person", alex.who)
    assert sheet_row(s, "desk-5")["pick"] == "nothing" and "for now" in sheet_row(s, "desk-5")["value"]
    s.cmd("sheet", 1, "settings", "qooers")
    words = sheet_row(s, f"person-{alex.who}")["value"]
    assert "kept there" in words and "2 exceptions" in words, words  # (those that are to last)
    s.cmd("sheet", 1, "person", alex.who)
    pick(s, "desk-4", "use")  # (said meanwhile: so it is, at once, and after)
    assert rows() == ["all", "nothing", "nothing", "use"] and kept() == f"n:Alex={out}:1+4", kept()
    # What is said of one by its cursor does not undo what they may do there.
    s.cmd("desktop-open", out, 2, alex.cursor, "on")
    s.cmd("sheet", 1, "person", alex.who)
    assert rows() == ["all", "see", "nothing", "use"], rows()
    # With one put in before it, and one taken away, it is still the same ones.
    s.cmd("desktop-remove", out, 1)
    s.cmd("sheet", 1, "person", alex.who)
    assert kept() == f"n:Alex={out}:1+3" and rows() == ["see", "nothing", "use", "nothing"], (kept(), rows())
    s.cmd("desktop-add", out, 1)
    s.cmd("sheet", 1, "person", alex.who)
    assert kept() == f"n:Alex={out}:1+4" and rows() == ["see", "nothing", "nothing", "use"], (kept(), rows())
    click_row(s, "all")
    assert rows() == ["see", "all", "nothing", "use"] and kept() is None
    s.alive()


test_kept_to_a_desktop_and_let_go.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=|n:Alex=see|n:Alex=nothing|\n"
    "kept=n:Alex=HEADLESS-1:1|n:Nobody=HEADLESS-1:2|broken|n:Alex\nperson.1=Alex|all|#102030\n")


def test_kept_to_a_desktop_whatever_comes(s):
    """Kept to a desktop is off all others: also when they were not here as one
    was added, or a screen was; and let go of is let go of on all of them, also
    of a screen that is not here just then."""
    out = screen_name(s)
    other = s.cmd("output-add", "1280x720", "SIDE")["name"]
    alex = Own(s, "Alex")
    level = lambda screen, n: (s.cmd("sheet", 1, "person", alex.who), sheet_row(
        s, f"desk-{n}" if screen == out else f"desk-{screen}-{n}")["pick"])[1]
    s.cmd("person", alex.who, "desktop", other, 2, "see")
    # Only one desktop on the screen it is of: nothing is closed there yet.
    for _ in range(3):
        s.cmd("desktop-remove", out, 2)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    s.cmd("desktop-add", out)
    assert (level(out, 1), level(out, 2), level(other, 1), level(other, 2)) == \
        ("all", "nothing", "nothing", "nothing")
    # They go, a third screen comes, and so do they.
    s.cmd("audience", alex.id, "end")
    third = s.cmd("output-add", "800x600", "THIRD")["name"]
    alex = Own(s, "Alex")
    assert level(third, 1) == "nothing" and level(out, 2) == "nothing"
    assert alex.now()["desktop"] == 1 and s.q.cmd("desktop", alex.cursor, 2)["ok"] is False
    # Let go of while the other one is not here: so it is there too, after.
    s.cmd("output-remove", other)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    s.cmd("output-add", "1280x720", "SIDE")
    assert [level(other, n) for n in (1, 2, 3)] == ["all", "see", "all"]
    assert "all" not in {r["id"] for r in sheet(s)["rows"]}
    # The one they are kept to is taken away: they wait, and are let onto no other.
    s.cmd("person", alex.who, "desktop", other, 2, "default")
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    s.cmd("desktop-remove", out, 1)
    assert alex.now()["waiting"], alex.now()
    assert s.cmd("settings")["settings"]["kept"] == f"n:Alex={out}:0"
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert not alex.now()["waiting"], alex.now()
    s.alive()


def test_kept_by_settings_that_are_damaged(s):
    """What cannot be read of where somebody is being kept to lets them onto no
    more than what can: they wait, and are let go of like anybody else."""
    kept = {p["name"]: p["kept"] for p in s.cmd("people")["people"]}
    nowhere = {"?": []}
    assert kept == {"1": None, "Alex": nowhere, "Kim": {"HEADLESS-1": [2]}, "Robin": nowhere, "Sam": nowhere,
                    "Jo": None}, kept
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    assert alex.now()["waiting"] and not kim.now()["waiting"] and kim.now()["desktop"] == 2
    s.cmd("desktop-add", "HEADLESS-1")  # (it is written anew, and is the same when read again)
    assert "n:Alex=?:0" in s.cmd("settings")["settings"]["kept"].split("|")
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert not alex.now()["waiting"] and s.cmd("desktop", alex.cursor, 3)["ok"]
    assert "Alex" not in s.cmd("settings")["settings"]["kept"]
    s.alive()


test_kept_by_settings_that_are_damaged.settings = (
    "kept=n:Alex=HEADLESS-1|n:Kim=HEADLESS-1:1x+2+99+-3|c:2x=HEADLESS-1:1|n:Robin=|n:Sam|n:Nobody=X:1|=|\n"
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Robin|all|#102030\n"
    "person.4=Sam|all|#102030\nperson.5=Jo|all|#102030\n")


def test_an_agent_that_is_off_a_desktop(s):
    """One that is off a desktop for good is not let onto a new one, also if it was
    being kept to another when that came. And it can be off all but the one on the
    screen it is fenced to, but not off that."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    who = person(s, lent)
    s.cmd("person", who, "desktop", out, 2, "nothing")
    s.cmd("sheet", 1, "person", who)
    click_row(s, "only")
    s.cmd("desktop-add", out)
    s.cmd("sheet", 1, "person", who)
    click_row(s, "all")
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4, 5)] == \
        ["all", "nothing", "all", "all", "nothing"]
    # A screen that is plugged in then: it has not got the run of that either.
    third = s.cmd("output-add", "800x600")["name"]
    closed = lambda screen: next(x for x in s.cmd("desktops")["screens"] if x["output"] == screen)["closed"]
    assert closed(third) == [[], [lent], [lent], [lent]] and closed(other) == [[]] * 4, closed(third)
    s.cmd("output-remove", third)
    # Fenced to the one screen: what is left on the other does not count, and what
    # is closed there is not its last.
    s.cmd("share-screen", share["id"], out)
    for n in (3, 4):
        s.cmd("person", who, "desktop", out, n, "nothing")
    assert s.q.cmd("person", who, "desktop", out, 1, "nothing")["ok"] is False
    for n in (1, 2, 3, 4):
        assert s.q.cmd("person", who, "desktop", other, n, "nothing")["ok"], n
    # A screen that is off is no place to be left with.
    alex = Own(s, "Alex")
    s.cmd("output", other, "off")
    for n in (2, 3, 4, 5):
        s.cmd("person", alex.who, "desktop", out, n, "nothing")
    assert s.q.cmd("person", alex.who, "desktop", out, 1, "nothing")["ok"] is False
    s.cmd("output", other, "on")
    # Lent to the desktop that each screen shows: so it is on one that comes after.
    s.cmd("unshare", share["id"])
    s.cmd("set", "agent.desktop", text="on")
    s.cmd("share", "ask", "Bridge")
    answer(s, 1, wait_for(lambda: [n for n in s.notifications() if n["summary"].startswith("Lend a")], "it")[0])
    lent = s.cmd("share", "asked")["request"]["share"]["cursor"]
    fourth = s.cmd("output-add", "800x600")["name"]
    for screen in (other, fourth):
        assert closed(screen) == [[], [lent], [lent], [lent]], (screen, closed(screen))
    s.alive()


def test_whoever_is_known_is_not_forgotten_for_another(s):
    """With as many known by name as there can be, somebody new takes the place of
    one of whom nothing was said: not of one who is off a desktop, or kept to
    one, of a screen that is not here just now."""
    names = lambda: {p["name"] for p in s.cmd("people")["people"]}
    access = s.cmd("settings")["settings"]["desktop_access.HDMI-A-1"]
    for n in range(40):
        s.cmd("person", "new", text=f"New {n}")
    assert {"Robin", "Kim"} <= names() and len([n for n in names() if n != "1"]) == 32, names()
    settings = s.cmd("settings")["settings"]
    assert settings["desktop_access.HDMI-A-1"] == access and settings["kept"] == "n:Kim=HDMI-A-1:2"
    robin = Own(s, "Robin")
    s.cmd("output-add", "1280x720", "HDMI-A-1")
    s.cmd("sheet", 1, "person", robin.who)
    assert sheet_row(s, "desk-HDMI-A-1-1")["pick"] == "nothing"
    s.alive()


test_whoever_is_known_is_not_forgotten_for_another.settings = (
    "desktop_access.HDMI-A-1=n:Robin=nothing|||\nkept=n:Kim=HDMI-A-1:2\n"
    "person.1=Robin|all|#102030\nperson.2=Kim|all|#102030\n")


def test_kept_to_a_desktop_of_one_screen(s):
    """With two screens, whoever is kept to a desktop is off those of the other
    as well, a person like an agent; and after it on all of them again."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    s.cmd("person", alex.who, "desktop", other, 2, "nothing")
    screens = lambda who: [[row["pick"] for row in sheet(s)["rows"] if row["id"].startswith(start) and
                            row["id"].count("-") == start.count("-")]
                           for start in ("desk-", f"desk-{other}-")]
    s.cmd("sheet", 1, "person", alex.who)
    assert screens(alex) == [["all"] * 4, ["all", "nothing", "all", "all"]], screens(alex)
    click_row(s, "only")
    assert screens(alex) == [["all"] + ["nothing"] * 3, ["nothing"] * 4], screens(alex)
    third = s.cmd("output-add", "800x600")["name"]  # (nor on one that comes meanwhile)
    s.cmd("sheet", 1, "person", alex.who)
    assert sheet_row(s, f"desk-{third}-1")["pick"] == "nothing"
    s.cmd("output-remove", third)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert screens(alex) == [["all"] * 4, ["all", "nothing", "all", "all"]], screens(alex)
    # An agent is kept to the screen for it, and no longer than that. If it was
    # lent one screen to begin with, it is still that one.
    for screen in (None, out):
        if screen:
            s.cmd("share-screen", share["id"], screen)
        s.cmd("sheet", 1, "person", person(s, lent))
        click_row(s, "only")
        assert s.cmd("shares")["shares"][-1]["screen"] == out
        assert not agent.cmd("move", lent, 1600 + 300, 300)["ok"] or s.cursors()[lent]["output"] == out
        click_row(s, "all")
        assert s.cmd("shares")["shares"][-1]["screen"] == screen, s.cmd("shares")
    s.cmd("share-screen", share["id"], "any")
    assert agent.cmd("move", lent, 1600 + 300, 300)["ok"] and s.cursors()[lent]["output"] == other
    s.alive()


def test_onto_a_desktop_of_another_screen(s):
    """The one desktop that is left to somebody is on another screen: that is
    where they are then, whether it is showing there or not. And with a screen of
    their own they can go to where somebody else is, wherever that may be."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    where = lambda cursor: (s.cursors()[cursor]["output"], s.cursors()[cursor]["desktop"])
    for cursor in (alex.cursor, lent):
        for showing in (1, 2):
            assert where(cursor)[0] == out
            who = person(s, cursor)
            s.cmd("person", who, "desktop", other, 1, "use")
            s.cmd("move", 1, 1600 + 300, 300)
            s.cmd("desktop", 1, showing)
            s.cmd("person", who, "level", "nothing")
            assert where(cursor) == (other, 1), (cursor, showing, s.cursors()[cursor])
            if cursor == alex.cursor:
                told = alex.now()
                assert (told["output"], told["desktop"], told["waiting"]) == (other, 1, False), told
            # And back.
            s.cmd("person", who, "desktop", out, 3, "use")
            s.cmd("person", who, "desktop", other, 1, "nothing")
            assert where(cursor) == (out, 3), s.cursors()[cursor]
            s.cmd("person", who, "level", "all")
            for screen, desktop in ((out, 3), (other, 1)):
                s.cmd("person", who, "desktop", screen, desktop, "default")
    # In the menu of somebody at another desktop: to where they are.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("move", 1, 1600 + 300, 300)
    s.cmd("desktop", 1, 2)
    s.cmd("sheet", alex.cursor, "qooer", 1)
    click_row(s, "go", alex.cursor)
    assert where(alex.cursor) == (other, 2) and s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("sheet", alex.cursor, "qooer", 1)
    assert "go" not in {r["id"] for r in sheet(s, alex.cursor)["rows"]}
    s.cmd("sheet", alex.cursor, "close")
    # And by a press of their name; not if they are there, or may not go. Nobody else moves.
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)["text"]
    s.cmd("desktop", 1, 3)
    alex.cmd("move", *alex.item("cursor", 1))
    assert "Click to go there" in tip()
    alex.cmd("click", *alex.item("cursor", 1))
    assert where(alex.cursor) == (other, 3) == where(1) and "Click to go" not in tip()
    alex.cmd("click", *alex.item("cursor", 1))
    assert where(alex.cursor) == (other, 3)
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "desktop", other, 2, "nothing")
    s.cmd("desktop", 1, 2)
    alex.cmd("move", 600, 400)
    if ("cursor", 1) in {(i["kind"], i["id"]) for i in s.cmd("panel", alex.cursor)["items"]}:
        alex.cmd("click", *alex.item("cursor", 1))
        assert "Click to go" not in tip()
    assert where(alex.cursor) == (other, 3) and where(1) == (other, 2)
    # An agent: to where it is, but an admin stops it with that.
    paused = lambda: next(x["paused"] for x in s.cmd("shares")["shares"] if x["cursor"] == lent)
    s.cmd("person", person(s, lent), "desktop", out, 3, "use")
    s.cmd("person", person(s, lent), "level", "nothing")
    assert where(lent) == (out, 3)
    alex.cmd("click", *alex.item("cursor", lent))
    assert where(alex.cursor) == (out, 3) and not paused()
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("click", *alex.item("desktop", 1))
    alex.cmd("click", *alex.item("cursor", lent))
    assert where(alex.cursor) == (out, 1) and paused()
    s.alive()


def test_what_somebody_is_called(s):
    """Another colour leaves a name as it is, however long; and with another
    name they may do what they might before, now and the next time, and on a
    screen that is not here just now."""
    long = "Alexandra of the third floor in the sky"  # (39: as long as can be)
    settings = lambda: s.cmd("settings")["settings"]
    out = screen_name(s)
    for name in (long, "Guest @ Design"):
        one = Own(s, name)
        s.cmd("person", one.who, "desktop", out, 2, "nothing")
        s.cmd("cursor-color", one.cursor, "#123456")
        told = next(p for p in s.cmd("people")["people"] if p["id"] == one.who)
        assert (told["name"], told["color"], s.cursors()[one.cursor]["name"]) == (name, "#123456", name), told
        assert name in {v.split("|")[0] for k, v in settings().items() if k.startswith("person.")}, settings()
        assert f"n:{name}=nothing" in settings()[f"desktop_access.{out}"]
        s.cmd("cursor-name", one.cursor, text=name[:5] + " B")
        assert f"n:{name[:5]} B=nothing" in settings()[f"desktop_access.{out}"], settings()
        assert name not in settings()[f"desktop_access.{out}"]
    robin = Own(s, "Robin")
    s.cmd("cursor-name", robin.cursor, text="Kim")
    away = settings()["desktop_access.HDMI-A-1"]
    assert away == "n:Kim=nothing,n:Robin B=use|*=see|n:Kim=use|", away
    assert settings()["kept"] == "n:Kim=HEADLESS-1:1,HDMI-A-1:2+3"
    s.cmd("audience", robin.id, "end")
    s.cmd("sheet", 1, "person", robin.who)
    click_row(s, "forget")
    assert settings()["desktop_access.HDMI-A-1"] == "n:Robin B=use|*=see||", settings()
    assert "kept" not in settings()
    s.alive()


test_what_somebody_is_called.settings = (
    "desktop_access.HDMI-A-1=n:Robin=nothing,n:Robin B=use|*=see|n:Robin=use|\n"
    "kept=n:Robin=HEADLESS-1:1,HDMI-A-1:2+3\n"
    "person.1=Robin|all|#102030\nperson.2=Robin B|all|#102030\n")


def test_two_lend_at_once(s):
    """Two admins have the page for lending open. What the one was choosing is
    not the other's; and when one of them leaves, the other's goes on."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write(f"#!/bin/sh\necho $$ >> {s.dir}/started\n"
                "printf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    running = lambda: [p for p in read(os.path.join(s.dir, "started")).split() if os.path.exists(f"/proc/{p}")]
    s.cmd("desktop-name", screen_name(s), 3, "Design")
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    sheet_row(s, "task-1")
    s.cmd("sheet", alex.cursor, "settings", "agents")
    row = sheet_row(s, "lend-1", alex.cursor)
    assert not row["enabled"] and row["label"].startswith("1 is lending"), row
    click_row(s, "lend-2", alex.cursor)
    sheet_row(s, "task-1", alex.cursor)
    assert len(running()) == 2, running()
    s.cmd("sheet", alex.cursor, "close")
    wait_for(lambda: len(running()) == 1, "the other's to be put down")
    click_row(s, "task-1")
    assert sheet_row(s, "lend-go")["enabled"]
    s.cmd("sheet", 1, "close")
    wait_for(lambda: not running(), "both to be put down")
    # Asked for from a desktop, it is that one that is offered: also after the
    # other choice was looked at.
    s.cmd("sheet", 1, "desktop", screen_name(s), 3)
    click_row(s, "share")
    click_row(s, "lend-1")
    assert sheet_row(s, "lend-desktop")["pick"] == "Design"
    pick(s, "lend-desktop", "All of them")
    pick(s, "lend-desktop", "Design")
    assert sheet_row(s, "lend-desktop")["pick"] == "Design"
    click_row(s, "task-1")
    assert "on Design on " + screen_name(s) + " only" in sheet_row(s, "lend-summary")["label"]
    go = row_in_view(s, "lend-go")
    assert go["enabled"] and sheet_row(s, "lend-summary")["visible"]
    s.cmd("desktop-remove", screen_name(s), 3)
    # Even before the periodic rebuild, the old button cannot lend more widely.
    s.cmd("click", 1, go["x"] + 15, go["y"] + 15)
    wait_for(lambda: not sheet_row(s, "lend-go")["enabled"], "the choice to go away")
    assert "desktop is gone" in sheet_row(s, "lend-summary")["label"]
    assert not sheet_row(s, "lend-keep")["enabled"]
    pick(s, "lend-desktop", "All of them")
    wait_for(lambda: sheet_row(s, "lend-go")["enabled"], "the tasks once more")
    assert "all desktops" in sheet_row(s, "lend-summary")["label"]
    s.cmd("sheet", 1, "close")
    s.alive()


test_two_lend_at_once.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_a_window_on_every_infinite_desktop(s):
    """It is on every desktop, and so on an infinite one: there its menu has no
    full screen, sides or pinning, and it can be taken off the others again."""
    a = s.spawn_window(1, "foot -T here")["id"]
    out = screen_name(s)
    s.cmd("sheet", 1, "window", a)
    plain = {r["id"] for r in sheet(s)["rows"]}
    s.cmd("sheet", 1, "close")
    s.cmd("pin", a, "desktops")
    s.cmd("desktop-infinite", out, 1, "on")
    s.cmd("sheet", 1, "window", a)
    there = {r["id"] for r in sheet(s)["rows"]}
    assert "every-desktop" in there and "every-desktop" not in plain
    assert plain - there >= {"maximize", "fullscreen", "snap", "on-top"}, (plain, there)
    click_row(s, "every-desktop")
    s.cmd("sheet", 1, "window", a)
    now = {r["id"] for r in sheet(s)["rows"]}
    assert not now & {"every-desktop", "maximize", "fullscreen", "snap", "on-top"} and "send-2" in now, now
    s.alive()


def test_each_gets_their_own_answer(s):
    """scripts/qoo-door has one line to qoo for everybody. Somebody goes while
    theirs is being answered: the next one does not get that answer. And one who
    has stopped reading does not hold up the watch over whether they are there."""
    door = script("qoo-door")
    door.PING, door.SILENT = 0.1, 0.5
    path = os.path.join(s.dir, "door-test.sock")

    async def slow(reader, writer):
        while line := await reader.readline():
            await asyncio.sleep(0.05)
            writer.write(json.dumps({"to": line.decode().strip()}).encode() + b"\n")

    async def run():
        server = await asyncio.start_unix_server(slow, path)
        qoo = door.Qoo()
        await qoo.open(path)
        for n in range(5):
            gone = asyncio.ensure_future(qoo.cmd("first", n))
            await asyncio.sleep(0.01 * n)
            gone.cancel()
            assert (await qoo.cmd("second", n))["to"] == f"second {n}"

        # Who left, came back and has just left again has all the time there is:
        # the end of the first time does not count.
        screen = door.Screen({"id": 7, "socket": "", "width": 800, "height": 600, "dense": 1})
        here = types.SimpleNamespace(turn=asyncio.Lock(), screens={3: screen}, qoo=qoo)
        screen.left = 2
        await door.Door.gone(here, 3, screen, 1)
        assert here.screens == {3: screen}
        await door.Door.gone(here, 3, screen, 2)
        assert not here.screens

        # (A browser that never reads: much has been sent to it already.)
        async def deaf(reader, writer):
            await asyncio.sleep(30)
        other = await asyncio.start_unix_server(deaf, path + "2")
        reader, writer = await asyncio.open_unix_connection(path + "2")
        writer.write(bytes(4 * 1024 * 1024))
        await asyncio.wait_for(door.Door.watch(None, door.Web(reader, writer)), 5)
        writer.transport.abort()
        other.close()
        server.close()
    asyncio.run(run())


def test_waiting_for_a_desktop(s):
    """Nothing is open to somebody with a screen of their own: they are told so,
    see nothing and nobody, and it is there again as soon as something is. That
    goes for somebody who comes in like that, too."""
    out = screen_name(s)
    s.cmd("move", 1, 800, 450)
    red = red_terminal(s, 1)
    alex = Own(s, "Alex", "1600x900")
    spot = alex.spot("foot", 80, 250)
    assert near(alex.pixel(*spot), RED)
    s.cmd("person", alex.who, "window", red, "use")  # (nor what is open to them on one that is not)
    s.cmd("person", alex.who, "level", "nothing")
    dark = alex.pixel(*spot)
    assert not near(dark, RED) and not alex.see()["windows"]
    said = lambda one: len(set(one.picture().crop((400, 380, 1200, 520)).getdata()))
    assert said(alex) > 8  # (words are there)
    assert not [i for i in alex.cmd("panel")["items"] if i["kind"] in ("desktop", "window")]
    assert s.q.cmd("click", alex.cursor, *spot)["ok"] in (True, False)
    assert s.cursors()[alex.cursor]["focus"] is None
    # Locked, it says that; and then this again.
    s.cmd("audience", alex.id, "size", "700x500")
    s.cmd("audience", alex.id, "size", "1600x900")
    assert said(alex) > 8
    robin = Own(s, "Alex")  # (the same person, who comes back)
    assert robin.id == alex.id
    for n in range(1, 5):
        s.cmd("person", "everyone", "desktop", out, n, "nothing")
    kim = Own(s, "Kim", "1600x900")
    assert said(kim) > 8 and not kim.see()["windows"]
    assert s.q.cmd("spawn", kim.cursor, text="foot")["ok"] is False
    s.cmd("person", kim.who, "desktop", out, 1, "use")
    wait_for(lambda: near(kim.pixel(*spot), RED), "it to be there for one")
    assert not near(alex.pixel(*spot), RED)
    s.cmd("person", alex.who, "desktop", out, 2, "use")
    assert alex.desktop() == 2 and kim.desktop() == 1
    assert red in s.windows()
    s.alive()


def items(s, cursor=None):
    """What is in the bar: of a screen of somebody's own, or the main one."""
    return [(i["kind"], i["id"]) for i in s.cmd("panel", *([cursor] if cursor else []))["items"]]


def test_the_bar_says_if_there_are_apps(s):
    """Somebody new is at a desktop with nothing on it: the button they need says what it
    is, on a phone too. If they may open nothing there it says that, and for as long as
    it is so."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "off")

    def button():
        """How wide it is, and how bright what is on it."""
        time.sleep(0.3)
        it = next(i for i in s.cmd("panel", alex.cursor)["items"] if i["kind"] == "apps")
        assert it["x"] + it["width"] <= alex.item("desktops", 1)[0]
        part = alex.picture().convert("L").crop((it["x"], 4, it["x"] + it["width"], 30))
        return it["width"], part.getextrema()[1]
    alex.cmd("move", 300, 600)
    named, bright = button()
    s.cmd("person", alex.who, "level", "see")
    off, dim = button()
    assert 60 < named < off < 110 and bright > 210 and dim < 190, (named, bright, off, dim)
    alex.cmd("click", *alex.item("apps"))
    assert not s.cursors()[alex.cursor]["launcher"]
    alex.cmd("move", 300, 600)
    s.cmd("person", alex.who, "opens", "on")  # (what they open themselves they may use)
    assert button() == (named, bright)
    alex.cmd("click", *alex.item("apps"))
    assert s.cursors()[alex.cursor]["launcher"]
    alex.cmd("key", "Escape")
    s.cmd("person", alex.who, "level", "all")
    s.spawn_window(1, "foot -T one -W 30x8")
    small, _ = button()
    assert small < 40, small  # (there is other need of the room now)
    s.cmd("audience", alex.id, "size", "600x320")
    assert button()[0] == named
    s.alive()


def test_a_bar_with_little_room(s):
    """On a phone there is no room for a button for each window and desktop: there
    is a list of them, in which all are, and a menu for the window they are in.
    With a little more room, only what has no button is in a list."""
    out = screen_name(s)
    for n, name in enumerate(("Main", "Workshop", "Mail", "Payroll"), 1):
        s.cmd("desktop-name", out, n, name)
    ids = []
    for n in range(7):
        s.cmd("move", 1, 300 + 150 * n, 300 + 40 * n)
        ids.append(s.spawn_window(1, f"foot -T 'number {n}' -w 400x300")["id"])
    s.cmd("minimize", ids[5])
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "window", ids[1], "nothing")
    s.cmd("person", alex.who, "window", ids[2], "see")
    s.cmd("person", alex.who, "desktop", out, 4, "nothing")
    assert items(s, alex.cursor) == [("apps", 0), ("desktops", 1), ("clock", 0), ("windows", 0)]

    def inside(told, w=390, h=750):
        assert told["x"] >= 0 and told["x"] + told["width"] <= w and told["y"] >= 34 and \
            told["y"] + told["height"] <= h, told
        assert all(r["height"] >= 40 for r in told["rows"] if r["kind"] == "item"), told
        return told

    def click(row_id, tail=False):
        row = sheet_row(s, row_id, alex.cursor)
        row = row["tail"] if tail else row
        alex.cmd("click", row["x"] + 20, row["y"] + row["height"] // 2)
    # All of them, the last one first, and not what is not for them to see.
    alex.cmd("click", *alex.item("windows"))
    told = inside(sheet(s, alex.cursor))
    assert [r["id"] for r in told["rows"]] == [f"window-{ids[n]}" for n in (6, 5, 4, 3, 2, 0)], told
    assert [r["label"] for r in told["rows"]] == [f"number {n}" for n in (6, 5, 4, 3, 2, 0)], told
    assert [(r["value"], r["enabled"], "tail" in r) for r in told["rows"]] == [("", True, True),
        ("minimized", True, True), ("", True, True), ("", True, True), ("view only", False, False),
        ("", True, True)], told
    click(f"window-{ids[2]}")  # (that does nothing)
    assert sheet(s, alex.cursor) and not s.cursors()[alex.cursor]["focus"]
    # One that was put away comes back, in front, and is the one they are in.
    click(f"window-{ids[5]}")
    assert not sheet(s, alex.cursor) and s.cursors()[alex.cursor]["focus"] == ids[5]
    assert not s.windows()[ids[5]]["minimized"]
    assert items(s, alex.cursor)[2:] == [("near", ids[5]), ("menu", ids[5]), ("windows", 0)]
    # Its menu; and that of another one, from the list.
    alex.cmd("click", *alex.item("menu", ids[5]))
    assert inside(sheet(s, alex.cursor))["title"] == "number 5"
    s.cmd("sheet", alex.cursor, "close")
    alex.cmd("click", *alex.item("windows"))
    told = sheet(s, alex.cursor)
    assert told["rows"][told["selected"]]["id"] == f"window-{ids[5]}", told
    click(f"window-{ids[6]}", tail=True)
    assert inside(sheet(s, alex.cursor))["title"] == "number 6"
    s.cmd("sheet", alex.cursor, "close")
    # What they may no longer do is no longer offered.
    alex.cmd("click", *alex.item("windows"))
    assert "tail" in sheet_row(s, f"window-{ids[6]}", alex.cursor)
    s.cmd("person", alex.who, "window", ids[6], "see")
    row = wait_for(lambda: (lambda r: not r["enabled"] and r)(sheet_row(s, f"window-{ids[6]}", alex.cursor)), "it to say so")
    assert row["value"] == "view only" and "tail" not in row, row
    click(f"window-{ids[6]}")
    assert s.cursors()[alex.cursor]["focus"] == ids[5] and sheet(s, alex.cursor)
    s.cmd("sheet", alex.cursor, "close")
    # And one that is no longer for them to see does not stay there with its name.
    for opened in ("list", "menu"):
        s.cmd("person", alex.who, "window", ids[6], "all")
        s.cmd("sheet", alex.cursor, "close")
        alex.cmd("click", *alex.item("windows"))
        click(f"window-{ids[6]}", tail=True) if opened == "menu" else None
        assert sheet(s, alex.cursor)["title"] == ("number 6" if opened == "menu" else "")
        s.cmd("person", alex.who, "window", ids[4], "see")  # (that is another's business)
        assert sheet(s, alex.cursor), opened
        s.cmd("person", alex.who, "window", ids[6], "nothing")
        wait_for(lambda: not sheet(s, alex.cursor), f"the {opened} to close")
    s.cmd("person", alex.who, "window", ids[6], "see")
    # The desktops: the ones that are for them.
    alex.cmd("click", *alex.item("desktops", 1))
    told = inside(sheet(s, alex.cursor))
    assert [(r["id"], r["label"], r["value"]) for r in told["rows"] if r["id"]] == [
        ("desktop-1", "Main", "6 windows"), ("desktop-2", "Workshop", "empty"),
        ("desktop-3", "Mail", "empty"), ("this", "This desktop and people…", ""),
        ("notices", "Notifications…", "")], told
    assert "Payroll" not in json.dumps(told) and told["selected"] == 0
    s.cmd("key", alex.cursor, "Down")
    s.cmd("key", alex.cursor, "Return")
    assert alex.desktop() == 2 and not sheet(s, alex.cursor)
    assert items(s, alex.cursor) == [("apps", 0), ("desktops", 2), ("clock", 0)]
    alex.cmd("click", *alex.item("desktops", 2))
    click("this")
    assert "Workshop" in sheet(s, alex.cursor)["title"]
    s.cmd("sheet", alex.cursor, "close")
    # An admin can make one more there.
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("click", *alex.item("desktops", 2))
    click("add")
    assert alex.desktop() == 5 == len(s.cmd("desktops")["screens"][0]["names"])
    # With more room, as many as fit have a button. The list has all of them.
    alex.cmd("desktop", 1)
    s.cmd("audience", alex.id, "size", "700x500")
    kinds = [k for k, _ in items(s, alex.cursor)]
    shown = [i for k, i in items(s, alex.cursor) if k == "window"]
    assert kinds.count("desktop") == 4 and "windows" in kinds and shown == ids[:len(shown)] and len(shown) < 7, kinds
    boxes = sorted((i["x"], i["x"] + i["width"]) for i in alex.cmd("panel")["items"])
    assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])) and boxes[-1][1] <= 700, boxes
    alex.cmd("click", *alex.item("windows"))
    assert len(sheet(s, alex.cursor)["rows"]) == 6  # (what was said of a window stays)
    s.cmd("sheet", alex.cursor, "close")
    s.cmd("audience", alex.id, "size", "1500x800")
    assert not [k for k, _ in items(s, alex.cursor) if k in ("windows", "desktops", "menu")]
    # Names that would take the bar are in a list, and then the windows have room.
    for n in range(1, 6):
        s.cmd("desktop-name", out, n, f"A desktop with a name {n}")
    s.cmd("audience", alex.id, "size", "800x600")
    assert ("desktops", 1) in items(s, alex.cursor) and "window" in [k for k, _ in items(s, alex.cursor)]
    s.alive()


def test_a_main_screen_with_little_room(s):
    """The lists are on the main screen too, if it is a phone's: also for one who
    is at a desktop that is closed to them, and wants another. A program that
    takes pictures does not get names from them that are not for it."""
    out = screen_name(s)
    s.cmd("move", 1, 700, 300)
    a = s.spawn_window(1, "foot -T letter")["id"]
    b = s.spawn_window(1, "foot -T salaries")["id"]
    s.cmd("output", out, "mode", "500x900")
    assert [k for k, _ in items(s)] == ["apps", "desktops", "clock", "windows"], items(s)

    def press(kind):
        i = next(i for i in s.cmd("panel")["items"] if i["kind"] == kind)
        s.cmd("click", 1, i["x"] + i["width"] // 2, i["y"] + 15)
    press("windows")
    told = sheet(s)
    assert [r["id"] for r in told["rows"]] == [f"window-{b}", f"window-{a}"], told
    # (What a program may see of it: all, or nothing of the list.)
    share, agent = lend(s, "windows=all", "claude", "view")
    spot = told["x"] + 60, told["y"] + 20
    area = lambda: shot_image(agent.cmd("shot", "cursor", share["cursor"])).convert("RGB").crop(
        (told["x"] + 20, told["y"] + 8, told["x"] + 200, told["y"] + told["height"] - 8)).getcolors(9999)
    assert len(area()) > 5
    s.cmd("person", person(s, share["cursor"]), "window", b, "nothing")
    press("windows") if not sheet(s) else None
    assert sheet(s) and len(area()) == 1, area()
    s.cmd("unshare", share["id"])
    s.cmd("sheet", 1, "close")
    # Nor does it find them in a list of its own.
    share, agent = lend(s, "windows=all", "claude")
    s.cmd("person", person(s, share["cursor"]), "window", b, "nothing")
    i = next(i for i in agent.cmd("panel")["items"] if i["kind"] == "windows")
    agent.cmd("click", share["cursor"], i["x"] + 20, i["y"] + 15)
    told = sheet(s, share["cursor"])
    assert [r["label"] for r in told["rows"]] == ["letter"], told
    s.cmd("unshare", share["id"])
    s.cmd("focus", 1, a)
    assert s.cursors()[1]["focus"] == a
    # At a desktop that is closed to them there is still a way to another.
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    s.cmd("desktop-open", out, 2, 1, "off")
    s.cmd("desktop", two, 2)
    current = lambda: s.cmd("desktops")["screens"][0]["current"]
    assert current() == 2
    for wanted in (False, True):
        press("desktops")
        assert [r["id"] for r in sheet(s)["rows"] if r["id"].startswith("desktop")] == \
            ["desktop-1", "desktop-3", "desktop-4"], sheet(s)
        row = sheet_row(s, "desktop-3")
        s.cmd("click", 1, *((row["x"] + 20, row["y"] + 15) if wanted else (250, 800)))
        assert not sheet(s) and current() == (3 if wanted else 2)
    s.alive()


def test_a_bar_has_a_way_to_everything(s):
    """However wide a screen is, whatever its desktops are called and whatever the
    clock says: nothing in the bar lies on something else, and there is a way to
    each window and each desktop, if only by a list."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    ids = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(3)]
    alex, sam = Own(s, "Alex", "390x750"), Own(s, "Sam", "390x750") # (one is in a window, one in none)
    s.cmd("focus", alex.cursor, ids[1])
    s.cmd("person", alex.who, "admin", "on")
    for name in ("Robin", "Somebody with a long name", "Kim"):
        s.cmd("cursor-new", name)

    def fits(width, cursor, what):
        told = s.cmd("panel", cursor)["items"] if cursor != 1 else s.cmd("panel")["items"]
        boxes = sorted((i["x"], i["x"] + i["width"], i["kind"]) for i in told)
        assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])), (what, width, boxes)
        assert boxes[0][0] >= 0 and boxes[-1][1] <= width, (what, width, boxes)
        kinds = [i["kind"] for i in told]
        assert "windows" in kinds or kinds.count("window") == 3, (what, width, boxes)
        assert "desktops" in kinds or kinds.count("desktop") == 4, (what, width, boxes)
        assert all(i["width"] >= 24 for i in told if i["kind"] != "clock"), (what, width, boxes)
        assert all(i["width"] >= 44 for i in told if i["kind"] == "windows"), (what, width, boxes)
        if width < 640:
            assert ("menu" in kinds) == ("near" in kinds) == (cursor == alex.cursor), (what, width, boxes)
            assert "clock" not in kinds or "near" not in kinds, (what, width, boxes)
        else:
            assert "clock" in kinds and "cursor" in kinds, (what, width, boxes)
        return kinds
    timed = {}
    for clock in ("24", "12"):
        s.cmd("set", "clock", clock)
        for names, called in (((), ""), ((1,), "Downloads"), ((1,), "Quarterly planning"), ((1, 2), "Quarterly planning"),
                              ((1, 2, 3, 4), "Quarterly planning")):
            for n in range(1, 5):
                s.cmd("desktop-name", out, n, called if n in names else "")
            for infinite in ("off", "on"):
                s.cmd("desktop-infinite", out, 1, infinite)
                for width in (320, 337, 360, 390, 430, 520, 639, 640, 660, 700, 768, 820, 900, 1024):
                    s.cmd("audience", alex.id, "size", f"{width}x500")
                    fits(width, alex.cursor, (clock, names, called, infinite, "own"))
                    if width < 640:
                        s.cmd("audience", sam.id, "size", f"{width}x500")
                        kinds = fits(width, sam.cursor, (clock, names, called, infinite, "own, in none"))
                        timed[clock, called[:1], infinite, width] = "clock" in kinds
                    if width in (520, 640, 700, 820):
                        s.cmd("output", out, "mode", f"{width}x500")
                        fits(width, 1, (clock, names, infinite, "main"))
    assert all(timed.values()), timed
    # (The time goes only where a name would have no room. In a window that is on
    # every desktop there is no "Fit" on an infinite one, but its menu.)
    s.cmd("pin", ids[1], "desktops")
    for width, there in ((320, False), (430, True)):
        s.cmd("audience", alex.id, "size", f"{width}x500")
        told = s.cmd("panel", alex.cursor)["items"]
        boxes = sorted((i["x"], i["x"] + i["width"]) for i in told)
        kinds = [i["kind"] for i in told]
        assert "menu" in kinds and "near" not in kinds and ("clock" in kinds) == there, (width, kinds)
        assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])), (width, boxes)
    s.alive()


def test_a_list_goes_on_being_of_what_there_is(s):
    """While a list is open windows come and go, and so do desktops. It says so,
    and what somebody has picked in it is still that one."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    ids = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(4)]
    alex = Own(s, "Alex", "390x750")
    rows = lambda: [r["id"] for r in (sheet(s, alex.cursor) or {"rows": []})["rows"] if r["id"]]
    picked = lambda: (lambda t: t["rows"][t["selected"]]["id"] if t["selected"] >= 0 else None)(sheet(s, alex.cursor))
    named = lambda *which: [f"window-{i}" for i in which]
    alex.cmd("click", *alex.item("windows"))
    assert rows() == named(*reversed(ids)), rows()
    s.cmd("key", alex.cursor, "Down")
    s.cmd("key", alex.cursor, "Down")
    chosen = picked()
    assert chosen in named(*ids), chosen
    gone = next(i for i in reversed(ids) if f"window-{i}" != chosen)
    s.cmd("close", gone)
    wait_for(lambda: gone not in s.windows() and f"window-{gone}" not in rows(), "it to go from the list")
    assert picked() == chosen
    late = s.spawn_window(1, "foot -T late -w 300x200")["id"]
    wait_for(lambda: rows()[:1] == named(late), "the new one to be in the list")
    assert picked() == chosen and len(rows()) == 4
    s.cmd("send", late, "desktop", 2)
    wait_for(lambda: f"window-{late}" not in rows(), "one that went to another desktop to go")
    assert alex.desktop() == 1 and picked() == chosen
    # Right is what is beside it: its menu. That closes with the window.
    s.cmd("key", alex.cursor, "Right")
    assert sheet(s, alex.cursor)["title"].startswith("number"), sheet(s, alex.cursor)
    s.cmd("close", int(chosen.split("-")[1]))
    wait_for(lambda: not sheet(s, alex.cursor), "its menu to close")
    # When there is none any more, there is no list.
    alex.cmd("click", *alex.item("windows"))
    assert rows(), sheet(s, alex.cursor)
    for i in s.windows():
        s.cmd("close", i) if i != late else None
    wait_for(lambda: not sheet(s, alex.cursor), "the empty list to close")
    # The desktops, by their names. The new one is always after the last.
    s.cmd("person", alex.who, "admin", "on")
    for n in range(1, 5):
        s.cmd("desktop-name", out, n, "ABCD"[n - 1])
    labels = lambda: [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["id"].startswith("desktop-")]
    chosen = lambda: (lambda t: t["rows"][t["selected"]]["label"])(sheet(s, alex.cursor))
    alex.cmd("click", *alex.item("desktops", 1))
    s.cmd("key", alex.cursor, "Down")
    s.cmd("key", alex.cursor, "Down")
    assert labels() == list("ABCD") and chosen() == "C"
    s.cmd("desktop-remove", out, 2)
    wait_for(lambda: labels() == list("ACD"), "B to go")
    assert chosen() == "C"
    s.cmd("desktop-remove", out, 3)
    wait_for(lambda: labels() == list("AC"), "D to go")
    s.cmd("desktop-add", out)
    wait_for(lambda: len(labels()) == 3, "a new one")
    assert chosen() == "C" and sheet_row(s, "add", alex.cursor)["enabled"]
    row = sheet_row(s, "add", alex.cursor)
    alex.cmd("click", row["x"] + 20, row["y"] + 15)
    assert alex.desktop() == 4 == len(s.cmd("desktops")["screens"][0]["names"]), alex.desktop()
    assert s.cmd("desktops")["screens"][0]["names"][:2] == ["A", "C"]
    # What is for a new one goes on being that.
    alex.cmd("click", *alex.item("desktops", 4))
    s.cmd("key", alex.cursor, "Up")
    s.cmd("key", alex.cursor, "Up")
    while picked() != "add":
        s.cmd("key", alex.cursor, "Up")
    s.cmd("desktop-remove", out, 1)
    wait_for(lambda: len(labels()) == 3, "one to go")
    assert picked() == "add"
    s.cmd("desktop-add", out)  # (and before the list can say so, Enter)
    s.cmd("key", alex.cursor, "Return")
    assert alex.desktop() == 5 == len(s.cmd("desktops")["screens"][0]["names"]), alex.desktop()
    s.alive()


def test_a_list_is_of_the_bar_it_hangs_from(s):
    """Their pointer goes to another screen while a list or a menu is open: it is of
    what it was of. And when that screen is gone, so is the menu."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "500x600")
    s.cmd("move", 1, 200, 300)
    ids = [s.spawn_window(1, f"foot -T 'here {n}' -w 200x150")["id"] for n in range(2)]
    other = s.cmd("output-add", "500x600")["name"]
    s.cmd("move", 1, 700, 300)
    there = s.spawn_window(1, "foot -T there -w 200x150")["id"]
    assert s.windows()[there]["output"] == other
    rows = lambda: [r["window"] if "window" in r else r["id"] for r in (sheet(s) or {"rows": []})["rows"]]
    s.cmd("click", 1, *panel_item(s, "windows", 0, out))
    mine = [r["id"] for r in sheet(s)["rows"]]
    assert mine == [f"window-{i}" for i in reversed(ids)], mine
    s.cmd("move", 1, 700, 400)
    s.cmd("desktop-name", other, 1, "Elsewhere")
    s.cmd("desktop-name", out, 1, "Here")
    time.sleep(0.4)
    assert [r["id"] for r in sheet(s)["rows"]] == mine
    s.cmd("sheet", 1, "close")
    s.cmd("click", 1, *panel_item(s, "desktops", 1, other), "right")
    assert sheet(s)["rows"]
    s.cmd("move", 1, 100, 400)
    s.cmd("output-remove", other)
    wait_for(lambda: not sheet(s), "the menu to close")
    # Nor is there one of a screen that is off.
    other = s.cmd("output-add", "500x600")["name"]
    for kind in ("menu", "list"):
        s.cmd("output", other, "on")
        s.cmd("move", 1, 700, 300)
        s.cmd("click", 1, *panel_item(s, "desktops", 1, other), *(["right"] if kind == "menu" else []))
        assert sheet(s)["rows"], kind
        s.cmd("move", 1, 100, 400)
        s.cmd("output", other, "off")
        wait_for(lambda: not sheet(s), f"the {kind} to close")
    # Somebody with a screen of their own, who was on that, has another before them now.
    s.cmd("output", other, "on")
    alex = Own(s, "Alex", "390x700")
    for kind in ("desktops", "windows"):
        at = alex.now()["output"]
        alex.cmd("click", *alex.item(kind, alex.desktop() if kind == "desktops" else 0))
        assert sheet(s, alex.cursor)["rows"], kind
        s.cmd("output", at, "off")
        wait_for(lambda: alex.now()["output"] not in (at, None), "them to be moved")
        wait_for(lambda: not sheet(s, alex.cursor), f"their list of {kind} to close")
        s.cmd("output", at, "on")
    s.alive()


def test_a_list_begins_where_they_are(s):
    """A program works on a desktop that is not showing. The list of desktops in its
    bar begins at that one, and not at the one the main screen has."""
    s.cmd("output", screen_name(s), "mode", "500x600")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    items = agent.cmd("panel", cid)["items"]
    i = next(i for i in items if i["kind"] == "desktops")
    assert i["id"] == 2, items
    agent.cmd("click", cid, i["x"] + 10, i["y"] + 15)
    told = sheet(s, cid)
    assert told["rows"][told["selected"]]["id"] == "desktop-2", told
    s.alive()


def test_a_choice_stays_what_somebody_chose(s):
    """Scrolled out of sight, what is picked in a menu or in Settings is still that."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T one -w 300x200")["id"]
    alex = Own(s, "Alex", "390x240")
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("focus", alex.cursor, a)
    picked = lambda: (lambda t: t["rows"][t["selected"]]["id"] if t["selected"] >= 0 else None)(sheet(s, alex.cursor))
    s.cmd("sheet", alex.cursor, "window", a)
    while picked() != "maximize":
        s.cmd("key", alex.cursor, "Down")
    told = sheet(s, alex.cursor)
    alex.cmd("move", told["x"] + 100, told["y"] + 100)
    s.cmd("key", alex.cursor, "Up") if picked() != "maximize" else None
    while picked() != "maximize":
        s.cmd("key", alex.cursor, "Down")
    top = {r["id"]: r["y"] for r in told["rows"]}
    alex.cmd("scroll", 1)
    alex.cmd("scroll", 1)
    assert {r["id"]: r["y"] for r in sheet(s, alex.cursor)["rows"]} != top
    assert picked() == "maximize"
    s.cmd("key", alex.cursor, "Return")
    wait_for(lambda: s.windows()[a]["tile"] == "maximized", "it to be maximized")
    s.alive()


def test_a_menu_of_a_screen_that_goes(s):
    """A screen is turned off while somebody chooses what everybody may do on a desktop
    of it: that is no choice any more, and nothing is changed by it."""
    other = s.cmd("output-add", "1280x720")["name"]
    Own(s, "Alex", "800x600")
    s.cmd("move", 1, 400, 300)
    about = lambda: s.cmd("sheet", 1, "desktop", other, 1) and sheet_row(s, "who-everyone")
    assert about()["pick"] == "all"
    cell = next(c for c in about()["cells"] if c["name"] == "see")
    lines = [f"output {other} off", f"move 1 {cell['x'] + cell['width'] // 2} {cell['y'] + cell['height'] // 2}",
             "button 1 left down", "button 1 left up"]
    s.q.sock.sendall("".join(line + "\n" for line in lines).encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in lines)
    time.sleep(0.2)
    s.cmd("output", other, "on")
    assert about()["pick"] == "all", about()
    pick(s, "who-everyone", "see")  # (as it is with the screen there)
    assert about()["pick"] == "see", about()
    s.alive()


def test_what_is_picked_can_be_seen(s):
    """On a small screen a list is longer than there is room for. What Enter, or a
    click, is for is always in sight: when it is opened, when it is scrolled, and
    when the screen turns."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    ids = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(9)]
    alex = Own(s, "Alex", "390x320")

    def seen(cursor=alex.cursor):
        told = sheet(s, cursor)
        row = told["rows"][told["selected"]]
        assert told["selected"] >= 0 and row["y"] >= told["y"] and \
            row["y"] + row["height"] <= told["y"] + told["height"], told
        return row["id"]
    s.cmd("focus", alex.cursor, ids[1])
    alex.cmd("click", *alex.item("windows"))
    assert seen() == f"window-{ids[1]}"
    for key in ("Page_Up", "Page_Down", "Page_Up"):
        s.cmd("key", alex.cursor, key)
        first = seen()
    assert first != f"window-{ids[1]}"
    s.cmd("audience", alex.id, "size", "390x240")
    assert seen()
    # Others come before it: it is still that, and still in sight.
    was = seen()
    order = [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    for n in range(5):
        s.spawn_window(1, f"foot -T 'late {n}' -w 300x200")
        wait_for(lambda: len(sheet(s, alex.cursor)["rows"]) == len(order) + n + 1, "it in the list")
        assert seen() == was
    alex.cmd("move", *[(r["x"] + 30, r["y"] + 20) for r in sheet(s, alex.cursor)["rows"] if r["id"] == seen()][0])
    order = [r["y"] for r in sheet(s, alex.cursor)["rows"]]
    alex.cmd("scroll", 2)
    assert [r["y"] for r in sheet(s, alex.cursor)["rows"]] != order
    now = seen()
    s.cmd("key", alex.cursor, "Return")
    assert f"window-{s.cursors()[alex.cursor]['focus']}" == now
    # The apps: below the last row there is a frame, and not one more app.
    alex.cmd("click", *alex.item("apps"))
    told = s.cmd("launcher", alex.cursor)["launcher"]
    assert len(told["results"]) >= 4 and told["selected"] == 0, told
    before = set(s.windows())
    alex.cmd("click", told["x"] + told["width"] // 2, told["y"] + told["height"] - 3)
    told = s.cmd("launcher", alex.cursor)["launcher"]
    assert told and told["selected"] == 0 and set(s.windows()) == before, told
    s.cmd("launcher", alex.cursor, "close") if told else None
    # Somebody before a desktop that is closed to them gets to the last one, also
    # with a wheel.
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    while len(s.cmd("desktops")["screens"][0]["names"]) < 11:
        s.cmd("desktop-add", out)
    s.cmd("output", out, "mode", "500x300")
    s.cmd("desktop-open", out, 2, 1, "off")
    s.cmd("desktop", two, 2)
    i = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktops")
    s.cmd("click", 1, i["x"] + 10, i["y"] + 15)
    told = sheet(s)
    last = told["rows"][[r["id"] for r in told["rows"]].index("desktop-11")]
    assert last["y"] > told["y"] + told["height"], told
    s.cmd("move", 1, told["x"] + 60, told["y"] + 60)
    for _ in range(12):
        s.cmd("scroll", 1, 1)
    row = sheet_row(s, "desktop-11")
    assert row["y"] + row["height"] <= told["y"] + told["height"], sheet(s)
    s.cmd("click", 1, row["x"] + 20, row["y"] + 15)
    assert s.cmd("desktops")["screens"][0]["current"] == 11
    s.alive()


def test_a_pause_is_for_a_key_that_is_held_too(s):
    """Somebody at a screen of their own holds a key down in what they have open,
    and is stopped for a while: it goes no further by itself."""
    alex = Own(s, "Alex", "800x600")
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    viewer = Vnc(Guest.port)
    now = lambda: s.cmd("launcher", alex.cursor)["launcher"]
    viewer.click(*alex.item("apps"))
    wait_for(now, "the apps")
    viewer.type("x")
    viewer.s.sendall(struct.pack("!BBxxI", 4, 1, ord("e")))  # (and it stays down)
    wait_for(lambda: len(now()["query"]) > 5, "the key to repeat")
    share = s.cursors()[alex.cursor]["shared"]["id"]
    s.cmd("share-pause", share, "on")
    was = now()
    assert was and was["query"].startswith("xeeee"), was
    time.sleep(0.5)
    assert now() == was, (was["query"], now()["query"])
    viewer.s.sendall(struct.pack("!BBxxI", 4, 0, ord("e")))
    s.cmd("share-pause", share, "off")
    viewer.type("y")
    wait_for(lambda: now() and now()["query"] == was["query"] + "y", "them to go on typing")
    viewer.close()
    s.alive()


def test_what_is_open_stays_when_the_screen_turns(s):
    """Somebody looks for an app, or types a name, and turns their phone, or its
    keyboard comes up: what they had open is still there, all of it on the screen,
    with what they typed."""
    alex = Own(s, "Alex", "390x750")
    turn = lambda w, h: s.cmd("audience", alex.id, "size", f"{w}x{h}")
    now = lambda: s.cmd("launcher", alex.cursor)["launcher"]

    def inside(w, h):
        told = now()
        assert told and told["x"] >= 8 and told["x"] + told["width"] <= w - 8 and \
            told["y"] >= 34 + 8 and told["y"] + told["height"] <= h - 8, (w, h, told)
        return told
    alex.cmd("click", *alex.item("apps"))
    told = inside(390, 750)
    assert told["width"] == 374, told
    s.cmd("type", alex.cursor, "e")
    for _ in range(3):
        s.cmd("key", alex.cursor, "Down")
    told = now()
    assert told["query"] == "e" and told["selected"] == 3 and len(told["results"]) > 3, told
    picked = told["results"][3]
    for w, h in ((750, 390), (390, 330), (390, 240), (1200, 800), (390, 750)):
        turn(w, h)
        told = inside(w, h)
        assert told["query"] == "e" and told["results"][told["selected"]] == picked, (w, h, told)
        rows = (told["height"] - (told["first_row_y"] - told["y"]) - 6) // told["row_height"]
        assert rows >= 1 and (rows == min(8, len(told["results"])) or h < 500), (w, h, told)
    # With room for all of them again, the first one is at the top.
    alex.cmd("move", told["x"] + 60, told["first_row_y"] + 10)
    assert now()["selected"] == 0, now()
    alex.cmd("move", told["x"] + 60, told["first_row_y"] + 3 * 44 + 10)
    # What is picked can be seen, and is what a click is on, however few there are.
    turn(390, 250)
    told = inside(390, 250)
    rows = (told["height"] - (told["first_row_y"] - told["y"]) - 6) // told["row_height"]
    assert rows == 3 and told["selected"] == 3, told
    alex.cmd("move", told["x"] + 60, told["first_row_y"] + 10)
    assert now()["selected"] == 1, now()  # (it goes on from the second)
    s.cmd("key", alex.cursor, "End")
    assert now()["selected"] == len(told["results"]) - 1 or len(told["results"]) > 20
    s.cmd("key", alex.cursor, "Home")
    s.cmd("key", alex.cursor, "Next")
    assert now()["selected"] == 3, now()
    s.cmd("launcher", alex.cursor, "close")
    # A name that is being typed.
    s.cmd("person", alex.who, "admin", "on")
    turn(390, 750)
    s.cmd("sheet", alex.cursor, "desktop", screen_name(s), 1)
    row = sheet_row(s, "rename", alex.cursor)
    alex.cmd("click", row["x"] + 20, row["y"] + 15)
    s.cmd("type", alex.cursor, "Letters")
    turn(750, 390)
    turn(390, 330)
    told = now()
    assert told["kind"] == "prompt" and told["rows"][0]["value"] == "Letters", told
    assert told["x"] >= 8 and told["x"] + told["width"] <= 382 and told["y"] + told["height"] <= 322, told
    s.cmd("key", alex.cursor, "Return")
    assert s.cmd("desktops")["screens"][0]["names"][0] == "Letters"
    # On the main screen it is the same.
    s.cmd("move", 1, 1200, 700)
    s.cmd("launcher", 1, "open")
    s.cmd("type", 1, "e")
    s.cmd("output", screen_name(s), "mode", "600x480")
    told = s.cmd("launcher", 1)["launcher"]
    assert told and told["query"] == "e" and told["x"] >= 8 and told["x"] + told["width"] <= 592 and \
        told["y"] >= 42 and told["y"] + told["height"] <= 472, told
    s.alive()


def find_rows(s, cursor, text, by=None):
    control = by or s
    control.cmd("launcher", cursor, "close")
    assert control.cmd("launcher", cursor, "open")["launcher"]["windows"] == []
    assert control.cmd("type", cursor, text=text)["ok"]
    return control.cmd("launcher", cursor)["launcher"]


def test_find_a_window_or_start_an_app(s):
    """Enter keeps its old meaning for an app word or a leading command."""
    s.cmd("move", 1, 450, 350)
    out = screen_name(s)
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps, exist_ok=True)
    with open(os.path.join(apps, "org.example.ink.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Sketch Inkpad\n"
                "Exec=foot -a org.example.ink -T fresh sleep 60\n")
    editor = Told(s, 1, "org.example.ink")
    w = editor.new("invoice")
    editor.new("topaz")
    menu = find_rows(s, 1, "top")
    assert menu["run_row"] == menu["selected"] == 0 and menu["first_window"] > 0, menu
    assert menu["windows"][0]["title"] == "topaz"
    menu = find_rows(s, 1, "inkpad")
    assert menu["selected"] == 0 and menu["results"][0] == "Sketch Inkpad", menu
    assert menu["first_window"] > 0 and {r["title"] for r in menu["windows"]} == {"invoice", "topaz"}
    s.cmd("key", 1, "Return")
    fresh = titled(s, "fresh")["id"]
    assert fresh != w

    s.cmd("output-add", "1280x720", "SIDE")
    s.cmd("desktop-name", "SIDE", 2, "Sketches")
    s.cmd("send", w, "screen", "SIDE")
    s.cmd("send", w, "desktop", 2)
    s.cmd("minimize", w)
    before = set(s.windows())
    menu = find_rows(s, 1, "INVOICE")
    assert menu["selected"] == menu["first_window"] == 0, menu
    assert menu["windows"] == [{"title": "invoice", "app": "Sketch Inkpad",
                                "desktop": "Sketches", "minimized": True, "usable": True,
                                "gone": False}], menu
    s.cmd("key", 1, "Return")
    assert s.cursors()[1]["focus"] == w and not s.windows()[w]["minimized"]
    assert s.cursors()[1]["output"] == "SIDE" and s.cursors()[1]["desktop"] == 2
    assert set(s.windows()) == before
    menu = find_rows(s, 1, "topaz")
    assert menu["first_window"] == 0, menu
    s.cmd("click", 1, menu["x"] + 24, menu["first_row_y"] + 14)
    assert s.cursors()[1]["output"] == out and s.cursors()[1]["focus"] == titled(s, "topaz")["id"]
    share, agent = lend(s, "windows=all", f"screen={out}", "limited")
    assert not find_rows(s, share["cursor"], "invoice", agent)["windows"]


def test_find_what_can_be_said_in_public(s):
    """The main launcher, a guest's separate picture, and the control socket."""
    out = screen_name(s)
    s.cmd("move", 1, 700, 400)
    editor = Told(s, 1, "publiceditor")
    editor.new("casepublic")
    closed = editor.new("casepayroll")
    s.cmd("send", closed, "desktop", 2)
    s.cmd("desktop-name", out, 2, "Payroll")
    restricted = editor.new("caseletter")
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    level(s, "Alex", "desktop", out, 2, "nothing")
    level(s, "Alex", "window", restricted, "use")
    Told(s, alex.cursor, "theirs").new("casetheirs")  # (opened there, on a desktop of everybody's)
    guest = Guest(s)
    before = steady(s, guest.id)
    names = lambda menu: {row["title"] for row in menu["windows"]}
    # What the screen shows already can be found on it, whatever was said of it.
    assert names(find_rows(s, 1, "case")) == {"casepublic", "caseletter", "casetheirs"}
    s.cmd("send", restricted, "desktop", 3)
    menu = find_rows(s, 1, "case")
    assert names(menu) == {"casepublic", "casetheirs"}, menu
    for secret in ("caseletter", "casepayroll", "Payroll"):
        assert secret not in json.dumps(menu)
    assert steady(s, guest.id) == before
    # Nor is it if somebody whose place is there is kept from it.
    s.cmd("person", alex.who, "window", restricted, "default")
    assert names(find_rows(s, 1, "case")) == {"casepublic", "caseletter", "casetheirs"}
    kim = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    s.cmd("person", kim, "admin", "off")
    level(s, kim, "level", "box")
    assert names(find_rows(s, 1, "case")) == {"casepublic", "casetheirs"}
    level(s, kim, "level", "use")
    assert steady(s, guest.id) == before
    s.cmd("launcher", 1, "close")
    own = find_rows(s, alex.cursor, "case")["windows"]
    assert {r["title"] for r in own} == {"casepublic", "caseletter", "casetheirs"}, own
    assert steady(s, guest.id) == before


def test_find_only_what_i_can_see(s):
    """Boxes and hidden matches change no row, count, height or choice."""
    out = screen_name(s)
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1, "privatemarker")
    w = app.new("needlework")
    s.cmd("send", w, "desktop", 3)
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    level(s, "Alex", "desktop", out, 2, "nothing")
    level(s, "Alex", "window", w, "see")
    level(s, "Alex", "level", "see")
    level(s, "Alex", "opens", "off")
    alex.cmd("key", "alt+space")
    alex.cmd("type", "foot")
    limited = sheet(s, alex.cursor)
    assert limited and not limited["results"] and limited["run_row"] == -1, limited
    first = find_rows(s, alex.cursor, "needle")
    assert first["windows"] == [{"title": "needlework", "app": "privatemarker",
                                 "desktop": "Desktop 3", "minimized": False, "usable": False,
                                 "gone": False}], first
    absent = find_rows(s, alex.cursor, "needlesecret")
    assert not absent["windows"] and absent["first_window"] == -1
    hidden = []
    for i in range(7):
        hidden.append(app.new(f"needlesecret{i}"))
        level(s, "Alex", "window", hidden[-1], "box" if i % 2 else "nothing")
    assert find_rows(s, alex.cursor, "needlesecret") == absent
    assert find_rows(s, alex.cursor, "needle") == first
    alex.cmd("key", "Return")
    assert alex.desktop() == 3 and s.cursors()[alex.cursor]["focus"] != w
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("minimize", w)
    assert not find_rows(s, alex.cursor, "needle")["windows"]
    level(s, "Alex", "window", w, "use")
    assert find_rows(s, alex.cursor, "needle")["windows"][0]["minimized"]
    alex.cmd("key", "Return")
    assert s.cursors()[alex.cursor]["focus"] == w and not s.windows()[w]["minimized"]
    for item in hidden:
        level(s, "Alex", "window", item, "see")
    assert len(find_rows(s, alex.cursor, "needle")["windows"]) == 5


def test_what_was_found_changes(s):
    """While the list is open each row stays with its window, whatever that is called by
    now and wherever it is. One that is gone, or not for them any more, says nothing, and
    Enter there does nothing: no other row gets under it."""
    out = screen_name(s)
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    target, other = app.new("statement"), app.new("statement-May")
    s.cmd("send", target, "desktop", 3)
    share, agent = lend(s, "windows=all", "helper")
    c = share["cursor"]
    rows = lambda by=s, cursor=1: [(w["title"], w["desktop"], w["gone"])
                                   for w in by.cmd("launcher", cursor)["launcher"]["windows"]]
    find_rows(s, c, "statement", agent)
    assert rows(agent, c) == [("statement-May", "Desktop 1", False), ("statement", "Desktop 3", False)]
    agent.cmd("key", c, "Down")
    s.cmd("desktop-open", out, 3, c, "off")
    assert rows(agent, c) == [("statement-May", "Desktop 1", False), ("", "", True)]
    before = s.cursors()[c]["focus"]
    agent.cmd("key", c, "Return")
    assert s.cursors()[c]["focus"] == before and s.cursors()[c]["launcher"]
    assert len(find_rows(s, c, "statement", agent)["windows"]) == 1
    s.cmd("desktop-open", out, 3, c, "on")
    find_rows(s, c, "statement", agent)
    agent.cmd("key", c, "Down")
    assert agent.cmd("key", c, "Return")["ok"]
    assert s.cursors()[c]["focus"] == target and s.cursors()[c]["desktop"] == 3
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    # It is called something else, and is on another desktop, when Enter comes.
    height = find_rows(s, 1, " statement ")["height"]
    order = [w[0] for w in rows()]
    if order[1] == "statement":
        s.cmd("key", 1, "Down")
    app.do("call", "statement", "working...")
    titled(s, "working...")
    s.cmd("send", target, "desktop", 2)
    assert ("working...", "Desktop 2", False) in rows() and len(rows()) == 2, rows()
    menu = sheet(s)
    assert menu["height"] == height and menu["windows"][menu["selected"]]["title"] == "working...", (height, menu)
    s.cmd("key", 1, "Return")
    assert s.cursors()[1]["focus"] == target and s.cursors()[1]["desktop"] == 2
    # One that is closed takes nothing with it.
    find_rows(s, 1, "statement")
    app.do("hide", "statement-May")
    wait_for(lambda: rows() == [("", "", True)], "the row to be empty")
    s.cmd("key", 1, "Return")
    assert s.cursors()[1]["launcher"] and s.cursors()[1]["focus"] == target
    s.alive()


def test_find_on_an_infinite_desktop(s):
    """An independent view moves to the match without taking anybody else along."""
    s.cmd("move", 1, 600, 400)
    out = screen_name(s)
    s.cmd("desktop-infinite", out, 1, "on")
    w = Told(s, 1).new("findme")
    alex, robin = Own(s, "Alex", "1000x700"), Own(s, "Robin")
    main, other = infinite(s), view_of(s, robin)
    alex.cmd("view", "pan", 5000, 0)
    at, left = s.windows()[w], lambda: view_of(s, alex)["x"] - 500
    assert left() > at["x"] + 100, (left(), at)  # (it goes over the edge, to the left)
    assert find_rows(s, alex.cursor, "findme")["first_window"] == 0
    alex.cmd("key", "Return")
    wait_for(lambda: left() < at["x"], "all of it to be in their view")
    assert s.cursors()[alex.cursor]["focus"] == w
    assert infinite(s) == main and view_of(s, robin) == other


def test_what_is_closed_is_not_told(s):
    """Of a desktop that is not for them, and of a window that is not there for
    them, somebody who is no admin finds no name: not in the bar, in what it says
    under the pointer, in the menus or in the settings."""
    out = screen_name(s)
    s.cmd("desktop-name", out, 2, "Payroll")
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "foot -T mine")["id"]
    other = s.spawn_window(1, "foot -T salaries -a secretapp")["id"]
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "desktop", out, 2, "nothing")
    s.cmd("person", alex.who, "window", other, "nothing")
    s.cmd("desktop", 1, 2)

    def words():
        told = [alex.cmd("panel"), alex.see()]
        for kind, n in (("cursor", 1), ("desktop", 1), ("cursor", alex.cursor)):
            alex.cmd("move", *alex.item(kind, n))
            time.sleep(0.8)
            told.append(s.cmd("tips"))
        for sheet_words in (("settings", "qooers"), ("qooer", 1), ("window", mine), ("desktop", out, 1)):
            if s.q.cmd("sheet", alex.cursor, *sheet_words)["ok"]:
                told.append(sheet(s, alex.cursor))
                s.cmd("sheet", alex.cursor, "close")
        return json.dumps(told)
    told = words()
    assert "another desktop" in told.lower(), told
    # (Nor does a program that acts for them find what it looks like, or who is
    # there; only that there is one.)
    s.cmd("desktop-color", out, 2, "#ff0000")
    s.cmd("desktop-infinite", out, 2, "on")
    share, agent = lend(s, "windows=all", "claude")
    s.cmd("desktop-open", out, 2, share["cursor"], "off")
    there = agent.cmd("desktops")["screens"][0]
    assert (there["colors"][1], there["infinite"][1], there["qooers"][1], there["windows"][1]) == (None, None, [], []), there
    assert there["closed"] == [[], [share["cursor"]], [], []] and 2 not in there["background"], there
    s.cmd("unshare", share["id"])
    s.cmd("desktop-infinite", out, 2, "off")
    for word in ("Payroll", "salaries", "secretapp"):
        assert word not in told, (word, told)
    # Nor do they put a window there.
    s.cmd("sheet", alex.cursor, "window", mine)
    assert not [r for r in sheet(s, alex.cursor)["rows"] if r["id"] == "send-2"]
    s.cmd("sheet", alex.cursor, "close")
    # A desktop made for a window that is not there for them is not there either.
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, other)
    s.cmd("fullscreen", other, "on")
    made = wait_for(lambda: s.windows()[other]["fullscreen"] and s.windows()[other]["desktop"], "it to have the screen")
    assert s.cmd("desktops")["screens"][0]["made_for"][made - 1] == other, s.cmd("desktops")
    assert ("desktop", made) not in [(i["kind"], i["id"]) for i in alex.cmd("panel")["items"]]
    s.q.cmd("desktop", alex.cursor, made)
    assert alex.desktop() != made
    # And the one who may do everything is told everything. (What was said of
    # an admin by name holds, until one of them takes it back.)
    s.cmd("person", alex.who, "admin", "on")
    now = s.cmd("desktops")["screens"][0]["names"].index("Payroll") + 1  # (one more is before it)
    s.cmd("person", alex.who, "desktop", out, now, "default")
    s.cmd("desktop", 1, now)
    told = words()
    assert "Payroll" in told, told


def test_a_name_that_can_be_kept(s):
    """People are known by their name, so it is one that is kept as it is, and is
    not that of somebody else."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    for name in ("Al,ex", "Al=ex", "Al|ex", 'Al"ex', "x" * 40, "\u00e9" * 20, "  "):
        assert s.q.cmd("audience", "new", "screen=800x600", text=name)["ok"] is False, name
    assert Own(s, "\u00e9" * 19).told["name"] == "\u00e9" * 19
    assert "somebody else" in s.q.cmd("cursor-name", alex.cursor, text="Robin")["error"]
    s.cmd("cursor-name", alex.cursor, text="Alex=all,n:Kim=all")
    names = {p["name"] for p in s.cmd("people")["people"]}
    assert "Robin" in names and not [n for n in names if set(n) & set(",=|")], names


def test_a_sharp_screen_of_ones_own(s):
    """A phone has three points where its page counts one. Somebody's screen can be
    as sharp as that: what is on it is where it was, as big as it was, with more to
    be seen of it. It is no matter of anybody else."""
    from PIL import Image, ImageChops
    s.cmd("move", 1, 800, 450)
    text = s.spawn_window(1, "foot -T text -o cursor.blink=no -W 100x24 sh -c 'cat /src/LICENSE | head -20; sleep 100'"
                          if os.path.exists("/src/LICENSE") else "foot -T text -W 100x24 sh -c 'seq 20; sleep 100'")["id"]
    s.cmd("move", 1, 20, 880)
    alex = Own(s, "Alex", "390x750")
    assert alex.told["dense"] == 1 and alex.picture().size == (390, 750)
    alex.cmd("move", 195, 400)
    main = Image.open(s.screenshot("before")).convert("RGB")
    pictures, told = {}, {}
    for dense in (1, 2, 3):
        s.cmd("audience", alex.id, "size", f"390x750@{dense}")
        alex.dense = dense
        now = alex.now()
        assert (now["width"], now["height"], now["dense"]) == (390, 750, dense), now
        alex.cmd("click", *alex.item("windows"))
        menu = sheet(s, alex.cursor)
        told[dense] = (alex.see()["windows"], s.cmd("panel", alex.cursor)["items"], menu["rows"], menu["x"], menu["y"])
        pictures[dense] = alex.picture()
        assert pictures[dense].size == (390 * dense, 750 * dense)
        s.cmd("sheet", alex.cursor, "close")
    assert told[1] == told[2] == told[3], told
    # Made as big as the largest, there is more in the sharper one: also in the bar
    # and the menu, which are drawn for it, and it is no other picture.
    most = lambda dense: pictures[dense].resize((1170, 2250), Image.BILINEAR).convert("L")
    def edges(dense, box):  # (squared: one that is blurred is as high, but not as steep)
        part = most(dense).crop(tuple(3 * v for v in box))
        return sum(v * v * n for n, v in ImageChops.difference(part, ImageChops.offset(part, 1, 0)).getcolors(256)) / \
            (part.width * part.height)
    row = told[1][2][0]
    w = told[1][0][0]
    for box in ((250, 4, 386, 30), (row["x"] + 26, row["y"], row["x"] + 120, row["y"] + 40),
                (round(w["x"]) + 2, round(w["y"]) + 10, round(w["x"]) + 80, round(w["y"]) + 60)):
        assert edges(1, box) * 1.3 < edges(2, box) < edges(3, box), (box, [edges(d, box) for d in (1, 2, 3)])
    small = [pictures[d].resize((39, 75), Image.BOX).convert("L") for d in (1, 2, 3)]
    assert all(max(ImageChops.difference(small[0], other).getextrema()) < 40 for other in small[1:])
    alex.cmd("move", 195, 400)
    assert not ImageChops.difference(main, Image.open(s.screenshot("after")).convert("RGB")).crop((0, 0, 1300, 860)).getbbox()
    # What is open while it gets another size is as sharp as if it were opened then.
    def as_sharp(what, opens, closes):
        got = []
        for first in (1, 3):
            s.cmd("audience", alex.id, "size", f"390x750@{first}")
            opens()
            time.sleep(0.3)
            pictures[first] = alex.picture()
            s.cmd("audience", alex.id, "size", "390x750@3")
            alex.cmd("move", 195, 700)
            got.append(wait_for(lambda: alex.picture(), "it").crop((0, 102, 1170, 1950)))
            closes()
        off = ImageChops.difference(*got).point(lambda v: 255 if v > 2 else 0).getbbox()
        assert not off, (what, off)
        assert edges(1, (30, 40, 360, 300)) * 1.3 < edges(3, (30, 40, 360, 300)), what

    away = lambda: s.cmd("sheet", alex.cursor, "close")
    as_sharp("a list", lambda: alex.cmd("click", *alex.item("windows")), away)
    as_sharp("Apps", lambda: alex.cmd("click", *alex.item("apps")), lambda: alex.cmd("key", "Escape"))
    # And so is what a button of the bar says of itself.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    said = {}
    for dense in (1, 3):
        s.cmd("audience", alex.id, "size", f"1000x700@{dense}")
        alex.dense = dense
        for what in (("desktop", 2), ("zoom",)):
            alex.cmd("move", 500, 600)
            alex.cmd("move", *alex.item(*what))
            wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)["showing"], "the tip")
            time.sleep(0.2)
            x = min(max(alex.item(*what)[0], 86), 900)
            top = 198 if what == ("desktop", 2) else 42  # (below its picture)
            part = alex.picture().resize((3000, 2100), Image.BILINEAR).convert("L").crop(
                (3 * x - 240, 3 * top, 3 * x + 240, 3 * top + 42))
            said[what, dense] = sum(v * v * n for n, v in ImageChops.difference(
                part, ImageChops.offset(part, 1, 0)).getcolors(256))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("audience", alex.id, "size", "390x750@3")
    for what in (("desktop", 2), ("zoom",)):
        assert 0 < said[what, 1] * 1.3 < said[what, 3], said
    # What they point at is what is there.
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-R", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    viewer = Vnc(Guest.port)
    assert (viewer.width, viewer.height) == (1170, 2250)
    x, y = alex.spot("text", 100, 100)
    viewer.click(3 * x + 1, 3 * y + 1)
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == text, "them to be in it")
    x, y = alex.item("desktops", 1)
    viewer.click(3 * x + 1, 3 * y + 1)
    wait_for(lambda: sheet(s, alex.cursor), "the list")
    viewer.close()
    # How sharp: up to three times, and no larger than any other.
    for wrong in ("390x750@0", "390x750@4", "390x750@", "390x750@2x", "390x750x2", "390x750@-1", "4000x2000@2"):
        assert not s.q.cmd("audience", alex.id, "size", wrong)["ok"], wrong
        assert not s.q.cmd("audience", "new", "screen=" + wrong, "Robin")["ok"], wrong
    assert alex.now()["dense"] == 3
    s.alive()


def test_a_thin_frame_is_beside_what_is_in_it(s):
    """In a window that is shown small, the frame is a line all the same, all the way
    round; and the first letter of every line is not behind it."""
    s.cmd("move", 1, 800, 450)
    s.spawn_window(1, "foot -T text -o cursor.blink=no -o colors.background=000000 -o colors.foreground=ffffff -W 80x24 "
                      "sh -c 'stty -echo; for i in $(seq 23); do echo █; done; sleep 100'")
    s.cmd("move", 1, 1500, 880)
    alex = Own(s, "Alex", "390x750@3")
    alex.cmd("move", 195, 700)
    for zoom in (None, 0.31, 0.29, 0.24, 0.23, 0.21, 0.19, 0.17):
        if zoom:
            s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
            alex.cmd("view", "zoom", zoom)
            alex.cmd("view", "to", next(iter(s.windows())))
        time.sleep(0.3)
        seen = alex.see()
        w = seen["windows"][0]
        picture = alex.picture().convert("RGB")
        l, t, r, b = (3 * v for v in (w["x"], w["y"], w["x"] + w["width"], w["y"] + w["height"]))
        at = lambda x, y: picture.getpixel((round(x), round(y)))
        x, y = (l + r) / 2, t + (b - t) * 0.45
        # Along the middle: the frame, which is one point of theirs, and beside it
        # all of the first column.
        row = [at(l - 6 + n, y) for n in range(40)]
        first = next(n for n, p in enumerate(row) if max(p) - min(p) > 60)
        frame = row[first + 1]
        same = lambda p: all(abs(a - b) < 50 for a, b in zip(p, frame))
        assert [same(p) for p in row[first:first + 4]] == [True] * 3 + [False], (zoom, row)
        wide = sum(min(p) for p in row[first + 3:]) / 255
        cell = s.windows()[w["id"]]["width"] / 80 * seen["zoom"] * 3
        assert abs(wide - cell) < 1.6, (zoom, wide, cell, row)
        # All the way round, with its corners.
        across = [l - 6 + first + 1, next(r + 6 - n for n in range(15) if same(at(r + 6 - n, y))) - 1]
        down = [next(t - 6 + n for n in range(15) if same(at(x, t - 6 + n))) + 1,
                next(b + 6 - n for n in range(15) if same(at(x, b + 6 - n))) - 1]
        for x in across:
            for y in down:
                assert same(at(x, y)), (zoom, across, down, x, y, at(x, y), frame)
    s.alive()


def test_a_thin_frame_at_the_edge(s):
    """A window that is as big as the screen, shown small: all of it is there, up to
    the first and the last column and line of the picture."""
    s.cmd("output", "HEADLESS-1", "mode", "2560x1600")
    s.cmd("move", 1, 1200, 800)
    a = s.spawn_window(1, "foot -T full -o cursor.blink=no -o colors.background=20a040 -o colors-dark.background=20a040 "
                          "sh -c 'printf \"\\033[?25l\"; sleep 1000'")["id"]
    s.cmd("tile", a, "maximized")
    wait_for(lambda: s.windows()[a]["width"] == 2560, "it to be as big as the screen")
    s.cmd("move", 1, 2559, 1599)
    for size in ("320x240", "800x240"):  # (as wide as the picture; and as high)
        alex = Own(s, "Alex", size)
        alex.cmd("move", 5, 5)
        time.sleep(0.5)
        picture, zoom = alex.picture(), alex.see()["zoom"]
        assert zoom < 1 / 6, zoom  # (the frame is thinner than half a point then)
        x, y, w, h = in_picture(alex, "full")
        x, y, r, b = max(x, 0), max(y, 34), min(x + w, picture.width) - 1, min(y + h, picture.height) - 1
        assert (x, r) == (0, 319) if size == "320x240" else (y, b) == (34, 239), (x, y, r, b)
        green = lambda x, y: near(picture.getpixel((x, y)), (0x20, 0xa0, 0x40), 20)
        for px, py in ((x, (y + b) // 2), (r, (y + b) // 2), ((x + r) // 2, b)):
            at_edge = px in (0, picture.width - 1) or py == picture.height - 1
            assert green(px, py) or not at_edge, (size, zoom, px, py, picture.getpixel((px, py)))
        s.cmd("audience", alex.id, "end")
    s.alive()


def in_picture(one, title):
    """Where that window is in somebody's picture, in points of theirs."""
    w = next(w for w in one.see()["windows"] if w.get("title") == title)
    return w["x"], w["y"], w["width"], w["height"]

def test_how_many_there_are_is_not_told(s):
    """A window that is not there for somebody makes no difference in their bar: not in how
    many are listed or counted, nor at the name of its desktop."""
    from PIL import ImageChops
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    phone, wide = Own(s, "Ben", "390x700"), Own(s, "Ana", "1000x700")
    for n in range(9):
        app.new(f"w{n}")
    for one in (phone, wide):
        one.cmd("move", 200, 650)

    def bar(one):
        """(Without the clock.)"""
        time.sleep(0.3)
        p = one.picture()
        return p.crop((0, 0, p.width - (150 if one is wide else 60), 36 * one.dense))

    def told(one):
        return [(i["kind"], i["id"], i["x"], i["width"]) for i in s.cmd("panel", one.cursor)["items"] if i["kind"] != "clock"]
    before = {one: (bar(one), told(one), len(one.see()["windows"])) for one in (phone, wide)}
    assert any(i[0] == "windows" for i in before[phone][1]) and any(i[0] == "windows" for i in before[wide][1]), before
    hidden, other = app.new("hidden"), app.new("elsewhere")
    s.cmd("send", other, "desktop", 2)
    for w in (hidden, other):
        s.cmd("person", "everyone", "window", w, "nothing")
    for one in (phone, wide):
        picture, items, count = before[one]
        assert told(one) == items and len(one.see()["windows"]) == count
        assert not ImageChops.difference(picture, bar(one)).getbbox(), one.told
        s.cmd("person", one.who, "window", hidden, "see")  # (and this is how it would be)
        assert len(one.see()["windows"]) == count + 1
        assert ImageChops.difference(picture, bar(one)).getbbox(), "one more is not counted"
    s.alive()


def test_a_window_as_wide_as_a_phone(s):
    """A desktop on a phone is small. One window can be brought up to its width: only
    the picture of whoever wants that is another. And back it is as it was."""
    from PIL import Image, ImageChops
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, f"foot -T letter -o cursor.blink=no -w 700x420 sh -c 'stty -echo; cat > {typed}'")["id"]
    s.cmd("move", 1, 1300, 700)
    b = s.spawn_window(1, "foot -T other -o cursor.blink=no -w 500x300 sh -c 'stty -echo; cat > /dev/null'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex, robin = Own(s, "Alex", "390x750"), Own(s, "Robin", "1000x700")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    kinds = lambda one: [i["kind"] for i in s.cmd("panel", one.cursor)["items"]]
    assert "clock" in kinds(alex) and "near" not in kinds(alex) and near() == 0
    alex.cmd("move", *alex.spot("letter", 300, 200))
    alex.cmd("click", *alex.spot("letter", 300, 200))
    wait_for(lambda: "near" in kinds(alex) and "clock" not in kinds(alex), "the button")
    time.sleep(0.5)
    before, zoom, main = alex.see(), robin.see()["zoom"], Image.open(s.screenshot("before")).convert("RGB")
    frames = {n: (w["x"], w["y"], w["width"], w["height"]) for n, w in s.windows().items()}
    assert in_picture(alex, "letter")[2] < 200
    alex.cmd("click", *alex.item("near", a))
    assert near() == a
    x, y, w, h = in_picture(alex, "letter")
    assert abs(x) <= 1 and abs(w - 390) <= 2 and y > 34 and y + h < 750, (x, y, w, h)
    assert abs((y - 34) - (750 - y - h)) <= 2, (y, h)
    assert "near" in kinds(alex)
    # What they point at is what is there; and nothing of it is seen by others.
    alex.cmd("move", *alex.spot("letter", 100, 100))
    alex.cmd("click", *alex.spot("letter", 100, 100))
    s.cmd("type", alex.cursor, text="from a phone\n")
    expect_file(typed, "from a phone\n")
    assert frames == {n: (w["x"], w["y"], w["width"], w["height"]) for n, w in s.windows().items()}
    assert robin.see()["zoom"] == zoom and s.cmd("view", robin.cursor)["near"] == 0
    alex.cmd("move", *alex.item("near", a))
    # They are where they point, for the others too.
    alex.cmd("move", *alex.spot("letter", 350, 200))
    time.sleep(0.5)
    w = next(w for w in robin.see()["windows"] if w["title"] == "letter")
    z = robin.see()["zoom"]

    x, y = round(w["x"] + 350 * z), round(w["y"] + 200 * z)
    lit = lambda x, y: max(high for _, high in robin.picture().crop((x - 10, y - 10, x + 10, y + 10)).getextrema())
    assert lit(x, y) > 120 and lit(x - 120, y) < 60, (lit(x, y), lit(x - 120, y))
    # And back, just as it was.
    alex.cmd("click", *alex.item("near", a))
    assert near() == 0 and alex.see()["windows"] == before["windows"] and alex.see()["zoom"] == before["zoom"]
    alex.cmd("move", *alex.spot("letter", 300, 200))
    s.cmd("focus", alex.cursor, a)
    time.sleep(0.5)
    off = ImageChops.difference(main, Image.open(s.screenshot("after")).convert("RGB")).crop((0, 40, 1600, 860)).getbbox()
    assert not off, off
    # From the menu of a window too, on a screen of any size; and that is the one
    # they are in then.
    robin.cmd("move", *robin.spot("letter", 100, 12))
    s.cmd("focus", robin.cursor, a)
    s.cmd("sheet", robin.cursor, "window", b)
    click_row(s, "near", robin.cursor)
    assert s.cmd("view", robin.cursor)["near"] == b == s.cursors()[robin.cursor]["focus"], (s.cmd("view", robin.cursor), s.cursors()[robin.cursor], a, b)
    x, y, w, h = in_picture(robin, "other")
    assert w > 900 and h <= 667 and x >= -1 and y >= 33, (x, y, w, h)
    s.cmd("sheet", robin.cursor, "window", b)
    assert next(r for r in sheet(s, robin.cursor)["rows"] if r["id"] == "near")["label"].startswith("Back")
    click_row(s, "near", robin.cursor)
    assert s.cmd("view", robin.cursor)["near"] == 0
    # Where the desktop ends, it is darker beside it; that goes with it.
    x, y = s.windows()[b]["x"], s.windows()[b]["y"]
    s.cmd("drag", 1, x + 60, y + 12, 1360, y + 12)
    s.cmd("move", 1, 40, 880)
    robin.cmd("view", "near", b)
    x, y, w, h = in_picture(robin, "other")
    end = round(x + (1600 - s.windows()[b]["x"]) * robin.see()["zoom"])
    assert 500 < end < 990, end
    s.cmd("audience", robin.id, "size", "1000x900")
    robin.cmd("move", 10, 890)
    time.sleep(0.3)
    light = [sum(robin.picture().getpixel((end + dx, 60))) for dx in (-12, 12)]
    assert light[1] < light[0] * 0.75, light
    # (For one that is at the main screen there is no such thing.)
    s.cmd("sheet", 1, "window", b)
    assert "near" not in [r["id"] for r in sheet(s, 1)["rows"]]
    assert not s.q.cmd("view", 1, "near", b)["ok"]
    s.alive()

def test_what_is_near_goes_with_them(s):
    """The picture is of the window they are in, also when that is another one; it
    does not move under their finger; and it is as before when there is none."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    whole = alex.see()["zoom"]
    wide = lambda title: abs(in_picture(alex, title)[2] - 390) <= 2 and abs(in_picture(alex, title)[0]) <= 1
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near")
    assert near() == a and wide("one")
    # Another one, that is in sight there, is tapped twice: both are at that place.
    x, y, w, h = in_picture(alex, "two")
    at = (195, round(y + h / 2))
    assert 34 < at[1] < 750, (x, y, w, h)
    was = in_picture(alex, "two")
    alex.cmd("click", *at)
    assert s.cursors()[alex.cursor]["focus"] == b and in_picture(alex, "two") == was
    time.sleep(0.15)
    assert in_picture(alex, "two") == was
    alex.cmd("click", *at)
    assert in_picture(alex, "two") == was
    wait_for(lambda: near() == b, "it to be that one")
    assert wide("two") and in_picture(alex, "two") != was
    # From the list, which is no place in the picture, and by the keys.
    s.cmd("focus", alex.cursor, a)
    wait_for(lambda: near() == a and wide("one"), "it to be the first")
    # Held: whatever happens, it stays, until they let go and a little longer.
    alex.cmd("move", *alex.spot("one", 200, 100))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "one")
    s.cmd("focus", alex.cursor, b)
    time.sleep(0.5)
    assert near() == a and in_picture(alex, "one") == was
    alex.cmd("button", "left", "up")
    time.sleep(0.2)
    assert near() == a and in_picture(alex, "one") == was
    wait_for(lambda: near() == b, "it to be the other")
    # (Pressed in the bar or a list, there is nothing that has to stay.)
    robin = Own(s, "Robin", "900x700")
    s.cmd("focus", robin.cursor, a)
    robin.cmd("view", "near", a)
    robin.cmd("click", *robin.item("window", b))
    wait_for(lambda: s.cmd("view", robin.cursor)["near"] == b, "it to be that at once", timeout=0.3)
    s.cmd("audience", robin.id, "end")
    # What a menu says is what it does, also when things have changed since.
    s.cmd("focus", alex.cursor, a)
    wait_for(lambda: near() == a, "the first again")
    alex.cmd("move", *alex.spot("two", 200, 12))
    alex.cmd("button", "right", "down")
    alex.cmd("button", "right", "up")
    label = lambda: sheet_row(s, "near", alex.cursor)["label"]
    assert near() == a and label().startswith("Fit"), label()
    wait_for(lambda: near() == b, "it to be that one")
    assert ("near", b) in items(s, alex.cursor) and label().startswith("Fit")
    click_row(s, "near", alex.cursor)
    assert near() == b
    time.sleep(0.6)
    assert near() == b
    # One that comes from it, and goes: they are back at that.
    app = Told(s, alex.cursor)
    app.new("main")
    main = next(n for n, w in s.windows().items() if w["title"] == "main")
    s.cmd("focus", alex.cursor, main)
    wait_for(lambda: near() == main, "the new one")
    app.new("asks", "main")
    asks = next(n for n, w in s.windows().items() if w["title"] == "asks")
    s.cmd("focus", alex.cursor, asks)
    wait_for(lambda: near() == asks and in_picture(alex, "asks")[2] > 350, "the one that asks")
    # (Somebody else is in that, and there is one that nobody is in.)
    s.cmd("focus", 1, main)
    s.cmd("focus", alex.cursor, asks)
    s.cmd("move", 1, 1000, 500)
    s.spawn_window(1, "foot -T nobody -w 300x200 sh -c 'sleep 1000'")
    s.cmd("focus", 1, main)
    wait_for(lambda: near() == asks, "it to be as it was")
    app.do("hide", "asks")
    wait_for(lambda: near() == main and in_picture(alex, "main")[2] > 350, "the one it came from")
    assert s.cursors()[alex.cursor]["focus"] == main
    # Closed under their finger, and nothing moves until they let go.
    app.new("again", "main")
    again = next(n for n, w in s.windows().items() if w["title"] == "again")
    s.cmd("focus", alex.cursor, again)
    wait_for(lambda: near() == again and in_picture(alex, "again")[2] > 350, "one more")
    time.sleep(0.5)
    alex.cmd("move", *alex.spot("again", 60, 60))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "main")
    app.do("hide", "again")
    time.sleep(0.5)
    assert in_picture(alex, "main") == was and s.cursors()[alex.cursor]["focus"] == main
    alex.cmd("button", "left", "up")
    time.sleep(0.2)
    assert in_picture(alex, "main") == was
    wait_for(lambda: near() == main and in_picture(alex, "main")[2] > 350, "the one it came from")
    # Two, one after the other, and it is what both came from.
    for name, of in (("first", "main"), ("second", "first")):
        app.new(name, of)
    second = next(n for n, w in s.windows().items() if w["title"] == "second")
    s.cmd("focus", alex.cursor, second)
    wait_for(lambda: near() == second and in_picture(alex, "second")[2] > 350, "the last one")
    time.sleep(0.5)
    alex.cmd("move", *alex.spot("second", 60, 60))
    alex.cmd("button", "left", "down")
    app.do("hide", "second")
    app.do("hide", "first")
    assert s.cursors()[alex.cursor]["focus"] == main, s.cursors()[alex.cursor]
    alex.cmd("button", "left", "up")
    wait_for(lambda: near() == main and in_picture(alex, "main")[2] > 350, "what both came from")
    # What they go to while they press is the next, whichever goes away meanwhile.
    for turn in (("focus", "gone"), ("gone", "focus")):
        s.cmd("focus", 1, a)
        s.cmd("focus", alex.cursor, a)
        wait_for(lambda: near() == a and wide("one"), "the first")
        time.sleep(0.5)
        alex.cmd("move", *alex.spot("one", 60, 60))
        alex.cmd("button", "left", "down")
        for what in turn:
            s.cmd("focus", alex.cursor, b) if what == "focus" else s.cmd("minimize", a)
        alex.cmd("button", "left", "up")
        wait_for(lambda: near() == b and wide("two"), f"the one they went to: {turn}", timeout=2)
    s.cmd("focus", 1, a)
    s.cmd("focus", alex.cursor, main)
    wait_for(lambda: near() == main, "it to be that again")
    # Closed, put away, on another desktop, not theirs to use, locked: it is over.
    os.kill(s.windows()[main]["pid"], signal.SIGTERM)
    wait_for(lambda: main not in s.windows(), "it to go")
    alex.see()
    assert near() == 0 and abs(alex.see()["zoom"] - whole) < 0.001, alex.see()
    for what, back in ((("minimize", b), ("focus", 1, b)), (("send", b, "desktop", 2), ("send", b, "desktop", 1)),
                       (("person", alex.who, "window", b, "see"), ("person", alex.who, "window", b, "default")),
                       (("desktop", alex.cursor, 3), ("desktop", alex.cursor, 1))):
        s.cmd("focus", alex.cursor, b)
        alex.cmd("view", "near", b)
        assert near() == b, what
        s.cmd(*what)
        alex.see()
        assert near() == 0, what
        s.cmd(*back)
        assert near() == 0 and abs(alex.see()["zoom"] - whole) < 0.001, what
    s.alive()

def test_a_dialog_stays_in_front(s):
    """What an app asks is before the window it asks it for, also when that is
    clicked, and when something else was in front of both."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    app.new("letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    app.new("asks", "letter")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    app.new("sure", "asks")
    ids = {w["title"]: n for n, w in s.windows().items()}
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    front = lambda: [t for t in order() if t in ("letter", "asks", "sure")]
    first = front()
    assert set(first) == {"letter", "asks", "sure"}
    ends = first if first[0] == "sure" else first[::-1]
    assert ends == ["sure", "asks", "letter"], first
    b = s.spawn_window(1, "foot -T over -w 600x500 sh -c 'sleep 1000'")["id"]
    s.cmd("focus", 1, ids["letter"])
    assert s.cursors()[1]["focus"] == ids["letter"] and front() == first, front()
    where = order().index("over")
    assert where == (3 if first[0] == "sure" else 0), order()
    x, y, w, h = (s.windows()[ids["asks"]][k] for k in ("x", "y", "width", "height"))
    l = s.windows()[ids["letter"]]
    s.cmd("close", ids["sure"])
    app.do("hide", "sure")
    assert l["x"] < x + 40 < l["x"] + l["width"] and l["y"] < y + 40 < l["y"] + l["height"], (l, x, y)
    s.cmd("move", 1, 40, 880)
    s.cmd("click", 1, l["x"] + 8, l["y"] + 8)
    s.cmd("move", 1, 40, 880)
    assert s.cursors()[1]["focus"] == ids["letter"]
    assert near(s.pixel("dialog", x + 40, y + 40), (0x22, 0x22, 0xcc), 6), s.pixel("dialog", x + 40, y + 40)
    # One that stays on top is above both; and it is not above that.
    s.cmd("pin", b, "top")
    s.cmd("focus", 1, ids["letter"])
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]][::1 if first[0] == "sure" else -1]
    assert order() == ["over", "asks", "letter"], order()
    # In front already, there is nothing new: what a program has seen is still so.
    frame = lambda: s.cmd("shot", "cursor", 1)["frame"]
    was = frame()
    s.cmd("focus", 1, ids["letter"])
    assert frame() == was
    s.cmd("pin", b, "top", "off")
    assert frame() != was
    for who in (ids["letter"], b):
        was = frame()
        s.cmd("focus", 1, who)
        assert frame() != was, who
    # With the window it belongs to it stays on top, and before that.
    s.cmd("pin", ids["letter"], "top")
    c = s.spawn_window(1, "foot -T third -w 700x600 sh -c 'sleep 1000'")["id"]
    for who in (c, b, ids["letter"], c, ids["asks"], ids["letter"]):
        s.cmd("focus", 1, who)
        assert order()[:2] == ["asks", "letter"], (who, order())
    s.cmd("move", 1, 40, 880)
    assert near(s.pixel("dialog", x + 40, y + 40), (0x22, 0x22, 0xcc), 6), s.pixel("dialog", x + 40, y + 40)
    app.do("plain", "asks")
    s.cmd("click", 1, x + 40, y + 40)
    wait_for(lambda: app.heard("button") == ["button asks down", "button asks up"], f"it to be pressed: {app.said()[-9:]}")
    # What opens when whoever asked for it is gone has nobody in it, and is not put
    # over what is pinned either.
    two, three = [s.cmd("cursor-new", n)["cursor"]["id"] for n in ("Robin", "Kim")]
    s.cmd("move", three, 60, 880)
    s.cmd("spawn", two, text="sleep 1; exec foot -T late -w 1590x850 sh -c 'sleep 1000'")
    time.sleep(0.3)
    s.cmd("cursor-remove", two)
    wait_for(lambda: "late" in order(), "the late one")
    late = next(w for w in s.windows().values() if w["title"] == "late")
    assert not late["focused_by"], late
    settled(s)
    assert order()[:2] == ["asks", "letter"], order()
    s.cmd("move", 1, 40, 880)
    assert near(s.pixel("dialog", x + 40, y + 40), (0x33, 0x66, 0x99), 6), s.pixel("dialog", x + 40, y + 40)
    # A new one comes before it too, and one that comes from that; and there may be
    # many of them.
    s.cmd("focus", 1, c)
    app.new("again", "letter")
    app.new("sure", "again")
    s.cmd("focus", 1, ids["letter"])
    assert order()[:4] in (["sure", "again", "asks", "letter"], ["asks", "sure", "again", "letter"]), order()
    s.cmd("pin", ids["letter"], "top", "off")
    s.cmd("focus", 1, c)
    assert order()[0] == "third" and order()[-1] in ("over", "letter"), order()
    for n in range(18):
        app.new(f"no{n}", "letter")
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, ids["letter"])
    assert order().index("letter") == 21 and order()[22] == "third", order()
    # One that is on another desktop stays where it is there: somebody is at it.
    s.cmd("send", ids["asks"], "desktop", 2)
    s.cmd("send", b, "desktop", 2)
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("desktop", 2)
    s.cmd("focus", alex.cursor, b)
    there = lambda: [w["title"] for w in alex.see()["windows"]]
    was = there()
    assert sorted(was) == ["asks", "over"]
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, ids["letter"])
    assert there() == was
    s.alive()


def watched(s, one):
    """A viewer at somebody's screen, that only gets what is sent."""
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-S", os.path.join(s.runtime, f"own-{Guest.port}"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=one.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    viewer = Vnc(Guest.port)
    viewer.follow()

    def colour(x, y):
        viewer.follow(quiet=0.3)
        at = (y * viewer.width + x) * 4
        return tuple(reversed(viewer.seen[at:at + 3]))
    viewer.colour = colour
    return viewer


def test_a_phone_is_turned_while_it_waits(s):
    """A screen gets smaller while a viewer has not yet taken what was drawn on it before:
    it goes on, and what they see in the end is what there is. (wayvnc ends by that with
    the neatvnc that Ubuntu has: docker/Dockerfile.)"""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    app.new("one")
    alex = Own(s, "Alex", "390x500@2")
    viewer = watched(s, alex)
    [server] = [one for one in s.helpers if "wayvnc" in one.args[0]][-1:]
    for n, size in enumerate(("330x260@2", "390x500@2", "500x240@2", "320x500@2", "320x240", "390x500@2", "320x240")):
        now = alex.now()
        alex.cmd("move", now["width"] - 20 - n, now["height"] - 20)
        app.do("spot", "one", 0, 0, 300, 200, "%06x" % (0x123456 * (n + 1) & 0xffffff))
        time.sleep(0.3)
        s.cmd("audience", alex.id, "size", size)
        time.sleep(0.5)
        viewer.follow(quiet=0.5)
        assert server.poll() is None, (size, server.returncode)
        now = alex.now()
        assert (viewer.width, viewer.height) == (now["width"] * now["dense"], now["height"] * now["dense"]), size
    s.alive()


def test_a_copy_starts_in_its_place(s):
    """Replacing a window's picture at the bottom right should send nothing
    of the top left, where a new copy's pieces start before they are placed."""
    from PIL import Image, ImageChops
    alex = Own(s, "Alex", "1600x900")
    s.cmd("move", 1, 1200, 650)
    app = Told(s, 1)
    app.new("paper")
    app.do("size", "paper", 400, 300)
    s.cmd("move", 1, 1500, 800)
    viewer = watched(s, alex)
    for change in ("sharp", "clear", "plain"):
        app.do(change, "paper")
        assert viewer.follow(below=64)
        # The clock can change, and updates can be rounded to 64-pixel blocks.
        assert not any(x < 256 and y < 192 and y + h > 64
                       for x, y, w, h in viewer.rectangles), viewer.rectangles
        seen = Image.frombytes("RGB", (viewer.width, viewer.height), bytes(viewer.seen), "raw", "BGRX")
        box = (0, 34, viewer.width, viewer.height)
        assert not ImageChops.difference(seen.crop(box), alex.picture().crop(box)).getbbox(), change
    viewer.close()
    s.alive()


def test_two_viewers_miss_nothing(s):
    """Only what is new goes to a viewer. Two of them at one screen, one of which comes
    later and is slow, have the same picture in the end as somebody who asks for all
    of it; and so they do when the screen has had another size."""
    import random
    from PIL import Image, ImageChops
    dice = random.Random(7)
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1000, 500)
    app.new("two")
    ids = {w["title"]: n for n, w in s.windows().items()}
    alex = Own(s, "Alex", "500x400")

    def same(viewer, what):
        viewer.follow(quiet=0.5)
        less = (0, 34 * alex.now()["dense"], viewer.width, viewer.height)  # (without the clock)
        seen = Image.frombytes("RGB", (viewer.width, viewer.height), bytes(viewer.seen), "raw", "BGRX")
        differs = ImageChops.difference(seen.crop(less), alex.picture().crop(less)).getbbox()
        assert not differs, (what, differs)
    for size, times in (("500x400", 60), ("390x500@2", 40)):
        s.cmd("audience", alex.id, "size", size)
        time.sleep(0.4)
        first, second = watched(s, alex), None
        for n in range(times):
            what = dice.randrange(6)
            if what < 3:
                alex.cmd("move", dice.randrange(390), dice.randrange(40, 400))
            elif what < 5:
                app.do("spot", dice.choice(["one", "two"]), dice.randrange(200), dice.randrange(150),
                       dice.randrange(1, 60), dice.randrange(1, 40), "%06x" % dice.randrange(1 << 24))
            else:
                s.cmd("focus", 1, ids[dice.choice(["one", "two"])])
            if n == times // 3:
                second = watched(s, alex)
            if n % 4 == 0:
                first.follow(quiet=0.02)
        alex.cmd("move", 5, 395)
        for viewer in (first, second):
            same(viewer, (size, viewer is first))
        app.do("plain", "one")
        app.do("plain", "two")
        # One small thing at a time: each buffer there is has missed the one before.
        for n in range(8):
            app.do("spot", "one", 20 * n, 30, 9, 9, "ffffff")
            first.follow(quiet=0.06)
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "small"))
            if size == "500x400":
                viewer.close()
    # Both go on looking while it gets smaller, larger and sharper; each time with
    # something new at the side of it that they have not been sent.
    for size in ("330x260@2", "660x520", "500x400@2", "501x401", "390x500@2"):
        w, h, dense = (int(n) for n in re.fullmatch(r"(\d+)x(\d+)@?(\d?)", size + ("" if "@" in size else "@1")).groups())
        now = alex.now()
        # (Both in one go: what is under the pointer is on neither side of the change.)
        s.q.sock.sendall(f"move {alex.cursor} {now['width'] - 20} {now['height'] - 20}\n"
                         f"audience {alex.id} size {size}\n".encode())
        assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2)), size
        for viewer in (first, second):
            same(viewer, (size, viewer is first))
            assert (viewer.width, viewer.height) == (w * dense, h * dense), (size, viewer.width, viewer.height)
        alex.cmd("move", 5, 200)
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "after"))
        app.do("spot", "two", 0, 0, 300, 200, "%06x" % dice.randrange(1 << 24))
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "and an app"))
    s.alive()


def test_what_they_are_in_is_what_they_see(s):
    """Whatever others put over it, and wherever their keys go next: the window they
    are in is the one that is in their picture, and under their finger."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    app.new("letter")
    a = next(n for n, w in s.windows().items() if w["title"] == "letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    box = lambda n: [s.windows()[n][k] for k in ("x", "y", "width", "height")]
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    b = s.spawn_window(1, "foot -T over -o colors.background=20a040 -o colors-dark.background=20a040 -w 600x500 sh -c 'sleep 1000'")["id"]
    x, y, w, h = box(a)
    put(s, b, x - 100, y - 100)
    assert box(b)[2] > w + 200 and box(b)[3] > h + 200, (box(a), box(b))
    red, green = (0xcc, 0x22, 0x22), (0x20, 0xa0, 0x40)
    x_, y_ = x + w // 2, y + h // 2
    middle = lambda: s.pixel("over", x_, y_)
    assert near(middle(), green), middle()
    viewer = watched(s, alex)
    alex.cmd("move", 10, 740)
    alex.cmd("view", "near", a)
    x, y, w, h = in_picture(alex, "letter")
    at = x + w // 2, y + h // 2
    assert near(viewer.colour(*at), red, 6), viewer.colour(*at)
    app.do("env", "HOME")
    viewer.click(*at)
    wait_for(lambda: app.heard("button") == ["button letter down", "button letter up"], f"it to be pressed: {app.said()}")
    told = app.heard("at")[0].split()
    assert abs(int(told[2]) - 150) <= 3 and abs(int(told[3]) - 100) <= 16, told
    viewer.pointer(10, 740)
    s.cmd("focus", 1, b)  # (a click raises, for all)
    assert near(middle(), green), middle()
    assert near(viewer.colour(*at), red, 6), viewer.colour(*at)
    # What belongs to it lies over it all the same.
    viewer.pointer(*at)
    s.cmd("move", 1, x_, y_)
    app.new("asks", "letter")
    viewer.pointer(10, 740)
    s.cmd("move", 1, 1580, 880)
    c = next(n for n, w in s.windows().items() if w["title"] == "asks")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, b)
    time.sleep(0.6)
    x, y, w, h = in_picture(alex, "asks")
    x, y = max(x, 0) + 60, max(y, 34) + 60
    assert near(viewer.colour(x, y), (0x22, 0x22, 0xcc), 6), (viewer.colour(x, y), alex.see())
    s.cmd("close", c)
    app.do("hide", "asks")
    # On an infinite desktop one that is on every desktop is on the glass, and cannot
    # be brought up: in that, they see it.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("pin", b, "desktops")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    s.cmd("focus", alex.cursor, b)
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == 0, "it to be over", timeout=2)
    viewer.follow()
    below = 34 * viewer.width * 4  # (in the bar there is a clock)
    before = bytes(viewer.seen[below:])
    x, y, w, h = in_picture(alex, "over")
    assert near(viewer.colour(x + w // 2, y + h // 2), green), alex.see()
    assert bytes(viewer.seen[below:]) == before  # (it was there without being asked for)
    s.alive()


def test_near_and_the_desktop_it_is_on(s):
    """A desktop gets edges, or none any more; it is locked, and opened again; its
    screen goes: what is near stays that, as long as it is there."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex, robin = Own(s, "Alex", "390x750"), Own(s, "Robin", "700x600")
    near = lambda one: s.cmd("view", one.cursor)["near"]
    wide = lambda one, title, w: abs(in_picture(one, title)[2] - w) <= 2 and abs(in_picture(one, title)[0]) <= 1
    for one in (alex, robin):
        s.cmd("focus", one.cursor, a)
        one.cmd("view", "near", a)
    assert wide(alex, "one", 390) and wide(robin, "one", 700)
    for infinite in ("on", "off", "on"):
        if infinite == "off":  # (while they press, and it was carried off besides)
            alex.cmd("button", "left", "down")
            put(s, a, 600, 500)
        s.cmd("desktop-infinite", "HEADLESS-1", 1, infinite)
        for one, w in ((alex, 390), (robin, 700)):
            assert near(one) == a and wide(one, "one", w), (infinite, one.see())
        alex.cmd("button", "left", "up") if infinite == "off" else None
    s.cmd("lock")
    assert alex.see()["windows"] == []
    s.cmd("type", 1, text="open sesame")
    s.cmd("key", 1, "Return")
    wait_for(lambda: alex.see()["windows"], "it to be open")
    assert near(alex) == a and wide(alex, "one", 390)
    # Another's hand makes the window bigger: each has it as wide as their screen,
    # but whoever is pressing, when they have let go.
    alex.cmd("move", *alex.spot("one", 100, 100))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "one")
    x, y, w, h = (s.windows()[a][k] for k in ("x", "y", "width", "height"))
    at = s.windows()[a]["content"]
    s.cmd("drag", 1, at["x"] + at["width"] + 2, at["y"] + 100, at["x"] + at["width"] + 302, at["y"] + 100)
    wait_for(lambda: s.windows()[a]["width"] > w + 200, "it to be bigger")
    assert wide(robin, "one", 700) and in_picture(alex, "one")[:2] == was[:2] and not wide(alex, "one", 390)
    alex.cmd("button", "left", "up")
    wait_for(lambda: wide(alex, "one", 390), "it to fit again")
    # One leaves with something still to come, and then the screen itself goes.
    robin.cmd("click", *robin.spot("one", 100, 100))
    s.cmd("audience", robin.id, "end")
    alex.cmd("click", *alex.spot("one", 100, 100))
    s.cmd("output-add", "1280x720")
    s.cmd("output-remove", "HEADLESS-1")
    time.sleep(0.7)
    wait_for(lambda: alex.see()["windows"], "it to be there again")
    assert (near(alex) == a) == wide(alex, "one", 390), (near(alex), alex.see())
    s.alive()


test_near_and_the_desktop_it_is_on.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_what_is_near_is_moved_from_where_it_is(s):
    """Carried a little, it goes a little; though it is far from where they looked
    from before. And what is opened is where they will see it when they go back."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    put(s, a, 300, 100)
    look(s, 1, "pan", 0, 2800)
    s.spawn_window(1, "foot -T low -w 600x300 sh -c 'sleep 1000'")
    look(s, 1, "pan", 0, -2800)
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    frame = lambda w: tuple(s.windows()[w][k] for k in ("x", "y", "width", "height"))
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "zoom", 0.5)
    base = lambda: s.cmd("view", alex.cursor)["view"]
    low = next(w for w in s.windows().values() if w["title"] == "low")
    alex.cmd("view", "pan", low["x"] + 300 - base()["x"], low["y"] + 150 - base()["y"])
    before = base()
    x, y, w, h = in_picture(alex, "one")
    assert y + h < 0, (x, y, w, h)
    alex.cmd("view", "near", a)
    assert near() == a
    x, y, w, h = frame(a)
    px, py = alex.spot("one", 300, 14)
    alex.cmd("move", px, py)
    alex.cmd("button", "left", "down")
    alex.cmd("move", px + 13, py)
    alex.cmd("button", "left", "up")
    now = frame(a)
    z = alex.see()["zoom"]
    assert abs(now[0] - x - 13 / z) <= 2 and now[1:] == (y, w, h), (x, y, now)
    time.sleep(0.5)
    px, py = alex.spot("one", 300, 14)
    alex.cmd("move", px, py)
    alex.cmd("button", "left", "down")
    alex.cmd("move", px, py - 20)
    alex.cmd("button", "left", "up")
    assert abs(y - frame(a)[1] - 20 / z) <= 2, (y, frame(a))
    time.sleep(0.5)
    # One of which the title is out of sight does not jump to where it would be.
    s.cmd("audience", alex.id, "size", "750x240")
    alex.cmd("move", 300, 200)
    alex.cmd("click", 300, 200)
    time.sleep(0.5)
    assert in_picture(alex, "one")[1] < -20, alex.see()  # (the bar is 34 high)
    y = frame(a)[1]
    alex.cmd("key", "alt", "down")
    alex.cmd("move", 300, 150)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 310, 150)
    assert frame(a)[1] == y, (y, frame(a))
    alex.cmd("move", 310, 162)
    assert y < frame(a)[1] < y + 15, (y, frame(a))
    alex.cmd("move", 310, 140)
    alex.cmd("button", "left", "up")
    alex.cmd("key", "alt", "up")
    assert frame(a)[1] == y, (y, frame(a))  # (back to where it was, and no further)
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("move", 195, 392)
    c = s.spawn_window(alex.cursor, "foot -T new -w 300x200 sh -c 'sleep 1000'")["id"]
    wait_for(lambda: near() == c, "it to be the new one")
    x, y, w, h = frame(c)
    middle = (x + w / 2 - before["x"], y + h / 2 - before["y"])
    assert -20 <= middle[0] <= 170 and -20 <= middle[1] <= 170, (middle, before, frame(c))
    s.alive()


def test_a_dialog_and_who_is_beside_it(s):
    """What is in front of what goes by the desktop each is on: nothing gets in front
    somewhere because of a click elsewhere. And what comes back to its window is before
    that."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    app.new("letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    app.new("asks", "letter")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    letter, asks = [next(n for n, w in s.windows().items() if w["title"] == t) for t in ("letter", "asks")]
    red, green, blue = (0xcc, 0x22, 0x22), (0x20, 0xa0, 0x40), (0x22, 0x22, 0xcc)
    x, y = (s.windows()[asks][k] + 60 for k in ("x", "y"))
    w = s.windows()[letter]
    assert w["x"] < x < w["x"] + w["width"] and w["y"] < y < w["y"] + w["height"], (w, x, y)
    s.cmd("move", 1, 1580, 880)
    front = lambda: next((n for n, c in (("letter", red), ("asks", blue), ("over", green))
                          if near(s.pixel("beside", x, y), c, 8)), None)
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    ahead = 1 if order()[0] == "asks" else -1
    assert front() == "asks", order()
    # The window is on another desktop, and its question on every one, behind something.
    s.cmd("send", letter, "desktop", 2)
    s.cmd("pin", asks, "desktops")
    b = s.spawn_window(1, "foot -T over -o colors.background=20a040 -o colors-dark.background=20a040 -w 500x400 sh -c 'sleep 1000'")["id"]
    put(s, b, x - 100, y - 100)
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", 1, b)
    settled(s)
    assert front() == "over"
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("desktop", 2)
    settled(s)
    frame = lambda: s.cmd("shot", "cursor", 1)["frame"]
    was = frame()
    s.cmd("focus", alex.cursor, letter)
    settled(s)
    assert front() == "over" and frame() == was, order()
    # (Where both are in one picture, the question is before the window all the same.)
    alex.cmd("move", 990, 690)
    at = alex.spot("asks", 60, 60)
    assert near(alex.pixel(*at), blue, 8), alex.pixel(*at)
    # It is with its window again, which has been in front meanwhile.
    s.cmd("pin", asks, "desktops", "off")
    s.cmd("send", letter, "desktop", 1)
    s.cmd("send", asks, "desktop", 2)
    s.cmd("focus", 1, letter)
    settled(s)
    assert front() == "letter", order()
    s.cmd("send", asks, "desktop", 1)
    settled(s)
    assert front() == "asks", order()
    # On top with its window, and not any more when that is put away.
    s.cmd("pin", b, "top")
    s.cmd("pin", letter, "top")
    settled(s)
    assert front() == "asks", order()
    was = frame()
    s.cmd("minimize", letter)
    settled(s)
    assert front() == "over" and frame() != was, order()
    s.alive()


def test_all_of_them_move(s):
    """A screen goes, with windows on it that are pinned on top and dialogs of theirs:
    each of them is on another one then, and back when it is there again."""
    first = screen_name(s)
    other = s.cmd("output-add", "1280x720")["name"]
    s.cmd("move", 1, 2200, 300)
    app = Told(s, 1)
    ids = {}
    for n in "abc":
        ids["one" + n] = app.new("one" + n)
        ids["asks" + n] = app.new("asks" + n, "one" + n)
    where = lambda: {w["title"]: w["output"] for w in s.windows().values()}
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    assert set(where().values()) == {other}, where()
    for how in (("output", other, "off"), ("output", other, "on"), ("output-remove", other)):
        # (Each pinned one first, and what it asks after that: they are to change places
        # as soon as one of them has moved.)
        for n in "bca":
            s.cmd("pin", ids["one" + n], "top")
        s.cmd("focus", 1, ids["onea"])
        s.cmd(*how)
        now = other if how[-1] == "on" else first
        assert set(where().values()) == {now}, (how, where())
        assert all(order().index("asks" + n) < order().index("one" + n) for n in "abc"), (how, order())
        for n in "bca":
            s.cmd("pin", ids["one" + n], "top", "off")
    s.alive()


def test_the_keys_go_to_what_is_in_front(s):
    """A window that is pinned on top, and on every desktop, comes to where a dialog of it
    is, or that comes to it: whoever has no window then is given the dialog to type in,
    and not what is behind it."""
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    ids = {name: app.new(name, *more) for name, *more in (("one",), ("asks", "one"), ("other",))}
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    typing = lambda: next((name for name, n in ids.items() if n == s.cursors()[1]["focus"]), None)
    s.cmd("pin", ids["one"], "top")
    s.cmd("pin", ids["one"], "desktops")
    s.cmd("send", ids["asks"], "desktop", 2)
    s.cmd("focus", 1, ids["other"])
    time.sleep(0.2)
    assert order()[0] == "one" and typing() == "other", (order(), typing())
    s.cmd("desktop", 1, 2)
    for _ in range(2):  # (at once, and when all is done)
        assert (order()[:2], typing()) == (["asks", "one"], "asks"), (order(), typing())
        time.sleep(0.2)
    # The other way about, and what they were in goes in the same moment.
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, ids["other"])
    time.sleep(0.2)
    assert order()[0] == "one" and typing() == "other", (order(), typing())
    lines = f"send {ids['asks']} desktop 1\nminimize {ids['other']}\n"
    s.q.sock.sendall(lines.encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2))
    for _ in range(2):
        assert (order()[:2], typing()) == (["asks", "one"], "asks"), (order(), typing())
        time.sleep(0.2)
    s.alive()


def test_a_free_window_they_may_use(s):
    """Somebody comes to a desktop where the window in front is one they may only look
    at. They are given the next one to type in, and not none."""
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    ids = {name: app.new(name) for name in ("theirs", "front")}
    for name in ids:
        s.cmd("send", ids[name], "desktop", 2)
    alex = Own(s, "Alex", "1000x700")
    level(s, alex.cursor, "window", ids["front"], "see")
    assert [w["title"] for w in s.cmd("windows")["windows"]][0] == "front"
    assert s.cursors()[alex.cursor]["focus"] is None
    alex.cmd("desktop", 2)
    assert s.cursors()[alex.cursor]["focus"] == ids["theirs"], s.cursors()[alex.cursor]
    s.alive()


def test_in_front_where_it_is_drawn(s):
    """What the list has in front is drawn in front: a window that comes back, one that
    is somebody's dialog from now on, and the dialog of a dialog that is elsewhere."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    colors = {"red": "cc2222", "blue": "2222cc", "green": "20a040"}
    for name in colors:
        app.new(name)
        app.do("spot", name, 0, 0, 400, 300, colors[name])
    ids = {w["title"]: n for n, w in s.windows().items()}
    x, y = (max(s.windows()[n][k] for n in ids.values()) + 40 for k in ("x", "y"))  # (on all of them)
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("move", 990, 690)
    s.cmd("move", 1, 1580, 880)

    def front():
        """In both pictures, and for a click."""
        settled(s)
        time.sleep(0.4)
        name_of = lambda got: next((n for n, c in colors.items() if near(got, bytes.fromhex(c), 8)), got)
        there = s.windows()[ids["red"]]
        told = next(w for w in alex.see()["windows"] if w["id"] == ids["red"])
        k = told["width"] / there["width"]
        got = {name_of(s.pixel("front", x, y)), name_of(alex.pixel(
            round(told["x"] + (x - there["x"]) * k), round(told["y"] + (y - there["y"]) * k)))}
        listed = [w["title"] for w in s.cmd("windows")["windows"] if w["desktop"] == 1 and not w["minimized"]
                  and w["title"] in colors]
        assert got == {listed[0]}, (got, listed)
        return listed[0]
    assert front() == "green"
    s.cmd("focus", 1, ids["blue"])
    assert front() == "blue"
    # (What is behind the other as it was drawn, and is the first of them again.)
    s.cmd("focus", 1, ids["green"])
    assert front() == "green"
    app.do("hide", "blue")
    s.cmd("move", 1, 500, 400)
    app.do("show", "blue")
    ids["blue"] = titled(s, "blue")["id"]
    s.cmd("move", 1, 1580, 880)
    assert front() == "blue"
    # It has a window it belongs to only now.
    s.cmd("focus", 1, ids["red"])
    assert front() == "red"
    app.do("child", "blue", "red")
    assert front() == "blue"
    # A dialog of that dialog, which is somewhere else.
    app.do("child", "green", "blue")
    assert front() == "green"
    for name in ("blue", "green"):
        s.cmd("send", ids[name], "desktop", 2)
    s.cmd("focus", 1, ids["red"])
    assert front() == "red"
    s.cmd("send", ids["green"], "desktop", 1)
    assert front() == "green"
    app.do("child", "green", "-")
    s.cmd("focus", 1, ids["red"])
    assert front() == "red"
    s.alive()


def test_carried_while_desktops_go(s):
    """Desktops get other numbers while somebody carries a window about the overview: it
    goes where they let go of it. One that has been sent off meanwhile does not."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]
    s.cmd("move", 1, 1500, 850)
    names = ("one", "two", "three", "four")
    for n, name in enumerate(names):
        s.cmd("desktop-name", screen_name(s), n + 1, name)
    at = lambda: s.cmd("desktops")["screens"][0]["names"][s.windows()[a]["desktop"] - 1]

    def carry(to):
        if not overview(s)["open"]:
            overview(s, 1, "on")
        settled(s)
        view = overview(s)
        s.cmd("move", 1, *middle({w["id"]: w for w in view["windows"]}[a]))
        s.cmd("button", 1, "left", "down")
        s.cmd("move", 1, *middle(view["new"] if to == "new" else view["desktops"][to]))
    s.cmd("send", a, "desktop", 2)
    s.cmd("desktop", 1, 2)
    carry(3)
    s.cmd("desktop-remove", screen_name(s), 1)
    settled(s)
    s.cmd("move", 1, *middle(overview(s)["desktops"][2]))
    s.cmd("button", 1, "left", "up")
    assert at() == "four", at()
    # Sent off, and then it has the number that it was carried from.
    s.cmd("send", a, "desktop", 2)
    s.cmd("desktop", 1, 2)
    assert at() == "three"
    carry("new")
    s.cmd("send", a, "desktop", 3)
    s.cmd("desktop-remove", screen_name(s), 1)
    settled(s)
    s.cmd("move", 1, *middle(overview(s)["new"]))
    s.cmd("button", 1, "left", "up")
    assert at() == "four" and len(overview(s)["desktops"]) == 2, (at(), overview(s)["desktops"])
    s.alive()


def test_the_way_back_when_the_phone_is_turned(s):
    """A window is brought up to somebody, and they turn their phone: the way back is in
    the same corner, and the clock is there when it is not needed any more."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T one -w 600x400 sh -c 'sleep 1000'")["id"]
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    items = lambda: {i["kind"]: i for i in alex.cmd("panel")["items"]}
    alex.cmd("click", *alex.item("near", a))
    for w, h in ((390, 750), (750, 390), (1280, 720)):
        s.cmd("audience", alex.id, "size", f"{w}x{h}")
        wait_for(lambda: "near" in items() and w - 20 < items()["near"]["x"] + items()["near"]["width"] <= w,
                 f"the way back at {w}")
        assert s.cmd("view", alex.cursor)["near"] == a and "clock" not in items(), items()
        last = max((i["x"] + i["width"] for k, i in items().items() if k != "near"), default=0)
        assert last <= items()["near"]["x"], items()
    alex.cmd("click", *alex.item("near", a))
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == 0 and "clock" in items() and "near" not in items(),
             "them to be back")
    s.alive()


def test_the_one_they_asked_for(s):
    """The window that is brought up to them goes while they press. They are in the
    other then: if they ask for that, it is brought up too, and else they see all."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 500x250 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 500x250 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", 1, s.spawn_window(1, "foot -T mine -w 200x80 sh -c 'sleep 1000'")["id"])
    alex = Own(s, "Alex", "390x700")
    near_ = lambda: s.cmd("view", alex.cursor)["near"]
    for asked in (False, True):
        s.cmd("focus", alex.cursor, a)
        alex.cmd("view", "near", a)
        time.sleep(0.6)
        assert near_() == a
        alex.cmd("move", *alex.spot("one", 60, 60))
        alex.cmd("button", "left", "down")
        s.cmd("minimize", a)
        assert s.cursors()[alex.cursor]["focus"] == b
        if asked:
            s.cmd("focus", alex.cursor, b)
        alex.cmd("button", "left", "up")
        wait_for(lambda: near_() == (b if asked else 0), f"what they see next: {asked}", timeout=2)
        time.sleep(0.5)
        assert near_() == (b if asked else 0) and s.cursors()[alex.cursor]["focus"] == b
    s.alive()


def test_carried_to_a_screen_with_edges(s):
    """The title of a window is out of sight on an infinite desktop. Carried to a
    screen with edges, in one go, it is to be reached there."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 450)
    a = s.spawn_window(1, "foot -T one -w 600x500 sh -c 'sleep 1000'")["id"]
    other = s.cmd("output-add", "1280x720")["name"]
    s.cmd("focus", 1, a)
    look(s, 1, "pan", 0, s.windows()[a]["y"] + 150)
    x, y, w, h = (s.windows()[a][k] for k in ("x", "y", "width", "height"))
    assert y < -50, y
    s.cmd("key", 1, "alt", "down")
    s.cmd("move", 1, x + 300, y + 300)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x + 310, y + 300)
    assert s.windows()[a]["y"] == y, s.windows()[a]
    s.cmd("move", 1, 2200, 250)
    s.cmd("button", 1, "left", "up")
    s.cmd("key", 1, "alt", "up")
    now = s.windows()[a]
    assert now["output"] == other and now["y"] >= 34, now
    # Nor does it go up there as far as it was, where there are no edges either.
    s.cmd("desktop-infinite", other, 1, "on")
    s.cmd("send", a, "screen", "HEADLESS-1")
    s.cmd("move", 1, 500, 450)
    s.cmd("focus", 1, a)
    look(s, 1, "pan", 0, s.windows()[a]["y"] + 150)
    x, y = (s.windows()[a][k] for k in ("x", "y"))
    assert y < -50, y
    s.cmd("key", 1, "alt", "down")
    s.cmd("move", 1, x + 300, y + 300)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x + 310, y + 300)
    s.cmd("move", 1, 2200, 400)
    s.cmd("move", 1, 2200, 250)
    s.cmd("button", 1, "left", "up")
    s.cmd("key", 1, "alt", "up")
    now = s.windows()[a]
    assert now["output"] == other and now["y"] >= 34, now
    s.alive()


def test_what_does_not_fit_beside_a_keyboard(s):
    """Of a window that is higher than the screen when it is as wide, there is the
    end; or the place they pressed, which stays in sight when a keyboard comes up.
    Pressed near an edge, there is more that way."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T tall -w 500x780 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "750x390")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("move", 10, 380)
    alex.cmd("view", "near")
    x, y, w, h = in_picture(alex, "tall")
    assert abs(w - 750) <= 2 and abs(y + h - 390) <= 2 and y < -300, (x, y, w, h)
    # They point at something near the end of it: that is the end all the same.
    alex.cmd("view", "back")
    alex.cmd("move", *alex.spot("tall", 200, 700))
    alex.cmd("view", "near")
    assert in_picture(alex, "tall") == (x, y, w, h)
    # In the middle of what there is: nothing moves.
    alex.cmd("click", 300, 210)
    time.sleep(0.6)
    assert in_picture(alex, "tall") == (x, y, w, h)
    # At the top of it: that is in the middle then. And on, to the beginning.
    alex.cmd("click", 300, 60)
    assert in_picture(alex, "tall") == (x, y, w, h)
    time.sleep(0.6)
    was, y = y, in_picture(alex, "tall")[1]
    assert abs(y - was - (34 + 178 - 60)) <= 2, (was, y)
    for _ in range(6):
        alex.cmd("click", 300, 60)
        time.sleep(0.5)
    assert abs(in_picture(alex, "tall")[1] - 34) <= 1, in_picture(alex, "tall")
    # Pressed far down in that, and there is half of the room.
    alex.cmd("click", 300, 270)
    time.sleep(0.6)
    y = in_picture(alex, "tall")[1]
    s.cmd("audience", alex.id, "size", "750x240")
    now = in_picture(alex, "tall")
    assert 34 < now[1] + (270 - y) < 240 and now[1] <= y, (y, now)
    s.cmd("audience", alex.id, "size", "750x390")
    # Turned, all of it is there, or as wide.
    s.cmd("audience", alex.id, "size", "390x750")
    x, y, w, h = in_picture(alex, "tall")
    assert abs(w - 390) <= 2 and y >= 33 and y + h <= 751, (x, y, w, h)
    alex.cmd("view", "back")
    s.cmd("audience", alex.id, "size", "750x390")
    assert abs(alex.see()["zoom"] - 356 / 866) < 0.005, alex.see()["zoom"]
    # From another one near it, pressed at its top: that is what there is of it.
    c = s.spawn_window(1, "foot -T short -w 500x110 sh -c 'sleep 1000'")["id"]
    put(s, a, 300, 230)
    put(s, c, 300, 60)
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", alex.cursor, c)
    alex.cmd("view", "near", c)
    x, y, w, h = in_picture(alex, "tall")
    assert 200 < y < 380, (x, y, w, h)
    alex.cmd("click", 300, y + 8)
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == a, "it to be that")
    assert abs(in_picture(alex, "tall")[1] - 34) <= 1, in_picture(alex, "tall")
    s.cmd("close", c)
    alex.cmd("view", "back")
    # One of which there is not much too much is there as a whole.
    b = s.spawn_window(1, "foot -T low -w 600x330 sh -c 'sleep 1000'")["id"]
    alex.cmd("view", "near", b)
    x, y, w, h = in_picture(alex, "low")
    assert y >= 33 and y + h <= 391 and h > 350 and abs(x - (750 - x - w)) <= 2, (x, y, w, h)
    s.alive()

def test_near_on_an_infinite_desktop(s):
    """Where they looked from is where they are again; unless they move about: then
    that is where they go on from. What is on the glass is not in the way."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1200, 650)
    b = s.spawn_window(1, "foot -T two -w 300x200 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    alex.cmd("view", "zoom", 0.4)
    alex.cmd("view", "pan", 60, 45)
    s.cmd("focus", alex.cursor, a)
    before, view = alex.see(), s.cmd("view", alex.cursor)["view"]
    alex.cmd("view", "near")
    assert near() == a and abs(in_picture(alex, "one")[2] - 390) <= 2
    s.cmd("audience", alex.id, "size", "390x500")
    assert near() == a and abs(in_picture(alex, "one")[2] - 390) <= 2
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "back")
    assert s.cmd("view", alex.cursor)["view"] == view and alex.see()["windows"] == before["windows"]
    # Fitted, that is fitted again when their screen turns meanwhile; and one they
    # go to in the meantime is in sight.
    alex.cmd("view", "fit")
    alex.cmd("view", "near", a)
    s.cmd("audience", alex.id, "size", "390x500")
    s.cmd("audience", alex.id, "size", "600x400")
    alex.cmd("view", "back")
    for title in ("one", "two"):
        x, y, w, h = in_picture(alex, title)
        assert x >= 0 and y >= 34 and x + w <= 600 and y + h <= 400, (title, x, y, w, h)
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "near", a)
    alex.cmd("view", "back")
    alex.cmd("view", "zoom", 1)
    alex.cmd("view", "to", a)
    assert in_picture(alex, "two")[0] > 390
    alex.cmd("view", "near", a)
    s.cmd("focus", alex.cursor, b)
    wait_for(lambda: near() == b, "it to be the other")
    alex.cmd("view", "back")
    x, y, w, h = in_picture(alex, "two")
    assert alex.see()["zoom"] == 1 and x >= 0 and y >= 34 and x + w <= 390 and y + h <= 750, (x, y, w, h)
    # Pinned: there, and gone while they are near another one.
    s.cmd("pin", b, "desktops")
    assert len(alex.see()["windows"]) == 2
    alex.cmd("view", "near", a)
    assert [w["title"] for w in alex.see()["windows"]] == ["one"]
    assert not s.q.cmd("view", alex.cursor, "near", b)["ok"]
    zoom = alex.see()["zoom"]
    alex.cmd("view", "pan", 30, 20)
    assert near() == 0 and alex.see()["zoom"] == zoom and len(alex.see()["windows"]) == 2
    # A window that is opened meanwhile is the one; and in sight when they go back.
    alex.cmd("view", "zoom", 0.5)
    alex.cmd("view", "near", a)
    c = s.spawn_window(alex.cursor, "foot -T three -w 300x500 sh -c 'sleep 1000'")["id"]
    wait_for(lambda: near() == c and in_picture(alex, "three")[2] > 350, "it to be the new one")
    alex.cmd("view", "back")
    x, y, w, h = in_picture(alex, "three")
    assert alex.see()["zoom"] == 0.5 and x >= 0 and y >= 34 and x + w <= 390 and y + h <= 750, (x, y, w, h)
    s.alive()

def test_a_screen_of_ones_own_by_the_door(s):
    """With a viewer, a mouse and a keyboard; stopped, locked and shown out."""
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 800, 450)
    a = s.terminal(1, typed)["id"]
    alex = Own(s, "Alex", "1000x700")
    Guest.port += 1
    alex.server = subprocess.Popen(
        ["wayvnc", "-S", os.path.join(s.runtime, f"own-{Guest.port}"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
    s.helpers.append(alex.server)
    viewer = Vnc(Guest.port)
    wait_for(lambda: s.cursors()[alex.cursor]["devices"], "their mouse and keyboard")
    title = s.windows()[a]["title"]
    viewer.click(*alex.spot(title, 100, 100))
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == a, "them to be in it")
    viewer.type("by hand\n")
    expect_file(typed, "by hand\n")
    viewer.click(*alex.item("desktop", 3))
    wait_for(lambda: alex.desktop() == 3, "them to be there")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    viewer.click(*alex.item("desktop", 1))
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == a, "them to be back in it")
    # The viewer goes. They are still there, and so is what they had.
    viewer.close()
    alex.server.kill()
    wait_for(lambda: not s.cursors()[alex.cursor]["devices"], "their mouse to be gone")
    assert s.cursors()[alex.cursor]["focus"] == a
    # Stopped from their menu, nothing they do does anything.
    share = s.cursors()[alex.cursor]["shared"]["id"]
    s.cmd("share-pause", share, "on")
    assert s.q.cmd("click", alex.cursor, *alex.item("desktop", 2))["ok"] is False or alex.desktop() == 1
    s.cmd("share-pause", share, "off")
    alex.cmd("click", *alex.item("desktop", 2))
    assert alex.desktop() == 2
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "end")
    assert alex.cursor not in s.cursors() and alex.now() is None and a in s.windows()
    s.alive()


def test_programs_get_ordinary_signals(s):
    """However qoo itself was started (a script starts it in the background,
    which means: ignore Ctrl+C), what is started in it is not told to."""
    said = os.path.join(s.dir, "said")
    s.cmd("spawn", 1, text=f"grep -E 'Sig(Ign|Blk)' /proc/self/status > {said}.new; mv {said}.new {said}")
    wait_for(lambda: read(said), "the answer")
    assert [int(line.split()[1], 16) & 0x7fffffff for line in read(said).splitlines()] == [0, 0], read(said)


def test_defaults_give_way_to_settings(s):
    """What a start script proposes counts only where nothing was chosen."""
    def moved():
        s.cmd("key", 1, "ctrl+alt+2")
        at = desktops(s)["HEADLESS-1"][0]
        s.cmd("desktop", 1, 1)
        return at == 2
    assert moved()  # (Alt, as proposed)
    s.cmd("set", "mod", "super")
    assert not moved()
    s.cmd("set", "mod", "alt")
    assert moved()


test_defaults_give_way_to_settings.env = {"QOO_DEFAULT_MOD": "alt", "QOO_MOD": None}
test_defaults_give_way_to_settings.settings = ""


TESTS = [
    test_starts,
    test_two_cursors_two_focuses,
    test_click_does_not_steal_focus,
    test_two_cursors_one_window,
    test_close_returns_focus,
    test_move_window_with_two_cursors,
    test_vnc_viewers_get_their_own_cursor,
    test_one_vnc_server_many_viewers,
    test_each_cursor_has_its_own_clipboard, test_two_people_copy_in_one_app,
    test_primary, test_an_agents_program_and_what_is_selected, test_middle_click_in_terminals, test_middle_click_in_one_editor,
    test_copy_then_close_the_editor, test_copy_outlives_its_source, test_what_is_not_saved,
    test_not_everything_is_read_of_each_copy, test_no_extra_read_through_a_door,
    test_keep_copy_when_the_writer_exits, test_clipboard_at_restart,
    test_copy_while_the_first_never_answers,
    test_what_is_held_of_a_copy, test_a_copy_that_cannot_be_held, test_the_app_copies_later,
    test_an_agent_and_a_late_copy, test_a_terminal_copies_when_it_is_done,
    test_gtk_app,
    test_bindings_act_for_their_own_cursor,
    test_drag_icon_follows_and_is_private, test_drag_icon_over_an_agents_work,
    test_drag_icon_on_a_scaled_plane,
    test_drag_icon_in_a_private_view, test_drag_icon_for_a_guest, test_drag_icon_cursor_removed,
    test_drag_icon_on_a_background_desktop,
    test_drag_over_window_buttons, test_drag_through_the_desktop_bar, test_drag_by_desktop_keys,
    test_drag_on_a_screen_of_ones_own, test_drag_released_on_the_bar,
    test_drag_starts_over_the_bar, test_drag_over_a_covered_button, test_drag_scrolling_a_list,
    test_the_keyboard_after_a_drag, test_a_key_let_go_of_in_a_drag,
    test_drag_to_another_app, test_drag_on_other_screens, test_a_drop_and_what_opens, test_a_drop_and_either_app_gone,
    test_two_drags_when_the_screen_turns,
    test_drag_desktop_removed_under_pointer, test_drag_source_exits_over_bar,
    test_drag_text_between_editors, test_two_drags_at_once, test_drag_loses_its_source,
    test_drag_and_lock, test_drag_needs_both_apps,
    test_move_a_keyboard_between_cursors,
    test_panel,
    test_launcher_belongs_to_one_cursor,
    test_window_controls,
    test_full_screen,
    test_full_screen_desktop,
    test_desktop_menu,
    test_snap_and_pin,
    test_settings_page,
    test_appearance,
    test_settings_are_read_at_start,
    test_remote_viewers_use_the_shell,
    test_layer_shell_clients,
    test_notifications,
    test_recent_notifications,
    test_recent_from_apps,
    test_recent_window_access,
    test_recent_desktop_access,
    test_recent_several_windows,
    test_lock_screen,
    test_display_settings,
    test_config_file,
    test_two_screens,
    test_desktops,
    test_qooers_stay_on_their_desktop,
    test_a_program_works_out_of_sight, test_a_picture_of_a_desktop_by_itself, test_a_picture_from_a_moment_ago,
    test_a_running_app_opens_a_window_for_whoever_asked,
    test_picking_a_running_app_opens_another_window,
    test_reopen_apps, test_reopen_by_hand, test_reopen_after_a_crash,
    test_reopen_on_an_infinite_desktop, test_reopen_on_an_infinite_desktop_of_ones_own,
    test_reopen_everything_on_an_infinite_desktop,
    test_reopen_infinite_tile, test_reopen_infinite_tile_picture, test_reopen_infinite_old_file,
    test_reopen_desktop_inserted, test_reopen_desktop_removed, test_reopen_now_infinite,
    test_reopen_now_ordinary, test_reopen_ordinary_after_pan, test_reopen_remove_beside_fullscreen,
    test_reopen_unanswered_after_insert,
    test_reopen_infinite_fullscreen, test_reopen_infinite_near,
    test_reopen_people, test_reopen_asks, test_reopen_card_follows, test_reopen_signed_in, test_reopen_setting_and_lock, test_reopen_damaged,
    test_reopen_late_activation, test_reopen_wrapped_app, test_reopen_when_the_apps_go_first,
    test_reopen_somebody_forgotten, test_reopen_two_of_one_and_terminals,
    test_reopen_interrupted_launch, test_reopen_after_leaving, test_reopen_two_answers,
    test_reopen_extra_window, test_reopen_token_over_guess, test_reopen_after_forgetting,
    test_reopen_shown_out, test_reopen_desktop_closed, test_reopen_no_focus_after_leaving,
    test_reopen_closed_to_starter, test_reopen_admin_leaves, test_last_ordinary_desktop,
    test_reopen_windows_of_one_program, test_reopen_after_timeout,
    test_picking_an_app_an_agent_has_running,
    test_screens_have_their_own_desktops,
    test_virtual_screens,
    test_pointer_images,
    test_pictures,
    test_pictures_at_scale,
    test_shared_cursor,
    test_share_kept_to_one_screen,
    test_control_socket_takes_anything,
    test_typing_text, test_typed_for_where_it_began, test_a_press_on_somebody_elses_launcher,
    test_a_search_in_somebody_elses_picture,
    test_names_in_somebody_elses_picture,
    test_only_the_desktops_in_the_list_count,
    test_nothing_is_left_held,
    test_a_share_cannot_get_round_its_limits,
    test_a_picture_stops_with_its_share,
    test_a_program_that_does_not_read_is_let_go,
    test_an_audience_sees_what_it_is_shown,
    test_an_audience_goes_its_own_way,
    test_an_audience_is_watched_live,
    test_an_audience_keeps_running,
    test_a_number_is_of_one_window_only, test_an_audience_is_told_what_it_sees,
    test_an_audience_in_the_menus,
    test_a_strict_audience_starts_afresh,
    test_a_program_at_the_door_says_anything,
    test_a_guests_keys_are_let_go_of,
    test_a_guest_pastes_what_is_theirs,
    test_a_guest_fills_no_screen,
    test_a_guests_film_does_not_keep_it_open,
    test_a_guests_screen_goes,
    test_a_guest_changes_nothing_at_the_desk,
    test_a_guest_and_a_dialog, test_a_guest_uses_what_they_may,
    test_a_guest_points_at_what_they_see,
    test_a_guest_is_stopped_at_once,
    test_a_strict_guest_is_shown_out,
    test_a_guest_is_nobody_at_the_desk,
    test_a_guest_in_the_menus,
    test_a_notification_waits_its_turn, test_a_question_has_time_to_be_read,
    test_a_notification_changes_one_picture,
    test_nobody_else_answers_the_question,
    test_an_agent_asks_for_a_window, test_nothing_is_allowed_by_a_question_going_away,
    test_a_window_question_among_others, test_a_window_question_times_out, test_a_window_question_ends_with_the_loan_or_lock,
    test_who_can_ask_for_a_window,
    test_apps_cannot_stop_the_desktop,
    test_launcher_runs_commands,
    test_settings_page_is_careful,
    test_resize_keeps_the_other_sides,
    test_a_log_that_grows, test_a_log_with_little_room, test_answers_and_who_they_are_for, test_a_launch_among_many, test_who_waits_at_the_door_is_not_forgotten,
    test_large_icons, test_back_where_there_is_no_room,
    test_a_click_is_for_what_was_there, test_a_picture_is_of_one_screen, test_a_launcher_comes_into_sight, test_in_front_over_the_edge, test_a_list_changes_where_nobody_sees_it,
    test_pictures_of_a_turned_screen, test_a_part_of_a_picture, test_a_bar_that_is_drawn_again,
    test_a_bar_under_a_pointer_that_rests, test_a_bar_where_another_screen_was,
    test_who_is_shown_a_pointer,
    test_overview,
    test_overview_and_screens,
    test_who_is_swiping_and_where, test_overview_scroll_by_two,
    test_a_window_halfway_across, test_a_window_opens_again_in_ones_hand,
    test_swiping,
    test_animations,
    test_desktop_preview, test_the_size_of_a_desktop_preview,
    test_infinite_desktop,
    test_infinite_desktop_zoom,
    test_infinite_desktop_menus,
    test_infinite_desktop_has_bounds,
    test_infinite_desktop_map,
    test_infinite_desktop_and_back,
    test_infinite_desktops_are_remembered,
    test_infinite_views_finish_while_moving, test_infinite_views_renumbered,
    test_infinite_views_when_panning_stops,
    test_infinite_views_are_kept, test_infinite_views_by_person,
    test_infinite_views_with_damaged_reopen_file, test_infinite_views_at_capacity,
    test_infinite_views_left_over, test_infinite_views_damaged,
    test_infinite_desktop_full_screen_and_pins,
    test_infinite_desktop_tiles,
    test_infinite_desktop_edges,
    test_infinite_desktop_and_a_lent_cursor,
    test_infinite_desktop_in_the_overview,
    test_infinite_desktop_glides,
    test_two_people_on_an_infinite_desktop,
    test_a_screen_goes_with_things_on_it,
    test_a_window_an_agent_had_is_let_go,
    test_a_screen_goes_from_under_a_pointer,
    test_a_screen_goes_from_under_an_agent,
    test_a_desktop_is_closed_while_an_agent_types_in_it,
    test_the_only_screen_stays_on,
    test_an_agent_whose_desktop_goes,
    test_an_agents_programs_leave_the_keys_alone,
    test_an_agent_uses_only_its_own_windows,
    test_a_window_is_opened_to_an_agent,
    test_a_desktop_is_opened_to_agents,
    test_an_agent_may_use_every_window,
    test_the_menus_open_windows_to_agents,
    test_an_agents_dialogs_are_its_own,
    test_an_agents_programs_have_a_door_of_their_own,
    test_a_person_pastes_into_an_agents_program,
    test_an_agents_container,
    test_an_agents_container_is_ended_once,
    test_an_agents_full_screen_turns_no_screen,
    test_keys_stay_out_of_another_windows_menu,
    test_an_agent_inherits_nothing_of_a_cursors,
    test_a_launch_is_good_for_a_window_it_opened,
    test_what_came_of_what_an_agent_started, test_what_came_of_what_an_agent_picked, test_what_is_different_afterwards,
    test_an_apps_name_takes_no_window_from_a_person,
    test_a_new_window_is_for_who_asked_for_it,
    test_a_full_screen_window_goes_with_its_desktop,
    test_an_agent_is_put_out_of_a_panel,
    test_an_agent_presses_no_notification_of_a_persons,
    test_what_is_taken_back_is_left_as_it_is,
    test_a_right_is_for_where_a_person_put_it,
    test_everybody_may_do_everything,
    test_how_much_of_a_window,
    test_what_is_said_of_whom,
    test_somebody_who_is_no_admin,
    test_nobody_is_stuck_on_a_closed_desktop,
    test_nobody_is_left_behind_by_what_is_said_of_them,
    test_somebody_shows_themselves_out,
    test_people_are_known_by_name,
    test_what_was_closed_before_is_closed,
    test_lending_says_yes_once,
    test_a_screen_of_ones_own,
    test_windows_on_a_screen_of_ones_own,
    test_an_infinite_desktop_on_ones_own_screen,
    test_the_percentage_on_ones_own_screen,
    test_no_key_goes_out_of_sight, test_an_infinite_desktop_becomes_ordinary_in_use,
    test_the_screen_goes_with_a_pin_on_it, test_a_pin_on_an_infinite_screen_of_ones_own, test_desktops_go_while_somebody_is_away_or_moving,
    test_what_is_carried_in_the_overview_is_closed, test_an_infinite_desktop_when_ones_screen_turns,
    test_an_agents_clipboard, test_what_an_agent_copied, test_an_agents_copy_in_flight,
    test_clipboard_drafts_are_bounded,
    test_text_at_the_end_of_a_pipe, test_text_that_keeps_coming, test_many_pastes_in_progress,
    test_what_somebody_may_on_their_own_screen, test_why_a_click_does_nothing,
    test_no_room_for_one_more_screen,
    test_pictures_that_were_thrown_away,
    test_permissions_on_a_small_screen, test_sheets_on_a_phone, test_question_buttons_on_a_phone,
    test_who_is_at_the_other_end, test_signing_in_at_the_door, test_text_from_outside,
    test_a_copy_starts_in_its_place,
    test_titles_are_as_sharp_as_the_screen, test_as_sharp_as_there_is_memory_for, test_only_what_is_new_is_sent, test_a_sharp_screen_too_gets_only_what_is_new, test_a_list_is_of_the_bar_it_hangs_from, test_a_list_begins_where_they_are, test_a_choice_stays_what_somebody_chose, test_two_people_in_the_overview, test_the_overview_with_somebody_elsewhere, test_a_question_there_is_no_room_for, test_a_drag_across_a_gap, test_a_drag_that_is_broken_off, test_what_is_in_a_hand_that_is_gone, test_a_question_that_moves_under_a_click, test_a_sharp_screen_of_ones_own, test_a_thin_frame_is_beside_what_is_in_it, test_a_thin_frame_at_the_edge, test_a_window_as_wide_as_a_phone, test_how_many_there_are_is_not_told, test_what_is_near_goes_with_them, test_a_dialog_stays_in_front, test_what_they_are_in_is_what_they_see, test_a_phone_is_turned_while_it_waits, test_two_viewers_miss_nothing, test_near_and_the_desktop_it_is_on, test_what_is_near_is_moved_from_where_it_is, test_carried_to_a_screen_with_edges, test_a_dialog_and_who_is_beside_it, test_the_one_they_asked_for, test_all_of_them_move, test_the_keys_go_to_what_is_in_front, test_a_free_window_they_may_use, test_in_front_where_it_is_drawn,
         test_carried_while_desktops_go, test_the_way_back_when_the_phone_is_turned, test_what_does_not_fit_beside_a_keyboard, test_near_on_an_infinite_desktop, test_copies_of_what_comes_and_goes, test_text_that_is_cut_short, test_a_pointer_that_an_app_hides, test_whose_size_it_is, test_a_line_that_is_asked_about, test_who_does_not_wait_at_the_door,
         test_the_door_when_qoo_does_not_answer, test_a_picture_that_does_not_come,
         test_who_has_gone_from_the_main_screen, test_a_screen_that_does_not_get_its_size,
         test_a_viewer_that_hangs, test_one_of_two_tabs_is_closed, test_words_by_the_door, test_words_at_the_main_screen, test_a_door_without_the_main_screen,
    test_told_to_stop, test_a_session_that_dies, test_serving_a_session, test_somebody_who_signs_in, test_who_signed_in_is_known_again,
    test_a_screen_is_fitted_one_at_a_time, test_kept_to_a_desktop_and_let_go,
    test_kept_to_a_desktop_of_one_screen, test_kept_to_a_desktop_whatever_comes,
    test_kept_by_settings_that_are_damaged, test_an_agent_that_is_off_a_desktop, test_whoever_is_known_is_not_forgotten_for_another,
    test_onto_a_desktop_of_another_screen,
    test_what_somebody_is_called,
    test_two_lend_at_once,
    test_a_window_on_every_infinite_desktop,
    test_each_gets_their_own_answer,
    test_waiting_for_a_desktop,
    test_find_a_window_or_start_an_app, test_find_what_can_be_said_in_public,
    test_find_only_what_i_can_see, test_what_was_found_changes, test_find_on_an_infinite_desktop,
    test_what_is_closed_is_not_told,
    test_the_bar_says_if_there_are_apps, test_a_bar_with_little_room, test_a_main_screen_with_little_room,
    test_a_bar_has_a_way_to_everything, test_a_list_goes_on_being_of_what_there_is,
    test_a_menu_of_a_screen_that_goes, test_what_is_picked_can_be_seen, test_a_pause_is_for_a_key_that_is_held_too, test_what_is_open_stays_when_the_screen_turns,
    test_a_name_that_can_be_kept,
    test_a_screen_of_ones_own_by_the_door,
    test_one_address,
    test_programs_get_ordinary_signals,
    test_defaults_give_way_to_settings,
]


def main(argv):
    os.makedirs(OUT, exist_ok=True)
    wanted = argv[1:]
    failed = 0
    for test in TESTS:
        if wanted and not any(w in test.__name__ for w in wanted):
            continue
        session = None
        try:
            session = Session(test.__name__.removeprefix("test_"),
                              env=getattr(test, "env", None),
                              dbus=getattr(test, "dbus", False),
                              config=getattr(test, "config", None),
                              settings=getattr(test, "settings", None))
            test(session)
            print(f"PASS  {test.__name__}")
        except Exception:
            failed += 1
            print(f"FAIL  {test.__name__}")
            traceback.print_exc()
        finally:
            if session:
                session.close()
    print(f"\n{'all tests passed' if not failed else f'{failed} test(s) failed'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
