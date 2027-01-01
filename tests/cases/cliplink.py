"""One clipboard with the computer that shows this one in a window: src/cliplink.c."""
import json
import os
import select
import socket
import struct
import threading
import time

from support import (
    Own, Session, Told, click_row, lend, no_admin, plugged, qooctl, refused, sheet, sheet_row, titled, wait_for,
)

LOCAL = {"QOO_TEST_LOCAL_INPUT": "1"}
VM, SPICE = 0x627, 0x716f  # (whoever QEMU says it is from, and what tools/qoo-spice says)
THERE = "from the other computer"


class Far:
    """The program that speaks to the other computer, as qoo has it: tools/qoo-spice is one."""

    def __init__(self, s, take="text/plain image/png", more=""):
        self.s = s
        self.line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.line.connect(s.env["QOO_SOCKET"])
        self.line.sendall(f"clip-link\ntake {take}\n{more}".encode())
        self.left, self.ends = b"", []
        self.answer = self.hear()
        self.screen = self.hear()["screen"] if self.answer["ok"] else None
        self.shares = self.hear()["shares"] if self.answer["ok"] else None

    def say(self, *words):
        self.line.sendall(" ".join(words).encode() + b"\n")

    def hear(self, wait=5):
        """The next thing that qoo says, and with "end" the file descriptor. None: nothing."""
        until = time.monotonic() + wait
        while b"\n" not in self.left:
            if not select.select([self.line], [], [], max(0, until - time.monotonic()))[0]:
                return None
            data, with_it, _, _ = self.line.recvmsg(4096, socket.CMSG_SPACE(4))
            if not data:
                raise EOFError
            self.left += data
            self.ends += [struct.unpack("i", end)[0] for _, _, end in with_it]
        line, self.left = self.left.split(b"\n", 1)
        told = json.loads(line)
        if "copied" in told or "paste" in told:
            told["end"] = self.ends.pop(0)
        return told

    def copied(self, type="text/plain"):
        """What somebody has copied here: all of it."""
        told = self.hear()
        assert told and told.get("copied") == type, told
        with open(told["end"], "rb") as end:
            return end.read()

    def pasted(self, data=THERE.encode(), type="text/plain"):
        """An app wants what was offered."""
        told = self.hear()
        assert told and told.get("paste") == type, told
        with open(told["end"], "wb") as end:
            end.write(data)

    def on(self, cursor, data=THERE):
        """The text on that clipboard, or None; `data` if it is what was offered."""
        q = qooctl.Qoo(self.s.env["QOO_SOCKET"])
        q.sock.sendall(f"clip {cursor}\n".encode())
        if q.sock not in select.select([q.sock, self.line], [], [], 5)[0]:
            self.pasted(data.encode())
        told = json.loads(q.file.readline())
        q.file.close(), q.sock.close()
        return told.get("text")

    def quiet(self, wait=0.3):
        told = self.hear(wait)
        assert told is None, told


def hands(s):
    """The keyboard and the tablet of the window that shows this machine: cursor 1 has them."""
    tablet = plugged(s, "QEMU QEMU USB Tablet", 1, maker=VM)
    keys = plugged(s, "QEMU QEMU USB Keyboard", 2, maker=VM, keys=True)
    tablet.move(400, 300)
    press(keys)
    assert tablet.sync() and list(s.cursors()) == [1]
    return tablet, keys


def press(keys, *codes):
    for code in codes or (42,):  # (Shift)
        keys.key(code, 1)
    for code in codes or (42,):
        keys.key(code, 0)
    assert keys.sync()


def copy(s, cursor, app, window, words, *how):
    s.cmd("focus", cursor, titled(s, window)["id"])
    s.cmd("key", cursor, "ctrl+c")
    app.do("copy", window, words, *how)


