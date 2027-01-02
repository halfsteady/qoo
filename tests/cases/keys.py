"""From window to window with Tab, and the shortcuts of a Mac's keyboard."""
import glob
import os
import struct
import time

from support import (
    Guest, Image_open, Own, Told, Typist, desktops, expect_file, lend, level, no_admin, overview, pick, row_in_view, screen_name,
    settled, sheet, sheet_row, shot_pixel, titled, wait_for,
)


COVERED = (0x33, 0x38, 0x45)  # what a program sees of what is somebody's own business


def switcher(s, cursor=1):
    """What that cursor has to choose from, once it shows."""
    def there():
        now = s.cmd("launcher", cursor)["launcher"]
        return now if now and now.get("kind") == "switcher" else None
    return wait_for(there, f"the switcher of cursor {cursor}")


def offered(now):
    """The titles of the windows on this desktop, and of those on the others."""
    return [[w["title"] for w in now["windows"] if w["here"] == here] for here in (True, False)]


def chosen(now):
    return now["windows"][now["selected"]]["title"]


def test_the_switcher(s):
    """Hold Alt: the windows come up in the order they were last used. What is let go on gets
    the keys, and nothing has moved until then."""
    app = Told(s, 1)
    one, two, three = (app.new(name) for name in ("one", "two", "three"))
    me = Typist(s, 60, 800)
    focus = lambda: s.cursors()[1]["focus"]
    order = lambda: [w["id"] for w in s.cmd("windows")["windows"]]
    assert me.cursor == 1 and focus() == three

    # A tap: the one before this, and back. Nothing shows for it.
    gen = s.cursors()[1]["launcher"]
    for expected in (two, three, two, three):
        me.tap("alt+tab")
        assert focus() == expected and not s.cmd("launcher", 1)["launcher"]
    assert gen is False

    # Held: a look at them all first. (The app hears nothing of it.)
    app.do("keys", "-")
    before = order()
    me.down("alt")
    me.tap("tab")
    now = switcher(s)
    assert offered(now) == [["three", "two", "one"], []] and chosen(now) == "two", now
    assert all(w["app"] and w["visible"] for w in now["windows"]), now
    for key, expected in (("tab", "one"), ("tab", "three"), ("tab", "two"), ("shift+tab", "three"),
                          ("shift+tab", "one"), ("left", "two"), ("right", "one"), ("home", "three"),
                          ("end", "one"), ("`", "two"), ("tab", "one")):
        me.tap(key)
        assert chosen(switcher(s)) == expected, key
    assert (focus(), order()) == (three, before)
    me.up("alt")
    assert focus() == one and not s.cmd("launcher", 1)["launcher"]
    assert not [line for line in app.heard("struck") if line.split()[2] not in ("56",)], app.heard("struck")
    wait_for(lambda: "typing one" in app.heard("typing"), "that window to have the keys")

    # What they were last in comes first the next time: one, three, two. From the back:
    me.tap("alt+shift+tab")
    assert focus() == two
    # Escape leaves all as it was, and the window has its keys again.
    me.down("alt")
    me.tap("tab")
    switcher(s)
    app.listen()
    me.tap("esc")
    assert not s.cmd("launcher", 1)["launcher"] and focus() == two
    me.up("alt")
    assert focus() == two
    me.tap("m")
    wait_for(lambda: "struck two 50 down 0" in app.heard("struck"), "its keys to be back")

    # Another key does nothing, and stays out of the windows. Return is as good as letting go.
    me.down("alt")
    me.tap("tab")
    switcher(s)
    app.listen()
    me.tap("m")
    me.tap("enter")
    assert focus() == one
    me.up("alt")
    assert focus() == one and not [l for l in app.heard("struck") if l.split()[2] == "50"]

    # One closes while it is up: it is not among them any more, nor picked.
    me.down("alt")
    me.tap("tab")
    assert chosen(switcher(s)) == "two"
    app.do("hide", "two")
    wait_for(lambda: offered(switcher(s)) == [["one", "three"], []], "it to go from the list")
    me.up("alt")
    assert focus() == three


test_the_switcher.env = {"QOO_AGENT_WINDOWS": None}


def test_the_switcher_with_a_mouse(s):
    """A press on one goes there. A pointer that only lies there when it comes up does not count."""
    app = Told(s, 1)
    one, two, three = (app.new(name) for name in ("one", "two", "three"))
    me = Typist(s, 800, 450)
    where = lambda title: next((w["x"] + w["width"] // 2, w["y"] + w["height"] // 2)
                               for w in switcher(s)["windows"] if w["title"] == title)
    me.down("alt")
    me.tap("tab")
    assert chosen(switcher(s)) == "two"  # (the pointer is on it or on none)
    me.move(*where("one"))
    assert me.sync()
    wait_for(lambda: chosen(switcher(s)) == "one", "what is pointed at to be lit")
    me.move(*where("three"))
    me.button(1)
    me.button(0)
    assert me.sync()
    assert s.cursors()[1]["focus"] == three and not s.cmd("launcher", 1)["launcher"]
    me.up("alt")
    assert s.cursors()[1]["focus"] == three

    # A press beside it puts it away; the wheel goes through them.
    me.down("alt")
    me.tap("tab")
    assert offered(switcher(s))[0] == ["three", "two", "one"]
    me.move(*where("two"))
    s.cmd("scroll", 1, 1)
    wait_for(lambda: chosen(switcher(s)) != "two", "the wheel to go on")
    me.move(30, 860)
    me.button(1)
    me.button(0)
    assert me.sync()
    assert not s.cmd("launcher", 1)["launcher"]
    me.up("alt")
    assert s.cursors()[1]["focus"] == three


def test_the_switcher_and_other_desktops(s):
    """Minimized windows are among them, and those on other desktops come last."""
    app = Told(s, 1)
    one, two = app.new("one"), app.new("two")
    s.cmd("desktop", 1, 2)
    far, away = app.new("far"), app.new("away")
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, two)
    s.cmd("minimize", two)
    me = Typist(s, 60, 800)
    assert s.cursors()[1]["focus"] == one
    me.down("super")
    me.tap("tab")
    now = switcher(s)
    assert offered(now) == [["one", "two"], ["away", "far"]] and chosen(now) == "two", now
    says = {w["title"]: w["says"] for w in now["windows"]}
    assert says["two"].startswith("Minimized") and says["far"].startswith("Desktop 2"), says
    me.up("super")
    assert s.cursors()[1]["focus"] == two and not s.windows()[two]["minimized"]

    me.down("super")
    me.tap("shift+tab")
    assert chosen(switcher(s)) == "far"
    assert desktops(s)[screen_name(s)][0] == 1
    me.up("super")
    assert desktops(s)[screen_name(s)][0] == 2 and s.cursors()[1]["focus"] == far

    # Of one app only: the key over Tab. There it goes on, and back with Shift.
    other = s.spawn_window(1, "foot -T terminal")["id"]
    me.tap("super+tab")
    assert s.cursors()[1]["focus"] == far
    me.tap("super+`")
    assert s.cursors()[1]["focus"] == away
    me.down("super")
    me.tap("`")
    now = switcher(s)
    assert now["same_app"] and offered(now) == [["away", "far"], ["two", "one"]], now
    me.tap("`")
    assert chosen(switcher(s)) == "two"
    me.tap("shift+`")
    assert chosen(switcher(s)) == "far"
    me.tap("esc")
    me.up("super")
    s.cmd("focus", 1, other)
    me.tap("super+`")
    assert s.cursors()[1]["focus"] == other  # (there is no other one)


test_the_switcher_and_other_desktops.env = {"QOO_MOD": "super"}


