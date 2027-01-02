"""Screens of one’s own, Fit, rotation and phones."""
import asyncio
import json
import os
import signal
import subprocess
import time

from support import (
    script, wait_for, Vnc, expect_file, sheet, sheet_row, click_row, right_click, desktop_names,
    desktops_of, near, put, Guest, Wire, overview, settled, middle, infinite, look, place, RED,
    red_terminal, lend, screen_name, Told, titled, refused, no_admin, level, Own, Desk,
    wait_for_home_size, tap, where, at_desk_visit, view_of, items, find_rows, in_picture, watched,
)


def test_a_screen_of_ones_own(s):
    """Two people at the same qoo, each at a screen of their own: they turn to
    another desktop, open apps and work there, and nobody else's screen turns.
    On the same desktop they see each other."""
    showing = lambda: s.cmd("desktops")["screens"][0]["current"]
    s.cmd("move", 1, 500, 350)
    shared = red_terminal(s, 1)
    alex, robin = Own(s, "Alex"), Own(s, "Robin", "800x600")
    assert alex.told["own"] and alex.desktop() == robin.desktop() == 1
    # As much as there is room for: all of the desktop, under their own bar.
    for one, size in ((alex, (1200, 760)), (robin, (800, 600))):
        assert one.picture().size == size
        assert near(one.pixel(*one.spot("foot", 80, 250)), RED), one.see()
        assert abs(one.see()["zoom"] - size[0] / 1600) < 0.002, one.see()
        assert one.item("desktop", 1) and one.item("window", shared) and one.item("cursor", 1)
    # One goes to another desktop, by the bar.
    alex.cmd("click", *alex.item("desktop", 2))
    assert (alex.desktop(), robin.desktop(), showing()) == (2, 1, 1)
    assert not alex.see()["windows"] and robin.see()["windows"]
    typed = os.path.join(s.dir, "typed")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", f"foot -T letter sh -c 'stty -echo; cat > {typed}'")
    letter = wait_for(lambda: set(s.windows()) - known, "the window").pop()
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == letter, "it to be theirs")
    assert s.windows()[letter]["desktop"] == 2 and showing() == 1
    assert "started_by" not in s.windows()[letter]  # (that is said of programs)
    assert s.windows()[letter]["opened_by"] == alex.who
    wait_for(lambda: os.path.exists(typed), "the terminal")
    s.type(alex.cursor, "dear robin\n")
    expect_file(typed, "dear robin\n")
    s.type(1, "x")  # (and who is at the main screen types where they were)
    assert s.cursors()[1]["focus"] == shared
    # The other one comes along, and there they both are.
    robin.cmd("key", "alt+ctrl+Right")
    assert robin.desktop() == 2 and showing() == 1
    robin.cmd("move", *robin.spot("letter", 200, 100))
    robin.cmd("click", *robin.spot("letter", 200, 100))
    assert s.cursors()[robin.cursor]["focus"] == s.cursors()[alex.cursor]["focus"] == letter
    x, y = alex.spot("letter", 200, 100)
    seen = lambda: alex.picture().crop((x - 5, y - 5, x + 60, y + 50))
    with_robin = seen()
    robin.cmd("click", *robin.item("desktop", 1))
    wait_for(lambda: seen().tobytes() != with_robin.tobytes(), "their pointer to be gone from there")
    # The main screen can turn, and nobody goes with it.
    s.cmd("desktop", 1, 2)
    assert (showing(), alex.desktop(), robin.desktop()) == (2, 2, 1)
    assert near(robin.pixel(*robin.spot("foot", 80, 250)), RED)
    s.cmd("desktop", 1, 3)
    assert (alex.desktop(), robin.desktop()) == (2, 1)
    s.type(alex.cursor, "and again\n")
    expect_file(typed, "dear robin\nand again\n")
    # Who is known by a name has one screen; and what they had open stays.
    assert s.cmd("audience", "new", "screen=640x480", "Alex")["joined"]
    s.cmd("audience", alex.id, "size", "900x700")
    assert alex.picture().size == (900, 700) and alex.now()["width"] == 900
    s.cmd("audience", alex.id, "end")
    assert alex.cursor not in s.cursors() and letter in s.windows()
    back = Own(s, "Alex")
    assert back.who == alex.who
    for words in (("screen=10x10", "Sam"), ("screen=800", "Sam"), ("screen=800x600", ""), ("screen=99999x600", "Sam")):
        assert s.q.cmd("audience", "new", *words)["ok"] is False, words
    s.alive()


def test_a_screen_just_larger_than_the_desktop(s):
    """A little extra room leaves the letters sharp. The desktop stays
    centred, and with less room it is made smaller, unless that is by next to nothing."""
    from PIL import ImageChops
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    w = app.new("paper")
    s.cmd("tile", w, "max")
    wait_for(lambda: s.windows()[w]["width"] == 1920, "the whole desktop")
    alex = Own(s, "Alex", "1995x1290")

    def fit(width, scale):
        s.cmd("audience", alex.id, "size", f"{width}x1290")
        assert abs(alex.see()["zoom"] - scale) < 0.001, alex.see()
        x, y, wide, high = in_picture(alex, "paper")
        assert abs(2 * x + wide - width) <= 1 and wide == round(1920 * scale)
        assert x >= 0 and x + wide <= width and y >= 34 and y + high <= 1290

    for width in (1995, 2016, 2017, 1900, 1995):
        fit(width, 1 if 1920 <= width <= 2016 else width / 1920)
    s.cmd("audience", alex.id, "size", "1910x1290")
    assert alex.see()["zoom"] == 1
    fit(1995, 1)
    x, y, wide, high = in_picture(alex, "paper")
    assert (x, y, wide, high) == (38, 139, 1920, 1046)
    # Either edge is still in the app. Just outside, only the pointer moves.
    for px in (x + 12, x + wide - 12):
        app.listen()
        alex.cmd("click", px, 500)
        wait_for(lambda: "button paper up" in app.heard("button"), "a click by the edge")
    before = alex.picture()
    app.listen()
    alex.cmd("click", 10, 500)
    after = alex.picture()
    assert not app.heard("button")
    assert ImageChops.difference(before, after).crop((0, 490, x, 540)).getbbox()
    s.cmd("fullscreen", w, "on")
    wait_for(lambda: s.windows()[w]["height"] == 1080, "fullscreen")
    assert in_picture(alex, "paper") == (x, 122, 1920, 1080)
    s.cmd("fullscreen", w, "off")
    wait_for(lambda: s.windows()[w]["height"] == high, "the frame to return")
    # A title dragged into the extra space still snaps to that side.
    a = s.spawn_window(1, "foot -T Notes -w 500x300")["id"]
    alex.cmd("drag", *alex.spot("Notes", 100, 12), 10, 500)
    wait_for(lambda: s.windows()[a]["tile"] == "left" and s.windows()[a]["width"] == 960,
             "the left half")
    assert in_picture(alex, "Notes")[:3] == (x, y, 960), alex.see()
    # On an infinite desktop a pinned window keeps that size. The desktop
    # itself can still be enlarged by as little as the person asks.
    s.cmd("pin", a, "desktops", "on")
    pinned = in_picture(alex, "Notes")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex.cmd("view", "zoom", 1.03)
    assert alex.see()["zoom"] == 1.03
    assert in_picture(alex, "Notes") == pinned


test_a_screen_just_larger_than_the_desktop.env = {"QOO_HEADLESS_SIZE": "1920x1080"}