def paste(far, app, window, data, type="text/plain", name=""):
    """Paste it in that app, which gets `data` from the other computer."""
    answer = threading.Thread(target=far.pasted, args=(data, type))
    answer.start()
    app.do("paste", window, name or type)
    answer.join()
    return app.heard("pasted")[0].removeprefix("pasted ")


def test_one_clipboard_with_the_other_computer(s):
    """What is copied here is told, with the end of a pipe that it comes out of. What is on the other
    clipboard is asked for when an app pastes it, and only then. All of it is the same to the byte,
    and nothing comes back to where it is from."""
    wires = hands(s)
    app = Told(s, 1)
    app.new("one")
    s.cmd("clip", 1, "set", text="from before")
    far = Far(s)
    assert far.answer == {"ok": True} and far.shares is True
    far.quiet()  # (what was there already may be old)
    copy(s, 1, app, "one", "alpha")
    assert far.copied() == b"alpha"
    copy(s, 1, app, "one", "alpha")  # (the same once more is a copy too)
    assert far.copied() == b"alpha"
    words = "Grüße, 中文 🙂👩‍👩‍👧\nzwei\n\n\ttab  "
    s.cmd("clip", 1, "set", text=words)
    assert far.copied() == words.encode()
    s.cmd("clip", 1, "set", text="")  # (nothing: the other one keeps what it has)
    far.quiet()

    # The other way, under every name that text has.
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    for name in ("text/plain", "text/plain;charset=utf-8", "UTF8_STRING", "STRING"):
        assert paste(far, app, "one", name.encode(), name=name) == name
    words += "\r\nand an end\r\n"
    assert far.on(1, words) == words
    far.quiet()
    # Something else is there, and then nothing any more.
    far.say("offer", "image/png")
    wait_for(lambda: far.on(1) is None, "text to be taken back")
    assert paste(far, app, "one", b"a picture", "image/png") == "a picture"
    far.say("offer")
    wait_for(lambda: s.cmd("cursors") and not app.do("paste", "one", "image/png") and
             app.heard("pasted") == ["pasted nothing"], "the picture to be taken back")
    far.quiet()

    # A copy here takes the place of what was there, and is not taken away with it. A guess is only for who
    # has nothing.
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    copy(s, 1, app, "one", "bravo")
    assert far.copied() == b"bravo"
    far.say("offer")
    far.say("guess", "text/plain")
    time.sleep(0.2)
    assert far.on(1) == "bravo"
    s.cmd("clip", 1, "set", text="")
    far.say("guess", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the guess")

    # With the line goes what came by it, and there can be another.
    far.line.close()
    wait_for(lambda: not s.q.cmd("clip", 1)["ok"], "it to be gone")
    copy(s, 1, app, "one", "charlie")
    far = Far(s, more="offer text/plain\n")
    assert far.answer["ok"]
    wait_for(lambda: far.on(1) == THERE, "an offer that came at once")
    copy(s, 1, app, "one", "delta")
    assert far.copied() == b"delta"
    for wire in wires:
        wire.line.close()
    s.alive()


test_one_clipboard_with_the_other_computer.env = LOCAL


def test_pictures_for_the_other_computer(s):
    """A picture goes as it is, if there is no text with it. What the other one has no use for is not told."""
    wires = hands(s)
    app = Told(s, 1)
    app.new("one")
    far = Far(s)
    copy(s, 1, app, "one", "dots", "image/png")
    assert far.copied("image/png") == b"dots"
    copy(s, 1, app, "one", "cells", "image/png,text/html,text/plain")
    assert far.copied() == b"cells"
    copy(s, 1, app, "one", "files", "text/uri-list")
    far.quiet()
    s.cmd("screenshot", 1, "whole")
    picture = far.copied("image/png")
    assert picture.startswith(b"\x89PNG"), picture[:20]
    far.say("take", "text/plain")
    copy(s, 1, app, "one", "dots", "image/png")
    far.quiet()
    for wire in wires:
        wire.line.close()
    s.alive()


test_pictures_for_the_other_computer.env = LOCAL


def test_whose_clipboard_the_other_computer_has(s):
    """That of whoever has the keyboard of the window that shows this machine, or its pointer as long as no key was
    pressed: not of somebody with a mouse of their own, in a browser, or of an agent. It is so before anything
    was touched, and when the keyboard changes hands."""
    app = Told(s, 1)
    app.new("one")
    tablet = plugged(s, "QEMU QEMU USB Tablet", 1, maker=VM)
    keys = plugged(s, "QEMU QEMU USB Keyboard", 2, maker=VM, keys=True)
    far = Far(s, more="offer text/plain\n")
    assert far.answer["ok"]
    # Nobody has touched it yet. So there is nobody whose that is.
    copy(s, 1, app, "one", "early")
    far.quiet()
    assert far.on(1) == "early"
    far.say("offer", "text/plain")
    time.sleep(0.2)
    assert far.on(1) == "early"
    mouse = plugged(s, "Plain Mouse", 3)
    mouse.nudge(10, 0)  # (the first to come is cursor 1)
    assert mouse.sync() and list(s.cursors()) == [1]
    assert far.on(1) == "early"
    tablet.move(900, 500)
    assert tablet.sync() and list(s.cursors()) == [1, 2]
    wait_for(lambda: far.on(2) == THERE, "what was offered before they came")
    assert far.on(1) == "early"

    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    for cursor, words in ((1, "theirs"), (alex.cursor, "Alex's")):
        s.cmd("clip", cursor, "set", text=words)
        copy(s, cursor, app, "one", words)
    agent.cmd("clip", lent, "set", text="the agent's")
    far.quiet()
    s.cmd("clip", 2, "set", text="mine")
    assert far.copied() == b"mine"
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(2) == THERE, "the offer")
    assert [far.on(n) for n in (1, alex.cursor, lent)] == ["theirs", "Alex's", "the agent's"]
    # Not to paste either, in an app that has been offered it: the clipboard there is of who types.
    window = titled(s, "one")["id"]
    s.cmd("focus", 2, window)
    s.cmd("key", 2, "a")
    assert paste(far, app, "one", b"for 2") == "for 2"
    s.cmd("focus", 1, window)
    s.cmd("key", 1, "a")
    app.do("paste", "one")
    assert app.heard("pasted") == ["pasted theirs"]

    # The keyboard goes to cursor 1, and the tablet stays where it is. That is still one person with one
    # clipboard there: it goes with the keyboard. What is newer counts.
    s.cmd("clip", 1, "set", text="newer")
    keyboard = next(d["id"] for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard")
    press(keys)
    s.cmd("attach", keyboard, 1)
    wait_for(lambda: far.on(2) is None, "it to be taken from where they do not type now")
    assert far.on(1) == "newer"
    s.cmd("clip", 2, "set", text="with the tablet")
    far.quiet()
    s.cmd("clip", 1, "set", text="with the keyboard")
    assert far.copied() == b"with the keyboard"
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    assert far.on(2) == "with the tablet"
    s.cmd("attach", keyboard, 2)
    wait_for(lambda: far.on(1) is None, "it to be taken from there again")
    assert far.on(2) == THERE
    s.cmd("attach", keyboard, 1)
    wait_for(lambda: far.on(1) == THERE, "it to be there again")
    s.cmd("attach", keyboard, 2)
    wait_for(lambda: far.on(1) is None, "and gone")

    # Their cursor is lent to a program: meanwhile it is not theirs. Then it is.
    share = s.cmd("share", 2, "helper")["share"]
    wait_for(lambda: far.on(2) is None, "it to be gone from what is lent")
    s.cmd("clip", 2, "set", text="by the program")
    far.quiet()
    s.cmd("unshare", share["id"])
    s.cmd("clip", 2, "set", text="")
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(2) == THERE, "it to be back")
    # Their cursor is removed. What they had moves another.
    s.cmd("cursor-remove", 2)
    wait_for(lambda: far.on(1) == THERE, "it to be where their hand is now")
    s.cmd("clip", 1, "set", text="at last")
    assert far.copied() == b"at last"
    for wire in (tablet, keys, mouse):
        wire.line.close()
    s.alive()


