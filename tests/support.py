"""Sessions, clients and helpers shared by the end-to-end tests."""
import contextlib
import importlib.machinery
import importlib.util
import json
import os
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request


# With the sanitizer build and ASAN_OPTIONS=detect_leaks=1, qoo says as it ends what memory it has
# lost, and a test in which it did fails.
LEAKS = "detect_leaks=1" in os.environ.get("ASAN_OPTIONS", "")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def script(name, folder="scripts"):
    """One of our programs that has no .py to its name, as a module."""
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), os.path.join(ROOT, folder, name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


qooctl = script("qooctl", "tools")


def until_the_clock_rests(seconds):
    """The one in the bar is something new to show, just after each minute: not within that time."""
    past = (time.time() - 0.3) % 60  # (a minute has begun for a moment before that is drawn)
    if 60 - past < seconds + 0.3:
        time.sleep(60 - past)


def wait_for(predicate, what, timeout=10.0, *, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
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

    def follow(self, quiet=0.4, below=0, check=None):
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
            if check:
                check(self.seen)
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
        self.runtime = (env or {}).get("XDG_RUNTIME_DIR") or os.path.join(self.dir, "run")
        os.makedirs(self.runtime, mode=0o700, exist_ok=True)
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
            "QOO_LATE_MS": "0",  # (how fast this machine is changes nothing about it)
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
        from run import OUT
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
        from run import OUT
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
        from run import OUT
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
                self.q.cmd("quit", "now")
            except Exception:
                pass
            try:
                self.proc.wait(timeout=60 if LEAKS else 5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)
        if LEAKS:
            from run import OUT
            lost = read(os.path.join(OUT, f"{self.name}.log"))
            assert "LeakSanitizer" not in lost, lost[lost.index("LeakSanitizer") - 40:][:3000]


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


def inside(s, window, dx, dy):
    """Where that is, from the corner of what the app has drawn."""
    content = s.windows()[window]["content"]
    return content["x"] + dx, content["y"] + dy


def panel_item(s, kind, item_id=0, output=None):
    """Centre of a panel item, once the panel has redrawn to show it."""
    def find():
        for item in s.cmd("panel")["items"]:
            if item["kind"] == kind and item["id"] == item_id and \
                    output in (None, item["output"]):
                return item["x"] + item["width"] // 2, item["y"] + item["height"] // 2
    return wait_for(find, f"panel item {kind} {item_id}")


def sheet(s, cursor=1):
    """The menu, question or settings page a cursor has open, or None."""
    return s.cmd("launcher", cursor)["launcher"]


def sheet_row(s, row_id, cursor=1):
    def find():
        for row in (sheet(s, cursor) or {}).get("rows", []):
            if row["id"] == row_id:
                return row
    return wait_for(find, f"row {row_id!r} in cursor {cursor}'s sheet")


# The Controlplaine on this machine, in the list for lending. (By itself it is only if it answers.)
CONTROLPLAINE_HERE = "installs=1\ninstall.1=This machine|http://127.0.0.1:7710||\n"


def person(s, cursor):
    """The number of whoever has that cursor (or who goes by that name)."""
    return next(p["id"] for p in s.cmd("people")["people"] if cursor in (p["cursor"], p["name"]))


def press(s, row_id, name, cursor=1):
    """One of the things a row of a sheet offers."""
    row = row_in_view(s, row_id, cursor)
    cell = next(c for c in row["cells"] if c["name"] == name)
    s.cmd("move", cursor, cell["x"] + cell["width"] // 2, cell["y"] + cell["height"] // 2)
    s.cmd("button", cursor, "left")


# What the words for it switch on. (In this order one can be reached from any other.)
CAN = ("see", "move", "type", "close", "open", "box")
MAY = {"nothing": set(), "use": {"see", "type", "open"}, "all": set(CAN) - {"box"}, "own": {"see", "open"}}


def may(level, window=False):
    """The switches that are on for `use+move`, say."""
    on = set()
    for word in level.split("+"):
        on |= MAY.get(word, {"see", word} if word in ("move", "type", "close") else {word})
    return on - ({"open"} if window else set())


def pick(s, row_id, level, cursor=1):
    """Choose one of the things a row of a sheet offers; or have its switches say that."""
    row = row_in_view(s, row_id, cursor)
    if not all("on" in c for c in row["cells"]):
        return press(s, row_id, level, cursor)
    want = may(level, "open" not in [c["name"] for c in row["cells"]])
    on = lambda: {c["name"] for c in sheet_row(s, row_id, cursor)["cells"] if c["on"]}
    if on() == want:  # (as it is by itself: said, all the same)
        press(s, row_id, "close" if "close" not in on() else "move", cursor)
    for name in ("box", *CAN) if "box" in want else CAN:
        if (name in on()) != (name in want):
            press(s, row_id, name, cursor)
    assert on() == want, (row_id, level, on())


def switch(s, prefix, level, cursor=1):
    """The same for the switches in Qooers that begin with that."""
    rows = lambda: {r["id"][len(prefix):]: r for r in sheet(s, cursor)["rows"]
                    if r["id"].startswith(prefix) and r["kind"] == "switch"}
    want = may(level, "open" not in rows())
    for name in ("box", *CAN) if "box" in want else CAN:
        if (name in chosen_of(s, prefix, cursor)) != (name in want):
            click_row(s, prefix + name, cursor)
    assert chosen_of(s, prefix, cursor) == want, (prefix, level, chosen_of(s, prefix, cursor))


def reset(s, row_id, cursor=1):
    """What was said there is taken back."""
    row_in_view(s, row_id, cursor)
    click_row(s, row_id, cursor, part="tail")


def row_in_view(s, row_id, cursor=1):
    row = sheet_row(s, row_id, cursor)
    for _ in range(40):  # (a long page scrolls, with the wheel)
        if row["visible"]:
            break
        page = sheet(s, cursor)
        x = page["x"] + page["width"] - 60
        if page["kind"] == "qooers":  # (which has a list and a page, each with its own)
            x = row["x"] + row["width"] // 2
        s.cmd("move", cursor, x, page["y"] + page["height"] // 2)
        s.cmd("scroll", cursor, 1 if row["y"] > page["y"] + page["height"] // 2 else -1)
        row = sheet_row(s, row_id, cursor)
    return row


def click_row(s, row_id, cursor=1, part=None):
    row = row_in_view(s, row_id, cursor)
    assert row["visible"] and (part or row["enabled"]), row
    box = row[part] if part else row
    s.cmd("move", cursor, box["x"] + box["width"] // 2, box["y"] + box["height"] // 2)
    s.cmd("button", cursor, "left")


def qooers(s, about="", cursor=1):
    """The Qooers app, on that page or about somebody, and what is on it."""
    s.cmd("sheet", cursor, "qooers", about)
    told = sheet(s, cursor)
    assert told["kind"] == "qooers", told
    return {row["id"]: row for row in told["rows"] if row["id"]}


def chosen_of(s, prefix, cursor=1):
    """Which of the switches that begin with that are on in the Qooers app."""
    return {row["id"][len(prefix):] for row in sheet(s, cursor)["rows"] if row["id"].startswith(prefix) and row["on"]}


def right_click(s, cursor, x, y):
    s.cmd("move", cursor, x, y)
    s.cmd("button", cursor, "right")


def desktop_names(s, output="HEADLESS-1"):
    return next(d["names"] for d in s.cmd("desktops")["screens"] if d["output"] == output)


def frame_of(w):
    return w["x"], w["y"], w["width"], w["height"]


def panel_windows(s):
    return [i["id"] for i in s.cmd("panel")["items"] if i["kind"] == "window"]


def arrange_and_carry(s, win):
    """A half and a maximize share the same way back to the floating window."""
    floating = frame_of(s.windows()[win])
    top = s.cmd("panel")["height"]
    left = (0, top, 800, 900 - top)

    def check(step, frame, tile="none", desktop=1, minimized=False):
        wait_for(lambda: frame_of(s.windows()[win]) == frame, f"{step} to give {frame}")
        w = s.windows()[win]
        assert (w["tile"], w["minimized"], w["desktop"]) == (tile, minimized, desktop), (step, w)
        assert s.cursors()[1]["focus"] == (None if minimized else win), step
        assert panel_windows(s) == [win], step

    s.cmd("key", 1, "alt+Left")
    check("left", left, "left")
    s.cmd("key", 1, "alt+f")
    check("maximize", (0, top, 1600, 900 - top), "maximized")
    s.cmd("key", 1, "alt+f")
    check("restore", floating)
    s.cmd("key", 1, "alt+m")
    check("minimize", floating, minimized=True)
    s.cmd("click", 1, *panel_item(s, "window", win))
    check("back from the bar", floating)
    s.cmd("key", 1, "alt+Left")
    check("left again", left, "left")
    for desktop in (3, 1):
        s.cmd("key", 1, f"ctrl+alt+shift+{desktop}")
        settled(s)
        check(f"carry to {desktop}", left, "left", desktop)
    s.cmd("key", 1, "alt+Left")
    check("float again", floating)


def drawing_and_palette(q, home):
    out = screen_name(q)
    ordinary = panel_windows(q)
    q.cmd("desktop-name", out, 2, text="Sketches")
    q.cmd("desktop-infinite", out, 2, "on")
    q.cmd("key", 1, "ctrl+alt+2")
    settled(q)
    sketch = home.launch(q, "scribble")
    put(q, sketch, 160, 150)
    original = frame_of(q.windows()[sketch])
    look(q, 1, "pan", 100, 50)
    assert place(q, sketch) == (60, 100)
    look(q, 1, "zoom", 0.5)
    small = q.windows()[sketch]
    assert small["scale"] == 0.5 and abs(2 * small["width"] - original[2]) <= 2
    assert q.cursors()[1]["focus"] == sketch and panel_windows(q) == [sketch]
    look(q, 1, "fit")
    x, y, width, height = frame_of(q.windows()[sketch])
    assert 0 <= x <= 1600 - width and 34 <= y <= 900 - height
    assert q.cursors()[1]["focus"] == sketch
    q.cmd("move", 1, 1100, 400)
    palette = home.launch(q, "colours")
    assert panel_windows(q) == [sketch, palette]
    look(q, 1, "zoom", 1.25)
    view = look(q, 1, "reset")
    assert view["zoom"] == 1 and q.cursors()[1]["focus"] == palette
    frames = [frame_of(q.windows()[win]) for win in (sketch, palette)]
    assert frames[0][2:] == original[2:]
    q.cmd("key", 1, "ctrl+alt+1")
    settled(q)
    assert look(q) is None and not q.cursors()[1]["focus"]
    assert panel_windows(q) == ordinary
    q.cmd("key", 1, "ctrl+alt+2")
    settled(q)
    assert look(q) == view and q.cursors()[1]["focus"] == palette
    assert panel_windows(q) == [sketch, palette]
    assert [frame_of(q.windows()[win]) for win in (sketch, palette)] == frames
    return view, frames


def recent_dot(s, who):
    """Does their bar say that there is something new: how much, at the bell; or where there
    is no room for that a dot at the clock?"""
    items = s.cmd("panel", who.cursor)["items"]
    bell = next((i for i in items if i["kind"] == "bell"), None)
    if bell:
        color = [int(s.cursors()[who.cursor]["color"][i:i + 2], 16) for i in (1, 3, 5)]
        lit = near(who.pixel(bell["x"] + bell["width"] // 2 + 9, bell["height"] // 2 - 12), color, 12)
        return lit and bell["new"] > 0
    mark = next((i for i in items if i["kind"] == "clock"), None)
    mark = mark or next(i for i in items if i["kind"] == "desktops")
    x = mark["x"] + (4 if mark["kind"] == "desktops" else mark["width"] - 5)
    return near(who.pixel(x, 4), (235, 238, 243), 12)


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


def shot_image(reply):
    import base64
    import io
    from PIL import Image
    assert reply["ok"], str(reply)[:200]
    return Image.open(io.BytesIO(base64.b64decode(reply["png"]))).convert("RGB")


def preloaded(name, *needs):
    """tests/NAME.c as a library that a session has before all others (LD_PRELOAD), and what goes
    with that for the build with the sanitizers."""
    library = os.path.join(tempfile.mkdtemp(prefix=f"qoo-{name}-"), name + ".so")
    flags = subprocess.run(["pkg-config", "--cflags", *needs], capture_output=True, text=True,
                           check=True).stdout.split()
    subprocess.run(["cc", "-g", "-Wall", "-shared", "-fPIC", "-DWLR_USE_UNSTABLE", *flags, "-o", library,
                    os.path.join(ROOT, "tests", name + ".c"), "-ldl"], check=True)
    return {"LD_PRELOAD": library,
            "ASAN_OPTIONS": os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"}


def looks(**env):
    """What a session is started with to have it counted how often the scene works out what can be
    seen of everything (tests/looks.c), and what says how often that was."""
    told = preloaded("looks", "pixman-1")
    path = os.path.join(os.path.dirname(told["LD_PRELOAD"]), "looks")
    with open(path, "wb") as f:
        f.write(bytes(8))

    def count():
        with open(path, "rb") as f:
            return int.from_bytes(f.read(8), sys.byteorder)
    return {**told, "LOOKS": path, **env}, count


def card(**env):
    """What a session is started with to have a monitor on a graphics card: tests/card.c,
    which says more."""
    made = tempfile.mkdtemp(prefix="qoo-card-")
    paths = {name: os.path.join(made, name.lower()) for name in ("TOLD", "FULL", "HAND", "SLOW")}
    os.mkfifo(paths["HAND"])
    return {**preloaded("card", "wlroots-0.19", "libdrm"), **paths, **env}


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
        assert results[0] == name and not any(r.startswith("Reopen apps (") for r in results), results
        q.cmd("key", cursor, "Return")
        w = wait_for(lambda: set(q.windows()) - before, f"picking {name}").pop()
        settled(q)
        return w

    @staticmethod
    def offer(q, count, cursor=1):
        """How much Apps offers them: their own and, for an admin, everybody's."""
        q.cmd("launcher", cursor, "close")
        menu = q.cmd("launcher", cursor, "open")["launcher"]
        offers = [r for r in menu["results"] if r.startswith("Reopen apps (")]
        if count:
            label = f"Reopen apps ({count})…"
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


@contextlib.contextmanager
def one_replacement(path):
    """A single save by atomic rename, before the action returns."""
    import ctypes
    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0
    try:
        assert libc.inotify_add_watch(fd, os.fsencode(os.path.dirname(path)), 0xc0) >= 0  # both ends of each rename
        yield
        records = os.read(fd, 65536)
        assert records.count(os.fsencode(os.path.basename(path)) + b"\0") == 1, records
    finally:
        os.close(fd)


def delayed_scribble(home, q, cursor, count=1, app_id="different"):
    """Run the desktop entry now, let the program choose when its window appears."""
    def start(command):
        with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={command}\n")
        if not count:  # first launch, before there is an offer
            q.cmd("launcher", cursor, "close")
            q.cmd("launcher", cursor, "open")
            q.type(cursor, "scribble")
            assert sheet(q, cursor)["results"][0] == "scribble"
            q.cmd("key", cursor, "Return")
            return
        home.offer(q, count, cursor)
        if count == 1:
            home.back(q, cursor)
        else:
            q.cmd("key", cursor, "Return")
            click_row(q, "window-1", cursor)
    return Told(q, cursor, app_id, start=start)


def ask_as(s, share, *words):
    """Ask something as a share, and do not read the answer yet."""
    conn = socket.socket(socket.AF_UNIX)
    conn.settimeout(20)
    conn.connect(s.env["QOO_SOCKET"])
    conn.sendall(f"as {share['token']}\n".encode())
    assert json.loads(take(conn))["ok"]
    conn.sendall("".join(w + "\n" for w in words).encode())
    return conn


def take(conn, size=None):
    """So many bytes of what comes, or the rest of the line."""
    got = b""
    while (len(got) < size) if size is not None else not got.endswith(b"\n"):
        part = conn.recv(min(65536, size - len(got)) if size is not None else 65536)
        if not part:
            break
        got += part
    return got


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

    def __init__(self, path, name=None):
        self.line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if name:
            self.line.bind("\0" + name)
        self.line.connect(path)
        self.line.settimeout(5)
        self.made, self.free, self.globals, self.errors, self.left = 1, [], {}, [], b""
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
        done = self.free.pop() if self.free else self.id()  # (qoo keeps a place for each number)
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
                if about == 1 and what & 0xffff == 1:
                    self.free += struct.unpack("=I", body)  # (one that is not in use any more)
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

    def nudge(self, dx, dy):
        """So far, as a mouse says it, and not where to."""
        self.say(self.pointer, 0, "Iii", 1, dx * 256, dy * 256)
        self.say(self.pointer, 4)

    def button(self, state, which=0):
        """(0 is the left one, 1 the right one, 2 the middle one.)"""
        self.say(self.pointer, 2, "III", 1, 0x110 + which, state)
        self.say(self.pointer, 4)

    def key(self, code, state):
        self.say(self.keys, 1, "III", 1, code, state)

    def wheels(self, *of):
        """Turn wheels of several kinds in one go."""
        for i, kind in enumerate(of):
            self.say(self.pointer, 3, "IIi", 1, i % 2, 2560)
            self.say(self.pointer, 5, "I", kind)
        self.say(self.pointer, 4)


def plugged(s, name, port=1, bus=3, maker=0x46d, keys=False, made=False):
    """A mouse or a keyboard at this machine, for whoever has QOO_TEST_LOCAL_INPUT: plugged in
    there until its line is closed; or made by a program. (Tests run side by side, so each has
    ports of its own.)"""
    where = f"{'made-' if made else ''}{os.path.basename(s.env['HOME'])[-8:]}-{port}"
    wire = Wire(os.path.join(s.runtime, "wayland-0"), f"qoo-plug:{bus:x}:{maker:x}:1:{where}:{name}")
    wire.keyboard() if keys else wire.mouse()
    assert wire.sync()
    return wire


def overview(s, *words):
    """How things stand with the view of all desktops (or change it)."""
    return s.cmd("overview", *words)["screens"][0]


def settled(s):
    """Wait until nothing is moving any more."""
    wait_for(lambda: not overview(s)["moving"], "everything to come to rest")


def same(one, other):
    """Is it the same picture? (But for the clock in the bar.) If not, it says where not."""
    from PIL import ImageChops
    where = ImageChops.difference(one, other).crop((0, 34, *one.size)).getbbox()
    assert not where, ("not the same, below the bar", where)
    return True


def running(pid):
    """Is that still a process? (One that is stopped is.)"""
    status = read(f"/proc/{pid}/status")
    return bool(status) and "\nState:\tZ" not in status


@contextlib.contextmanager
def stopped(pid):
    """It does nothing meanwhile, as an app that hangs."""
    os.kill(pid, signal.SIGSTOP)
    try:
        yield
    finally:
        if running(pid):
            os.kill(pid, signal.SIGCONT)


def middle(box):
    return box["x"] + box["width"] // 2, box["y"] + box["height"] // 2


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


ICON = (241, 27, 197)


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


def drop_carried(s, src, dst, at, cursor=1):
    s.cmd("move", cursor, *at)
    wait_for(lambda: dst.heard("ready-copy"), "the new target to accept COPY")
    assert not src.heard("cancelled", "performed")
    s.cmd("button", cursor, "left", "up")
    wait_for(lambda: src.heard("finished"), "the original drag to finish")
    assert dst.heard("received") == ["received carried"]
    assert not dst.heard("button")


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


def Image_open(path):
    from PIL import Image
    with Image.open(path) as image:
        return image.convert("RGB")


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


def lend(s, *words, how="new"):
    """A new cursor on loan: (the share, a connection that is it)."""
    share = s.cmd("share", how, *words)["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    return share, agent


def screen_name(s):
    return s.cmd("outputs")["outputs"][0]["name"]


class Typist(Wire):
    """Somebody at a keyboard and a mouse of their own: keys go down and come up by where
    they are, and what is held is said as a keyboard does."""
    CODES = {"esc": 1, **{str(n % 10): n + 1 for n in range(1, 11)}, "minus": 12, "equal": 13,
             "backspace": 14, "tab": 15, **{c: 16 + i for i, c in enumerate("qwertyuiop")},
             "[": 26, "]": 27, "enter": 28, "ctrl": 29, **{c: 30 + i for i, c in enumerate("asdfghjkl")},
             "`": 41, "shift": 42, **{c: 44 + i for i, c in enumerate("zxcvbnm")}, "comma": 51,
             "alt": 56, "space": 57, "home": 102, "up": 103, "pageup": 104, "left": 105, "right": 106,
             "end": 107, "down": 108, "pagedown": 109, "delete": 111, "super": 125}
    MODS = {"shift": 1, "ctrl": 4, "alt": 8, "super": 64}

    def __init__(self, s, x=400, y=300, layout="us", group=0, own=None):
        """(own: at the screen of that one's own.)"""
        super().__init__(own.told["socket"] if own else os.path.join(s.runtime, "wayland-0"))
        self.mouse()
        self.keyboard(self.KEYMAP.replace(b"pc+us", b"pc+" + layout.encode()))
        self.held, self.group = [], group
        self.move(x, y)
        self.tap("shift")
        self.cursor = own.cursor if own else next(d["cursor"] for d in reversed(s.cmd("devices")["devices"])
                           if d["kind"] == "keyboard" and d["cursor"])

    def mods(self):
        self.say(self.keys, 2, "IIII", sum(self.MODS[k] for k in self.held if k in self.MODS),
                 0, 0, self.group)

    def down(self, *names):
        for name in names:
            self.key(self.CODES[name], 1)
            self.held.append(name)
            if name in self.MODS:
                self.mods()
        assert self.sync()

    def up(self, *names):
        for name in names:
            self.key(self.CODES[name], 0)
            self.held.remove(name)
            if name in self.MODS:
                self.mods()
        assert self.sync()

    def tap(self, chord):
        """"super+shift+3": down in that order, and up again the other way round."""
        names = chord.split("+")
        self.down(*names)
        self.up(*reversed(names))


class Told:
    """A program that opens windows, menus and panels when it is told to
    (tests/client.c), and says what it hears."""
    program = None

    def __init__(self, s, cursor, app_id="told", agent=None, start=None, hands=False):
        if not Told.program:
            Told.program = os.path.join(tempfile.mkdtemp(prefix="qoo-client-"), "client")
            shared = subprocess.run(["pkg-config", "--variable=pkgdatadir", "wayland-protocols"],
                                    capture_output=True, text=True, check=True).stdout.strip()
            made = [os.path.join(ROOT, "tests", "client.c")]
            for name, xml in (("shell", f"{shared}/stable/xdg-shell/xdg-shell.xml"),
                              ("fractional", f"{shared}/staging/fractional-scale/fractional-scale-v1.xml"),
                              ("viewporter", f"{shared}/stable/viewporter/viewporter.xml"),
                              ("decoration", f"{shared}/unstable/xdg-decoration/xdg-decoration-unstable-v1.xml"),
                              ("kde", f"{ROOT}/tests/server-decoration.xml"),
                              ("hands", f"{ROOT}/protocol/qoo-hands-v1.xml"),
                              ("tag", f"{shared}/staging/xdg-toplevel-tag/xdg-toplevel-tag-v1.xml"),
                              ("dialog", f"{shared}/staging/xdg-dialog/xdg-dialog-v1.xml"),
                              ("activation", f"{shared}/staging/xdg-activation/xdg-activation-v1.xml"),
                              ("idle", f"{shared}/unstable/idle-inhibit/idle-inhibit-unstable-v1.xml"),
                              ("idling", f"{shared}/staging/ext-idle-notify/ext-idle-notify-v1.xml"),
                              ("foreign", f"{shared}/unstable/xdg-foreign/xdg-foreign-unstable-v2.xml"),
                              ("presentation", f"{shared}/stable/presentation-time/presentation-time.xml"),
                              ("primary", f"{shared}/unstable/primary-selection/primary-selection-unstable-v1.xml"),
                              ("layer", f"{ROOT}/protocol/wlr-layer-shell-unstable-v1.xml")):
                base = os.path.join(os.path.dirname(Told.program), name)
                subprocess.run(["wayland-scanner", "client-header", xml, base + ".h"], check=True)
                subprocess.run(["wayland-scanner", "private-code", xml, base + ".c"], check=True)
                made.append(base + ".c")
            bus = subprocess.run(["pkg-config", "--cflags", "--libs", "libsystemd"], capture_output=True, text=True)
            if bus.returncode == 0:
                made.extend(["-DHAVE_SDBUS", *bus.stdout.split()])
            subprocess.run(["cc", "-g", "-Wall", "-I", os.path.dirname(Told.program), "-o", Told.program,
                            *made, "-lwayland-client"], check=True)
        self.s = s
        base = tempfile.mktemp(prefix="told-", dir=s.dir)
        self.fifo, self.log = base + ".fifo", base + ".log"
        command = f"{Told.program} {self.fifo} {self.log} {app_id}"
        if hands:
            command += " hands"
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
        done = lambda: f"did {words[0]}" in self.said()[self.at:]
        if words[0] == "spot" and words[-1] == "frame":
            # Keep the small updates on separate frames, even on a slow screen.
            wait_for(lambda: done() and f"painted {words[1]}" in self.heard("painted"),
                     f"a frame after {words}", interval=0.005)
        else:
            wait_for(done, f"it to do {words}")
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


def own_bar(s):
    """What to start for an editor (Mousepad) that draws its own title bar."""
    kept = os.path.join(s.dir, "own-bar", "glib-2.0", "settings")
    os.makedirs(kept, exist_ok=True)
    with open(os.path.join(kept, "keyfile"), "w") as f:
        f.write("[org/xfce/mousepad/preferences/window]\nclient-side-decorations=true\n")
    return f"env GSETTINGS_BACKEND=keyfile XDG_CONFIG_HOME={s.dir}/own-bar mousepad --disable-server"


def titled(s, title):
    return wait_for(lambda: next((w for w in s.windows().values() if w["title"] == title), None),
                    f"the window {title}")


def usable(agent):
    return {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}


def refused(reply, code="denied"):
    return reply["ok"] is False and reply.get("code") == code


def no_admin(s, cursor):
    """Whoever has that cursor is no admin from now on, so that something can be said
    of them. There has to be one: Ada, elsewhere, if nobody else is."""
    people = s.cmd("people")["people"]
    if not [p for p in people if p["admin"] and p["here"] and p["id"] != person(s, cursor)]:
        s.cmd("person", Own(s, "Ada").who, "admin", "on")
    s.cmd("person", person(s, cursor), "admin", "off")


def level(s, cursor, *words):
    """Say what whoever has that cursor may do: `window ID see`, `level use`..."""
    who = "everyone" if cursor == "everyone" else person(s, cursor)
    return s.cmd("person", who, *words)


def mine_rows(s, cursor, prefix=""):
    """What is on the page of what somebody has open, by its name."""
    page = sheet(s, cursor)
    assert page and page["kind"] == "mine", page
    return {r["id"]: r for r in page["rows"] if r["id"].startswith(prefix)}


class Browser:
    """What a page does at the one address (scripts/qoo-door): it opens a
    WebSocket there, and speaks VNC over it. To Vnc it is a socket."""

    def __init__(self, port, query, come_from="127.0.0.1", line=None, **headers):
        self.line = line or socket.create_connection(("127.0.0.1", port), timeout=10, source_address=(come_from, 0))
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


def shared_start(s, reply):
    """Tests of a public desktop take a new arrival there. A second device
    joins the screen as it is, and a returning public visitor stays put."""
    one = reply["audience"]
    if not reply["joined"] and one.get("home"):
        screen = s.cmd("desktops")["screens"][0]
        s.cmd("desktop", one["cursor"], screen["current"])
        # Turning to a desktop can focus a spare window. These tests
        # start with a new viewer who hasn't chosen a window yet.
        s.cmd("focus", one["cursor"], "none")
        return next(a for a in s.cmd("audiences")["audiences"] if a["id"] == one["id"])
    return one


class Own:
    """Somebody with a screen of their own, and what is where on it."""

    def __init__(self, s, name, size="1200x760", by=None, *, home=False, touch=False, bound=False):
        self.s = s
        if touch:
            size += "+touch"
        reply = (by or s).cmd("audience", "new-bound" if bound else "new", f"screen={size}", name)
        self.told = reply["audience"] if home else shared_start(s, reply)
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


class Desk:
    """Somebody at the main screen, who may have somebody's own desktop on it. (Clicks and
    keys are for their own cursor all the time: qoo passes them on.)"""

    def __init__(self, s, cursor=1):
        self.s, self.cursor = s, cursor

    def visit(self):
        """What there is on the monitor then: who is in that home, and the picture. Or None."""
        at = self.s.cursors()[self.cursor]
        inside = next((c for c in self.s.cursors().values() if c.get("on_monitor") == at["output"]), None)
        return inside if at["here"] else None

    def item(self, kind, which=0):
        def find():
            inside = self.visit()
            for i in self.s.cmd("panel", *([inside["id"]] if inside else []))["items"]:
                if (i["kind"], i["id"]) == (kind, which):
                    return i["x"] + i["width"] // 2, i["y"] + i["height"] // 2
        return wait_for(find, f"{kind} {which} in the bar of the monitor")

    def cmd(self, what, *words):
        return self.s.cmd(what, self.cursor, *words)

    def spot(self, title, dx=40, dy=60):
        inside = self.visit()
        told = self.s.cmd("audience", inside["own"]["audience"], "see")
        w = next(w for w in told["windows"] if w.get("title") == title)
        return round(w["x"] + dx), round(w["y"] + dy)

    def whose(self):
        """Whose home is on the monitor? (None: nobody's.)"""
        inside = self.visit()
        return inside and inside["home"]


def homes(s, *cursor):
    """The homes offered to one cursor, or all of them at the control socket."""
    return {row["person"]: row for row in s.cmd("homes", *cursor)["homes"]}


def home_size(s, who):
    home = homes(s)[who]
    return home["width"], home["height"]


def wait_for_home_size(s, who, width, height):
    wait_for(lambda: home_size(s, who) == (width, height),
             f"home {who} to fit {width}x{height}")


def tap(one, kind, which=0, button="left"):
    one.cmd("move", *one.item(kind, which))
    one.cmd("button", button)


def ids(s, one):
    """What can be chosen in the menu they have open."""
    told = sheet(s, one.cursor)
    return [r["id"] for r in told["rows"] if r["kind"] != "header" and r["id"] and r["enabled"]] if told else []


def where(s, one):
    """Whose desktop somebody is on (None: one for all), and which."""
    at = s.cursors()[one.cursor]
    return at.get("home"), at["desktop"]


def at_desk_pick(s, desk, row_id):
    """From the menu that somebody at the monitor has open, there or in the home that is on it."""
    inside = desk.visit()
    row = row_in_view(s, row_id, inside["id"] if inside else desk.cursor)
    desk.cmd("move", row["x"] + row["width"] // 2, row["y"] + row["height"] // 2)
    desk.cmd("button", "left")


def at_desk_visit(s, desk, who):
    """By the button in the bar of the monitor, and the list behind it."""
    tap(desk, "homes", 1 if desk.visit() else 0)
    at_desk_pick(s, desk, f"home-of-{who}")
    wait_for(lambda: desk.whose() == who, f"the home of {who} on the monitor")


def app_banner(image):
    """The text area of the first banner, clear of the bar and the sender's icon."""
    return image.crop((image.width - 300, 54, image.width - 32, 96)).tobytes()


def view_of(s, one):
    return s.cmd("view", one.cursor)["view"]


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


def tailscale(path, known, me=7, status=None, pairs=None):
    """Something that answers as Tailscale does on a machine: `known` is who has
    which address, `pairs` the certificates it has for names."""
    http = lambda told: b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n" + json.dumps(told).encode()

    def answer(said):
        what = said.split(" ")[1]
        if what.startswith("/localapi/v0/status"):
            return http(status if status is not None else {"Self": {"UserID": me, "TailscaleIPs": ["100.64.0.1", "fd7a:115c:a1e0::1"]}})
        if what.startswith("/localapi/v0/cert/"):
            name, _, asked = what.rpartition("/")[2].partition("?")
            pair = (pairs or {}).get(name)
            return b"HTTP/1.0 200 OK\r\n\r\n" + pair if pair and asked == "type=pair" else b"HTTP/1.0 500 No\r\n\r\nno"
        host = urllib.parse.unquote(what.split("addr=")[1]).rpartition(":")[0].strip("[]")
        return http(known[host]) if host in known else b"HTTP/1.0 404 Not Found\r\n\r\nno match"
    return Asked(path, answer)


def the_door(s, *more):
    """scripts/qoo-door at this qoo: it, and the port to come in by."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", *more], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    return door, int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))


def started_by(process):
    return [int(n) for n in read(f"/proc/{process.pid}/task/{process.pid}/children").split()]


def certificate(s, name, number):
    """A key and a certificate for that name, as Tailscale hands them out: the key first."""
    key, cert = (os.path.join(s.dir, f"{kind}-{number}.pem") for kind in ("key", "cert"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2",
                    "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}", "-set_serial", str(number),
                    "-keyout", key, "-out", cert], check=True, capture_output=True)
    return read(key).encode() + read(cert).encode(), cert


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
    if is_there("no-docker") or is_there("no-image"):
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
address) [ -z "$2" ] || echo "$2" > "$FAKE/said"; echo "{\\"address\\": \\"$(cat "$FAKE/said" 2>/dev/null)\\"}" ;;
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

    def __init__(self, s, pairs=None):
        self.top = tempfile.mkdtemp(prefix="serving-", dir=s.dir)
        self.fake, self.run, tools = (os.path.join(self.top, n) for n in ("fake", "run", "tools"))
        for d in ("fake/containers", "fake/nets", "fake/screens", "run", "tools", "scripts", "dist/bin", "collaboration/door/page"):
            os.makedirs(os.path.join(self.top, d))
        for name in ("host.sh", "qoo-share", "qoo-gate", "qoo-door", "qoo_log.py", "qoo_origin.py"):
            shutil.copy(os.path.join(ROOT, "scripts", name), os.path.join(self.top, "scripts", name))
        for path, text in ((tools + "/docker", self.DOCKER),
                           (tools + "/tailscale", '#!/bin/sh\ncase "$1" in ip) cat "$FAKE/address" ;; *) cat "$FAKE/status" 2>/dev/null || echo "{}" ;; esac\n'),
                           (tools + "/hostname", "#!/bin/sh\necho here\n"),
                           (self.top + "/dist/bin/qooctl", self.QOOCTL), (self.top + "/scripts/hw.sh", self.HW),
                           (self.top + "/dev", "#!/bin/sh\necho bundled\n"),
                           *((f"{self.top}/collaboration/door/page/{n}", "") for n in ("index.html", "page.js", "page.css"))):
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        self.says("address", "127.0.0.2")
        self.asked = tailscale(self.run + "/ts", {}, pairs=pairs)
        self.port = next(p for p in range(24000, 25000, 7) if all(self.free(p + n) for n in (0, 180)))
        self.env = {**os.environ, "FAKE": self.fake, "XDG_RUNTIME_DIR": self.run, "QOO_TAILSCALED": self.run + "/ts",
                    "PATH": f"{tools}:{os.environ['PATH']}", "QOO_HOST_PORT": str(self.port), "QOO_SOCKET": "/another/one"}

    @staticmethod
    def free(port):
        """Nobody listens there. (Lines that have ended are kept for a minute, and are no matter.)"""
        with socket.socket() as one:
            one.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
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


def items(s, cursor=None):
    """What is in the bar: of a screen of somebody's own, or the main one."""
    return [(i["kind"], i["id"]) for i in s.cmd("panel", *([cursor] if cursor else []))["items"]]


def find_rows(s, cursor, text, by=None):
    control = by or s
    control.cmd("launcher", cursor, "close")
    assert control.cmd("launcher", cursor, "open")["launcher"]["windows"] == []
    assert control.cmd("type", cursor, text=text)["ok"]
    return control.cmd("launcher", cursor)["launcher"]


def shortcut_keys(menu):
    assert menu["kind"] == "shortcuts" and not menu["windows"] and not menu["results"]
    assert menu["run_row"] == -1 and not menu["runs"]
    return {r["action"]: r["keys"] for r in menu["shortcuts"]}


def find_shortcuts(s, cursor, query, by=None):
    found = find_rows(s, cursor, query, by)
    assert found["query"] == query and found["results"][0] == "Shortcuts", found
    assert (by or s).cmd("key", cursor, "Return")["ok"]
    return (by or s).cmd("launcher", cursor)["launcher"]


def in_picture(one, title):
    """Where that window is in somebody's picture, in points of theirs."""
    w = next(w for w in one.see()["windows"] if w.get("title") == title)
    return w["x"], w["y"], w["width"], w["height"]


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