def test_windows_on_a_screen_of_ones_own(s):
    """A window's frame does there what it does at the main screen: it is
    carried by its title, made bigger by its edge, put against a side, and its
    buttons work. Menus and the list of apps open there, for them alone."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T one -w 500x300")["id"]
    box = lambda: s.windows()[a]
    alex = Own(s, "Alex", "1600x900")  # (as big as the desktop: a point is a point)
    assert alex.see()["zoom"] == 1
    was = box()
    assert alex.spot("one", 0, 0) == (was["x"], was["y"])
    alex.cmd("drag", *alex.spot("one", 100, 12), *alex.spot("one", 0, -100))
    assert (box()["x"], box()["y"]) == (was["x"] - 100, was["y"] + was["height"] - 112), (was, box())
    was = box()
    alex.cmd("drag", *alex.spot("one", -2, -2), was["x"] + was["width"] + 98, was["y"] + was["height"] + 30)
    wait_for(lambda: box()["width"] > was["width"] + 80 and box()["height"] > was["height"] + 15, "it to be bigger")
    # Against the side of the desktop: that half of it. It is said where first.
    alex.cmd("move", *alex.spot("one", 100, 12))
    alex.cmd("button", "left", "down")
    alex.cmd("move", 700, 400)
    plain = alex.pixel(60, 700)
    alex.cmd("move", 2, 400)
    assert alex.pixel(60, 700) != plain
    alex.cmd("button", "left", "up")
    wait_for(lambda: box()["tile"] == "left" and box()["width"] == 800, "it to take that half")
    alex.cmd("drag", *alex.spot("one", 100, 12), 700, 300)
    assert box()["tile"] == "none"
    # Its own menu, there and nowhere else.
    before = s.screenshot("before")
    right_click(s, alex.cursor, *alex.spot("one", 100, 12))
    menu = sheet(s, alex.cursor)
    assert menu and (menu["x"], menu["y"]) != (0, 0)
    look = alex.picture()
    assert look.getpixel((menu["x"] + 12, menu["y"] + 30)) != plain
    s.cmd("move", 1, 1500, 850)
    s.cmd("click", 1, menu["x"] + 20, menu["y"] + menu["height"] - 10)
    assert sheet(s, alex.cursor), "another's click closed it"
    click_row(s, "minimize", alex.cursor)
    assert box()["minimized"] and not alex.see()["windows"]
    alex.cmd("click", *alex.item("window", a))
    assert not box()["minimized"] and s.cursors()[alex.cursor]["focus"] == a
    # Apps, by the button and by the key.
    alex.cmd("click", *alex.item("apps"))
    assert s.cursors()[alex.cursor]["launcher"] and not s.cursors()[1]["launcher"]
    assert "Quit qoo" not in json.dumps(sheet(s, alex.cursor))
    alex.cmd("key", "Escape")
    alex.cmd("key", "alt+space")
    alex.cmd("type", "sett")
    alex.cmd("key", "Return")
    page = wait_for(lambda: (sheet(s, alex.cursor) or {}).get("page"), "the settings")
    assert page == "qooers"
    assert sheet(s, alex.cursor)["x"] + sheet(s, alex.cursor)["width"] <= 1600
    alex.cmd("key", "Escape")
    # What the bar says of something, and a desktop in small.
    alex.cmd("move", *alex.item("desktop", 2))
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    wait_for(lambda: tip()["showing"], "the note")
    assert "Desktop 2" in tip()["text"]
    right_click(s, alex.cursor, *alex.item("desktop", 2))
    assert sheet(s, alex.cursor)["title"]
    alex.cmd("key", "Escape")
    # The whole of a screen: a desktop of its own, and they go there.
    alex.cmd("click", *alex.spot("one", 100, 100))
    alex.cmd("key", "alt+shift+f")
    wait_for(lambda: box()["fullscreen"] and box()["width"] == 1600, "it to fill it")
    assert alex.desktop() == box()["desktop"] == 2 and s.cmd("desktops")["screens"][0]["current"] == 1
    wait_for(lambda: any(w.get("title") == "one" for w in alex.see()["windows"]), "it to be there")
    alex.cmd("key", "alt+shift+f")
    wait_for(lambda: not box()["fullscreen"] and box()["width"] < 1000, "it to be as it was")
    assert alex.desktop() == box()["desktop"] == 1
    # Closed by its button: once they may, as somebody else opened it.
    assert refused(s.q.cmd("click", alex.cursor, *alex.spot("one", -18, 14)))
    level(s, alex.cursor, "window", a, "all")
    alex.cmd("click", *alex.spot("one", -18, 14))
    wait_for(lambda: a not in s.windows(), "it to be closed")
    del before
    s.alive()


def test_why_a_click_does_nothing(s):
    """Who presses what is not theirs is told so there, for a moment, and where what they
    type goes. A program is told in its answer, and nobody else is told a title."""
    def titled(name, x, then):
        s.cmd("spawn", 1, text=f"foot -T {name} -w 420x320 sh -c '{then}'")
        its = wait_for(lambda: next((w["id"] for w in s.windows().values() if w["title"] == name), None), name)
        put(s, its, x, 100)
        return its
    a = titled("letter", 100, "sleep 1000")
    b = titled("notes", 700, "read line; printf \"\\\\033]2;sums\\\\a\"; sleep 1000")
    alex = Own(s, "Alex", "1600x900")
    wire = Wire(alex.told["socket"])
    wire.mouse()

    def click(x, y):
        wire.move(x, y)
        wire.button(1)
        wire.button(0)
        assert wire.sync(), wire.errors
    tip = lambda who=None: next(t for t in s.cmd("tips")["cursors"] if t["id"] == (who or alex.cursor))
    focus = lambda: s.cursors()[alex.cursor]["focus"]
    click(*alex.spot("notes", 100, 100))
    wait_for(lambda: focus() == b, "them to be in it")
    assert not tip()["showing"]
    level(s, "Alex", "window", a, "see")
    x, y = alex.spot("letter", 100, 100)
    plain = alex.pixel(x + 140, y + 24)
    click(x, y)
    told = wait_for(lambda: tip()["showing"] and tip()["text"], "them to be told")
    began = time.monotonic()
    assert told == "You can only look at this window\nAn admin can let you use it\n" \
        "What you type goes to “notes”" and focus() == b, told
    assert alex.pixel(x + 140, y + 24) != plain and not tip(1)["showing"]
    # It stays while they move about there, and says what is so now.
    wire.move(x + 30, y + 30)
    alex.cmd("key", "Return")
    wait_for(lambda: "“sums”" in tip()["text"] and tip()["showing"], "the new name")
    wait_for(lambda: not tip()["showing"], "it to go by itself", timeout=8)
    assert 2.5 < time.monotonic() - began < 6 and not tip()["text"]
    assert alex.pixel(x + 140, y + 24) == plain
    # A box; near the corner of the screen it is all on it still; and allowed, it goes.
    put(s, a, 1150, 540)
    level(s, "Alex", "window", a, "box")
    click(1590, 890)
    click(1540, 860)
    assert wait_for(lambda: tip()["showing"] and tip()["text"], "them to be told").startswith(
        "This window is not open to you\n")
    level(s, "Alex", "window", a, "use")
    wait_for(lambda: not tip()["text"], "it to be so no more", timeout=2)
    click(1540, 860)
    wait_for(lambda: focus() == a and not tip()["showing"], "them to be in it")
    # The buttons of the bar as well; at once, and not only after a while.
    level(s, "Alex", "window", a, "see")
    click(*alex.item("window", a))
    assert tip()["showing"] and "only look" in tip()["text"] and focus() != a
    level(s, "Alex", "window", a, "default")
    level(s, "Alex", "level", "see")
    level(s, "Alex", "opens", "off")
    click(*alex.item("apps"))
    assert tip()["showing"] and tip()["text"].startswith("You cannot open apps here")
    assert not s.cmd("launcher", alex.cursor)["launcher"]
    # It is there while they point at something else; what they are in is closed to them,
    # or what they pressed goes.
    level(s, "Alex", "window", b, "use")
    level(s, "Alex", "window", a, "see")
    put(s, a, 100, 100)
    click(*alex.spot("sums", 100, 100))
    click(*alex.spot("letter", 100, 100))
    assert "“sums”" in tip()["text"] and tip()["showing"]
    level(s, "Alex", "window", b, "see")
    assert "“sums”" not in tip()["text"] and "only look" in tip()["text"]
    alex.cmd("move", *alex.item("desktop", 2))
    wait_for(lambda: tip()["showing"] and tip()["text"].startswith("Desktop 2"), "that desktop")
    time.sleep(4)
    assert tip()["showing"] and tip()["text"].startswith("Desktop 2")
    click(*alex.spot("letter", 100, 100))
    assert "only look" in tip()["text"]
    s.cmd("close", a)
    wait_for(lambda: not tip()["showing"] and not tip()["text"], "it to go with its window", timeout=2)
    # At the main screen as well; without a title, which others would read there.
    first, here = (Wire(os.path.join(s.runtime, "wayland-0")) for _ in range(2))
    for mouse in (first, here):  # (the first is the cursor's that is here)
        mouse.mouse()
        mouse.move(1000, 350)
        assert mouse.sync()
    kim = wait_for(lambda: next((c for c in s.cursors() if c not in (1, alex.cursor)), None), "their cursor")
    s.cmd("focus", kim, b)
    no_admin(s, kim)
    level(s, kim, "window", b, "see")
    here.button(1)
    here.button(0)
    assert here.sync()
    wait_for(lambda: tip(kim)["showing"], "them to be told")
    assert tip(kim)["text"] == "You can only look at this window\nAn admin can let you use it"
    # Somebody who leaves in the middle of it.
    click(*alex.spot("sums", 100, 100))
    assert tip()["showing"]
    s.cmd("lock")
    told = s.q.cmd("shot", "audience", alex.id)
    assert refused(told, "locked") and "locked" in told["error"], told
    s.cmd("audience", alex.id, "end")
    s.alive()


test_why_a_click_does_nothing.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_the_percentage_on_ones_own_screen(s):
    """The percentage opens four choices. Only the person who taps sees a change."""
    out = screen_name(s)
    alex = Own(s, "Alex", "320x240@3")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "off")
    assert ("zoom", 0) not in items(s, c)
    s.cmd("desktop-name", out, 1, "Downloads and work in progress")
    for _ in range(8):
        s.cmd("desktop-add", out)
    s.cmd("desktop-infinite", out, 1, "on")
    robin = Own(s, "Robin")
    main, other = infinite(s), view_of(s, robin)

    def menu():
        alex.cmd("click", *alex.item("zoom"))
        rows = sheet(s, c)["rows"]
        assert [r["label"] for r in rows] == ["Zoom in", "Zoom out", "100%", "Show all"]
        assert all(r["visible"] for r in rows)
        return sheet(s, c)

    def choose(which):
        click_row(s, "zoom-" + which, c)

    def zoom():
        return view_of(s, alex)["zoom"]

    def near():
        return alex.cmd("view")["near"]

    for width, height, scale in ((320, 240, "@3"), (390, 750, ""), (750, 330, ""), (1440, 900, "")):
        s.cmd("audience", alex.id, "size", f"{width}x{height}{scale}")
        before = view_of(s, alex)
        m = menu()
        assert m["x"] >= 0 and m["x"] + m["width"] <= width
        assert m["y"] >= 34 and m["y"] + m["height"] <= height
        assert [r["height"] for r in m["rows"]] == [32 if width == 1440 else 40] * 4
        alex.cmd("key", "Escape")
        assert not sheet(s, c) and view_of(s, alex) == before

    alex.cmd("view", "reset")
    menu()
    alex.cmd("key", "Down")
    alex.cmd("key", "Return")
    assert zoom() == 1.25
    for which, limit in (("in", 2), ("out", 0.25)):
        first = sheet_row(s, "zoom-" + which, c)
        for _ in range(16):
            row = sheet_row(s, "zoom-" + which, c)
            assert (row["x"], row["y"]) == (first["x"], first["y"])
            if not row["enabled"]:
                break
            choose(which)
        assert not row["enabled"] and zoom() == limit, (row, zoom())
    choose("reset")
    assert not sheet(s, c) and zoom() == 1
    assert infinite(s) == main and view_of(s, robin) == other

    # Fit a window at exactly 100%. Reset must still take it out of Fit.
    s.cmd("move", 1, 450, 350)
    w = s.spawn_window(1, "foot -T notes -w 600x300 sh -c 'sleep 1000'")["id"]
    alex.cmd("focus", w)
    alex.cmd("view", "reset")
    width = in_picture(alex, "notes")[2]
    s.cmd("audience", alex.id, "size", f"{width}x750")
    alex.cmd("view", "near", w)
    assert near() == w and zoom() == 1
    menu()
    alex.cmd("key", "Escape")
    assert near() == w
    for _ in range(2):
        menu()
        choose("reset")
        assert not sheet(s, c) and zoom() == 1 and not near()
    # From far off, 100% is where the window is that they are in, not between all of them.
    look(s, 1, "pan", 900, 0)
    s.spawn_window(1, "foot -T far")
    alex.cmd("focus", w)
    menu()
    choose("all")
    menu()
    choose("reset")
    x, y, wide, high = in_picture(alex, "notes")
    assert zoom() == 1 and abs(x + wide / 2 - width / 2) <= 2, (x, wide, width)

    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "near", w)
    for _ in range(2):
        menu()
        choose("all")
        assert not sheet(s, c) and not near() and zoom() < 1
        x, y, wide, high = in_picture(alex, "notes")
        assert x >= 0 and y >= 34 and x + wide <= 390 and y + high <= 750
    right_click(s, c, *alex.item("zoom"))
    assert sheet_row(s, "fit", c)
    alex.cmd("key", "Escape")
    menu()
    s.cmd("desktop-infinite", out, 1, "off")
    wait_for(lambda: not sheet(s, c) and ("zoom", 0) not in items(s, c), "zoom to go")
    s.cmd("desktop-remove", out, 12)  # room for the insertion before the second one
    s.cmd("desktop-infinite", out, 2, "on")
    alex.cmd("desktop", 2)
    menu()
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: not sheet(s, c), "the desktop to be renumbered")
    assert alex.desktop() == 3
    s.alive()


def test_a_pin_on_another_desktop_of_ones_own(s):
    """Work in the pin on desktop two without following the main screen to one."""
    s.cmd("move", 1, 800, 450)
    path = os.path.join(s.dir, "typed")
    pin = s.spawn_window(1, f"foot -T bluebell -w 500x300 -e sh -c 'cat > {path}'")["id"]
    s.cmd("pin", pin, "desktops", "on")
    alex = Own(s, "Alex", "1600x900")
    alex.cmd("desktop", 2)
    assert alex.item("window", pin)
    alex.cmd("click", *alex.spot("bluebell"))
    assert alex.desktop() == 2 and s.cursors()[alex.cursor]["focus"] == pin
    s.type(alex.cursor, "hello\n")
    expect_file(path, "hello\n")
    x, y = alex.spot("bluebell", 100, 12)
    alex.cmd("drag", x, y, x + 60, y - 30)
    assert alex.desktop() == 2 and alex.spot("bluebell", 100, 12) == (x + 60, y - 30)
    right_click(s, alex.cursor, x + 60, y - 30)
    assert sheet_row(s, "every-desktop", alex.cursor) and alex.desktop() == 2
    alex.cmd("key", "Escape")
    s.cmd("minimize", pin)
    assert find_rows(s, alex.cursor, "bluebell")["windows"][0]["minimized"]
    alex.cmd("key", "Return")
    assert alex.desktop() == 2 and s.cursors()[alex.cursor]["focus"] == pin
    assert not s.windows()[pin]["minimized"] and desktops_of(s, "current") == 1


def test_a_pin_is_absent_from_a_programs_background_desktop(s):
    """A program on desktop two sees and clicks only what is on its shadow."""
    pin = s.terminal(1, os.path.join(s.dir, "typed"))["id"]
    s.cmd("pin", pin, "desktops", "on")
    share, agent = lend(s, "windows=all", "helper")
    cid = share["cursor"]
    visible = lambda: next(w["visible"] for w in agent.cmd("windows")["windows"] if w["id"] == pin)
    assert visible() and agent.cmd("desktop", cid, 2)["ok"]
    assert not visible()
    c = s.windows()[pin]["content"]
    assert agent.cmd("click", cid, c["x"] + 50, c["y"] + 50)["ok"]
    assert not s.cursors()[cid]["focus"] and s.cursors()[cid]["desktop"] == 2
    assert desktops_of(s, "current") == 1


def test_the_screen_goes_with_a_pin_on_it(s):
    """The screen whose desktop somebody has on their own goes, and comes back, while
    their pointer is on what is on all its desktops."""
    s.cmd("move", 1, 500, 350)
    pin = red_terminal(s, 1)
    s.cmd("pin", pin, "desktops", "on")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex = Own(s, "Alex")
    x, y = alex.spot("foot", 60, 12)
    for held in (False, True):
        alex.cmd("move", x, y)
        if held:
            alex.cmd("button", "left", "down")
        at = s.cursors()[alex.cursor]["output"]
        s.cmd("output-remove", at)
        for dx in (0, 5, 40):
            alex.cmd("move", x + dx, y)
        assert alex.see()["ok"] and s.cursors()[alex.cursor]["output"] != at
        if held:
            alex.cmd("button", "left", "up")
        s.cmd("output-add", "1600x900")
        s.cmd("desktop-infinite", s.cursors()[alex.cursor]["output"], 1, "on")
        alex.cmd("desktop", 1)
        x, y = 300, 300
        assert alex.see()["ok"] and alex.picture()
    s.alive()


test_the_screen_goes_with_a_pin_on_it.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_a_window_opens_again_in_ones_hand(s):
    """The same window number, another opening. It stays on its desktop."""
    app = Told(s, 1)
    a = app.new("again")
    before = desktop_names(s)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    s.cmd("move", 1, *middle(view["windows"][0]))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["new"]))
    app.do("hide", "again")
    wait_for(lambda: a not in s.windows(), "the window to go")
    app.do("show", "again")
    assert titled(s, "again")["id"] == a
    s.cmd("button", 1, "left", "up")
    assert desktop_names(s) == before and s.windows()[a]["desktop"] == 1


def test_what_somebody_may_on_their_own_screen(s):
    """What is said of somebody goes for their own screen: what they see there,
    what they can do, and which desktops there are."""
    out = screen_name(s)
    s.cmd("move", 1, 800, 450)
    app = Told(s, 1)
    a = app.new("letter")
    front = red_terminal(s, 1)
    put(s, front, 100, 100)
    alex = Own(s, "Alex", "1600x900")
    box = s.windows()[a]
    inside = box["x"] + 200, box["y"] + 200
    titles = lambda: sorted(w.get("title", "a box") for w in alex.see()["windows"])
    shown = alex.pixel(*inside)
    assert titles() == ["foot", "letter"]
    level(s, "Alex", "window", a, "box")
    assert titles() == ["a box", "foot"] and alex.pixel(*inside) != shown
    alex.s.q.cmd("click", alex.cursor, *inside)
    assert s.cursors()[alex.cursor]["focus"] != a
    assert "letter" not in json.dumps(alex.see()) and ("window", a) not in \
        {(i["kind"], i["id"]) for i in s.cmd("panel", alex.cursor)["items"]}
    level(s, "Alex", "window", a, "nothing")
    assert titles() == ["foot"]
    level(s, "Alex", "window", a, "use")
    alex.cmd("click", *inside)
    assert s.cursors()[alex.cursor]["focus"] == a
    level(s, "Alex", "window", front, "use")
    assert "not move" in s.q.cmd("drag", alex.cursor, 200, 112, 300, 300)["error"]
    assert place(s, front) == (100, 100)
    # Only to look at, in general: and one desktop that is theirs.
    for w in (a, front):
        level(s, "Alex", "window", w, "default")
    level(s, "Alex", "level", "see")
    assert s.cursors()[alex.cursor]["focus"] is None and titles() == ["foot", "letter"]
    assert refused(s.q.cmd("click", alex.cursor, 300, 300))
    windows = set(s.windows())
    alex.cmd("key", "alt+Return")
    level(s, "Alex", "desktop", out, 2, "all")
    alex.cmd("click", *alex.item("desktop", 2))
    alex.cmd("key", "alt+Return")
    its = wait_for(lambda: set(s.windows()) - windows, "their window")
    assert len(its) == 1 and s.windows()[its.pop()]["desktop"] == 2
    # Kept off the one they are on, they are on another; it is not in their bar.
    level(s, "Alex", "desktop", out, 2, "nothing")
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["live"]
    names = lambda: [i["id"] for i in s.cmd("panel", alex.cursor)["items"] if i["kind"] == "desktop"]
    wait_for(lambda: names() == [1, 3, 4], "it to be gone from their bar")
    alex.cmd("key", "alt+ctrl+2")
    assert alex.desktop() == 1
    # They have no say over others, and may be given it.
    alex.cmd("sheet", "settings", "general")
    assert sheet(s, alex.cursor)["page"] == "qooers"
    alex.cmd("sheet", "close")
    s.cmd("person", alex.who, "admin", "on")
    assert alex.see()["windows"] and names() is not None
    alex.cmd("sheet", "settings", "general")
    assert sheet(s, alex.cursor)["page"] == "general"
    alex.cmd("sheet", "close")
    s.alive()


def test_no_room_for_one_more_screen(s):
    """Nobody who comes in takes all of the computer's memory for a screen: it is
    not made, they are told why, and everything else goes on."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T a")["id"]
    big = s.cmd("audience", "new", "screen=1920x1080", "Alex")["audience"]["id"]
    full = lambda *words: "no memory left" in s.q.cmd(*words).get("error", "")
    assert full("audience", "new", "screen=1920x1080", "Robin")
    assert full("output-add", "1920x1080") and full("audience", big, "size", "3840x2160")
    assert full("output", "HEADLESS-1", "mode", "3840x2160")
    # A smaller one there is room for; and in place of its own, for another.
    small = s.cmd("audience", "new", "screen=320x240", "Robin")["audience"]["id"]
    s.cmd("audience", small, "size", "330x250")
    s.cmd("audience", big, "size", "1900x1080")
    s.cmd("audience", big, "end")
    s.cmd("audience", small, "size", "1920x1080")
    s.cmd("move", 1, 500, 350)
    s.screenshot("full")
    assert s.windows()[a]
    s.alive()