test_whose_clipboard_the_other_computer_has.env = LOCAL


def test_only_in_a_window_of_another_computer(s):
    """There is no such line on a machine that is in no window of another computer: whoever has it hears every copy.
    What an ordinary one has of its own does not make it one, nor does what a program here has made, whatever it
    calls itself. And where there is a window, the rest of the machine's keys are not that person's."""
    def refuses():
        far = Far(s)
        assert not far.answer["ok"] and "not in a window of another computer" in far.answer["error"], far.answer

    refuses()
    wires = [plugged(s, "Plain Mouse", 1), plugged(s, "Power Button", 2, bus=0x19, maker=0, keys=True),
             plugged(s, "Intel Virtual Buttons", 3, bus=0x19, maker=0, keys=True)]
    wires[0].nudge(5, 5), press(wires[1]), press(wires[2])
    assert wires[0].sync() and list(s.cursors()) == [1]
    refuses()
    # (With /dev/uinput. The second says that it is QEMU's, the third that it is that of qoo-spice.)
    for port, (name, maker) in enumerate({"ydotoold virtual device": 0x2333, "QEMU QEMU USB Tablet": VM,
                                          "qoo SPICE pointer": SPICE}.items(), 4):
        wires.append(plugged(s, name, port, bus=6, maker=maker, made=True))
        wires[-1].move(400, 300)
        assert wires[-1].sync()
        refuses()
    for wire in wires[3:]:
        wire.line.close()

    # Now there is a window. What moves in it comes by way of qoo-spice.
    s.cmd("clip", 1, "set", text="")
    window = plugged(s, "QEMU QEMU USB Tablet", 7, maker=VM)
    spice = plugged(s, "qoo SPICE pointer", 8, bus=6, maker=SPICE, made=True)
    spice.move(500, 300)
    assert spice.sync()
    button = next(d["id"] for d in s.cmd("devices")["devices"] if d["called"] == "Power Button")
    mine, two = next(d["cursor"] for d in s.cmd("devices")["devices"] if "SPICE" in d["called"]), s.new_cursor()
    s.cmd("attach", button, two)
    press(wires[1])
    far = Far(s, more="offer text/plain\n")
    assert far.answer["ok"]
    wait_for(lambda: far.on(mine) == THERE, "the offer")
    assert far.on(two) is None
    s.cmd("clip", two, "set", text="at the machine's own keys")
    far.quiet()
    s.cmd("clip", mine, "set", text="at the window")
    assert far.copied() == b"at the window"
    far.line.close()
    for wire in (*wires[:3], window, spice):
        wire.line.close()
    s.alive()


