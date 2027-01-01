"""tools/qoo-spice: the pointer and the clipboard of the window that shows a virtual machine. (Whether the screen
follows that window is up to QEMU and SPICE, and needs a real one.)"""
import contextlib
import io
import itertools
import json
import os
import queue
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types

from support import ROOT, Session, Told, qooctl, read, stopped, titled, wait_for
from cases.cliplink import LOCAL, copy, hands

MOUSE, MONITORS, REPLY, CLIPBOARD, ANNOUNCE, GRAB, REQUEST, RELEASE, GONE, LARGEST = 1, 2, 3, 4, 6, 7, 8, 9, 13, 14
NONE, TEXT, PNG, BMP, TIFF = 0, 1, 2, 3, 4
CAN = sum(1 << bit for bit in (0, 1, 2, 5, 6, 10, 17))  # (what spice-gtk says of itself, more or less)
OLD = sum(1 << bit for bit in (0, 1, 2, 5))  # (one clipboard, and grabs without a number)
START = """
import fcntl, os, sys
port, tablet = (fcntl.fcntl(int(fd), fcntl.F_DUPFD, 10) for fd in sys.argv[1:3])
os.dup2(port, 3), os.dup2(tablet, 4)
os.environ.update(LISTEN_PID=str(os.getpid()), LISTEN_FDS="2", LISTEN_FDNAMES="port:tablet")
os.execv(sys.executable, [sys.executable, "-I", sys.argv[3]])
"""