# Start on the public desktop so the budget measures the viewer without a home shadow.
test_no_room_for_one_more_screen.settings = "person.1=Alex|all|#102030\nperson.2=Robin|all|#405060\n"
test_no_room_for_one_more_screen.env = {"QOO_PICTURE_MEMORY": "66"}


def test_a_screen_is_fitted_one_at_a_time(s):
    """Three look at one screen, and qoo takes its time: it is made another size
    one request after another, never two at once, and ends as big as the window of
    the first who is still there."""
    door = script("qoo-door")
    Size = door.Size
    asked, busy, no = [], [], ["3840x2160@1", "800x600@3+touch"]

    class Slow:
        async def cmd(self, *words):
            assert not busy, (asked, words)
            busy.append(words)
            await asyncio.sleep(0.02)
            asked.append(words[-1])
            busy.clear()
            if words[-1] == "666x666@1":
                raise ConnectionError("gone")
            if words[-1] in no:
                return {"ok": False, "error": "there is no memory left for a screen of that size"}
            return {"ok": True}

    class Older:
        async def cmd(self, *words):
            asked.append(words[-1])
            if words[-1].endswith("+touch"):
                return {"ok": False, "error": "a screen is from 320x240 to 7680x4320, or WIDTHxHEIGHT@2 "
                        "(or @3) with as many times that in points"}
            if words[1] == "new-bound":
                return {"ok": True, "joined": False, "audience": {
                    "id": 1, "person": 2, "socket": "x", "width": 390, "height": 750, "dense": 3}}
            return {"ok": True}

    async def look():
        it = door.Door.__new__(door.Door)
        it.qoo = Slow()
        screen = door.Screen({"id": 1, "socket": "x", "width": 1000, "height": 700, "dense": 1})
        for n, size in (("a", Size(900, 640, 1)), ("b", Size(720, 520, 2)), ("c", Size(390, 750, 3))):
            screen.wishes[n] = size
            it.fit(screen)
        await asyncio.sleep(0.01)
        for n in ("a", "b"):  # (while the first is under way)
            del screen.wishes[n]
            it.fit(screen)
        await screen.fit
        assert asked == ["900x640@1", "390x750@3"] and screen.size == Size(390, 750, 3), asked
        screen.wishes["d"] = Size(500, 500, 1)  # (not the first: nothing to be done)
        await it.fit(screen)
        assert len(asked) == 2
        screen.wishes = {"d": Size(666, 666, 1)}  # one that goes wrong is not the last
        try:
            await it.fit(screen)
            assert False
        except ConnectionError:
            screen.wishes = {"d": Size(640, 480, 1)}
        await it.fit(screen)
        assert screen.size == Size(640, 480, 1)
        # One that is refused is not asked for again; but another that was wished
        # meanwhile is seen to: as sharp as it can be had.
        asked.clear()
        screen.wishes = {"e": Size(3840, 2160, 1), "f": Size(800, 600, 3, True)}
        await it.fit(screen)
        assert asked == ["3840x2160@1"] and screen.size == Size(640, 480, 1), asked
        it.fit(screen)
        await asyncio.sleep(0.01)
        del screen.wishes["e"]
        await it.fit(screen)
        assert asked == ["3840x2160@1"] * 2 + ["800x600@3+touch", "800x600@2+touch"], asked
        assert screen.size == Size(800, 600, 2, True)
        # Said once more, it is tried once more; and what they have is not made anew.
        asked.clear()
        await it.fit(screen)
        assert asked == ["800x600@3+touch"] and screen.size == Size(800, 600, 2, True), asked
        no.remove("800x600@3+touch")
        await it.fit(screen)
        assert asked == ["800x600@3+touch"] * 2 and screen.size == Size(800, 600, 3, True), asked
        await it.fit(screen)
        assert len(asked) == 2, asked
        # Whoever wished it is gone while it is refused: it is not made less sharp
        # for them first.
        no.append("700x500@3")
        asked.clear()
        screen.wishes = {"g": Size(700, 500, 3), "h": Size(640, 480, 1)}
        it.fit(screen)
        await asyncio.sleep(0.01)
        del screen.wishes["g"]
        await it.fit(screen)
        assert asked == ["700x500@3", "640x480@1"] and screen.size == Size(640, 480, 1), asked

        # A new door with an older qoo. Try the very same size once without +touch,
        # whether first asked at the opening or when the pointer changes later.
        phone = Size(390, 750, 3, True)
        for opening in (True, False):
            asked.clear()
            it = door.Door.__new__(door.Door)
            it.qoo, it.turn, it.screens = Older(), asyncio.Lock(), {}
            _, screen = await it.opened(None, phone._replace(touch=opening), "", {"id": 2}, [])
            screen.wishes = {"a": phone}
            await it.fit(screen)
            assert asked == (["screen=390x750@3+touch", "screen=390x750@3"] if opening else
                             ["screen=390x750@3", "390x750@3+touch", "390x750@3"]), asked
            assert screen.size == Size(390, 750, 3)
            asked.clear()
            screen.wishes["a"] = Size(750, 390, 3, True)
            await it.fit(screen)
            await it.fit(screen)
            await it.opened(None, phone, "", {"id": 2}, [])
            assert asked == ["750x390@3", "screen=390x750@3"], asked

    asyncio.run(look())
    s.alive()


