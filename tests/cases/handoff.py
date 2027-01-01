"""A window of a Mac that is used on that Mac itself: src/handoff.c, and src/match.c."""
import os
import shutil
import time

from support import (
    Guest, Own, Told, Wire, click_row, lend, near, no_admin, person, plugged, refused, settled, sheet, sheet_row, shot_image,
    titled, wait_for,
)
from cases.cliplink import SPICE, VM, hands, press

ON = {"QOO_TEST_LOCAL_INPUT": "1", "QOO_MAC_HANDOFF": "on"}
NONE, OFFERED, WAITING, AWAY = range(4)
BLUE = (40, 70, 200)
KEY_A, SHIFT, HELD_SHIFT = 30, 42, 1
KEY_U, RETURN, ESCAPE, ALT, HELD_ALT = 22, 28, 1, 56, 8
CTRL, SUPER, HELD_CTRL, HELD_SUPER = 29, 125, 4, 64
LINGER = 0.35  # longer than it takes qoo to say that something has come to rest


class Shower(Told):
    """It shows windows of a Mac, as qoo-mac does: qoo knows that one by the name of its file."""

    def __init__(self, s, name="qoo-mac", by=None, door=None):
        def start(command):
            program, rest = command.split(" ", 1)
            its = os.path.join(s.dir, name)
            if not os.path.exists(its):
                shutil.copy(program, its)
            past = f"env WAYLAND_DISPLAY={door} " if door else ""
            (by or s).cmd("spawn", by.its if by else 1, text=f"{past}{its} {rest}")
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
    wait_for(lambda: app.place(name) and app.place(name)[1:5] == content(s, window), f"{name} to be at rest")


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


def switch_on(s):
    """As an admin at this machine does."""
    s.cmd("sheet", 1, "settings", "general")
    assert sheet_row(s, "mac_handoff")["on"] is False
    click_row(s, "mac_handoff")
    wait_for(lambda: sheet_row(s, "mac_handoff")["on"], "it to be on")
    s.cmd("sheet", 1, "close")


def test_where_a_macs_window_is(s):
    """The program that shows it is told where its picture is on the screen: once it is at rest, and only while
    all of it is there as it is. It hears at once that this is no longer so, and nothing while only
    the picture changes."""
    wires = hands(s)  # (they are there for as long as this is)
    app = Shower(s)
    assert app.there() == "on"
    film = app.film()
    where = lambda: app.place() and app.place()[1:]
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
        wait_for(lambda: app.place() and where() == says(), "it to be back")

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
    wait_for(lambda: app.place() and where() == says(), "it to be let go of")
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


test_where_a_macs_window_is.env = {**ON, "QOO_LOCK_PASSWORD": "test"}


def test_use_a_window_on_the_mac(s):
    """Whoever is at the window of this machine presses "Use on this Mac". The program hears that, once, with who
    it was and where. Nothing else happens: no window goes to the front, and the app hears of no click."""
    tablet, keys = hands(s)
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


test_use_a_window_on_the_mac.env = ON


def test_who_cannot_use_a_window_on_the_mac(s):
    """Only the mouse of that window itself will do. Not one that a program has made, whatever it calls itself,
    and though it moves the same cursor: not qoo-spice's tablet, nor a pointer without a name, nor another mouse
    that is plugged in. Nobody from elsewhere, no agent, and nothing that is said at the control socket."""
    tablet, keys = hands(s)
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


test_who_cannot_use_a_window_on_the_mac.env = ON


def test_a_click_for_the_mac_comes_to_nothing(s):
    """Between when the button goes down and when it is let go of everything stays as it is, or it was no
    click. It is not made up for, neither then nor later."""
    tablet, keys = hands(s)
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
    nothing(lambda: s.cmd("set", "mac_handoff", "off"), lambda: switch_on(s))
    nothing(lambda: lend(s, "windows=all", "claude"))
    nothing(lambda: s.cmd("output-add", "1024x768", "more"), lambda: s.cmd("output-remove", "more"))
    nothing(lambda: s.cmd("unshare", s.cmd("share", 1, "helper")["share"]["id"]))
    nothing(lambda: (s.cmd("attach", pointer, two), s.cmd("attach", pointer, 1)))
    nothing(lambda: s.cmd("lock"), lambda: s.type(1, "test\n"))
    nothing(lambda: (s.cmd("lock"), s.type(1, "test\n"), time.sleep(LINGER)))

    # It is pulled out: what it lets go of by that is no click. And one that is plugged in there is another one.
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