class Mac:
    """The window that shows this machine and the SPICE server in between, and behind them a clipboard that is
    treated as UTM does it on a Mac: whatever is announced it asks for at once, an answer with nothing in it
    clears the clipboard, and so does taking the announcement back. What it announces itself is of one kind. It gives
    what it has when it is asked, and if it has nothing of that kind it says nothing at all."""

    def __init__(self, s, can=CAN, board=None):
        self.s, self.can, self.board = s, can, board  # (board: what is copied: its kind, and the bytes)
        self.lock, self.heard, self.asks, self.greedy = threading.Lock(), queue.Queue(), True, 0
        self.start()

    def start(self):
        self.end, port = socket.socketpair()
        # (No more is on its way than SPICE lets there be: ten pieces.)
        self.end.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 12000)
        self.moves, tablet = os.pipe()
        self.number, self.pieces = 0, []
        self.proc = subprocess.Popen(
            [sys.executable, "-c", START, str(port.fileno()), str(tablet), os.path.join(ROOT, "tools", "qoo-spice")],
            pass_fds=(port.fileno(), tablet), env=self.s.env, stderr=self.s.log)
        port.close(), os.close(tablet)
        self.reader = threading.Thread(target=self.listen, args=(self.end,), daemon=True)
        self.reader.start()
        kind, _ = self.hear()
        assert kind == ANNOUNCE
        assert (1, 0x110, 0) in self.moved()  # (whatever the one before it was holding)
        self.come()

    def come(self):
        self.number = 0
        self.send(ANNOUNCE, struct.pack("<II", 1, self.can))
        kind, data = self.hear()
        assert kind == ANNOUNCE and struct.unpack_from("<I", data)[0] == 0

    def close(self):
        self.end.shutdown(socket.SHUT_RDWR)
        self.proc.terminate()
        self.proc.wait()
        self.reader.join()
        self.end.close(), os.close(self.moves)

    # what is said

    def send(self, kind, data, whose=1):
        message = struct.pack("<IIQI", 1, kind, 0, len(data)) + data
        for at in range(0, len(message), 2048):
            piece = message[at:at + 2048]
            with self.lock:
                self.end.sendall(struct.pack("<II", whose, len(piece)) + piece)

    def about(self, kind, data):
        self.send(kind, (bytes(4) if self.can >> 6 & 1 else b"") + data)

    def grab(self, *kinds):
        number = b""
        if self.can >> 17 & 1:
            number = struct.pack("<I", self.number)
            self.number += 1
        self.about(GRAB, number + struct.pack(f"<{len(kinds)}I", *kinds))

    def copy(self, data, kind=TEXT):
        """Somebody copies that there."""
        self.board = (kind, data) if data else None
        self.grab(kind)

    # what is heard

    def exactly(self, end, size):
        data = b""
        while len(data) < size:
            more = end.recv(size - len(data))
            if not more:
                raise EOFError
            data += more
        return data

    def listen(self, end):
        """What the server does with it (it hangs up on whoever cuts messages in another way), and UTM."""
        try:
            while True:
                whose, size = struct.unpack("<II", self.exactly(end, 8))
                assert whose == 1 and size <= 2048, (whose, size)
                piece = self.exactly(end, size)
                assert self.pieces or size >= 20, size
                self.pieces.append(piece)
                kind, length = struct.unpack("<IQI", self.pieces[0][4:20])[::2]
                come = sum(map(len, self.pieces)) - 20
                assert come <= length, (come, length)
                if come == length:
                    data, self.pieces = b"".join(self.pieces)[20:], []
                    self.message(kind, data)
        except (EOFError, OSError):
            pass
        except AssertionError as e:
            self.heard.put(("wrong", e))

    def message(self, kind, data):
        if kind in (CLIPBOARD, GRAB, REQUEST, RELEASE) and self.can >> 6 & 1:
            assert data[:4] == bytes(4)
            data = data[4:]
        if kind == GRAB:
            if self.can >> 17 & 1:
                if struct.unpack_from("<I", data)[0] != self.number:
                    return
                self.number, data = self.number + 1, data[4:]
            for one in struct.unpack(f"<{len(data) // 4}I", data) if self.asks else ():
                self.about(REQUEST, struct.pack("<I", one))
        elif kind == REQUEST:
            wanted = struct.unpack("<I", data)[0]
            if self.board and self.board[0] == wanted:
                # (From a thread of its own: this one has to go on reading.)
                threading.Thread(target=self.about, args=(CLIPBOARD, data + self.board[1]), daemon=True).start()
        elif kind == CLIPBOARD:
            kind_of, data = struct.unpack_from("<I", data)[0], data[4:]
            self.board = (kind_of, data) if kind_of and data else None
        elif kind == RELEASE:
            self.board = None
        self.heard.put((kind, data))

    def hear(self, wait=5):
        """The next message. None: nothing comes."""
        try:
            told = self.heard.get(timeout=wait)
        except queue.Empty:
            return None
        assert told[0] != "wrong", told
        return told

    def quiet(self, wait=0.4):
        told = self.hear(wait)
        assert told is None, (told[0], told[1][:80])

    def rest(self):
        """Hear all there is, whatever it is."""
        while self.hear(0.3):
            pass

    def gets(self, data, kind=TEXT):
        """That is announced, asked for, and on the clipboard there; and nothing else is said."""
        got = self.hear()
        assert got == (GRAB, struct.pack("<I", kind)), (got and got[0], got and got[1][:80])
        got = self.hear()
        assert got == (CLIPBOARD, data), (got and got[0], got and got[1][:80])
        assert self.board == (kind, data)

    def point(self, x, y, held=0):
        self.send(MOUSE, struct.pack("<IIIB", x, y, held, 0), whose=2)

    def moved(self):
        """What the tablet says next: (kind, which, value), as far as the end of that event."""
        events = []
        while not events or events[-1] != (0, 0, 0):
            events.append(struct.unpack("@llHHi", os.read(self.moves, 24))[2:])
        return events[:-1]

    def size(self):
        """How big a screen it takes this one for: the tablet moves, and how far depends on that."""
        self.step = not getattr(self, "step", False)
        x, y = 400 + self.step, 300 + self.step
        self.point(x, y)
        at = {which: value for kind, which, value in self.moved() if kind == 3}
        return round((x + 0.5) * 65536 / at[0]), round((y + 0.5) * 65536 / at[1])

    def asks_for(self, width, height):
        """The window has another size now, and would like a screen to match."""
        self.send(MONITORS, struct.pack("<IIIIIii", 1, 0, height, width, 32, 0, 0))
        assert self.hear() == (REPLY, struct.pack("<II", MONITORS, 1))