def test_two_switchers(s):
    """Two people go through the same windows side by side, each in the order of their own.
    A program's pictures have none of theirs."""
    app = Told(s, 1)
    one, two, three = (app.new(name) for name in ("one", "two", "three"))
    first = Typist(s, 700, 500)
    second = Typist(s, 900, 500)
    share, agent = lend(s, "helper")
    assert (first.cursor, second.cursor) == (1, 2)
    for window in (three, one):
        s.cmd("focus", 2, window)
    for who in (first, second):
        who.down("alt")
        who.tap("tab")
    mine, theirs = switcher(s, 1), switcher(s, 2)
    assert offered(mine)[0] == ["three", "two", "one"] and offered(theirs)[0] == ["one", "three", "two"]
    assert mine["x"] + mine["width"] <= theirs["x"] or theirs["x"] + theirs["width"] <= mine["x"] or \
        mine["y"] + mine["height"] <= theirs["y"] or theirs["y"] + theirs["height"] <= mine["y"], (mine, theirs)
    s.screenshot("two")
    seen = agent.cmd("shot", "cursor", share["cursor"])
    for now in (mine, theirs):
        assert shot_pixel(seen, now["x"] + 40, now["y"] + 40) == COVERED
    second.up("alt")
    assert s.cursors()[2]["focus"] == three and s.cursors()[1]["focus"] == three
    assert switcher(s, 1)["selected"] == 1  # (the other's choice changes nothing here)
    first.up("alt")
    assert s.cursors()[1]["focus"] == two


test_two_switchers.env = {"QOO_AGENT_WINDOWS": None}


def test_the_switcher_when_things_end(s):
    """Whoever locks the screen, or takes the keyboard away, chooses nothing by that."""
    app = Told(s, 1)
    one, two = app.new("one"), app.new("two")
    me = Typist(s, 60, 800)
    for shown in (False, True):
        me.down("alt")
        me.tap("tab")
        if shown:
            switcher(s)
        s.cmd("lock")
        assert not s.cmd("launcher", 1)["launcher"]
        me.up("alt")
        s.type(1, "test\n")
        wait_for(lambda: not s.cmd("locked")["locked"], "the lock to open")
        assert s.cursors()[1]["focus"] == two
    for shown in (False, True):
        s.cmd("focus", 1, two)
        me.down("alt")
        me.tap("tab")
        if shown:
            switcher(s)
        me.line.close()
        wait_for(lambda: not [d for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard" and
                              "synthetic" not in d["name"]], "the keyboard to go")
        time.sleep(0.3)
        assert not s.cmd("launcher", 1)["launcher"] and s.cursors()[1]["focus"] == two
        me = Typist(s, 60, 800)
    # Also when they have typed on another keyboard since.
    other = Typist(s, 60, 800)
    s.cmd("attach", next(d["id"] for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard" and
                         d["cursor"] == other.cursor), me.cursor)
    s.cmd("focus", 1, two)
    me.down("alt")
    me.tap("tab")
    switcher(s)
    other.tap("shift")
    assert other.sync()
    me.line.close()
    wait_for(lambda: not s.cmd("launcher", 1)["launcher"], "the switcher to go with its keyboard")
    assert s.cursors()[1]["focus"] == two
    me = other
    # Another popup that comes up first stays, and what is held goes nowhere.
    me.down("alt")
    me.tap("tab")
    s.cmd("sheet", 1, "settings")
    time.sleep(0.4)
    assert s.cmd("launcher", 1)["launcher"]["kind"] == "settings"
    me.up("alt")
    assert s.cursors()[1]["focus"] == two


test_the_switcher_when_things_end.env = {"QOO_LOCK_PASSWORD": "test"}


def test_the_switcher_for_others(s):
    """An agent goes through what it may use, in its own order; and what somebody else keeps to
    themselves is not among what a guest has to choose from."""
    app = Told(s, 1)
    mine = app.new("mine")
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    its = [None, None]
    for i, name in enumerate(("its-one", "its-two")):
        assert agent.cmd("spawn", cid, text=f"foot -T {name}")["ok"]
        its[i] = titled(s, name)["id"]
        wait_for(lambda: s.cursors()[cid]["focus"] == its[i], "it to be in its window")
    assert agent.cmd("key", cid, "alt", "down")["ok"]
    assert agent.cmd("key", cid, "Tab")["ok"]
    now = switcher(s, cid)
    assert offered(now) == [["its-two", "its-one"], []], now
    seen = agent.cmd("shot", "cursor", cid)
    assert s.cursors()[cid]["focus"] == its[1]
    assert shot_pixel(seen, now["x"] + 40, now["y"] + 40) != COVERED, "its own is in its picture"
    assert agent.cmd("key", cid, "alt", "up")["ok"]
    assert s.cursors()[cid]["focus"] == its[0]

    guest = Own(s, "Alex", "390x700")
    no_admin(s, guest.cursor)
    level(s, guest.cursor, "window", mine, "nothing")
    app.new("other")
    level(s, guest.cursor, "window", its[0], "use")
    level(s, guest.cursor, "window", its[1], "nothing")
    guest.cmd("key", "alt", "down")
    guest.cmd("key", "Tab")
    now = switcher(s, guest.cursor)
    titles = sum(offered(now), [])
    assert "mine" not in titles and "its-two" not in titles and {"its-one", "other"} <= set(titles), titles
    assert now["x"] >= 0 and now["x"] + now["width"] <= 390 and now["y"] + now["height"] <= 700
    # What is closed to them meanwhile goes from the list at once.
    level(s, guest.cursor, "window", its[0], "nothing")
    assert "its-one" not in sum(offered(switcher(s, guest.cursor)), [])
    guest.cmd("key", "alt", "up")


# ---- a Mac's shortcuts -------------------------------------------------------

SHIFT, CTRL, ALT, SUPER = 1, 4, 8, 64
HOME, UP, PAGE_UP, LEFT, RIGHT, END, DOWN, PAGE_DOWN, INSERT = 102, 103, 104, 105, 106, 107, 108, 109, 110
MODIFIERS = (29, 42, 56)  # Ctrl, Shift and Alt themselves


def mac(s, cursor=1, style="mac"):
    s.cmd("person", next(p["id"] for p in s.cmd("people")["people"] if p["cursor"] == cursor), "shortcuts", style)


def typist(s, app, *where, **more):
    """Somebody with a keyboard and a mouse, once the app has heard of the key that they press to
    begin with: it is none of those that come after this."""
    me = Typist(s, *where, **more)
    app.do("remember", "one")  # (for that it asks the compositor what else there is)
    return me


def struck(app, act):
    """The keys that an app hears of while that is done, and what is held with each: [(46, 4)].
    Each of them has to come up again, and with nothing held in the end."""
    app.do("remember", "one")  # (a key from before may still be on its way up)
    app.listen()
    act()
    def end():
        return app.heard("struck")[-1:] and app.heard("struck")[-1].split()[2:] == ["24", "up", "0"]
    wait_for(end, f"the last key in {app.heard('struck', 'held')}")
    keys = [line.split() for line in app.heard("struck")]
    down = [(int(k[2]), int(k[4])) for k in keys if k[3] == "down"]
    up = [int(k[2]) for k in keys if k[3] == "up"]
    assert sorted(code for code, _ in down) == sorted(up), keys
    assert down.pop() == (24, 0), keys  # (the o that ends it)
    return [k for k in down if k[0] not in MODIFIERS]


def hears(app, me, chords):
    for chord, expected in chords.items():
        heard = struck(app, lambda: (me.tap(chord), me.tap("o")))
        assert heard == ([expected] if expected else []), (chord, heard, expected)