test_a_click_for_the_mac_comes_to_nothing.env = {**ON, "QOO_LOCK_PASSWORD": "test"}


def test_who_switches_that_on(s):
    """It is off by itself. An admin at the machine turns it on in Settings, and nobody does it from elsewhere.
    Turning it off is no such matter."""
    tablet, keys = hands(s)
    app = Shower(s)
    assert app.there() == "off"
    told = s.q.cmd("set", "mac_handoff", "on")
    assert not told["ok"] and "in Settings" in told["error"], told
    app.do("number", "-", "042317")
    assert how(s) is None
    app.listen()
    switch_on(s)
    wait_for(lambda: app.heard("handoffs") == ["handoffs on"], "it to hear of that")
    works(s, app, tablet, app.film())
    app.listen()
    s.cmd("set", "mac_handoff", "off")
    wait_for(lambda: app.heard("handoffs") == ["handoffs off"] and not app.place(), "it to hear of that, too")
    # Somebody with a screen of their own is not at that Mac: there is no such switch there, and no such page for
    # one who is no admin.
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("sheet", "settings", "general")
    assert "mac_handoff" not in [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    s.cmd("sheet", 1, "settings", "general")
    row = sheet_row(s, "mac_handoff")
    s.screenshot("general")
    no_admin(s, 1)
    page = sheet(s)
    if page and page["kind"] == "settings":
        s.cmd("click", 1, row["x"] + row["width"] // 2, row["y"] + 10)
    time.sleep(LINGER)
    assert app.heard("handoffs") == ["handoffs off"]


test_who_switches_that_on.env = {"QOO_TEST_LOCAL_INPUT": "1"}


def test_who_is_told_where_a_macs_window_is(s):
    """Only the program that shows such windows, and none that an agent has started. It is told of its own."""
    wires = hands(s)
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


test_who_is_told_where_a_macs_window_is.env = ON


def test_a_window_in_use_on_the_mac(s):
    """It is dimmed, and says so. Nobody can click in it here; but it can be moved and closed as any other. An agent
    is told why."""
    tablet, keys = hands(s)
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


test_a_window_in_use_on_the_mac.env = ON


def how(s):
    """Is there a number to compare on the screen: None, "up", or "hidden"?"""
    return s.cmd("outputs")["outputs"][0].get("number")


def test_a_number_to_compare(s):
    """It is there for whoever is at the glass, for a minute at most, and only as long as everything is as it was.
    It takes no clicks. Nobody else can take it away, and nobody is told which one it is."""
    tablet, keys = hands(s)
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
    goes(lambda: s.cmd("set", "mac_handoff", "off"), lambda: switch_on(s))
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


test_a_number_to_compare.env = {**ON, "QOO_LOCK_PASSWORD": "test", "QOO_MATCH_MS": "4000"}


def test_a_number_is_in_no_picture(s):
    """Not in one that a program takes of that screen, not in a screenshot, not in what an agent sees, and not on the
    screen of somebody else. It is not there meanwhile, whoever is at the glass is told why, and it comes back."""
    wires = hands(s)  # (they are there for as long as this is)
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


test_a_number_is_in_no_picture.env = ON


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
    tablet, keys = hands(s)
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


test_use_a_window_on_the_mac_by_keyboard.env = ON


def test_a_key_for_the_mac_comes_to_nothing(s):
    """Whatever comes between Super+U and the end of that Return makes it nothing: and it has to be the keyboard of
    that window itself, all the time."""
    tablet, keys = hands(s)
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

    nothing(lambda: press(keys, ESCAPE))
    nothing(lambda: press(keys, KEY_A))
    nothing(shifted)
    places = iter(((220, 230), (240, 210)))
    for how in nothing, midway:
        how(lambda: s.cmd("focus", 1, other))
        how(lambda: (s.cmd("focus", 1, other), s.cmd("focus", 1, film)))
        how(lambda: click(tablet, 1500, 850))
        how(lambda: s.cmd("place", film, *next(places)))
        how(lambda: (app.do("state", "film", WAITING), app.do("state", "film", OFFERED)))
        how(lambda: (s.cmd("minimize", film), s.cmd("focus", 1, film)))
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
    switch_on(s)
    returns(s, app, keys, film)
    # It is pulled out with the Return down, and there is another one in its place.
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


test_a_key_for_the_mac_comes_to_nothing.env = ON