class Other:
    """What else there may be at such a socket. It says to each word what it has for it, or else nothing at all, and
    keeps what it was told on each line."""

    def __init__(self, where, name, **says):
        self.says, self.told, self.lines = says, [], []
        self.door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.door.bind(os.path.join(where, f"qoo-{name}.sock"))
        self.door.listen()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        with contextlib.suppress(OSError):
            while True:
                line, told = self.door.accept()[0], []
                self.lines.append(line), self.told.append(told)
                threading.Thread(target=self.listen, args=(line, told), daemon=True).start()

    def listen(self, line, told):
        with contextlib.suppress(OSError), line.makefile("r") as words:
            for word in words:
                told.append(word.rstrip("\n"))
                answer = self.says.get(told[-1].split()[0].replace("-", "_"))
                if answer:
                    line.sendall(answer.encode())

    def close(self):
        os.unlink(self.door.getsockname())
        for one in (self.door, *self.lines):
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()


def outputs(width, height):
    """What a qoo says that is asked for its screens (a part of it)."""
    return json.dumps({"ok": True, "outputs": [
        {"name": "Virtual-1", "enabled": True, "virtual": False, "mode": {"width": width, "height": height}}]}) + "\n"


def moving(mac, size, seconds=1.3):
    """The pointer moves all that time, is never late, and where it belongs on a screen of that size. (One may be late:
    this machine has other things to do.)"""
    late, until = [], time.monotonic() + seconds
    while time.monotonic() < until:
        began = time.monotonic()
        took = mac.size()
        late.append(time.monotonic() - began)
        assert took == size, took
        time.sleep(0.01)
    late.sort()
    print(f"  {len(late)} movements, the slowest after {late[-1] * 1000:.1f} and {late[-2] * 1000:.1f} ms")
    assert late[-2] < 0.15, late[-3:]


def on(s, cursor=1):
    return s.q.cmd("clip", cursor).get("text")


def saved(s, app, window, type="text/plain"):
    """What an app gets that pastes it, all of it."""
    path = os.path.join(s.dir, "saved")
    app.do("save", window, type, path)
    with open(path, "rb") as f:
        return f.read()


def offered(app, *types):
    """An app hears of what comes, later than who has copied it."""
    at = [line.removeprefix("offered ") for line in app.said() if line.startswith("offered ")]
    return at[-len(types):] == list(types)