ANYWHERE = {
    "super+c": (46, CTRL), "super+x": (45, CTRL), "super+v": (47, CTRL), "super+a": (30, CTRL),
    "super+z": (44, CTRL), "super+shift+z": (44, CTRL | SHIFT), "super+s": (31, CTRL), "super+w": (17, CTRL),
    "super+f": (33, CTRL), "super+shift+t": (20, CTRL | SHIFT), "super+n": (49, CTRL), "super+0": (11, CTRL),
    "super+equal": (13, CTRL), "super+minus": (12, CTRL), "super+enter": (28, CTRL),
    # The start and the end of a line, and of everything; with Shift from here to there.
    "super+left": (HOME, 0), "super+right": (END, 0), "super+shift+right": (END, SHIFT),
    "super+up": (HOME, CTRL), "super+down": (END, CTRL), "super+shift+up": (HOME, CTRL | SHIFT),
    # By words.
    "alt+left": (LEFT, CTRL), "alt+shift+right": (RIGHT, CTRL | SHIFT), "alt+backspace": (14, CTRL),
    "alt+up": (UP, ALT), "alt+b": (48, ALT), "super+backspace": (14, CTRL | SHIFT),
    # The tab beside this one.
    "super+shift+[": (PAGE_UP, CTRL), "super+shift+]": (PAGE_DOWN, CTRL), "super+alt+right": (PAGE_DOWN, CTRL),
    # What is not Command is what it always was.
    "ctrl+c": (46, CTRL), "c": (46, 0), "shift+left": (LEFT, SHIFT), "ctrl+super+c": (46, CTRL | SUPER),
}


def test_a_macs_shortcuts_in_apps(s):
    """Command does in an app what Ctrl does here, and moves about in text as on a Mac. The app
    hears of a key that comes up again, however they let go."""
    app = Told(s, 1)
    app.new("one")
    app.do("keys", "-")
    me = typist(s, app, 60, 800)
    # As long as nobody has said so, all is as it was.
    plain = {"super+c": (46, SUPER), "super+left": None, "alt+left": (LEFT, ALT), "alt+backspace": (14, ALT),
             "super+shift+[": (26, SUPER | SHIFT)}
    app.listen()
    for chord, expected in plain.items():
        heard = [k for k in struck(app, lambda: (me.tap(chord), me.tap("o"))) if k[0] != 125]
        assert heard == ([expected] if expected else []), (chord, heard)
    mac(s)
    hears(app, me, {**ANYWHERE, "super+1": (2, CTRL), "super+[": (26, CTRL), "super+alt+i": (23, CTRL | ALT)})

    # With Command down and no key it hears Ctrl: a click is what it is on a Mac.
    app.listen()
    me.down("super")
    wait_for(lambda: app.heard("held")[-1:] == ["held 4"], "Ctrl to be held")
    # A key that is another one stays that, with what goes with it, as long as it is down: the
    # app repeats it. With Shift from then on it goes on with that.
    me.down("left")
    wait_for(lambda: app.heard("held", "struck")[-2:] == ["held 0", f"struck one {HOME} down 0"], "Home")
    me.down("shift")
    wait_for(lambda: app.heard("held")[-1:] == ["held 1"], "Shift with it")
    me.up("shift")
    wait_for(lambda: app.heard("held")[-1:] == ["held 0"], "Home alone")
    me.up("left")
    wait_for(lambda: app.heard("held", "struck")[-3:] == [f"struck one {HOME} up 0", "struck one 29 down 0", "held 4"], "Ctrl again")
    me.up("super")
    wait_for(lambda: app.heard("held")[-1:] == ["held 0"], "nothing to be held")

    # Command comes up first, or the browser of a Mac never says that the letter did.
    for key, code in (("left", HOME), ("c", 46)):
        app.listen()
        me.down("super", key)
        me.up("super")
        wait_for(lambda: f"struck one {code} up 0" in app.heard("struck") or
                 f"struck one {code} up 4" in app.heard("struck"), "it to come up in the app")
        wait_for(lambda: app.heard("held")[-1:] == ["held 0"], "nothing to be held")
        app.listen()
        me.up(key)
        me.tap("o")
        wait_for(lambda: "struck one 24 up 0" in app.heard("struck"), "the next key")
        assert app.heard("struck") == ["struck one 24 down 0", "struck one 24 up 0"], app.heard("struck")

    # One that was down before goes on being down, and comes up when it does.
    app.listen()
    me.down("a")
    me.tap("super+c")
    me.up("a")
    wait_for(lambda: "struck one 30 up 0" in app.heard("struck"), "the first key")
    assert app.heard("struck") == ["struck one 30 down 0", "struck one 29 down 0", "struck one 46 down 4", "struck one 46 up 4",
                                   "struck one 29 up 4", "struck one 30 up 0"], app.heard("struck")
    # Two at once, each let go of by itself.
    app.listen()
    me.down("super", "left", "c")
    me.up("left", "c", "super")
    me.tap("o")
    wait_for(lambda: "struck one 24 up 0" in app.heard("struck"), "the last key")
    letters = [k for k in app.heard("struck") if int(k.split()[2]) not in MODIFIERS]
    assert letters[:4] == [f"struck one {HOME} down 0", "struck one 46 down 4",
                           f"struck one {HOME} up 4", "struck one 46 up 4"], app.heard("struck")

    # The window goes while the key is down that has it go: the next one hears nothing of that,
    # but that Command comes up.
    two = app.new("two")
    s.cmd("focus", 1, two)
    app.listen()
    me.down("super", "w")
    wait_for(lambda: "struck two 17 down 4" in app.heard("struck"), "the key")
    app.do("hide", "two")
    wait_for(lambda: "typing one" in app.said()[-8:], "the other one to have the keys")
    app.listen()
    me.up("w", "super")
    me.tap("o")
    wait_for(lambda: "struck one 24 up 0" in app.heard("struck"), "the next key")
    assert app.heard("struck") == ["struck one 29 up 4", "struck one 24 down 0", "struck one 24 up 0"], app.heard("struck")


test_a_macs_shortcuts_in_apps.env = {"QOO_MOD": "super"}


def held_down(app):
    """The keys that this app believes are down, by all it has been told since it was asked to
    say so. No key goes down twice, and none comes up that is not down."""
    down = None
    for line in app.said():
        what, *rest = line.split()
        if what == "typing":
            down = set()
        elif what == "nottyping":
            down = None
        elif what == "struck":
            code, how = int(rest[1]), rest[2]
            assert down is not None and (code in down) == (how == "up"), (line, down, app.said()[-20:])
            (down.remove if how == "up" else down.add)(code)
    return down


def at_rest(*apps):
    """No key is down any more, and nothing held, in any of them."""
    for app in apps:
        wait_for(lambda: not held_down(app) and app.heard("held", "nottyping")[-1:] != ["held 4"],
                 f"nothing to be held in {app.said()[-12:]}")