def test_a_sharp_screen_of_ones_own(s):
    """A phone has three points where its page counts one. Somebody's screen can be
    as sharp as that: what is on it is where it was, as big as it was, with more to
    be seen of it. It is no matter of anybody else."""
    from PIL import Image, ImageChops
    s.cmd("move", 1, 800, 450)
    text = s.spawn_window(1, "foot -T text -o cursor.blink=no -W 100x24 sh -c 'cat /src/LICENSE | head -20; sleep 100'"
                          if os.path.exists("/src/LICENSE") else "foot -T text -W 100x24 sh -c 'seq 20; sleep 100'")["id"]
    s.cmd("move", 1, 20, 880)
    alex = Own(s, "Alex", "390x750")
    assert alex.told["dense"] == 1 and alex.picture().size == (390, 750)
    alex.cmd("move", 195, 400)
    settled(s)
    main = Image.open(s.screenshot("before")).convert("RGB")
    pictures, told = {}, {}
    for dense in (1, 2, 3):
        s.cmd("audience", alex.id, "size", f"390x750@{dense}")
        alex.dense = dense
        now = alex.now()
        assert (now["width"], now["height"], now["dense"]) == (390, 750, dense), now
        alex.cmd("click", *alex.item("windows"))
        menu = sheet(s, alex.cursor)
        told[dense] = (alex.see()["windows"], s.cmd("panel", alex.cursor)["items"], menu["rows"], menu["x"], menu["y"])
        pictures[dense] = alex.picture()
        assert pictures[dense].size == (390 * dense, 750 * dense)
        s.cmd("sheet", alex.cursor, "close")
    assert told[1] == told[2] == told[3], told
    # Made as big as the largest, there is more in the sharper one: also in the bar
    # and the menu, which are drawn for it, and it is no other picture.
    most = lambda dense: pictures[dense].resize((1170, 2250), Image.BILINEAR).convert("L")
    def edges(dense, box):  # (squared: one that is blurred is as high, but not as steep)
        part = most(dense).crop(tuple(3 * v for v in box))
        return sum(v * v * n for n, v in ImageChops.difference(part, ImageChops.offset(part, 1, 0)).getcolors(256)) / \
            (part.width * part.height)
    row = told[1][2][0]
    w = told[1][0][0]
    for box in ((250, 4, 386, 30), (row["x"] + 26, row["y"], row["x"] + 120, row["y"] + 40),
                (round(w["x"]) + 2, round(w["y"]) + 10, round(w["x"]) + 80, round(w["y"]) + 60)):
        assert edges(1, box) * 1.3 < edges(2, box) < edges(3, box), (box, [edges(d, box) for d in (1, 2, 3)])
    small = [pictures[d].resize((39, 75), Image.BOX).convert("L") for d in (1, 2, 3)]
    assert all(max(ImageChops.difference(small[0], other).getextrema()) < 40 for other in small[1:])
    alex.cmd("move", 195, 400)
    assert not ImageChops.difference(main, Image.open(s.screenshot("after")).convert("RGB")).crop((0, 0, 1300, 860)).getbbox()
    # What is open while it gets another size is as sharp as if it were opened then.
    def as_sharp(what, opens, closes):
        got = []
        for first in (1, 3):
            s.cmd("audience", alex.id, "size", f"390x750@{first}")
            opens()
            time.sleep(0.3)
            pictures[first] = alex.picture()
            s.cmd("audience", alex.id, "size", "390x750@3")
            alex.cmd("move", 195, 700)
            got.append(wait_for(lambda: alex.picture(), "it").crop((0, 102, 1170, 1950)))
            closes()
        off = ImageChops.difference(*got).point(lambda v: 255 if v > 2 else 0).getbbox()
        assert not off, (what, off)
        assert edges(1, (30, 40, 360, 300)) * 1.3 < edges(3, (30, 40, 360, 300)), what

    away = lambda: s.cmd("sheet", alex.cursor, "close")
    as_sharp("a list", lambda: alex.cmd("click", *alex.item("windows")), away)
    as_sharp("Apps", lambda: alex.cmd("click", *alex.item("apps")), lambda: alex.cmd("key", "Escape"))
    # And so is what a button of the bar says of itself.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    said = {}
    for dense in (1, 3):
        s.cmd("audience", alex.id, "size", f"1000x700@{dense}")
        alex.dense = dense
        for what in (("desktop", 2), ("zoom",)):
            alex.cmd("move", 500, 600)
            alex.cmd("move", *alex.item(*what))
            wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)["showing"], "the tip")
            time.sleep(0.2)
            x = min(max(alex.item(*what)[0], 86), 900)
            top = 198 if what == ("desktop", 2) else 42  # (below its picture)
            part = alex.picture().resize((3000, 2100), Image.BILINEAR).convert("L").crop(
                (3 * x - 240, 3 * top, 3 * x + 240, 3 * top + 42))
            said[what, dense] = sum(v * v * n for n, v in ImageChops.difference(
                part, ImageChops.offset(part, 1, 0)).getcolors(256))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("audience", alex.id, "size", "390x750@3")
    for what in (("desktop", 2), ("zoom",)):
        assert 0 < said[what, 1] * 1.3 < said[what, 3], said
    # What they point at is what is there.
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-R", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    viewer = Vnc(Guest.port)
    assert (viewer.width, viewer.height) == (1170, 2250)
    x, y = alex.spot("text", 100, 100)
    viewer.click(3 * x + 1, 3 * y + 1)
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == text, "them to be in it")
    x, y = alex.item("desktops", 1)
    viewer.click(3 * x + 1, 3 * y + 1)
    wait_for(lambda: sheet(s, alex.cursor), "the list")
    viewer.close()
    # How sharp: up to three times, and no larger than any other.
    for wrong in ("390x750@0", "390x750@4", "390x750@", "390x750@2x", "390x750x2", "390x750@-1", "4000x2000@2"):
        assert not s.q.cmd("audience", alex.id, "size", wrong)["ok"], wrong
        assert not s.q.cmd("audience", "new", "screen=" + wrong, "Robin")["ok"], wrong
    assert alex.now()["dense"] == 3
    s.alive()