def test_one_clipboard_with_a_mac(s):
    """What is copied on one side is pasted on the other, the same to the byte. Nothing is asked for before
    somebody pastes it, nothing comes back to where it is from, and the clipboard there is never cleared."""
    wires = hands(s)
    app = Told(s, 1)
    app.new("one")
    s.cmd("focus", 1, titled(s, "one")["id"])
    mac = Mac(s, board=(TEXT, b"from before"))
    # What it had before is never announced. It is there all the same for who has nothing yet.
    wait_for(lambda: on(s) == "from before", "what was there already")
    assert mac.hear() == (REQUEST, struct.pack("<I", TEXT))
    mac.rest()

    words = "Grüße, 中文 🙂👩‍👩‍👧\nzwei\r\ndrei\n\n\ttab  "
    mac.copy(words.encode())
    mac.quiet()  # (nobody has pasted)
    s.cmd("key", 1, "a")
    assert saved(s, app, "one") == words.encode()
    assert mac.hear() == (REQUEST, struct.pack("<I", TEXT))
    assert saved(s, app, "one", "UTF8_STRING") == words.encode()
    mac.hear()
    mac.quiet()

    words = "Zurück: 🙂 文\nzwei\n"
    s.cmd("clip", 1, "set", text=words)
    mac.gets(words.encode())
    s.cmd("clip", 1, "set", text=words)  # (a copy is a copy, also of the same)
    mac.gets(words.encode())
    copy(s, 1, app, "one", "from-an-app")
    mac.gets(b"from-an-app")
    copy(s, 1, app, "one", "with-an-end", "text/plain", "nul")  # (as some count it in)
    mac.gets(b"with-an-end")
    for how in ("nothing", "inside"):  # (that is no text)
        if how == "nothing":
            s.cmd("clip", 1, "set", text="")
        else:
            copy(s, 1, app, "one", "broken", "text/plain", "inside")
        mac.quiet()
        assert mac.board == (TEXT, b"with-an-end")

    # Many in a row: the last one counts, on either side.
    for n in range(60):
        s.cmd("clip", 1, "set", text=f"copy {n}")
    wait_for(lambda: mac.board == (TEXT, b"copy 59"), "the last one")
    mac.rest()
    assert mac.board == (TEXT, b"copy 59")
    for n in range(60):
        mac.copy(b"there %d" % n)
    wait_for(lambda: on(s) == "there 59", "the last one from there")
    mac.rest()

    # A file from the Finder comes as something nobody here can use: there is nothing to paste then.
    mac.copy(b"file:///.file/id=1.2", BMP)
    wait_for(lambda: on(s) is None, "the text to be gone")
    mac.copy(b"text again")
    wait_for(lambda: on(s) == "text again", "text")
    mac.rest()
    # It says that there is text and never gives it (as if it was emptied). Who waits for that gets what comes next.
    mac.board = None
    mac.grab(TEXT)
    s.cmd("key", 1, "a")
    got = []
    waiting = threading.Thread(target=lambda: got.append(saved(s, app, "one")))
    waiting.start()
    assert mac.hear() == (REQUEST, struct.pack("<I", TEXT))
    mac.copy(b"after nothing")
    waiting.join()
    assert got == [b"after nothing"], got
    mac.rest()
    # Both at the same time: the Mac's is announced with the number that this one has just used.
    mac.asks = False
    s.cmd("clip", 1, "set", text="here")
    assert mac.hear() == (GRAB, struct.pack("<I", TEXT))
    mac.number -= 1
    mac.copy(b"there")
    wait_for(lambda: on(s) == "there", "the other end's to count")
    mac.rest()
    mac.about(REQUEST, struct.pack("<I", TEXT))  # (late, for ours: an old text would replace the new one there)
    mac.quiet()
    mac.close()
    wait_for(lambda: on(s) is None, "it to go with the line")

    # A window that knows of one clipboard only, and does not count.
    mac = Mac(s, can=OLD)
    mac.copy(b"plain")
    wait_for(lambda: on(s) == "plain", "a simple one")
    mac.rest()
    s.cmd("clip", 1, "set", text="simple")
    mac.gets(b"simple")
    mac.close()
    # And one that has none: everybody keeps theirs.
    mac = Mac(s, can=CAN & ~(1 << 5))
    s.cmd("clip", 1, "set", text="by itself")
    mac.quiet()
    assert on(s) == "by itself"
    mac.close()
    for wire in wires:
        wire.line.close()
    s.alive()


test_one_clipboard_with_a_mac.env = LOCAL


def test_pictures_with_a_mac(s):
    """A picture of the screen goes there, and one from there can be pasted, also one that is a TIFF."""
    from PIL import Image
    wires = hands(s)
    app = Told(s, 1)
    app.new("one")
    s.cmd("focus", 1, titled(s, "one")["id"])
    mac = Mac(s)
    s.cmd("screenshot", 1, "whole")
    wait_for(lambda: mac.board and mac.board[0] == PNG, "the picture")
    assert Image.open(io.BytesIO(mac.board[1])).size == (1600, 900)
    mac.rest()

    picture = Image.effect_noise((300, 200), 60).convert("RGB")
    for name, kind in (("PNG", PNG), ("TIFF", TIFF)):
        file = io.BytesIO()
        picture.save(file, name)
        mac.copy(b"some text")
        mac.copy(file.getvalue(), kind)
        s.cmd("key", 1, "a")
        wait_for(lambda: offered(app, "image/png"), "it to be offered")
        got = saved(s, app, "one", "image/png")
        assert kind == TIFF or got == file.getvalue()
        assert got.startswith(b"\x89PNG") and Image.open(io.BytesIO(got)).tobytes() == picture.tobytes()
        assert mac.hear() == (REQUEST, struct.pack("<I", kind))
        assert on(s) is None  # (it has no text)
        copy(s, 1, app, "one", "between")
        mac.gets(b"between")
    # A TIFF that is none comes to nothing, and to an end.
    mac.copy(b"II*\0 and then nothing of the kind", TIFF)
    s.cmd("key", 1, "a")
    wait_for(lambda: offered(app, "image/png"), "it to be offered")
    assert saved(s, app, "one", "image/png") == b""
    assert mac.proc.poll() is None
    mac.close()
    for wire in wires:
        wire.line.close()
    s.alive()