def test_command_is_a_key_of_ctrl(s):
    """An app hears of Command what it hears of Ctrl, to the letter: a key too, not only that
    something is held. (Or a link under a pointer that keeps still is none until it moves.)"""
    app = Told(s, 1)
    one = app.new("one")
    app.do("keys", "-")
    me = typist(s, app, 60, 800)
    w = s.windows()[one]["content"]
    me.move(w["x"] + 50, w["y"] + 50)
    click = lambda: (me.button(1), me.button(0))
    # With qoo's own it is what it says on it, and no Ctrl.
    me.tap("o")
    wait_for(lambda: app.heard("held", "struck")[-1:] == ["struck one 24 up 0"], "the first key")
    app.listen()
    me.down("super")
    me.up("super")
    wait_for(lambda: app.heard("held")[-1:] == ["held 0"], "nothing to be held")
    assert app.heard("held", "struck") == ["struck one 125 down 0", "held 64", "struck one 125 up 64", "held 0"], app.said()[-6:]

    mac(s)
    def heard(act, key):
        app.listen()
        act(key)
        me.tap("o")
        wait_for(lambda: app.heard("held", "struck")[-1:] == ["struck one 24 up 0"], "the last key")
        told, held = [], None
        for line in app.heard("held", "struck", "button"):
            if line != held:  # (what is held may be said again)
                told.append(line)
            held = line if line.startswith("held") else held
        return told
    ways = {
        "by itself": lambda key: me.tap(key),
        "a click": lambda key: (me.down(key), click(), me.up(key)),
        "a letter": lambda key: me.tap(key + "+c"),
        "two letters": lambda key: (me.down(key), me.tap("c"), me.tap("v"), me.up(key)),
        "with shift": lambda key: me.tap(key + "+shift+z"),
        "after shift": lambda key: me.tap("shift+" + key + "+z"),
        "a letter that was down": lambda key: (me.down("a"), me.down(key), me.up("a"), me.up(key)),
    }
    for name, way in ways.items():
        assert heard(way, "super") == heard(way, "ctrl"), (name, heard(way, "super"), heard(way, "ctrl"))
    assert heard(ways["a click"], "super") == [
        "struck one 29 down 0", "held 4", "button one down", "button one up", "struck one 29 up 4", "held 0",
        "struck one 24 down 0", "struck one 24 up 0"]
    # A key that is another one there: Ctrl is let go of for as long as that is down.
    assert heard(lambda key: me.tap("super+left"), "") == [
        "struck one 29 down 0", "held 4", "struck one 29 up 4", "held 0", f"struck one {HOME} down 0", f"struck one {HOME} up 0",
        "struck one 29 down 0", "held 4", "struck one 29 up 4", "held 0", "struck one 24 down 0", "struck one 24 up 0"]

    # Where Ctrl has changed places with Caps Lock it is the Ctrl key on the right.
    other = Typist(s, 60, 800, layout="us+ctrl(swapcaps)")
    s.cmd("focus", other.cursor, one)
    mac(s, other.cursor)
    app.listen()
    other.tap("x")
    wait_for(lambda: app.heard("held", "struck")[-1:] == ["struck one 45 up 0"], "their first key")
    app.listen()
    other.tap("super")
    wait_for(lambda: app.heard("held")[-1:] == ["held 0"], "nothing to be held")
    assert app.heard("held", "struck") == ["struck one 97 down 0", "held 4", "struck one 97 up 4", "held 0"], app.said()[-6:]
    held_down(app)


test_command_is_a_key_of_ctrl.env = {"QOO_MOD": "super"}


def test_command_is_let_go_of(s):
    """However they let go of it, and whatever else there is meanwhile, no app goes on
    believing that Ctrl is down, and none hears of it twice."""
    mac(s)
    app, far = Told(s, 1), Told(s, 1, "other")
    one, two, other = app.new("one"), app.new("two"), far.new("other")
    app.do("keys", "-")
    far.do("keys", "-")
    s.cmd("focus", 1, one)
    me = typist(s, app, 60, 800)
    focus = lambda: s.cursors()[1]["focus"]
    rest = lambda: at_rest(app, far)
    CTRL_KEY = {29}

    def holds(which=app):
        wait_for(lambda: held_down(which) == CTRL_KEY, f"Ctrl to be down in {which.said()[-8:]}")

    # They are in another window by the time it comes up: one of the same app, and another's.
    for to, there in ((two, app), (other, far)):
        s.cmd("focus", 1, one)
        me.down("super")
        holds()
        s.cmd("focus", 1, to)
        holds(there)
        assert there is app or held_down(app) is None
        me.up("super")
        rest()
    s.cmd("focus", 1, one)
    me.down("super")
    s.cmd("focus", 1, other)
    s.cmd("focus", 1, one)
    holds()
    me.up("super")
    rest()

    # qoo's own shortcuts, let go of in either order. The app hears no letter of them.
    app.listen()
    far.listen()
    for chord in ("tab", "`", "m", "space", "comma", "q", "shift+4"):
        for first in (0, 1):
            s.cmd("focus", 1, one)
            keys = ["super", *chord.split("+")]
            me.down(*keys)
            me.up(*(keys if first else reversed(keys)))
            me.tap("esc")
            wait_for(lambda: not s.cmd("launcher", 1)["launcher"], "that to close")
            rest()
    s.cmd("focus", 1, one)
    me.down("super")
    me.tap("tab")
    me.tap("esc")  # (they stay where they are, with Command still down)
    holds()
    me.up("super")
    rest()
    letters = {int(k.split()[2]) for k in app.heard("struck") + far.heard("struck")} - set(MODIFIERS)
    assert not letters - {1}, letters  # (Escape closes what is qoo's, and else is the app's)

    # Its own Ctrl key goes down and comes up while Command is down, and the other way about.
    for keys in (("super", "ctrl"), ("ctrl", "super")):
        for up in (keys, keys[::-1]):
            app.listen()
            me.down(*keys)
            me.up(up[0])
            holds()
            me.up(up[1])
            rest()

    # Two keyboards in the same hands: a letter on the other is that letter.
    first = me.keys
    me.keyboard(me.KEYMAP)
    second = me.keys
    def on(which, act, *names):
        me.keys, me.held = which, [n for n in names if act == me.up]
        act(*names)
    on(second, me.down, "shift")
    on(second, me.up, "shift")
    app.listen()
    on(first, me.down, "super")
    holds()
    on(second, me.down, "x")
    on(second, me.up, "x")
    wait_for(lambda: "struck one 45 up 0" in app.heard("struck"), "the letter")
    assert "struck one 45 down 0" in app.heard("struck"), app.heard("struck", "held")
    on(first, me.up, "super")
    rest()
    me.keys = first

    # Somebody else, with a keyboard of their own, types and clicks in the same window.
    you = typist(s, app, 900, 800)
    s.cmd("focus", you.cursor, one)
    me.tap("x")
    app.listen()
    me.down("super")
    holds()
    you.tap("v")
    wait_for(lambda: "struck one 47 up 0" in app.heard("struck"), "their letter")
    assert "struck one 47 down 0" in app.heard("struck"), app.heard("struck", "held")
    me.tap("c")
    wait_for(lambda: "struck one 46 up 4" in app.heard("struck"), "to copy")
    # The other way about: that one typed there last, and Command is what they press first.
    me.up("super")
    rest()
    you.tap("v")
    app.listen()
    me.down("super")
    holds()
    wait_for(lambda: app.heard("held")[-1:] == ["held 4"], "Ctrl to be held")
    assert app.heard("struck")[-1] == "struck one 29 down 0" and "held 64" not in app.heard("held"), app.heard("held", "struck")
    c = s.windows()[one]["content"]
    app.listen()
    s.cmd("click", you.cursor, c["x"] + 30, c["y"] + 30)
    wait_for(lambda: "button one up" in app.heard("button"), "their click")
    before = app.heard("held", "button")
    assert before[before.index("button one down") - 1] == "held 0", app.heard("held", "struck", "button")
    me.up("super")
    rest()

    # A menu has all the keys, and keeps them when they go elsewhere.
    s.cmd("focus", 1, one)
    s.cmd("click", 1, c["x"] + 30, c["y"] + 30)
    app.do("menu", "menu", "one")
    me.down("super")
    holds()
    me.up("super")
    wait_for(lambda: held_down(app) == set(), "it to come up in the menu")
    me.down("super")
    holds()
    s.cmd("focus", 1, other)
    wait_for(lambda: not held_down(app), "the menu not to have it any more")
    me.up("super")
    rest()
    app.do("shut", "menu")
    s.cmd("focus", 1, one)
    me.tap("x")
    rest()

    # The screen is locked meanwhile, or the desktop is another one.
    me.down("super")
    holds()
    s.cmd("lock")
    wait_for(lambda: held_down(app) is None, "the app not to be typed in")
    me.up("super")
    s.type(1, "test\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "it to be unlocked")
    rest()
    me.down("super")
    s.cmd("desktop", 1, 2)
    me.up("super")
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, one)
    me.tap("x")
    rest()

    # They carry something about, and let go of it before that is dropped.
    app.do("carry", "one")
    me.move(c["x"] + 60, c["y"] + 60)
    me.down("super")
    holds()
    me.button(1)
    me.move(c["x"] + 90, c["y"] + 80)
    me.move(c["x"] + 120, c["y"] + 80)
    me.up("super")
    me.move(60, 800)
    me.button(0)
    wait_for(lambda: app.heard("cancelled"), "it to be let go of")
    me.tap("x")
    rest()

    # They choose qoo's shortcuts while it is down; and the keyboard is unplugged.
    me.down("super")
    holds()
    mac(s, style="qoo")
    app.listen()
    me.up("super")
    wait_for(lambda: "struck one 29 up 4" in app.heard("struck"), "it to come up")
    mac(s)
    s.cmd("focus", 1, two)
    s.cmd("focus", 1, one)
    me.down("super")
    wait_for(lambda: app.heard("struck")[-1:] == ["struck one 29 down 0"], "Ctrl to be down")
    me.line.close()
    wait_for(lambda: app.heard("held", "struck", "nottyping")[-1] in ("held 0", "nottyping one"), "nobody to hold it")
    s.alive()


