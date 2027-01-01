"""Where in their picture somebody is typing: what a phone shows above its keyboard."""
import os
import time

from support import Own, Told, lend, sheet, wait_for

# Letters are red where they are typed, and counted at the foot of the window, as an
# editor does. Return begins a line, whose letters are the only ones in red.
EDITOR = '''
import sys, termios, tty
tty.setcbreak(0)
say, line, count, had = sys.stdout.write, int(sys.argv[1]), 0, ""
say("\\x1b[2J\\x1b[%d;1H" % line)
sys.stdout.flush()
while c := sys.stdin.read(1):
    count += 1
    if c == "\\n":
        say("\\r" + "." * len(had) + "\\n")
        had = ""
    else:
        say("\\x1b[48;2;255;0;0m" + c + "\\x1b[0m")
        had += c
    if len(sys.argv) > 2:
        say("\\x1b7\\x1b[%s;1H\\x1b[2K%d letters\\x1b8" % (sys.argv[2], count))
    sys.stdout.flush()
'''


class Writer:
    """Somebody at a phone, in such an editor."""

    def __init__(self, s, size, *lines):
        self.s, self.own = s, Own(s, "Alex", size, home=True, touch=True)
        self.who = f"audience={self.own.id}"
        path = os.path.join(s.dir, "editor.py")
        with open(path, "w") as file:
            file.write(EDITOR)
        self.own.cmd("spawn", " ".join(["foot", "-e", "python3", path, *map(str, lines)]))
        wait_for(s.windows, "the editor")
        time.sleep(0.8)

    def type(self, text):
        self.s.cmd("type", self.who, text=text)

    def told(self):
        return self.s.cmd("typing", self.who)

    def at(self):
        """How far down that is, in points of their screen."""
        told = self.told()
        assert told["in"] == "Terminal", told
        return told["at"] * self.own.now()["height"]

    def red(self):
        """And where the letters are."""
        picture = self.own.picture()
        rows = [y for y in range(picture.height) if any(
            r > 130 and g < 60 and b < 60 for r, g, b in
            (picture.getpixel((x, y)) for x in range(6, 60, 3)))]
        return (rows[0] + rows[-1]) / 2 / self.own.dense if rows else None

    def follows(self, what):
        def right():
            red = self.red()
            return red is not None and abs(self.at() - red) < 14
        wait_for(right, what, 3)


def test_where_they_type(s):
    writer = Writer(s, "844x324", 9, 17)
    top = writer.at()
    assert 40 < top < 120, top  # (a new window: where it begins)
    writer.type("a")
    writer.follows("the first letter")
    # They press in another line, and it goes on where the app has it: what it counts at
    # its foot is not where they type, though that is closer.
    y = 300
    writer.own.cmd("click", 300, y)
    assert abs(writer.at() - y) < 4, (writer.at(), y)
    writer.type("b")
    time.sleep(0.3)
    writer.type("c")
    writer.follows("after a press elsewhere")
    for n in range(4):
        writer.type("\n")
        time.sleep(0.15)
        writer.type("de")
        writer.follows(f"line {n + 2}")


def test_where_they_type_if_all_is_drawn(s):
    """Some apps say of every letter that the whole page is new."""
    alex = Own(s, "Alex", "844x324", home=True, touch=True)
    app = Told(s, alex.cursor)
    page = app.new("page", "size=820x560")
    window = s.windows()[page]
    bar = window["content"]["y"] - window["y"]
    who, down = f"audience={alex.id}", lambda y: alex.spot("page", 30, bar + y)[1]
    off = lambda y: s.cmd("typing", who)["at"] * 324 - down(y)
    alex.cmd("click", *alex.spot("page", 400, bar + 200))
    assert abs(off(200)) < 3, off(200)
    for line in range(5):
        for letter in range(3):
            s.cmd("type", who, text="a")
            shade = 80 + 80 * letter
            app.do("spot", "page", 20 + 9 * letter, 20 + line * 20, 7, 12, f"{shade:02x}0000", "whole")
            app.do("spot", "page", 300, 540, 60, 12, f"{letter:02x}{line:02x}ff")  # (how many, at the foot)
            if line or letter:
                wait_for(lambda: abs(off(26 + line * 20)) < 6, f"letter {letter + 1} of line {line + 1}", 2)


def test_what_they_type_stays_in_sight(s):
    """A window brought up close is higher than a phone. It goes on as they write."""
    writer = Writer(s, "844x324", 2)
    assert s.cmd("audience", writer.own.id, "see")["zoom"] > 1
    writer.type("a")
    for n in range(22):
        writer.type("\n")
        time.sleep(0.06)
        writer.type("b")
        wait_for(lambda: writer.red() is not None, f"line {n + 2} in their picture", 3)
    assert 44 < writer.at() < 324, writer.at()
    assert abs(writer.at() - writer.red()) < 14


def test_what_they_type_in(s):
    alex = Own(s, "Alex", "844x324", home=True, touch=True)
    told = lambda who=f"audience={alex.id}": s.cmd("typing", who)
    nothing = {"ok": True, "in": None, "at": None}
    assert told() == nothing
    s.cmd("launcher", alex.cursor, "open")
    box = sheet(s, alex.cursor)
    assert told()["in"] == "Apps" and box["y"] < told()["at"] * 324 < box["y"] + 50, (told(), box)
    for page in "Settings", "Mine":
        s.cmd("launcher", alex.cursor, "open")
        s.cmd("type", alex.cursor, text=page + "\n")
        assert told()["in"] == page, told()
        s.cmd("launcher", alex.cursor, "close")
    # At the main screen it is a part of that.
    window = s.terminal(1, os.path.join(s.dir, "typed"))["id"]
    s.click_window(1, window, 50, 120)
    main = told(1)
    content, high = s.windows()[window]["content"], s.cmd("outputs")["outputs"][0]["height"]
    assert main["in"] == "Terminal" and abs(main["at"] * high - content["y"] - 120) < 3, main
    # What an agent has on loan does not say where anybody types.
    _, agent = lend(s, "1", "Helper")
    assert not agent.cmd("typing", 1)["ok"]
    s.cmd("lock")
    assert told() == nothing and told(1) == nothing


test_what_they_type_in.env = {"QOO_LOCK_PASSWORD": "pw"}