test_pictures_with_a_mac.env = LOCAL


def test_the_pointer_goes_on_while_much_is_pasted(s):
    """Twenty megabytes each way, and every movement of the pointer meanwhile arrives at once. What is too large is
    left out, and somebody who asks and does not take it holds nothing up."""
    wires = hands(s)
    app = Told(s, 1)
    app.new("one")
    window = titled(s, "one")["id"]
    s.cmd("focus", 1, window)
    mac = Mac(s)
    late, going, count = [], threading.Event(), itertools.count(1)

    def move():
        while not going.is_set():
            n = next(count)
            began = time.monotonic()
            mac.point(100 + n % 500, 100 + n % 300, n % 2 << 1)
            assert (1, 0x110, n % 2) in mac.moved()
            late.append(time.monotonic() - began)
            time.sleep(0.004)

    def while_moving(what):
        late.clear(), going.clear()
        hand = threading.Thread(target=move)
        hand.start()
        try:
            began = time.monotonic()
            what()
            took = time.monotonic() - began
        finally:
            going.set()
            hand.join()
        late.sort()
        print(f"  {len(late)} movements in {took:.2f} s, the slowest after {late[-1] * 1000:.1f} ms, "
              f"the middle one after {late[len(late) // 2] * 1000:.2f} ms")
        assert len(late) > 10 and late[int(len(late) * 0.98)] < 0.1 and late[-1] < 0.5, late[-5:]

    text = b"".join(b"%07d\n" % n for n in range(20 << 17))
    mac.copy(text)
    s.cmd("key", 1, "a")
    wait_for(lambda: offered(app, "text/plain") or "offered text/plain" in app.said(), "it to be offered")

    def paste():
        assert saved(s, app, "one") == text

    while_moving(paste)
    assert mac.hear() == (REQUEST, struct.pack("<I", TEXT))

    def there():
        s.cmd("key", 1, "ctrl+c")
        app.do("copy", "one", str(20 << 20), "text/plain", "many")
        wait_for(lambda: mac.board and mac.board[1] == b"x" * (20 << 20), "all of it", 30)

    while_moving(there)
    mac.rest()
    # Asked for it five times at once it says it once, or once more; and only what it has begun with if there is
    # something newer there.
    for newer in (False, True):
        for _ in range(5):
            mac.about(REQUEST, struct.pack("<I", TEXT))
        if newer:
            mac.grab(TEXT)
        # A size of zero changes nothing. Its reply follows the answers already
        # started, even when the grab cancelled every other one. Wait for it
        # before checking for silence so a late answer cannot enter the next batch.
        mac.send(MONITORS, bytes(28))
        answers = 0
        while (told := mac.hear()) and told[0] == CLIPBOARD:
            answers += 1
        assert told == (REPLY, struct.pack("<II", MONITORS, 1)), told and told[0]
        mac.quiet(1)
        assert answers <= 1 if newer else 1 <= answers <= 2, answers

    # The other end takes only so much. What is more stays here, and what it has it keeps.
    mac.send(LARGEST, struct.pack("<i", 1 << 20))
    mac.asks_for(0, 0)  # the limit has reached the other end
    start = len(read(s.log.name))
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "one", str(3 << 20), "text/plain", "many")
    wait_for(lambda: "too large for the other end" in read(s.log.name)[start:], "the large copy to be refused")
    mac.quiet(1)
    assert len(mac.board[1]) == 20 << 20
    copy(s, 1, app, "one", "small")
    mac.gets(b"small")

    # Somebody pastes and takes nothing; an app copies and gives nothing. Everybody else goes on.
    mac.copy(text)
    wait_for(lambda: s.q.cmd("clip", 1).get("error"), "that to be there")  # (too much for `clip`, which hangs up)
    window_of = titled(s, "one")["id"]
    assert window_of == window
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "one", "never", "text/plain", "stall")
    copy(s, 1, app, "one", "after-it")
    while mac.board != (TEXT, b"after-it"):
        assert mac.hear(5), mac.board[1][:80]
    mac.close()
    for wire in wires:
        wire.line.close()
    s.alive()


