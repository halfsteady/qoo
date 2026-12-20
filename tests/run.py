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

    def __init__(self, name, env=None):
        self.name = name
        self.dir = tempfile.mkdtemp(prefix=f"qoo-{name}-")
        self.runtime = os.path.join(self.dir, "run")
        os.makedirs(self.runtime, mode=0o700)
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
        self.env.update(env or {})
        self.log = open(os.path.join(OUT, f"{name}.log"), "w")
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
        self.helpers = []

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


def panel_item(s, kind, item_id=0):
    """Centre of a panel item, once the panel has redrawn to show it."""
    def find():
        for item in s.cmd("panel")["items"]:
            if item["kind"] == kind and item["id"] == item_id:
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
            session = Session(test.__name__.removeprefix("test_"))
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
