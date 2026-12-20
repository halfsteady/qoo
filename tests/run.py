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
