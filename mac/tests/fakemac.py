"""A pretend Mac for the tests of qoo-mac.

It speaks the wire of ../README.md through a Unix socket. Its windows are
drawings: the colour is the app's, and what is typed is written on them. All
that it is told is kept in `heard`, in order, for a test to look at.
"""
import math
import os
import socket
import struct
import threading
import time

from PIL import Image, ImageDraw, ImageFont

import h264

HELLO, BYE, STATUS, APP, APP_ICON, APP_GONE = 0x001, 0x002, 0x003, 0x010, 0x011, 0x012
WINDOW, WINDOW_GONE, PICTURE, ASK, POINTER = 0x020, 0x021, 0x022, 0x023, 0x024
NOTICE, RESULT, PONG, CARET = 0x025, 0x026, 0x050, 0x8020
HANDOFF_STATE, MATCH = 0x8021, 0x8022
HANDOFF = 1  # a feature, in both HELLOs: "handoff-v1"
UNAVAILABLE, AVAILABLE, PENDING, IN_USE = range(4)  # the states of that
CLIP, CLIP_GET = 0x030, 0x031
NOTHING, TEXT, THERE = range(3)  # what can be pasted
PASSED_ON, NO_TURN, OLD_PICTURE, UNSUPPORTED, DROPPED = range(5)
MOVE, MINIMIZE, FULLSCREEN, LEAVE_FULLSCREEN, ZOOM = 1, 2, 3, 4, 5
PLAIN, DIALOG, MENU, POPOVER, TOOLTIP, PANEL = range(6)
RESIZE, CLOSE, CAN_MINIMIZE, ONLY_SHOWN = 1, 2, 4, 8
PART = 64 * 1024
MAGIC = 0x514d4143

_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)


def string(text):
    data = text.encode()
    return struct.pack("!H", len(data)) + data


class Reader:
    """A body being read from the front."""

    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, form):
        values = struct.unpack_from("!" + form, self.data, self.at)
        self.at += struct.calcsize("!" + form)
        return values if len(values) > 1 else values[0]

    def string(self):
        size = self.take("H")
        self.at += size
        return self.data[self.at - size:self.at].decode()

    def rest(self):
        start, self.at = self.at, len(self.data)
        return self.data[start:].decode()


# What the viewer can say: the name, and the fields after "cursor" and "who".
_PLACE = ("x", "f"), ("y", "f"), ("geometry", "I"), ("held", "B")
_SEQUENCE = ("sequence", "I")
_VIEWER = {
    0x102: ("bye", False, [("reason", "B"), ("text", "str")]),
    0x110: ("show", False, [("on", "B")]),
    0x111: ("open", False, []),
    0x112: ("icon", False, []),
    0x120: ("size", False, [("serial", "I"), ("w", "f"), ("h", "f"), ("scale", "f")]),
    0x121: ("close", False, []),
    0x122: ("shown", False, [("number", "I"), ("usec", "I")]),
    0x123: ("dismiss", False, []),
    0x124: ("redraw", False, []),
    0x125: ("live", False, [("on", "B")]),
    0x130: ("focus", True, [("on", "B")]),
    0x131: ("motion", True, _PLACE),
    0x132: ("button", True, [_SEQUENCE, *_PLACE, ("button", "B"), ("down", "B")]),
    0x133: ("scroll", True, [_SEQUENCE, *_PLACE, ("dx", "f"), ("dy", "f"), ("finger", "B"), ("end", "B")]),
    0x134: ("key", True, [_SEQUENCE, ("key", "H"), ("letter", "I"), ("down", "B"), ("repeat", "B"), ("held", "B"), ("text", "str")]),
    0x135: ("leave", True, []),
    0x140: ("clip", False, [("serial", "I"), ("what", "B"), ("instance", "I"), ("copy", "I")]),
    0x142: ("clip_data", False, [("serial", "I"), ("result", "B"), ("text", "rest")]),
    0x150: ("ping", False, [("value", "Q")]),
    0x8136: ("handoff", True, [_SEQUENCE, ("revision", "I"), ("geometry", "I"), ("number", "I"), ("x", "f"), ("y", "f")]),
}
_WHERE = [("output", "I"), ("geometry", "I"), *((name, "f") for name in (
    "x", "y", "w", "h", "output_w", "output_h", "output_scale"))]