test_only_in_a_window_of_another_computer.env = LOCAL


def test_what_the_other_computer_is_not_told(s):
    """Not a password, nothing while the screen is locked, and nothing to somebody who has a share. There is
    one such line. It can be turned off."""
    usb = plugged(s, "Plain Mouse", 3)
    wires = hands(s) + (usb,)
    share, agent = lend(s, "windows=all", "claude")
    assert refused(agent.raw("clip-link"))
    app = Told(s, 1)
    app.new("one")
    far = Far(s, more="offer text/plain\n")
    assert far.answer["ok"]
    # (The switch for it is in Settings from now on, before anything was copied.)
    s.cmd("sheet", 1, "settings", "general")
    assert sheet_row(s, "share_clipboard")["on"] is True
    s.cmd("sheet", 1, "close")
    second = Far(s)
    assert not second.answer["ok"] and "one already" in second.answer["error"]

    copy(s, 1, app, "one", "secret", "text/plain,x-kde-passwordManagerHint")
    far.quiet()
    assert not app.heard("asked-for")
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    # An app that asks for it behind a locked screen gets nothing.
    s.cmd("lock")
    app.do("paste", "one")
    assert app.heard("pasted") == ["pasted nothing"]
    app.do("copy", "one", "late")
    far.quiet()
    s.cmd("type", 1, text="test")
    s.cmd("key", 1, "Return")
    wait_for(lambda: not s.cmd("locked")["locked"], "it to be unlocked")
    far.quiet()

    # The switch is in Settings, where there is something to switch. What came from there goes with it.
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    s.cmd("sheet", 1, "settings", "general")
    assert sheet_row(s, "share_clipboard")["on"] is True
    s.screenshot("general")
    click_row(s, "share_clipboard")
    assert far.hear() == {"shares": False} and sheet_row(s, "share_clipboard")["on"] is False
    assert far.on(1) is None
    s.cmd("sheet", 1, "close")
    s.cmd("clip", 1, "set", text="here only")
    far.say("offer", "text/plain")
    far.quiet()
    assert far.on(1) == "here only"
    s.cmd("set", "share_clipboard", "on")
    assert far.hear() == {"shares": True}
    far.quiet()  # (what was copied meanwhile stays here)
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    far.line.close()
    s.cmd("sheet", 1, "settings", "general")
    wait_for(lambda: "share_clipboard" not in [r["id"] for r in sheet(s)["rows"]], "the switch to go")
    s.cmd("sheet", 1, "close")
    s.cmd("set", "share_clipboard", "off")
    assert Far(s).shares is False
    for wire in wires:
        wire.line.close()
    s.alive()


