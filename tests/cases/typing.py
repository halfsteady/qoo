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


class FittedPage:
    """A page taller than the phone, with a twenty-point line where they press."""

    def __init__(self, s, width=390, height=750, short=430):
        self.s, self.width, self.height, self.short = s, width, height, short
        self.phone = Own(s, "Alex", f"{width}x{height}", home=True, touch=True)
        self.app = Told(s, self.phone.cursor)
        page = self.app.new("page", f"size={width - 6}x1200", "first=fixed")
        self.phone.cmd("view", "near", page)
        assert self.phone.see()["zoom"] == 1
        w = s.windows()[page]
        self.border = w["content"]["y"] - w["y"]

    def top(self):
        return self.phone.spot("page", 30, self.border)[1]

    def size(self, height):
        self.s.cmd("audience", self.phone.id, "size", f"{self.width}x{height}+touch")

    def press(self, y):
        line = y - self.top()
        self.app.do("spot", "page", 30, line - 10, 200, 20, "00ff00")
        self.phone.cmd("click", 180, y)
        self.size(self.short)  # before the delay for a second tap is over
        return line

    def visible(self, line, colour="00ff00"):
        x, y = self.phone.spot("page", 43, self.border + line)
        picture = self.phone.picture()
        rgb = tuple(bytes.fromhex(colour))
        return (self.phone.cmd("panel")["height"] <= y - 10 and y + 10 <= picture.height and
                all(picture.getpixel((x, row)) == rgb for row in range(y - 10, y + 10)))


def test_fit_above_keyboard(s):
    """The whole line they pressed is visible before they type a letter."""
    page = FittedPage(s)
    line = page.press(696)
    assert page.visible(line), (page.top() + line, page.short)
    # Enough room for the next line even if the editor repaints the whole page.
    assert page.top() + line + 24 + 10 <= page.short


def test_fit_visible_line(s):
    """Already in sight, even close to either edge. There is no need to scroll."""
    page = FittedPage(s, 700, 800, 450)
    for y in (64, 240, 430):
        before = page.top()
        line = page.press(y)
        assert page.top() == before and page.visible(line), (y, before, page.top())
        time.sleep(0.5)
        assert page.top() == before, (y, before, page.top())
        page.size(page.height)


def test_fit_keyboard_back(s):
    """Return to the page they were reading, even when it was part way down."""
    page = FittedPage(s)
    first = page.top()
    page.phone.cmd("click", 180, 690)
    wait_for(lambda: page.top() < first - 100, "a later part of the page")
    before = page.top()
    for _ in range(2):
        line = page.press(670)
        assert page.top() < before and page.top() + line < page.short
        page.size(page.height)
        assert page.top() == before, (first, before, page.top())


def test_fit_address_bar(s):
    """The address bar comes and goes while they read further down the page."""
    page = FittedPage(s, height=806)
    first = page.top()
    page.size(750)
    page.phone.cmd("click", 180, 690)
    wait_for(lambda: page.top() < first - 100, "a later part of the page")
    later = page.top()
    page.size(806)
    assert page.top() == later, (first, later, page.top())


def test_fit_keyboard_to_bar(s):
    """The keyboard goes away but the browser now has its address bar."""
    page = FittedPage(s, height=806)
    before = page.top()
    line = page.press(690)
    assert page.top() < before and page.visible(line)
    page.size(750)
    assert page.top() == before, (page.top(), before)


def test_fit_keyboard_many_lines(s):
    """The old view would leave the last line they typed below the screen."""
    page = FittedPage(s)
    first = page.top()
    line = page.press(400)
    for _ in range(20):
        s.type(page.phone.cursor, "\n")
        line += 24
        page.app.do("spot", "page", 30, line - 10, 20, 20, "0000ff")
        wait_for(lambda: page.visible(line, "0000ff"), "the next line")
    assert first + line > page.height
    page.size(page.height)
    assert page.height - 40 <= page.top() + line and page.visible(line, "0000ff"), page.top() + line


