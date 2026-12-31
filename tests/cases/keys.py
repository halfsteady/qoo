"""From window to window with Tab, and the shortcuts of a Mac's keyboard."""
import os
import time

from support import (
    Desk, Own, Told, Typist, desktops, expect_file, infinite, lend, level, no_admin, qooctl, refused,
    screen_name, shot_pixel, titled, wait_for,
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
