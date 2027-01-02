"""A window of a Mac that is used on that Mac itself: src/handoff.c, and src/match.c."""
import contextlib
import os
import shutil
import socket
import subprocess
import time

from support import (
    Guest, Own, Session, Told, Vnc, Wire, click_row, lend, near, no_admin, person, plugged, read, refused, row_in_view, settled,
    sheet, sheet_row, shot_image, started_by, the_door, titled, wait_for,
)
from cases.cliplink import SPICE, VM, hands, press
from cases.sites import Computer, on_it

HERE = {"QOO_TEST_LOCAL_INPUT": "1"}
NONE, OFFERED, WAITING, AWAY = range(4)
BLUE = (40, 70, 200)
KEY_A, SHIFT, HELD_SHIFT = 30, 42, 1
KEY_U, RETURN, ESCAPE, ALT, HELD_ALT = 22, 28, 1, 56, 8
CTRL, SUPER, HELD_CTRL, HELD_SUPER = 29, 125, 4, 64
COMMA, SPACE, DOWN, LEFT = 51, 57, 108, 105
KEY_V, FOOT = 47, (33, 24, 24, 20)
SITE, SETTINGS = (30, 52, 46, 30), (31, 18, 20, 20, 23, 49, 34, 31)  # "a.ca", and "settings"
LINGER = 0.35  # longer than it takes qoo to say that something has come to rest


class Shower(Told):
    """It shows windows of a Mac, as qoo-mac does: qoo knows that one by the name of its file."""

    def __init__(self, s, name="qoo-mac", by=None, door=None, box=""):
        def start(command):
            program, rest = command.split(" ", 1)
            its = os.path.join(s.dir, name)
            if not os.path.exists(its):
                os.makedirs(os.path.dirname(its), exist_ok=True)
                shutil.copy(program, its)
            past = f"env WAYLAND_DISPLAY={door} " if door else ""
            (by or s).cmd("spawn", by.its if by else 1, text=f"{past}{box} {its} {rest}".strip())
        super().__init__(s, 1, start=start)
        self.do("handoffs", "-")

    def there(self):
        """What it was told in the beginning."""
        return [line for line in self.said() if line.startswith("handoffs")][0].split()[1]

    def film(self, name="film", state=OFFERED, size=(600, 400)):
        """A window with a picture that fills it."""
        self.new(name, f"size={size[0]}x{size[1]}")
        self.do("part", f"{name}-picture", name, 0, 0, *size, "2846c8")
        self.do("handoff", name, f"{name}-picture")
        wait_for(lambda: self.place(name), "it to hear where that is")
        self.do("state", name, state)
        return titled(self.s, name)["id"]

    def place(self, name="film"):
        """Where it thinks that window is: output, x, y, width, height, the size of the screen, its scale."""
        for line in reversed(self.said()):
            what, *more = line.split()
            if what in ("placed", "unplaced") and more[0] == name:
                return tuple(map(int, more[1:])) if what == "placed" else None

    def asked(self, name="film"):
        """Who pressed it where, since listen() or do()."""
        return [tuple(map(int, line.split()[3:])) for line in self.heard("asked") if line.split()[1] == name]


def content(s, window):
    c = s.windows()[window]["content"]
    return c["x"], c["y"], c["width"], c["height"]


def button(s, window):
    """Where "Use on this Mac" is."""
    x, y, width, _ = content(s, window)
    return x + width // 2, y + 11


def room_in(s, label, window):
    """How much there is left on "Use on this Mac" (or what it says else), beside the words on it."""
    from PIL import Image
    x, y = button(s, window)
    picture = Image.open(s.screenshot(label)).convert("RGB")
    bright = [dx for dx in range(-150, 150) if any(min(picture.getpixel((x + dx, y + dy))) > 150 for dy in range(-6, 7))]
    its = [dx for dx in range(-150, 150) if not near(picture.getpixel((x + dx, y)), BLUE, 40)]
    return bright[0] - its[0], its[-1] - bright[-1]


def hold(keys, mask):
    """What is held besides, as that keyboard says it. (0: nothing.)"""
    keys.say(keys.keys, 2, "IIII", mask, 0, 0, 0)
    assert keys.sync()


def click(mouse, x, y, which=0):
    mouse.move(x, y)
    mouse.button(1, which)
    mouse.button(0, which)
    assert mouse.sync()


def rests(s, app, window, name="film"):
    """It is at rest, and the program knows where."""
    wait_for(lambda: (app.place(name) or ())[1:5] == content(s, window), f"{name} to be at rest")