test_command_is_let_go_of.env = {"QOO_LOCK_PASSWORD": "test", "QOO_MOD": "super", "QOO_AGENT_WINDOWS": None}


def test_the_key_of_a_shortcut_is_nobodys(s):
    """It takes them to another window at once, and is still down then. That window does not
    hear that it is: nor would it ever hear that it comes up."""
    app = Told(s, 1)
    one, two = app.new("one"), app.new("two")
    app.do("keys", "-")
    me = typist(s, app, 60, 800)
    focus = lambda: s.cursors()[1]["focus"]
    code = lambda key: str(me.CODES[key])

    def goes(to, key, *held):
        app.listen()
        me.down(*held, key)
        wait_for(lambda: focus() == to and app.heard("typing"), f"to be in another window by {key}")
        me.up(key, *reversed(held))
        me.tap("o")
        wait_for(lambda: app.heard("struck")[-1:] == [f"struck {app.heard('typing')[-1].split()[1]} 24 up 0"], "the next key")
        assert code(key) not in [k.split()[2] for k in app.heard("struck")], app.heard("struck", "typing")
        assert held_down(app) == set(), app.said()[-12:]

    goes(one, "m", "super")  # (minimized)
    s.cmd("focus", 1, two)
    s.cmd("focus", 1, one)
    goes(two, "m", "super")
    me.tap("super+l")
    assert s.cmd("locked")["locked"]
    for letter in "test":
        me.tap(letter)
    goes(two, "enter")
    # All desktops in view: the window that is picked there, and one on the next desktop.
    s.cmd("focus", 1, one)
    s.cmd("focus", 1, two)
    overview(s, 1, "on")
    settled(s)
    for _ in range(2):
        if overview(s)["selected"] != one:
            me.tap("down")
    assert overview(s)["selected"] == one, overview(s)
    goes(one, "enter")
    s.cmd("desktop", 1, 2)
    three = app.new("three")
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, one)
    overview(s, 1, "on")
    app.listen()
    me.down("right")
    wait_for(lambda: "typing three" in app.heard("typing"), "to be on the next desktop")
    me.up("right")
    me.tap("esc")
    assert not overview(s)["open"] and focus() == three
    me.tap("o")
    wait_for(lambda: app.heard("struck")[-1:] == ["struck three 24 up 0"], "the next key")
    assert {k.split()[2] for k in app.heard("struck")} == {code("o")}, app.heard("struck", "typing")
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, two)
    # The switcher, and they stay where they are.
    me.down("super", "tab")
    me.up("tab")
    switcher(s)
    wait_for(lambda: held_down(app) is None, "the app not to be typed in")
    app.listen()
    me.down("esc")
    wait_for(lambda: app.heard("typing") == ["typing two"], "to be back")
    me.up("esc", "super")
    wait_for(lambda: held_down(app) == set(), "nothing to be down")
    assert code("esc") not in [k.split()[2] for k in app.heard("struck")], app.heard("struck", "typing")
    s.alive()


test_the_key_of_a_shortcut_is_nobodys.env = {"QOO_LOCK_PASSWORD": "test", "QOO_MOD": "super", "QOO_AGENT_WINDOWS": None}


TERMINAL = {
    "super+c": (46, CTRL | SHIFT), "super+v": (47, CTRL | SHIFT), "super+t": (20, CTRL | SHIFT),
    "super+n": (49, CTRL | SHIFT), "super+w": (17, CTRL | SHIFT), "super+f": (33, CTRL | SHIFT),
    "super+a": (30, CTRL | SHIFT), "super+k": (38, CTRL), "super+equal": (13, CTRL), "super+minus": (12, CTRL),
    "super+0": (11, CTRL), "super+2": (3, ALT), "super+left": (HOME, 0), "super+right": (END, 0),
    "alt+left": (LEFT, CTRL), "alt+backspace": (14, ALT), "super+backspace": (22, CTRL),
    "super+shift+[": (PAGE_UP, CTRL), "super+home": (HOME, SHIFT), "super+pageup": (PAGE_UP, SHIFT),
    # Control is for what runs there; and what a Mac's terminal does nothing with ends no shell.
    "ctrl+c": (46, CTRL), "ctrl+d": (32, CTRL), "super+d": None, "super+z": None, "super+shift+c": None,
    "super+enter": None,
}
TERMINALS = {
    "org.gnome.Terminal": {}, "org.kde.konsole": {}, "my.own.terminal": {},
    "footclient": {"super+f": (19, CTRL | SHIFT), "super+t": (49, CTRL | SHIFT), "super+a": None,
                   "super+2": None, "super+w": "closes", "super+up": (44, CTRL | SHIFT)},
    "com.mitchellh.ghostty": {"super+c": (INSERT, CTRL), "super+d": (24, CTRL | SHIFT),
                              "super+shift+d": (18, CTRL | SHIFT), "super+up": (UP, CTRL | SHIFT),
                              "super+enter": (28, CTRL), "super+[": (26, CTRL | SUPER)},
    "kitty": {"super+f": None, "super+a": None, "super+2": None, "super+0": (14, CTRL | SHIFT),
              "super+equal": (13, CTRL | SHIFT), "super+minus": (12, CTRL | SHIFT)},
    "Alacritty": {"super+a": None, "super+2": None, "super+w": "closes", "super+t": "opens", "super+n": "opens"},
}
# It has these keys itself.
WEZTERM = {"super+c": (46, SUPER), "super+2": (3, SUPER), "super+left": (LEFT, SUPER), "super+shift+[": (26, SUPER | SHIFT),
           "alt+left": (LEFT, CTRL), "ctrl+c": (46, CTRL)}