def test_fit_the_whole_window(s):
    """On a monitor or a screen of one's own, keep the whole frame below
    the bar when it fits at three quarters or more. Undo fit restores the view."""
    alex = Own(s, "Alex", "3384x1440", home=True)
    wait_for_home_size(s, alex.who, 3384, 1440)
    window = s.spawn_window(alex.cursor, "foot -T notes -w 1150x840 sleep 1000")["id"]
    s.cmd("place", window, 128, 150)
    desk = Desk(s)
    at_desk_visit(s, desk, alex.who)
    ben = Own(s, "Ben", "1920x1080", home=True)
    s.cmd("person", ben.who, "admin", "on")
    ben.cmd("desktop", "home", alex.who)

    high = s.windows()[window]["height"]
    assert high > 850

    def check(cursor, audience, width, height):
        def picture():
            view = s.cmd("audience", audience, "see")
            frame = next(w for w in view["windows"] if w.get("title") == "notes")
            return view["zoom"], tuple(frame[k] for k in ("x", "y", "width", "height"))

        before = picture()
        s.cmd("view", cursor, "near", window)
        zoom, (x, y, w, h) = picture()
        assert abs(zoom - min(1, (height - 34) / high)) < .001, zoom
        assert abs(2 * x + w - width) <= 2 and abs(2 * y + h - height - 34) <= 2, picture()
        assert y >= 34 and y + h <= height
        s.cmd("view", cursor, "back")
        assert picture() == before

    inside = desk.visit()
    check(inside["id"], inside["own"]["audience"], 1920, 1080)
    least = 34 + -(-high * 3 // 4)  # (where it is at three quarters, below the bar)
    for width, height in ((1920, 1080), (1280, 800), (1280, least)):
        s.cmd("audience", ben.id, "size", f"{width}x{height}")
        check(ben.cursor, ben.id, width, height)


test_fit_the_whole_window.env = {"QOO_HEADLESS_SIZE": "1920x1080"}


def test_fit_a_whole_widget(s):
    """Nobody can play with half of a board: on its side, too, a phone shows all of it,
    and pressing at its edge moves nothing. A document of that size is made larger."""
    phone = Own(s, "Pip", "844x390", home=True, touch=True)
    app = Told(s, phone.cursor)
    board, letter = app.new("board", "size=360x480"), app.new("letter", "size=360x480")
    s.cmd("widget", board, "on")
    bar = phone.cmd("panel")["height"]

    def fitted(name, window):
        phone.cmd("view", "near", window)
        return in_picture(phone, name)

    x, y, w, h = fitted("letter", letter)
    assert w > 720 and y + h > 390 * 2, (x, y, w, h)  # (twice its size is the most)
    for width, height in ((844, 390), (390, 750)):
        s.cmd("audience", phone.id, "size", f"{width}x{height}+touch")
        x, y, w, h = before = fitted("board", board)
        assert y >= bar and y + h <= height + 1 and x >= 0 and x + w <= width, before
        assert abs(2 * x + w - width) <= 2, before  # in the middle
        for part in (0.04, 0.96):
            phone.cmd("click", round(x + w / 2), round(y + h * part))
            time.sleep(0.5)  # (it would move a moment after they let go)
            assert in_picture(phone, "board") == before, part
    # One that would be too small to read that way is made larger, as before.
    tall = app.new("tall", "size=300x900")
    s.cmd("widget", tall, "on")
    s.cmd("audience", phone.id, "size", "844x390+touch")
    assert fitted("tall", tall)[2] >= 600, in_picture(phone, "tall")


def test_phone_back_home(s):
    """A fitted Home window comes back with them unless they chose a different zoom or lost it."""
    phone = Own(s, "Pip", "390x844", home=True)
    near = lambda: phone.cmd("view")["near"]
    whole = phone.see()["zoom"]
    notes = Told(s, phone.cursor)
    w = notes.new("Notes")
    fitted = phone.see()["zoom"]
    assert near() == w and fitted > whole
    tap(phone, "desktops", 1)
    click_row(s, "desktop-1", phone.cursor)
    assert not near() and where(s, phone) == (None, 1)
    tap(phone, "desktops", 1)
    click_row(s, "home-1", phone.cursor)
    assert near() == w and phone.see()["zoom"] == fitted
    phone.cmd("view", "back")
    phone.cmd("desktop", 1)
    phone.cmd("desktop", "home")
    assert not near() and phone.see()["zoom"] == whole
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    phone.cmd("view", "near", w)
    phone.cmd("desktop", 1)
    phone.cmd("view", "zoom", 2)
    phone.cmd("desktop", "home")
    assert not near() and phone.see()["zoom"] == whole
    other = Told(s, phone.cursor)
    mail = other.new("Mail")
    assert near() == mail
    phone.cmd("desktop", 1)
    other.do("hide", "Mail")
    phone.cmd("desktop", "home")
    assert not near() and phone.see()["zoom"] == whole and phone.spot("Notes")


def test_a_window_as_wide_as_a_phone(s):
    """A desktop on a phone is small. One window can be brought up to its width: only
    the picture of whoever wants that is another. And back it is as it was."""
    from PIL import Image, ImageChops
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, f"foot -T letter -o cursor.blink=no -w 700x420 sh -c 'stty -echo; cat > {typed}'")["id"]
    s.cmd("move", 1, 1300, 700)
    b = s.spawn_window(1, "foot -T other -o cursor.blink=no -w 500x300 sh -c 'stty -echo; cat > /dev/null'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex, robin = Own(s, "Alex", "390x750"), Own(s, "Robin", "1000x700")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    kinds = lambda one: [i["kind"] for i in s.cmd("panel", one.cursor)["items"]]
    assert "clock" in kinds(alex) and "near" not in kinds(alex) and near() == 0
    alex.cmd("move", *alex.spot("letter", 300, 200))
    alex.cmd("click", *alex.spot("letter", 300, 200))
    wait_for(lambda: "near" in kinds(alex) and "clock" not in kinds(alex), "the button")
    time.sleep(0.5)
    before, zoom, main = alex.see(), robin.see()["zoom"], Image.open(s.screenshot("before")).convert("RGB")
    frames = {n: (w["x"], w["y"], w["width"], w["height"]) for n, w in s.windows().items()}
    assert in_picture(alex, "letter")[2] < 200
    alex.cmd("click", *alex.item("near", a))
    assert near() == a
    x, y, w, h = in_picture(alex, "letter")
    assert abs(x) <= 1 and abs(w - 390) <= 2 and y > 44 and y + h < 750, (x, y, w, h)
    assert abs((y - 44) - (750 - y - h)) <= 2, (y, h)
    assert "near" in kinds(alex)
    # What they point at is what is there; and nothing of it is seen by others.
    alex.cmd("move", *alex.spot("letter", 100, 100))
    alex.cmd("click", *alex.spot("letter", 100, 100))
    s.cmd("type", alex.cursor, text="from a phone\n")
    expect_file(typed, "from a phone\n")
    assert frames == {n: (w["x"], w["y"], w["width"], w["height"]) for n, w in s.windows().items()}
    assert robin.see()["zoom"] == zoom and s.cmd("view", robin.cursor)["near"] == 0
    alex.cmd("move", *alex.item("near", a))
    # They are where they point, for the others too.
    alex.cmd("move", *alex.spot("letter", 350, 200))
    time.sleep(0.5)
    w = next(w for w in robin.see()["windows"] if w["title"] == "letter")
    z = robin.see()["zoom"]

    x, y = round(w["x"] + 350 * z), round(w["y"] + 200 * z)
    lit = lambda x, y: max(high for _, high in robin.picture().crop((x - 10, y - 10, x + 10, y + 10)).getextrema())
    assert lit(x, y) > 120 and lit(x - 120, y) < 60, (lit(x, y), lit(x - 120, y))
    # And back, just as it was.
    alex.cmd("click", *alex.item("near", a))
    assert near() == 0 and alex.see()["windows"] == before["windows"] and alex.see()["zoom"] == before["zoom"]
    alex.cmd("move", *alex.spot("letter", 300, 200))
    s.cmd("focus", alex.cursor, a)
    time.sleep(0.5)
    off = ImageChops.difference(main, Image.open(s.screenshot("after")).convert("RGB")).crop((0, 40, 1600, 860)).getbbox()
    assert not off, off
    # From the menu of a window too, on a screen of any size; and that is the one
    # they are in then.
    robin.cmd("move", *robin.spot("letter", 100, 12))
    s.cmd("focus", robin.cursor, a)
    s.cmd("sheet", robin.cursor, "window", b)
    click_row(s, "near", robin.cursor)
    assert s.cmd("view", robin.cursor)["near"] == b == s.cursors()[robin.cursor]["focus"], (s.cmd("view", robin.cursor), s.cursors()[robin.cursor], a, b)
    x, y, w, h = in_picture(robin, "other")
    assert robin.see()["zoom"] == 1 and abs(2 * x + w - 1000) <= 2
    assert abs(2 * y + h - 734) <= 2, (x, y, w, h)
    s.cmd("sheet", robin.cursor, "window", b)
    assert next(r for r in sheet(s, robin.cursor)["rows"] if r["id"] == "near")["label"] == "Restore previous view"
    click_row(s, "near", robin.cursor)
    assert s.cmd("view", robin.cursor)["near"] == 0
    # Where the desktop ends, it is darker beside it; that goes with it.
    x, y = s.windows()[b]["x"], s.windows()[b]["y"]
    s.cmd("drag", 1, x + 60, y + 12, 1360, y + 12)
    s.cmd("move", 1, 40, 880)
    robin.cmd("view", "near", b)
    x, y, w, h = in_picture(robin, "other")
    end = round(x + (1600 - s.windows()[b]["x"]) * robin.see()["zoom"])
    assert 500 < end < 990, end
    s.cmd("audience", robin.id, "size", "1000x900")
    robin.cmd("move", 10, 890)
    time.sleep(0.3)
    light = [sum(robin.picture().getpixel((end + dx, 60))) for dx in (-12, 12)]
    assert light[1] < light[0] * 0.75, light
    # (For one that is at the main screen there is no such thing.)
    s.cmd("sheet", 1, "window", b)
    assert "near" not in [r["id"] for r in sheet(s, 1)["rows"]]
    assert not s.q.cmd("view", 1, "near", b)["ok"]
    s.alive()


def test_back_to_a_fitted_document(s):
    """Come back to the same line, after letting go, and fit the question too."""
    phone = Own(s, "Alex", "844x324", home=True, touch=True)
    app = Told(s, phone.cursor)
    near = lambda: phone.cmd("view")["near"]
    first = app.new("SSD-letter", "size=900x720")
    line = lambda: in_picture(phone, "SSD-letter")[1]
    assert near() == first
    top = line()
    phone.cmd("click", 350, 301)
    wait_for(lambda: line() < top - 50, "a later line")
    where = line()
    second = app.new("SSD-other", "size=800x560")
    wait_for(lambda: near() == second, "the second document")
    phone.cmd("move", 300, 150)
    phone.cmd("button", "left", "down")
    before = line()
    app.do("hide", "SSD-other")
    time.sleep(0.5)
    assert line() == before and s.cursors()[phone.cursor]["focus"] == first
    phone.cmd("button", "left", "up")
    time.sleep(0.2)
    assert line() == before
    wait_for(lambda: near() == first, "the first document to fill the phone again")
    assert line() == where, (line(), where)
    question = app.new("SSD-save", "SSD-letter", "size=900x160")
    wait_for(lambda: near() == question, "the question to come up close")
    assert abs(in_picture(phone, "SSD-save")[2] - 844) <= 2


def test_only_the_last_four_fitted_windows(s):
    """Four places to return to, even with a dialog in between. No fifth."""
    phone = Own(s, "Alex", "390x750", home=True)
    app = Told(s, phone.cursor)
    near = lambda: phone.cmd("view")["near"]
    docs = []
    for i in range(6):
        docs.append(app.new(f"doc{i}"))
        wait_for(lambda: near() == docs[-1], "the next document")
    asks = app.new("question", "doc5")
    wait_for(lambda: near() == asks, "the question")
    app.do("hide", "question")
    wait_for(lambda: near() == docs[-1], "what asked")
    for i in range(5, 0, -1):
        app.do("hide", f"doc{i}")
        assert s.cursors()[phone.cursor]["focus"] == docs[i - 1]
        assert near() == (docs[i - 1] if i > 1 else 0), (i, near())


def test_forget_a_previous_fit(s):
    """Only windows they fitted, while it is still their choice of view."""
    phone = Own(s, "Alex", "390x750", home=True)
    app = Told(s, phone.cursor)
    near = lambda: phone.cmd("view")["near"]
    first = app.new("first")
    for action in ("return", "undo", "choose", "away", "zoom", "pan"):
        other = app.new(action)
        wait_for(lambda: near() == other, "the next window")
        if action == "undo":
            phone.cmd("view", "back")
        elif action == "choose":
            phone.cmd("view", "near", other)
        elif action == "away":
            phone.cmd("desktop", 1)
            phone.cmd("desktop", "home")
        elif action == "zoom":
            s.cmd("desktop-infinite", f"home:{phone.who}", 1, "on")
            phone.cmd("view", "zoom", 1.5)
        elif action == "pan":
            phone.cmd("view", "pan", 20, 30)
        app.do("hide", action)
        assert s.cursors()[phone.cursor]["focus"] == first
        assert near() == (first if action == "return" else 0), (action, near())
        phone.cmd("view", "near", first)

    # On a shared desktop a permission lost and given back is a fresh start.
    phone.cmd("desktop", 1)
    shared = Told(s, phone.cursor)
    notes = shared.new("notes")
    phone.cmd("view", "near", notes)
    other = shared.new("another")
    wait_for(lambda: near() == other, "another document on the shared desktop")
    s.cmd("person", phone.who, "window", notes, "see")
    s.cmd("person", phone.who, "window", notes, "default")
    shared.do("hide", "another")
    assert s.cursors()[phone.cursor]["focus"] == notes
    assert not near()


def test_what_is_near_goes_with_them(s):
    """The picture is of the window they are in, also when that is another one; it
    does not move under their finger; and it is as before when there is none."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    whole = alex.see()["zoom"]
    wide = lambda title: abs(in_picture(alex, title)[2] - 390) <= 2 and abs(in_picture(alex, title)[0]) <= 1
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near")
    assert near() == a and wide("one")
    # Another one, that is in sight there, is tapped twice: both are at that place.
    x, y, w, h = in_picture(alex, "two")
    at = (195, round(y + h / 2))
    assert 34 < at[1] < 750, (x, y, w, h)
    was = in_picture(alex, "two")
    alex.cmd("click", *at)
    assert s.cursors()[alex.cursor]["focus"] == b and in_picture(alex, "two") == was
    time.sleep(0.15)
    assert in_picture(alex, "two") == was
    alex.cmd("click", *at)
    assert in_picture(alex, "two") == was
    wait_for(lambda: near() == b, "it to be that one")
    assert wide("two") and in_picture(alex, "two") != was
    # From the list, which is no place in the picture, and by the keys.
    s.cmd("focus", alex.cursor, a)
    wait_for(lambda: near() == a and wide("one"), "it to be the first")
    # Held: whatever happens, it stays, until they let go and a little longer.
    alex.cmd("move", *alex.spot("one", 200, 100))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "one")
    s.cmd("focus", alex.cursor, b)
    time.sleep(0.5)
    assert near() == a and in_picture(alex, "one") == was
    alex.cmd("button", "left", "up")
    time.sleep(0.2)
    assert near() == a and in_picture(alex, "one") == was
    wait_for(lambda: near() == b, "it to be the other")
    # (Pressed in the bar or a list, there is nothing that has to stay.)
    robin = Own(s, "Robin", "900x700")
    s.cmd("focus", robin.cursor, a)
    robin.cmd("view", "near", a)
    robin.cmd("click", *robin.item("window", b))
    wait_for(lambda: s.cmd("view", robin.cursor)["near"] == b, "it to be that at once", timeout=0.3)
    s.cmd("audience", robin.id, "end")
    # What a menu says is what it does, also when things have changed since.
    s.cmd("focus", alex.cursor, a)
    wait_for(lambda: near() == a, "the first again")
    alex.cmd("move", *alex.spot("two", 200, 12))
    alex.cmd("button", "right", "down")
    alex.cmd("button", "right", "up")
    label = lambda: sheet_row(s, "near", alex.cursor)["label"]
    assert near() == a and label().startswith("Fit"), label()
    wait_for(lambda: near() == b, "it to be that one")
    assert ("near", b) in items(s, alex.cursor) and label().startswith("Fit")
    click_row(s, "near", alex.cursor)
    assert near() == b
    time.sleep(0.6)
    assert near() == b
    # These smaller windows fit at their native size.
    def centred(title):
        x, _, w, _ = in_picture(alex, title)
        return alex.see()["zoom"] == 1 and abs(2 * x + w - 390) <= 2

    # One that comes from it, and goes: they are back at that.
    app = Told(s, alex.cursor)
    app.new("main")
    main = next(n for n, w in s.windows().items() if w["title"] == "main")
    s.cmd("focus", alex.cursor, main)
    wait_for(lambda: near() == main, "the new one")
    app.new("asks", "main")
    asks = next(n for n, w in s.windows().items() if w["title"] == "asks")
    s.cmd("focus", alex.cursor, asks)
    wait_for(lambda: near() == asks and centred("asks"), "the one that asks")
    # (Somebody else is in that, and there is one that nobody is in.)
    s.cmd("focus", 1, main)
    s.cmd("focus", alex.cursor, asks)
    s.cmd("move", 1, 1000, 500)
    s.spawn_window(1, "foot -T nobody -w 300x200 sh -c 'sleep 1000'")
    s.cmd("focus", 1, main)
    wait_for(lambda: near() == asks, "it to be as it was")
    app.do("hide", "asks")
    wait_for(lambda: near() == main and centred("main"), "the one it came from")
    assert s.cursors()[alex.cursor]["focus"] == main
    # Closed under their finger, and nothing moves until they let go.
    app.new("again", "main")
    again = next(n for n, w in s.windows().items() if w["title"] == "again")
    s.cmd("focus", alex.cursor, again)
    wait_for(lambda: near() == again and centred("again"), "one more")
    time.sleep(0.5)
    alex.cmd("move", *alex.spot("again", 60, 60))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "main")
    app.do("hide", "again")
    time.sleep(0.5)
    assert in_picture(alex, "main") == was and s.cursors()[alex.cursor]["focus"] == main
    alex.cmd("button", "left", "up")
    time.sleep(0.2)
    assert in_picture(alex, "main") == was
    wait_for(lambda: near() == main and centred("main"), "the one it came from")
    # Two, one after the other, and it is what both came from.
    for name, of in (("first", "main"), ("second", "first")):
        app.new(name, of)
    second = next(n for n, w in s.windows().items() if w["title"] == "second")
    s.cmd("focus", alex.cursor, second)
    wait_for(lambda: near() == second and centred("second"), "the last one")
    time.sleep(0.5)
    alex.cmd("move", *alex.spot("second", 60, 60))
    alex.cmd("button", "left", "down")
    app.do("hide", "second")
    app.do("hide", "first")
    assert s.cursors()[alex.cursor]["focus"] == main, s.cursors()[alex.cursor]
    alex.cmd("button", "left", "up")
    wait_for(lambda: near() == main and centred("main"), "what both came from")
    # What they go to while they press is the next, whichever goes away meanwhile.
    for turn in (("focus", "gone"), ("gone", "focus")):
        s.cmd("focus", 1, a)
        s.cmd("focus", alex.cursor, a)
        wait_for(lambda: near() == a and wide("one"), "the first")
        time.sleep(0.5)
        alex.cmd("move", *alex.spot("one", 60, 60))
        alex.cmd("button", "left", "down")
        for what in turn:
            s.cmd("focus", alex.cursor, b) if what == "focus" else s.cmd("minimize", a)
        alex.cmd("button", "left", "up")
        wait_for(lambda: near() == b and wide("two"), f"the one they went to: {turn}", timeout=2)
    s.cmd("focus", 1, a)
    s.cmd("focus", alex.cursor, main)
    wait_for(lambda: near() == main, "it to be that again")
    # Choose this one afresh. Closing it must not bring an earlier Fit back.
    alex.cmd("view", "near", main)
    # Closed, put away, on another desktop, not theirs to use, locked: it is over.
    os.kill(s.windows()[main]["pid"], signal.SIGTERM)
    wait_for(lambda: main not in s.windows(), "it to go")
    alex.see()
    assert near() == 0 and abs(alex.see()["zoom"] - whole) < 0.001, alex.see()
    for what, back in ((("minimize", b), ("focus", 1, b)), (("send", b, "desktop", 2), ("send", b, "desktop", 1)),
                       (("person", alex.who, "window", b, "see"), ("person", alex.who, "window", b, "default")),
                       (("desktop", alex.cursor, 3), ("desktop", alex.cursor, 1))):
        s.cmd("focus", alex.cursor, b)
        alex.cmd("view", "near", b)
        assert near() == b, what
        s.cmd(*what)
        alex.see()
        assert near() == 0, what
        s.cmd(*back)
        assert near() == 0 and abs(alex.see()["zoom"] - whole) < 0.001, what
    s.alive()


def test_a_phone_is_turned_while_it_waits(s):
    """A screen gets smaller while a viewer has not yet taken what was drawn on it before:
    it goes on, and what they see in the end is what there is. (wayvnc ends by that with
    the neatvnc that Ubuntu has: docker/Dockerfile.)"""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    app.new("one")
    alex = Own(s, "Alex", "390x500@2")
    viewer = watched(s, alex)
    [server] = [one for one in s.helpers if "wayvnc" in one.args[0]][-1:]
    for n, size in enumerate(("330x260@2", "390x500@2", "500x240@2", "320x500@2", "320x240", "390x500@2", "320x240")):
        now = alex.now()
        alex.cmd("move", now["width"] - 20 - n, now["height"] - 20)
        app.do("spot", "one", 0, 0, 300, 200, "%06x" % (0x123456 * (n + 1) & 0xffffff))
        time.sleep(0.3)
        s.cmd("audience", alex.id, "size", size)
        time.sleep(0.5)
        viewer.follow(quiet=0.5)
        assert server.poll() is None, (size, server.returncode)
        now = alex.now()
        assert (viewer.width, viewer.height) == (now["width"] * now["dense"], now["height"] * now["dense"]), size
    s.alive()


def test_what_they_are_in_is_what_they_see(s):
    """Whatever others put over it, and wherever their keys go next: the window they
    are in is the one that is in their picture, and under their finger."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    app.new("letter")
    a = next(n for n, w in s.windows().items() if w["title"] == "letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    box = lambda n: [s.windows()[n][k] for k in ("x", "y", "width", "height")]
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    b = s.spawn_window(1, "foot -T over -o colors.background=20a040 -o colors-dark.background=20a040 -w 600x500 sh -c 'sleep 1000'")["id"]
    x, y, w, h = box(a)
    put(s, b, x - 100, y - 100)
    assert box(b)[2] > w + 200 and box(b)[3] > h + 200, (box(a), box(b))
    red, green = (0xcc, 0x22, 0x22), (0x20, 0xa0, 0x40)
    x_, y_ = x + w // 2, y + h // 2
    middle = lambda: s.pixel("over", x_, y_)
    assert near(middle(), green), middle()
    viewer = watched(s, alex)
    alex.cmd("move", 10, 740)
    alex.cmd("view", "near", a)
    x, y, w, h = in_picture(alex, "letter")
    at = x + w // 2, y + h // 2
    assert near(viewer.colour(*at), red, 6), viewer.colour(*at)
    app.do("env", "HOME")
    viewer.click(*at)
    wait_for(lambda: app.heard("button") == ["button letter down", "button letter up"], f"it to be pressed: {app.said()}")
    told = app.heard("at")[0].split()
    assert abs(int(told[2]) - 150) <= 3 and abs(int(told[3]) - 100) <= 16, told
    viewer.pointer(10, 740)
    s.cmd("focus", 1, b)  # (a click raises, for all)
    assert near(middle(), green), middle()
    assert near(viewer.colour(*at), red, 6), viewer.colour(*at)
    # What belongs to it lies over it all the same.
    viewer.pointer(*at)
    s.cmd("move", 1, x_, y_)
    app.new("asks", "letter")
    viewer.pointer(10, 740)
    s.cmd("move", 1, 1580, 880)
    c = next(n for n, w in s.windows().items() if w["title"] == "asks")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, b)
    time.sleep(0.6)
    x, y, w, h = in_picture(alex, "asks")
    x, y = max(x, 0) + 60, max(y, 34) + 60
    assert near(viewer.colour(x, y), (0x22, 0x22, 0xcc), 6), (viewer.colour(x, y), alex.see())
    s.cmd("close", c)
    app.do("hide", "asks")
    # On an infinite desktop one that is on every desktop is on the glass, and cannot
    # be brought up: in that, they see it.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("pin", b, "desktops")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    s.cmd("focus", alex.cursor, b)
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == 0, "it to be over", timeout=2)
    viewer.follow()
    below = 34 * viewer.width * 4  # (in the bar there is a clock)
    before = bytes(viewer.seen[below:])
    x, y, w, h = in_picture(alex, "over")
    assert near(viewer.colour(x + w // 2, y + h // 2), green), alex.see()
    assert bytes(viewer.seen[below:]) == before  # (it was there without being asked for)
    s.alive()


def test_near_and_the_desktop_it_is_on(s):
    """A desktop gets edges, or none any more; it is locked, and opened again; its
    screen goes: what is near stays that, as long as it is there."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex, robin = Own(s, "Alex", "390x750"), Own(s, "Robin", "700x600")
    near = lambda one: s.cmd("view", one.cursor)["near"]

    def wide(one, title, width):
        x, _, w, _ = in_picture(one, title)
        return abs(w - min(width, s.windows()[a]["width"])) <= 2 and abs(2 * x + w - width) <= 2

    for one in (alex, robin):
        s.cmd("focus", one.cursor, a)
        one.cmd("view", "near", a)
    assert wide(alex, "one", 390) and wide(robin, "one", 700)
    for infinite in ("on", "off", "on"):
        if infinite == "off":  # (while they press, and it was carried off besides)
            alex.cmd("button", "left", "down")
            put(s, a, 600, 500)
        s.cmd("desktop-infinite", "HEADLESS-1", 1, infinite)
        for one, w in ((alex, 390), (robin, 700)):
            assert near(one) == a and wide(one, "one", w), (infinite, one.see())
        alex.cmd("button", "left", "up") if infinite == "off" else None
    s.cmd("lock")
    assert alex.see()["windows"] == []
    s.cmd("type", 1, text="open sesame")
    s.cmd("key", 1, "Return")
    wait_for(lambda: alex.see()["windows"], "it to be open")
    assert near(alex) == a and wide(alex, "one", 390)
    # Another's hand makes the window bigger: each has it as wide as their screen,
    # but whoever is pressing, when they have let go.
    alex.cmd("move", *alex.spot("one", 100, 100))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "one")
    x, y, w, h = (s.windows()[a][k] for k in ("x", "y", "width", "height"))
    at = s.windows()[a]["content"]
    s.cmd("drag", 1, at["x"] + at["width"] + 2, at["y"] + 100, at["x"] + at["width"] + 302, at["y"] + 100)
    wait_for(lambda: s.windows()[a]["width"] > w + 200, "it to be bigger")
    assert wide(robin, "one", 700) and in_picture(alex, "one")[:2] == was[:2] and not wide(alex, "one", 390)
    alex.cmd("button", "left", "up")
    wait_for(lambda: wide(alex, "one", 390), "it to fit again")
    # One leaves with something still to come, and then the screen itself goes.
    robin.cmd("click", *robin.spot("one", 100, 100))
    s.cmd("audience", robin.id, "end")
    alex.cmd("click", *alex.spot("one", 100, 100))
    s.cmd("output-add", "1280x720")
    s.cmd("output-remove", "HEADLESS-1")
    time.sleep(0.7)
    wait_for(lambda: alex.see()["windows"], "it to be there again")
    assert (near(alex) == a) == wide(alex, "one", 390), (near(alex), alex.see())
    s.alive()


test_near_and_the_desktop_it_is_on.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_what_is_near_is_moved_from_where_it_is(s):
    """Carried a little, it goes a little; though it is far from where they looked
    from before. And what is opened is where they will see it when they go back."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    put(s, a, 300, 100)
    look(s, 1, "pan", 0, 2800)
    s.spawn_window(1, "foot -T low -w 600x300 sh -c 'sleep 1000'")
    look(s, 1, "pan", 0, -2800)
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    frame = lambda w: tuple(s.windows()[w][k] for k in ("x", "y", "width", "height"))
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "zoom", 0.5)
    base = lambda: s.cmd("view", alex.cursor)["view"]
    low = next(w for w in s.windows().values() if w["title"] == "low")
    alex.cmd("view", "pan", low["x"] + 300 - base()["x"], low["y"] + 150 - base()["y"])
    before = base()
    x, y, w, h = in_picture(alex, "one")
    assert y + h < 0, (x, y, w, h)
    alex.cmd("view", "near", a)
    assert near() == a
    x, y, w, h = frame(a)
    px, py = alex.spot("one", 300, 14)
    alex.cmd("move", px, py)
    alex.cmd("button", "left", "down")
    alex.cmd("move", px + 13, py)
    alex.cmd("button", "left", "up")
    now = frame(a)
    z = alex.see()["zoom"]
    assert abs(now[0] - x - 13 / z) <= 2 and now[1:] == (y, w, h), (x, y, now)
    time.sleep(0.5)
    px, py = alex.spot("one", 300, 14)
    alex.cmd("move", px, py)
    alex.cmd("button", "left", "down")
    alex.cmd("move", px, py - 20)
    alex.cmd("button", "left", "up")
    assert abs(y - frame(a)[1] - 20 / z) <= 2, (y, frame(a))
    time.sleep(0.5)
    # One of which the title is out of sight does not jump to where it would be.
    s.cmd("audience", alex.id, "size", "750x240")
    alex.cmd("move", 300, 215)
    alex.cmd("click", 300, 215)
    time.sleep(0.5)
    assert in_picture(alex, "one")[1] < -20, alex.see()
    y = frame(a)[1]
    alex.cmd("key", "alt", "down")
    alex.cmd("move", 300, 150)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 310, 150)
    assert frame(a)[1] == y, (y, frame(a))
    alex.cmd("move", 310, 162)
    assert y < frame(a)[1] < y + 15, (y, frame(a))
    alex.cmd("move", 310, 140)
    alex.cmd("button", "left", "up")
    alex.cmd("key", "alt", "up")
    assert frame(a)[1] == y, (y, frame(a))  # (back to where it was, and no further)
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("move", 195, 392)
    c = s.spawn_window(alex.cursor, "foot -T new -w 300x200 sh -c 'sleep 1000'")["id"]
    wait_for(lambda: near() == c, "it to be the new one")
    x, y, w, h = frame(c)
    middle = (x + w / 2 - before["x"], y + h / 2 - before["y"])
    assert -20 <= middle[0] <= 170 and -20 <= middle[1] <= 170, (middle, before, frame(c))
    s.alive()