test_the_pointer_goes_on_while_much_is_pasted.env = LOCAL


def test_the_line_to_the_mac_comes_back(s):
    """The window is closed and there is another; this program ends and is started again; it is turned off and on.
    What it is for goes on each time, and nothing that belongs to who has left stays."""
    wires = hands(s)
    mac = Mac(s)
    mac.copy(b"one")
    wait_for(lambda: on(s) == "one", "the first")
    mac.rest()
    # Its window goes in the middle of what it was giving, and takes along what it had.
    message = struct.pack("<IIQI", 1, CLIPBOARD, 0, 5000) + bytes(1000)
    with mac.lock:
        mac.end.sendall(struct.pack("<II", 1, len(message)) + message)
    mac.send(GONE, b"", whose=2)
    wait_for(lambda: on(s) is None, "it to be gone")
    s.cmd("clip", 1, "set", text="nobody there")
    mac.quiet()
    mac.come()
    mac.quiet()  # (what was copied before it was here is not for it)
    s.cmd("clip", 1, "set", text="two")
    mac.gets(b"two")
    mac.copy(b"three")
    wait_for(lambda: on(s) == "three", "the other way")
    mac.close()
    mac = Mac(s, board=(TEXT, b"four"))
    wait_for(lambda: on(s) == "four", "a new one")
    mac.rest()
    # Turned off, and on again.
    s.cmd("set", "share_clipboard", "off")
    wait_for(lambda: on(s) is None, "it to be taken back")
    s.cmd("clip", 1, "set", text="here")
    mac.copy(b"there")
    mac.quiet()
    assert on(s) == "here"
    s.cmd("set", "share_clipboard", "on")
    mac.quiet()
    s.cmd("clip", 1, "set", text="five")
    mac.gets(b"five")
    # The pointer never minded.
    mac.point(300, 200, 1 << 1)
    assert (1, 0x110, 1) in mac.moved()
    mac.send(GONE, b"", whose=2)
    assert mac.moved() == [(1, 0x110, 0)]  # (nobody holds a button who is not there)
    mac.close()
    for wire in wires:
        wire.line.close()
    s.alive()

    # qoo itself ends and is started again. What was copied before is still there to paste.
    where = {**LOCAL, "XDG_RUNTIME_DIR": tempfile.mkdtemp(prefix="qoo-spice-")}
    mac = None
    for text in ("before", "after"):
        again = Session(f"{s.name}-{text}", env=where)
        try:
            wires = hands(again)
            mac = mac or Mac(again, board=(TEXT, b"at first"))
            wait_for(lambda: on(again) == ("at first" if text == "before" else "before"), "what there was")
            again.cmd("clip", 1, "set", text=text)
            wait_for(lambda: mac.board == (TEXT, text.encode()), "it to be there")
            for wire in wires:
                wire.line.close()
        finally:
            again.close()
    mac.close()


test_the_line_to_the_mac_comes_back.env = LOCAL


def test_an_old_qoo_spice_says_so(s):
    """What runs is a copy that belongs to root. When qoo has a newer one, whoever is there is told how to have it,
    once; and not while it is the same."""
    home = tempfile.mkdtemp(prefix="qoo-spice-")
    source = os.path.join(home, "qoo", "tools", "qoo-spice")
    os.makedirs(os.path.dirname(source))
    shutil.copy(os.path.join(ROOT, "tools", "qoo-spice"), source)
    where = {**LOCAL, "XDG_RUNTIME_DIR": home, "HOME": home, "QOO_SPICE_FROM": source}
    mac = None
    for n, told in enumerate((0, 1, 0)):
        if n == 1:
            with open(source, "a", encoding="utf-8") as f:
                f.write("# (and more)\n")
        again = Session(f"{s.name}-{n}", env=where)
        try:
            wires = hands(again)
            mac = mac or Mac(again, board=(TEXT, b"0"))
            wait_for(lambda: on(again) is not None, "one clipboard with it")
            time.sleep(0.3)
            notes = [(i["summary"], i["body"]) for i in again.cmd("notifications")["notifications"]]
            assert len(notes) == told, notes
            if told:
                assert "still the old one" in notes[0][0], notes
                assert notes[0][1].endswith("In a terminal:\nsudo ~/qoo/scripts/install-spice"), notes
                again.screenshot("old")
            for wire in wires:
                wire.line.close()
        finally:
            again.close()
    mac.close()