def works(s, app, mouse, window, name="film", cursor=1):
    """It can be pressed (again): so what was tried before this did not fail for another reason."""
    rests(s, app, window, name)
    app.listen()
    click(mouse, *button(s, window))
    want = [(cursor, content(s, window)[2] // 2, 11)]
    wait_for(lambda: app.asked(name) == want, "it to be asked for")


def quiet(app, *kinds):
    """It hears nothing of that, neither now nor in a moment."""
    time.sleep(LINGER)
    assert not app.heard(*(kinds or ("asked",))), app.heard("asked", "button", "key", "enter", "placed", "unplaced")


def also(app, *words):
    """Have it do something, and what it has heard before that counts too."""
    at = app.at
    app.do(*words)
    app.at = at


def screen(s, *words):
    return s.cmd("output", "HEADLESS-1", *words)


def open_settings(s, keys):
    """Alt+, (Super+, for most people)."""
    keys.key(ALT, 1)
    hold(keys, HELD_ALT)
    press(keys, COMMA)
    keys.key(ALT, 0)
    hold(keys, 0)
    wait_for(lambda: sheet(s) and sheet(s).get("page") == "general", "Settings")


def go_to_switch(s, keys, row="mac_handoff"):
    """With the arrow keys, down to that row."""
    for _ in range(40):
        told = sheet(s)
        if told["selected"] >= 0 and told["rows"][told["selected"]]["id"] == row:
            return
        press(keys, DOWN)
    raise AssertionError(f"no such row: {told}")


def switch_on(s, keys):
    """As an admin at this machine does, with the keyboard of that window."""
    open_settings(s, keys)
    assert sheet_row(s, "mac_handoff")["on"] is False
    go_to_switch(s, keys)
    press(keys, RETURN)
    wait_for(lambda: sheet_row(s, "mac_handoff")["on"], "it to be on")
    press(keys, ESCAPE)
    wait_for(lambda: not sheet(s), "Settings to close")


def hands_on(s):
    """hands(), and that is switched on with them: it never is by itself."""
    tablet, keys = hands(s)
    switch_on(s, keys)
    return tablet, keys


def test_where_a_macs_window_is(s):
    """The program that shows it is told where its picture is on the screen: once it is at rest, and only while
    all of it is there as it is. It hears at once that this is no longer so, and nothing while only
    the picture changes."""
    wires = hands_on(s)  # (they are there for as long as this is)
    app = Shower(s)
    assert app.there() == "on"
    film = app.film()
    where = lambda: (app.place() or ())[1:]  # (once: from one look to the next it can be nowhere)
    says = lambda: (*content(s, film), 1600, 900, 120)
    s.cmd("place", film, 300, 200)
    wait_for(lambda: where() == says(), "its place")
    assert app.place()[0] > 0
    app.do("frames", "film-picture", "28c846", 30)
    quiet(app, "placed", "unplaced")
    s.cmd("place", film, 320, 220)
    wait_for(lambda: where() == says(), "the new place")
    assert [line.split()[0] for line in app.heard("placed", "unplaced")] == ["unplaced", "placed"]
    # What lies over a part of it changes nothing about where it is.
    front = app.new("front", "size=900x600")
    app.listen()
    s.cmd("place", front, 250, 150)
    s.cmd("focus", 1, front)
    quiet(app, "placed", "unplaced")
    # It is all covered now. So that it goes elsewhere makes no new picture of any screen.
    s.cmd("place", film, 310, 210)
    wait_for(lambda: where() == says(), "the place behind another window")
    app.do("drop", "front")

    def nowhere(what, back):
        app.listen()
        what()
        wait_for(lambda: app.heard("unplaced"), "it to be nowhere")
        quiet(app, "placed")
        back()
        wait_for(lambda: where() == says(), "it to be back")

    here = lambda: s.cmd("place", film, 310, 210)
    nowhere(lambda: s.cmd("place", film, -40, 210), here)
    nowhere(lambda: s.cmd("place", film, 310, 700), here)
    nowhere(lambda: s.cmd("place", film, 1300, 210), here)
    nowhere(lambda: s.cmd("minimize", film), lambda: s.cmd("focus", 1, film))
    nowhere(lambda: s.cmd("desktop", 1, 2), lambda: s.cmd("desktop", 1, 1))
    nowhere(lambda: s.cmd("overview", 1, "on"), lambda: (s.cmd("overview", 1, "off"), settled(s)))
    nowhere(lambda: screen(s, "transform", "90"), lambda: (screen(s, "transform", "normal"), here()))
    nowhere(lambda: s.cmd("lock"), lambda: s.type(1, "test\n"))
    # A screen that is sharper: fewer points, and more pixels for each.
    screen(s, "scale", "2")
    s.cmd("place", film, 20, 40)
    wait_for(lambda: where() == (*content(s, film), 800, 450, 240), "what that screen is like now")
    screen(s, "scale", "1")
    here()
    wait_for(lambda: where() == says(), "the screen as it was")
    # In somebody's hand it is nowhere, and it is once they let go.
    tablet, keys = wires
    keys.key(ALT, 1)
    hold(keys, HELD_ALT)
    app.listen()
    tablet.move(600, 400)
    tablet.button(1)
    tablet.move(660, 440)
    assert tablet.sync()
    wait_for(lambda: app.heard("unplaced"), "it to be in a hand")
    quiet(app, "placed")
    tablet.button(0)
    keys.key(ALT, 0)
    hold(keys, 0)
    wait_for(lambda: where() == says(), "it to be let go of")
    # Two screens: nobody knows which of them it is that is seen there.
    app.listen()
    s.cmd("output-add", "1024x768", "two")
    wait_for(lambda: app.heard("handoffs") == ["handoffs off"] and not app.place(), "two to be too many")
    s.cmd("output-remove", "two")
    wait_for(lambda: app.place(), "one to be enough")
    app.do("gone", "film-picture")
    wait_for(lambda: app.heard("unplaced"), "it to have no picture")
    app.do("drop", "film")
    s.alive()


test_where_a_macs_window_is.env = {**HERE, "QOO_LOCK_PASSWORD": "test"}


def test_use_a_window_on_the_mac(s):
    """Whoever is at the window of this machine presses "Use on this Mac". The program hears that, once, with who
    it was and where. Nothing else happens: no window goes to the front, and the app hears of no click."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film(state=NONE)
    other = app.new("other", "size=400x200")
    s.cmd("place", film, 300, 200)
    s.cmd("place", other, 1000, 500)
    s.cmd("focus", 1, other)
    rests(s, app, film)
    x, y = button(s, film)
    tablet.move(1500, 850)
    assert tablet.sync() and near(s.pixel("none", x - 50, y), BLUE)
    # The Mac does not have it for that: then that is a place in the window like any other.
    app.listen()
    click(tablet, x, y)
    wait_for(lambda: len(app.heard("button")) == 2, "an ordinary click")
    assert not app.asked()
    s.cmd("focus", 1, other)
    app.do("state", "film", OFFERED)
    tablet.move(1500, 850)
    assert tablet.sync()
    wait_for(lambda: not near(s.pixel("offered", x - 50, y), BLUE), "it to be drawn")
    assert min(room_in(s, "words", film)) >= 6, "its words are cut off"
    app.listen()
    click(tablet, x + 20, y - 4)
    wait_for(lambda: app.asked(), "it to be asked for")
    width = content(s, film)[2]
    assert app.asked() == [(1, width // 2 + 20, 7)], app.heard("asked")
    quiet(app, "button", "key")
    assert s.cursors()[1]["focus"] == other, "that window came to the front"
    first = app.heard("asked")[0].split()[2]
    works(s, app, tablet, film)
    assert app.heard("asked")[0].split()[2] != first
    # It is no such click with another button or a modifier, or if they go somewhere with it.
    app.listen()
    click(tablet, x, y, 1)
    s.cmd("sheet", 1, "close")
    hold(keys, HELD_SHIFT)
    click(tablet, x, y)
    hold(keys, 0)
    quiet(app, "asked", "button")  # (each by itself: another press would take it back)
    for to in (x + 7, y), (x, y + 60):
        tablet.move(x, y)
        tablet.button(1)
        tablet.move(*to)
        tablet.button(0)
        assert tablet.sync()
        quiet(app, "asked", "button")
    tablet.move(x, y)
    tablet.button(1)
    tablet.move(x + 7, y)
    tablet.move(x, y)
    tablet.button(0)
    assert tablet.sync()
    quiet(app, "asked", "button")
    tablet.move(x, y + 60)
    tablet.button(1)
    tablet.move(x, y)
    tablet.button(0)
    assert tablet.sync()
    quiet(app)
    assert len(app.heard("button")) == 2, "one that began in the picture is the app's"
    works(s, app, tablet, film)
    # The Mac was asked: it waits, and there is nothing to press.
    app.do("state", "film", WAITING)
    click(tablet, *button(s, film))
    quiet(app)
    app.do("state", "film", OFFERED)
    works(s, app, tablet, film)
    # There is none on a window that is too small for it.
    app.do("drop", "film")
    tiny = app.film("tiny", size=(50, 120))
    app.listen()
    click(tablet, *button(s, tiny))
    wait_for(lambda: len(app.heard("button")) == 2, "an ordinary click")
    assert not app.asked("tiny")


test_use_a_window_on_the_mac.env = HERE


def test_who_cannot_use_a_window_on_the_mac(s):
    """Only the mouse of that window itself will do. Not one that a program has made, whatever it calls itself,
    and though it moves the same cursor: not qoo-spice's tablet, nor a pointer without a name, nor another mouse
    that is plugged in. Nobody from elsewhere, no agent, and nothing that is said at the control socket."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    s.cmd("place", film, 300, 200)
    rests(s, app, film)
    x, y = button(s, film)
    works(s, app, tablet, film)
    app.listen()
    for words in ("click", 1, x, y), ("drag", 1, x, y, x, y):
        told = s.q.cmd(*words)
        assert refused(told) and "at that Mac" in told["error"], told
    s.cmd("move", 1, x, y)
    s.q.cmd("button", 1, "left")
    quiet(app, "asked", "button")

    # On the cursor of whoever has that window's keyboard.
    nameless = Wire(os.path.join(s.runtime, "wayland-0"))
    nameless.mouse()
    wires = [plugged(s, "qoo SPICE pointer", 3, bus=6, maker=SPICE, made=True),
             plugged(s, "QEMU QEMU USB Tablet", 4, bus=6, maker=VM, made=True), plugged(s, "Plain Mouse", 5), nameless]
    for wire in wires:
        wire.move(500, 700)
        assert wire.sync()
    for device in s.cmd("devices")["devices"]:
        if device["kind"] == "pointer" and device["cursor"] != 1:
            s.cmd("attach", device["id"], 1)
    assert [d["cursor"] for d in s.cmd("devices")["devices"]] == [1] * 6, s.cmd("devices")
    for wire in wires:
        app.listen()
        click(wire, x, y)
        quiet(app, "asked", "button")
        works(s, app, tablet, film)
    # (With qoo-spice's, which is how they point there, it is said what they can do instead.)
    click(wires[0], x, y)
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)
    assert "then Return" in wait_for(lambda: tip()["showing"] and tip()["text"], "a word about that")
    # Down by one and up by the other is a click of neither.
    for one, other in (tablet, wires[0]), (wires[0], tablet), (tablet, wires[1]):
        app.listen()
        one.move(x, y)
        one.button(1)
        assert one.sync()
        other.button(0)
        assert other.sync()
        quiet(app, "asked", "button")
        one.button(0)
        assert one.sync()
    works(s, app, tablet, film)
    for wire in wires:
        wire.line.close()
    works(s, app, tablet, film)

    # Somebody else at this machine, with a mouse of their own.
    mouse = plugged(s, "Another Mouse", 6)
    mouse.move(700, 700)
    assert mouse.sync()
    its = next(d for d in s.cmd("devices")["devices"] if d["called"] == "Another Mouse")
    if its["cursor"] == 1:
        s.cmd("attach", its["id"], s.new_cursor("two"))
    app.listen()
    click(mouse, x, y)
    quiet(app, "asked", "button")
    mouse.line.close()

    # That very mouse, moved to another cursor than the one which that window's keyboard is with: that is not certain
    # to be the same person. And while its own cursor is on loan, what is done with that is the program's.
    its = next(d["id"] for d in s.cmd("devices")["devices"] if d["kind"] == "pointer" and d["cursor"] == 1)
    s.cmd("attach", its, s.new_cursor("three"))
    app.listen()
    click(tablet, x, y)
    quiet(app, "asked", "button")
    s.cmd("attach", its, 1)
    works(s, app, tablet, film)
    loan = s.cmd("share", 1, "helper")["share"]
    app.listen()
    click(tablet, x, y)
    quiet(app, "asked", "button")
    s.cmd("unshare", loan["id"])
    works(s, app, tablet, film)

    # An agent, a person with a screen of their own, and somebody who looks at this one from elsewhere.
    share, agent = lend(s, "windows=all", "claude")
    app.listen()
    told = agent.cmd("click", share["cursor"], x, y)
    assert refused(told) and "at that Mac" in told["error"], told
    alex = Own(s, "Alex")
    alex.cmd("focus", film)
    wait_for(lambda: [w for w in alex.see()["windows"] if w.get("title") == "film"], "it to be on theirs")
    for dy in range(4, 60, 8):
        alex.cmd("click", *alex.spot("film", content(s, film)[2] // 2, dy))
    quiet(app)
    s.cmd("focus", 1, film)
    bea = Guest(s)
    bea.may(film)
    for dy in range(4, 60, 8):
        bea.click("film", content(s, film)[2] // 2, dy)
    quiet(app)
    works(s, app, tablet, film)


test_who_cannot_use_a_window_on_the_mac.env = HERE


def test_a_click_for_the_mac_comes_to_nothing(s):
    """Between when the button goes down and when it is let go of everything stays as it is, or it was no
    click. It is not made up for, neither then nor later."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    other = app.film("other", size=(300, 200))
    s.cmd("place", film, 300, 200)
    s.cmd("place", other, 1100, 500)
    pointer = next(d["id"] for d in s.cmd("devices")["devices"] if d["kind"] == "pointer")
    two = s.new_cursor("two")

    def nothing(what, back=lambda: None):
        rests(s, app, film)
        rests(s, app, other, "other")
        s.cmd("focus", 1, film)
        app.listen()
        tablet.move(*button(s, film))
        tablet.button(1)
        assert tablet.sync()
        what()
        tablet.button(0)
        assert tablet.sync()
        quiet(app, "asked", "button")
        back()
        works(s, app, tablet, film)

    nothing(lambda: (also(app, "state", "film", NONE), also(app, "state", "film", OFFERED)))
    nothing(lambda: also(app, "state", "film", WAITING), lambda: app.do("state", "film", OFFERED))
    nothing(lambda: s.cmd("place", film, 302, 200))
    nothing(lambda: (s.cmd("place", film, 340, 200), time.sleep(LINGER), s.cmd("place", film, 302, 200),
                     time.sleep(LINGER)))
    nothing(lambda: s.cmd("desktop", 1, 2), lambda: s.cmd("desktop", 1, 1))
    nothing(lambda: s.cmd("focus", 1, other))
    nothing(lambda: press(keys, KEY_A))
    nothing(lambda: (tablet.wheels(0), tablet.sync()))
    nothing(lambda: screen(s, "scale", "1.25"), lambda: (screen(s, "scale", "1"), s.cmd("place", film, 302, 200),
                                                         time.sleep(LINGER)))
    nothing(lambda: s.cmd("set", "mac_handoff", "off"), lambda: switch_on(s, keys))
    nothing(lambda: lend(s, "windows=all", "claude"))
    nothing(lambda: s.cmd("output-add", "1024x768", "more"), lambda: s.cmd("output-remove", "more"))
    nothing(lambda: s.cmd("unshare", s.cmd("share", 1, "helper")["share"]["id"]))
    nothing(lambda: (s.cmd("attach", pointer, two), s.cmd("attach", pointer, 1)))
    nothing(lambda: s.cmd("lock"), lambda: s.type(1, "test\n"))
    nothing(lambda: (s.cmd("lock"), s.type(1, "test\n"), time.sleep(LINGER)))

    # It is pulled out: what it lets go of by that is no click. And one that is plugged in there is another one.
    # (Even before qoo hears that it has gone the kernel has it no more: see qoo_device_there.)
    gone = os.path.join(s.runtime, "qoo-pulled-out")
    nothing(lambda: open(gone, "w").close(), lambda: os.unlink(gone))
    app.listen()
    tablet.move(*button(s, film))
    tablet.button(1)
    assert tablet.sync()
    tablet.line.close()
    again = plugged(s, "QEMU QEMU USB Tablet", 1, maker=VM)
    again.move(*button(s, film))
    again.button(0)
    assert again.sync()
    quiet(app, "asked", "button")
    works(s, app, again, film)

    # The window goes, and then the program wants no more of it.
    again.move(*button(s, film))
    again.button(1)
    assert again.sync()
    app.do("drop", "film")
    again.button(0)
    assert again.sync()
    works(s, app, again, other, "other")
    again.move(*button(s, other))
    again.button(1)
    assert again.sync()
    app.do("leave-it", "-")
    again.button(0)
    assert again.sync()
    s.alive()


test_a_click_for_the_mac_comes_to_nothing.env = {**HERE, "QOO_LOCK_PASSWORD": "test"}


def row_at(s):
    """The middle of that switch."""
    row = row_in_view(s, "mac_handoff")
    return row["x"] + row["width"] // 2, row["y"] + row["height"] // 2


def test_who_switches_that_on(s):
    """It is off by itself. An admin at the machine turns it on in Settings, with that window's own keyboard or its
    mouse, and nobody does it from elsewhere. Turning it off is no such matter. None of it is written down."""
    tablet, keys = hands(s)
    app = Shower(s)
    assert app.there() == "off"
    for word in "on", "yes":
        told = s.q.cmd("set", "mac_handoff", word)
        assert not told["ok"] and "in Settings" in told["error"], told
    s.cmd("set", "mac_handoff")
    app.do("number", "-", "042317")
    assert how(s) is None
    app.listen()
    switch_on(s, keys)
    wait_for(lambda: app.heard("handoffs") == ["handoffs on"], "it to hear of that")
    works(s, app, tablet, app.film())
    assert "mac_handoff" not in s.cmd("settings")["settings"]
    app.listen()
    s.cmd("set", "mac_handoff")
    wait_for(lambda: app.heard("handoffs") == ["handoffs off"] and not app.place(), "it to hear of that, too")
    # With the mouse of that window.
    app.listen()
    open_settings(s, keys)
    click(tablet, *row_at(s))
    wait_for(lambda: app.heard("handoffs") == ["handoffs on"], "that to count")
    # Off it goes for anybody who gets that far.
    s.cmd("sheet", 1, "settings", "general")
    click_row(s, "mac_handoff")
    wait_for(lambda: app.heard("handoffs") == ["handoffs on", "handoffs off"], "that to count")
    app.listen()
    s.cmd("set", "mac_handoff", "off")
    # Somebody with a screen of their own is not at that Mac: there is no such switch there, and no such page for
    # one who is no admin.
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("sheet", "settings", "general")
    assert "mac_handoff" not in [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    bea = Guest(s)
    assert "never an admin" in s.q.cmd("person", person(s, bea.cursor), "admin", "on")["error"]
    s.q.cmd("sheet", bea.cursor, "settings", "general")
    page = sheet(s, bea.cursor)
    assert not page or "mac_handoff" not in [r["id"] for r in page["rows"]]
    s.cmd("sheet", 1, "settings", "general")
    row = sheet_row(s, "mac_handoff")
    s.screenshot("general")
    no_admin(s, 1)
    page = sheet(s)
    if page and page["kind"] == "settings":
        s.cmd("click", 1, row["x"] + row["width"] // 2, row["y"] + 10)
    time.sleep(LINGER)
    assert not app.heard("handoffs")


test_who_switches_that_on.env = HERE


class AtTheSwitch:
    """The ways to "Use windows on this Mac": by hand, with the mouse and the keyboard of that window, and by what
    a program says at the control socket."""

    def __init__(self, s, sure=0.2):
        self.s, self.sure = s, sure  # (how long it takes at most until it is on)
        self.tablet, self.keys = hands(s)
        self.app = Shower(s)
        self.app.listen()

    def by_hand(self):
        open_settings(self.s, self.keys)

    def by_program(self):
        self.s.cmd("sheet", 1, "settings", "general")

    def hand_moves(self):
        self.tablet.move(*row_at(self.s))
        assert self.tablet.sync()

    def hand_presses(self):
        self.tablet.button(1)
        assert self.tablet.sync()

    def hand_lets_go(self):
        self.tablet.button(0)
        assert self.tablet.sync()

    def hand_clicks(self):
        self.hand_presses()
        self.hand_lets_go()

    def hand_goes(self):
        go_to_switch(self.s, self.keys)

    def hand_returns(self):
        press(self.keys, RETURN)

    def program_moves(self):
        self.s.cmd("move", 1, *row_at(self.s))

    def program_clicks(self):
        self.s.cmd("button", 1, "left")

    def program_goes(self):
        for _ in range(40):
            told = sheet(self.s)
            if told["selected"] >= 0 and told["rows"][told["selected"]]["id"] == "mac_handoff":
                return
            self.s.cmd("key", 1, "Down")
        raise AssertionError(f"no such row: {told}")

    def linger(self):
        time.sleep(self.sure)

    def yes(self, what):
        """It is on; and then off again, for the next."""
        wait_for(lambda: self.app.heard("handoffs"), what)
        self.s.cmd("sheet", 1, "close")
        self.s.cmd("set", "mac_handoff", "off")
        wait_for(lambda: self.app.heard("handoffs") == ["handoffs on", "handoffs off"], "that to count")
        self.app.listen()

    def no(self, opens, *does):
        """It stays off; and not for another reason: a click of that mouse does it, after all. Does it say what there is
        to do instead?"""
        opens()
        for what in does:
            what()
        self.linger()
        assert not self.app.heard("handoffs"), self.app.heard("handoffs")
        said = [r.get("label") or "" for r in sheet(self.s)["rows"]] if sheet(self.s) else []
        self.s.cmd("sheet", 1, "close")
        self.by_hand()
        self.hand_moves()
        self.hand_clicks()
        self.yes("the mouse of that window to do it")
        return any("press Return" in label for label in said)


def test_no_program_switches_that_on(s):
    """Settings can be opened, and clicked in, by what is said at the control socket. None of it turns this on: not by
    itself, nor by having the person there do the last of it."""
    at = AtTheSwitch(s)
    no, by_hand, by_program = at.no, at.by_hand, at.by_program
    # All of it by a program: and it says what there is to do.
    assert no(by_program, at.program_moves, at.program_clicks)
    assert no(by_hand, at.program_moves, at.program_clicks)
    assert not no(by_hand)
    no(by_hand, lambda: s.cmd("click", 1, *row_at(s)))
    no(by_hand, lambda: s.cmd("drag", 1, *row_at(s), *row_at(s)))
    for key in "Return", "space":
        no(by_program, at.program_goes, lambda: s.cmd("key", 1, key))
        no(by_hand, at.program_goes, lambda: s.cmd("key", 1, key))
    no(by_hand, at.program_goes, lambda: s.type(1, "\n"))
    # The last of it is by whoever is there, for another reason perhaps.
    no(by_program, at.program_goes, at.hand_returns)
    no(by_hand, at.program_goes, at.hand_returns)
    no(by_hand, at.program_moves, at.hand_returns)
    no(by_program, at.hand_goes, at.hand_returns)
    no(by_hand, at.hand_goes, lambda: s.cmd("key", 1, "Down"), lambda: s.cmd("key", 1, "Up"), at.hand_returns)
    no(by_hand, at.program_moves, at.hand_clicks)
    no(by_program, at.hand_moves, at.hand_clicks)
    # It is opened anew under their hands.
    no(by_hand, by_program, at.hand_goes, at.hand_returns)
    # Half of a click each.
    no(by_hand, at.hand_moves, lambda: s.cmd("button", 1, "left", "down"), at.hand_lets_go)
    no(by_hand, at.hand_moves, at.hand_presses, lambda: s.cmd("button", 1, "left", "up"), at.hand_lets_go)

    # There is one more row before it, and where it will be without that is somebody's pointer, or their keys.
    def place():
        return [r["id"] for r in sheet(s)["rows"]].index("mac_handoff"), row_at(s)

    by_hand()
    upper = place()
    (x, y), tablet = upper[1], at.tablet
    s.cmd("sheet", 1, "close")

    def more():
        s.cmd("set", "terminal", "there-is-no-such-one")
        by_hand()
        assert place()[0] > upper[0] and place()[1][1] > y

    def no_more():
        s.cmd("set", "terminal")
        wait_for(lambda: place() == upper, "it to go up")

    def to_its_place():
        while sheet(s)["selected"] < upper[0]:
            press(at.keys, DOWN)
        assert sheet(s)["selected"] == upper[0]

    no(more, lambda: (tablet.move(x, y), tablet.sync()), no_more, at.hand_clicks)
    no(more, lambda: (tablet.move(x, y), tablet.sync()), at.hand_presses, no_more, at.hand_lets_go)
    no(more, to_its_place, no_more, at.hand_returns)

    # A mouse that says only how far it went is a little off, by itself or as somebody presses it.
    no(by_hand, at.program_moves, lambda: (tablet.nudge(1, 0), tablet.sync()), at.hand_clicks)
    no(by_hand, at.program_moves, at.hand_presses, lambda: (tablet.nudge(1, 0), tablet.sync()), at.hand_lets_go)
    by_hand()
    s.cmd("move", 1, x - 40, y - 5)
    tablet.nudge(40, 5)
    at.hand_clicks()
    at.yes("one that went there to do it")
    by_hand()
    at.hand_goes()
    at.hand_returns()
    at.yes("the keyboard to do it")


test_no_program_switches_that_on.env = HERE


def test_typing_in_settings_before_that(s):
    """Settings has text to type, too. What somebody at the Mac has typed there themselves is no matter. What a program
    did to that text is its hand in it, also if it is theirs for the rest."""
    at = AtTheSwitch(s)
    no, by_hand, goes, returns, tablet, keys = at.no, at.by_hand, at.hand_goes, at.hand_returns, at.tablet, at.keys
    to_text = lambda: go_to_switch(s, keys, "screenshot")
    text = lambda: sheet_row(s, "screenshot")["value"]

    def spot(dx=0):
        row = row_in_view(s, "screenshot")
        return row["x"] + row["width"] - 60 + dx, row["y"] + row["height"] // 2

    def says(want):
        wait_for(lambda: text() == want, f"{want!r} there")
        s.cmd("set", "screenshot")

    by_hand()
    to_text()
    press(keys, *FOOT)
    says("foot")
    goes()
    returns()
    at.yes("the keyboard to do it, after some typing")
    by_hand()
    click(tablet, *spot())
    press(keys, *FOOT)
    at.hand_moves()
    at.hand_clicks()
    at.yes("the mouse to do it, after some typing")
    s.cmd("set", "screenshot")
    # All else is theirs: to go to that text, to leave it, and what comes after that.
    for does in (lambda: s.type(1, "foot"), lambda: s.cmd("key", 1, "Left"), lambda: s.cmd("click", 1, *spot()),
                 lambda: s.cmd("drag", 1, *spot(), *spot(-50))):
        no(by_hand, to_text, does, goes, returns)
        no(by_hand, to_text, lambda: press(keys, *FOOT), does, returns, at.hand_moves, at.hand_clicks)
        s.cmd("set", "screenshot")
    # They hold the button there, and a program draws the line along the text.
    no(by_hand, lambda: (tablet.move(*spot()), tablet.button(1), tablet.sync()), lambda: s.cmd("move", 1, *spot(-50)),
       at.hand_lets_go, goes, returns)
    # What is pasted comes from a program, when that likes.
    s.cmd("launcher", 1, "open")
    s.type(1, "words")
    for key in "ctrl+a", "ctrl+c", "Escape", "Escape":
        s.cmd("key", 1, key)
    assert not sheet(s)

    def paste():
        keys.key(CTRL, 1)
        hold(keys, HELD_CTRL)
        press(keys, KEY_V)
        keys.key(CTRL, 0)
        hold(keys, 0)
        says("words")

    assert no(by_hand, to_text, paste, goes, returns)


test_typing_in_settings_before_that.env = HERE


def test_what_was_clicked_before_the_rows_moved(s):
    """A click in Settings keeps what was being typed. That can take a row away, and the others go up, under a pointer
    that was at another one: it is that one that was clicked."""
    at = AtTheSwitch(s)
    at.by_hand()
    x, y = row_at(s)
    s.cmd("sheet", 1, "close")
    s.cmd("set", "terminal", "there-is-no-such-one")
    at.by_hand()
    over = [r for r in sheet(s)["rows"] if r["y"] <= y < r["y"] + r["height"]]
    assert row_at(s)[1] > y and [r["id"] for r in over] == ["screenshot"], over
    go_to_switch(s, at.keys, "terminal")
    at.keys.key(CTRL, 1)
    hold(at.keys, HELD_CTRL)
    press(at.keys, KEY_A)
    at.keys.key(CTRL, 0)
    hold(at.keys, 0)
    press(at.keys, *FOOT)
    at.app.listen()
    click(at.tablet, x, y)
    wait_for(lambda: s.cmd("settings")["settings"]["terminal"] == "foot", "the command to be kept")
    assert row_at(s) == (x, y), "that is where it is now"
    at.linger()
    assert not at.app.heard("handoffs") and not sheet_row(s, "mac_handoff")["on"]
    told = sheet(s)
    assert told["rows"][told["selected"]]["id"] == "screenshot", told


test_what_was_clicked_before_the_rows_moved.env = HERE


@on_it
def test_from_apps_to_that(s):
    """Apps leads to Settings, and the page about a site leads back to Apps. What counts is who opened Settings itself,
    and what is done in there. Asking where somebody types, which a phone's page does all the time, is nothing done."""
    at = AtTheSwitch(s)
    it = Computer(s, "chromium")
    no, keys, goes, returns = at.no, at.keys, at.hand_goes, at.hand_returns

    def chord(held, mask, key):
        keys.key(held, 1)
        hold(keys, mask)
        press(keys, key)
        keys.key(held, 0)
        hold(keys, 0)

    def card():
        """Apps, an address, and how to add that site."""
        chord(ALT, HELD_ALT, SPACE)
        for key in SITE:
            press(keys, key)
        assert sheet(s)["site"]["address"] == "https://a.ca", sheet(s)
        while sheet(s)["selected"] != sheet(s)["site"]["add_row"]:
            press(keys, DOWN)
        press(keys, RETURN)
        assert sheet_row(s, "answer"), sheet(s)

    def back():
        press(keys, LEFT)
        press(keys, RETURN)
        assert sheet(s)["query"] == "a.ca", sheet(s)

    def settings():
        """That typed in its place."""
        chord(CTRL, HELD_CTRL, KEY_A)
        for key in SETTINGS:
            press(keys, key)
        assert sheet(s)["query"] == "settings", sheet(s)

    def opens():
        press(keys, RETURN)
        assert sheet(s).get("page") == "general", sheet(s)

    card()
    back()
    settings()
    opens()
    goes()
    assert s.cmd("typing", 1)["in"] == "Settings"
    returns()
    at.yes("the keyboard to do it, from Apps")
    # A program chose Settings in there, or it puts Settings in the place of that page, or the other way round.
    no(card, back, settings, lambda: s.cmd("key", 1, "Return"), goes, returns)
    no(card, at.by_program, goes, returns)
    no(at.by_hand, goes, lambda: (s.cmd("launcher", 1, "open"), s.type(1, "a.ca"), s.cmd("key", 1, "Down")), returns)
    no(at.by_hand, goes, lambda: s.cmd("launcher", 1, "open"), at.by_program, returns)
    it.done()


test_from_apps_to_that.env = {**test_from_apps_to_that.env, **HERE}


def test_that_on_a_screen_of_another_size(s):
    """Settings is laid out anew if the screen has another size. What comes to be under a mouse that has not moved is
    nothing that it went to."""
    at = AtTheSwitch(s)
    small, wide = (("mode", size, "scale", "1") for size in ("1280x800", "1600x900"))
    screen(s, *wide)
    at.by_hand()
    x, y = row_at(s)
    s.cmd("sheet", 1, "close")

    def under():
        screen(s, *wide)
        wait_for(lambda: row_at(s) == (x, y), "it to be there")
        assert abs(s.cursors()[1]["x"] - x) < 2 and abs(s.cursors()[1]["y"] - y) < 2, s.cursors()

    def another():
        screen(s, *small)
        at.by_hand()
        assert row_at(s) != (x, y)
        s.cmd("move", 1, x, y)
        at.tablet.nudge(-30, 0)
        at.tablet.nudge(30, 0)
        assert at.tablet.sync()

    at.no(another, under, at.hand_clicks)
    at.no(another, at.hand_presses, under, at.hand_lets_go)
    s.alive()


test_that_on_a_screen_of_another_size.env = HERE


def test_that_is_off_whenever_qoo_starts(s):
    """It is for as long as this qoo runs. Nothing is written of it; and what a program may have written somewhere, in
    the file of what was chosen, in the config file or in the environment, does not have it on. The log says so, once."""
    from run import OUT
    kept = os.path.join(s.dir, "kept")
    env = {**HERE, "QOO_SETTINGS": kept, "QOO_CAN_RESTART": "1"}

    @contextlib.contextmanager
    def started(name, lines=0, config=None, **more):
        """Another qoo, in which it is off until a hand at that window has switched it on."""
        with contextlib.closing(Session(f"{s.name}-{name}", env={**env, **more}, config=config)) as q:
            tablet, keys = hands(q)
            app = Shower(q)
            assert app.there() == "off"
            app.do("hands", "-", 2)
            app.new("film", "size=600x400")
            app.do("part", "film-picture", "film", 0, 0, 600, 400, "2846c8")
            app.do("handoff", "film", "film-picture")
            app.do("state", "film", OFFERED)
            app.do("number", "-", "042317")
            film = titled(q, "film")["id"]
            x, y = button(q, film)
            time.sleep(LINGER)
            assert not app.place() and how(q) is None and near(q.pixel("off", x - 50, y), BLUE)
            switch_on(q, keys)
            works(q, app, tablet, film)
            app.do("number", "-", "042317")
            wait_for(lambda: how(q) == "up", "the number")
            log = read(os.path.join(OUT, f"{q.name}.log"))
            said = [line for line in log.splitlines() if "Use windows on this Mac" in line]
            assert len(said) == lines and "unknown setting" not in log, said
            yield q
            assert "handoff" not in read(kept), read(kept)

    def ends(q, *now):
        assert q.cmd("quit", "restart", *now)
        assert q.proc.wait(timeout=10) == 85

    with started("first") as q:
        q.cmd("set", "clock", "12")
        ends(q, "now")
    with started("again") as q:
        # (An app is asked to close first, and does.)
        q.spawn_window(1, "foot")
        ends(q)
    with open(kept, "a") as f:
        f.write("mac_handoff = on\n")
    with started("written", 1) as q:
        q.cmd("set", "clock", "24")
        ends(q, "now")
    with started("config", 1, config="mac_handoff = on\n") as q:
        ends(q, "now")
    with started("environment", 1, QOO_MAC_HANDOFF="on") as q:
        ends(q, "now")
    with open(kept, "a") as f:
        f.write("mac_handoff = on\n")
    with started("all", 1, config="mac_handoff = on\n", QOO_MAC_HANDOFF="on", QOO_DEFAULT_MAC_HANDOFF="on") as q:
        q.cmd("set", "clock", "12")
        ends(q, "now")
    # (That it is off is how it is: no word about that.)
    with started("no", config="mac_handoff = off\n", QOO_MAC_HANDOFF="off") as q:
        pass


def test_no_other_mouse_switches_that_on(s):
    """Nor do other mice and keyboards on that cursor: what a program passes on from that window, one that a program has
    made, and others that are plugged in."""
    at = AtTheSwitch(s)
    no, by_hand = at.no, at.by_hand
    nameless = Wire(os.path.join(s.runtime, "wayland-0"))
    nameless.mouse()
    spice = plugged(s, "qoo SPICE pointer", 3, bus=6, maker=SPICE, made=True)
    mice = [spice, plugged(s, "QEMU QEMU USB Tablet", 4, bus=6, maker=VM, made=True), plugged(s, "Plain Mouse", 5), nameless]
    keyboards = [plugged(s, "Some Keyboard", 6, keys=True),
                 plugged(s, "QEMU QEMU USB Keyboard", 7, maker=VM, keys=True, made=True)]
    for mouse in mice:
        mouse.move(500, 700)
        assert mouse.sync()
    for keys in keyboards:
        press(keys)
    for device in s.cmd("devices")["devices"]:
        if device["cursor"] != 1:
            s.cmd("attach", device["id"], 1)
    for mouse in mice:
        goes = lambda: (mouse.move(*row_at(s)), mouse.sync())
        assert no(by_hand, lambda: click(mouse, *row_at(s)))
        no(by_hand, goes, at.hand_returns)
        no(by_hand, goes, lambda: (mouse.button(1), mouse.sync()), at.hand_clicks, lambda: (mouse.button(0), mouse.sync()))
    for keys in keyboards:
        no(by_hand, at.hand_goes, lambda: press(keys, RETURN))
        no(by_hand, lambda: go_to_switch(s, keys), lambda: press(keys, RETURN))
        no(by_hand, lambda: go_to_switch(s, keys), at.hand_returns)
        no(lambda: open_settings(s, keys), at.hand_goes, at.hand_returns)
    # That window's pointer comes by way of qoo-spice, and is over the list while the keyboard does it: that is fine.
    by_hand()
    spice.move(*row_at(s))
    assert spice.sync()
    press(at.keys, DOWN)
    at.hand_goes()
    at.hand_returns()
    at.yes("the keyboard to do it")
    # While their cursor is on loan there is no such switch on it, not even for themselves.
    s.cmd("share", 1, "helper")
    at.by_program()
    page = sheet(s)
    assert not page or "mac_handoff" not in [r["id"] for r in page["rows"]]


test_no_other_mouse_switches_that_on.env = HERE


def test_switching_that_on_takes_a_moment(s):
    """It is on once it is certain that it was them: the mouse or the keyboard is still there then, their cursor was lent
    to nobody, and the screen was not locked."""
    at = AtTheSwitch(s, sure=1.0)
    no, by_hand = at.no, at.by_hand

    def lent():
        s.cmd("share", 1, "helper")

    def no_more_lent():
        at.linger()
        for share in s.cmd("shares")["shares"]:
            s.cmd("unshare", share["id"])

    no(by_hand, at.hand_goes, lent, at.hand_returns, no_more_lent)
    no(by_hand, at.hand_goes, at.hand_returns, lent, no_more_lent)
    lock, unlock = lambda: s.cmd("lock"), lambda: s.type(1, "test\n")
    no(by_hand, at.hand_goes, at.hand_returns, lock, at.linger, unlock)
    no(by_hand, at.hand_goes, at.hand_returns, lock, unlock)

    # It is pulled out with the button or the key down, or right after that.
    def other_mouse():
        at.tablet.line.close()
        at.linger()
        at.tablet = plugged(s, "QEMU QEMU USB Tablet", 1, maker=VM)

    def other_keyboard():
        at.keys.line.close()
        at.linger()
        at.keys = plugged(s, "QEMU QEMU USB Keyboard", 2, maker=VM, keys=True)
        press(at.keys)

    no(by_hand, at.hand_moves, at.hand_presses, other_mouse)
    no(by_hand, at.hand_moves, at.hand_clicks, other_mouse)
    no(by_hand, at.hand_goes, at.hand_returns, other_keyboard)
    gone = os.path.join(s.runtime, "qoo-pulled-out")  # (see qoo_device_there)
    goes, is_back = lambda: open(gone, "w").close(), lambda: os.unlink(gone)
    no(by_hand, at.hand_moves, at.hand_presses, goes, at.hand_lets_go, is_back)
    no(by_hand, at.hand_moves, at.hand_clicks, goes, at.linger, is_back)


test_switching_that_on_takes_a_moment.env = {**HERE, "QOO_LOCK_PASSWORD": "test", "QOO_HANDOFF_SURE_MS": "700"}


def test_who_is_told_where_a_macs_window_is(s):
    """Only the program that shows such windows, and none that an agent has started. It is told of its own."""
    wires = hands_on(s)
    assert Shower(s, "told-client").there() == "none"
    assert Shower(s, "qoo-mac-too").there() == "none"
    for how_much in ("windows=all",), ():
        share, agent = lend(s, *how_much, "claude")
        agent.its = share["cursor"]
        assert Shower(s, by=agent).there() == "none"
        # (Nor if it goes past the door that it was given, to where the programs of people go in.)
        assert Shower(s, by=agent, door=os.path.join(s.runtime, "wayland-0")).there() == "none"
    app, two = Shower(s), Shower(s)
    assert app.there() == two.there() == "on"
    app.film()
    two.film("other")
    assert not [line for line in two.said() if " film" in line.replace("-picture", "")]
    assert not [line for line in app.said() if " other" in line.replace("-picture", "")]
    # No other computer shows this one any more: then it is nowhere.
    app.listen()
    for wire in wires:
        wire.line.close()
    wait_for(lambda: app.heard("handoffs") == ["handoffs off"] and not app.place(), "that to be over")


test_who_is_told_where_a_macs_window_is.env = HERE


def test_a_window_in_use_on_the_mac(s):
    """It is dimmed, and says so. Nobody can click in it here; but it can be moved and closed as any other. An agent
    is told why."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    s.cmd("place", film, 300, 200)
    rests(s, app, film)
    x, y, width, height = content(s, film)
    tablet.move(1500, 850)
    assert tablet.sync()
    assert near(s.pixel("before", x + 50, y + 300), BLUE) and "on_mac" not in s.windows()[film]
    app.do("state", "film", AWAY)
    dimmed = wait_for(lambda: not near(p := s.pixel("away", x + 50, y + 300), BLUE, 20) and p, "it to be dimmed")
    assert sum(dimmed) < sum(BLUE) and s.windows()[film]["on_mac"] is True
    app.listen()
    click(tablet, x + 50, y + 300)
    click(tablet, *button(s, film))
    quiet(app, "asked", "button", "enter")
    share, agent = lend(s, "windows=all", "claude")
    told = agent.cmd("click", share["cursor"], x + 50, y + 300)
    assert refused(told) and "on the Mac" in told["error"], told
    s.cmd("tile", film, "left")
    wait_for(lambda: app.place() and content(s, film)[3] > 700, "it to fill that half")
    x, y, width, height = content(s, film)
    assert not near(s.pixel("tiled", x + 300, y + 390), BLUE, 20)
    app.do("state", "film", NONE)
    wait_for(lambda: near(s.pixel("back", x + 50, y + 300), BLUE), "it to be as it was")
    assert "on_mac" not in s.windows()[film]
    app.listen()
    click(tablet, x + 50, y + 300)
    wait_for(lambda: len(app.heard("button")) == 2, "a click")
    tablet.move(1500, 850)
    assert tablet.sync()
    # It is no longer so when that is switched off here, or when the program is no longer there to say it.
    app.do("state", "film", AWAY)
    wait_for(lambda: "on_mac" in s.windows()[film], "it to be in use there")
    s.cmd("set", "mac_handoff", "off")
    wait_for(lambda: near(s.pixel("off", x + 50, y + 300), BLUE), "it to be as it was")


test_a_window_in_use_on_the_mac.env = HERE


def how(s):
    """Is there a number to compare on the screen: None, "up", or "hidden"?"""
    return s.cmd("outputs")["outputs"][0].get("number")


def test_a_number_to_compare(s):
    """It is there for whoever is at the glass, for a minute at most, and only as long as everything is as it was.
    It takes no clicks. Nobody else can take it away, and nobody is told which one it is."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    under = app.new("under", "size=900x600")
    s.cmd("place", under, 350, 150)

    def up(digits="042317"):
        app.do("number", "-", digits)
        wait_for(lambda: how(s) == "up", "the number", 5)

    up()
    app.listen()
    click(tablet, 800, 450)
    wait_for(lambda: len(app.heard("button")) == 2, "a click on what is under it")
    app.do("number", "-")
    assert how(s) is None
    up()
    up("999999")  # (in its place)
    two = Shower(s)
    two.do("number", "-")
    assert how(s) == "up"

    def goes(what, back=lambda: None):
        up()
        what()
        wait_for(lambda: how(s) is None, "it to go", 3)
        back()
        time.sleep(LINGER)
        assert how(s) is None, "it came back"

    goes(lambda: s.cmd("lock"), lambda: s.type(1, "test\n"))
    goes(lambda: s.cmd("set", "mac_handoff", "off"), lambda: switch_on(s, keys))
    goes(lambda: s.cmd("output-add", "1024x768", "more"), lambda: s.cmd("output-remove", "more"))
    up()
    screen(s, "scale", "2")  # (it has its place on that, too)
    time.sleep(LINGER)
    assert how(s) == "up"
    screen(s, "scale", "1")
    s.cmd("lock")
    app.do("number", "-", "042317")
    assert how(s) is None
    s.type(1, "test\n")
    time.sleep(LINGER)
    assert how(s) is None, "one from while it was locked"
    up()
    wait_for(lambda: how(s) is None, "its time to be over", 6)  # (see QOO_MATCH_MS)
    up()
    app.do("leave-it", "-")
    wait_for(lambda: how(s) is None, "it to go with who wanted it", 2)
    two.do("number", "-", "042317")
    wait_for(lambda: how(s) == "up", "the other one's")
    s.cmd("close", under)
    for what in ("outputs", "windows", "layers", "notifications", "tips", "panel", "cursors", "devices", "people"):
        said = str(s.q.cmd(*((what, 1) if what == "panel" else (what,))))
        assert "042317" not in said and "042 317" not in said, what
    with open(s.log.name) as log:
        said = log.read()
    assert "042317" not in said and "042 317" not in said and "999999" not in said


test_a_number_to_compare.env = {**HERE, "QOO_LOCK_PASSWORD": "test", "QOO_MATCH_MS": "4000"}


def test_a_number_is_in_no_picture(s):
    """Not in one that a program takes of that screen, not in a screenshot, not in what an agent sees, and not on the
    screen of somebody else. It is not there meanwhile, whoever is at the glass is told why, and it comes back."""
    wires = hands_on(s)  # (they are there for as long as this is)
    app = Shower(s)
    app.new("under", "size=900x600")
    share, agent = lend(s, "windows=all", "claude")
    alex = Own(s, "Alex")
    bea = Guest(s)
    spot = (560, 340, 1040, 560)  # (where it is, and a little more)
    bare = None

    def grim():
        from PIL import Image
        with Image.open(s.screenshot("taken")) as image:
            return image.convert("RGB")

    takes = {
        "a program": grim,
        "a picture of the screen": lambda: shot_image(s.cmd("shot", "screen", "HEADLESS-1")),
        "a picture for a cursor": lambda: shot_image(s.cmd("shot", "cursor", 1)),
        "what an agent sees": lambda: shot_image(agent.cmd("shot", "cursor", share["cursor"])),
        "a screen of somebody's own": alex.picture,
        "what a guest sees": lambda: shot_image(s.cmd("shot", "audience", bea.id)),
    }
    for who, take in takes.items():
        shots = []
        for digits in (None, "042317", "888888"):
            app.do("number", "-", *([digits] if digits else []))
            if digits:
                wait_for(lambda: how(s) == "up", f"the number, before {who}", 5)
            shots.append(take().crop(spot))
            if digits and who in ("a program", "a picture of the screen"):
                assert how(s) == "hidden", who
        bare, one, other = (shot.tobytes() for shot in shots)
        assert one == other, f"which number it is can be seen: {who}"
        if who == "a program":
            assert one != bare, "nothing says why it is not there"
            shots[1].save(os.path.join(os.path.dirname(s.log.name), f"{s.name}-instead.png"))
        elif who in ("a screen of somebody's own", "what a guest sees"):
            assert one == bare, f"{who}: there is something of it"
    # Somebody looks at this screen all the time: then it is not there for as long as they do.
    app.do("number", "-")
    viewer = s.vnc_server(5944)
    for digits in "042317", "888888":
        viewer.frame()
        app.do("number", "-", digits)
        for _ in range(4):
            viewer.frame()
            assert how(s) == "hidden"
    viewer.close()
    s.helpers[-1].terminate()  # (it goes on for a while without anybody)
    wait_for(lambda: how(s) == "up", "it once nobody looks", 5)


test_a_number_is_in_no_picture.env = HERE


def test_a_number_while_pictures_come_and_go(s):
    """Somebody starts to look at this screen in the middle of it, stops, and does so again: the first picture they get
    has it no more, and neither has any other. It is there no longer for that, and nothing of it is left then."""
    wires = hands_on(s)  # (they are there for as long as this is)
    app = Shower(s)
    app.new("under", "size=900x600")
    ports = iter(range(5950, 5970))

    def part(viewer):
        pixel, _ = viewer.frame()
        return bytes(v for y in range(340, 560, 3) for x in range(560, 1040, 3) for v in pixel(x, y))

    def leave(viewer):
        viewer.close()
        s.helpers[-1].terminate()  # (it goes on for a while without anybody)

    viewer = s.vnc_server(next(ports))
    bare = part(viewer)
    leave(viewer)
    instead = None
    for digits in "042317", "888888":
        app.do("number", "-", digits)
        began = time.monotonic()
        for times in range(3):
            wait_for(lambda: how(s) == "up", f"the number, {times}", 5)
            viewer = s.vnc_server(next(ports))
            for frame in range(3):
                seen = part(viewer)
                assert how(s) == "hidden", (digits, times, frame)
                instead = instead or seen
                assert seen == instead != bare, (digits, times, frame)
            if times < 2:
                leave(viewer)
        # They go on looking until its time is over.
        while how(s):
            assert part(viewer) in (instead, bare), digits
            assert time.monotonic() - began < 15, "it is there for longer"
        assert time.monotonic() - began > 11.5
        assert part(viewer) == bare
        leave(viewer)
        time.sleep(1.5)
        assert how(s) is None, "it came back"


test_a_number_while_pictures_come_and_go.env = {**HERE, "QOO_MATCH_MS": "12000"}


def test_a_number_while_the_main_screen_is_shared(s):
    """A VNC port that is open, and that nobody is at, hides nothing. It is hidden while somebody is there."""
    wires = hands_on(s)  # (they are there for as long as this is)
    app = Shower(s)
    app.new("under", "size=900x600")
    door, _ = the_door(s, "--main", "HEADLESS-1", "--vnc", "127.0.0.1:0", "--slow", "3", "--most", "2")
    port = int(door.stdout.readline().rsplit(":", 1)[1])
    app.do("number", "-", "042317")
    for times in range(2):
        for _ in range(10):  # (a server that waits has it hidden at once, and for as long as it runs)
            wait_for(lambda: how(s) == "up", "the number, with nobody there", 5)
            time.sleep(0.05)
        assert not started_by(door)
        one = Vnc(port)
        one.frame()
        assert how(s) == "hidden" and (one.width, one.height) == (1600, 900), (how(s), one.width, one.height)
        two = Vnc(port)
        two.frame()
        # There is no room for a third, and those who are there do not notice.
        with socket.create_connection(("127.0.0.1", port), timeout=5) as third:
            assert third.recv(12) == b""
        one.close()
        wait_for(lambda: len(started_by(door)) == 1, "the server of the one who left to go")
        two.frame()
        assert how(s) == "hidden"
        two.close()
    wait_for(lambda: how(s) == "up", "the number, after they have left", 5)
    # Somebody who never answers does not keep the screen.
    with socket.create_connection(("127.0.0.1", port), timeout=8) as silent:
        assert silent.recv(12) == b"RFB 003.008\n" and silent.recv(12) == b""
    wait_for(lambda: how(s) == "up" and not started_by(door), "the number, after one who said nothing", 5)
    # The door goes, and what it had started for somebody with it.
    last = Vnc(port)
    last.frame()
    [server] = started_by(door)
    door.terminate()
    door.wait(10)
    assert not os.path.exists(f"/proc/{server}")
    last.close()
    wait_for(lambda: how(s) == "up", "the number, without the door", 5)


test_a_number_while_the_main_screen_is_shared.env = {**HERE, "QOO_MATCH_MS": "90000"}


def arm(keys):
    """Alt+U (Super+U, for most people): the next Return is for the window on the Mac."""
    keys.key(ALT, 1)
    hold(keys, HELD_ALT)
    press(keys, KEY_U)
    keys.key(ALT, 0)
    hold(keys, 0)


def typed(app, key=RETURN):
    """How often that key came to the app, down and up."""
    return [line for line in app.heard("struck") if line.split()[2] == str(key) and "already" not in line]


def returns(s, app, keys, film, cursor=1):
    """With the keyboard alone it works (again)."""
    rests(s, app, film)
    s.cmd("focus", cursor, film)
    app.listen()
    arm(keys)
    press(keys, RETURN)
    wait_for(lambda: app.asked(), "it to be asked for")
    quiet(app, "button")
    (by, x, y), = app.asked()  # (once)
    assert by == cursor and abs(x - content(s, film)[2] // 2) <= 1 and y == 11, app.asked()
    assert not typed(app), app.heard("struck")


def test_use_a_window_on_the_mac_by_keyboard(s):
    """Whoever has no mouse that will do presses Super+U, and then Return: that is one press of the control, in the
    middle of it. No other Return is, and every other one is the app's."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    s.cmd("place", film, 300, 200)
    rests(s, app, film)
    app.do("keys", "-")  # (it says which ones)
    s.cmd("focus", 1, film)
    app.listen()
    press(keys, RETURN)
    wait_for(lambda: len(typed(app)) == 2, "an ordinary Return")
    assert not app.asked()
    returns(s, app, keys, film)
    # That was it: the next one is the app's again.
    app.listen()
    press(keys, RETURN)
    wait_for(lambda: len(typed(app)) == 2, "an ordinary Return")
    quiet(app)
    # One that is held since before is let go of first, and the app hears of that.
    app.listen()
    keys.key(RETURN, 1)
    assert keys.sync()
    arm(keys)
    keys.key(RETURN, 0)
    assert keys.sync()
    wait_for(lambda: len(typed(app)) == 2, "the app to hear that it was let go of")
    quiet(app)
    app.listen()
    press(keys, RETURN)
    wait_for(lambda: len(app.asked()) == 1, "a fresh one to count")
    # Whoever has a Mac's shortcuts has it on Ctrl+Cmd+U.
    s.cmd("person", person(s, 1), "shortcuts", "mac")
    app.listen()
    for key in CTRL, SUPER:
        keys.key(key, 1)
    hold(keys, HELD_CTRL | HELD_SUPER)
    press(keys, KEY_U)
    for key in SUPER, CTRL:
        keys.key(key, 0)
    hold(keys, 0)
    press(keys, RETURN)
    wait_for(lambda: len(app.asked()) == 1, "that to count")
    assert not typed(app) and not typed(app, KEY_U), app.heard("struck")
    s.cmd("person", person(s, 1), "shortcuts", "qoo")
    # There is nothing to press: then that key is the app's, too.
    app.do("state", "film", NONE)
    app.listen()
    arm(keys)
    wait_for(lambda: typed(app, KEY_U), "the app to have it")
    app.do("state", "film", OFFERED)
    returns(s, app, keys, film)
    # What it says then does not depend on where the pointer is, though that and its name lie over it.
    x, y = button(s, film)
    shots = []
    for at in None, x - 80, x, x + 60:
        tablet.move(at or 1500, y if at else 800)
        assert tablet.sync()
        arm(keys)
        picture = shot_image(s.cmd("shot", "screen", "HEADLESS-1"))
        press(keys, ESCAPE)
        shots.append((at, [[picture.getpixel((x + dx, y + dy)) for dy in range(-10, 11)] for dx in range(-130, 130)]))
    for at, columns in shots[1:]:
        other = [dx for dx in range(-130, 130) if columns[dx + 130] != shots[0][1][dx + 130]]
        assert other and at - x - 20 <= other[0] and other[-1] <= at - x + 50, (at - x, other)


test_use_a_window_on_the_mac_by_keyboard.env = HERE


def test_a_key_for_the_mac_comes_to_nothing(s):
    """Whatever comes between Super+U and the end of that Return makes it nothing: and it has to be the keyboard of
    that window itself, all the time."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    other = app.film("other")
    s.cmd("place", film, 200, 200)
    s.cmd("place", other, 900, 200)
    app.do("keys", "-")
    returns(s, app, keys, film)

    def nothing(between, down=True, up=True):
        """Armed; then that; then a Return, or what is left of it."""
        rests(s, app, film)
        s.cmd("focus", 1, film)
        arm(keys)
        app.listen()
        between()
        keys.key(RETURN, 1) if down else None
        keys.key(RETURN, 0) if up else None
        assert keys.sync()
        quiet(app, "asked")
        said = [line.split()[3] for line in typed(app)]
        # (A Return that went down for this is never the app's, and of every other one it hears all.)
        assert said == ["down", "up"] * (len(said) // 2) and (down or not said), app.heard("struck")
        returns(s, app, keys, film)

    def midway(between):
        """... and with the Return already down."""
        def both():
            keys.key(RETURN, 1)
            assert keys.sync()
            between()
        nothing(both, down=False)

    def shifted():
        keys.key(SHIFT, 1)
        hold(keys, HELD_SHIFT)
        press(keys, RETURN)
        keys.key(SHIFT, 0)
        hold(keys, 0)

    def still_held(*held, mask=0):
        """What armed it is down yet, or something else is."""
        rests(s, app, film)
        s.cmd("focus", 1, film)
        for key in {KEY_A} & set(held):
            keys.key(key, 1)
        for key in ALT, KEY_U:
            hold(keys, HELD_ALT)
            keys.key(key, 1)
        for key in {ALT, KEY_U} - set(held):
            keys.key(key, 0)
        hold(keys, mask)
        app.listen()
        press(keys, RETURN)
        quiet(app, "asked")
        assert not typed(app), app.heard("struck")
        for key in held:
            keys.key(key, 0)
        hold(keys, 0)
        returns(s, app, keys, film)

    still_held(KEY_U)
    still_held(ALT, mask=HELD_ALT)
    still_held(ALT, KEY_U, mask=HELD_ALT)
    still_held(KEY_A)
    nothing(lambda: press(keys, ESCAPE))
    nothing(lambda: press(keys, KEY_A))
    nothing(shifted)
    places = iter(((220, 230), (700, 750), (240, 210), (800, 760)))
    for how in nothing, midway:
        how(lambda: s.cmd("focus", 1, other))
        how(lambda: (s.cmd("focus", 1, other), s.cmd("focus", 1, film)))
        how(lambda: click(tablet, 1500, 850))
        how(lambda: s.cmd("place", film, *next(places)))
        how(lambda: (app.do("state", "film", WAITING), app.do("state", "film", OFFERED)))
        how(lambda: (s.cmd("minimize", film), s.cmd("focus", 1, film)))
        how(lambda: s.cmd("unshare", s.cmd("share", 1, "helper")["share"]["id"]))
        how(lambda: (s.cmd("lock"), s.type(1, "test\n"), time.sleep(LINGER)))
        how(lambda: (tablet.wheels(0), tablet.sync()))
        how(lambda: (tablet.move(*next(places)), tablet.sync()))
        how(lambda: (screen(s, "scale", "1.25"), time.sleep(0.1), screen(s, "scale", "1")))
    midway(lambda: press(keys, KEY_A))
    # It repeats, as a keyboard may have it do: that is no second one, and not a fresh one.
    midway(lambda: (keys.key(RETURN, 1), keys.sync()))
    # Another keyboard, and one that a program has made, have no part in it.
    second = plugged(s, "Some Keyboard", 3, keys=True)
    made = plugged(s, "QEMU QEMU USB Keyboard", 2, maker=VM, keys=True, made=True)
    for stranger in second, made:
        press(stranger)
        for device in s.cmd("devices")["devices"]:
            if device["kind"] == "keyboard" and device["cursor"] != 1:
                s.cmd("attach", device["id"], 1)
        rests(s, app, film)
        s.cmd("focus", 1, film)
        app.listen()
        arm(stranger)
        press(stranger, RETURN)
        quiet(app)
        arm(keys)
        press(stranger, RETURN)
        quiet(app)
        arm(stranger)
        press(keys, RETURN)
        quiet(app)
    returns(s, app, keys, film)
    # Nor what is said at the control socket.
    app.listen()
    s.q.cmd("key", 1, "alt+u")
    s.q.cmd("key", 1, "Return")
    quiet(app)
    arm(keys)
    s.q.cmd("key", 1, "Return")
    quiet(app)
    returns(s, app, keys, film)
    # It takes too long.
    arm(keys)
    time.sleep(6.3)
    app.listen()
    press(keys, RETURN)
    wait_for(lambda: len(typed(app)) == 2, "an ordinary Return")
    quiet(app)
    # It is switched off in between.
    s.cmd("focus", 1, film)
    arm(keys)
    keys.key(RETURN, 1)
    assert keys.sync()
    app.listen()
    s.cmd("set", "mac_handoff", "off")
    keys.key(RETURN, 0)
    assert keys.sync()
    quiet(app)
    switch_on(s, keys)
    returns(s, app, keys, film)
    # It is pulled out with the Return down, and there is another one in its place. (See qoo_device_there, too.)
    gone = os.path.join(s.runtime, "qoo-pulled-out")
    rests(s, app, film)
    arm(keys)
    keys.key(RETURN, 1)
    assert keys.sync()
    open(gone, "w").close()
    app.listen()
    keys.key(RETURN, 0)
    assert keys.sync()
    os.unlink(gone)
    quiet(app)
    returns(s, app, keys, film)
    arm(keys)
    keys.key(RETURN, 1)
    assert keys.sync()
    app.listen()
    keys.line.close()
    again = plugged(s, "QEMU QEMU USB Keyboard", 2, maker=VM, keys=True)
    again.key(RETURN, 0)
    assert again.sync()
    quiet(app)
    press(again)
    returns(s, app, again, film)


test_a_key_for_the_mac_comes_to_nothing.env = {**HERE, "QOO_LOCK_PASSWORD": "test"}


def test_a_held_key_is_none_for_the_mac(s):
    """A Return that is down since before is not the one that the window waits for, however often that keyboard says it
    is down; nor is there one for as long as Super+U is held. It is let go of first, and then the next one counts."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    s.cmd("place", film, 300, 200)
    app.do("keys", "-")
    returns(s, app, keys, film)

    def says_again(*codes):
        """As a keyboard may that repeats them itself."""
        for _ in range(12):
            for code in codes:
                keys.key(code, 1)
            assert keys.sync()
            time.sleep(0.05)

    for again in False, True:
        rests(s, app, film)
        s.cmd("focus", 1, film)
        app.listen()
        keys.key(RETURN, 1)
        assert keys.sync()
        arm(keys)
        if again:
            says_again(RETURN)
        keys.key(RETURN, 0)
        assert keys.sync()
        quiet(app, "asked")
        # (It is the app's, that knows it to be down.)
        said = [line.split()[3] for line in typed(app)]
        assert said[0] == "down" and said[-1] == "up", app.heard("struck")
        returns(s, app, keys, film)
    # Super+U, and it stays down.
    rests(s, app, film)
    app.listen()
    keys.key(ALT, 1)
    hold(keys, HELD_ALT)
    says_again(KEY_U)
    press(keys, RETURN)
    says_again(KEY_U, RETURN)
    for key in RETURN, KEY_U, ALT:
        keys.key(key, 0)
    hold(keys, 0)
    quiet(app, "asked")
    returns(s, app, keys, film)
    s.alive()


test_a_held_key_is_none_for_the_mac.env = HERE


def test_what_lies_over_use_on_this_mac(s):
    """What is to be pressed is seen when it is, and until it counts. It does not matter whether what lies over it
    would take a click. With the keyboard it is all of it that has to be seen."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    two = s.new_cursor("two")
    s.cmd("place", film, 500, 400)  # (the number comes in the middle of the screen, over it)
    front = app.new("front", "size=300x200")
    x, y = button(s, film)

    def lay(front_x):
        s.cmd("place", front, front_x, y - 120)
        s.cmd("focus", 1, film)
        rests(s, app, film)

    def panel():
        also(app, "panel", "veil", "overlay")
        also(app, "cover-bar", "veil")
        also(app, "through", "veil")
        also(app, "size", "veil", 1000, 700)

    def drop_panel():
        app.do("drop", "veil")

    def number():
        also(app, "number", "-", "042317")
        assert how(s) == "up"

    def comes(what, away, mouse=True):
        """It is there before all of that; or it comes in the middle, or just before it would count."""
        for when in range(3) if mouse else ():
            app.listen()
            tablet.move(x, y)
            for at, button_is in (0, 1), (1, 0), (2, None):
                what() if when == at else None
                tablet.button(button_is) if button_is is not None else None
                assert tablet.sync()
            time.sleep(LATER)
            assert not app.heard("asked"), (when, "mouse")
            away()
            rests(s, app, film)
        for when in range(4):
            s.cmd("focus", 1, film)
            tablet.move(1500, 800)
            assert tablet.sync()
            app.listen()
            for at, does in enumerate((lambda: arm(keys), lambda: keys.key(RETURN, 1), lambda: keys.key(RETURN, 0),
                                       lambda: None)):
                what() if when == at else None
                does()
                assert keys.sync()
            time.sleep(LATER)
            assert not app.heard("asked"), (when, "keyboard")
            away()
            rests(s, app, film)

    def comes_and_goes(what, away):
        """It is over it for a moment, and not when that is let go of."""
        for down, up in ((lambda: tablet.button(1), lambda: tablet.button(0)),
                         (lambda: (arm(keys), keys.key(RETURN, 1)), lambda: keys.key(RETURN, 0)),
                         (lambda: arm(keys), lambda: press(keys, RETURN))):
            s.cmd("focus", 1, film)
            tablet.move(x, y)
            app.listen()
            down()
            assert tablet.sync() and keys.sync()
            for does in what, away:
                does()
                time.sleep(0.15)
            up()
            assert tablet.sync() and keys.sync()
            time.sleep(LATER)
            assert not app.heard("asked")
            rests(s, app, film)

    lay(x - 150)
    comes(lambda: s.cmd("focus", two, front), lambda: s.cmd("focus", 1, film))  # (another window)
    comes(panel, drop_panel)
    comes(number, lambda: also(app, "number", "-"))
    comes_and_goes(panel, lambda: also(app, "drop", "veil"))
    comes_and_goes(number, lambda: also(app, "number", "-"))
    # It lies over the left end of it alone: the mouse is elsewhere.
    lay(x - 20 - s.windows()[front]["width"])
    partly = lambda: s.cmd("focus", two, front)
    comes(partly, lambda: s.cmd("focus", 1, film), mouse=False)
    partly()
    app.listen()
    click(tablet, x + 30, y)
    wait_for(lambda: app.asked(), "the rest of it to do")
    # (Then that key is the app's, as where there is nothing to press.)
    s.cmd("focus", 1, film)
    partly()
    app.do("keys", "-")
    app.listen()
    arm(keys)
    wait_for(lambda: typed(app, KEY_U), "the app to have that key")
    # A shadow hides nothing, nor do a pointer and its name.
    lay(x + 130)
    partly()
    s.cmd("move", two, x - 30, y)
    tablet.move(x, y)
    assert tablet.sync()
    app.listen()
    arm(keys)
    press(keys, RETURN)
    wait_for(lambda: app.asked(), "the shadow of a window to be no matter")
    s.cmd("move", two, 20, 700)
    works(s, app, tablet, film)


LATER = 1.0
test_what_lies_over_use_on_this_mac.env = {**HERE, "QOO_HANDOFF_SURE_MS": "700"}


def test_what_is_carried_over_use_on_this_mac(s):
    """A window that a mouse carries is put where it is once for a picture. Whether it lies over what is to be pressed
    goes by where it is now, between two pictures too: of this screen there is one in a second."""
    tablet, keys = hands_on(s)
    mouse = plugged(s, "Plain Mouse", 5)
    app = Shower(s)
    film = app.film()
    front = app.new("SSD-front", "size=300x200")
    s.cmd("place", film, 500, 400)
    x, y = button(s, film)
    s.cmd("place", front, x + 300, y - 100)
    two = s.new_cursor("two")
    mouse.move(20, 700)
    assert mouse.sync()
    s.cmd("attach", next(d["id"] for d in s.cmd("devices")["devices"] if d["called"] == "Plain Mouse"), two)
    screen(s, "mode", "1600x900@1")
    left, top, _, _ = content(s, front)
    at = left + 120, top - 12  # (on its title)
    aside, over = (at[0] + 30, at[1]), (at[0] - 400, at[1])

    def carry(to):
        mouse.move(*to)
        assert mouse.sync()

    carry(at)
    mouse.button(1)
    carry(aside)
    assert content(s, front)[0] == left + 30, content(s, front)
    down, up = lambda: tablet.button(1), lambda: tablet.button(0)
    armed, held, free = lambda: arm(keys), lambda: keys.key(RETURN, 1), lambda: keys.key(RETURN, 0)
    for does in (down, up), (armed, held, free):
        for when in range(len(does) + 1):
            s.cmd("focus", 1, film)
            s.cmd("focus", two, front)  # (which has it in front)
            tablet.move(x, y)
            assert tablet.sync()
            rests(s, app, film)
            time.sleep(1.1)  # (so the next picture is at once, and the one after that in a second)
            carry((aside[0] + 1, aside[1]))
            time.sleep(0.05)
            app.listen()
            for i, what in enumerate((*does, lambda: None)):
                if i == when:
                    carry(over)
                what()
                assert tablet.sync() and keys.sync()
            time.sleep(0.5)
            assert not app.heard("asked"), (len(does), when)
            assert content(s, front)[0] < x < content(s, front)[0] + 300
            carry(aside)
            works(s, app, tablet, film)
    mouse.button(0)
    assert mouse.sync()


test_what_is_carried_over_use_on_this_mac.env = {**HERE, "QOO_HANDOFF_SURE_MS": "300"}


def test_use_on_this_mac_while_qoo_is_to_end(s):
    """The note about what has to be closed first is over it like anything else. The windows of the Mac are not asked
    to close; and once qoo stays, all of it is as it was."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    app.do("hands", "-", 2)
    film = app.film(size=(300, 90))
    own = Told(s, 1, "letter")
    own.new("letter")
    s.cmd("place", titled(s, "letter")["id"], 100, 100)
    note = lambda: s.cursors()[1].get("exit_note")

    def ends():
        assert s.cmd("quit")["quit"]["state"] == "waiting"
        return wait_for(note, "the note about closing")

    def stays():
        b = next(b for b in note()["buttons"] if b["label"] == "Not now")
        click(tablet, b["x"] + b["width"] // 2, b["y"] + b["height"] // 2)
        wait_for(lambda: not note(), "qoo to stay")

    told = ends()
    stays()
    # So that its button is below the words of that note.
    frame = content(s, film)[0] - s.windows()[film]["x"], content(s, film)[1] - s.windows()[film]["y"]
    s.cmd("place", film, told["x"] + told["width"] // 2 - 150 - frame[0], told["y"] + 12 - frame[1])
    x, y = button(s, film)
    assert told["x"] < x - 90 and x + 90 < told["x"] + told["width"] and told["y"] < y - 11, (told, x, y)
    for does in (lambda: click(tablet, x, y), lambda: (arm(keys), press(keys, RETURN))):
        s.cmd("focus", 1, film)
        works(s, app, tablet, film)
        ends()
        app.listen()
        does()
        quiet(app)
        stays()
    s.cmd("focus", 1, film)
    rests(s, app, film)
    app.listen()
    arm(keys)
    ends()
    press(keys, RETURN)
    quiet(app)
    stays()
    works(s, app, tablet, film)
    assert own.said().count("close letter") == 4 and not [line for line in app.said() if line.startswith("close")]
    # What is beside the note can be used meanwhile.
    s.cmd("place", film, 300, 400)
    ends()
    works(s, app, tablet, film)
    stays()


test_use_on_this_mac_while_qoo_is_to_end.env = {**HERE, "QOO_EXIT_GRACE_MS": "80"}


def test_what_the_kernel_says_of_it(s):
    """What looks like qoo-mac and is in a box of its own is not taken for it: there, that name can be anybody's. And
    a machine that was asleep has let go of every button and key by itself."""
    made = os.path.join(s.dir, "kernel")
    asleep = os.path.join(s.dir, "asleep")
    with open(made + ".c", "w") as f:
        f.write(r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
int clock_gettime(clockid_t id, struct timespec *t) {
    static int (*real)(clockid_t, struct timespec *);
    if (!real) real = dlsym(RTLD_NEXT, "clock_gettime");
    int is = real(id, t);
    if (id == CLOCK_BOOTTIME && !access(getenv("ASLEEP"), F_OK)) t->tv_sec += 60;
    return is;
}
static int in_a_box(const char *path) {
    int pid;
    char exe[PATH_MAX] = {0}, link[64], end[8] = "";
    if (sscanf(path, "/proc/%d/ns/%7s", &pid, end) != 2 || strcmp(end, "mnt")) return 0;
    snprintf(link, sizeof(link), "/proc/%d/exe", pid);
    return readlink(link, exe, sizeof(exe) - 1) > 0 && strstr(exe, "/box/");
}
#define STAT(name, type) int name(const char *path, struct type *is) { \
    static int (*real)(const char *, struct type *); \
    if (!real) real = dlsym(RTLD_NEXT, #name); \
    int failed = real(path, is); \
    if (!failed && in_a_box(path)) is->st_ino++; \
    return failed; }
STAT(stat, stat)
STAT(stat64, stat64)
""")
    subprocess.run(["cc", "-Wall", "-shared", "-fPIC", "-o", made + ".so", made + ".c", "-ldl"], check=True)
    asan = os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"
    q = Session(s.name + "-told", env={**HERE, "LD_PRELOAD": made + ".so", "ASLEEP": asleep, "ASAN_OPTIONS": asan})
    try:
        tablet, keys = hands_on(q)
        os.mkdir(os.path.join(q.dir, "box"))
        os.mkdir(os.path.join(q.dir, "other"))
        assert Shower(q, "box/qoo-mac").there() == "none"
        assert Shower(q, "other/qoo-mac").there() == "on"
        app = Shower(q)
        film = app.film()
        q.cmd("place", film, 300, 200)
        works(q, app, tablet, film)
        for sleeps in True, False:
            for down, up in ((lambda: tablet.button(1), lambda: tablet.button(0)),
                             (lambda: (arm(keys), keys.key(RETURN, 1)), lambda: keys.key(RETURN, 0))):
                rests(q, app, film)
                q.cmd("focus", 1, film)
                tablet.move(*button(q, film))
                down()
                assert tablet.sync() and keys.sync()
                app.listen()
                open(asleep, "w").close() if sleeps else None
                up()
                assert tablet.sync() and keys.sync()
                quiet(app) if sleeps else wait_for(lambda: app.asked(), "it to be asked for")
                os.unlink(asleep) if sleeps else None
    finally:
        q.close()
    # The same with a box that is one, where a program may make one.
    box = ["unshare", "--user", "--map-current-user", "--mount"]
    if subprocess.run([*box, "true"], capture_output=True).returncode:
        print("    (no program may have a mount namespace of its own here: that was the pretended one alone)")
        return
    wires = hands_on(s)  # (they are there for as long as this is)
    assert Shower(s).there() == "on"
    assert Shower(s, "boxed/qoo-mac", box=" ".join(box)).there() == "none"


test_what_the_kernel_says_of_it.env = HERE