def test_the_way_back_when_the_phone_is_turned(s):
    """A window is brought up to somebody, and they turn their phone: the way back is in
    the same corner, and the clock is there when it is not needed any more."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T one -w 600x400 sh -c 'sleep 1000'")["id"]
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    items = lambda: {i["kind"]: i for i in alex.cmd("panel")["items"]}
    alex.cmd("click", *alex.item("near", a))
    for w, h in ((390, 750), (750, 390), (1280, 720)):
        s.cmd("audience", alex.id, "size", f"{w}x{h}")
        wait_for(lambda: "near" in items() and w - 20 < items()["near"]["x"] + items()["near"]["width"] <= w,
                 f"the way back at {w}")
        assert s.cmd("view", alex.cursor)["near"] == a and "clock" not in items(), items()
        last = max((i["x"] + i["width"] for k, i in items().items() if k != "near"), default=0)
        assert last <= items()["near"]["x"], items()
    alex.cmd("click", *alex.item("near", a))
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == 0 and "clock" in items() and "near" not in items(),
             "them to be back")
    s.alive()


def test_the_first_line_on_a_phone(s):
    """Launch, switch, turn and type on a desktop with edges and one without."""
    alex = Own(s, "Alex", "844x324@3")
    size = lambda wh: s.cmd("audience", alex.id, "size", wh + "@3")
    for desk in (1, 2):
        if desk == 2:
            s.cmd("desktop-infinite", "HEADLESS-1", desk, "on")
            alex.cmd("desktop", desk)
            s.cmd("desktop", 1, desk)  # start tall terminals from the monitor
            alex.cmd("view", "zoom", 0.4)
        title = f"letter-{desk}"
        launch = 1 if desk == 2 else alex.cursor
        a = s.spawn_window(launch, f"foot -T {title} -w 640x500 sleep 1000")["id"]
        if desk == 2:
            # They chose the zoom, so only an explicit Fit should bring it up.
            assert not alex.cmd("view")["near"]
            alex.cmd("view", "near", a)
        frame = lambda: in_picture(alex, title)

        def top(bar=44):
            x, y, w, h = frame()
            assert alex.cmd("panel")["height"] == bar
            assert abs(y - bar) <= 1 and abs(w - 844) <= 2 and h > 324, (desk, frame())

        wait_for(lambda: alex.cmd("view")["near"] == a, "the new terminal to fill the phone")
        top()
        size("844x240")
        top(34)  # (the bar is lower while there is this little room)
        size("844x324")
        top()
        # Even when Type opens before a second tap, move just enough for this line.
        alex.cmd("click", 350, 302)
        size("844x240")
        y = frame()[1]
        assert 236 <= y + (302 - 44) < 240, frame()
        size("844x324")
        assert frame()[1] == y + 10, frame()  # (it stays where it is below the bar)
        size("390x778")
        x, y, w, h = frame()
        assert abs(w - 390) <= 2 and abs(2 * y + h - 778 - 44) <= 2, frame()
        size("844x324")
        top()
        other = s.spawn_window(launch, f"foot -T other-{desk} -w 500x600 sleep 1000")["id"]
        s.cmd("focus", alex.cursor, other)
        wait_for(lambda: alex.cmd("view")["near"] == other, "the other window")
        assert abs(in_picture(alex, f"other-{desk}")[1] - 44) <= 1
        s.cmd("focus", alex.cursor, a)
        wait_for(lambda: alex.cmd("view")["near"] == a, "the first terminal")
        top()
        alex.cmd("view", "back")

    # An infinite desktop they moved themselves stays put while they type.
    alex.cmd("view", "zoom", 2)
    alex.cmd("view", "pan", 20, 40)
    before = alex.cmd("view")["view"]
    for wh in ("844x240", "844x324"):
        size(wh)
        now = alex.cmd("view")
        assert not now["near"] and now["view"] == before, now


def test_what_does_not_fit_beside_a_keyboard(s):
    """Fit starts at the top. Pressing an edge shows more that way, and
    a keyboard leaves the last place pressed in sight."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T tall -w 500x780 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "750x390")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("move", 10, 380)
    alex.cmd("view", "near")
    x, y, w, h = in_picture(alex, "tall")
    assert abs(w - 750) <= 2 and abs(y - 44) <= 1 and h > 750, (x, y, w, h)
    # Hovering over the end is not a press. Fit still starts at the top.
    alex.cmd("view", "back")
    alex.cmd("move", *alex.spot("tall", 200, 700))
    alex.cmd("view", "near")
    assert in_picture(alex, "tall") == (x, y, w, h)
    # In the middle of what there is: nothing moves.
    alex.cmd("click", 300, 210)
    time.sleep(0.6)
    assert in_picture(alex, "tall") == (x, y, w, h)
    # A press near the bottom brings up the next part, after the double tap delay.
    alex.cmd("click", 300, 360)
    assert in_picture(alex, "tall") == (x, y, w, h)
    wait_for(lambda: in_picture(alex, "tall")[1] < y - 100, "the next part")
    for _ in range(6):
        alex.cmd("click", 300, 360)
        time.sleep(0.5)
    y = in_picture(alex, "tall")[1]
    assert abs(y + h - 390) <= 2, (y, h)
    # At the top of it: that is in the middle then. And on, to the beginning.
    alex.cmd("click", 300, 60)
    assert in_picture(alex, "tall") == (x, y, w, h)
    time.sleep(0.6)
    was, y = y, in_picture(alex, "tall")[1]
    assert abs(y - was - (44 + 173 - 60)) <= 2, (was, y)
    for _ in range(6):
        alex.cmd("click", 300, 60)
        time.sleep(0.5)
    assert abs(in_picture(alex, "tall")[1] - 44) <= 1, in_picture(alex, "tall")
    # Pressed far down in that, and there is half of the room.
    alex.cmd("click", 300, 270)
    time.sleep(0.6)
    y = in_picture(alex, "tall")[1]
    s.cmd("audience", alex.id, "size", "750x240")
    now = in_picture(alex, "tall")
    assert 44 < now[1] + (270 - y) < 240 and now[1] <= y, (y, now)
    s.cmd("audience", alex.id, "size", "750x390")
    # Turned, all of it is there, or as wide.
    s.cmd("audience", alex.id, "size", "390x750")
    x, y, w, h = in_picture(alex, "tall")
    assert abs(w - 390) <= 2 and y >= 43 and y + h <= 751, (x, y, w, h)
    alex.cmd("view", "back")
    s.cmd("audience", alex.id, "size", "750x390")
    assert abs(alex.see()["zoom"] - 346 / 866) < 0.005, alex.see()["zoom"]
    # From another one near it, pressed at its top: that is what there is of it.
    c = s.spawn_window(1, "foot -T short -w 500x110 sh -c 'sleep 1000'")["id"]
    put(s, a, 300, 230)
    put(s, c, 300, 60)
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", alex.cursor, c)
    alex.cmd("view", "near", c)
    x, y, w, h = in_picture(alex, "tall")
    assert 200 < y < 380, (x, y, w, h)
    alex.cmd("click", 300, y + 8)
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == a, "it to be that")
    assert abs(in_picture(alex, "tall")[1] - 44) <= 1, in_picture(alex, "tall")
    s.cmd("close", c)
    alex.cmd("view", "back")
    # One of which there is not much too much is there as a whole.
    b = s.spawn_window(1, "foot -T low -w 600x330 sh -c 'sleep 1000'")["id"]
    alex.cmd("view", "near", b)
    x, y, w, h = in_picture(alex, "low")
    assert y >= 43 and y + h <= 391 and h > 340 and abs(x - (750 - x - w)) <= 2, (x, y, w, h)
    s.alive()