test_an_old_qoo_spice_says_so.env = LOCAL


def test_the_pointer_and_the_size_of_the_screen(s):
    """The window says where the pointer is in pixels. How many there are it is told by qoo, and again when that
    changes: with the clipboard turned off as well. It waits for qoo never, and without one it goes by what the
    window has asked for."""
    wires = hands(s)
    mac = Mac(s)
    wait_for(lambda: mac.size() == (1600, 900), "qoo's size")
    s.cmd("output", "HEADLESS-1", "mode", "1280x800")
    wait_for(lambda: mac.size() == (1280, 800), "the next one")
    s.cmd("output", "HEADLESS-1", "scale", "2", "transform", "90")
    moving(mac, (1280, 800), 0.3)
    s.cmd("set", "share_clipboard", "off")
    s.cmd("output", "HEADLESS-1", "scale", "1", "transform", "normal", "mode", "1440x900")
    wait_for(lambda: mac.size() == (1440, 900), "the one after that")
    mac.asks_for(1000, 600)  # (it was asked for, and qoo has not done it)
    moving(mac, (1440, 900), 0.3)
    with stopped(s.proc.pid):
        moving(mac, (1440, 900))
    mac.close()
    for wire in wires:
        wire.line.close()
    s.alive()

    where = {**LOCAL, "XDG_RUNTIME_DIR": tempfile.mkdtemp(prefix="qoo-spice-")}
    mac = None
    for n, size in enumerate(((1600, 900), (1280, 720))):
        again = Session(f"{s.name}-{n}", env={**where, "QOO_HEADLESS_SIZE": f"{size[0]}x{size[1]}"})
        try:
            if not mac:
                mac = Mac(again)
                mac.asks_for(1000, 600)
                moving(mac, (1000, 600), 0.3)  # (it is no virtual machine yet, and says no)
            wires = hands(again)
            wait_for(lambda: mac.size() == size, "this qoo's")
            for wire in wires:
                wire.line.close()
        finally:
            again.close()
        wait_for(lambda: mac.size() == (1000, 600), "what was asked for, without one")
    mac.close()


test_the_pointer_and_the_size_of_the_screen.env = LOCAL


def test_a_qoo_in_a_window_of_this_one(s):
    """Somebody runs a second qoo in a window. Its screen is that window, and no business of the pointer's."""
    from run import OUT
    inner = os.path.join(s.runtime, "qoo-wayland-1.sock")
    binary = os.environ.get("QOO_BIN", os.path.join(ROOT, "build", "qoo"))
    with open(os.path.join(OUT, f"{s.name}-inner.log"), "w") as log:
        nested = subprocess.Popen([binary], env={**s.env, "WLR_BACKENDS": "wayland", "HOME": tempfile.mkdtemp()},
                                  stdout=log, stderr=log)
    try:
        wait_for(lambda: os.path.exists(inner) and s.windows(), "the other one")
        q = qooctl.Qoo(inner)
        screen = wait_for(lambda: q.cmd("outputs")["outputs"], "its screen")[0]
        size = screen["mode"]["width"], screen["mode"]["height"]
        assert not screen["virtual"] and size != (1600, 900), screen
        assert "not in a window of another computer" in q.cmd("clip-link")["error"]
        wires = hands(s)
        mac = Mac(s)
        wait_for(lambda: mac.size() == (1600, 900), "the size of this one")
        moving(mac, (1600, 900))
        s.cmd("output", "HEADLESS-1", "mode", "1280x800")
        wait_for(lambda: mac.size() == (1280, 800), "the next size")
        moving(mac, (1280, 800), 0.7)
        mac.close()
        for wire in wires:
            wire.line.close()
        q.file.close(), q.sock.close()
    finally:
        nested.terminate()
        nested.wait()
    s.alive()