test_what_the_other_computer_is_not_told.env = {**LOCAL, "QOO_LOCK_PASSWORD": "test"}


def test_the_other_computer_never_answers(s):
    """qoo waits for nobody: not for a program that reads nothing, not for one that never answers, and not while
    very much goes through. And it holds on to nothing afterwards."""
    wires = hands(s)
    app = Told(s, 1)
    app.new("one")
    files = lambda: len(os.listdir(f"/proc/{s.proc.pid}/fd"))
    slowest = [0.0]

    def quick():
        began = time.monotonic()
        s.cmd("cursors")
        slowest[0] = max(slowest[0], time.monotonic() - began)

    s.cmd("key", 1, "a")  # (its keyboard is made with the first one)
    before = files()
    far = Far(s, more="offer text/plain\n")
    for n in range(1500):  # (nobody reads what is said)
        s.cmd("clip", 1, "set", text=f"copy {n}")
        if n % 50 == 0:
            quick()
    assert far.copied() == b"copy 0"
    far.line.close()
    for end in far.ends:
        os.close(end)
    wait_for(lambda: files() <= before, "all of it to be closed")

    far = Far(s, more="offer text/plain\n")
    began = time.monotonic()
    app.do("paste", "one")  # (which waits a second for it)
    assert app.heard("pasted") == ["pasted nothing"]
    quick()
    told = far.hear()
    os.close(told["end"])
    # Twenty megabytes, out and in.
    s.cmd("focus", 1, titled(s, "one")["id"])
    s.cmd("key", 1, "ctrl+c")
    out = threading.Thread(target=lambda: app.do("copy", "one", str(20 << 20), "text/plain", "many"))
    out.start()
    told = far.hear()
    size = 0
    while data := os.read(told["end"], 65536):
        size += len(data)
        if not size % (1 << 20):
            quick()
    os.close(told["end"])
    out.join()
    assert size >= 20 << 20, size
    far.say("offer", "text/plain")
    wait_for(lambda: far.on(1) == THERE, "the offer")
    q = qooctl.Qoo(s.env["QOO_SOCKET"])
    q.sock.sendall(b"clip 1\n")
    told = far.hear()
    data = b"x" * 65536
    with open(told["end"], "wb", 0) as end:
        try:
            for _ in range(320):
                end.write(data)
                quick()
        except BrokenPipeError:
            pass
    assert "too much" in json.loads(q.file.readline())["error"]  # (`clip` is for text of a size to print)
    assert slowest[0] < 0.25, slowest
    # It says something endless, and is hung up on.
    far.line.sendall(b"offer " + b"x" * 5000)
    try:
        while far.hear() is not None:
            pass
        raise AssertionError("still there")
    except (EOFError, ConnectionResetError):
        pass
    q.file.close(), q.sock.close()
    wait_for(lambda: files() <= before, "all of it to be closed")
    for wire in wires:
        wire.line.close()
    s.alive()