def test_fit_keyboard_enter(s):
    """After Enter the next line, too, is wholly above the keyboard."""
    page = FittedPage(s)
    line = page.press(410)
    before = page.top()
    for key, y, colour in (("a", line, "ff0000"), ("\n", line + 24, "00ff00"), ("b", line + 24, "0000ff")):
        s.type(page.phone.cursor, key)
        page.app.do("spot", "page", 30, y - 10, 20, 20, colour)
        wait_for(lambda: page.visible(y, colour), f"the whole line after {key!r}", 2)
        assert before - 24 <= page.top() <= before, (key, before, page.top())
        if key != "\n":
            assert page.top() == before, (key, before, page.top())
        before = page.top()
    page.size(page.height)
    page.size(page.short)
    assert page.visible(line + 24, "0000ff")


def test_fit_keyboard_steps(s):
    """The keyboard comes up in two steps. The window need not grow to fill the width."""
    phone = Own(s, "Alex", "700x800", home=True, touch=True)
    app = Told(s, phone.cursor)
    page = app.new("page", "size=564x840", "first=fixed")
    phone.cmd("view", "near", page)
    before = phone.see()["zoom"]
    assert 0.8 < before < 1
    phone.cmd("click", 250, 720)
    for height in (612, 450, 612, 800):
        s.cmd("audience", phone.id, "size", f"700x{height}+touch")
        assert phone.see()["zoom"] == before, (height, before, phone.see()["zoom"])
    assert abs(phone.spot("page", 0, 0)[1] - 44) <= 1


def test_fit_keyboard_scroll(s):
    """The redraw from a two-finger scroll is not the answer to the last key."""
    page = FittedPage(s)
    line = page.press(395)
    before = page.top()
    s.type(page.phone.cursor, "a")
    page.app.do("spot", "page", 30, line - 10, 20, 20, "ff0000")
    page.phone.cmd("move", 180, 200)
    page.phone.cmd("scroll", 1)
    page.app.do("spot", "page", 30, line + 38, 20, 20, "0000ff")
    time.sleep(0.5)
    assert page.top() == before, (before, page.top())
    s.type(page.phone.cursor, "b")
    page.app.do("spot", "page", 30, line + 38, 20, 20, "00ff00")
    wait_for(lambda: page.visible(line + 48), "follow the next key again")


def test_fit_keyboard_wrap(s):
    """A field draws the end of the old line and two more rows in one frame."""
    page = FittedPage(s)
    line = page.press(405)
    for dy in (24, 48):
        page.app.do("spot", "page", 30, line + dy - 8, 170, 16, "ff0000")
    s.type(page.phone.cursor, "some more words")
    page.app.do("plain", "page")  # all three rows change at once
    wait_for(lambda: page.top() + line + 48 <= page.short - 10, "the end of the text")
    assert page.top() + line > page.short - 80


def test_fit_keyboard_resume(s):
    """An editor changes the tab, the last line and the status bar on the first edit."""
    page = FittedPage(s)
    for at in (30, 610, 1180):
        page.app.do("spot", "page", 30, at - 8, 36, 16, "ff0000")
    s.type(page.phone.cursor, "a")
    page.app.do("plain", "page")
    page.size(page.short)
    assert 44 < page.top() + 610 <= page.short - 10, page.top()


def test_fit_keyboard_count(s):
    """The editor refreshes an overview and its counter on consecutive keys."""
    page = FittedPage(s)
    page.phone.cmd("click", 180, 390)
    page.size(page.short)
    before = page.top()
    for key in "ab":
        page.app.do("spot", "page", 300, 40, 8, 180, "ff0000")
        page.app.do("spot", "page", 30, 1170, 40, 15, "00ff00")
        s.type(page.phone.cursor, key)
        page.app.do("plain", "page")
        time.sleep(0.75)  # the second frame is an answer to the second key only
        assert page.top() == before
