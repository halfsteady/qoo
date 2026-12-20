#!/usr/bin/env python3
"""End-to-end tests for qoo. Run with ./dev test (inside the dev container).

Each test starts a fresh headless compositor, drives cursors through the
control socket exactly as an agent would, and checks what the applications
actually received. Screenshots land in tests/out/.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "out")

_loader = importlib.machinery.SourceFileLoader("qooctl", os.path.join(ROOT, "tools", "qooctl"))
_spec = importlib.util.spec_from_loader("qooctl", _loader)
qooctl = importlib.util.module_from_spec(_spec)
_loader.exec_module(qooctl)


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

    def close(self):
        self.s.close()


class Session:
    """A running headless qoo plus a control connection."""

    def __init__(self, name, env=None, dbus=False, config=None):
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
            "HOME": self.dir,
        })
        self.env.pop("WAYLAND_DISPLAY", None)
        self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        self.env.update(env or {})
        self.log = open(os.path.join(OUT, f"{name}.log"), "w")
        if dbus:
            # A session bus of its own, as a login session would have.
            bus = os.path.join(self.runtime, "bus")
            self.helpers.append(subprocess.Popen(
                ["dbus-daemon", "--session", "--nofork", f"--address=unix:path={bus}"],
                env=self.env, stdout=self.log, stderr=subprocess.STDOUT))
            wait_for(lambda: os.path.exists(bus), "the session bus")
            self.env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
        if config is not None:
            path = os.path.join(self.dir, "qoo.conf")
            with open(path, "w") as f:
                f.write(config.replace("{dir}", self.dir))
            self.env["QOO_CONFIG"] = path
        binary = os.environ.get("QOO_BIN", os.path.join(ROOT, "build", "qoo"))
        self.proc = subprocess.Popen([binary],
                                     env=self.env, stdout=self.log, stderr=subprocess.STDOUT)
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
    s.cmd("button", two, "left")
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
    wait_for(lambda: s.windows()[win_a]["tile"] == "maximized", "double-click to maximize")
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


def test_desktops(s):
    """A screen has several desktops. Putting one away takes its windows out
    of reach; every cursor gets its own window back when it returns."""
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
    assert cursors[1]["desktop"] == 2 and cursors[two]["desktop"] == 2, cursors
    assert s.pixel("second", *spot) != shown
    s.cmd("move", two, 1100, 560)
    s.cmd("button", two, "left")  # where window B was
    s.type(two, "lost\n")
    assert [i for i in s.cmd("panel")["items"] if i["kind"] == "window"] == []

    # A window opened here belongs here.
    win_c = s.terminal(1, c)["id"]
    assert s.windows()[win_c]["desktop"] == 2 and s.cursors()[1]["focus"] == win_c
    s.type(1, "three\n")
    expect_file(c, "three\n")

    # The other cursor clicks "1" in the panel. Everyone is back in the
    # window they were in, cursor 1 included, though it did nothing.
    x, y = panel_item(s, "desktop", 1)
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert desktops(s)["HEADLESS-1"] == (1, [[win_a, win_b], [win_c], [], []])
    cursors = s.cursors()
    assert cursors[1]["focus"] == win_a and cursors[two]["focus"] == win_b, cursors
    assert not s.windows()[win_c]["visible"]
    s.type(1, "back\n")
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


TESTS = [
    test_starts,
    test_two_cursors_two_focuses,
    test_click_does_not_steal_focus,
    test_two_cursors_one_window,
    test_close_returns_focus,
    test_move_window_with_two_cursors,
    test_vnc_viewers_get_their_own_cursor,
    test_one_vnc_server_many_viewers,
    test_each_cursor_has_its_own_clipboard,
    test_gtk_app,
    test_bindings_act_for_their_own_cursor,
    test_move_a_keyboard_between_cursors,
    test_panel,
    test_launcher_belongs_to_one_cursor,
    test_window_controls,
    test_remote_viewers_use_the_shell,
    test_layer_shell_clients,
    test_notifications,
    test_lock_screen,
    test_display_settings,
    test_config_file,
    test_two_screens,
    test_desktops,
    test_screens_have_their_own_desktops,
    test_virtual_screens,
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
                              config=getattr(test, "config", None))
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