test_the_other_computer_never_answers.env = LOCAL


def test_the_size_of_the_screen_for_the_other_computer(s):
    """It is said before anything else, and when it changes: in pixels of the picture that the monitor gets, whatever
    is done to the screen in there. Of several it is the one that the tablet moves on. The clipboard has no part
    in it. And nobody goes on with an old one because there was no room to say the new one."""
    first, second = "HEADLESS-1", "Desk"
    wires = hands(s) + (plugged(s, "qoo SPICE pointer", 3, bus=6, maker=SPICE, made=True),)

    def under_it():
        """The size of the screen that has its middle where the tablet has it."""
        wires[2].move(499, 499, 1000, 1000)
        wires[2].move(500, 500, 1000, 1000)
        assert wires[2].sync()
        mine = s.cursors()[next(d["cursor"] for d in s.cmd("devices")["devices"] if "SPICE" in d["called"])]
        for o in s.outputs().values():
            if o["enabled"] and max(abs(mine["x"] - o["x"] - o["width"] / 2),
                                    abs(mine["y"] - o["y"] - o["height"] / 2)) < 3:
                return [o["mode"]["width"], o["mode"]["height"]]

    far = Far(s)
    assert far.screen == under_it() == [1600, 900], (far.screen, under_it())
    s.cmd("output", first, "mode", "1280x800")
    assert far.hear() == {"screen": [1280, 800]} and under_it() == [1280, 800]
    for words in (("scale", "2"), ("transform", "90"), ("scale", "1", "transform", "normal"), ("pos", "300", "100")):
        s.cmd("output", first, *words)
        assert under_it() == [1280, 800], words
    s.cmd("output-add", "1000x700", second)
    s.cmd("output", second, "mode", "900x700")
    assert under_it() == [1280, 800]
    far.quiet()
    # Without the first, the tablet is on the other one; and then it is back.
    s.cmd("output", first, "off")
    assert far.hear() == {"screen": [900, 700]} and under_it() == [900, 700], under_it()
    s.cmd("output", first, "on")
    assert far.hear() == {"screen": [1280, 800]} and under_it() == [1280, 800], under_it()
    s.cmd("output-remove", second)
    far.quiet()

    s.cmd("set", "share_clipboard", "off")
    assert far.hear() == {"shares": False}
    s.cmd("output", first, "mode", "1440x900")
    assert far.hear() == {"screen": [1440, 900]}
    s.cmd("set", "share_clipboard", "on")
    assert far.hear() == {"shares": True}

    # Somebody reads nothing for long. Then they are hung up on, and ask again.
    for n in range(1500):
        s.cmd("clip", 1, "set", text=f"copy {n}")
    s.cmd("output", first, "mode", "1280x720")
    assert far.copied() == b"copy 0"
    try:
        while told := far.hear():
            assert "copied" in told, told
            os.close(told["end"])
        raise AssertionError("still there, and nothing was said")
    except EOFError:
        pass
    far = Far(s)
    assert far.answer["ok"] and far.screen == [1280, 720], (far.answer, far.screen)
    far.line.close()
    for wire in wires:
        wire.line.close()
    s.alive()


test_the_size_of_the_screen_for_the_other_computer.env = LOCAL