def parse(kind, id, body):
    """One message of the viewer's as a dict; it has to fit to the byte."""
    r = Reader(body)
    if kind == 0x8126:  # (the one with two lengths)
        m = {"name": "place", "id": id, "at": time.monotonic()}
        m["revision"], m["valid"] = r.take("IB")
        for field, form in _WHERE if m["valid"] else []:
            m[field] = r.take(form)
        assert m["valid"] < 2 and len(body) == (41 if m["valid"] else 5), f"{m}: {len(body)} bytes"
        assert id and m["revision"], m
        if m["valid"]:
            assert m["output"] and m["geometry"], m
            assert all(math.isfinite(m[k]) for k, form in _WHERE if form == "f"), m
            assert 0 <= m["x"] and m["x"] + m["w"] <= m["output_w"] <= 32768, m
            assert 0 <= m["y"] and m["y"] + m["h"] <= m["output_h"] <= 32768, m
            assert m["w"] >= 1 and m["h"] >= 1 and 0.5 <= m["output_scale"] <= 4, m
        return m
    name, whose, fields = _VIEWER[kind]
    m = {"name": name, "id": id, "at": time.monotonic()}
    if whose:
        m["cursor"], m["who"] = r.take("IB")
    for field, form in fields:
        m[field] = r.string() if form == "str" else r.rest() if form == "rest" else r.take(form)
    assert r.at == len(body), f"{name} has {len(body) - r.at} bytes too many"
    if name == "handoff":
        assert id and m["cursor"] and m["who"] == 1, m
        assert m["sequence"] and m["revision"] and m["geometry"] and m["number"], m
        assert math.isfinite(m["x"]) and math.isfinite(m["y"]) and m["x"] >= 0 and m["y"] >= 0, m
    return m