BROWSER = {"super+1": (2, ALT), "super+9": (10, ALT), "super+[": (LEFT, ALT), "super+]": (RIGHT, ALT),
           "super+alt+i": (23, CTRL | SHIFT), "super+alt+u": (22, CTRL), "super+0": (11, CTRL)}


def test_a_macs_shortcuts_by_app(s):
    """Command+C copies in a terminal too, and does not end what runs there. Each app gets the
    chord that it goes by itself."""
    mac(s)
    me = Typist(s, 60, 800)
    opened = os.path.join(s.dir, "opened")
    s.cmd("set", "terminal", f"touch {opened}")
    apps = {id: {**TERMINAL, **its} for id, its in TERMINALS.items()}
    for id, chords in {**apps, "org.wezfurlong.wezterm": WEZTERM, "firefox": {**ANYWHERE, **BROWSER},
                       "google-chrome": BROWSER}.items():
        app = Told(s, 1, id)
        window = app.new("one")
        app.do("keys", "-")
        s.cmd("focus", 1, window)
        hears(app, me, {c: k for c, k in chords.items() if not isinstance(k, str)})
        for chord in (c for c, k in chords.items() if k == "closes"):
            hears(app, me, {chord: None})
            wait_for(lambda: "close one" in app.said(), f"{id} to be asked to close")
        for chord in (c for c, k in chords.items() if k == "opens"):
            hears(app, me, {chord: None})
            wait_for(lambda: os.path.exists(opened), "a terminal to be opened")
            os.unlink(opened)
        app.do("hide", "one")


test_a_macs_shortcuts_by_app.env = {"QOO_TERMINALS": "something My.Own.Terminal"}


# A Mac's app, somewhere else, has all of these itself.
ON_A_MAC = {"super+c": (46, SUPER), "super+w": (17, SUPER), "super+t": (20, SUPER), "super+1": (2, SUPER),
            "super+[": (26, SUPER), "super+shift+[": (26, SUPER | SHIFT), "super+left": (LEFT, SUPER),
            "super+shift+up": (UP, SUPER | SHIFT), "super+backspace": (14, SUPER), "super+alt+i": (23, SUPER | ALT),
            "alt+left": (LEFT, ALT), "alt+backspace": (14, ALT), "ctrl+a": (30, CTRL), "c": (46, 0)}


def test_a_macs_keys_as_they_are(s):
    """A program that shows the windows of a Mac's apps is told which keyboard is a Mac's, and gets
    its keys as they are: Command too. What is qoo's own stays that. To one that asks for less it
    is an app as any other."""
    SUPER_L = 125
    app = Told(s, 1, "com.google.Chrome")
    window = app.new("one")
    app.do("keys", "-")
    app.do("hands", "-", 1)
    me = typist(s, app, 60, 800)
    mac(s)
    hears(app, me, {"super+c": (46, CTRL), "super+1": (2, ALT)})
    assert not app.heard("command"), app.heard("command")
    app.do("hands", "-", 2)
    wait_for(lambda: app.heard("hands", "command") == ["command 1", "hands 1 person"], "to be told of both")
    for chord, expected in ON_A_MAC.items():
        heard = struck(app, lambda: (me.tap(chord), me.tap("o")))
        command = [(SUPER_L, 0)] if "super" in chord else []
        assert heard == command + [expected], (chord, heard, expected)

    # Command is a key, and is held, as long as it is down. Of Ctrl it hears nothing.
    app.listen()
    me.down("super")
    wait_for(lambda: app.heard("struck", "held") == [f"struck one {SUPER_L} down 0", "held 64"], "Command to go down")
    me.up("super")
    wait_for(lambda: app.heard("struck", "held")[2:] == [f"struck one {SUPER_L} up 64", "held 0"], "and to come up")
    # Command comes up first: so does the key.
    app.listen()
    me.down("super", "c")
    me.up("super")
    wait_for(lambda: [l for l in app.heard("struck") if l.startswith("struck one 46 up")], "it to come up")
    me.up("c")
    assert len([l for l in app.heard("struck") if l.startswith("struck one 46 up")]) == 1, app.heard("struck")

    # It is down as they come back to that window. (And they went away with one of qoo's.)
    s.cmd("desktop", 1, 2)
    wait_for(lambda: s.cursors()[1]["focus"] is None, "no window to have the keys")
    me.down("super")
    app.listen()
    s.cmd("focus", 1, window)
    wait_for(lambda: app.heard("held")[-1:] == ["held 64"], "Command to be held there")
    me.up("super")
    wait_for(lambda: app.heard("held")[-1:] == ["held 0"], "it to come up there")

    # What a program types as that cursor is from no Mac's keyboard; nor is theirs once they say so.
    app.listen()
    s.cmd("key", 1, "super+c")
    wait_for(lambda: app.heard("command", "struck")[:1] == ["command 0"] and len(app.heard("struck")) > 3, "its key")
    me.tap("c")
    wait_for(lambda: app.heard("command") == ["command 0", "command 1"], "their own key")
    mac(s, style="qoo")
    me.tap("c")
    wait_for(lambda: app.heard("command")[-1] == "command 0", "the other shortcuts")
    mac(s)
    me.tap("super+q")
    wait_for(lambda: "close one" in app.said(), "it to be asked to close")


def test_a_macs_copy_and_paste(s):
    """In a real terminal: what is copied elsewhere is pasted there, and what runs there goes on
    until Control+C ends it."""
    mac(s)
    said = os.path.join(s.dir, "said")
    app = Told(s, 1)
    app.new("one")
    me = Typist(s, 60, 800)
    me.tap("super+c")
    app.do("copy", "one", "copied", "text/plain,UTF8_STRING")
    terminal = s.spawn_window(1, f"foot -T real sh -c 'cat > {said}; echo ended >> {said}.end; sleep 1000'")["id"]
    wait_for(lambda: s.cursors()[1]["focus"] == terminal, "it to be in the terminal")
    time.sleep(0.5)
    me.tap("a")
    me.tap("super+c")
    me.tap("super+d")
    me.tap("super+v")
    me.tap("super")  # (that by itself writes nothing)
    me.tap("b")
    me.tap("enter")
    expect_file(said, "acopiedb\n")
    me.tap("c")
    me.tap("super+backspace")
    me.tap("d")
    me.tap("enter")
    expect_file(said, "acopiedb\nd\n")
    assert not os.path.exists(said + ".end")
    me.tap("super+w")
    wait_for(lambda: terminal not in s.windows(), "it to close")