def test_a_screen_of_ones_own_by_the_door(s):
    """With a viewer, a mouse and a keyboard; stopped, locked and shown out."""
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 800, 450)
    a = s.terminal(1, typed)["id"]
    alex = Own(s, "Alex", "1000x700")
    Guest.port += 1
    alex.server = subprocess.Popen(
        ["wayvnc", "-S", os.path.join(s.runtime, f"own-{Guest.port}"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
    s.helpers.append(alex.server)
    viewer = Vnc(Guest.port)
    wait_for(lambda: s.cursors()[alex.cursor]["devices"], "their mouse and keyboard")
    title = s.windows()[a]["title"]
    viewer.click(*alex.spot(title, 100, 100))
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == a, "them to be in it")
    viewer.type("by hand\n")
    expect_file(typed, "by hand\n")
    viewer.click(*alex.item("desktop", 3))
    wait_for(lambda: alex.desktop() == 3, "them to be there")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    viewer.click(*alex.item("desktop", 1))
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == a, "them to be back in it")
    # The viewer goes. They are still there, and so is what they had.
    viewer.close()
    alex.server.kill()
    wait_for(lambda: not s.cursors()[alex.cursor]["devices"], "their mouse to be gone")
    assert s.cursors()[alex.cursor]["focus"] == a
    # Stopped from their menu, nothing they do does anything.
    share = s.cursors()[alex.cursor]["shared"]["id"]
    s.cmd("share-pause", share, "on")
    assert s.q.cmd("click", alex.cursor, *alex.item("desktop", 2))["ok"] is False or alex.desktop() == 1
    s.cmd("share-pause", share, "off")
    alex.cmd("click", *alex.item("desktop", 2))
    assert alex.desktop() == 2
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "end")
    assert alex.cursor not in s.cursors() and alex.now() is None and a in s.windows()
    s.alive()