class Window:
    def __init__(self, mac, id, app, title="", w=400, h=300, color=(250, 250, 250),
                 role=PLAIN, parent=0, x=0, y=0, can=RESIZE | CLOSE | CAN_MINIMIZE,
                 least=(0, 0), most=(0, 0), corner=0, instance=0):
        self.mac, self.id, self.app, self.title = mac, id, app, title
        self.w, self.h, self.color, self.role, self.parent = w, h, color, role, parent
        self.x, self.y, self.can, self.least, self.most = x, y, can, least, most
        self.corner = corner
        self.instance = instance or app * 100
        self.geometry = 1      # goes up with each change of size or scale
        self.lies = None
        self.live = True       # somebody sees it
        self.retired = 0       # pictures up to this one no longer count
        self.text = ""
        self.serial = self.number = 0
        self.scale = 1.0
        self.most_pixels = 16384  # a side of a picture; the encoder takes no more
        self.spare = None      # a colour: for the column and row that make sides even
        self.points = None     # what a picture covers, if not just the window
        self.waiting = 0       # pictures on their way
        self.changed = True    # and one more is due
        self.most_waiting = 0
        self.state = UNAVAILABLE  # of using it on the Mac itself
        self.place = None      # where the viewer says it is on the screen
        self.asked = 0         # for that: the request that has had no answer yet
        self.revision = 0
        self.credited = {}     # picture -> its geometry, as they went out

    def told(self):
        lies = self.w, self.h, self.scale
        self.geometry += self.lies not in (None, lies)
        self.lies = lies
        return struct.pack("!IIIIBB", self.app, self.instance, self.geometry, self.parent,
                           self.role, self.can) + \
            struct.pack("!9f", self.x, self.y, self.w, self.h, *self.least, *self.most,
                        self.corner) + string(self.title)

    def draw(self):
        """(The top left corner is the app's colour, bright; a test can look.)"""
        scale = min(self.scale, self.most_pixels / max(self.w, self.h))
        self.points = None
        if self.spare:
            inside = [math.ceil(v * scale) for v in (self.w, self.h)]
            image = Image.new("RGB", tuple(v + v % 2 for v in inside), self.spare)
            self.points = tuple(v / scale for v in image.size)
            image.paste(self.color, (0, 0, *inside))
            for x in range(40, inside[0] - 40, 2):  # (fine lines: a blur would show)
                image.paste((255, 255, 255), (x, 40, x + 1, 60))
                image.paste((0, 0, 0), (x + 1, 40, x + 2, 60))
            return image
        width, height = (max(16, int(v * scale + 0.5) // 2 * 2) for v in (self.w, self.h))
        image = Image.new("RGB", (width, height), self.color)
        if self.text:
            ImageDraw.Draw(image).text((20, 60), self.text, font=_font, fill=(20, 20, 20))
        return image


class FakeMac:
    def __init__(self, path):
        self.path = path
        self.windows, self.apps, self.heard = {}, {}, []
        self.icons = {}          # app -> PNG
        self.viewers = 0         # how many there have been
        self.shown = set()       # the apps it wants to see; 0: every one
        self.wrong = []          # what the viewer did against the agreement
        self.sequence = 0
        self.answer = PASSED_ON  # to input
        self.capture = 1         # 0: macOS does not let it see windows
        self.input = 1           # 0: macOS does not allow it, 2: only for looking
        self.lock = threading.RLock()
        self.conn = None
        self.hello = None
        self.held_back = False   # True: take SHOWN, but send no pictures
        self.on = {}             # name -> what to do with a message of that name
        self.session = 0         # 1: locked, 2: asleep
        self.refuse = None       # why nobody is let in
        self.clipboard = None    # 1: pasting is switched on; None: it does not say
        self.board = 0, ""       # the pasteboard: how many changes, and what is on it
        self.clips = {}          # instance -> what the viewer says could be pasted
        self.copies = {}         # serial -> its instance, and the count then
        self.wanted = {}         # serial -> who waits for that text
        self.pastes = []         # what came of each Command+V
        self.asks = True         # for the text, by itself, when it needs it
        self.features = HANDOFF  # 0: an older host, that says nothing of any
        self.agreed = False      # the viewer has said it, too
        self.first = False       # True: it says hello before it has read anything
        self.takes = PASSED_ON   # what comes of using a window here; None: the test says it
        self.generation = 0      # of the numbers to compare
        self.listen()

    # -- the tests' side ---------------------------------------------------
    def listen(self):
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        self.server.listen()
        threading.Thread(target=self._serve, args=(self.server,), daemon=True).start()

    def go_away(self):
        """The line breaks, and there is nothing to connect to."""
        self.server.shutdown(socket.SHUT_RDWR)
        self.server.close()
        os.unlink(self.path)
        if self.conn:
            self.conn.shutdown(socket.SHUT_RDWR)

    def renumber(self, by=1000):
        """As after a new start of the host: all has other numbers."""
        with self.lock:
            assert self.conn is None
            self.apps = {id + by: about for id, about in self.apps.items()}
            windows, self.windows = self.windows, {}
            for id, w in windows.items():
                w.id, w.app, w.instance = id + by, w.app + by, w.instance + 100 * by
                w.parent = w.parent and w.parent + by
                self.windows[w.id] = w

    def status(self, session=None):
        with self.lock:
            self.session = self.session if session is None else session
            self._send(STATUS, 0, bytes([self.capture, self.input, self.session, 1]) +
                       (b"" if self.clipboard is None else bytes([self.clipboard])))

    def copy(self, w, text):
        """An app copies something, and nobody but the Mac knows what."""
        with self.lock:
            self.board = self.board[0] + 1, text
            serial = len(self.copies) + 1
            self.copies[serial] = w.instance, self.board[0]
            self._send(CLIP, w.instance, struct.pack("!IB", serial, THERE))

    def want(self, instance, serial, w=None):
        with self.lock:
            self.wanted.setdefault(serial, []).append(w)
            self._send(CLIP_GET, instance, struct.pack("!I", serial))

    def _paste(self, w):
        clip = self.clips.get(w.instance)
        if not clip or clip["what"] == NOTHING:
            self.pastes.append("nothing there")
        elif self.copies.get(clip["copy"]) == (clip["instance"], self.board[0]):
            w.text += self.board[1]
            self.pastes.append("as it is")
        elif clip["what"] == TEXT:
            if self.asks:
                self.want(w.instance, clip["serial"], w)
        else:
            self.pastes.append("no longer there")

    def app(self, id, bundle, name, running=1):
        with self.lock:
            self.apps[id] = bundle, name, running
            self._send(APP, id, string(bundle) + string(name) + bytes([running]))

    def app_gone(self, id):
        with self.lock:
            self.apps.pop(id)
            self.shown.discard(id)
            self._send(APP_GONE, id)

    def window(self, id, app, **about):
        with self.lock:
            w = self.windows[id] = Window(self, id, app, **about)
            self._tell(w)
        return w

    def change(self, w, /, **about):
        with self.lock:
            for key, value in about.items():
                setattr(w, key, value)
            self._tell(w)

    def gone(self, w):
        with self.lock:
            self.windows.pop(w.id, None)
            if self._asked_for(w):
                self._send(WINDOW_GONE, w.id)

    def ask(self, w, what, sequence=0):
        self._send(ASK, w.id, struct.pack("!BI", what, sequence))

    def pointer(self, instance, shape):
        self._send(POINTER, instance, bytes([shape]))

    def drawn_pointer(self, instance, image, hot, scale=1.0):
        """(The image is straight RGBA; the wire has it multiplied.)"""
        data = bytearray(image.tobytes())
        for i in range(0, len(data), 4):
            data[i:i + 3] = bytes(c * data[i + 3] // 255 for c in data[i:i + 3])
        self._send(POINTER, instance, struct.pack("!BHHHHf", 255, *image.size, *hot, scale) + data)

    def caret(self, w, x=0, y=0, height=0, geometry=None):
        self._send(CARET, w.id, struct.pack("!fffI", x, y, height, geometry or w.geometry))

    def handoff(self, w, state, sequence=0):
        """How it is with using this window on the Mac itself. (Off, and not as an answer: what was
        asked for is off, too.)"""
        with self.lock:
            w.state = state
            w.asked = 0 if (state, sequence) == (UNAVAILABLE, 0) else w.asked
            self._send(HANDOFF_STATE, w.id, struct.pack("!BI", state, sequence))

    def result(self, w, sequence, result):
        with self.lock:
            w.asked = 0
            self._send(RESULT, w.id, struct.pack("!IB", sequence, result))

    def match(self, digits, generation=None):
        """A number to compare; without digits, that one is taken back."""
        with self.lock:
            if digits is not None:
                self.generation += generation is None
                for w in self.windows.values():  # (until that is done it has none for that)
                    w.state, w.asked = UNAVAILABLE, 0
            generation = self.generation if generation is None else generation
            self._send(MATCH, 0, struct.pack("!IB", generation, digits is not None) + (digits or "").encode())
            return generation

    def _hand_over(self, w, m):
        """It was asked for, and everything about that is as it should be (see _check)."""
        sequence = w.asked = m["sequence"]
        if self.takes is None:
            return
        self.handoff(w, PENDING, sequence)
        if self.takes == PASSED_ON:
            self.handoff(w, IN_USE, sequence)
        self.result(w, sequence, self.takes)
        if self.takes != PASSED_ON:
            self.handoff(w, AVAILABLE)

    def notice(self, text, id=0, what=1):
        self._send(NOTICE, id, bytes([what]) + string(text))

    def said(self, name, id=None, **like):
        """All messages of one name (about one window, with these values)."""
        return [m for m in list(self.heard) if m["name"] == name and
                (id is None or m["id"] == id) and all(m.get(k) == v for k, v in like.items())]

    def draw(self, w):
        """Something in it changed: send that, or remember to."""
        with self.lock:
            w.changed = True
            if self.conn is None or w.waiting >= 2 or self.held_back or \
                    not w.live or w.id not in self.windows or not self._asked_for(w):
                return
            w.changed = False
            image = w.draw()
            self.picture(w, h264.picture(image, w.number + 1), image.size)

    def picture(self, w, data, size, key=1):
        with self.lock:
            w.number += 1
            w.waiting += 1
            w.most_waiting = max(w.most_waiting, w.waiting)
            w.credited[w.number] = w.geometry
            self._send(PICTURE, w.id, struct.pack(
                "!IIIBBHHffQ", w.number, w.geometry, w.serial, 1, key, *size, *(w.points or (w.w, w.h)),
                time.monotonic_ns() // 1000) + data)

    def _afresh(self, w):
        """What is on its way no longer counts; the window goes out anew."""
        w.retired, w.waiting = w.number, 0
        self.draw(w)

    def raw(self, data):
        with self.lock:
            self.conn.sendall(data)

    def close(self):
        self.server.close()
        if self.conn:
            self.conn.close()
        os.unlink(self.path)

    # -- the wire ------------------------------------------------------------
    def _asked_for(self, w):
        """(A test may put a 0 into `shown`, for a Mac that sends too much.)"""
        return bool(self.shown & {0, w.app})

    def _tell(self, w):
        if self._asked_for(w):
            self._send(WINDOW, w.id, w.told())
            self.draw(w)

    def _send(self, kind, id, body=b""):
        with self.lock:
            if self.conn is None:
                return
            parts = [body[i:i + PART] for i in range(0, len(body), PART)] or [b""]
            for i, part in enumerate(parts):
                more = i < len(parts) - 1
                self.conn.sendall(struct.pack("!IHHI", len(part), kind, more, id) + part)

    def _serve(self, server):
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            try:
                self._talk(conn)
            except (OSError, EOFError):
                pass
            self.conn = None

    def _talk(self, conn):
        stream = conn.makefile("rb")
        between = []

        def message():
            if between:
                return between.pop(0)
            head = stream.read(12)
            if len(head) < 12:
                raise EOFError
            size, kind, flags, id = struct.unpack("!IHHI", head)
            body = stream.read(size)
            while flags:  # (nothing else may be this long)
                assert kind == 0x142, "the viewer sent parts"
                head = stream.read(12)
                size, another, flags, whose = struct.unpack("!IHHI", head)
                part = stream.read(size)
                if (another, whose) == (kind, id):
                    body += part
                else:  # something urgent, in between
                    between.append((another, whose, part))
                    flags = 1
            return kind, id, body

        hello = struct.pack("!IHH", MAGIC, 1, 0) + string("fakemac") + (
            struct.pack("!I", self.features) if self.features else b"")
        hello = struct.pack("!IHHI", len(hello), HELLO, 0, 0) + hello
        if self.first:
            conn.sendall(hello)
        kind, _, body = message()
        r = Reader(body)
        assert kind == 0x101 and r.take("I") == MAGIC, "not a viewer"
        self.hello = {"version": r.take("HH"), "program": r.string(), "screen": r.take("ff"),
                      "scale": r.take("f"), "codecs": [r.take("B") for _ in range(r.take("B"))]}
        self.hello["features"] = r.take("I") if r.at < len(body) else None  # (an older one: nothing)
        assert r.at == len(body), "HELLO goes on"
        with self.lock:
            self.conn = conn
            self.viewers += 1
            self.sequence = 0
            self.shown = set()
            self.clips, self.copies, self.wanted = {}, {}, {}
            self.agreed = bool(self.features & (self.hello["features"] or 0) & HANDOFF)
            self.generation = 0
            if not self.first:
                conn.sendall(hello)
            if self.refuse:
                self._send(BYE, 0, b"\3" + string(self.refuse))
                raise EOFError
            self.status()
            for w in self.windows.values():
                w.live, w.changed = True, True
                w.number = w.retired = w.waiting = w.serial = 0
                w.state, w.place, w.asked, w.revision, w.credited = UNAVAILABLE, None, 0, 0, {}
            for id, about in list(self.apps.items()):
                self.app(id, *about)
        while True:
            try:
                m = parse(*message())
                self._check(m)
            except (AssertionError, KeyError, struct.error, UnicodeDecodeError) as e:
                self.wrong.append(repr(e))
                raise EOFError
            self._hear(m)

    def _check(self, m):
        """The viewer keeps to the agreement too."""
        name, w = m["name"], self.windows.get(m["id"])
        if "sequence" in m:
            assert m["sequence"] == self.sequence + 1, f"{m} after {self.sequence}"
            self.sequence = m["sequence"]
        if "geometry" in m and w:
            assert 1 <= m["geometry"] <= w.geometry, f"{m}, but it is {w.geometry}"
        if name in ("place", "handoff"):
            assert self.agreed, f"{m}, but not both of us know that"
        if name == "place" and w:
            assert m["revision"] == w.revision + 1, f"{m} after {w.revision}"
            w.revision = m["revision"]
            if m["valid"]:
                assert w.live, f"{m}, though nobody sees it"
            else:
                assert w.place, f"{m}, but there was none"
            w.place = m if m["valid"] else None
        if name == "handoff":
            assert w and w.state == AVAILABLE, f"{m} in state {w and w.state}"
            assert not w.asked, f"{m}, but {w.asked} has had no answer"
            assert w.place and m["revision"] == w.revision, f"{m}, but the place is {w.place}"
            assert m["geometry"] == w.place["geometry"], f"{m}, but the place is {w.place}"
            assert w.credited.get(m["number"]) == m["geometry"], f"{m}: {w.credited.get(m['number'])}"
            assert 0 <= m["x"] <= w.place["w"] and 0 <= m["y"] <= w.place["h"], m
        elif w and w.asked and "cursor" in m:
            raise AssertionError(f"{m}, though {w.asked} is not answered")
        if name == "key":
            assert not (m["text"] and m["held"] & 14), f"text in a shortcut: {m}"
            assert not m["text"] or m["down"], f"a release that types: {m}"
        if name in ("show", "open"):
            assert m["id"] in self.apps or (name == "show" and not m["id"]), f"{m}: no such app"
        if name == "clip":
            assert self.clipboard and self.clipboard & 1, f"{m}, but that is off"
            assert m["serial"] == max([0, *(c["serial"] for c in self.clips.values())]) + 1, m
            assert bool(m["copy"]) == bool(m["instance"]) and m["what"] < 3, m
            assert m["what"] != THERE or m["copy"], m
        if name == "clip_data":
            assert self.wanted.get(m["serial"]), f"{m['serial']}: nobody asked, or it came twice"
            assert not m["result"] or not m["text"], m
        if name == "live" and w:
            assert bool(m["on"]) != w.live, f"{m} twice"
        if name == "shown" and w:
            assert m["number"] <= w.number, f"{m}, but there were {w.number}"

    def _hear(self, m):
        name, w = m["name"], self.windows.get(m["id"])
        if name == "ping":
            return self._send(PONG, 0, struct.pack("!Q", m["value"]))
        with self.lock:
            self.heard.append(m)
            if name == "handoff":
                return self._hand_over(w, m)
            if "sequence" in m:
                old = m.get("geometry", w and w.geometry) != (w and w.geometry)
                self._send(RESULT, m["id"], struct.pack(
                    "!IB", m["sequence"], OLD_PICTURE if old and m.get("down", 1) else self.answer))
            if name == "open":
                self.app(m["id"], *self.apps[m["id"]][:2])
            if name == "icon" and m["id"] in self.icons:
                self._send(APP_ICON, m["id"], self.icons[m["id"]])
            if name == "icon" and name in self.on:
                self.on[name](m["id"])
            if name == "open" or (name == "show" and m["on"]):
                self.shown.add(m["id"])
                for other in self.windows.values():
                    if m["id"] in (0, other.app):
                        self._tell(other)
            if name == "open" and name in self.on:
                self.on[name](m["id"])
            if name == "clip":
                self.clips[m["id"]] = m
            if name == "clip_data":
                who = self.wanted[m["serial"]].pop()
                if who:
                    who.text += m["text"]
                self.pastes.append(m["text"] if not m["result"] else m["result"])
            if w and name == "key" and m["down"] and m["held"] & 8:
                if m["letter"] == ord("v") and self.clipboard and self.clipboard & 1:
                    self._paste(w)
            if name in self.on and w:
                self.on[name](w, m)
            elif w and name == "size":
                w.serial, w.scale = m["serial"], m["scale"]
                limit = lambda v, low, high: max(low, min(v, high or v))
                w.w = limit(m["w"], w.least[0], w.most[0])
                w.h = limit(m["h"], w.least[1], w.most[1])
                self._send(WINDOW, w.id, w.told())
                self.draw(w)
            elif w and name == "key" and m["down"]:
                w.text += m["text"]
                self.draw(w)
            elif w and name == "close":
                self.gone(w)
            elif w and name == "dismiss":
                self.gone(w)
            elif w and name == "redraw":
                self._afresh(w)
            elif w and name == "live":
                w.live = bool(m["on"])
                if w.live:
                    self._afresh(w)
            elif w and name == "shown":
                w.waiting = w.number - max(m["number"], w.retired)
                if w.changed:
                    self.draw(w)