def test_a_macs_shortcuts_for_qoo(s):
    """qoo's own are where macOS has them, and the rest are Ctrl and Command with a key."""
    mac(s)
    out, shot = screen_name(s), os.path.join(s.dir, "shot")
    s.cmd("set", "screenshot", f"touch {shot}")
    app = Told(s, 1)
    one, two = app.new("one"), app.new("two")
    app.do("keys", "-")
    me = typist(s, app, 60, 800)
    window = lambda: s.windows()[two]
    focus = lambda: s.cursors()[1]["focus"]
    kind = lambda: (s.cmd("launcher", 1)["launcher"] or {}).get("kind", "apps") if s.cmd("launcher", 1)["launcher"] else None
    on = lambda: desktops(s)[out][0]
    app.listen()

    me.tap("super+space")
    assert kind() == "apps"
    s.type(1, "nothing")
    me.tap("super+backspace")
    assert s.cmd("launcher", 1)["launcher"]["query"] == ""
    me.tap("super+space")
    assert kind() is None
    me.tap("super+comma")
    assert kind() == "settings"
    me.tap("esc")
    for chord, expected in (("super+tab", one), ("alt+tab", two), ("super+`", one), ("super+tab", two)):
        me.tap(chord)
        assert focus() == expected, chord
    me.down("super")
    me.tap("tab")
    assert chosen(switcher(s)) == "one"
    me.tap("esc")
    me.up("super")

    for chord in ("super+m", "super+h"):
        me.tap(chord)
        assert window()["minimized"] and focus() == one, chord
        me.tap("super+tab")
        assert not window()["minimized"] and focus() == two, chord
    for chord, tile in (("left", "left"), ("up", "top-left"), ("down", "left"), ("down", "bottom-left"),
                        ("down", "bottom"), ("down", "none"), ("up", "maximized"), ("up", "none"), ("shift+f", "maximized"),
                        ("shift+f", "none")):
        me.tap("ctrl+super+" + chord)
        assert window()["tile"] == tile, (chord, window()["tile"])
    me.tap("ctrl+super+f")
    assert window()["fullscreen"]
    me.tap("ctrl+super+f")
    assert not window()["fullscreen"] and on() == 1

    # Desktops, as in macOS; with Option too, where something around this keeps those.
    for chord, expected in (("ctrl+right", 2), ("ctrl+left", 1), ("ctrl+3", 3), ("ctrl+alt+left", 2), ("ctrl+alt+1", 1)):
        me.tap(chord)
        assert on() == expected, chord
    s.cmd("focus", 1, two)
    me.tap("ctrl+shift+2")
    assert on() == 2 and window()["desktop"] == 2
    me.tap("ctrl+alt+shift+left")
    assert on() == 1 and window()["desktop"] == 1
    me.tap("ctrl+up")
    assert overview(s)["open"]
    me.tap("ctrl+down")
    assert not overview(s)["open"]

    for chord in ("super+shift+3", "super+shift+4", "super+shift+5", "ctrl+super+shift+4"):
        me.tap(chord)
        wait_for(lambda: os.path.exists(shot), f"{chord} to take a picture")
        os.unlink(shot)
    # None of them reached the app; what is not qoo's does, a digit too.
    assert [k for k in app.heard("struck") if int(k.split()[2]) not in MODIFIERS and k.split()[3] == "down"] == []
    hears(app, me, {"super+1": (2, CTRL), "super+shift+2": (3, CTRL | SHIFT), "ctrl+super+1": (2, CTRL | SUPER),
                    "ctrl+t": (20, CTRL), "alt+f": (33, ALT)})
    assert len(s.cursors()) == 1
    me.tap("super+q")
    wait_for(lambda: "close two" in app.heard("close"), "it to be asked to close")
    me.tap("super+shift+q")
    assert kind() == "menu"
    me.tap("esc")
    me.tap("ctrl+super+q")
    assert s.cmd("locked")["locked"]


def test_a_macs_keys_for_a_picture(s):
    """3 is the whole screen at once; with 4 and 5 they choose, and until they have, every key
    is for that. The list of shortcuts says the same."""
    mac(s)
    app = Told(s, 1)
    window = app.new("one")
    app.do("keys", "-")
    me = typist(s, app, 60, 800)
    pictures = lambda: sorted(glob.glob(f"{s.dir}/Pictures/*.png"))
    focus = lambda: s.cursors()[1]["focus"]
    app.listen()

    def one_more(act, had):
        act()
        new, = wait_for(lambda: set(pictures()) - set(had), "a picture")
        return wait_for(lambda: os.path.getsize(new) > 1000 and Image_open(new).size, "all of it")

    assert one_more(lambda: me.tap("super+shift+3"), []) == (1600, 900)
    for chord in ("super+shift+4", "super+shift+5", "ctrl+super+shift+4"):
        had = pictures()
        me.tap(chord)
        # Neither qoo's own shortcuts nor the app's do anything meanwhile.
        me.tap("super+q")
        me.tap("super+comma")
        me.tap("super+tab")
        me.tap("super+c")
        me.tap("x")
        time.sleep(0.2)
        assert pictures() == had and focus() == window and not s.cmd("launcher", 1)["launcher"], chord
        assert one_more(lambda: me.tap("enter"), had) == (1600, 900), chord
    had = pictures()
    me.tap("super+shift+4")
    me.tap("esc")
    time.sleep(0.2)
    assert pictures() == had
    assert [k for k in app.heard("struck") if int(k.split()[2]) not in MODIFIERS and k.split()[3] == "down"] == []
    assert not app.heard("close")
    hears(app, me, {"super+c": (46, CTRL)})

    whole = "Take a screenshot of the whole screen"
    for style, chords in (("mac", ("Cmd+Shift+4", "Cmd+Shift+3")), ("qoo", ("Super+Shift+S", "Shift+Print"))):
        mac(s, style=style)
        s.cmd("launcher", 1, "open")
        s.type(1, "shortcuts\n")
        s.type(1, "screenshot")
        rows = {r["action"]: r["keys"] for r in s.cmd("launcher", 1)["launcher"]["shortcuts"]}
        assert rows == {"Take a screenshot": chords[0], whole: chords[1]}, rows
        s.cmd("launcher", 1, "close")
    had = pictures()
    assert one_more(lambda: s.cmd("key", 1, rows[whole]), had) == (1600, 900)
    # With a command of their own there is one thing that every such key does.
    s.cmd("set", "screenshot", "true")
    s.cmd("launcher", 1, "open")
    s.type(1, "shortcuts\n")
    assert whole not in [r["action"] for r in s.cmd("launcher", 1)["launcher"]["shortcuts"]]


test_a_macs_keys_for_a_picture.env = {"QOO_MOD": "super", "QOO_SCREENSHOT": None}

test_a_macs_shortcuts_for_qoo.env = {"QOO_LOCK_PASSWORD": "test", "QOO_MOD": "super", "QOO_AGENT_WINDOWS": None}


def test_a_macs_shortcuts_and_the_mouse(s):
    """Command and a click are the app's; Ctrl and Command move and size a window."""
    mac(s)
    app = Told(s, 1)
    one = app.new("one")
    me = typist(s, app, 60, 800)
    w = lambda: s.windows()[one]
    was = w()
    x, y = was["x"] + was["width"] // 2, was["y"] + was["height"] // 2

    def drag(*held, button=0):
        me.move(x, y)
        me.down(*held)
        me.button(1, button)
        me.move(x + 60, y + 40)
        me.button(0, button)
        me.up(*reversed(held))
        assert me.sync()

    app.listen()
    drag("super")
    assert (w()["x"], w()["y"]) == (was["x"], was["y"])
    wait_for(lambda: "button one up" in app.heard("button"), "the click")
    heard = app.heard("held", "button")
    assert heard[heard.index("button one down") - 1] == "held 4", heard
    drag("alt")  # (that is Mod here, for those with qoo's shortcuts)
    assert (w()["x"], w()["y"]) == (was["x"], was["y"])
    wait_for(lambda: app.heard("button").count("button one up") == 2, "the click with Alt")
    app.listen()
    drag("ctrl", "super")
    assert (w()["x"], w()["y"]) == (was["x"] + 60, was["y"] + 40) and not app.heard("button")
    mac(s, style="qoo")
    drag("alt")
    assert (w()["x"], w()["y"]) == (was["x"] + 120, was["y"] + 80)