test_a_qoo_in_a_window_of_this_one.env = LOCAL


def test_one_line_to_qoo(s):
    """Nobody is asked for anything while the pointer moves. There is one line, to the qoo that takes it, and it says
    how big the screen is. One that says no is asked nothing else, and one that hangs keeps nobody from the next."""
    where = tempfile.mkdtemp(prefix="qoo-spice-")
    here = types.SimpleNamespace(env={**s.env, "XDG_RUNTIME_DIR": where}, log=s.log)
    no = '{"ok":false,"error":"this machine is not in a window of another computer"}\n'
    hangs = Other(where, "a")
    inner = Other(where, "b", clip_link=no, outputs=outputs(640, 480))
    qoo = Other(where, "c", clip_link='{"ok":true}\n{"screen":[1600,900]}\n{"shares":false}\n', outputs=outputs(800, 600))
    mac = Mac(here)
    mac.asks_for(1000, 600)
    wait_for(lambda: mac.size() == (1600, 900), "the line")
    line = ["clip-link", "take text/plain image/png"]
    moving(mac, (1600, 900), 3)
    assert qoo.told == [line], qoo.told
    assert all(told == line for told in inner.told + hangs.told), (inner.told, hangs.told)
    for said, size in (("[1280,800]", (1280, 800)), ("null", (1000, 600)), ("[1440,900]", (1440, 900))):
        qoo.lines[0].sendall(f'{{"screen":{said}}}\n'.encode())
        wait_for(lambda: mac.size() == size, said)
    assert len(qoo.told) == 1, qoo.told
    hangs.close(), inner.close(), qoo.close()
    wait_for(lambda: mac.size() == (1000, 600), "it to do without")

    # One from before this, which runs until it is started again, says nothing of the size. That one is asked,
    # and nobody else; and nobody waits for what it says.
    inner = Other(where, "b", clip_link=no, outputs=outputs(640, 480))
    qoo = Other(where, "c", clip_link='{"ok":true}\n{"shares":false}\n', outputs=outputs(1600, 900))
    wait_for(lambda: mac.size() == (1600, 900), "what it answers")
    qoo.lines[0].sendall(b'{"shares":true}\n')  # (somebody changes that)
    qoo.says["outputs"] = outputs(1280, 800)
    wait_for(lambda: mac.size() == (1280, 800), "what it answers next")
    moving(mac, (1280, 800))
    qoo.says["outputs"] = outputs(1440, 900)
    time.sleep(1.3)  # (the hand rests meanwhile, and then the first movement is right)
    assert mac.size() == (1440, 900)
    qoo.says["outputs"] = None
    moving(mac, (1440, 900))
    assert {tuple(told) for told in qoo.told[1:]} == {("outputs",)}, qoo.told
    assert all(told == line for told in inner.told), inner.told
    inner.close(), qoo.close()
    wait_for(lambda: mac.size() == (1000, 600), "it to do without")

    # And one from before there was such a line. Of two of them it is the first, and none as soon as one has the line.
    never = '{"ok":false,"error":"unknown command"}\n'
    qoo = Other(where, "a", clip_link=never, outputs=outputs(1600, 900))
    wait_for(lambda: mac.size() == (1600, 900), "what it answers")
    inner = Other(where, "b", clip_link=never, outputs=outputs(640, 480))
    moving(mac, (1600, 900))
    assert inner.told and all(told == line for told in inner.told), inner.told
    qoo.says["outputs"] = outputs(1280, 800)
    wait_for(lambda: mac.size() == (1280, 800), "what it answers next")
    qoo.close()
    newer = Other(where, "a", clip_link='{"ok":true}\n{"screen":[1440,900]}\n{"shares":false}\n')
    wait_for(lambda: mac.size() == (1440, 900), "the one that says so")
    asked = len(newer.told), len(inner.told)
    moving(mac, (1440, 900))
    assert (len(newer.told), len(inner.told)) == asked and newer.told[-1] == line, (newer.told, inner.told)
    newer.close(), inner.close()
    wait_for(lambda: mac.size() == (1000, 600), "it to do without")
    mac.close()
    s.alive()