def test_a_macs_shortcuts_of_a_guest(s):
    """A guest where people start with them: they copy with Command. What is qoo's is not
    theirs, and closes nothing by being Ctrl+Q in the app."""
    app = Told(s, 1)
    one = app.new("one")
    app.do("keys", "-")
    bea = Guest(s)
    bea.may(one)
    bea.click("one")
    wait_for(lambda: bea.focus() == one, "the click")
    key = lambda down, sym: bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
    def tap(*syms):
        for sym in syms:
            key(1, sym)
        for sym in reversed(syms):
            key(0, sym)
    command, control, left = 0xffeb, 0xffe3, 0xff51
    for chord, expected in (((command, ord("c")), [(46, CTRL)]), ((command, left), [(HOME, 0)]),
                            ((control, left), [(LEFT, CTRL)]), ((command, ord("q")), []), ((command, ord("m")), [])):
        heard = struck(app, lambda: (tap(*chord), tap(ord("o"))))
        assert heard == expected, (chord, heard)
    assert one in s.windows() and not s.windows()[one]["minimized"] and "close one" not in app.said()


test_a_macs_shortcuts_of_a_guest.env = {"QOO_DEFAULT_SHORTCUTS": "mac"}


def test_a_macs_shortcuts_in_the_bar(s):
    """The bar of the main screen says the chord that those who are there have. Where they
    differ it is the one that people start with, and a note is for whom it shows."""
    s.cmd("desktop-infinite", screen_name(s), 1, "on")
    zoom = lambda: next(i for i in s.cmd("panel")["items"] if i["kind"] == "zoom")
    def tip(cursor):
        box = zoom()
        s.cmd("move", cursor, 400, 400)
        s.cmd("move", cursor, box["x"] + box["width"] // 2, box["y"] + box["height"] // 2)
        there = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == cursor)
        wait_for(lambda: there()["showing"], "the note")
        return there()["text"]
    wide = zoom()["width"]
    assert "press Alt+0" in tip(1)
    mac(s)
    assert "press Ctrl+Cmd+0" in tip(1) and "Ctrl+Cmd with the wheel" in tip(1), tip(1)
    s.screenshot("mac")
    assert zoom()["width"] > wide
    two = s.new_cursor()
    assert zoom()["width"] == wide and "press Alt+0" in tip(two) and "press Ctrl+Cmd+0" in tip(1)
    mac(s, two)
    assert zoom()["width"] > wide


def test_each_with_their_own_shortcuts(s):
    """Two people in one window, one with a Mac's shortcuts. What a program types as somebody,
    or as its own cursor, is what it says. Settings has it, and it is kept."""
    app = Told(s, 1)
    window = app.new("one")
    app.do("keys", "-")
    first, second = typist(s, app, 700, 700), typist(s, app, 900, 700)
    assert (first.cursor, second.cursor) == (1, 2)
    s.cmd("focus", 2, window)
    s.cmd("sheet", 1, "settings")
    row = sheet_row(s, "shortcuts")
    assert row["pick"] == "qoo", row
    pick(s, "shortcuts", "Mac")
    row = sheet_row(s, "shortcuts")
    assert row["pick"] == "Mac" and "Cmd+C" in row["value"], row
    s.screenshot("settings")
    s.cmd("sheet", 1, "settings", "windows")
    text = " ".join(r["label"] for r in sheet(s)["rows"])
    assert "Cmd+Q close" in text and "Ctrl+Cmd+Left" in text and "Alt+" not in text, text
    s.cmd("key", 1, "Escape")
    styles = {p["cursor"]: p["shortcuts"] for p in s.cmd("people")["people"]}
    assert styles == {1: "mac", 2: "default"}
    assert s.cmd("settings")["settings"]["shortcut_styles"] == "c:1=mac"
    for _ in range(2):
        hears(app, first, {"super+c": (46, CTRL), "super+left": (HOME, 0)})
        assert [k for k in struck(app, lambda: (second.tap("super+c"), second.tap("o"))) if k[0] != 125] == [(46, SUPER)]
    # One holds Command while the other types.
    app.listen()
    first.down("super")
    second.tap("x")
    first.tap("c")
    first.up("super")
    second.tap("o")
    wait_for(lambda: "struck one 24 up 0" in app.heard("struck"), "the last key")
    down = [k.split()[2:] for k in app.heard("struck") if k.split()[3] == "down"]
    assert down == [["29", "down", "0"], ["45", "down", "0"], ["29", "down", "0"], ["46", "down", "4"], ["24", "down", "0"]], down
    assert f"held {SUPER}" not in app.heard("held"), app.heard("held", "struck")

    share, agent = lend(s, "helper")
    level(s, share["cursor"], "window", window, "use")
    s.cmd("focus", share["cursor"], window)
    typed = lambda who, cursor: struck(app, lambda: (who.cmd("key", cursor, "super+c"), who.cmd("key", cursor, "o")))
    assert (46, SUPER) in typed(s, 1) and (46, SUPER) in typed(agent, share["cursor"])

    # What is written for each of them is what they have.
    keys = lambda cursor: {r["action"]: r["keys"] for r in s.cmd("launcher", cursor)["launcher"]["shortcuts"]}
    told = {}
    for cursor in (1, 2):
        s.cmd("focus", cursor, window)
        s.cmd("launcher", cursor, "open")
        s.type(cursor, "shortcuts\n")
        told[cursor] = keys(cursor)
        s.screenshot(f"list-{cursor}")
        s.cmd("launcher", cursor, "close")
    assert told[1].keys() == told[2].keys()
    assert told[1]["Close window"] == "Cmd+Q" and told[2]["Close window"] == "Alt+Q"
    assert told[1]["Take a screenshot"] == "Cmd+Shift+4" and told[1]["Switch desktops"] == "Ctrl+Left / Right"
    mac(s, style="default")
    assert "shortcut_styles" not in s.cmd("settings")["settings"]
    assert [k for k in struck(app, lambda: (first.tap("super+c"), first.tap("o"))) if k[0] != 125] == [(46, SUPER)]


test_each_with_their_own_shortcuts.env = {"QOO_AGENT_WINDOWS": None}


def test_a_macs_shortcuts_from_the_start(s):
    """A machine can begin with them, for all who have said nothing else; and somebody on a
    screen of their own has them too, and says so without being an admin."""
    app = Told(s, 1)
    one = app.new("one")
    app.do("keys", "-")
    me = typist(s, app, 60, 800)
    hears(app, me, {"super+c": (46, CTRL)})
    alex = Own(s, "Alex", "390x844")
    level(s, "Alex", "window", one, "use")
    no_admin(s, alex.cursor)
    s.cmd("focus", alex.cursor, one)
    theirs = typist(s, app, 100, 400, own=alex)
    hears(app, theirs, {"super+v": (47, CTRL), "super+left": (HOME, 0)})
    s.cmd("sheet", alex.cursor, "settings")
    page = sheet(s, alex.cursor)
    assert page["page"] == "qooers" and sheet_row(s, "shortcuts", alex.cursor)["pick"] == "Mac", page
    row_in_view(s, "shortcuts", alex.cursor)
    pick(s, "shortcuts", "qoo", alex.cursor)
    assert sheet_row(s, "shortcuts", alex.cursor)["pick"] == "qoo"
    alex.cmd("key", "Escape")
    s.cmd("focus", alex.cursor, one)
    app.listen()
    theirs.tap("o")  # (the key that closed the page comes up in the app, before this)
    wait_for(lambda: "struck one 24 up 0" in app.heard("struck"), "it to hear them again")
    assert [k for k in struck(app, lambda: (theirs.tap("super+v"), theirs.tap("o"))) if k[0] != 125] == [(47, SUPER)]
    hears(app, me, {"super+c": (46, CTRL)})


test_a_macs_shortcuts_from_the_start.env = {"QOO_DEFAULT_SHORTCUTS": "mac"}
